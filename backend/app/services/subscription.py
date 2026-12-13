"""Подписка клуба — учёт оплат. Сама по себе игры не останавливает.

trial (14 дней) → active (оплаченный период) → past_due («не оплачено»).

Подписка продлевается автоматически: когда оплаченный срок прошёл, статус становится
past_due, но игры продолжают работать. Если клуб не платит, владелец платформы
сам отключает доступ в пульте (clubs.status = disabled) и может вернуть его.

Статус выводится из дат: «оплачено до» — это current_period_end, а если клуб
ещё ни разу не платил — trial_ends_at.
canceled — только старые отмены (команда cancel-subscription в консоли): играть нельзя,
пока владелец снова не продлит подписку.
"""

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Club, ClubStatus, Payment, Subscription, SubscriptionStatus

logger = logging.getLogger(__name__)

TRIAL_PERIOD = timedelta(days=14)
DUE_SOON = timedelta(days=3)  # «скоро к оплате» в пульте
UNDO_WINDOW = timedelta(days=7)  # сколько можно отменить последнее продление
PLAYABLE = {SubscriptionStatus.TRIAL, SubscriptionStatus.ACTIVE, SubscriptionStatus.PAST_DUE}


MAX_AMOUNT = Decimal("9999999999.99")  # столько вмещает payments.amount NUMERIC(12, 2)


def parse_amount(raw: str) -> Decimal:
    """«20 000», «20000,50» → Decimal с копейками. ValueError с понятной причиной иначе.

    Отсекает nan, Infinity, слишком большие суммы и суммы, которые после округления
    до копеек становятся нулём (иначе их отвергла бы база).
    """
    try:
        amount = Decimal(raw.strip().replace(" ", "").replace(",", "."))
    except InvalidOperation:
        raise ValueError("Сумма — число, например 20000") from None
    if not amount.is_finite():
        raise ValueError("Сумма — обычное число, например 20000")
    amount = amount.quantize(Decimal("0.01"))
    if amount <= 0:
        raise ValueError("Сумма должна быть больше нуля (минимум 0.01)")
    if amount > MAX_AMOUNT:
        raise ValueError("Сумма слишком большая (максимум 9 999 999 999.99)")
    return amount


def paid_until(sub: Subscription) -> datetime | None:
    return sub.current_period_end or sub.trial_ends_at


def compute_status(sub: Subscription, now: datetime) -> SubscriptionStatus:
    if sub.status == SubscriptionStatus.CANCELED:
        return SubscriptionStatus.CANCELED
    until = paid_until(sub)
    if until is not None and now < until:
        return SubscriptionStatus.ACTIVE if sub.current_period_end else SubscriptionStatus.TRIAL
    return SubscriptionStatus.PAST_DUE  # не оплачено — но игры не останавливаются сами


def unpaid_days(sub: Subscription, now: datetime) -> int:
    """Сколько полных дней прошло после «оплачено до» (0 — оплачено)."""
    until = paid_until(sub)
    return max(0, (now - until).days) if until and now >= until else 0


def allows_play(sub: Subscription | None, now: datetime) -> bool:
    return sub is not None and compute_status(sub, now) in PLAYABLE


def new_trial(club_id: int, now: datetime | None = None) -> Subscription:
    now = now or datetime.now(UTC)
    return Subscription(
        club_id=club_id, status=SubscriptionStatus.TRIAL, trial_ends_at=now + TRIAL_PERIOD
    )


async def refresh_statuses(db: AsyncSession, now: datetime | None = None) -> int:
    """Переводит статусы по датам (trial/active → past_due). Возвращает число изменений."""
    now = now or datetime.now(UTC)
    changed = 0
    for sub in await db.scalars(
        select(Subscription).where(Subscription.status != SubscriptionStatus.CANCELED)
    ):
        status = compute_status(sub, now)
        if status != sub.status:
            logger.info("Подписка клуба %s: %s → %s", sub.club_id, sub.status, status)
            sub.status = status
            changed += 1
    await db.flush()
    return changed


async def extend(
    db: AsyncSession,
    sub: Subscription,
    days: int,
    amount: Decimal | None = None,
    comment: str | None = None,
    now: datetime | None = None,
) -> Payment | None:
    """Продление после оплаты счётом или переводом.

    Новый период начинается с конца текущего, если он ещё не истёк (оплата заранее
    не теряет дни), иначе — с текущего момента.
    """
    now = now or datetime.now(UTC)
    until = paid_until(sub)
    sub.undo_at, sub.undo_period_end, sub.undo_status = now, sub.current_period_end, sub.status.value
    start = until if until and until > now and sub.status != SubscriptionStatus.CANCELED else now
    sub.current_period_end = start + timedelta(days=days)
    sub.status = SubscriptionStatus.ACTIVE

    payment = None
    if amount is not None:
        payment = Payment(club_id=sub.club_id, amount=amount, paid_at=now, days=days, comment=comment)
        db.add(payment)
    await db.flush()
    sub.undo_payment_id = payment.id if payment else None
    await db.flush()
    return payment


def can_undo(sub: Subscription | None, now: datetime | None = None) -> bool:
    """Последнее продление можно отменить в течение UNDO_WINDOW — на случай, если нажали не тот срок."""
    return bool(sub and sub.undo_at and (now or datetime.now(UTC)) - sub.undo_at < UNDO_WINDOW)


async def undo_extend(db: AsyncSession, sub: Subscription, now: datetime | None = None) -> bool:
    """Отменяет последнее продление: срок и статус — как были, записанная им оплата удаляется."""
    if not can_undo(sub, now):
        return False
    if sub.undo_payment_id:
        await db.execute(delete(Payment).where(Payment.id == sub.undo_payment_id, Payment.club_id == sub.club_id))
    sub.current_period_end = sub.undo_period_end
    sub.status = SubscriptionStatus(sub.undo_status)
    sub.undo_at = sub.undo_period_end = sub.undo_status = sub.undo_payment_id = None
    await db.flush()
    return True


def days_word(n: int) -> str:
    """5 → «5 дней», 1 → «1 день», 3 → «3 дня»."""
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} день"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} дня"
    return f"{n} дней"


async def cancel(db: AsyncSession, sub: Subscription) -> None:
    sub.status = SubscriptionStatus.CANCELED
    await db.flush()


async def last_payment(db: AsyncSession, club_id: int) -> Payment | None:
    """Последняя оплата с известным сроком — для кнопки «Как в прошлый раз»."""
    return await db.scalar(
        select(Payment).where(Payment.club_id == club_id, Payment.days.is_not(None))
        .order_by(Payment.paid_at.desc(), Payment.id.desc()).limit(1)
    )


# --- Напоминания об оплате ---------------------------------------------------------------------
# Этапы: 1 — до конца срока 3 дня и меньше, 2 — срок закончился, 3 — не оплачено неделю.
# О каждом сроке «оплачено до» каждое напоминание уходит один раз; если сервер был выключен и
# этап пропущен, приходит только последний. Отключённым заведениям и старым отменам — не пишем.
REMIND_SOON, REMIND_DUE, REMIND_OVERDUE = 1, 2, 3
OVERDUE_AFTER = timedelta(days=7)


def reminder_stage(sub: Subscription, now: datetime) -> int:
    until = paid_until(sub)
    if until is None:
        return 0
    if now >= until + OVERDUE_AFTER:
        return REMIND_OVERDUE
    if now >= until:
        return REMIND_DUE
    if now >= until - DUE_SOON:
        return REMIND_SOON
    return 0


async def due_reminders(db: AsyncSession, now: datetime | None = None) -> list[tuple[Club, Subscription, int]]:
    """Кому пора напомнить; сразу помечает напоминание отправленным (вызывающий делает commit до отправки)."""
    now = now or datetime.now(UTC)
    rows = await db.execute(
        select(Club, Subscription).join(Subscription, Subscription.club_id == Club.id)
        .where(Club.status == ClubStatus.ACTIVE, Subscription.status != SubscriptionStatus.CANCELED)
    )
    due = []
    for club, sub in rows.all():
        stage = reminder_stage(sub, now)
        sent = sub.reminder_stage if sub.reminded_until == paid_until(sub) else 0
        if stage > sent:
            sub.reminded_until = paid_until(sub)
            sub.reminder_stage = stage
            due.append((club, sub, stage))
    await db.flush()
    return due
