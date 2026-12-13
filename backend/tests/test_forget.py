"""Гость удаляет свои данные (/forget) и смотрит, как они обрабатываются (/privacy).

Закон РК о персональных данных (ст. 8): согласие можно отозвать. Удаление не должно обходить лимит игр.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.bots.handlers import FORGET_NO, FORGET_YES
from app.models import Club, GuestWait, Play, PrizeCode, PrizeOption
from app.services.wheel import next_spin_at
from tests.botkit import GUEST_ID, callback_update, message_update
from app.bots.setup import connect_bot
from tests.botkit import BotClient
from tests.test_guests import TOKEN_A, TOKEN_B, get_guest, make_club, register

OTHER = 556


@pytest.fixture
async def bot_a(session, telegram, client) -> BotClient:
    return BotClient(client, telegram, await connect_bot(session, await make_club(session, "Клуб А"), TOKEN_A))


@pytest.fixture
async def bot_b(session, telegram, client) -> BotClient:
    return BotClient(client, telegram, await connect_bot(session, await make_club(session, "Клуб Б"), TOKEN_B))


async def played(session, club_id: int, guest_id: int, ago: timedelta = timedelta(0)) -> None:
    prize = PrizeOption(club_id=club_id, title="Скидка", weight=1)
    session.add(prize)
    await session.flush()
    play = Play(club_id=club_id, guest_id=guest_id, game_type="wheel", prize_option_id=prize.id,
                played_at=datetime.now(UTC) - ago)
    session.add(play)
    await session.flush()
    session.add(PrizeCode(code=f"T{guest_id}X", club_id=club_id, guest_id=guest_id, prize_option_id=prize.id,
                          play_id=play.id, title="Скидка", expires_at=datetime.now(UTC) + timedelta(days=7)))
    await session.flush()


async def test_consent_text_names_operator_transfer_and_forget(bot_a):
    [ask] = await bot_a.send(message_update("/start"))
    for words in ("оператору платформы", "Cloudflare", "/privacy", "/forget", "случайно"):
        assert words in ask.text


async def test_privacy_explains_data(bot_a):
    [reply] = await bot_a.send(message_update("/privacy"))
    assert "Ваши данные" in reply.text and "Клуб А" in reply.text
    assert "последние 4 цифры" in reply.text and "/forget" in reply.text
    assert "24 месяца" in reply.text and '/api/legal/privacy">Политика обработки данных</a>' in reply.text


async def test_forget_asks_before_deleting(session, bot_a):
    await register(bot_a)
    [ask] = await bot_a.send(message_update("/forget"))
    buttons = [b.callback_data for b in ask.reply_markup.inline_keyboard[0]]
    assert buttons == [FORGET_YES, FORGET_NO] and "нельзя" in ask.text

    await bot_a.send(callback_update(FORGET_NO))
    assert "остаются" in bot_a.edited()[0].text
    assert (await get_guest(session, bot_a.club_bot.club_id)).phone is not None


async def test_forget_deletes_guest_plays_and_codes(session, bot_a):
    club_id = bot_a.club_bot.club_id
    await register(bot_a)
    guest = await get_guest(session, club_id)
    await played(session, club_id, guest.id)

    await bot_a.send(callback_update(FORGET_YES))
    assert "удалены" in bot_a.edited()[0].text

    session.expunge_all()
    assert await get_guest(session, club_id) is None
    for model in (Play, PrizeCode):
        assert await session.scalar(select(func.count()).select_from(model).where(model.club_id == club_id)) == 0

    # Снова участвовать — просто /start.
    [again] = await bot_a.send(message_update("/start"))
    assert "Поделиться номером" in str(again.reply_markup)


async def test_forget_keeps_cooldown_without_personal_data(session, bot_a):
    """Удалил данные и зарегистрировался заново — ждать всё равно нужно."""
    club_id = bot_a.club_bot.club_id
    await register(bot_a)
    await played(session, club_id, (await get_guest(session, club_id)).id)

    await bot_a.send(callback_update(FORGET_YES))
    [wait] = (await session.scalars(select(GuestWait).where(GuestWait.club_id == club_id))).all()
    assert str(GUEST_ID) not in wait.key and wait.until > datetime.now(UTC)

    await register(bot_a)
    session.expunge_all()
    guest = await get_guest(session, club_id)
    club = await session.get(Club, club_id)
    assert await next_spin_at(session, guest, club) is not None

    # Другой гость этим ожиданием не задет.
    await register(bot_a, phone="+77010000001", user_id=OTHER)
    other = await get_guest(session, club_id, OTHER)
    assert await next_spin_at(session, other, club) is None


async def test_forget_without_cooldown_leaves_nothing(session, bot_a):
    club_id = bot_a.club_bot.club_id
    await register(bot_a)
    await played(session, club_id, (await get_guest(session, club_id)).id, ago=timedelta(days=400))

    await bot_a.send(callback_update(FORGET_YES))
    assert await session.scalar(select(func.count()).select_from(GuestWait)) == 0


async def test_forget_touches_only_own_club(session, bot_a, bot_b):
    await register(bot_a)
    await register(bot_b)
    await bot_a.send(callback_update(FORGET_YES))
    session.expunge_all()
    assert await get_guest(session, bot_a.club_bot.club_id) is None
    assert await get_guest(session, bot_b.club_bot.club_id) is not None


async def test_forget_unknown_guest(bot_a):
    await bot_a.send(callback_update(FORGET_YES))
    assert "нет" in bot_a.edited()[0].text
