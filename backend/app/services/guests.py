"""Гости клуба: создание, телефон, согласие.

Один человек в двух клубах — две независимые записи гостя.
Номер телефона не пишется в логи.
"""

import hashlib
import hmac
import re
from datetime import UTC, datetime

from aiogram.types import User
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Club, Guest
from app.services.business import club_login as club_needs_login


class PhoneTakenError(Exception):
    """Номер уже привязан к другому гостю этого клуба."""


def normalize_phone(raw: str) -> str:
    """Telegram присылает номер то с «+», то без: храним как +цифры."""
    digits = re.sub(r"\D", "", raw)
    if not 7 <= len(digits) <= 15:
        raise ValueError("Некорректный номер телефона")
    return f"+{digits}"


def is_registered(guest: Guest) -> bool:
    """Номер и согласие есть. Играть — can_play: в ПК-клубе нужен ещё логин."""
    return guest.phone is not None and guest.consent_at is not None


LOGIN_MAX = 32


def needs_login(club: Club, guest: Guest) -> bool:
    """ПК-клуб, а гость ещё не указал логин в системе клуба."""
    return club_needs_login(club) and not guest.club_login


def can_play(club: Club, guest: Guest) -> bool:
    return is_registered(guest) and not needs_login(club, guest)


def normalize_login(raw: str | None) -> str | None:
    """Логин в системе клуба: 2–32 видимых символа, без переводов строк и команд. None — не подходит."""
    text = " ".join((raw or "").split())
    if not 2 <= len(text) <= LOGIN_MAX or text.startswith("/") or not text.isprintable():
        return None
    return text


async def set_login(db: AsyncSession, guest: Guest, raw: str) -> str:
    """Сохраняет логин; ValueError — не похоже на логин."""
    login = normalize_login(raw)
    if login is None:
        raise ValueError(f"Логин — от 2 до {LOGIN_MAX} символов")
    guest.club_login = login
    await db.flush()
    return login


async def get_or_create_guest(db: AsyncSession, club: Club, user: User) -> Guest:
    """Находит гостя клуба по Telegram id или создаёт его; обновляет username и имя.

    INSERT ... ON CONFLICT защищает от дубля при двух одновременных /start.
    """
    stmt = (
        insert(Guest)
        .values(
            club_id=club.id,
            telegram_id=user.id,
            username=user.username,
            first_name=user.first_name,
        )
        .on_conflict_do_update(
            index_elements=[Guest.club_id, Guest.telegram_id],
            set_={"username": user.username, "first_name": user.first_name},
        )
        .returning(Guest)
    )
    return (await db.scalars(stmt, execution_options={"populate_existing": True})).one()


async def set_phone(db: AsyncSession, guest: Guest, raw_phone: str) -> None:
    phone = normalize_phone(raw_phone)
    if guest.phone == phone:
        return
    other = await db.scalar(
        select(Guest.id).where(
            Guest.club_id == guest.club_id, Guest.phone == phone, Guest.id != guest.id
        )
    )
    if other is not None:
        raise PhoneTakenError
    guest.phone = phone
    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError:
        # Одновременная регистрация того же номера другим аккаунтом.
        raise PhoneTakenError from None


async def accept_consent(db: AsyncSession, guest: Guest) -> None:
    if guest.consent_at is None:
        guest.consent_at = datetime.now(UTC)
        await db.flush()


def wait_key(club_id: int, telegram_id: int) -> str:
    """Ключ ожидания удалившего данные гостя: HMAC, из которого Telegram id не восстановить."""
    secret = get_settings().encryption_key.get_secret_value().encode()
    return hmac.new(secret, f"wait:{club_id}:{telegram_id}".encode(), hashlib.sha256).hexdigest()
