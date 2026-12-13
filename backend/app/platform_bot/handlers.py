"""Бот платформы: подключение и настройка клубов без консоли и кода.

Доступен только владельцам платформы (PLATFORM_OWNER_IDS). Всё управление — кнопками:
клубы, подключение бота клуба по токену, призы, суперадмин, подписка, правила, QR, лимит.
Многошаговые действия (ввод названия, токена, суммы) — через состояния FSM.
"""

import asyncio
import io
from datetime import UTC, datetime

from aiogram import F, Router, html
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramUnauthorizedError
from aiogram.filters import BaseFilter, Command, CommandStart, StateFilter
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    KeyboardButtonRequestUsers,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    TelegramObject,
    WebAppInfo,
)
from aiogram.utils.token import TokenValidationError
import segno
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.admin import greet_new_staff
from app.bots.images import read_image
from app.bots.notify import notify_club_owner
from app.bots.registry import registry
from app.config import get_settings
from app.bots.setup import BotSetupError, connect_bot, describe_bot
from app.models import (
    Club,
    ClubBot,
    ClubStatus,
    GameType,
    Payment,
    PrizeOption,
    Subscription,
    SubscriptionStatus,
)
from app.services.wheel import GAME_ICONS, GAME_TITLES, GAMES
from app.services import branding, clubs, poster, stats, subscription
from app.services import prizes as prize_service
from app.services.prizes import PrizeError, PrizeNotFound
from app.services.business import (
    PROFILES, STYLE_TITLES, STYLES, BusinessType, after_visit, business_type, profile_of, visit_words,
)
from app.services.business import style as style_of
from app.services.qr import start_link
from app.services.staff import Person, Role, StaffError, assign_superadmin, is_platform_owner

PICK_SUPERADMIN = 10
PICK_RESET_GUEST = 11
COOLDOWNS = [(60, "1 минута (тест)"), (24 * 3600, "1 день"), (7 * 24 * 3600, "7 дней"),
             (30 * 24 * 3600, "30 дней")]
KINDS = list(BusinessType)
EXTEND_DAYS = [30, 90, 365]
# Правила и текст согласия должны поместиться в одно сообщение Telegram (4096 символов).
RULES_MAX_LENGTH = 3500


class Nav(CallbackData, prefix="p"):
    action: str
    club_id: int = 0
    arg: int = 0


class PF(StatesGroup):
    new_club_name = State()
    new_club_kind = State()
    bot_token = State()
    prize_title = State()
    prize_weight = State()
    prize_empty = State()
    prize_edit = State()
    rules_text = State()
    pay_amount = State()
    super_pick = State()
    brand_prefix = State()
    brand_image = State()
    reset_guest_pick = State()
    wipe_confirm = State()


class OwnerOnly(BaseFilter):
    async def __call__(self, event: TelegramObject) -> bool:
        user = getattr(event, "from_user", None)
        return user is not None and is_platform_owner(user.id)


router = Router(name="platform")
router.message.filter(F.chat.type == "private", OwnerOnly())
router.callback_query.filter(OwnerOnly())

strangers = Router(name="platform-strangers")


@strangers.message()
async def not_owner(message: Message) -> None:
    await message.answer("Это служебный бот платформы. Он доступен только владельцу платформы.")


@strangers.callback_query()
async def not_owner_callback(callback: CallbackQuery) -> None:
    await callback.answer("Нет доступа", show_alert=True)


# --- Клавиатуры и тексты ----------------------------------------------------------------


def btn(text: str, action: str, club_id: int = 0, arg: int = 0) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=Nav(action=action, club_id=club_id, arg=arg).pack())


def kb(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def back(club_id: int) -> InlineKeyboardMarkup:
    return kb([btn("⬅️ К заведению", "club", club_id)])




def human_seconds(seconds: int) -> str:
    if seconds % 86400 == 0:
        return f"{seconds // 86400} дн."
    if seconds % 3600 == 0:
        return f"{seconds // 3600} ч."
    if seconds % 60 == 0:
        return f"{seconds // 60} мин."
    return f"{seconds} с"


def sub_line(sub: Subscription | None, club: Club, short: bool = False) -> str:
    """Подписка словами. Неоплата игры не останавливает — доступ отключает владелец вручную.

    short — без «игры работают»: для списка заведений.
    """
    if sub is None:
        return "нет"
    now = datetime.now(UTC)
    until = subscription.paid_until(sub)
    status = subscription.compute_status(sub, now)
    if status == SubscriptionStatus.CANCELED:
        return "отменена — играть нельзя, продлите, чтобы включить"
    if status == SubscriptionStatus.TRIAL:
        return f"пробный период до {clubs.local(until, club)}"
    if status == SubscriptionStatus.ACTIVE:
        return f"оплачено до {clubs.local(until, club)}"
    days = subscription.unpaid_days(sub, now)
    line = "⚠️ не оплачено" + (f" с {clubs.local(until, club)}" if until else "")
    if days:
        line += f" — уже {subscription.days_word(days)}"
    return line if short else f"{line}, игры работают"


def access_mark(club: Club, sub: Subscription | None) -> str:
    """Значок клуба в списках: ⏸ доступ отключён, ⚠️ не оплачено, ⏳ скоро к оплате."""
    if club.status != ClubStatus.ACTIVE:
        return "⏸"
    if sub is None:
        return "⚠️"
    now = datetime.now(UTC)
    if subscription.compute_status(sub, now) in (SubscriptionStatus.PAST_DUE, SubscriptionStatus.CANCELED):
        return "⚠️"
    until = subscription.paid_until(sub)
    return "⏳" if until and until - now < subscription.DUE_SOON else "🟢"


async def card(db: AsyncSession, club: Club) -> tuple[str, InlineKeyboardMarkup]:
    s = await clubs.club_summary(db, club)
    owner = s["owner"]
    warnings = []
    disabled = club.status != ClubStatus.ACTIVE
    if disabled:
        warnings.append("⏸ Доступ отключён: гости не могут играть. Данные и бот сохранены.")
    elif s["subscription"] and subscription.compute_status(
            s["subscription"], datetime.now(UTC)) == SubscriptionStatus.PAST_DUE:
        warnings.append("⚠️ Не оплачено. Игры работают, пока вы не отключите доступ.")
    if s["bot"] is None:
        warnings.append("⚠️ Бот не подключён")
    prizes = s["prizes"]
    total = sum(p.weight for p in prizes)
    configs = await clubs.game_configs(db, club)
    on = [GAME_TITLES[g] for g in GAMES if configs[g].enabled]
    when = f"после {visit_words(club).gen}" if after_visit(club) else f"раз в {human_seconds(club.cooldown_seconds)}"
    game_lines = [f"🎮 {', '.join(on) or 'игры выключены'} · призов {len(prizes)} · {when}"]
    if total == 0:
        warnings.append("⚠️ Нет призов — игры не работают")
    elif not any(p.is_empty for p in prizes):
        warnings.append("ℹ️ Нет пустого сектора: каждая игра даёт приз")
    if owner is None:
        warnings.append("ℹ️ Суперадмин не назначен — «⚙️ Ещё» → «👑 Суперадмин»")
    period = await stats.period(db, club)
    visits = f"{visit_words(club).many} {period.visits} · " if after_visit(club) else ""
    bot_name = "@" + s["bot"].username if s["bot"] else "бот не подключён"
    lines = [
        f"{profile_of(club).icon} <b>{html.quote(club.name)}</b>",
        f"{bot_name} · {sub_line(s['subscription'], club)}",
        "",
        *game_lines,
        f"📊 За 30 дней: {visits}игр {period.plays} · призов выдано {period.redeemed}",
    ]
    if warnings:
        lines += [""] + warnings
    c = club.id
    keyboard = kb(
        [btn("🎮 Игры и призы", "games", c), btn("💳 Оплата", "sub", c)],
        [btn("🔲 QR для кассы", "qr", c), btn("⚙️ Ещё", "more", c)],
        *([[btn("▶️ Вернуть доступ", "access_on", c)]] if disabled else []),
        [btn("⬅️ Заведения", "clubs")],
    )
    return "\n".join(lines), keyboard


async def more_view(db: AsyncSession, club: Club) -> tuple[str, InlineKeyboardMarkup]:
    """«⚙️ Ещё»: настройки, которые нужны редко."""
    s = await clubs.club_summary(db, club)
    owner = s["owner"]
    disabled = club.status != ClubStatus.ACTIVE
    owner_name = (html.quote(Person(owner.telegram_id, owner.first_name, owner.username).title())
                  if owner else "не назначен")
    lines = [
        f"⚙️ <b>{html.quote(club.name)}</b> · id {club.id}",
        "",
        f"{profile_of(club).icon} Тип: {profile_of(club).title}",
        f"🤖 Бот: {'@' + s['bot'].username if s['bot'] else 'не подключён'}",
        f"👑 Суперадмин: {owner_name} · админов: {len(s['admins'])}",
        f"📜 Правила: {'заданы' if club.rules_text else 'не заданы'}",
        f"🔌 Доступ: {'⏸ отключён' if disabled else '✅ включён'}",
    ]
    c = club.id
    return "\n".join(lines), kb(
        [btn("🤖 Бот", "bot", c), btn("👑 Суперадмин", "super", c)],
        [btn("📜 Правила", "rules", c), btn("🎨 Оформление", "brand", c)],
        [btn("🏷 Тип заведения", "kind", c),
         btn("▶️ Вернуть доступ", "access_on", c) if disabled else btn("⏸ Отключить доступ", "access_off", c)],
        [btn("🧹 Сброс данных", "data", c)],
        [btn("⬅️ К заведению", "club", c)],
    )


async def get_club(db: AsyncSession, club_id: int) -> Club | None:
    return await db.get(Club, club_id)


async def show(target: Message | CallbackQuery, text: str, markup=None) -> None:
    """Колбэк — редактируем сообщение с кнопками; обычное сообщение — отвечаем новым."""
    if isinstance(target, CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as e:
            # Повторное нажатие той же кнопки: на экране уже то, что нужно.
            if "message is not modified" not in str(e):
                raise
        await target.answer()
    else:
        await target.answer(text, reply_markup=markup)


async def show_card(target: Message | CallbackQuery, db: AsyncSession, club: Club) -> None:
    text, markup = await card(db, club)
    await show(target, text, markup)


class ClubMissing(BaseFilter):
    """Кнопка ссылается на клуб, которого уже нет (например, старая карточка в чате)."""

    async def __call__(self, callback: CallbackQuery, db: AsyncSession) -> bool:
        try:
            data = Nav.unpack(callback.data)
        except (TypeError, ValueError):
            return False
        return data.club_id > 0 and await db.get(Club, data.club_id) is None


# Объявлен раньше всех остальных обработчиков кнопок, поэтому срабатывает первым.
@router.callback_query(ClubMissing())
async def club_missing(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Заведение не найдено — откройте список заведений заново", show_alert=True)


# --- Меню и список клубов ---------------------------------------------------------------


def problems(club: Club, club_bot: ClubBot | None, sub: Subscription | None, prize_count: int) -> list[str]:
    """Что требует внимания владельца: доступ, оплата, бот, призы."""
    found = []
    mark = access_mark(club, sub)
    if mark == "⏸":
        found.append("доступ отключён")
    elif mark != "🟢":
        found.append(sub_line(sub, club, short=True).removeprefix("⚠️ "))
    if club_bot is None:
        found.append("бот не подключён")
    if prize_count == 0:
        found.append("нет призов")
    return found


async def home(db: AsyncSession) -> tuple[str, InlineKeyboardMarkup]:
    """Главный экран пульта: сразу список заведений, сверху — те, что требуют внимания."""
    rows = (await db.execute(
        select(Club, ClubBot, Subscription)
        .outerjoin(ClubBot, ClubBot.club_id == Club.id)
        .outerjoin(Subscription, Subscription.club_id == Club.id)
        .order_by(Club.id)
    )).all()
    prize_counts = dict((await db.execute(
        select(PrizeOption.club_id, func.count()).where(PrizeOption.active.is_(True)).group_by(PrizeOption.club_id)
    )).all())
    attention, fine = [], []
    for club, club_bot, sub in rows:
        found = problems(club, club_bot, sub, prize_counts.get(club.id, 0))
        (attention if found else fine).append((club, sub, found))
    lines = [f"🏢 <b>Заведения · {len(rows)}</b>"]
    if attention:
        lines += ["", "<b>Требуют внимания</b>"]
        lines += [f"{access_mark(c, s) if access_mark(c, s) != '🟢' else '⚠️'} {html.quote(c.name)} — {'; '.join(f)}"
                  for c, s, f in attention]
    elif rows:
        lines += ["", "✅ Всё в порядке: все оплачены, боты подключены."]
    else:
        lines += ["", "Заведений пока нет — создайте первое."]
    if rows:
        lines += ["", "🟢 оплачено · ⏳ скоро к оплате · ⚠️ не оплачено · ⏸ доступ отключён"]
    buttons = [[btn(f"{'⚠️' if f and access_mark(c, s) == '🟢' else access_mark(c, s)} "
                    f"{profile_of(c).icon} {c.name}"[:60], "club", c.id)]
               for c, s, f in attention + fine]
    buttons.append([btn("➕ Новое заведение", "new")])
    if get_settings().base_url.startswith("https://"):  # Mini App открывается только по https
        buttons.insert(0, [InlineKeyboardButton(text="📱 Открыть пульт в приложении",
                                                web_app=WebAppInfo(url=get_settings().platform_webapp_url))])
    return "\n".join(lines), kb(*buttons)


async def entry(db: AsyncSession) -> tuple[str, InlineKeyboardMarkup]:
    """Что видно по /start: пульт — в приложении, кнопки в чате спрятаны за «Запасной пульт».

    Без https Mini App не открывается (разработка) — тогда сразу пульт в чате, как раньше.
    """
    if not get_settings().base_url.startswith("https://"):
        return await home(db)
    return (
        "Пульт — в приложении: заведения, оплата, призы, сотрудники.\n"
        "Если приложение не открывается, есть запасной пульт в чате.",
        InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📱 Открыть пульт", web_app=WebAppInfo(url=get_settings().platform_webapp_url))],
            [btn("Запасной пульт в чате", "menu")],
        ]),
    )


@router.message(CommandStart())
async def start(message: Message, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    text, markup = await entry(db)
    await message.answer(text, reply_markup=markup)


@router.message(Command("cancel"))
async def cancel(message: Message, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Отменено.", reply_markup=ReplyKeyboardRemove())
    text, markup = await entry(db)
    await message.answer(text, reply_markup=markup)


# «clubs», «billing» — кнопки старых сообщений («🏢 Заведения», «💳 К оплате»): всё теперь на главном экране.
@router.callback_query(Nav.filter(F.action.in_({"menu", "clubs", "billing"})))
async def menu(callback: CallbackQuery, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await show(callback, *(await home(db)))


@router.callback_query(Nav.filter(F.action == "more"))
async def more(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await show(callback, *(await more_view(db, await get_club(db, callback_data.club_id))))


@router.callback_query(Nav.filter(F.action == "club"))
async def open_club(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    club = await get_club(db, callback_data.club_id)
    if club is None:
        await callback.answer("Заведение не найдено", show_alert=True)
        return
    await show_card(callback, db, club)


# --- Новый клуб -----------------------------------------------------------------------------


@router.callback_query(Nav.filter(F.action == "new"))
async def new_club(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PF.new_club_name)
    await show(callback, "Как называется заведение? Отправьте название сообщением.", kb([btn("⬅️ Заведения", "menu")]))


@router.message(PF.new_club_name, F.text)
async def new_club_name(message: Message, db: AsyncSession, state: FSMContext) -> None:
    name = message.text.strip()
    if not 2 <= len(name) <= 128:
        await message.answer("Название — от 2 до 128 символов. Попробуйте ещё раз.")
        return
    await state.set_state(PF.new_club_kind)
    await state.update_data(name=name)
    await message.answer(f"Какое это заведение — «{html.quote(name)}»?\n\n"
                         "От типа зависят слова для гостей («администратору кофейни»), примеры и "
                         "готовый набор призов. Тип можно поменять позже.",
                         reply_markup=kind_keyboard("new_kind"))


def kind_keyboard(action: str, club_id: int = 0, current: BusinessType | None = None) -> InlineKeyboardMarkup:
    rows = [[btn(f"{'✓ ' if kind == current else ''}{PROFILES[kind].icon} {PROFILES[kind].title}",
                 action, club_id, i)] for i, kind in enumerate(KINDS)]
    rows.append([btn("⬅️ К заведению", "club", club_id) if club_id else btn("⬅️ Заведения", "menu")])
    return kb(*rows)


def kind_from(arg: int) -> BusinessType | None:
    return KINDS[arg] if 0 <= arg < len(KINDS) else None


@router.callback_query(Nav.filter(F.action == "new_kind"))
async def new_club_kind(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    name = (await state.get_data()).get("name") if await state.get_state() == PF.new_club_kind else None
    kind = kind_from(callback_data.arg)
    if name is None or kind is None:
        await callback.answer("Кнопка устарела — начните заново: «➕ Новое заведение»", show_alert=True)
        return
    club = await clubs.create_club(db, name, kind=kind, starter_prizes=True)
    await db.commit()
    await state.clear()
    profile = PROFILES[kind]
    await callback.answer()
    await callback.message.edit_text(
        f"✅ {profile.icon} {profile.title} «{html.quote(club.name)}» создан(а), пробный период 14 дней.\n"
        f"Уже добавлены примерные призы — поменяйте их под заведение в «🎁 Призы».\n"
        "Дальше: подключите бота и назначьте суперадмина.")
    await show_card(callback.message, db, club)


# --- Тип заведения --------------------------------------------------------------------------


@router.callback_query(Nav.filter(F.action == "kind"))
async def kind_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    club = await get_club(db, callback_data.club_id)
    await show(callback,
               f"🏷 <b>Тип заведения</b> · {html.quote(club.name)}\n\n"
               "Меняет слова для гостей («администратору кофейни»), описание бота и примеры призов. "
               "Призы, лимит и оформление останутся как есть.",
               kind_keyboard("kind_set", club.id, business_type(club.business_type)))


@router.callback_query(Nav.filter(F.action == "kind_set"))
async def kind_set(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    kind = kind_from(callback_data.arg)
    if kind is None:
        await callback.answer("Недопустимое значение", show_alert=True)
        return
    club = await get_club(db, callback_data.club_id)
    if await clubs.set_business_type(db, club, kind):
        await db.commit()  # тип сохранён, даже если Telegram не примет описание бота
        await refresh_description(db, club)
    await show_card(callback, db, club)


async def refresh_description(db: AsyncSession, club: Club) -> None:
    """Описание бота клуба в Telegram — под новый тип. Сбой Telegram смену типа не отменяет."""
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    if club_bot is None:
        return
    try:
        await describe_bot(registry.get(club_bot), club)
    except TelegramAPIError:
        pass


# --- Бот клуба ------------------------------------------------------------------------------


@router.callback_query(Nav.filter(F.action == "bot"))
async def bot_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, callback_data.club_id)
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    await state.set_state(PF.bot_token)
    await state.update_data(club_id=club.id)
    if club_bot:
        text = (f"🤖 Подключён @{club_bot.username}.\n\n"
                "Чтобы обновить токен этого же бота (например, после «Revoke» в @BotFather), "
                "отправьте новый токен. Сообщение с токеном я сразу удалю.")
    else:
        text = ("🤖 <b>Подключение бота заведения</b>\n\n"
                "1. Владелец заведения открывает @BotFather → /newbot, имя — название заведения.\n"
                "2. Пришлите сюда токен вида <code>123456789:AA…</code>.\n\n"
                "Сообщение с токеном я сразу удалю, токен хранится только в зашифрованном виде.")
    await show(callback, text, back(club.id))


@router.message(PF.bot_token, F.text)
async def bot_token(message: Message, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, (await state.get_data())["club_id"])
    token = message.text.strip()
    try:
        await message.delete()  # токен не должен оставаться в истории чата
    except TelegramAPIError:
        pass
    try:
        club_bot = await connect_bot(db, club, token)
    except TokenValidationError:
        await message.answer("Это не похоже на токен бота. Пришлите токен из @BotFather целиком.")
        return
    except TelegramUnauthorizedError:
        await message.answer("Telegram отклонил токен. Проверьте его в @BotFather и пришлите снова.")
        return
    except BotSetupError as e:
        await message.answer(f"⛔ {html.quote(str(e))}")
        return
    await state.clear()
    await message.answer(f"✅ Бот @{club_bot.username} подключён: вебхук, кнопка «Открыть приложение», "
                         "описание и команды настроены. Токен сохранён в зашифрованном виде.")
    await show_card(message, db, club)


# --- Призы ----------------------------------------------------------------------------------


def game_by_index(index: int) -> GameType | None:
    return GAMES[index] if 0 <= index < len(GAMES) else None


async def prizes_view(db: AsyncSession, club: Club) -> tuple[str, InlineKeyboardMarkup]:
    prizes = await clubs.active_prizes(db, club)
    total = sum(p.weight for p in prizes) or 1
    lines = [f"🎁 <b>Призы</b> · {html.quote(club.name)}", "Общие для всех игр заведения.", ""]
    lines += [f"{prize_service.RARITY_MARKS[prize_service.rarity(p, prizes)]} {p.emoji or '🎁'} "
              f"{html.quote(p.title)}{' (пустой)' if p.is_empty else ''} — "
              f"вес {p.weight}, ≈{p.weight / total:.0%}" for p in prizes] or ["Призов пока нет."]
    lines += ["", "Шанс приза = его вес / сумма весов. Удобно, когда сумма = 100.",
              "Гости видят только цвет: 🔴 до 5% · 🔵 до 20% · 🟢 чаще."]
    rows = [[btn(f"✏️ {prize_service.label(p)}"[:50], "prize_card", club.id, p.id),
              btn("🗑", "prize_del", club.id, p.id)] for p in prizes]
    if prizes and not any(p.is_empty for p in prizes):
        lines += ["", "ℹ️ Пустого приза нет: каждая игра даёт выигрыш."]
    rows.append([btn("➕ Добавить приз", "prize_add", club.id), btn("😔 Пустой приз", "prize_empty", club.id)])
    rows.append([btn("⬅️ К заведению", "club", club.id)])
    return "\n".join(lines), kb(*rows)


def prize_card_view(club: Club, prize: PrizeOption, prizes: list[PrizeOption]) -> tuple[str, InlineKeyboardMarkup]:
    lines = [f"🎁 <b>{html.quote(prize_service.label(prize))}</b> · {html.quote(club.name)}", "",
             f"Тип: {'пустой сектор' if prize.is_empty else 'приз с промокодом'}",
             f"Шанс: {prize.weight} (сейчас {prize_service.chance(prize, prizes)})"]
    rows = [[btn("✏️ Название", "prize_t", club.id, prize.id), btn("🎯 Шанс", "prize_w", club.id, prize.id)]]
    if not prize.is_empty:
        lines.append(f"Срок промокода: {prize.ttl_days} дн.")
        rows.append([btn("⏳ Срок промокода", "prize_d", club.id, prize.id)])
    rows.append([btn("🗑 Выключить", "prize_del", club.id, prize.id),
                 btn("⬅️ К призам", "prizes", club.id)])
    return "\n".join(lines), kb(*rows)


PRIZE_FIELDS = {
    "prize_t": ("rename", "Отправьте новое название, можно с эмодзи: <code>🎮 2 часа игры</code>."),
    "prize_w": ("set_weight", "Отправьте новый шанс числом, например <code>20</code>."),
    "prize_d": ("set_ttl", "Сколько дней действует промокод? Например, <code>14</code>. Выданные коды не изменятся."),
}


@router.callback_query(Nav.filter(F.action == "prize_card"))
async def prize_card(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    club = await get_club(db, callback_data.club_id)
    try:
        prize = await prize_service.get_active(db, club, callback_data.arg)
    except PrizeError as e:
        await callback.answer(str(e), show_alert=True)
        return
    text, markup = prize_card_view(club, prize, await clubs.active_prizes(db, club))
    await show(callback, text, markup)


@router.callback_query(Nav.filter(F.action.in_(PRIZE_FIELDS)))
async def prize_edit_ask(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, callback_data.club_id)
    try:
        prize = await prize_service.get_active(db, club, callback_data.arg)
    except PrizeError as e:
        await callback.answer(str(e), show_alert=True)
        return
    operation, question = PRIZE_FIELDS[callback_data.action]
    await state.set_state(PF.prize_edit)
    await state.update_data(club_id=club.id, prize_id=prize.id, operation=operation)
    await show(callback, f"{html.quote(prize_service.label(prize))}\n\n{question}\n/cancel — отменить.",
               kb([btn("⬅️ К призу", "prize_card", club.id, prize.id)]))


@router.message(PF.prize_edit, F.text)
async def prize_edit_save(message: Message, db: AsyncSession, state: FSMContext) -> None:
    data = await state.get_data()
    club = await get_club(db, data["club_id"])
    try:
        prize, _ = await getattr(prize_service, data["operation"])(db, club, data["prize_id"], message.text)
    except PrizeNotFound as e:
        await state.clear()
        await message.answer(f"⛔ {e}")
        return
    except PrizeError as e:
        await message.answer(f"⛔ {e}")
        return
    await state.clear()
    await db.commit()
    text, markup = prize_card_view(club, prize, await clubs.active_prizes(db, club))
    await message.answer(f"✅ Сохранено.\n\n{text}", reply_markup=markup)


@router.callback_query(Nav.filter(F.action == "prizes"))
async def prizes(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    text, markup = await prizes_view(db, await get_club(db, callback_data.club_id))
    await show(callback, text, markup)


@router.callback_query(Nav.filter(F.action == "prize_del"))
async def prize_del(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    try:
        # Строка не удаляется: на приз ссылаются прошлые игры и промокоды.
        await prize_service.disable(db, club, callback_data.arg)
    except PrizeError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await db.commit()
    text, markup = await prizes_view(db, club)
    await show(callback, text, markup)


@router.callback_query(Nav.filter(F.action == "prize_add"))
async def prize_add(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.set_state(PF.prize_title)
    await state.update_data(club_id=callback_data.club_id)
    await show(callback, "🎁 Отправьте приз — эмодзи и название, он появится во всех играх. "
               f"Например, <code>{html.quote(profile_of(await get_club(db, callback_data.club_id)).prize_example)}</code>.\n\n"
               "Или добавьте пустой приз («повезёт в следующий раз») — для него нужен только шанс.",
               kb([btn("😔 Добавить пустой приз", "prize_empty", callback_data.club_id)],
                  [btn("⬅️ К призам", "prizes", callback_data.club_id)]))


@router.message(PF.prize_title, F.text)
async def prize_title(message: Message, db: AsyncSession, state: FSMContext) -> None:
    emoji, title = clubs.split_emoji(message.text)
    if not 1 <= len(title) <= 128:
        await message.answer("Название — до 128 символов. Попробуйте ещё раз.")
        return
    data = await state.get_data()
    prizes = await clubs.active_prizes(db, await get_club(db, data["club_id"]))
    await state.update_data(emoji=emoji, title=title)
    await state.set_state(PF.prize_weight)
    await message.answer("Отправьте шанс приза целым числом, например <code>20</code>. "
                         + prize_service.total_hint(prizes))


@router.message(PF.prize_weight, F.text)
async def prize_weight(message: Message, db: AsyncSession, state: FSMContext) -> None:
    try:
        weight = int(message.text.strip())
    except ValueError:
        weight = 0
    if not 1 <= weight <= 100_000:
        await message.answer("Нужно целое число больше нуля, например 20.")
        return
    data = await state.get_data()
    await finish_prize(message, db, state, data["emoji"], data["title"], weight, is_empty=False)


async def finish_prize(message: Message, db: AsyncSession, state: FSMContext,
                       emoji: str | None, title: str, weight: int, is_empty: bool) -> None:
    club = await get_club(db, (await state.get_data())["club_id"])
    await state.clear()
    try:
        await prize_service.create(db, club, emoji, title, weight, is_empty)
    except PrizeError as e:
        await message.answer(f"⛔ {html.quote(str(e))}")
        return
    await db.commit()
    text, markup = await prizes_view(db, club)
    await message.answer(("✅ Пустой приз добавлен." if is_empty else "✅ Приз добавлен.") + "\n\n" + text,
                         reply_markup=markup)


@router.callback_query(Nav.filter(F.action == "prize_empty"))
async def prize_empty(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    """Пустой приз: нужен только шанс, название — по желанию."""
    club = await get_club(db, callback_data.club_id)
    prizes = await clubs.active_prizes(db, club)
    await state.set_state(PF.prize_empty)
    await state.set_data({"club_id": club.id})
    await show(callback, f"😔 {prize_service.EMPTY_ASK}\n{prize_service.total_hint(prizes)}",
               kb([btn("🎁 Добавить приз с промокодом", "prize_add", club.id)],
                  [btn("⬅️ К призам", "prizes", club.id)]))


@router.message(PF.prize_empty, F.text)
async def prize_empty_value(message: Message, db: AsyncSession, state: FSMContext) -> None:
    try:
        emoji, title, weight = prize_service.parse_new_prize(message.text, empty=True)
    except PrizeError as e:
        await message.answer(f"⛔ {html.quote(str(e))}")  # остаёмся в режиме ввода
        return
    await finish_prize(message, db, state, emoji, title, weight, is_empty=True)


@router.callback_query(Nav.filter(F.action == "prize_kind"))
async def old_prize_kind(callback: CallbackQuery) -> None:
    await callback.answer("Кнопка устарела. Откройте «🎁 Призы» и добавьте приз заново.", show_alert=True)


# --- Суперадмин -----------------------------------------------------------------------------


@router.callback_query(Nav.filter(F.action == "super"))
async def super_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, callback_data.club_id)
    owner = (await clubs.club_summary(db, club))["owner"]
    current = Person(owner.telegram_id, owner.first_name, owner.username).title() if owner else "не назначен"
    await state.set_state(PF.super_pick)
    await state.update_data(club_id=club.id)
    await callback.answer()
    await callback.message.answer(
        f"👑 Суперадмин заведения «{html.quote(club.name)}»: {html.quote(current)}.\n\n"
        "Нажмите кнопку внизу и выберите человека из контактов. Прежний суперадмин станет админом. "
        "Суперадмин сам добавляет админов в боте заведения через /admin.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="👑 Выбрать суперадмина", request_users=KeyboardButtonRequestUsers(
                request_id=PICK_SUPERADMIN, user_is_bot=False, max_quantity=1,
                request_name=True, request_username=True))],
                [KeyboardButton(text="/cancel")]],
            resize_keyboard=True, one_time_keyboard=True,
        ),
    )


@router.message(PF.super_pick, F.users_shared)
async def super_picked(message: Message, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, (await state.get_data())["club_id"])
    user = message.users_shared.users[0]
    person = Person(user.user_id, user.first_name, user.username)
    try:
        _, previous = await assign_superadmin(db, club, Role.PLATFORM_OWNER, person)
    except StaffError as e:
        await message.answer(f"⛔ {html.quote(str(e))}", reply_markup=ReplyKeyboardRemove())
        return
    await state.clear()
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    note = ""
    if club_bot:
        await greet_new_staff(registry.get(club_bot), club, person.telegram_id, "суперадмин")
        note = f"\nЕсли он уже писал @{club_bot.username}, ему пришло уведомление с кнопкой приложения."
    else:
        note = "\nБот заведения ещё не подключён — уведомление не отправлено. /admin заработает после подключения бота."
    if previous is not None:
        note += "\nПрежний суперадмин теперь админ."
    await message.answer(f"✅ {html.quote(person.title())} — суперадмин заведения.{note}",
                         reply_markup=ReplyKeyboardRemove())
    await show_card(message, db, club)


# --- Подписка -------------------------------------------------------------------------------


@router.callback_query(Nav.filter(F.action == "sub"))
async def sub_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    club = await get_club(db, callback_data.club_id)
    sub = await db.get(Subscription, club.id)
    payments = list(await db.scalars(
        select(Payment).where(Payment.club_id == club.id).order_by(Payment.paid_at.desc()).limit(3)
    ))
    lines = [f"💳 <b>Подписка</b> · {html.quote(club.name)}", "", sub_line(sub, club)]
    if payments:
        lines += ["", "Последние оплаты:"] + [
            f"{clubs.local(p.paid_at, club)} — {p.amount} {p.currency} {html.quote(p.comment or '')}"
            for p in payments]
    lines += ["", "Подписка продлевается сама: если заведение не заплатило, игры продолжают работать, "
              "пока вы не отключите доступ в карточке заведения."]
    last = await subscription.last_payment(db, club.id)
    rows = [[btn(f"+{d} дней", "sub_add", club.id, d) for d in EXTEND_DAYS]]
    if last is not None:
        rows.insert(0, [btn(f"🔁 Как в прошлый раз: {last.days} дн. · {money(last.amount)} ₸", "sub_repeat", club.id)])
    rows.append([btn("⬅️ К заведению", "club", club.id)])
    await show(callback, "\n".join(lines), kb(*rows))


def money(amount) -> str:
    return f"{amount.normalize():,f}".replace(",", " ")


@router.callback_query(Nav.filter(F.action == "sub_repeat"))
async def sub_repeat(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    last = await subscription.last_payment(db, club.id)
    if last is None:
        await callback.answer("Прошлой оплаты нет", show_alert=True)
        return
    await show(callback, f"🔁 Продлить «{html.quote(club.name)}» на {last.days} дн. и записать оплату "
                         f"{money(last.amount)} ₸?",
               kb([btn("Да, продлить", "sub_repeat_yes", club.id), btn("Нет", "sub", club.id)]))


@router.callback_query(Nav.filter(F.action == "sub_repeat_yes"))
async def sub_repeat_yes(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    last = await subscription.last_payment(db, club.id)
    if last is None:
        await callback.answer("Прошлой оплаты нет", show_alert=True)
        return
    sub = await db.get(Subscription, club.id)
    if sub is None:
        sub = subscription.new_trial(club.id)
        db.add(sub)
        await db.flush()
    await subscription.extend(db, sub, last.days, last.amount, "как в прошлый раз, бот платформы")
    await db.commit()  # сначала база, потом Telegram
    await show(callback, f"✅ Подписка продлена: {sub_line(sub, club)}.",
               kb([btn("⬅️ К заведению", "club", club.id)]))


@router.callback_query(Nav.filter(F.action == "sub_add"))
async def sub_add(callback: CallbackQuery, callback_data: Nav, state: FSMContext) -> None:
    await state.set_state(PF.pay_amount)
    await state.update_data(club_id=callback_data.club_id, days=callback_data.arg)
    await show(callback, f"Продление на {callback_data.arg} дней.\n\n"
               "Отправьте сумму оплаты в тенге (например, <code>20000</code>) — она запишется в оплаты. "
               "Или «-», если продлеваете без оплаты.", back(callback_data.club_id))


@router.message(PF.pay_amount, F.text)
async def pay_amount(message: Message, db: AsyncSession, state: FSMContext) -> None:
    data = await state.get_data()
    raw = message.text.strip()
    amount = None
    if raw != "-":
        try:
            amount = subscription.parse_amount(raw)
        except ValueError as e:
            await message.answer(f"{e}. Отправьте сумму ещё раз или «-» без оплаты.")
            return
    club = await get_club(db, data["club_id"])
    sub = await db.get(Subscription, club.id)
    if sub is None:
        sub = subscription.new_trial(club.id)
        db.add(sub)
        await db.flush()
    await subscription.extend(db, sub, data["days"], amount, "через бот платформы" if amount else None)
    await state.clear()
    await message.answer(f"✅ Подписка продлена: {sub_line(sub, club)}.")
    await show_card(message, db, club)


# --- Доступ клуба: отключить (например, за неоплату) и вернуть ---------------------------------
# «sub_cancel», «sub_cancel_yes» — кнопки старых экранов «Отменить подписку»: теперь это отключение доступа.

ACCESS_OFF_TEXT = (
    "⏸ Доступ к играм заведения приостановлен владельцем платформы.\n\n"
    "Гости пока не могут играть. Уже выданные промокоды можно погасить как обычно. "
    "По вопросам оплаты свяжитесь с владельцем платформы."
)
ACCESS_ON_TEXT = "▶️ Доступ заведения восстановлен — игры снова работают."


@router.callback_query(Nav.filter(F.action.in_({"access_off", "sub_cancel"})))
async def access_off_ask(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    c = club.id
    await show(callback,
               f"⏸ Отключить доступ заведения «{html.quote(club.name)}»?\n\n"
               "• Гости не смогут играть — в Mini App будет «Акция временно недоступна».\n"
               "• Уже выданные промокоды админ сможет погасить.\n"
               "• Бот, гости, призы, сотрудники и история сохранятся.\n"
               "• Суперадмин заведения получит сообщение.\n\n"
               "Вернуть доступ можно в любой момент кнопкой «▶️ Вернуть доступ».",
               kb([btn("⏸ Да, отключить", "access_off_yes", c), btn("Нет", "club", c)]))


@router.callback_query(Nav.filter(F.action.in_({"access_off_yes", "sub_cancel_yes"})))
async def access_off(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    await change_access(callback, db, callback_data.club_id, enabled=False)


@router.callback_query(Nav.filter(F.action == "access_on"))
async def access_on(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    await change_access(callback, db, callback_data.club_id, enabled=True)


async def change_access(callback: CallbackQuery, db: AsyncSession, club_id: int, enabled: bool) -> None:
    club = await get_club(db, club_id)
    changed = await clubs.set_access(db, club, enabled)
    await db.commit()  # сначала база, потом Telegram
    text, markup = await card(db, club)
    note = ("▶️ Доступ возвращён." if enabled else "⏸ Доступ отключён.") if changed else "Без изменений."
    await show(callback, f"{note}\n\n{text}", markup)
    if changed:
        await notify_club_owner(db, club, ACCESS_ON_TEXT if enabled else ACCESS_OFF_TEXT)


# --- Правила, QR, лимит ------------------------------------------------------------------


@router.callback_query(Nav.filter(F.action == "rules"))
async def rules_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, callback_data.club_id)
    await state.set_state(PF.rules_text)
    await state.update_data(club_id=club.id)
    current = html.quote(club.rules_text) if club.rules_text else "не заданы"
    await show(callback, f"📜 Сейчас правила:\n\n{current}\n\nОтправьте новый текст правил одним сообщением.",
               back(club.id))


@router.message(PF.rules_text, F.text)
async def rules_text(message: Message, db: AsyncSession, state: FSMContext) -> None:
    text = message.text.strip()
    if len(text) > RULES_MAX_LENGTH:
        await message.answer(f"Правила — до {RULES_MAX_LENGTH} символов, сейчас {len(text)}. "
                             "Сократите текст и отправьте ещё раз.")
        return
    club = await get_club(db, (await state.get_data())["club_id"])
    club.rules_text = text
    await db.flush()
    await state.clear()
    await message.answer("✅ Правила сохранены — гости видят их в Mini App и по /rules.")
    await show_card(message, db, club)


@router.callback_query(Nav.filter(F.action == "qr"))
async def qr(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    if club_bot is None:
        await callback.answer("Сначала подключите бота заведения", show_alert=True)
        return
    link = start_link(club_bot.username)
    buffer = io.BytesIO()
    segno.make(link, error="m").save(buffer, kind="png", scale=20, border=4)
    await callback.answer()
    await callback.message.answer_document(
        BufferedInputFile(buffer.getvalue(), filename=f"qr-{club_bot.username}.png"),
        caption=f"🔲 QR для кассы заведения «{html.quote(club.name)}»\n{link}\n\n"
                "Файлом, чтобы не потерять качество при печати.",
    )
    pdf = await asyncio.to_thread(poster.render, club, link)
    await callback.message.answer_document(
        BufferedInputFile(pdf, filename=f"poster-{club_bot.username}.pdf"),
        caption="Постер A4 для ресепшена: QR и как играть, на русском и казахском.",
    )


# --- Игры: включение и лимит ----------------------------------------------------------------
# Лимит один на все игры: cooldown, arg = секунды. game_cd (свой лимит игры) — из старых сообщений.


async def games_view(db: AsyncSession, club: Club) -> tuple[str, InlineKeyboardMarkup]:
    configs = await clubs.game_configs(db, club)
    count = len(await clubs.active_prizes(db, club))
    lines = [f"🎮 <b>Игры</b> · {html.quote(club.name)}", ""]
    rows = []
    for k, game in enumerate(GAMES):
        enabled = configs[game].enabled
        lines.append(f"{GAME_ICONS[game]} {GAME_TITLES[game]}: {'✅ включена' if enabled else '⛔ выключена'}")
        rows.append([btn(f"{GAME_ICONS[game]} {GAME_TITLES[game]}: {'выключить' if enabled else 'включить'}",
                         "game_on", club.id, k)])
    rows.append([btn(f"🎁 Призы ({count})", "prizes", club.id)])
    if after_visit(club):
        lines += ["", f"🎁 Призов: {count} — общие для всех игр", f"{profile_of(club).icon} Игра — после {visit_words(club).gen}: попытку начисляет сотрудник по QR гостя."]
    else:
        lines += ["", f"🎁 Призов: {count} — общие для всех игр",
                  f"⏱ Лимит: одна игра раз в {human_seconds(club.cooldown_seconds)}",
                  "", "Гость выбирает любую игру, после неё остальные ждут вместе с ней."]
        rows.append([btn(f"{'✓ ' if club.cooldown_seconds == s else ''}{label}", "cooldown", club.id, s)
                     for s, label in COOLDOWNS])
    rows.append([btn("⬅️ К заведению", "club", club.id)])
    return "\n".join(lines), kb(*rows)


# «limit», «limit_set» — кнопки старых карточек «⏱ Лимит спинов»: ведут на «🎮 Игры».
@router.callback_query(Nav.filter(F.action.in_({"games", "limit", "limit_set"})))
async def games_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    text, markup = await games_view(db, club)
    await db.commit()
    await show(callback, text, markup)


@router.callback_query(Nav.filter(F.action == "game_on"))
async def game_toggle(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    game = game_by_index(callback_data.arg)
    if game is None:
        await callback.answer("Недопустимое значение", show_alert=True)
        return
    club = await get_club(db, callback_data.club_id)
    config = (await clubs.game_configs(db, club))[game]
    try:
        await clubs.set_game_enabled(db, club, game, not config.enabled)
    except clubs.GameSettingError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await db.commit()
    text, markup = await games_view(db, club)
    await show(callback, text, markup)


@router.callback_query(Nav.filter(F.action == "game_cd"))
async def old_game_cooldown(callback: CallbackQuery) -> None:
    await callback.answer("Кнопка устарела: лимит теперь один на все игры. Откройте «🎮 Игры» заново.",
                          show_alert=True)


@router.callback_query(Nav.filter(F.action == "cooldown"))
async def set_cooldown(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    seconds = callback_data.arg
    if seconds not in {s for s, _ in COOLDOWNS}:
        await callback.answer("Недопустимое значение", show_alert=True)
        return
    club = await get_club(db, callback_data.club_id)
    await clubs.set_cooldown(db, club, seconds)
    await db.commit()
    text, markup = await games_view(db, club)
    await show(callback, text, markup)


# --- Оформление клуба ---------------------------------------------------------------------

PALETTE_KEYS = list(branding.PALETTES)


def brand_view(club: Club) -> tuple[str, InlineKeyboardMarkup]:
    lines = [f"🎨 <b>Оформление</b> · {html.quote(club.name)}", "", *branding.summary(club), "",
             "То же могут менять сотрудники заведения в своём боте. "
             + ("Свой цвет кнопок, шрифт и картинки игр" if not branding.palette_matters(club)
                else "Свой фон, цвета и картинки игр")
             + " — в боте заведения: /admin → «🎨 Оформление» → «✨ Своё оформление». "
             "Гости увидят изменения при следующем открытии Mini App."]
    c = club.id
    return "\n".join(lines), kb(
        *([[btn("🧩 Вид", "brand_styles", c)]] if branding.can_choose_style(club) else []),
        [*([btn("🎨 Палитра", "brand_palettes", c)] if branding.palette_matters(club) else []),
         btn("🖼 Логотип", "brand_image", c)],
        [btn("🏷 Префикс кодов", "brand_prefix", c), btn("↩️ Сбросить", "brand_reset", c)],
        [btn("⬅️ К заведению", "club", c)],
    )


async def show_brand(target: Message | CallbackQuery, club: Club, note: str = "") -> None:
    text, markup = brand_view(club)
    await show(target, f"{note}\n\n{text}" if note else text, markup)


@router.callback_query(Nav.filter(F.action == "brand"))
async def brand_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await show_brand(callback, await get_club(db, callback_data.club_id))


@router.callback_query(Nav.filter(F.action == "brand_palettes"))
async def brand_palettes(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    current = branding.resolved(club)["palette"]
    rows = [[btn(f"{'✅ ' if key == current else ''}{p['title']}", "brand_palette", club.id, i)]
            for i, (key, p) in enumerate(branding.PALETTES.items())]
    rows.append([btn("⬅️ Оформление", "brand", club.id)])
    await show(callback, "🎨 Выберите палитру колеса и кнопок Mini App:", kb(*rows))


@router.callback_query(Nav.filter(F.action == "brand_palette"))
async def brand_palette(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    if not 0 <= callback_data.arg < len(PALETTE_KEYS):
        await callback.answer("Недопустимое значение", show_alert=True)
        return
    club = await get_club(db, callback_data.club_id)
    branding.set_palette(club, PALETTE_KEYS[callback_data.arg])
    await db.flush()
    await show_brand(callback, club, "✅ Палитра сохранена.")


@router.callback_query(Nav.filter(F.action == "brand_styles"))
async def brand_styles(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    if not branding.can_choose_style(club):
        await callback.answer("У этого типа заведения вид постоянный", show_alert=True)
        return
    current = style_of(club)
    rows = [[btn(f"{'✅ ' if key == current else ''}{STYLE_TITLES[key]}", "brand_style", club.id, i)]
            for i, key in enumerate(STYLES)]
    rows.append([btn("⬅️ Оформление", "brand", club.id)])
    await show(callback, branding.STYLE_ASK, kb(*rows))


@router.callback_query(Nav.filter(F.action == "brand_style"))
async def brand_style(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    try:
        if not 0 <= callback_data.arg < len(STYLES):
            raise branding.BrandingError("Недопустимое значение")
        branding.set_style(club, STYLES[callback_data.arg])
    except branding.BrandingError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await db.flush()
    await show_brand(callback, club, "✅ Вид сохранён. Гости увидят его при следующем открытии игр.")


# Кнопки старых сообщений: надписи колеса и своих текстов больше нет.
@router.callback_query(Nav.filter(F.action.in_({"brand_hub", "brand_texts", "brand_text"})))
async def old_brand_buttons(callback: CallbackQuery) -> None:
    await callback.answer("Этой настройки больше нет. Откройте «🎨 Оформление» заново.", show_alert=True)


@router.callback_query(Nav.filter(F.action == "brand_prefix"))
async def brand_prefix(callback: CallbackQuery, callback_data: Nav, state: FSMContext) -> None:
    await state.set_state(PF.brand_prefix)
    await state.update_data(club_id=callback_data.club_id)
    await show(callback, branding.PREFIX_ASK,
               kb([btn("⬅️ Оформление", "brand", callback_data.club_id)]))


@router.callback_query(Nav.filter(F.action == "brand_image"))
async def brand_image(callback: CallbackQuery, callback_data: Nav, state: FSMContext) -> None:
    if callback_data.arg:  # «Баннер» в старых сообщениях пульта
        await callback.answer("Баннеров больше нет, остался логотип", show_alert=True)
        return
    await state.set_state(PF.brand_image)
    await state.update_data(club_id=callback_data.club_id)
    await show(callback, branding.LOGO_ASK,
               kb([btn("⬅️ Оформление", "brand", callback_data.club_id)]))


@router.callback_query(Nav.filter(F.action == "brand_reset"))
async def brand_reset(callback: CallbackQuery, callback_data: Nav) -> None:
    c = callback_data.club_id
    await show(callback, branding.RESET_ASK,
               kb([btn("Да, сбросить", "brand_reset_yes", c), btn("Нет", "brand", c)]))


@router.callback_query(Nav.filter(F.action == "brand_reset_yes"))
async def brand_reset_yes(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    branding.reset(club)
    await db.flush()
    await show_brand(callback, club, "✅ Оформление сброшено.")


async def _apply(message: Message, db: AsyncSession, state: FSMContext, change) -> None:
    """Общий шаг для текстовых настроек оформления: применить, сохранить, показать меню."""
    club = await get_club(db, (await state.get_data())["club_id"])
    try:
        change(club)
    except branding.BrandingError as e:
        await message.answer(f"⛔ {html.quote(str(e))}. Отправьте ещё раз или /cancel.")
        return
    await db.flush()
    await state.clear()
    await show_brand(message, club, "✅ Сохранено.")


@router.message(PF.brand_prefix, F.text)
async def brand_prefix_text(message: Message, db: AsyncSession, state: FSMContext) -> None:
    await _apply(message, db, state, lambda club: branding.set_code_prefix(club, message.text))


@router.message(PF.brand_image, F.photo | F.document)
async def brand_image_file(message: Message, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, (await state.get_data())["club_id"])
    try:
        branding.set_image(club, "logo", await read_image(message))
    except branding.BrandingError as e:
        await message.answer(f"⛔ {html.quote(str(e))}. Отправьте ещё раз или /cancel.")
        return
    await db.flush()
    await state.clear()
    await show_brand(message, club, "✅ Логотип сохранён.")


# --- Сброс данных клуба -------------------------------------------------------------------


@router.callback_query(Nav.filter(F.action == "data"))
async def data_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    club = await get_club(db, callback_data.club_id)
    n = await clubs.game_data_counts(db, club)
    text = (
        f"🧹 <b>Сброс данных</b> · {html.quote(club.name)}\n\n"
        f"Гостей: {n['guests']} · игр: {n['plays']} · промокодов: {n['codes']} "
        f"(активных: {n['active_codes']}) · записей журнала: {n['log']}\n\n"
        "⏱ <b>Сбросить ожидание всем</b> — все гости заведения смогут сыграть сразу. "
        "Гости, игры и промокоды остаются.\n\n"
        "👤 <b>Сбросить регистрацию гостя</b> — снимает номер и согласие одного человека, "
        "его игры и промокоды остаются. Удобно для проверки регистрации.\n\n"
        "🗑 <b>Очистить игровые данные</b> — удаляет всех гостей, игры, промокоды и журнал проверок "
        "этого заведения. Бот, призы, сотрудники, подписка, оформление и правила остаются."
    )
    await show(callback, text, kb(
        [btn("⏱ Сбросить ожидание всем", "wait_reset", club.id)],
        [btn("👤 Сбросить регистрацию гостя", "reset_guest", club.id)],
        [btn("🗑 Очистить игровые данные", "wipe", club.id)],
        [btn("⬅️ К заведению", "club", club.id)],
    ))


@router.callback_query(Nav.filter(F.action == "wait_reset"))
async def wait_reset_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    club = await get_club(db, callback_data.club_id)
    await show(
        callback,
        f"⏱ <b>Сбросить ожидание всем</b> · {html.quote(club.name)}\n\n"
        f"Сейчас ждут следующей игры: {await clubs.waiting_guests(db, club)}. После сброса они смогут сыграть сразу "
        f"и, возможно, выиграть ещё приз. Дальше лимит действует как обычно: "
        f"одна игра раз в {human_seconds(club.cooldown_seconds)}\n\n"
        "Гости, игры и промокоды останутся. Отменить сброс нельзя.",
        kb([btn("Да, сбросить", "wait_reset_yes", club.id), btn("Нет", "data", club.id)]),
    )


@router.callback_query(Nav.filter(F.action == "wait_reset_yes"))
async def wait_reset_yes(callback: CallbackQuery, callback_data: Nav, db: AsyncSession) -> None:
    club = await get_club(db, callback_data.club_id)
    waiting = await clubs.reset_cooldowns(db, club)
    await db.commit()  # сначала база, потом Telegram
    await show(callback, f"✅ Ожидание сброшено у гостей: {waiting}. Все гости заведения «{html.quote(club.name)}» "
                         "могут играть. Открытый Mini App покажет это после повторного открытия.",
               kb([btn("⬅️ Сброс данных", "data", club.id), btn("К заведению", "club", club.id)]))


@router.callback_query(Nav.filter(F.action == "reset_guest"))
async def reset_guest_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, callback_data.club_id)
    await state.set_state(PF.reset_guest_pick)
    await state.update_data(club_id=club.id)
    await callback.answer()
    await callback.message.answer(
        f"👤 Чью регистрацию в заведении «{html.quote(club.name)}» сбросить? "
        "Нажмите кнопку внизу и выберите человека — можно и себя.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="👤 Выбрать гостя", request_users=KeyboardButtonRequestUsers(
                request_id=PICK_RESET_GUEST, user_is_bot=False, max_quantity=1, request_name=True))],
                [KeyboardButton(text="/cancel")]],
            resize_keyboard=True, one_time_keyboard=True,
        ),
    )


@router.message(PF.reset_guest_pick, F.users_shared)
async def reset_guest_picked(message: Message, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, (await state.get_data())["club_id"])
    user = message.users_shared.users[0]
    await state.clear()
    if await clubs.reset_guest_registration(db, club, user.user_id):
        text = (f"✅ Регистрация {html.quote(user.first_name or str(user.user_id))} сброшена: "
                "при следующем входе он снова поделится номером и примет правила. Игры и промокоды сохранены.")
    else:
        text = f"Этот человек ещё не гость заведения «{html.quote(club.name)}» — сбрасывать нечего."
    await message.answer(text, reply_markup=ReplyKeyboardRemove())
    await show_card(message, db, club)


@router.callback_query(Nav.filter(F.action == "wipe"))
async def wipe_menu(callback: CallbackQuery, callback_data: Nav, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, callback_data.club_id)
    n = await clubs.game_data_counts(db, club)
    await state.set_state(PF.wipe_confirm)
    await state.update_data(club_id=club.id)
    warning = (f"\n⚠️ Из них {n['active_codes']} активных промокодов — гости не смогут их получить."
               if n["active_codes"] else "")
    await show(
        callback,
        f"🗑 <b>Очистка игровых данных</b> · {html.quote(club.name)}\n\n"
        f"Будет удалено: гостей — {n['guests']}, игр — {n['plays']}, промокодов — {n['codes']}, "
        f"записей журнала — {n['log']}.{warning}\n\n"
        "Это <b>нельзя отменить</b> из бота — восстановить можно только из ежедневного бэкапа.\n\n"
        f"Чтобы подтвердить, отправьте название заведения: <code>{html.quote(club.name)}</code>",
        back(club.id),
    )


@router.message(PF.wipe_confirm, F.text)
async def wipe_confirm(message: Message, db: AsyncSession, state: FSMContext) -> None:
    club = await get_club(db, (await state.get_data())["club_id"])
    await state.clear()
    if message.text.strip().casefold() != club.name.strip().casefold():
        await message.answer("Название не совпало — ничего не удалено.")
        await show_card(message, db, club)
        return
    n = await clubs.wipe_game_data(db, club)
    await message.answer(
        f"✅ Игровые данные заведения «{html.quote(club.name)}» очищены: гостей — {n['guests']}, "
        f"игр — {n['plays']}, промокодов — {n['codes']}, записей журнала — {n['log']}."
    )
    await show_card(message, db, club)


# --- Ввод не того типа в состоянии ------------------------------------------------------


@router.message(StateFilter("*"))
async def unexpected(message: Message, db: AsyncSession, state: FSMContext) -> None:
    if await state.get_state() is None:
        text, markup = await entry(db)
        await message.answer(text, reply_markup=markup)
    else:
        await message.answer("Жду другой ответ. Отправьте его или нажмите /cancel.")
