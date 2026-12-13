"""Автоудаление неактивных гостей — срок хранения персональных данных (закон РК № 94-V).

Гость, у которого `GUEST_RETENTION_DAYS` (по умолчанию 730 — 24 месяца, решение владельца 2026-12-13)
не было никакой активности — ни регистрации, ни игр, ни начисленных попыток, ни погашенных призов, —
удаляется целиком, как при /forget: запись гостя, а каскадом игры, промокоды и попытки.
Ожидание (`guest_waits`) не нужно: лимит игр (не больше 30 дней) давно прошёл, а промокоды
(не дольше 365 дней) давно истекли. Журнал проверок (`redemption_log`) данных гостя не содержит.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Guest, Play, PlayCredit, PrizeCode

logger = logging.getLogger(__name__)

# Удаляем порциями: один проход не держит долгую транзакцию даже на большой базе.
BATCH = 500


def cutoff(now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)) - timedelta(days=get_settings().guest_retention_days)


def _last_activity():
    """Последняя активность гостя: самое позднее из регистрации, согласия, игр, попыток и погашений."""
    def last(column, owner):
        return (select(func.max(column))
                .where(owner.club_id == Guest.club_id, owner.guest_id == Guest.id)
                .scalar_subquery())

    return func.greatest(
        Guest.created_at,
        func.coalesce(Guest.consent_at, Guest.created_at),
        func.coalesce(last(Play.played_at, Play), Guest.created_at),
        func.coalesce(last(PlayCredit.granted_at, PlayCredit), Guest.created_at),
        func.coalesce(last(PrizeCode.redeemed_at, PrizeCode), Guest.created_at),
    )


async def inactive_guest_ids(db: AsyncSession, now: datetime | None = None, limit: int = BATCH) -> list[int]:
    rows = await db.scalars(select(Guest.id).where(_last_activity() < cutoff(now)).order_by(Guest.id).limit(limit))
    return list(rows)


async def delete_inactive_guests(db: AsyncSession, now: datetime | None = None) -> int:
    """Удаляет всех неактивных гостей всех заведений. Возвращает, сколько удалено (commit — внутри, порциями)."""
    total = 0
    while ids := await inactive_guest_ids(db, now):
        await db.execute(delete(Guest).where(Guest.id.in_(ids)))
        await db.commit()
        total += len(ids)
        if len(ids) < BATCH:
            break
    if total:
        logger.info("Удалены данные неактивных гостей: %s (нет активности %s дн.)",
                    total, get_settings().guest_retention_days)
    return total
