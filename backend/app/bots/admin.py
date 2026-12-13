"""Админ-панель в боте клуба: промокоды и сотрудники.

Видна владельцам платформы (во всех ботах) и сотрудникам этого клуба.
Роль одного клуба в другом не действует: фильтр проверяет роль в текущем клубе.
Кнопки зависят от роли, а права заново проверяются на сервере при каждом действии
(см. app/services/staff.py).

Промокод можно ввести текстом или отсканировать: кнопка «📷 Сканировать QR»
открывает Mini App в режиме сканера, он отправляет код боту через web_app_data.
"""

from contextlib import suppress

from aiogram import Bot, F, Router, html
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    KeyboardButtonRequestUsers,
    Message,
    ReplyKeyboardMarkup,
    TelegramObject,
    WebAppInfo,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.notify import local_datetime
from app.bots.setup import open_keyboard, reset_commands
from app.config import get_settings
from app.models import Club, ClubStaff, ClubStatus, RedemptionResult, StaffRole
from app.bots.handlers import play_keyboard
from app.services import guest_list, stats, visits
from app.services.business import after_visit, club_login, profile_of, visit_words
from app.services.guests import is_registered
from app.services.redemption import FAILED_WINDOW, Outcome, check_code, normalize_code, redeem_code
from app.services.wheel import GAME_ICONS
from app.services.staff import (
    ROLE_TITLES,
    Person,
    Role,
    StaffError,
    add_admin,
    assign_superadmin,
    can_assign_superadmin,
    can_edit_branding,
    can_edit_prizes,
    can_manage_admins,
    display_name,
    list_staff,
    remove_staff,
    role_in_club,
)

REDEEM_PREFIX = "redeem:"
SCAN_BUTTON = "📷 Сканировать QR"
STAFF_BUTTON = "👥 Сотрудники"
TODAY_BUTTON = "📋 Сегодня"
GUESTS_BUTTON = "🙋 Гости"
GAMES_BUTTON = "🎮 Игры и призы"
BRAND_BUTTON = "🎨 Оформление"
CANCEL_BUTTON = "⬅️ Отмена"
# Кнопки прежних клавиатур: у сотрудников они остаются на экране, пока не открыт /admin заново.
ENTER_BUTTON = "⌨️ Ввести код"
PRIZES_BUTTON = "🎁 Призы и шансы"
OLD_GAMES_BUTTON = "🎮 Игры"
NEXT_CALLBACK = "admin:next"
ADD_ADMIN_CALLBACK = "staff:add"
GUESTS_PAGE = "g:list:"
GUEST_CARD = "g:card:"
GUEST_FIND = "g:find"
# Визит гостя (барбершоп): v:ok:<guest_id> — начислить попытку, v:r:<CODE> — погасить приз
# с экрана гостя, v:no — кнопка «Отмена» старых сообщений.
VISIT_OK = "v:ok:"
VISIT_REDEEM = "v:r:"
VISIT_NO = "v:no"
VISIT_CODES_SHOWN = 5


class GuestSearch(StatesGroup):
    query = State()
ADD_ADMIN_BUTTON = "➕ Добавить админа"
SUPERADMIN_BUTTON = "👑 Назначить суперадмина"
REMOVE_PREFIX = "staff:rm:"

# request_id для встроенного выбора пользователя Telegram.
PICK_ADMIN = 1
PICK_SUPERADMIN = 2


class IsStaff(BaseFilter):
    """Пропускает владельцев платформы и сотрудников текущего клуба; передаёт role в обработчик."""

    async def __call__(self, event: TelegramObject, club: Club, db: AsyncSession) -> bool | dict:
        user = getattr(event, "from_user", None)
        if user is None:
            return False
        role = await role_in_club(db, club, user.id)
        return {"role": role} if role else False


router = Router(name="admin")
router.message.filter(F.chat.type == "private", IsStaff())
router.callback_query.filter(IsStaff())


def _pick_user(text: str, request_id: int) -> KeyboardButton:
    return KeyboardButton(
        text=text,
        request_users=KeyboardButtonRequestUsers(
            request_id=request_id, user_is_bot=False, max_quantity=1,
            request_name=True, request_username=True,
        ),
    )


def admin_keyboard(bot_id: int, role: Role, club: Club | None = None) -> ReplyKeyboardMarkup:
    """Сканер — первой строкой во всю ширину: это 95% работы у кассы. Код можно и просто отправить текстом."""
    scan_url = f"{get_settings().webapp_url_for(bot_id)}&scan=1"
    rows = [[KeyboardButton(text=SCAN_BUTTON, web_app=WebAppInfo(url=scan_url))],
            [KeyboardButton(text=TODAY_BUTTON), KeyboardButton(text=GUESTS_BUTTON)]]
    manage = []
    if can_edit_prizes(role):
        manage.append(KeyboardButton(text=GAMES_BUTTON))
    if can_manage_admins(role):
        manage.append(KeyboardButton(text=STAFF_BUTTON))  # «➕ Добавить админа» — внутри
    if manage:
        rows.append(manage)
    if can_edit_branding(role, club):
        rows.append([KeyboardButton(text=BRAND_BUTTON)])
    if can_assign_superadmin(role):
        rows.append([_pick_user(SUPERADMIN_BUTTON, PICK_SUPERADMIN)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def pick_admin_keyboard() -> ReplyKeyboardMarkup:
    """Временная клавиатура: выбор человека из контактов Telegram работает только кнопкой внизу экрана."""
    return ReplyKeyboardMarkup(
        keyboard=[[_pick_user(ADD_ADMIN_BUTTON, PICK_ADMIN)], [KeyboardButton(text=CANCEL_BUTTON)]],
        resize_keyboard=True, one_time_keyboard=True,
    )


def mask_phone(phone: str | None) -> str:
    return f"…{phone[-4:]}" if phone else "не указан"


def describe(
    outcome: Outcome, club: Club, admin_id: int, redeemer: str | None = None
) -> tuple[str, InlineKeyboardMarkup | None]:
    """Ответ на проверку или погашение. redeemer — имя погасившего (для «уже погашен»)."""
    code = html.code(html.quote(outcome.code))
    if outcome.result == RedemptionResult.RATE_LIMITED:
        minutes = int(FAILED_WINDOW.total_seconds() // 60)
        return (f"⛔ Слишком много неудачных проверок. Подождите до {minutes} минут.", None)
    if outcome.result == RedemptionResult.NOT_FOUND:
        return (f"❌ Промокод {code} не найден", None)

    prize, option, guest = outcome.prize, outcome.option, outcome.guest
    title = f"{option.emoji} {prize.title}" if option.emoji else prize.title
    who = html.quote(guest.first_name or "Гость")
    if guest.username:
        who += f" (@{html.quote(guest.username)})"
    details = (
        f"Приз: {html.bold(html.quote(title))}\n"
        f"Гость: {who}, телефон {mask_phone(guest.phone)}\n"
        + (f"Логин в клубе: {html.code(html.quote(guest.club_login))}\n" if guest.club_login else "") +
        f"Выдан: {local_datetime(prize.created_at, club)}\n"
        f"Действует до: {local_datetime(prize.expires_at, club)}"
    )

    if outcome.result == RedemptionResult.VALID:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Погасить", callback_data=REDEEM_PREFIX + outcome.code)
        ]])
        return (f"🟢 Промокод {code} действителен\n\n{details}", keyboard)
    if outcome.result == RedemptionResult.REDEEMED:
        # Без кнопки «Следующий»: сканер и так всегда внизу экрана.
        return (f"✅ Промокод {code} погашен. Выдайте приз гостю.\n\n{details}", None)
    if outcome.result == RedemptionResult.ALREADY_REDEEMED:
        by = "вами" if prize.redeemed_by == admin_id else html.quote(redeemer or "другим сотрудником")
        return (
            f"⚠️ Промокод {code} уже погашен {local_datetime(prize.redeemed_at, club)} {by}\n\n{details}",
            None,
        )
    return (f"⌛ Промокод {code} истёк\n\n{details}", None)


async def notify_guest_redeemed(bot: Bot, outcome: Outcome, club: Club) -> None:
    try:
        await bot.send_message(
            outcome.guest.telegram_id,
            f"Приз получен: {html.bold(html.quote(outcome.prize.title))}\n\n"  # гостю — без эмодзи
            f"Спасибо, что играете в {html.quote(club.name)}! Новые игры ждут вас в приложении.",
            reply_markup=open_keyboard(bot.id),
        )
    except Exception:  # гость мог заблокировать бота — погашение от этого не отменяется
        pass


# --- Обработчики ----------------------------------------------------------------------


@router.message(Command("admin"))
async def admin_menu(message: Message, club: Club, role: Role) -> None:
    lines = [
        f"🛠 Админ-панель {profile_of(club).genitive} {html.bold(html.quote(club.name))}",
        f"Ваша роль: {ROLE_TITLES[role]}",
        "",
        "Нажмите «📷 Сканировать QR» или просто отправьте промокод сообщением (например, GG-7K3M9Q).",
    ]
    if club.status != ClubStatus.ACTIVE:
        lines[2:2] = ["⏸ <b>Доступ к играм приостановлен владельцем платформы.</b> Гости пока не могут "
                      "играть, уже выданные промокоды можно гасить.", ""]
    if can_edit_prizes(role):
        lines.append("«🎮 Игры и призы» — включить игры, лимиты, призы и шансы.")
    if can_manage_admins(role):
        lines.append("«👥 Сотрудники» — список, добавить и убрать админа.")
    if can_edit_branding(role, club):
        lines.append("«🎨 Оформление» — палитра, логотип и префикс промокодов.")
    if can_assign_superadmin(role):
        lines.append("«👑 Назначить суперадмина» — он может быть только один, прежний станет админом.")
    await message.answer("\n".join(lines), reply_markup=admin_keyboard(message.bot.id, role, club))


@router.message(F.text == ENTER_BUTTON)
async def ask_code(message: Message, club: Club, role: Role) -> None:
    """Кнопка старой клавиатуры: подсказка и сразу новая клавиатура."""
    await message.answer("Отправьте промокод сообщением, например GG-7K3M9Q.",
                         reply_markup=admin_keyboard(message.bot.id, role, club))


async def redeemer_name(db: AsyncSession, club: Club, outcome: Outcome) -> str | None:
    if outcome.result != RedemptionResult.ALREADY_REDEEMED:
        return None
    return await display_name(db, club, outcome.prize.redeemed_by)


async def _check_and_reply(message: Message, club: Club, db: AsyncSession, raw: str) -> None:
    outcome = await check_code(db, club, message.from_user.id, raw)
    text, keyboard = describe(outcome, club, message.from_user.id, await redeemer_name(db, club, outcome))
    await message.answer(text, reply_markup=keyboard)


# --- Гости клуба ---------------------------------------------------------------------------
# Обработчик поиска объявлен раньше распознавания промокода: в режиме поиска текст вроде
# «ANDREW» — это имя, а не код.


def guest_button(row: guest_list.GuestRow, page: int, club: Club | None = None) -> InlineKeyboardButton:
    g = row.guest
    icon, _ = guest_list.status(g, club)
    name = g.first_name or (f"@{g.username}" if g.username else f"id {g.telegram_id}")
    extra = f" · 🎮{row.spins}" + (f" · 🎁{row.active_codes}" if row.active_codes else "")
    return InlineKeyboardButton(text=f"{icon} {name}{extra}"[:60], callback_data=f"{GUEST_CARD}{g.id}:{page}")


async def guests_view(db: AsyncSession, club: Club, number: int) -> tuple[str, InlineKeyboardMarkup]:
    s = await guest_list.summary(db, club)
    rows, pages = await guest_list.page(db, club, number)
    number = min(max(number, 0), pages - 1)
    text = (
        f"🙋 <b>Гости</b> {profile_of(club).genitive} {html.quote(club.name)}\n\n"
        f"Всего: {s['total']} · регистрация завершена: {s['registered']} · "
        f"с активными призами: {s['with_prizes']}\n\n"
        "✅ — зарегистрирован, 📱 — нет номера, 📜 — правила не приняты"
        + (", 🔑 — нет логина в клубе" if club_login(club) else "") + ". 🎮 — игр,🎁 — активных призов.\n"
        "Нажмите на гостя, чтобы открыть карточку."
    )
    if not rows:
        text += "\n\nГостей пока нет."
    buttons = [[guest_button(r, number, club)] for r in rows]
    nav = []
    if number > 0:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"{GUESTS_PAGE}{number - 1}"))
    if pages > 1:
        nav.append(InlineKeyboardButton(text=f"{number + 1}/{pages}", callback_data=f"{GUESTS_PAGE}{number}"))
    if number < pages - 1:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"{GUESTS_PAGE}{number + 1}"))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton(text="🔎 Найти гостя", callback_data=GUEST_FIND)])
    return text, InlineKeyboardMarkup(inline_keyboard=buttons)


def card_text(club: Club, c: guest_list.GuestCard) -> str:
    g = c.row.guest
    icon, label = guest_list.status(g, club)
    name = html.quote(g.first_name or "Гость")
    if g.username:
        name += f" (@{html.quote(g.username)})"
    if not is_registered(g):
        next_play = "после регистрации"
    elif not c.games_on:
        next_play = "игры выключены"
    else:
        next_play = "сейчас" if c.next_play is None else local_datetime(c.next_play, club)
    lines = [
        f"🙋 <b>{name}</b>",
        "",
        f"Статус: {icon} {label}",
        f"Телефон: {guest_list.masked_phone(g)}",
        *([f"Логин в клубе: {html.code(html.quote(g.club_login)) if g.club_login else '— не указан'}"]
          if club_login(club) else []),
        f"Telegram id: <code>{g.telegram_id}</code>",
        f"Впервые написал боту: {local_datetime(g.created_at, club)}",
        f"Правила приняты: {local_datetime(g.consent_at, club) if g.consent_at else '—'}",
        "",
        f"Игр: {c.row.spins}" + (f" · последняя: {local_datetime(c.row.last_play, club)}" if c.row.last_play else ""),
        (f"Попытка за {visit_words(club).acc}: {'есть, до ' + local_datetime(c.credit.expires_at, club) if c.credit else 'нет'}"
         if after_visit(club) else f"Можно играть: {next_play}"),
        f"Призы: активных {c.row.active_codes} · получено {c.redeemed} · истекло {c.expired}",
    ]
    if c.recent_codes:
        marks = {"active": "🟢", "redeemed": "✅", "expired": "⌛"}
        lines += ["", "Последние промокоды:"]
        for code, st in c.recent_codes:
            when = (f"получен {local_datetime(code.redeemed_at, club)}" if code.redeemed_at
                    else f"до {local_datetime(code.expires_at, club)}")
            lines.append(f"{marks[st]} <code>{code.code}</code> — {html.quote(code.title)}, {when}")
    return "\n".join(lines)


async def edit_or_answer(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    with suppress(TelegramAPIError):  # «message is not modified» при повторном нажатии
        await callback.message.edit_text(text, reply_markup=markup)
    with suppress(TelegramAPIError):
        await callback.answer()


@router.message(F.text == GUESTS_BUTTON)
async def guests(message: Message, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    text, markup = await guests_view(db, club, 0)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith(GUESTS_PAGE))
async def guests_page(callback: CallbackQuery, club: Club, db: AsyncSession) -> None:
    raw = callback.data.removeprefix(GUESTS_PAGE)
    number = int(raw) if raw.isdigit() else 0
    text, markup = await guests_view(db, club, number)
    await edit_or_answer(callback, text, markup)


@router.callback_query(F.data.startswith(GUEST_CARD))
async def guest_card(callback: CallbackQuery, club: Club, db: AsyncSession) -> None:
    try:
        guest_id, page_number = (int(x) for x in callback.data.removeprefix(GUEST_CARD).split(":"))
    except ValueError:
        await callback.answer("Некорректный запрос", show_alert=True)
        return
    c = await guest_list.card(db, club, guest_id)
    if c is None:  # гость другого клуба или уже удалён — одинаковый ответ
        await callback.answer("Гость не найден", show_alert=True)
        return
    rows = [[InlineKeyboardButton(text="⬅️ К списку", callback_data=f"{GUESTS_PAGE}{page_number}")]]
    if after_visit(club) and is_registered(c.row.guest) and c.credit is None:
        rows.insert(0, [InlineKeyboardButton(text=mark_label(club), callback_data=f"{VISIT_OK}{guest_id}")])
    await edit_or_answer(callback, card_text(club, c), InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data == GUEST_FIND)
async def guest_find(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(GuestSearch.query)
    await callback.answer()
    await callback.message.answer("🔎 Отправьте имя, @username или последние цифры номера (от 3).")


@router.message(GuestSearch.query, F.text)
async def guest_search(message: Message, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    rows, more = await guest_list.search(db, club, message.text)
    if not rows:
        await message.answer("Никого не нашлось. Нажмите «🙋 Гости», чтобы открыть список.")
        return
    buttons = [[guest_button(r, 0, club)] for r in rows]
    note = f"\nПоказаны первые {guest_list.SEARCH_LIMIT} — уточните запрос." if more else ""
    await message.answer(f"🔎 Найдено: {len(rows)}{'+' if more else ''}{note}",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.message(F.web_app_data)
async def scanned(message: Message, club: Club, db: AsyncSession) -> None:
    data = message.web_app_data.data
    if visits.is_token(data):
        await ask_visit(message, club, db, data)
        return
    await _check_and_reply(message, club, db, data)


# --- Визит гостя (барбершоп) ----------------------------------------------------------------


def guest_label(guest) -> str:
    name = html.quote(guest.first_name or (f"@{guest.username}" if guest.username else "Гость"))
    return f"{name} ({guest_list.masked_phone(guest)})"


def mark_label(club: Club) -> str:
    """«💈 Отметить визит» в барбершопе, «☕ Отметить покупку» в кофейне."""
    return f"{profile_of(club).icon} Отметить {visit_words(club).acc}"


async def guest_scan_view(db: AsyncSession, club: Club, guest, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    """Один экран по QR гостя: отметить визит (покупку) и погасить его призы — без второго QR."""
    credit = await visits.active_credit(db, guest)
    codes = await visits.active_codes(db, guest)
    per = f"Попытка за {visit_words(club).acc}"
    lines = [note, ""] if note else []
    lines.append(f"{profile_of(club).icon} <b>{guest_label(guest)}</b>")
    lines.append(f"{per}: есть, до {local_datetime(credit.expires_at, club)}" if credit else f"{per}: нет")
    rows = []
    if credit is None:
        rows.append([InlineKeyboardButton(text=mark_label(club), callback_data=f"{VISIT_OK}{guest.id}")])
    if codes:
        lines += ["", "🎁 Призы к погашению:"]
        for code in codes[:VISIT_CODES_SHOWN]:
            lines.append(f"• {html.quote(code.title)} — до {local_datetime(code.expires_at, club)}")
            rows.append([InlineKeyboardButton(text=f"✅ Погасить: {code.title}"[:60],
                                              callback_data=f"{VISIT_REDEEM}{code.code}")])
        if len(codes) > VISIT_CODES_SHOWN:
            lines.append(f"…и ещё {len(codes) - VISIT_CODES_SHOWN} — в «🙋 Гости»")
    else:
        lines += ["", "Призов к погашению нет."]
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def ask_visit(message: Message, club: Club, db: AsyncSession, token: str) -> None:
    """Отсканирован личный QR гостя — экран гостя: визит и его призы."""
    if not after_visit(club):
        await message.answer("Это QR гостя, а не промокод. Здесь игра по времени — отмечать визиты не нужно.")
        return
    guest_id = visits.guest_id_from_token(club, token)
    guest = await visits.find_guest(db, club, guest_id) if guest_id else None
    if guest is None:  # чужой клуб, подделка или удалённый гость — одинаковый ответ
        await message.answer("❌ QR гостя не распознан. Попросите гостя открыть приложение в боте этого заведения.")
        return
    text, markup = await guest_scan_view(db, club, guest)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith(VISIT_REDEEM))
async def visit_redeem(callback: CallbackQuery, club: Club, db: AsyncSession) -> None:
    """«✅ Погасить» на экране гостя: гасим и показываем экран заново — визит можно отметить следом."""
    outcome = await redeem_code(db, club, callback.from_user.id, callback.data.removeprefix(VISIT_REDEEM))
    await db.commit()  # погашение сохраняется до ответа Telegram
    if outcome.guest is None:  # код другого клуба или ограничение проверок
        text = ("Слишком много неудачных проверок. Подождите несколько минут."
                if outcome.result == RedemptionResult.RATE_LIMITED else "Промокод не найден")
        with suppress(TelegramAPIError):
            await callback.answer(text, show_alert=True)
        return
    redeemed = outcome.result == RedemptionResult.REDEEMED
    title = html.quote(outcome.prize.title)
    note = (f"✅ Погашено: {title}. Выдайте приз гостю." if redeemed
            else f"⚠️ Не погашено: {title} — уже погашен или истёк.")
    text, markup = await guest_scan_view(db, club, outcome.guest, note)
    with suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup)
    with suppress(TelegramAPIError):
        await callback.answer("Погашено" if redeemed else "Не удалось погасить")
    if redeemed:
        await notify_guest_redeemed(callback.bot, outcome, club)


@router.callback_query(F.data == VISIT_NO)
async def visit_cancel(callback: CallbackQuery) -> None:
    with suppress(TelegramAPIError):
        await callback.message.edit_text("Визит не отмечен.")
    with suppress(TelegramAPIError):
        await callback.answer()


@router.callback_query(F.data.startswith(VISIT_OK))
async def visit_grant(callback: CallbackQuery, club: Club, db: AsyncSession) -> None:
    raw = callback.data.removeprefix(VISIT_OK)
    if not after_visit(club) or not raw.isdigit():
        await callback.answer("Здесь игра по времени — отмечать визиты не нужно", show_alert=True)
        return
    try:
        guest, credit = await visits.grant(db, club, int(raw), callback.from_user.id)
    except visits.VisitError as e:
        await callback.answer(str(e), show_alert=True)
        return
    # Сначала сохраняем попытку, потом говорим с Telegram: сбой ответа её не отменит.
    await db.commit()
    text, markup = await guest_scan_view(db, club, guest, f"✅ {visit_words(club).marked}. Гостю отправлено сообщение.")
    with suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup)
    with suppress(TelegramAPIError):
        await callback.answer("Попытка начислена")
    await notify_guest_credit(callback.bot, guest, club, credit)


async def notify_guest_credit(bot: Bot, guest, club: Club, credit) -> None:
    """Гостю — без эмодзи. Гость мог заблокировать бота — попытка от этого не пропадает."""
    try:
        await bot.send_message(
            guest.telegram_id,
            f"Спасибо за {visit_words(club).acc} в {html.quote(club.name)}!\n\n"
            f"Вам доступна игра — нажмите «Открыть приложение». Попытка действует до "
            f"{local_datetime(credit.expires_at, club)}.",
            reply_markup=play_keyboard(bot.id),
        )
    except Exception:
        pass


@router.message(F.text.func(lambda t: normalize_code(t) is not None))
async def typed_code(message: Message, club: Club, db: AsyncSession) -> None:
    await _check_and_reply(message, club, db, message.text)


@router.callback_query(F.data.startswith(REDEEM_PREFIX))
async def redeem(callback: CallbackQuery, club: Club, db: AsyncSession) -> None:
    raw = callback.data.removeprefix(REDEEM_PREFIX)
    outcome = await redeem_code(db, club, callback.from_user.id, raw)
    # Сначала фиксируем погашение и журнал, потом говорим с Telegram: если ответ
    # не дойдёт (например, «query is too old»), погашение всё равно останется в базе.
    await db.commit()
    text, keyboard = describe(outcome, club, callback.from_user.id, await redeemer_name(db, club, outcome))
    redeemed = outcome.result == RedemptionResult.REDEEMED
    with suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=keyboard)
    with suppress(TelegramAPIError):
        await callback.answer("Погашено" if redeemed else "Не удалось погасить")
    if redeemed:
        await notify_guest_redeemed(callback.bot, outcome, club)


@router.callback_query(F.data == NEXT_CALLBACK)
async def next_code(callback: CallbackQuery, club: Club, role: Role) -> None:
    await callback.answer()
    await callback.message.answer(
        "Отправьте следующий промокод сообщением или нажмите «📷 Сканировать QR».",
        reply_markup=admin_keyboard(callback.bot.id, role, club),
    )


@router.message(F.text == TODAY_BUTTON)
async def today_summary(message: Message, club: Club, db: AsyncSession) -> None:
    s = await stats.today(db, club)
    lines = [
        f"📋 <b>Сегодня</b> в {html.quote(club.name)}",
        "",
        f"🎮 Игр: {s.spins}" + (
            " (" + " · ".join(f"{GAME_ICONS[g]} {n}" for g, n in sorted(s.by_game.items())) + ")"
            if len(s.by_game) > 1 else ""),
        f"🎁 Выдано промокодов: {s.codes_issued}",
        f"✅ Погашено: {s.redeemed}",
        f"🙋 Новых гостей: {s.new_guests}",
    ]
    if after_visit(club):
        v = visit_words(club)
        lines.insert(2, f"{profile_of(club).icon} Отмечено {v.many}: {await visits.visits_today(db, club)}")
        by_staff = await visits.visits_by_staff(db, club, stats.day_start_utc(club))
        if by_staff:
            lines += ["", "Кто отмечал:"]
            for telegram_id, n in by_staff:
                lines.append(f"• {html.quote(await display_name(db, club, telegram_id))} — {n}")
        total, guests, returning = await visits.return_stats(db, club)
        if guests:
            lines += ["", f"За {visits.RETURN_WINDOW_DAYS} дней: {v.many} {total}, гостей {guests}, "
                          f"из них пришли снова {returning} ({round(100 * returning / guests)}%)"]
    if s.redeemed_by:
        lines += ["", "Кто гасил:"]
        for telegram_id, n in s.redeemed_by.most_common():
            lines.append(f"• {html.quote(await display_name(db, club, telegram_id))} — {n}")
    if s.failed_checks:
        lines += ["", f"❌ Проверок с неверным кодом: {s.failed_checks}"]
    await message.answer("\n".join(lines))


# --- Сотрудники -------------------------------------------------------------------------


def staff_text_and_keyboard(club: Club, staff: list[ClubStaff], role: Role, actor_id: int):
    add = [InlineKeyboardButton(text="➕ Добавить админа", callback_data=ADD_ADMIN_CALLBACK)]
    if not staff:
        markup = InlineKeyboardMarkup(inline_keyboard=[add]) if can_manage_admins(role) else None
        return f"В {html.quote(club.name)} пока нет сотрудников.", markup
    lines, buttons = [f"👥 Сотрудники {profile_of(club).genitive} {html.bold(html.quote(club.name))}", ""], []
    for s in staff:
        person = Person(s.telegram_id, s.first_name, s.username)
        is_owner = s.role == StaffRole.OWNER
        lines.append(f"{'👑' if is_owner else '🔑'} {html.quote(person.title())} — "
                     f"{'суперадмин' if is_owner else 'админ'}")
        removable = (can_assign_superadmin(role) if is_owner else can_manage_admins(role)) and (
            s.telegram_id != actor_id or role == Role.PLATFORM_OWNER
        )
        if removable:
            buttons.append([InlineKeyboardButton(
                text=f"Убрать: {person.first_name or s.telegram_id}",
                callback_data=f"{REMOVE_PREFIX}{s.telegram_id}",
            )])
    if can_manage_admins(role):
        buttons.append(add)
    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None
    return "\n".join(lines), keyboard


@router.callback_query(F.data == ADD_ADMIN_CALLBACK)
async def ask_new_admin(callback: CallbackQuery, role: Role) -> None:
    if not can_manage_admins(role):
        await callback.answer("Добавлять админов может суперадмин", show_alert=True)
        return
    with suppress(TelegramAPIError):
        await callback.answer()
    await callback.message.answer(
        "Нажмите «➕ Добавить админа» внизу и выберите человека из контактов Telegram.",
        reply_markup=pick_admin_keyboard(),
    )


@router.message(F.text == CANCEL_BUTTON)
async def cancel_pick(message: Message, club: Club, role: Role) -> None:
    await message.answer("Хорошо, никого не добавляем.", reply_markup=admin_keyboard(message.bot.id, role, club))


@router.message(F.text == STAFF_BUTTON)
async def show_staff(message: Message, club: Club, db: AsyncSession, role: Role) -> None:
    if not can_manage_admins(role):
        await message.answer("Список сотрудников доступен суперадмину.")
        return
    text, keyboard = staff_text_and_keyboard(club, await list_staff(db, club), role, message.from_user.id)
    await message.answer(text, reply_markup=keyboard)


async def greet_new_staff(bot: Bot, club: Club, telegram_id: int, title: str) -> None:
    url = f"{get_settings().webapp_url_for(bot.id)}&tab=admin"
    try:
        await bot.send_message(
            telegram_id,
            f"Вас назначили: {title} {profile_of(club).genitive} {html.bold(html.quote(club.name))}.\n"
            "Касса, гости и настройки — в приложении, во вкладке «Админ».",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="Открыть приложение", web_app=WebAppInfo(url=url))]]),
        )
    except Exception:  # человек ещё не писал боту — откроет приложение кнопкой «Открыть приложение»
        pass


@router.message(F.users_shared)
async def user_picked(message: Message, club: Club, db: AsyncSession, role: Role) -> None:
    shared = message.users_shared
    if not shared.users:
        return
    user = shared.users[0]
    person = Person(user.user_id, user.first_name, user.username)
    try:
        if shared.request_id == PICK_SUPERADMIN:
            _, previous = await assign_superadmin(db, club, role, person)
            text = f"👑 {html.quote(person.title())} — суперадмин {profile_of(club).genitive} {html.quote(club.name)}."
            if previous is not None:
                text += f"\nПрежний суперадмин ({html.quote(Person(previous.telegram_id, previous.first_name, previous.username).title())}) теперь админ."
            await message.answer(text)
            await greet_new_staff(message.bot, club, person.telegram_id, "суперадмин")
        elif shared.request_id == PICK_ADMIN:
            await add_admin(db, club, role, person)
            await db.commit()  # сначала база, потом Telegram
            # Ответ возвращает обычную клавиатуру вместо временной «выбрать человека».
            await message.answer(f"🔑 {html.quote(person.title())} — админ {profile_of(club).genitive} {html.quote(club.name)}.",
                                 reply_markup=admin_keyboard(message.bot.id, role, club))
            await greet_new_staff(message.bot, club, person.telegram_id, "админ")
    except StaffError as e:
        await message.answer(f"⛔ {e}", reply_markup=admin_keyboard(message.bot.id, role, club))


@router.callback_query(F.data.startswith(REMOVE_PREFIX))
async def remove(callback: CallbackQuery, club: Club, db: AsyncSession, role: Role) -> None:
    try:
        telegram_id = int(callback.data.removeprefix(REMOVE_PREFIX))
        removed = await remove_staff(db, club, role, callback.from_user.id, telegram_id)
    except (ValueError, StaffError) as e:
        await callback.answer(str(e) if isinstance(e, StaffError) else "Некорректный запрос", show_alert=True)
        return
    await reset_commands(callback.bot, telegram_id)
    await callback.answer("Убран")
    text, keyboard = staff_text_and_keyboard(club, await list_staff(db, club), role, callback.from_user.id)
    await callback.message.edit_text(
        f"{text}\n\n✅ Убран: {html.quote(Person(removed.telegram_id, removed.first_name, removed.username).title())}",
        reply_markup=keyboard,
    )
