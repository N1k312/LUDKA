"""Тип заведения: компьютерный клуб, кофейня, барбершоп (этап 1 — слова, призы, палитра).

Игры и промокоды у всех типов одинаковые; проверяется, что гость видит слова своего заведения,
пульт создаёт заведение нужного типа с готовыми призами, а смена типа ничего, кроме слов, не трогает.
"""

import pytest
from aiogram import methods
from sqlalchemy import select

from app.models import Club
from app.platform_bot.handlers import KINDS
from app.services import branding, clubs
from app.services.business import PROFILES, BusinessType, business_type, words
from app.services.prizes import PrizeError, parse_new_prize
from tests.audit.conftest import BOT_A, TOKEN_A, api, club_with_bot, nav, register, say
from tests.botkit import BotClient, message_update

GUEST = 555
COFFEE = KINDS.index(BusinessType.COFFEE)
BARBER = KINDS.index(BusinessType.BARBER)


async def create_via_pult(session, pbot, name: str, kind_index: int) -> Club:
    await pbot.send(nav("new"))
    await pbot.send(say(name))
    await pbot.send(nav("new_kind", arg=kind_index))
    return await session.scalar(select(Club).where(Club.name == name))


def test_every_type_has_full_profile():
    for kind in BusinessType:
        p = PROFILES[kind]
        assert p.genitive and p.dative and p.staff and p.prize_example
        assert p.palette in branding.PALETTES
        assert any(empty for *_, empty in p.starter_prizes) and any(not e for *_, e in p.starter_prizes)
        assert len(p.starter_prizes) <= 12


def test_unknown_type_falls_back_to_computer_club():
    assert business_type(None) == BusinessType.COMPUTER_CLUB
    assert business_type("spa") == BusinessType.COMPUTER_CLUB


async def test_old_clubs_stay_computer_clubs_without_palette(session):
    club = await clubs.create_club(session, "Старый")
    assert club.business_type == BusinessType.COMPUTER_CLUB
    assert club.branding is None  # оформление по умолчанию, как было до типов
    assert await clubs.active_prizes(session, club) == []


async def test_pult_creates_coffee_shop_with_starter_prizes(session, pbot):
    club = await create_via_pult(session, pbot, "Кофе Тайм", COFFEE)
    assert club is not None and club.business_type == BusinessType.COFFEE
    assert branding.resolved(club)["palette"] == "sunset"
    titles = [p.title for p in await clubs.active_prizes(session, club)]
    assert "Капучино" in titles and "Повезёт в следующий раз" in titles
    assert await clubs.has_code_prize(session, club)  # колесо сразу работает
    assert any("Кофейня" in t for t in pbot.texts())


async def test_pult_creates_barbershop_with_monthly_limit(session, pbot):
    club = await create_via_pult(session, pbot, "Барбер", BARBER)
    assert club.business_type == BusinessType.BARBER
    assert club.cooldown_seconds == 30 * 24 * 3600


async def test_stale_or_bad_kind_button_creates_nothing(session, pbot):
    await pbot.send(nav("new_kind", arg=COFFEE))  # без ввода названия
    await pbot.send(nav("new"))
    await pbot.send(say("Кофе"))
    await pbot.send(nav("new_kind", arg=99))
    assert await session.scalar(select(Club)) is None
    assert all(a.show_alert for a in pbot.answers())


async def test_coffee_guest_sees_coffee_words(session, telegram, client):
    club, club_bot = await club_with_bot(session, "Кофе Тайм", TOKEN_A)
    club.business_type = BusinessType.COFFEE
    await session.flush()
    bot = BotClient(client, telegram, club_bot)

    await bot.send(message_update("/start", user_id=GUEST))
    first = telegram.of(methods.SendMessage)[-1].text
    assert "бот кофейни" in first and "кофе, десерты" in first and "клуб" not in first

    await register(bot, GUEST, "77010001285")
    telegram.calls.clear()
    await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))
    prize_text = telegram.of(methods.SendMessage)[-1].text
    assert "Покажите промокод бариста кофейни" in prize_text

    me = (await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert me["club"]["words"] == {"type": "coffee", "genitive": "кофейни", "dative": "кофейне",
                                   "staff": "бариста"}
    rules = (await client.get("/api/rules", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert rules["words"]["genitive"] == "кофейни"


async def test_computer_club_texts_unchanged(session, telegram, client):
    club, club_bot = await club_with_bot(session, "Arena", TOKEN_A)
    bot = BotClient(client, telegram, club_bot)
    await bot.send(message_update("/start", user_id=GUEST))
    first = telegram.of(methods.SendMessage)[-1].text
    assert "бот клуба" in first and "часы игры" in first
    assert words(club)["genitive"] == "клуба"


async def test_change_type_keeps_prizes_and_updates_bot_description(session, pbot):
    club, _ = await club_with_bot(session, "Arena", TOKEN_A)
    prizes_before = [p.id for p in await clubs.active_prizes(session, club)]
    cooldown = club.cooldown_seconds

    await pbot.send(nav("kind", club.id))
    assert "Тип заведения" in pbot.texts()[-1]
    await pbot.send(nav("kind_set", club.id, BARBER))

    await session.refresh(club)
    assert club.business_type == BusinessType.BARBER
    assert [p.id for p in await clubs.active_prizes(session, club)] == prizes_before
    assert club.cooldown_seconds == cooldown and club.branding is None
    described = pbot.telegram.of(methods.SetMyDescription)
    assert described and "барбершопа" in described[-1].description
    assert "Барбершоп" in pbot.texts()[-1]  # карточка с новым типом
    assert "после визита" in pbot.texts()[-1] and "Лимит" not in pbot.texts()[-1]


async def test_change_type_rejects_bad_value(session, pbot):
    club, _ = await club_with_bot(session, "Arena", TOKEN_A)
    await pbot.send(nav("kind_set", club.id, 99))
    await session.refresh(club)
    assert club.business_type == BusinessType.COMPUTER_CLUB
    assert pbot.answers()[-1].show_alert


async def test_prize_example_follows_type():
    with pytest.raises(PrizeError, match="Капучино 20"):
        parse_new_prize("Капучино", empty=False, example=PROFILES[BusinessType.COFFEE].prize_example)
    assert parse_new_prize("☕ Капучино 15", empty=False) == ("☕", "Капучино", 15)
