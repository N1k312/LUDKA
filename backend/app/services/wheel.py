"""Игры клуба: колесо, стаканчики, кейс. Результат определяет только сервер, криптостойким генератором.

Призы (prize_options) и лимит (clubs.cooldown_seconds) — общие для всех игр клуба: сыграл в любую
игру — остальные ждут вместе с ней. Свой у игры только выключатель (games_config).
Игра атомарна: строка гостя блокируется (SELECT ... FOR UPDATE), поэтому два одновременных
нажатия выполняются по очереди, и второе упирается в лимит.

Стаканчики: в момент выбора сервер разыгрывает содержимое всех шести стаканчиков, у каждого
своя случайность с весами призов; гость получает то, что под выбранным, и видит остальные.
Выбор гостя на вероятность не влияет. Кейс и колесо — один розыгрыш, анимация только показывает его.
"""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Club,
    ClubStatus,
    GameConfig,
    GameType,
    Guest,
    GuestWait,
    Play,
    PrizeCode,
    PrizeOption,
    Subscription,
)
from app.services import branding, subscription, visits
from app.services.business import after_visit, profile_of, visit_words
from app.services.codes import new_unique_code
from app.services.guests import can_play, is_registered, wait_key

GAMES = (GameType.WHEEL, GameType.CUPS, GameType.CASE)
GAME_TITLES = {GameType.WHEEL: "Колесо", GameType.CUPS: "Стаканчики", GameType.CASE: "Кейс"}
GAME_ICONS = {GameType.WHEEL: "🎡", GameType.CUPS: "🥤", GameType.CASE: "📦"}
CUPS_COUNT = 6


class SpinError(Exception):
    def __init__(self, code: str, message: str, next_spin_at: datetime | None = None):
        super().__init__(message)
        self.code, self.message, self.next_spin_at = code, message, next_spin_at


@dataclass
class SpinResult:
    option: PrizeOption
    code: PrizeCode | None
    next_spin_at: datetime | None  # None — режим «после визита»: следующая игра после следующего визита
    # Стаканчики: что было под каждым (выбранный — под индексом choice).
    layout: list[PrizeOption] | None = None


def pick_option(options: list[PrizeOption]) -> PrizeOption:
    """Взвешенный случайный выбор через secrets (не random)."""
    candidates = [o for o in options if o.weight > 0]
    total = sum(o.weight for o in candidates)
    if total == 0:
        raise SpinError("no_prizes", "Призы ещё не настроены")
    point = secrets.randbelow(total)
    for option in candidates:
        if point < option.weight:
            return option
        point -= option.weight
    raise AssertionError("unreachable")


async def prize_options(db: AsyncSession, club_id: int) -> list[PrizeOption]:
    return list(
        await db.scalars(
            select(PrizeOption)
            .where(
                PrizeOption.club_id == club_id,
                PrizeOption.active.is_(True),
            )
            .order_by(PrizeOption.position, PrizeOption.id)
        )
    )


async def game_config(db: AsyncSession, club_id: int, game: GameType) -> GameConfig | None:
    return await db.get(GameConfig, (club_id, game))


async def wheel_config(db: AsyncSession, club_id: int) -> GameConfig | None:
    return await game_config(db, club_id, GameType.WHEEL)


async def last_play_at(db: AsyncSession, guest: Guest) -> datetime | None:
    """Последняя игра гостя — в любой игре клуба."""
    return await db.scalar(
        select(Play.played_at)
        .where(
            Play.club_id == guest.club_id,
            Play.guest_id == guest.id,
        )
        .order_by(Play.played_at.desc())
        .limit(1)
    )


async def next_spin_at(db: AsyncSession, guest: Guest, club: Club) -> datetime | None:
    """Когда можно играть снова (лимит один на все игры); None — можно сейчас.

    В режиме «после визита» лимита по времени нет — всегда None (см. visits).
    """
    if after_visit(club):
        return None
    now = datetime.now(UTC)
    last = await last_play_at(db, guest)
    if last is None:
        # Гость мог удалить свои данные (/forget) и зарегистрироваться заново: ожидание сохраняется.
        wait = await db.get(GuestWait, (club.id, wait_key(club.id, guest.telegram_id)))
        if wait is None or wait.until <= now:
            return None
        if club.cooldown_reset_at is not None and wait.created_at <= club.cooldown_reset_at:
            return None  # «Сбросить ожидание всем» действует и на них
        return wait.until
    if club.cooldown_reset_at is not None and last <= club.cooldown_reset_at:
        return None
    available = last + timedelta(seconds=club.cooldown_seconds)
    return available if available > now else None


async def is_available(db: AsyncSession, club: Club) -> bool:
    """Акция работает: клуб активен и подписка позволяет играть."""
    sub = await db.get(Subscription, club.id)
    return club.status == ClubStatus.ACTIVE and subscription.allows_play(sub, datetime.now(UTC))


async def play(
    db: AsyncSession, club: Club, guest_id: int, game: GameType, choice: int | None = None
) -> SpinResult:
    """Проверки, розыгрыш, запись игры и промокода — в одной транзакции вызывающего кода."""
    now = datetime.now(UTC)
    if game == GameType.CUPS and (choice is None or not 0 <= choice < CUPS_COUNT):
        raise SpinError("bad_choice", "Выберите стаканчик")
    guest = await db.scalar(
        select(Guest)
        .where(Guest.club_id == club.id, Guest.id == guest_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if guest is None or not can_play(club, guest):
        message = ("Укажите логин в системе клуба — по нему выдают приз"
                   if guest is not None and is_registered(guest) else "Сначала зарегистрируйтесь в боте")
        raise SpinError("registration_required", message)
    if not await is_available(db, club):
        raise SpinError("unavailable", "Акция временно недоступна")

    config = await game_config(db, club.id, game)
    if config is None or not config.enabled:
        raise SpinError("game_disabled", "Эта игра сейчас выключена")

    credit = None
    if after_visit(club):
        # Барбершоп: вместо лимита по времени — попытка за визит.
        credit = await visits.take(db, guest, now)
        if credit is None:
            v = visit_words(club)
            raise SpinError("visit_required", f"Игра откроется после {v.gen}: покажите свой QR {profile_of(club).staff}")
    else:
        wait_until = await next_spin_at(db, guest, club)
        if wait_until is not None:
            raise SpinError("cooldown", "Следующая игра ещё недоступна", next_spin_at=wait_until)

    options = await prize_options(db, club.id)
    layout = None
    if game == GameType.CUPS:
        layout = [pick_option(options) for _ in range(CUPS_COUNT)]
        option = layout[choice]
    else:
        option = pick_option(options)

    play_row = Play(
        club_id=club.id,
        guest_id=guest.id,
        game_type=game,
        prize_option_id=option.id,
        played_at=now,
    )
    db.add(play_row)
    await db.flush()
    if credit is not None:
        credit.play_id = play_row.id

    code = None
    if not option.is_empty:
        code = PrizeCode(
            code=await new_unique_code(db, branding.code_prefix(club)),
            club_id=club.id,
            guest_id=guest.id,
            prize_option_id=option.id,
            play_id=play_row.id,
            title=option.title,
            created_at=now,
            expires_at=now + timedelta(days=option.ttl_days),
        )
        db.add(code)
        await db.flush()

    return SpinResult(
        option=option,
        code=code,
        next_spin_at=None if credit is not None else now + timedelta(seconds=club.cooldown_seconds),
        layout=layout,
    )


async def spin(db: AsyncSession, club: Club, guest_id: int) -> SpinResult:
    return await play(db, club, guest_id, GameType.WHEEL)
