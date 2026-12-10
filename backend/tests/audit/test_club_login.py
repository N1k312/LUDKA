"""Логин гостя в системе ПК-клуба (решение владельца 2026-12-11): обязателен при регистрации,
админ видит его при выдаче приза. У барбершопа и кофейни логина нет."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.bots.admin import GUEST_FIND, GUESTS_BUTTON
from app.models import ClubStaff, Guest, StaffRole
from app.services.business import BusinessType
from app.services.guests import normalize_login
from tests.audit.conftest import BOT_A, TOKEN_A, api, club_with_bot, register
from tests.botkit import BotClient, callback_update, contact_update, message_update

GUEST, ADMIN = 555, 5001


async def setup(session, telegram, client, kind=BusinessType.COMPUTER_CLUB):
    club, club_bot = await club_with_bot(session, "Arena", TOKEN_A)
    club.business_type = kind
    session.add(ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN))
    await session.flush()
    return club, BotClient(client, telegram, club_bot)


@pytest.mark.parametrize("raw,expected", [
    ("nikita_77", "nikita_77"), ("  Ник   Тест ", "Ник Тест"), ("x", None), ("/start", None),
    ("a" * 33, None), ("ab\ncd", "ab cd"), ("", None),
])
def test_normalize_login(raw, expected):
    assert normalize_login(raw) == expected


async def test_login_is_required_to_play(session, telegram, client):
    club, bot = await setup(session, telegram, client)
    h = api(TOKEN_A, BOT_A, GUEST)
    await bot.send(message_update("/start", user_id=GUEST))
    await bot.send(contact_update("77010001285", contact_user_id=GUEST, user_id=GUEST))

    r = await client.post("/api/play/wheel", headers=h)
    assert r.status_code == 403 and "логин" in r.json()["detail"]["message"]
    me = (await client.get("/api/me", headers=h)).json()
    assert me["guest"]["registered"] is False and me["guest"]["login_required"] is True

    assert (await client.post("/api/login", headers=h, json={"login": "x"})).status_code == 422
    assert (await client.post("/api/login", headers=h, json={"login": "neo_1"})).json()["registered"] is True
    assert (await client.post("/api/play/wheel", headers=h)).status_code == 200


async def test_login_requires_phone_first(session, telegram, client):
    await setup(session, telegram, client)
    r = await client.post("/api/login", headers=api(TOKEN_A, BOT_A, GUEST), json={"login": "neo_1"})
    assert r.status_code == 403


@pytest.mark.parametrize("kind", [BusinessType.BARBER, BusinessType.COFFEE])
async def test_no_login_outside_computer_club(session, telegram, client, kind):
    club, bot = await setup(session, telegram, client, kind)
    await bot.send(message_update("/start", user_id=GUEST))
    replies = await bot.send(contact_update("77010001285", contact_user_id=GUEST, user_id=GUEST))
    assert not any("логин" in m.text for m in replies)
    me = (await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert me["guest"]["registered"] is True and me["guest"]["login_required"] is False
    r = await client.post("/api/login", headers=api(TOKEN_A, BOT_A, GUEST), json={"login": "neo_1"})
    assert r.status_code == 422
    privacy = (await client.get("/api/privacy", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert "логин" not in str(privacy)


async def test_admin_sees_login_everywhere(session, telegram, client):
    club, bot = await setup(session, telegram, client)
    await register(bot, GUEST, "77010001285")  # логин player_1
    guest = await session.scalar(select(Guest).where(Guest.club_id == club.id, Guest.telegram_id == GUEST))
    assert guest.club_login == "player_1"

    code = (await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))).json()["code"]["code"]

    # Касса в Mini App
    check = (await client.post("/api/admin/scan", headers=api(TOKEN_A, BOT_A, ADMIN), json={"text": code})).json()
    assert check["guest"]["club_login"] == "player_1"
    # Касса в боте
    [reply] = await bot.send(message_update(code, user_id=ADMIN))
    assert "Логин в клубе: <code>player_1</code>" in reply.text
    # Поиск и карточка гостя в боте
    await bot.send(message_update(GUESTS_BUTTON, user_id=ADMIN))
    await bot.send(callback_update(GUEST_FIND, user_id=ADMIN))
    [found] = await bot.send(message_update("player", user_id=ADMIN))
    card_button = found.reply_markup.inline_keyboard[0][0].callback_data
    await bot.send(callback_update(card_button, user_id=ADMIN))
    assert "Логин в клубе: <code>player_1</code>" in bot.edited()[0].text
    # Гостю — в «Моих данных»
    privacy = (await client.get("/api/privacy", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert "логин в системе клуба" in str(privacy)


async def test_login_html_is_escaped(session, telegram, client):
    club, bot = await setup(session, telegram, client)
    session.add(Guest(club_id=club.id, telegram_id=GUEST, phone="+77010001285", consent_at=datetime.now(UTC)))
    await session.flush()
    [saved, _] = await bot.send(message_update("<b>x</b>", user_id=GUEST))
    assert "<b>x</b>" not in saved.text.replace("<b>&lt;b&gt;x&lt;/b&gt;</b>", "")
    code = (await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))).json()["code"]["code"]
    [reply] = await bot.send(message_update(code, user_id=ADMIN))
    assert "&lt;b&gt;x&lt;/b&gt;" in reply.text and "<b>x</b>" not in reply.text
