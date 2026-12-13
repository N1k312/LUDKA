"""Игра после визита (барбершоп): сотрудник отмечает визит — гость получает одну попытку.

Как это выглядит:
  гость показывает личный QR из Mini App → сотрудник сканирует его сканером в боте клуба →
  подтверждает «Начислить попытку» → гостю приходит сообщение, он играет в любую игру.

QR гостя — строка VISIT-<guest_id>-<подпись>. Подпись — HMAC от (клуб, гость) на ключе
шифрования платформы: QR другого клуба или подделанный id в этом клубе не примется.

Правила: неиспользованная попытка у гостя одна (не копятся); отметить визит одному гостю
можно раз в сутки по времени клуба; попытка сгорает через CREDIT_TTL_DAYS дней.
Лимит по времени (cooldown) в режиме «после визита» не действует.
"""

import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Club, Guest, PlayCredit, PrizeCode
from app.services.guests import is_registered
from app.services.stats import day_start_utc

CREDIT_TTL_DAYS = 14
TOKEN_PREFIX = "VISIT-"
TOKEN_RE = re.compile(r"^\s*VISIT-(\d{1,19})-([0-9a-f]{16})\s*$", re.IGNORECASE)


class VisitError(Exception):
    """Понятная причина отказа для сотрудника."""


def _signature(club_id: int, guest_id: int) -> str:
    key = get_settings().encryption_key.get_secret_value().encode()
    return hmac.new(key, f"visit:{club_id}:{guest_id}".encode(), hashlib.sha256).hexdigest()[:16]


def guest_token(guest: Guest) -> str:
    """Содержимое личного QR гостя."""
    return f"{TOKEN_PREFIX}{guest.id}-{_signature(guest.club_id, guest.id)}"


def is_token(text: str) -> bool:
    return bool(TOKEN_RE.match(text or ""))


def guest_id_from_token(club: Club, text: str) -> int | None:
    """id гостя этого клуба из QR; None — не QR гостя, чужой клуб или подделка."""
    m = TOKEN_RE.match(text or "")
    if not m:
        return None
    guest_id = int(m.group(1))
    if not hmac.compare_digest(m.group(2).lower(), _signature(club.id, guest_id)):
        return None
    return guest_id


async def find_guest(db: AsyncSession, club: Club, guest_id: int) -> Guest | None:
    return await db.scalar(select(Guest).where(Guest.club_id == club.id, Guest.id == guest_id))


async def active_credit(db: AsyncSession, guest: Guest, now: datetime | None = None) -> PlayCredit | None:
    """Неиспользованная и не сгоревшая попытка гостя."""
    now = now or datetime.now(UTC)
    return await db.scalar(
        select(PlayCredit)
        .where(PlayCredit.club_id == guest.club_id, PlayCredit.guest_id == guest.id,
               PlayCredit.used_at.is_(None), PlayCredit.expires_at > now)
        .order_by(PlayCredit.expires_at)
        .limit(1)
    )


async def active_codes(db: AsyncSession, guest: Guest, now: datetime | None = None) -> list[PrizeCode]:
    """Непогашенные и не истёкшие промокоды гостя — их показывают мастеру по QR гостя."""
    now = now or datetime.now(UTC)
    return list(await db.scalars(
        select(PrizeCode)
        .where(PrizeCode.club_id == guest.club_id, PrizeCode.guest_id == guest.id,
               PrizeCode.redeemed_at.is_(None), PrizeCode.expires_at > now)
        .order_by(PrizeCode.expires_at)
    ))


async def grant(db: AsyncSession, club: Club, guest_id: int, staff_id: int) -> tuple[Guest, PlayCredit]:
    """Начисляет попытку за визит. Строка гостя блокируется: два сканирования подряд не дадут две попытки."""
    guest = await db.scalar(
        select(Guest).where(Guest.club_id == club.id, Guest.id == guest_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if guest is None:
        raise VisitError("Гость не найден.")
    if not is_registered(guest):
        raise VisitError("Гость ещё не закончил регистрацию в боте — попросите его открыть бота и пройти её.")
    now = datetime.now(UTC)
    current = await active_credit(db, guest, now)
    if current is not None:
        raise VisitError("У гостя уже есть неиспользованная попытка — пусть сначала сыграет.")
    today = await db.scalar(
        select(func.count()).select_from(PlayCredit)
        .where(PlayCredit.club_id == club.id, PlayCredit.guest_id == guest.id,
               PlayCredit.granted_at >= day_start_utc(club, now))
    )
    if today:
        raise VisitError("Сегодня этому гостю уже начислена попытка. Следующая — завтра.")
    credit = PlayCredit(club_id=club.id, guest_id=guest.id, granted_by=staff_id, granted_at=now,
                        expires_at=now + timedelta(days=CREDIT_TTL_DAYS))
    db.add(credit)
    await db.flush()
    return guest, credit


async def take(db: AsyncSession, guest: Guest, now: datetime) -> PlayCredit | None:
    """Попытка для игры (гость уже заблокирован в play). None — попытки нет."""
    credit = await active_credit(db, guest, now)
    if credit is not None:
        credit.used_at = now
    return credit


async def visits_today(db: AsyncSession, club: Club) -> int:
    return await db.scalar(
        select(func.count()).select_from(PlayCredit)
        .where(PlayCredit.club_id == club.id, PlayCredit.granted_at >= day_start_utc(club))
    )


RETURN_WINDOW_DAYS = 60


async def visits_by_staff(db: AsyncSession, club: Club, since: datetime) -> list[tuple[int, int]]:
    """(Telegram id сотрудника, сколько визитов отметил) с момента since, больше — выше."""
    count = func.count().label("n")
    rows = await db.execute(
        select(PlayCredit.granted_by, count)
        .where(PlayCredit.club_id == club.id, PlayCredit.granted_at >= since)
        .group_by(PlayCredit.granted_by).order_by(count.desc(), PlayCredit.granted_by)
    )
    return [(staff_id, n) for staff_id, n in rows]


async def return_stats(db: AsyncSession, club: Club, days: int = RETURN_WINDOW_DAYS) -> tuple[int, int, int]:
    """За последние days дней: (визитов, гостей с визитом, из них пришли 2 раза и больше)."""
    since = datetime.now(UTC) - timedelta(days=days)
    per_guest = (
        select(PlayCredit.guest_id, func.count().label("n"))
        .where(PlayCredit.club_id == club.id, PlayCredit.granted_at >= since)
        .group_by(PlayCredit.guest_id).subquery()
    )
    total, guests, returning = (await db.execute(select(
        func.coalesce(func.sum(per_guest.c.n), 0), func.count(),
        func.count().filter(per_guest.c.n >= 2),
    ))).one()
    return int(total), guests, returning
