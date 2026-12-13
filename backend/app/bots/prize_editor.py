"""Бот клуба → «🎁 Призы и шансы»: редактор для суперадмина клуба и владельца платформы.

Роутер подключён раньше админского: пока идёт ввод, текст вроде «ANDREW» — это название
приза, а не промокод. Кнопка меню или команда выводит из ввода.
Права проверяются на сервере при каждом действии; логика — в app/services/prizes.py.
"""

from contextlib import suppress

from aiogram import F, Router, html
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.admin import (
    BRAND_BUTTON,
    CANCEL_BUTTON,
    ENTER_BUTTON,
    GAMES_BUTTON,
    GUESTS_BUTTON,
    OLD_GAMES_BUTTON,
    PRIZES_BUTTON,
    STAFF_BUTTON,
    TODAY_BUTTON,
    IsStaff,
    edit_or_answer,
)
from app.bots.images import read_image
from app.config import get_settings
from app.models import Club, GameType, PrizeOption
from app.platform_bot.setup import platform_bot
from app.services import clubs
from app.services import visits
from app.services.business import after_visit, profile_of, visit_words
from app.services import prizes as prize_service
from app.services.branding import BrandingError
from app.services.prizes import PrizeError, PrizeNotFound
from app.services.staff import Person, Role, can_edit_prizes
from app.services.wheel import GAME_ICONS, GAME_TITLES, GAMES

PREFIX = "pz:"
LIST = "pz:list"
ADD = "pz:add"          # приз с промокодом
ADD_EMPTY = "pz:empty"  # пустой сектор
# Кнопки старых сообщений, где у каждой игры был свой список: ведут в общий.
OLD_LIST = "pz:l:"
OLD_ADD = "pz:a:"
OLD_EMPTY = "pz:e:"
GAMES_VIEW = "pz:g"
GAME_TOGGLE = "pz:on:"
GAME_LIMIT = "pz:cd:"
CLUB_COOLDOWNS = [(24 * 3600, "1 день"), (3 * 24 * 3600, "3 дня"), (7 * 24 * 3600, "7 дней"),
                  (30 * 24 * 3600, "30 дней")]
CARD = "pz:c:"
EDIT_TITLE = "pz:t:"
EDIT_WEIGHT = "pz:w:"
EDIT_TTL = "pz:d:"
OFF_ASK = "pz:o:"
OFF_YES = "pz:y:"
IMAGE = "pz:i:"
IMAGE_DEL = "pz:x:"

# «Игры и призы» открывается и кнопками прежних клавиатур («🎮 Игры», «🎁 Призы и шансы»).
OPEN_BUTTONS = {GAMES_BUTTON, OLD_GAMES_BUTTON, PRIZES_BUTTON}
MENU_BUTTONS = {ENTER_BUTTON, TODAY_BUTTON, GUESTS_BUTTON, STAFF_BUTTON, BRAND_BUTTON, CANCEL_BUTTON, *OPEN_BUTTONS}


def parse_game(raw: str) -> GameType:
    try:
        return GameType(raw)
    except ValueError:
        raise PrizeNotFound from None


class PrizeEdit(StatesGroup):
    title = State()
    weight = State()
    ttl = State()
    image = State()
    new_prize = State()  # одно сообщение: эмодзи, название и шанс


class CanEdit(BaseFilter):
    async def __call__(self, event, role: Role) -> bool:
        return can_edit_prizes(role)


class CannotEdit(BaseFilter):
    async def __call__(self, event, role: Role) -> bool:
        return not can_edit_prizes(role)


def is_input(text: str | None) -> bool:
    """Текст — ввод, а не кнопка меню и не команда. None — прислали не текст (фото, стикер)."""
    return text is not None and text not in MENU_BUTTONS and not text.startswith("/")


INPUT = (F.text.func(is_input), CanEdit())

router = Router(name="prize-editor")
router.message.filter(F.chat.type == "private", IsStaff())
router.callback_query.filter(IsStaff())


def button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


# --- Экраны ----------------------------------------------------------------------------------


async def list_view(db: AsyncSession, club: Club) -> tuple[str, InlineKeyboardMarkup]:
    prizes = await clubs.active_prizes(db, club)
    lines = ["🎁 <b>Призы и шансы</b>", f"{html.quote(club.name)} · общие для всех игр", ""]
    for p in prizes:
        kind = " (пустой)" if p.is_empty else ""
        mark = prize_service.RARITY_MARKS[prize_service.rarity(p, prizes)]
        lines.append(f"{mark} {html.quote(prize_service.label(p))}{kind} — {prize_service.chance(p, prizes)}")
    if not prizes:
        lines.append("Призов пока нет.")
    if notes := prize_service.warnings(prizes):
        lines += ["", *notes]
    lines += ["", "Гости не видят шансы, только цвет приза: 🔴 очень редкий (до 5%), 🔵 редкий (до 20%), "
              "🟢 обычный.", "Нажмите на приз, чтобы изменить. Новые настройки действуют на следующие игры."]
    rows = [[button(f"{prize_service.label(p)} · {prize_service.chance(p, prizes)}"[:60], f"{CARD}{p.id}")]
             for p in prizes]
    rows.append([button("➕ Приз", ADD), button("➕ Пустой", ADD_EMPTY)])
    rows.append([button("⬅️ К играм", GAMES_VIEW)])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def card_view(db: AsyncSession, club: Club, prize: PrizeOption) -> tuple[str, InlineKeyboardMarkup]:
    prizes = await clubs.active_prizes(db, club)
    level = prize_service.rarity(prize, prizes)
    lines = [
        f"🎁 <b>{html.quote(prize_service.label(prize))}</b>",
        "",
        f"Тип: {'пустой' if prize.is_empty else 'приз с промокодом'}",
        f"Шанс: {prize.weight} (сейчас {prize_service.chance(prize, prizes)})",
        f"Цвет для гостей: {prize_service.RARITY_MARKS[level]} {prize_service.RARITY_TITLES[level]}",
    ]
    if not prize.is_empty:
        lines.append(f"Срок промокода: {prize.ttl_days} дн.")
    rows = [[button("✏️ Название", f"{EDIT_TITLE}{prize.id}"), button("🎯 Шанс", f"{EDIT_WEIGHT}{prize.id}")]]
    if not prize.is_empty:
        lines.append(f"Картинка: {'своя' if prize.image else 'стандартный значок'}")
        rows.append([button("⏳ Срок промокода", f"{EDIT_TTL}{prize.id}"), button("🖼 Картинка", f"{IMAGE}{prize.id}")])
    rows.append([button("🚫 Выключить", f"{OFF_ASK}{prize.id}")])
    rows.append([button("⬅️ К списку", LIST)])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def notify_platform(club: Club, role: Role, user: User, change: str) -> None:
    """Сообщает владельцу платформы в пульт о важной правке заведения. Сбой не отменяет сохранённое.

    Только то, что влияет на выдачу призов: призы (новый, выключен, название, шанс, срок промокода)
    и лимит игр. Об оформлении, картинках и включении игр не сообщаем (решение владельца 2026-12-10).
    """
    bot = platform_bot()
    if bot is None or role == Role.PLATFORM_OWNER:
        return
    who = Person(user.id, user.first_name, user.username).title()
    text = (f"🎁 Заведение {html.bold(html.quote(club.name))} изменило игры и призы\n"
            f"Кто: {html.quote(who)}\nЧто: {html.quote(change)}")
    for owner_id in get_settings().owner_ids:
        with suppress(Exception):  # владелец мог ещё не писать пульту
            await bot.send_message(owner_id, text)


def parse_id(data: str, prefix: str) -> int:
    raw = data.removeprefix(prefix)
    if not (raw.isascii() and raw.isdigit()) or len(raw) > 19:
        raise PrizeNotFound
    return int(raw)


# --- Выход из ввода и права (раньше остальных обработчиков) ------------------------------------


@router.message(StateFilter(PrizeEdit), F.text)
async def leave_input(message: Message, state: FSMContext, role: Role) -> None:
    if is_input(message.text) and can_edit_prizes(role):
        raise SkipHandler
    await state.clear()
    if (message.text.split() or [""])[0].split("@")[0] == "/cancel":
        await message.answer("Отменено. Призы не изменены.")
        return
    raise SkipHandler  # кнопка меню или команда — пусть выполнится как обычно


@router.callback_query(F.data.startswith(PREFIX), CannotEdit())
async def denied(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Призы может менять только суперадмин", show_alert=True)


@router.message(F.text.in_(OPEN_BUTTONS), CannotEdit())
async def denied_menu(message: Message) -> None:
    await message.answer("Игры, призы и шансы доступны суперадмину.")


# --- Просмотр --------------------------------------------------------------------------------


@router.callback_query(F.data.func(lambda d: d == LIST or d.startswith(OLD_LIST)))
async def show_list(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    text, markup = await list_view(db, club)
    await edit_or_answer(callback, text, markup)


async def not_found(callback: CallbackQuery, club: Club, db: AsyncSession, error: PrizeError) -> None:
    with suppress(TelegramAPIError):
        await callback.answer(str(error), show_alert=True)
    if isinstance(error, PrizeNotFound):
        text, markup = await list_view(db, club)
        with suppress(TelegramAPIError):
            await callback.message.edit_text(text, reply_markup=markup)


@router.callback_query(F.data.startswith(CARD))
async def show_card(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    try:
        prize = await prize_service.get_active(db, club, parse_id(callback.data, CARD))
    except PrizeError as e:
        await not_found(callback, club, db, e)
        return
    text, markup = await card_view(db, club, prize)
    await edit_or_answer(callback, text, markup)


# --- Изменение ------------------------------------------------------------------------------


async def ask_value(
    callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext,
    prefix: str, target: State, question: str,
) -> None:
    try:
        prize = await prize_service.get_active(db, club, parse_id(callback.data, prefix))
    except PrizeError as e:
        await not_found(callback, club, db, e)
        return
    await state.set_state(target)
    await state.update_data(prize_id=prize.id)
    with suppress(TelegramAPIError):
        await callback.answer()
    await callback.message.answer(
        f"{html.quote(prize_service.label(prize))}\n\n{question}\n/cancel — отменить.")


@router.callback_query(F.data.startswith(EDIT_TITLE))
async def ask_title(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await ask_value(callback, club, db, state, EDIT_TITLE, PrizeEdit.title,
                    "Отправьте новое название, можно с эмодзи: <code>🎮 2 часа игры</code>.")


@router.callback_query(F.data.startswith(EDIT_WEIGHT))
async def ask_weight(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await ask_value(callback, club, db, state, EDIT_WEIGHT, PrizeEdit.weight,
                    "Отправьте новый шанс числом, например <code>20</code>. "
                    "Удобно, когда сумма всех шансов равна 100.")


@router.callback_query(F.data.startswith(EDIT_TTL))
async def ask_ttl(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await ask_value(callback, club, db, state, EDIT_TTL, PrizeEdit.ttl,
                    "Сколько дней действует промокод? Например, <code>14</code>. Выданные коды не изменятся.")


async def apply_edit(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role, action) -> None:
    data = await state.get_data()
    try:
        prize, change = await action(db, club, data["prize_id"], message.text)
    except PrizeNotFound as e:
        await state.clear()
        await message.answer(f"⛔ {e}")
        return
    except PrizeError as e:
        await message.answer(f"⛔ {e}")  # остаёмся в режиме ввода
        return
    await state.clear()
    await db.commit()  # сначала база, потом Telegram
    text, markup = await card_view(db, club, prize)
    await message.answer(f"✅ Сохранено.\n\n{text}", reply_markup=markup)
    await notify_platform(club, role, message.from_user, change)


@router.message(PrizeEdit.title, *INPUT)
async def save_title(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    await apply_edit(message, club, db, state, role, prize_service.rename)


@router.message(PrizeEdit.weight, *INPUT)
async def save_weight(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    await apply_edit(message, club, db, state, role, prize_service.set_weight)


@router.message(PrizeEdit.ttl, *INPUT)
async def save_ttl(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    await apply_edit(message, club, db, state, role, prize_service.set_ttl)


# --- Картинка приза -------------------------------------------------------------------------


@router.callback_query(F.data.startswith(IMAGE))
async def ask_image(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    try:
        prize = await prize_service.get_active(db, club, parse_id(callback.data, IMAGE))
    except PrizeError as e:
        await not_found(callback, club, db, e)
        return
    if prize.is_empty:
        await callback.answer("У пустого приза картинки нет", show_alert=True)
        return
    await state.set_state(PrizeEdit.image)
    await state.set_data({"prize_id": prize.id})
    rows = [[button("⬅️ К призу", f"{CARD}{prize.id}")]]
    if prize.image:
        rows.insert(0, [button("🗑 Убрать картинку", f"{IMAGE_DEL}{prize.id}")])
    with suppress(TelegramAPIError):
        await callback.answer()
    await callback.message.answer(
        f"🖼 {html.quote(prize_service.label(prize))}\n\nОтправьте картинку приза: квадратную, файлом "
        "(PNG с прозрачностью) или фото, до 5 МБ.\n/cancel — отменить.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.message(PrizeEdit.image, F.photo | F.document, CanEdit())
async def save_image(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    data = await state.get_data()
    try:
        prize, change, old = await prize_service.set_image(db, club, data["prize_id"], await read_image(message))
    except PrizeNotFound as e:
        await state.clear()
        await message.answer(f"⛔ {e}")
        return
    except (PrizeError, BrandingError) as e:
        await message.answer(f"⛔ {html.quote(str(e).rstrip('.'))}. Отправьте ещё раз или /cancel.")
        return
    await state.clear()
    await db.commit()
    prize_service.drop_image(club, old)
    text, markup = await card_view(db, club, prize)
    await message.answer(f"✅ Сохранено.\n\n{text}", reply_markup=markup)
    # Картинка приза — оформление: владельцу платформы не сообщаем (только о важном).


@router.message(PrizeEdit.image, *INPUT)
async def image_expected(message: Message) -> None:
    await message.answer("Жду картинку: фото или файл JPG, PNG, WebP. /cancel — отменить.")


@router.callback_query(F.data.startswith(IMAGE_DEL))
async def delete_image(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    await state.clear()
    try:
        prize, change, old = await prize_service.remove_image(db, club, parse_id(callback.data, IMAGE_DEL))
    except PrizeError as e:
        await not_found(callback, club, db, e)
        return
    await db.commit()
    prize_service.drop_image(club, old)
    text, markup = await card_view(db, club, prize)
    await edit_or_answer(callback, f"✅ Картинка убрана.\n\n{text}", markup)


# --- Выключение ------------------------------------------------------------------------------


@router.callback_query(F.data.startswith(OFF_ASK))
async def ask_off(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    try:
        prize = await prize_service.get_active(db, club, parse_id(callback.data, OFF_ASK))
    except PrizeError as e:
        await not_found(callback, club, db, e)
        return
    markup = InlineKeyboardMarkup(inline_keyboard=[[
        button("🚫 Да, выключить", f"{OFF_YES}{prize.id}"), button("⬅️ Нет", f"{CARD}{prize.id}")]])
    await edit_or_answer(
        callback,
        f"Выключить «{html.quote(prize_service.label(prize))}»?\n\n"
        "Приз исчезнет из всех игр. Уже выданные промокоды останутся действительными.",
        markup,
    )


@router.callback_query(F.data.startswith(OFF_YES))
async def confirm_off(callback: CallbackQuery, club: Club, db: AsyncSession, role: Role) -> None:
    try:
        _, change = await prize_service.disable(db, club, parse_id(callback.data, OFF_YES))
    except PrizeError as e:
        await not_found(callback, club, db, e)
        return
    await db.commit()
    text, markup = await list_view(db, club)
    await edit_or_answer(callback, f"✅ Сектор выключен.\n\n{text}", markup)
    await notify_platform(club, role, callback.from_user, change)


# --- Новый приз ------------------------------------------------------------------------------


@router.callback_query(F.data.func(lambda d: d in (ADD, ADD_EMPTY) or d.startswith((OLD_ADD, OLD_EMPTY))))
async def add_start(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    """«➕ Приз» / «➕ Пустой» → одно сообщение с названием и шансом. Срок промокода — 14 дней,
    его можно поменять в карточке приза."""
    prizes = await clubs.active_prizes(db, club)
    if len(prizes) >= prize_service.MAX_SECTORS:
        await callback.answer(f"Можно не больше {prize_service.MAX_SECTORS} призов", show_alert=True)
        return
    empty = callback.data == ADD_EMPTY or callback.data.startswith(OLD_EMPTY)
    await state.set_state(PrizeEdit.new_prize)
    await state.update_data(empty=empty)
    with suppress(TelegramAPIError):
        await callback.answer()
    hint = prize_service.total_hint(prizes)
    if empty:
        ask = prize_service.EMPTY_ASK
        other = button("🎁 Добавить приз с промокодом", ADD)
    else:
        other = button("😔 Добавить пустой приз", ADD_EMPTY)
        sample = html.quote(profile_of(club).prize_example)
        ask = (f"Отправьте приз и шанс одним сообщением, например <code>{sample} 20</code>. "
               f"Промокод будет действовать {prize_service.DEFAULT_TTL_DAYS} дней — срок можно поменять в карточке приза.")
    await callback.message.answer(f"Приз появится во всех играх.\n\n{ask}\n{hint}\n/cancel — отменить.",
                                  reply_markup=InlineKeyboardMarkup(inline_keyboard=[[other]]))


@router.message(PrizeEdit.new_prize, *INPUT)
async def add_prize(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    data = await state.get_data()
    try:
        emoji, title, weight = prize_service.parse_new_prize(message.text, data.get("empty", False),
                                                             profile_of(club).prize_example)
    except PrizeError as e:
        await message.answer(f"⛔ {e}")  # остаёмся в режиме ввода
        return
    await state.clear()
    try:
        _, change = await prize_service.create(db, club, emoji, title, weight, data.get("empty", False))
    except PrizeError as e:
        await message.answer(f"⛔ {e}")
        return
    await db.commit()
    text, markup = await list_view(db, club)
    await message.answer(f"✅ Добавлено.\n\n{text}", reply_markup=markup)
    await notify_platform(club, role, message.from_user, change)


# --- Игры: включение и лимит -----------------------------------------------------------------


async def games_view(db: AsyncSession, club: Club) -> tuple[str, InlineKeyboardMarkup]:
    configs = await clubs.game_configs(db, club)
    count = len(await clubs.active_prizes(db, club))
    days = club.cooldown_seconds / 86400
    period = f"{days:g} дн." if days >= 1 else f"{club.cooldown_seconds} с"
    lines = [f"🎮 <b>Игры и призы</b> · {html.quote(club.name)}", ""]
    rows = []
    for game in GAMES:
        enabled = configs[game].enabled
        lines.append(f"{GAME_ICONS[game]} {GAME_TITLES[game]}: {'✅ включена' if enabled else '⛔ выключена'}")
        rows.append([button(f"{GAME_ICONS[game]} {GAME_TITLES[game]}: {'выключить' if enabled else 'включить'}",
                            f"{GAME_TOGGLE}{game.value}")])
    rows.append([button(f"🎁 Призы ({count})", LIST)])
    if after_visit(club):
        lines += ["", f"🎁 Призов: {count} — общие для всех игр",
                  f"{profile_of(club).icon} Игра — после {visit_words(club).gen}: отсканируйте QR гостя кнопкой «📷 Сканировать QR», "
                  f"и у него появится одна попытка (действует {visits.CREDIT_TTL_DAYS} дней).",
                  "", "Игру можно включить, когда есть хотя бы один приз с промокодом."]
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)
    rows.append([button(f"{'✓ ' if club.cooldown_seconds == s else ''}{label}", f"{GAME_LIMIT}{s}")
                 for s, label in CLUB_COOLDOWNS])
    lines += ["", f"🎁 Призов: {count} — общие для всех игр",
              f"⏱ Лимит: одна игра раз в {period}",
              "", "Гость выбирает любую игру, после неё остальные ждут вместе с ней. Нижние кнопки — "
              "как часто можно играть. Игру можно включить, когда есть хотя бы один приз с промокодом."]
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text.in_(OPEN_BUTTONS))
async def open_games(message: Message, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    text, markup = await games_view(db, club)
    await db.commit()  # могли дописаться недостающие настройки
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == GAMES_VIEW)
async def show_games(callback: CallbackQuery, club: Club, db: AsyncSession) -> None:
    text, markup = await games_view(db, club)
    await db.commit()
    await edit_or_answer(callback, text, markup)


@router.callback_query(F.data.startswith(GAME_TOGGLE))
async def toggle_game(callback: CallbackQuery, club: Club, db: AsyncSession, role: Role) -> None:
    try:
        game = parse_game(callback.data.removeprefix(GAME_TOGGLE))
        config = (await clubs.game_configs(db, club))[game]
        await clubs.set_game_enabled(db, club, game, not config.enabled)
    except (PrizeError, clubs.GameSettingError) as e:
        with suppress(TelegramAPIError):
            await callback.answer(str(e), show_alert=True)
        return
    await db.commit()
    text, markup = await games_view(db, club)
    await edit_or_answer(callback, text, markup)
    # Владельцу платформы не сообщаем: хотя бы одна игра всегда остаётся включённой.


@router.callback_query(F.data.startswith(GAME_LIMIT))
async def set_game_limit(callback: CallbackQuery, club: Club, db: AsyncSession, role: Role) -> None:
    allowed = {str(s): s for s, _ in CLUB_COOLDOWNS}
    seconds = allowed.get(callback.data.removeprefix(GAME_LIMIT))
    if seconds is None:  # в том числе «pz:cd:<игра>:<секунды>» из старых сообщений
        await callback.answer("Кнопка устарела: лимит теперь один на все игры. Откройте «🎮 Игры и призы» заново.",
                              show_alert=True)
        return
    await clubs.set_cooldown(db, club, seconds)
    await db.commit()
    text, markup = await games_view(db, club)
    await edit_or_answer(callback, text, markup)
    await notify_platform(club, role, callback.from_user,
                          f"лимит на все игры: раз в {seconds // 86400} дн.")


@router.callback_query(F.data.startswith(PREFIX))
async def stale_button(callback: CallbackQuery) -> None:
    await callback.answer("Кнопка устарела. Откройте «🎁 Призы и шансы» заново.", show_alert=True)
