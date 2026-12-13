"""Пульт в Mini App: вход из бота-пульта (initData подписан токеном бота платформы), только владельцу.

Список заведений, новое заведение, карточка, тип, бот, оплата, доступ, правила, QR, сброс данных;
разделы заведения — /api/admin/* с X-Club-Id от имени владельца платформы.
"""

from datetime import UTC, datetime, timedelta

import pytest
from aiogram import methods
from sqlalchemy import select

from app.models import Club, ClubBot, ClubStaff, Guest, Payment, StaffRole, Subscription
from tests.audit.conftest import OWNER, PLATFORM_TOKEN, TOKEN_A, TOKEN_B, club_with_bot, register
from tests.audit.conftest import say
from tests.botkit import BotClient
from tests.test_miniapp import init_data

STRANGER = 7777
NEW_TOKEN = "111222333:AANewClubBotTokenForTests_abcdefghij"


def p(user_id: int = OWNER, club_id: int | None = None) -> dict:
    h = {"Authorization": f"tma {init_data(PLATFORM_TOKEN, user_id=user_id)}", "X-Platform": "1"}
    if club_id is not None:
        h["X-Club-Id"] = str(club_id)
    return h


ENDPOINTS = [
    ("GET", "/api/platform/me"), ("GET", "/api/platform/clubs"), ("POST", "/api/platform/clubs"),
    ("GET", "/api/platform/clubs/1"), ("POST", "/api/platform/clubs/1/kind"), ("POST", "/api/platform/clubs/1/bot"),
    ("GET", "/api/platform/clubs/1/billing"), ("POST", "/api/platform/clubs/1/extend"),
    ("POST", "/api/platform/clubs/1/access"), ("PUT", "/api/platform/clubs/1/rules"),
    ("GET", "/api/platform/clubs/1/qr"), ("GET", "/api/platform/clubs/1/data"),
    ("GET", "/api/platform/clubs/1/poster"), ("POST", "/api/platform/clubs/1/poster/send"),
    ("POST", "/api/platform/clubs/1/reset-waits"), ("POST", "/api/platform/clubs/1/guests/1/reset-registration"),
    ("POST", "/api/platform/clubs/1/wipe"), ("PUT", "/api/platform/clubs/1/name"),
    ("POST", "/api/platform/clubs/1/undo-extend"), ("DELETE", "/api/platform/clubs/1"),
]


@pytest.mark.parametrize("method,path", ENDPOINTS)
async def test_only_platform_owner(session, telegram, client, platform_on, method, path):
    await club_with_bot(session, "А", TOKEN_A)
    assert (await client.request(method, path, json={})).status_code == 401
    assert (await client.request(method, path, headers=p(STRANGER), json={})).status_code == 403
    club_signed = {"Authorization": f"tma {init_data(TOKEN_A, user_id=OWNER)}", "X-Platform": "1"}
    assert (await client.request(method, path, headers=club_signed, json={})).status_code == 401


async def test_pult_off_without_platform_bot(session, telegram, client, monkeypatch):
    """Бот платформы не задан — пульт в Mini App закрыт для всех."""
    r = await client.get("/api/platform/me", headers=p())
    assert r.status_code == 401


async def test_admin_api_through_pult(session, telegram, client, platform_on):
    club, _ = await club_with_bot(session, "А", TOKEN_A)
    me = (await client.get("/api/admin/me", headers=p(club_id=club.id))).json()
    assert me["role"] == "platform_owner" and all(me["can"].values())
    assert (await client.get("/api/admin/games", headers=p(club_id=club.id))).status_code == 200
    assert (await client.get("/api/admin/games", headers=p(STRANGER, club.id))).status_code == 403
    assert (await client.get("/api/admin/games", headers=p(club_id=999_999))).status_code == 404
    # Владелец платформы через пульт может пригласить суперадмина
    r = await client.post("/api/admin/staff/invite", headers=p(club_id=club.id), json={"role": "owner"})
    assert r.status_code == 200 and "inv_" in r.json()["link"]


async def test_admin_api_through_pult_without_bot(session, telegram, client, platform_on):
    """Заведение без бота: разделы открываются, приглашение — понятный отказ."""
    r = await client.post("/api/platform/clubs", headers=p(), json={"name": "Без бота", "kind": "coffee"})
    club_id = r.json()["id"]
    assert (await client.get("/api/admin/guests", headers=p(club_id=club_id))).status_code == 200
    invite = await client.post("/api/admin/staff/invite", headers=p(club_id=club_id), json={"role": "owner"})
    assert invite.status_code == 422


async def test_club_list_and_create(session, telegram, client, platform_on):
    await club_with_bot(session, "Готовый", TOKEN_A)
    created = (await client.post("/api/platform/clubs", headers=p(), json={"name": "  Кофе Тайм ", "kind": "coffee"})).json()
    assert created["name"] == "Кофе Тайм" and created["kind"] == "coffee" and created["prizes"] > 0
    steps = {s["key"]: s for s in created["launch"]}
    assert steps["bot"]["done"] is False and steps["bot"]["section"] == "bot" and not created["warnings"]
    data = (await client.get("/api/platform/clubs", headers=p())).json()
    assert data["items"][0]["name"] == "Кофе Тайм" and "бот не подключён" in data["items"][0]["problems"]
    assert data["attention"] == 1
    assert (await client.post("/api/platform/clubs", headers=p(), json={"name": "x", "kind": "club"})).status_code == 422
    assert (await client.post("/api/platform/clubs", headers=p(), json={"name": "Норм", "kind": "pub"})).status_code == 422


async def test_card_kind_rules_access(session, telegram, client, platform_on):
    club, _ = await club_with_bot(session, "А", TOKEN_A)
    session.add(ClubStaff(club_id=club.id, telegram_id=5003, role=StaffRole.OWNER, first_name="Супер"))
    await session.flush()
    c = (await client.get(f"/api/platform/clubs/{club.id}", headers=p())).json()
    assert c["bot"] and c["link"].startswith("https://t.me/") and c["owner"] == "Супер"
    assert "Организатор акции — А" in c["rules_template"] and len(c["rules_template"]) <= c["rules_max"]

    assert (await client.post(f"/api/platform/clubs/{club.id}/kind", headers=p(), json={"kind": "barber"})).json()["after_visit"]
    r = await client.put(f"/api/platform/clubs/{club.id}/rules", headers=p(), json={"text": "<b>Новые</b> правила"})
    assert r.json()["rules"] == "<b>Новые</b> правила"
    assert (await client.put(f"/api/platform/clubs/{club.id}/rules", headers=p(), json={"text": " "})).status_code == 422

    telegram.calls.clear()
    off = (await client.post(f"/api/platform/clubs/{club.id}/access", headers=p(), json={"enabled": False})).json()
    assert off["disabled"] and off["mark"] == "off"
    assert any("приостановлен" in m.text for m in telegram.of(methods.SendMessage))
    on = (await client.post(f"/api/platform/clubs/{club.id}/access", headers=p(), json={"enabled": True})).json()
    assert not on["disabled"]
    assert (await client.get("/api/platform/clubs/999999", headers=p())).status_code == 404


async def test_connect_bot(session, telegram, client, platform_on):
    club = (await client.post("/api/platform/clubs", headers=p(), json={"name": "Новый", "kind": "club"})).json()
    bad = await client.post(f"/api/platform/clubs/{club['id']}/bot", headers=p(), json={"token": "не токен"})
    assert bad.status_code == 422
    ok = await client.post(f"/api/platform/clubs/{club['id']}/bot", headers=p(), json={"token": NEW_TOKEN})
    assert ok.status_code == 200 and ok.json()["bot"]
    stored = await session.scalar(select(ClubBot).where(ClubBot.club_id == club["id"]))
    assert NEW_TOKEN not in stored.token_encrypted and NEW_TOKEN not in ok.text


async def test_billing_extend(session, telegram, client, platform_on):
    club, _ = await club_with_bot(session, "А", TOKEN_A)
    r = await client.post(f"/api/platform/clubs/{club.id}/extend", headers=p(), json={"days": 30, "amount": "20 000"})
    assert r.status_code == 200 and r.json()["payments"][0]["amount"] == "20000"
    assert "оплачено до" in r.json()["subscription"]
    assert (await client.post(f"/api/platform/clubs/{club.id}/extend", headers=p(), json={"days": 30})).status_code == 200
    assert len(list(await session.scalars(select(Payment).where(Payment.club_id == club.id)))) == 1
    assert (await client.post(f"/api/platform/clubs/{club.id}/extend", headers=p(), json={"days": 7})).status_code == 422
    assert (await client.post(f"/api/platform/clubs/{club.id}/extend", headers=p(),
                              json={"days": 30, "amount": "много"})).status_code == 422


async def test_qr_png(session, telegram, client, platform_on):
    club, _ = await club_with_bot(session, "А", TOKEN_A)
    r = await client.get(f"/api/platform/clubs/{club.id}/qr", headers=p())
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"
    bare = (await client.post("/api/platform/clubs", headers=p(), json={"name": "Без бота", "kind": "club"})).json()
    assert (await client.get(f"/api/platform/clubs/{bare['id']}/qr", headers=p())).status_code == 422


async def test_launch_steps_tick_themselves_and_disappear(session, telegram, client, platform_on):
    """«Готово к запуску»: галочки ставит сервер по данным заведения; всё сделано — блока нет."""

    from app.models import PrizeCode
    from app.services import clubs
    from tests.audit.conftest import BOT_A, api

    club, _ = await club_with_bot(session, "Барбер", TOKEN_A, rules=None)
    club.business_type = "barber"
    await session.flush()

    def state(card) -> dict:
        return {s["key"]: s["done"] for s in card["launch"]}

    card = (await client.get(f"/api/platform/clubs/{club.id}", headers=p())).json()
    assert state(card) == {"bot": True, "prizes": False, "owner": False, "rules": False, "play": False, "redeem": False}
    hints = {s["key"]: s["hint"] for s in card["launch"]}
    assert "отметить визит" in hints["play"] and "мастеру или администратору" in hints["redeem"]
    assert not any("Суперадмин" in w or "пустого" in w for w in card["warnings"])  # теперь это шаги, не предупреждения

    session.add(ClubStaff(club_id=club.id, telegram_id=5003, role=StaffRole.OWNER, first_name="Супер"))
    club.rules_text = "Правила"
    club.business_type = "club"  # играть без визита — проще для теста
    session.add(Guest(club_id=club.id, telegram_id=555, phone="+77010000000",
                      consent_at=datetime.now(UTC), club_login="player"))
    await session.flush()
    play = (await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, 555))).json()  # приз один — выпадет он
    await clubs.add_prize(session, club, "", 3, "", True)
    card = (await client.get(f"/api/platform/clubs/{club.id}", headers=p())).json()
    assert state(card) == {"bot": True, "prizes": True, "owner": True, "rules": True, "play": True, "redeem": False}

    code = await session.get(PrizeCode, play["code"]["code"])
    code.redeemed_at = datetime.now(UTC)
    await session.flush()
    assert (await client.get(f"/api/platform/clubs/{club.id}", headers=p())).json()["launch"] is None


async def test_poster_pdf_and_send(session, telegram, client, platform_on):
    club, club_bot = await club_with_bot(session, "Барбер <b>", TOKEN_A)
    club.business_type = "barber"
    await session.flush()
    r = await client.get(f"/api/platform/clubs/{club.id}/poster", headers=p())
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:5] == b"%PDF-"

    r = await client.post(f"/api/platform/clubs/{club.id}/poster/send", headers=p())
    assert r.status_code == 200 and r.json() == {"sent": True}
    [doc] = telegram.of(methods.SendDocument)
    assert doc.chat_id == OWNER and doc.document.filename == f"poster-{club_bot.username}.pdf"

    bare = (await client.post("/api/platform/clubs", headers=p(), json={"name": "Без бота", "kind": "club"})).json()
    assert (await client.get(f"/api/platform/clubs/{bare['id']}/poster", headers=p())).status_code == 422
    assert (await client.post(f"/api/platform/clubs/{bare['id']}/poster/send", headers=p())).status_code == 422
    assert (await client.get("/api/platform/clubs/999999/poster", headers=p())).status_code == 404


async def test_data_reset_and_wipe(session, telegram, client, platform_on):
    club, club_bot = await club_with_bot(session, "Заведение А", TOKEN_A)
    other, other_bot = await club_with_bot(session, "Б", TOKEN_B)
    await register(BotClient(client, telegram, club_bot), 555, "77010001285")
    await register(BotClient(client, telegram, other_bot), 556, "77010001286")
    guest = await session.scalar(select(Guest).where(Guest.club_id == club.id))
    foreign = await session.scalar(select(Guest).where(Guest.club_id == other.id))
    foreign_id = foreign.id

    counts = (await client.get(f"/api/platform/clubs/{club.id}/data", headers=p())).json()
    assert counts["guests"] == 1
    assert (await client.post(f"/api/platform/clubs/{club.id}/reset-waits", headers=p())).status_code == 200

    assert (await client.post(f"/api/platform/clubs/{club.id}/guests/{foreign_id}/reset-registration",
                              headers=p())).status_code == 404
    r = await client.post(f"/api/platform/clubs/{club.id}/guests/{guest.id}/reset-registration", headers=p())
    assert r.status_code == 200
    await session.refresh(guest)
    assert guest.phone is None and guest.consent_at is None

    no = await client.post(f"/api/platform/clubs/{club.id}/wipe", headers=p(), json={"confirm": "другое"})
    assert no.status_code == 422
    yes = await client.post(f"/api/platform/clubs/{club.id}/wipe", headers=p(), json={"confirm": "заведение а"})
    assert yes.json()["guests"] == 1
    assert await session.scalar(select(Guest).where(Guest.club_id == club.id)) is None
    assert await session.scalar(select(Guest).where(Guest.id == foreign_id)) is not None
    assert await session.get(Club, club.id) is not None


async def test_pult_home_has_app_button(session, telegram, client, pbot):
    await pbot.send(say("/start"))
    markup = telegram.of(methods.SendMessage)[-1].reply_markup
    first = markup.inline_keyboard[0][0]
    assert first.web_app and first.web_app.url.endswith("/app/?platform=1")


def test_webapp_url_has_version(monkeypatch):
    """Версия в адресе Mini App: после выкладки Telegram не открывает старую сохранённую страницу."""
    from app.config import STARTED_AT, get_settings
    settings = get_settings()
    monkeypatch.setattr(settings, "webapp_version", None)
    assert settings.webapp_url_for(5).endswith(f"?bot=5&v={STARTED_AT}")
    assert settings.platform_webapp_url.endswith(f"?platform=1&v={STARTED_AT}")
    monkeypatch.setattr(settings, "webapp_version", "")
    assert settings.webapp_url_for(5).endswith("?bot=5")


async def test_rename_club(session, telegram, client, platform_on):
    club, _ = await club_with_bot(session, "А", TOKEN_A)
    r = await client.put(f"/api/platform/clubs/{club.id}/name", headers=p(), json={"name": "  Новый   барбер "})
    assert r.status_code == 200 and r.json()["name"] == "Новый барбер"
    assert "Новый барбер" in telegram.of(methods.SetMyDescription)[-1].description
    assert (await client.put(f"/api/platform/clubs/{club.id}/name", headers=p(), json={"name": " x "})).status_code == 422


async def test_undo_last_extend_restores_period_and_payment(session, telegram, client, platform_on):
    club, _ = await club_with_bot(session, "А", TOKEN_A)
    before = (await client.get(f"/api/platform/clubs/{club.id}/billing", headers=p())).json()
    assert before["undo"] is None
    sub = await session.get(Subscription, club.id)
    old_end, old_status = sub.current_period_end, sub.status

    r = await client.post(f"/api/platform/clubs/{club.id}/extend", headers=p(), json={"days": 365, "amount": "240000"})
    assert r.json()["undo"]["payment"] is True and len(r.json()["payments"]) == 1

    r = await client.post(f"/api/platform/clubs/{club.id}/undo-extend", headers=p())
    assert r.status_code == 200 and r.json()["payments"] == [] and r.json()["undo"] is None
    await session.refresh(sub)
    assert sub.current_period_end == old_end and sub.status == old_status
    # Второй раз отменять нечего
    assert (await client.post(f"/api/platform/clubs/{club.id}/undo-extend", headers=p())).status_code == 409


async def test_undo_only_within_a_week(session, telegram, client, platform_on):
    club, _ = await club_with_bot(session, "А", TOKEN_A)
    await client.post(f"/api/platform/clubs/{club.id}/extend", headers=p(), json={"days": 30})
    sub = await session.get(Subscription, club.id)
    sub.undo_at = datetime.now(UTC) - timedelta(days=8)
    await session.flush()
    assert (await client.get(f"/api/platform/clubs/{club.id}/billing", headers=p())).json()["undo"] is None
    assert (await client.post(f"/api/platform/clubs/{club.id}/undo-extend", headers=p())).status_code == 409


async def test_list_summary_counts_and_month_money(session, telegram, client, platform_on):
    a, _ = await club_with_bot(session, "А", TOKEN_A)
    b, _ = await club_with_bot(session, "Б", TOKEN_B)
    await client.post(f"/api/platform/clubs/{a.id}/extend", headers=p(), json={"days": 30, "amount": "20000"})
    session.add(Payment(club_id=b.id, amount=5000, paid_at=datetime.now(UTC) - timedelta(days=62)))  # прошлый месяц
    (await session.get(Subscription, b.id)).trial_ends_at = datetime.now(UTC) - timedelta(days=2)
    await session.flush()
    s = (await client.get("/api/platform/clubs", headers=p())).json()["summary"]
    assert s["paid"] == 1 and s["unpaid"] == 1 and s["off"] == 0 and s["month_total"] == "20000"


async def test_delete_club_only_when_disabled(session, telegram, client, platform_on):
    club, club_bot = await club_with_bot(session, "Заведение А", TOKEN_A)
    other, _ = await club_with_bot(session, "Б", TOKEN_B)
    await register(BotClient(client, telegram, club_bot), 555, "77010001285")
    url = f"/api/platform/clubs/{club.id}"

    assert (await client.request("DELETE", url, headers=p(), json={"confirm": "заведение а"})).status_code == 409
    card = (await client.post(f"{url}/access", headers=p(), json={"enabled": False})).json()
    assert card["can_delete"] is True
    assert (await client.request("DELETE", url, headers=p(), json={"confirm": "другое"})).status_code == 422

    r = await client.request("DELETE", url, headers=p(), json={"confirm": "Заведение А"})
    assert r.status_code == 200 and r.json() == {"deleted": "Заведение А"}
    assert telegram.of(methods.DeleteWebhook)
    session.expunge_all()
    assert await session.get(Club, club.id) is None
    assert await session.scalar(select(Guest).where(Guest.club_id == club.id)) is None
    assert await session.scalar(select(ClubBot).where(ClubBot.club_id == club.id)) is None
    assert await session.get(Club, other.id) is not None
    assert (await client.get(url, headers=p())).status_code == 404
