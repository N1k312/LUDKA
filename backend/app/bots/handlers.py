"""Обработчики сообщений гостя. Клуб (club) и сессия базы (db) передаются из вебхука.

Регистрация гостя перед первой игрой — один шаг (решение владельца 2026-12-05):
  /start → «Поделиться номером» (только свой контакт; в том же сообщении сказано, что это
  согласие с правилами и на обработку данных) → «Открыть приложение».
Гостю с номером, но без согласия (зарегистрировался раньше), по-прежнему показываются
правила и «Принимаю».
Регистрацию можно пройти и прямо в Mini App (согласие через API, номер — requestContact):
номер всё равно приходит сюда обычным контактом и проверяется здесь же.
"""

import re
from html import unescape

from aiogram import F, Router, html
from contextlib import suppress

from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    WebAppInfo,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.setup import OPEN_APP, open_keyboard
from app.config import get_settings
from app.models import Club, Guest, StaffRole
from app.services import invites
from app.services.staff import Person, StaffError
from app.services.business import after_visit, club_login, profile_of
from app.services.legal import policy_url
from app.services.forget import forget_guest, privacy_sections
from app.services.guests import (
    PhoneTakenError,
    accept_consent,
    get_or_create_guest,
    is_registered,
    needs_login,
    set_login,
    set_phone,
)

CONSENT_CALLBACK = "consent:accept"
RULES_CALLBACK = "guest:rules"
FORGET_YES = "guest:forget:yes"
FORGET_NO = "guest:forget:no"

router = Router(name="guest")
# Mini App и регистрация работают только в личном чате с ботом.
router.message.filter(F.chat.type == "private")


# --- Клавиатуры и тексты ----------------------------------------------------


def play_keyboard(bot_id: int) -> InlineKeyboardMarkup:
    """«Открыть приложение» — Mini App на экране игр, «Мои призы» — сразу на вкладке призов, «Правила» — в чат.

    Гостю — без эмодзи в кнопках и текстах: выглядит естественнее (решение владельца 2026-11-25).
    """
    url = get_settings().webapp_url_for(bot_id)
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=OPEN_APP, web_app=WebAppInfo(url=url))],
        [InlineKeyboardButton(text="Мои призы", web_app=WebAppInfo(url=f"{url}&tab=prizes")),
         InlineKeyboardButton(text="Правила", callback_data=RULES_CALLBACK)],
    ])


def contact_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Поделиться номером", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def consent_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Принимаю", callback_data=CONSENT_CALLBACK)]]
    )


def club_title(club: Club) -> str:
    return html.bold(html.quote(club.name))


def rules_text(club: Club) -> str:
    rules = club.rules_text or f"Правила акции уточняйте у администратора {profile_of(club).genitive}."
    return f"<b>Правила акции</b> · {html.quote(club.name)}\n\n{html.quote(rules)}"


TELEGRAM_TEXT_LIMIT = 4096


def agreement(club: Club) -> str:
    """Суть согласия по закону РК о персональных данных (ст. 8): кто, какие данные, зачем, передача,
    как отозвать. Полностью — /privacy (privacy_text)."""
    return (
        f"даёте согласие {profile_of(club).dative} {club_title(club)} и оператору платформы игр, который "
        f"работает по его поручению, на сбор и обработку номера телефона, {login_words(club)}имени и данных "
        "Telegram, истории игр и призов — для проведения акции и выдачи призов, в том числе на передачу через "
        "сервисы Telegram и Cloudflare, серверы которых могут быть за рубежом. Приз выбирается "
        "автоматически, случайно. Подробнее — /privacy. Отозвать согласие и удалить данные — /forget."
    )


def login_words(club: Club) -> str:
    return "логина в системе клуба, " if club_login(club) else ""


LOGIN_ASK = (
    "Последний шаг: напишите сообщением ваш <b>логин в системе клуба</b> — под ним вы садитесь "
    "за компьютер. По нему администратор начислит выигранные часы."
)


def consent_note(club: Club) -> str:
    return f"Нажимая «Принимаю», вы соглашаетесь с правилами акции и {agreement(club)}"


def share_note(club: Club) -> str:
    """Согласие одним шагом с номером: гость видит его до нажатия «Поделиться номером»."""
    return f"Отправляя номер, вы соглашаетесь с правилами акции (команда /rules) и {agreement(club)}"


def privacy_text(club: Club) -> str:
    """Как обрабатываются данные гостя — /privacy (тот же текст — в Mini App, «Мои данные»)."""
    parts = [f"<b>Ваши данные</b> · {html.quote(club.name)}"]
    parts += [f"<b>{title}.</b> {html.quote(text)}" for title, text in privacy_sections(club, "Команда /forget")]
    parts.append(f'<a href="{html.quote(policy_url())}">Политика обработки данных</a>')
    return "\n\n".join(parts)


def consent_text(club: Club) -> str:
    return f"{rules_text(club)}\n\n{consent_note(club)}"


def fits(text: str) -> bool:
    """Длина так, как её считает Telegram: без HTML-тегов и с раскрытыми сущностями."""
    return len(unescape(re.sub(r"<[^>]+>", "", text))) <= TELEGRAM_TEXT_LIMIT


def welcome_text(club: Club) -> str:
    body = (
        f"Играйте в бесплатные игры {profile_of(club).genitive} и выигрывайте бонусы. Выигранный приз "
        "получите по промокоду — он появится в разделе «Мои призы»."
    )
    return f"Добро пожаловать в {club_title(club)}!\n\n{body}"


# --- Шаги регистрации ---------------------------------------------------------


async def continue_registration(message: Message, club: Club, guest: Guest) -> None:
    """Показывает гостю следующий шаг: номер → согласие → (ПК-клуб) логин → игра."""
    if guest.phone is None:
        profile = profile_of(club)
        await message.answer(
            f"Привет! Это бот {profile.genitive} {club_title(club)}.\n\n"
            "Здесь можно бесплатно играть в мини-игры и выигрывать "
            f"бонусы {profile.genitive}: {profile.bonuses}.\n\n"
            "Чтобы участвовать, поделитесь номером телефона — кнопка ниже. "
            "По нему администратор сможет найти ваш приз.\n\n"
            f"{share_note(club)}",
            reply_markup=contact_keyboard(),
        )
    elif guest.consent_at is None:
        text = consent_text(club)
        if fits(text):
            await message.answer(text, reply_markup=consent_keyboard())
        else:
            # Длинные правила — отдельным сообщением, иначе Telegram не примет текст.
            await message.answer(rules_text(club))
            await message.answer(consent_note(club), reply_markup=consent_keyboard())
    elif needs_login(club, guest):
        await message.answer(LOGIN_ASK)
    else:
        await message.answer(welcome_text(club), reply_markup=play_keyboard(message.bot.id))


@router.message(CommandStart(deep_link=True, magic=F.args.startswith(invites.PREFIX)))
async def accept_invite(message: Message, club: Club, db: AsyncSession, command: CommandObject) -> None:
    """Ссылка-приглашение в сотрудники из админ-панели Mini App (services/invites.py)."""
    from app.bots.admin import greet_new_staff  # admin.py импортирует этот модуль

    token = invites.token_from(command.args)
    user = message.from_user
    try:
        if token is None:
            raise StaffError("Приглашение недействительно. Попросите новую ссылку.")
        async with db.begin_nested():  # отказ откатывает только приглашение
            role = await invites.accept(db, club, token, Person(user.id, user.first_name, user.username))
    except StaffError as e:
        await message.answer(f"⛔ {html.quote(str(e))}")
        return
    await db.commit()  # сначала база, потом Telegram
    await greet_new_staff(message.bot, club, user.id, "суперадмин" if role == StaffRole.OWNER else "админ")


@router.message(CommandStart())
async def start(message: Message, club: Club, db: AsyncSession) -> None:
    guest = await get_or_create_guest(db, club, message.from_user)
    await continue_registration(message, club, guest)


@router.message(F.contact)
async def contact(message: Message, club: Club, db: AsyncSession) -> None:
    guest = await get_or_create_guest(db, club, message.from_user)
    # Принимаем только собственный контакт гостя, отправленный кнопкой.
    if message.contact.user_id != message.from_user.id:
        await message.answer(
            "Нужен ваш собственный номер. Нажмите кнопку «Поделиться номером» ниже.",
            reply_markup=contact_keyboard(),
        )
        return
    try:
        await set_phone(db, guest, message.contact.phone_number)
    except PhoneTakenError:
        await message.answer(
            f"Этот номер уже привязан к другому аккаунту {profile_of(club).prepositional}. "
            "Если это ваш номер, обратитесь к администратору.",
            reply_markup=ReplyKeyboardRemove(),
        )
        return
    except ValueError:
        await message.answer("Не удалось распознать номер, попробуйте ещё раз.",
                             reply_markup=contact_keyboard())
        return

    # Номер отправлен кнопкой под сообщением с условиями — это и есть согласие (share_note).
    await accept_consent(db, guest)
    await db.commit()
    await message.answer("Спасибо, номер сохранён.", reply_markup=ReplyKeyboardRemove())
    await continue_registration(message, club, guest)


@router.callback_query(F.data == CONSENT_CALLBACK)
async def consent(callback: CallbackQuery, club: Club, db: AsyncSession) -> None:
    guest = await get_or_create_guest(db, club, callback.from_user)
    if guest.phone is None:
        await callback.answer("Сначала поделитесь номером телефона")
        await continue_registration(callback.message, club, guest)
        return

    await accept_consent(db, guest)
    await db.commit()  # согласие сохраняется, даже если Telegram не примет правку сообщения
    await callback.answer("Готово!")
    if needs_login(club, guest):
        await callback.message.answer(LOGIN_ASK)
        return
    # Сообщение с согласием превращается в приветствие (одно сообщение вместо двух).
    text, markup = welcome_text(club), play_keyboard(callback.bot.id)
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        # Не смогли отредактировать — пришлём приветствие отдельно.
        await callback.message.answer(text, reply_markup=markup)


@router.message(Command("rules"))
async def rules(message: Message, club: Club) -> None:
    await message.answer(rules_text(club), reply_markup=open_keyboard(message.bot.id))


@router.callback_query(F.data == RULES_CALLBACK)
async def rules_button(callback: CallbackQuery, club: Club) -> None:
    await callback.answer()
    await callback.message.answer(rules_text(club), reply_markup=open_keyboard(callback.bot.id))


@router.message(Command("privacy"))
async def privacy(message: Message, club: Club) -> None:
    await message.answer(privacy_text(club), reply_markup=open_keyboard(message.bot.id, "more"))


def forget_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Да, удалить", callback_data=FORGET_YES),
        InlineKeyboardButton(text="Нет", callback_data=FORGET_NO),
    ]])


@router.message(Command("forget"))
async def forget_ask(message: Message, club: Club) -> None:
    """Отзыв согласия: сначала вопрос — удаление необратимо."""
    wait = "" if after_visit(club) else (
        " Если до следующей игры оставалось время, ожидание сохранится — без номера и имени.")
    await message.answer(
        f"Удалить ваши данные в {club_title(club)}?\n\n"
        "Удалятся номер телефона, игры, призы и промокоды — в том числе ещё не полученные. "
        f"Вернуть их будет нельзя.{wait} Чтобы снова участвовать, достаточно нажать /start.",
        reply_markup=forget_keyboard(),
    )


@router.callback_query(F.data == FORGET_NO)
async def forget_no(callback: CallbackQuery) -> None:
    await callback.answer()
    with suppress(TelegramBadRequest):
        await callback.message.edit_text("Хорошо, данные остаются.", reply_markup=open_keyboard(callback.bot.id))


@router.callback_query(F.data == FORGET_YES)
async def forget_yes(callback: CallbackQuery, club: Club, db: AsyncSession) -> None:
    deleted = await forget_guest(db, club, callback.from_user.id)
    await db.commit()  # сначала база, потом Telegram
    await callback.answer()
    text = ("Готово: ваши данные удалены, согласие отозвано. Из резервных копий они исчезнут в течение "
            "14 дней. Чтобы снова участвовать — /start." if deleted else "Данных о вас здесь нет.")
    try:
        await callback.message.edit_text(text)
    except TelegramBadRequest:
        await callback.message.answer(text)


@router.message()
async def fallback(message: Message, club: Club, db: AsyncSession) -> None:
    guest = await get_or_create_guest(db, club, message.from_user)
    if is_registered(guest) and needs_login(club, guest) and message.text:
        # ПК-клуб: ждём логин — любое сообщение после регистрации и есть логин.
        try:
            login = await set_login(db, guest, message.text)
        except ValueError as e:
            await message.answer(f"{e}. Напишите логин ещё раз.")
            return
        await db.commit()
        await message.answer(f"Логин сохранён: <b>{html.quote(login)}</b>. Изменить его можно в игре: «Ещё».")
        await message.answer(welcome_text(club), reply_markup=play_keyboard(message.bot.id))
        return
    if is_registered(guest) and not needs_login(club, guest):
        await message.answer(f"Нажмите «{OPEN_APP}» — там игры {profile_of(club).genitive}.",
                             reply_markup=play_keyboard(message.bot.id))
    else:
        await continue_registration(message, club, guest)
