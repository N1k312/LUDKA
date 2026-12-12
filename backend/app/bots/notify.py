"""Сообщения от бота клуба вне диалога: промокод гостю, уведомление суперадмину клуба, напоминания об оплате."""

import logging
from contextlib import suppress
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from aiogram import Bot, html
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.registry import registry
from app.config import get_settings
from app.models import Club, ClubBot, ClubStaff, PrizeCode, PrizeOption, StaffRole, Subscription
from app.services import subscription
from app.services.business import profile_of

logger = logging.getLogger(__name__)


async def notify_club_owner(db: AsyncSession, club: Club, text: str) -> bool:
    """Сообщение суперадмину клуба через бот клуба. False — бота или суперадмина нет, или Telegram отказал."""
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    owner = await db.scalar(select(ClubStaff).where(ClubStaff.club_id == club.id,
                                                    ClubStaff.role == StaffRole.OWNER))
    if club_bot is None or owner is None:
        return False
    try:
        await registry.get(club_bot).send_message(owner.telegram_id, text)
        return True
    except Exception:  # суперадмин мог не писать боту или заблокировать его
        logger.warning("Не удалось уведомить суперадмина клуба %s", club.id)
        return False


def local_date(value: datetime, club: Club) -> str:
    """Время хранится в UTC, гостю показывается в часовом поясе клуба."""
    return value.astimezone(ZoneInfo(club.timezone)).strftime("%d.%m.%Y")


def local_datetime(value: datetime, club: Club) -> str:
    return value.astimezone(ZoneInfo(club.timezone)).strftime("%d.%m.%Y %H:%M")


def prize_message(club: Club, option: PrizeOption, code: PrizeCode) -> str:
    """Без эмодзи: сообщение гостю должно выглядеть как от клуба, а не как шаблон."""
    profile = profile_of(club)
    return (
        f"Вы выиграли: {html.bold(html.quote(option.title))}\n\n"
        f"Промокод: {html.code(code.code)}\n"
        f"Действует до {local_date(code.expires_at, club)} включительно.\n\n"
        f"Покажите промокод {profile.staff} {profile.genitive} {html.quote(club.name)}, чтобы получить приз."
    )


async def send_prize_text(bot: Bot, chat_id: int, club_id: int, text: str) -> None:
    """Дублирует промокод сообщением уже после ответа Mini App (фоновая задача). Сбой не отменяет выигрыш."""
    try:
        await bot.send_message(chat_id, text)
    except Exception:
        logger.exception("Не удалось отправить промокод гостю клуба %s", club_id)


# --- Напоминания об оплате (фоновая проверка в main.py) ---------------------------------------


def reminder_text(club: Club, sub: Subscription, stage: int, now: datetime) -> str:
    """Суперадмину заведения — через бот заведения. Без эмодзи и без сумм: о цене договаривается владелец."""
    until = subscription.paid_until(sub)
    date = local_date(until, club)
    if stage == subscription.REMIND_SOON:
        what = "пробный период" if sub.current_period_end is None else "оплаченный период"
        return (f"Сервис игр {html.quote(club.name)}: {what} заканчивается {date}.\n"
                "Чтобы игры гостей не прерывались, продлите оплату — свяжитесь с владельцем платформы.")
    if stage == subscription.REMIND_DUE:
        return (f"Срок оплаты сервиса игр {html.quote(club.name)} закончился {date}.\n"
                "Игры пока работают. Продлите оплату, чтобы доступ не приостановили.")
    days = subscription.unpaid_days(sub, now)
    return (f"Сервис игр {html.quote(club.name)} не оплачен {days} дн. (с {date}).\n"
            "Если оплаты не будет, доступ к играм могут приостановить. Свяжитесь с владельцем платформы.")


def owner_reminder_text(club: Club, sub: Subscription, stage: int, now: datetime) -> str | None:
    """Владельцу платформы в пульт — только когда срок прошёл."""
    date = local_date(subscription.paid_until(sub), club)
    if stage == subscription.REMIND_DUE:
        return f"💳 {html.bold(html.quote(club.name))}: срок оплаты закончился {date}. Суперадмину напомнили."
    if stage == subscription.REMIND_OVERDUE:
        return (f"⚠️ {html.bold(html.quote(club.name))}: не оплачено {subscription.unpaid_days(sub, now)} дн. "
                "Продлить или отключить доступ — в пульте.")
    return None


async def send_payment_reminders(db: AsyncSession, now: datetime | None = None) -> int:
    """Отмечает напоминания в базе (commit), потом отправляет. Сбой отправки не повторяется — без спама."""
    now = now or datetime.now(UTC)
    due = await subscription.due_reminders(db, now)
    if not due:
        return 0
    await db.commit()
    from app.platform_bot.setup import platform_bot  # пульт импортирует этот модуль
    pult = platform_bot()
    for club, sub, stage in due:
        await notify_club_owner(db, club, reminder_text(club, sub, stage, now))
        text = owner_reminder_text(club, sub, stage, now)
        if pult is not None and text:
            for owner_id in get_settings().owner_ids:
                with suppress(Exception):  # владелец мог ещё не писать пульту
                    await pult.send_message(owner_id, text)
    return len(due)
