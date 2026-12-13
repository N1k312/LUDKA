"""Автоудаление неактивных гостей: срок хранения персональных данных — 24 месяца без активности."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.models import Guest, Play, PlayCredit, PrizeCode, PrizeOption
from app.services.retention import delete_inactive_guests
from tests.test_guests import make_club

OLD = timedelta(days=731)
RECENT = timedelta(days=100)


async def guest(session, club, telegram_id: int, created_ago: timedelta) -> Guest:
    g = Guest(club_id=club.id, telegram_id=telegram_id, phone=f"+7701{telegram_id:07d}",
              consent_at=datetime.now(UTC) - created_ago, created_at=datetime.now(UTC) - created_ago)
    session.add(g)
    await session.flush()
    return g


async def play(session, club, g: Guest, ago: timedelta, redeemed_ago: timedelta | None = None) -> None:
    prize = PrizeOption(club_id=club.id, title="Скидка", weight=1)
    session.add(prize)
    await session.flush()
    p = Play(club_id=club.id, guest_id=g.id, game_type="wheel", prize_option_id=prize.id,
             played_at=datetime.now(UTC) - ago)
    session.add(p)
    await session.flush()
    session.add(PrizeCode(code=f"R{g.id}X{int(ago.days)}", club_id=club.id, guest_id=g.id, prize_option_id=prize.id,
                          play_id=p.id, title="Скидка", expires_at=datetime.now(UTC) - ago + timedelta(days=14),
                          redeemed_at=datetime.now(UTC) - redeemed_ago if redeemed_ago else None))
    await session.flush()


async def ids(session) -> set[int]:
    return set(await session.scalars(select(Guest.telegram_id)))


async def test_only_guests_without_activity_for_24_months_are_deleted(session):
    club = await make_club(session, "Клуб А")
    other = await make_club(session, "Клуб Б")
    silent = await guest(session, club, 1, OLD)                      # давно зарегистрировался и пропал
    await play(session, club, silent, OLD)
    await guest(session, club, 2, RECENT)                            # новый
    old_but_playing = await guest(session, club, 3, OLD)            # старый, но играл недавно
    await play(session, club, old_but_playing, RECENT)
    old_redeemed = await guest(session, club, 4, OLD)               # играл давно, приз погасили недавно
    await play(session, club, old_redeemed, OLD, redeemed_ago=RECENT)
    old_visit = await guest(session, club, 5, OLD)                  # барбершоп: недавно отметили визит
    session.add(PlayCredit(club_id=club.id, guest_id=old_visit.id, granted_by=9,
                           granted_at=datetime.now(UTC) - RECENT, expires_at=datetime.now(UTC)))
    await guest(session, other, 6, OLD)                              # другой клуб — тоже по сроку

    assert await delete_inactive_guests(session) == 2

    assert await ids(session) == {2, 3, 4, 5}
    # Каскадом ушли его игры и промокоды
    assert await session.scalar(select(func.count()).select_from(Play).where(Play.guest_id == silent.id)) == 0
    assert await session.scalar(select(func.count()).select_from(PrizeCode).where(PrizeCode.guest_id == silent.id)) == 0


async def test_retention_period_comes_from_settings(session, monkeypatch):
    from app.config import get_settings

    club = await make_club(session, "Клуб А")
    await guest(session, club, 1, timedelta(days=400))
    assert await delete_inactive_guests(session) == 0  # 24 месяца ещё не прошли

    monkeypatch.setattr(get_settings(), "guest_retention_days", 365)
    assert await delete_inactive_guests(session) == 1
