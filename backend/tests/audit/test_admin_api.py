"""Админ-панель в Mini App (/api/admin/*) и «Ещё» гостя (/api/privacy, /api/forget).

Касса: проверка и погашение промокода, QR гостя барбершопа → визит и призы, «Сегодня».
Права: только сотрудник этого заведения; чужой код и чужой гость — «не найден».
"""

from datetime import UTC, datetime, timedelta

import pytest
from aiogram import methods
from sqlalchemy import func, select

from app.models import ClubStaff, Guest, PlayCredit, PrizeCode, PrizeOption, StaffRole
from app.services import visits
from app.services.business import BusinessType
from tests.audit.conftest import BOT_A, TOKEN_A, TOKEN_B, api, club_with_bot, register
from tests.botkit import BotClient

GUEST, ADMIN, STRANGER, ADMIN_B = 555, 5001, 7777, 5002


def a(user_id: int) -> dict:
    return api(TOKEN_A, BOT_A, user_id)


async def setup(session, telegram, client, barber=False):
    club, club_bot = await club_with_bot(session, "Заведение А", TOKEN_A)
    if barber:
        club.business_type = BusinessType.BARBER
    session.add(ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN))
    await session.flush()
    bot = BotClient(client, telegram, club_bot)
    await register(bot, GUEST, "77010001285")
    guest = await session.scalar(select(Guest).where(Guest.club_id == club.id, Guest.telegram_id == GUEST))
    return club, bot, guest


async def give_code(session, club, guest, code="GG-7K3M9Q") -> PrizeCode:
    option = await session.scalar(select(PrizeOption).where(PrizeOption.club_id == club.id))
    now = datetime.now(UTC)
    prize = PrizeCode(code=code, club_id=club.id, guest_id=guest.id, prize_option_id=option.id,
                      title=option.title, created_at=now, expires_at=now + timedelta(days=14))
    session.add(prize)
    await session.flush()
    return prize


# --- Права -------------------------------------------------------------------------------------


async def test_me_shows_staff_only_to_staff(session, telegram, client):
    await setup(session, telegram, client)
    assert (await client.get("/api/me", headers=a(GUEST))).json()["staff"] is None
    staff = (await client.get("/api/me", headers=a(ADMIN))).json()["staff"]
    assert staff == {"role": "admin", "title": "админ"}


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/admin/me"), ("POST", "/api/admin/scan"), ("POST", "/api/admin/redeem"),
    ("GET", "/api/admin/guests/1"), ("POST", "/api/admin/guests/1/visit"), ("GET", "/api/admin/today"),
])
@pytest.mark.parametrize("who", [GUEST, STRANGER, ADMIN_B])
async def test_admin_api_only_for_staff_of_this_club(session, telegram, client, method, path, who):
    """Гость, посторонний и админ другого заведения получают 403 — даже с подлинным initData."""
    await setup(session, telegram, client)
    other, _ = await club_with_bot(session, "Заведение Б", TOKEN_B)
    session.add(ClubStaff(club_id=other.id, telegram_id=ADMIN_B, role=StaffRole.OWNER))
    await session.flush()
    r = await client.request(method, path, headers=a(who), json={"code": "GG-7K3M9Q", "text": "GG-7K3M9Q"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "forbidden"


# --- Касса: промокод -------------------------------------------------------------------------


async def test_scan_then_redeem_code(session, telegram, client):
    club, _, guest = await setup(session, telegram, client)
    await give_code(session, club, guest)

    check = (await client.post("/api/admin/scan", headers=a(ADMIN), json={"text": "gg 7k3m9q"})).json()
    assert check["kind"] == "code" and check["result"] == "valid" and check["code"] == "GG-7K3M9Q"
    assert check["guest"]["phone"] == "…1285" and "77010001285" not in str(check)

    telegram.calls.clear()
    done = (await client.post("/api/admin/redeem", headers=a(ADMIN), json={"code": "GG-7K3M9Q"})).json()
    assert done["result"] == "redeemed"
    assert any(m.chat_id == GUEST and "Приз получен" in m.text for m in telegram.of(methods.SendMessage))

    again = (await client.post("/api/admin/redeem", headers=a(ADMIN), json={"code": "GG-7K3M9Q"})).json()
    assert again["result"] == "already_redeemed" and again["redeemed_by"] == "вами"


async def test_code_of_other_club_not_found(session, telegram, client):
    await setup(session, telegram, client)
    other, other_bot = await club_with_bot(session, "Заведение Б", TOKEN_B)
    await register(BotClient(client, telegram, other_bot), GUEST, "77010001285")
    other_guest = await session.scalar(select(Guest).where(Guest.club_id == other.id))
    await give_code(session, other, other_guest)

    for path, body in (("/api/admin/scan", {"text": "GG-7K3M9Q"}), ("/api/admin/redeem", {"code": "GG-7K3M9Q"})):
        r = (await client.post(path, headers=a(ADMIN), json=body)).json()
        assert r["result"] == "not_found" and r["guest"] is None
    assert (await session.get(PrizeCode, "GG-7K3M9Q")).redeemed_at is None


async def test_scan_is_rate_limited(session, telegram, client):
    await setup(session, telegram, client)
    for _ in range(12):
        r = (await client.post("/api/admin/scan", headers=a(ADMIN), json={"text": "GG-AAAAAA"})).json()
    assert r["result"] == "rate_limited" and r["message"]


# --- Касса: QR гостя барбершопа -----------------------------------------------------------


async def test_barber_guest_qr_visit_and_redeem(session, telegram, client):
    club, _, guest = await setup(session, telegram, client, barber=True)
    await give_code(session, club, guest)

    view = (await client.post("/api/admin/scan", headers=a(ADMIN), json={"text": visits.guest_token(guest)})).json()
    assert view["kind"] == "guest" and view["credit"] is None and view["codes"][0]["code"] == "GG-7K3M9Q"

    telegram.calls.clear()
    after = (await client.post(f"/api/admin/guests/{guest.id}/visit", headers=a(ADMIN))).json()
    assert after["credit"] is not None
    assert any(m.chat_id == GUEST and "Спасибо за визит" in m.text for m in telegram.of(methods.SendMessage))
    assert await session.scalar(select(func.count()).select_from(PlayCredit)) == 1

    twice = await client.post(f"/api/admin/guests/{guest.id}/visit", headers=a(ADMIN))
    assert twice.status_code == 409

    await client.post("/api/admin/redeem", headers=a(ADMIN), json={"code": "GG-7K3M9Q"})
    assert (await client.get(f"/api/admin/guests/{guest.id}", headers=a(ADMIN))).json()["codes"] == []


async def test_guest_of_other_club_not_found(session, telegram, client):
    await setup(session, telegram, client, barber=True)
    other, other_bot = await club_with_bot(session, "Заведение Б", TOKEN_B)
    other.business_type = BusinessType.BARBER
    await register(BotClient(client, telegram, other_bot), GUEST, "77010001285")
    other_guest = await session.scalar(select(Guest).where(Guest.club_id == other.id))

    r = await client.post("/api/admin/scan", headers=a(ADMIN), json={"text": visits.guest_token(other_guest)})
    assert r.status_code == 404
    for method, path in (("GET", f"/api/admin/guests/{other_guest.id}"),
                         ("POST", f"/api/admin/guests/{other_guest.id}/visit"),
                         ("GET", "/api/admin/guests/99999999999999999999")):
        assert (await client.request(method, path, headers=a(ADMIN))).status_code in (404, 422)
    assert await session.scalar(select(func.count()).select_from(PlayCredit)) == 0


async def test_guest_qr_in_computer_club_is_refused(session, telegram, client):
    _, _, guest = await setup(session, telegram, client)
    r = await client.post("/api/admin/scan", headers=a(ADMIN), json={"text": visits.guest_token(guest)})
    assert r.status_code == 422
    assert (await client.post(f"/api/admin/guests/{guest.id}/visit", headers=a(ADMIN))).status_code == 422


# --- Сегодня -----------------------------------------------------------------------------------


async def test_today(session, telegram, client):
    club, _, guest = await setup(session, telegram, client, barber=True)
    await give_code(session, club, guest)
    await client.post(f"/api/admin/guests/{guest.id}/visit", headers=a(ADMIN))
    await client.post("/api/admin/redeem", headers=a(ADMIN), json={"code": "GG-7K3M9Q"})

    t = (await client.get("/api/admin/today", headers=a(ADMIN))).json()
    assert t["redeemed"] == 1 and t["new_guests"] == 1 and t["visits"]["today"] == 1
    assert t["redeemed_by"][0]["count"] == 1


# --- «Ещё» гостя: мои данные и удаление -------------------------------------------------------


async def test_privacy_and_forget_from_miniapp(session, telegram, client):
    club, _, guest = await setup(session, telegram, client)
    p = (await client.get("/api/privacy", headers=a(GUEST))).json()
    titles = [s["title"] for s in p["sections"]]
    assert "Кто видит" in titles and "Удалить мои данные" in p["sections"][-1]["text"]
    assert p["policy_url"].endswith("/api/legal/privacy")

    assert (await client.post("/api/forget", headers=a(GUEST))).json() == {"deleted": True}
    session.expunge_all()
    assert await session.scalar(select(Guest).where(Guest.club_id == club.id, Guest.telegram_id == GUEST)) is None
    assert (await client.post("/api/forget", headers=a(GUEST))).json() == {"deleted": False}
    me = (await client.get("/api/me", headers=a(GUEST))).json()
    assert me["guest"]["registered"] is False
