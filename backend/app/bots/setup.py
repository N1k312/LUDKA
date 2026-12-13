"""Подключение бота к клубу и настройка бота в Telegram."""

import secrets
from collections.abc import Iterable

from aiogram import Bot
from aiogram.types import BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, WebAppInfo
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.registry import registry
from app.config import get_settings
from app.crypto import encrypt
from app.models import BotStatus, Club, ClubBot, ClubStaff
from app.services.business import profile_of

ALLOWED_UPDATES = ["message", "callback_query"]

# Кнопка Mini App у поля ввода и в сообщениях бота заведения (решение владельца 2026-12-13: вместо «Играть» —
# в приложении не только игры, но и призы, правила, касса для сотрудников).
OPEN_APP = "Открыть приложение"


def open_keyboard(bot_id: int, tab: str | None = None) -> InlineKeyboardMarkup:
    """Одна кнопка «Открыть приложение» под ответом гостю: всё делается в Mini App (решение 2026-12-11).
    `tab` — сразу на вкладке (prizes, more)."""
    url = get_settings().webapp_url_for(bot_id) + (f"&tab={tab}" if tab else "")
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=OPEN_APP, web_app=WebAppInfo(url=url))]])

# Меню команд в боте заведения спрятано (решение владельца 2026-12-12): всё делается в Mini App
# (кнопка «Открыть приложение»). Команды /rules, /privacy, /forget, /admin работают, если их набрать, — запасной путь.


class BotSetupError(Exception):
    """Понятная ошибка для суперадмина (без токена в тексте)."""


def platform_bot_id() -> int | None:
    """Telegram id бота платформы — первая часть его токена до двоеточия."""
    token = get_settings().platform_bot_token
    head = token.get_secret_value().split(":", 1)[0] if token else ""
    return int(head) if head.isdigit() else None


def webhook_url(bot_id: int) -> str:
    return f"{get_settings().base_url}/tg/{bot_id}"


def _require_https() -> None:
    if not get_settings().base_url.startswith("https://"):
        raise BotSetupError(
            "PUBLIC_BASE_URL должен начинаться с https:// — Telegram не шлёт вебхуки на http. "
            "При разработке укажите адрес туннеля cloudflared."
        )


async def configure_bot(bot: Bot, club_bot: ClubBot, club: Club, staff_ids: Iterable[int] = ()) -> None:
    """Вебхук с секретом, кнопка Mini App, описание бота; меню команд — пустое (у всех, и у сотрудников)."""
    settings = get_settings()
    await bot.set_webhook(
        url=webhook_url(club_bot.bot_id),
        secret_token=club_bot.webhook_secret,
        allowed_updates=ALLOWED_UPDATES,
    )
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(
            text=OPEN_APP, web_app=WebAppInfo(url=settings.webapp_url_for(club_bot.bot_id))
        )
    )
    await bot.delete_my_commands()
    # Раньше сотрудникам и владельцам ставилось своё меню с /admin — убираем и его.
    for telegram_id in {*settings.owner_ids, *staff_ids}:
        await reset_commands(bot, telegram_id)
    await describe_bot(bot, club)


async def describe_bot(bot: Bot, club: Club) -> None:
    """Описание бота в Telegram — словами типа заведения («Бот кофейни …»)."""
    profile = profile_of(club)
    await bot.set_my_description(
        description=(
            f"Бот {profile.genitive} «{club.name}».\n\n"
            f"Играйте в бесплатные мини-игры и выигрывайте бонусы {profile.genitive}: {profile.bonuses}."
        )
    )
    await bot.set_my_short_description(
        short_description=f"Игры {profile.genitive} «{club.name}»: бесплатные бонусы за игру."
    )


async def connect_bot(db: AsyncSession, club: Club, token: str) -> ClubBot:
    """Проверяет токен через getMe, сохраняет его зашифрованным и настраивает бота.

    Вызывающий код делает commit; если Telegram вернул ошибку, изменения откатываются.
    """
    _require_https()
    bot = registry.bot_for_token(token)
    me = await bot.get_me()
    if me.id == platform_bot_id():
        # Иначе вебхук бота платформы переставится на /tg/<id>, и пульт перестанет работать.
        raise BotSetupError("Это токен бота платформы. Для заведения нужен отдельный бот из @BotFather")

    existing = await db.get(ClubBot, me.id)
    if existing is not None and existing.club_id != club.id:
        raise BotSetupError(f"Бот @{me.username} уже подключён к другому заведению")

    current = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    if current is not None and current.bot_id != me.id:
        raise BotSetupError(f"У заведения уже подключён другой бот: @{current.username}")

    club_bot = existing or ClubBot(bot_id=me.id, club_id=club.id)
    club_bot.username = me.username or ""
    club_bot.token_encrypted = encrypt(token)
    club_bot.webhook_secret = secrets.token_urlsafe(32)
    club_bot.status = BotStatus.ACTIVE
    db.add(club_bot)
    await db.flush()

    await configure_bot(bot, club_bot, club, await staff_ids(db, club))
    registry.forget(me.id)
    return club_bot


async def refresh_bot(db: AsyncSession, club_bot: ClubBot) -> None:
    """Повторно настраивает бота: нужно после смены PUBLIC_BASE_URL (например, нового туннеля)."""
    _require_https()
    club = await db.get(Club, club_bot.club_id)
    await configure_bot(registry.get(club_bot), club_bot, club, await staff_ids(db, club))


async def staff_ids(db: AsyncSession, club: Club) -> list[int]:
    return list(await db.scalars(select(ClubStaff.telegram_id).where(ClubStaff.club_id == club.id)))


async def reset_commands(bot: Bot, telegram_id: int) -> None:
    """Убирает личное меню команд человека (старое меню сотрудника с /admin)."""
    try:
        await bot.delete_my_commands(scope=BotCommandScopeChat(chat_id=telegram_id))
    except Exception:
        pass
