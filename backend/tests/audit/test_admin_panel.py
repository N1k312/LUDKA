"""Полная админ-панель в Mini App: гости, игры и призы, сотрудники (приглашение ссылкой), оформление.

Права те же, что у кнопок /admin в боте: админ — касса, «Сегодня» и гости; суперадмин и владелец
платформы — ещё игры и призы, сотрудники, своё оформление; оформление — и админам ПК-клуба,
но не мастерам барбершопа. Всё — только в своём заведении.
"""

import io
from datetime import UTC, datetime, timedelta

import pytest
from aiogram import methods
from PIL import Image
from sqlalchemy import select, update

from app.config import get_settings
from app.models import ClubStaff, Guest, PrizeOption, StaffInvite, StaffRole
from app.services.business import BusinessType
from tests.audit.conftest import BOT_A, OWNER, TOKEN_A, TOKEN_B, api, club_with_bot, register
from tests.botkit import BotClient, message_update

GUEST, ADMIN, SUPER, STRANGER, NEWBIE = 555, 5001, 5003, 7777, 6006


def a(user_id: int) -> dict:
    return api(TOKEN_A, BOT_A, user_id)


def png(size=(64, 64)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 40, 40)).save(out, "PNG")
    return out.getvalue()


async def setup(session, telegram, client, kind=BusinessType.COMPUTER_CLUB):
    club, club_bot = await club_with_bot(session, "Заведение А", TOKEN_A)
    club.business_type = kind
    session.add_all([ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN),
                     ClubStaff(club_id=club.id, telegram_id=SUPER, role=StaffRole.OWNER, first_name="Супер")])
    await session.flush()
    bot = BotClient(client, telegram, club_bot)
    await register(bot, GUEST, "77010001285")
    return club, bot


# --- Права -------------------------------------------------------------------------------------


SUPER_ONLY = [
    ("GET", "/api/admin/games"), ("POST", "/api/admin/games/wheel"), ("POST", "/api/admin/cooldown"),
    ("POST", "/api/admin/prizes"), ("PATCH", "/api/admin/prizes/1"), ("DELETE", "/api/admin/prizes/1"),
    ("PUT", "/api/admin/prizes/1/image"), ("DELETE", "/api/admin/prizes/1/image"),
    ("GET", "/api/admin/staff"), ("POST", "/api/admin/staff/invite"), ("DELETE", "/api/admin/staff/1"),
    ("POST", "/api/admin/branding/custom"), ("DELETE", "/api/admin/branding/custom/accent"),
    ("PUT", "/api/admin/branding/custom/images/cup"), ("POST", "/api/admin/branding/custom/publish"),
    ("POST", "/api/admin/branding/custom/discard"),
]
NEW_ENDPOINTS = SUPER_ONLY + [("GET", "/api/admin/guests"), ("GET", "/api/admin/branding"),
                              ("POST", "/api/admin/branding"), ("PUT", "/api/admin/branding/logo"),
                              ("DELETE", "/api/admin/branding/logo")]


@pytest.mark.parametrize("method,path", SUPER_ONLY)
async def test_admin_cannot_manage(session, telegram, client, method, path):
    await setup(session, telegram, client)
    r = await client.request(method, path, headers=a(ADMIN), json={"enabled": True, "seconds": 86400, "weight": 5})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "forbidden"


@pytest.mark.parametrize("method,path", NEW_ENDPOINTS)
@pytest.mark.parametrize("who", [GUEST, STRANGER])
async def test_not_staff_gets_403(session, telegram, client, method, path, who):
    await setup(session, telegram, client)
    r = await client.request(method, path, headers=a(who), json={})
    assert r.status_code == 403


async def test_owner_of_other_club_has_no_rights_here(session, telegram, client):
    await setup(session, telegram, client)
    other, _ = await club_with_bot(session, "Заведение Б", TOKEN_B)
    session.add(ClubStaff(club_id=other.id, telegram_id=5002, role=StaffRole.OWNER))
    await session.flush()
    assert (await client.get("/api/admin/games", headers=a(5002))).status_code == 403


async def test_permissions_in_admin_me(session, telegram, client):
    await setup(session, telegram, client)
    admin = (await client.get("/api/admin/me", headers=a(ADMIN))).json()["can"]
    boss = (await client.get("/api/admin/me", headers=a(SUPER))).json()["can"]
    assert admin == {"prizes": False, "staff": False, "branding": True, "customize": False, "info": False}
    assert boss == {"prizes": True, "staff": True, "branding": True, "customize": True, "info": True}


async def test_barber_masters_have_no_branding(session, telegram, client):
    await setup(session, telegram, client, BusinessType.BARBER)
    assert (await client.get("/api/admin/me", headers=a(ADMIN))).json()["can"]["branding"] is False
    assert (await client.get("/api/admin/branding", headers=a(ADMIN))).status_code == 403
    assert (await client.get("/api/admin/branding", headers=a(SUPER))).status_code == 200


# --- Гости -------------------------------------------------------------------------------------


async def test_guest_list_search_and_card(session, telegram, client):
    club, _ = await setup(session, telegram, client)
    data = (await client.get("/api/admin/guests", headers=a(ADMIN))).json()
    assert data["summary"]["total"] == 1 and data["pages"] == 1
    row = data["items"][0]
    assert row["phone"] == "…1285" and row["club_login"] == "player_1" and row["registered"] is True
    assert "+7701" not in str(data)

    found = (await client.get("/api/admin/guests", params={"q": "player"}, headers=a(ADMIN))).json()
    assert [g["id"] for g in found["items"]] == [row["id"]]
    assert (await client.get("/api/admin/guests", params={"q": "1285"}, headers=a(ADMIN))).json()["items"]
    assert not (await client.get("/api/admin/guests", params={"q": "нет такого"}, headers=a(ADMIN))).json()["items"]

    card = (await client.get(f"/api/admin/guests/{row['id']}", headers=a(ADMIN))).json()["card"]
    assert card["plays"] == 0 and card["games_on"] is True and card["recent"] == []


async def test_guest_list_only_own_club(session, telegram, client):
    await setup(session, telegram, client)
    other, other_bot = await club_with_bot(session, "Заведение Б", TOKEN_B)
    await register(BotClient(client, telegram, other_bot), 8888, "77019998877")
    data = (await client.get("/api/admin/guests", params={"q": "9988"}, headers=a(ADMIN))).json()
    assert data["items"] == []
    stranger = await session.scalar(select(Guest).where(Guest.club_id == other.id))
    assert (await client.get(f"/api/admin/guests/{stranger.id}", headers=a(ADMIN))).status_code == 404


# --- Игры и призы ------------------------------------------------------------------------------


async def test_games_toggle_and_cooldown(session, telegram, client):
    club, _ = await setup(session, telegram, client)
    state = (await client.get("/api/admin/games", headers=a(SUPER))).json()
    assert [g["type"] for g in state["games"]] == ["wheel", "cups", "case"]
    on = (await client.post("/api/admin/games/cups", headers=a(SUPER), json={"enabled": True})).json()
    assert next(g for g in on["games"] if g["type"] == "cups")["enabled"] is True

    for game in ("wheel", "cups"):
        await client.post(f"/api/admin/games/{game}", headers=a(SUPER), json={"enabled": False})
    last = await client.post("/api/admin/games/case", headers=a(SUPER), json={"enabled": False})
    enabled = [g["type"] for g in (await client.get("/api/admin/games", headers=a(SUPER))).json()["games"] if g["enabled"]]
    assert last.status_code == 422 or enabled  # последнюю включённую игру выключить нельзя
    assert enabled

    assert (await client.post("/api/admin/games/chess", headers=a(SUPER), json={"enabled": True})).status_code == 404
    ok = await client.post("/api/admin/cooldown", headers=a(SUPER), json={"seconds": 3 * 86400})
    assert ok.status_code == 200 and ok.json()["cooldown_seconds"] == 3 * 86400
    assert (await client.post("/api/admin/cooldown", headers=a(SUPER), json={"seconds": 60})).status_code == 422


async def test_barber_has_no_cooldown(session, telegram, client):
    await setup(session, telegram, client, BusinessType.BARBER)
    r = await client.post("/api/admin/cooldown", headers=a(SUPER), json={"seconds": 86400})
    assert r.status_code == 422


async def test_prize_add_change_disable(session, telegram, client):
    club, _ = await setup(session, telegram, client)
    state = (await client.post("/api/admin/prizes", headers=a(SUPER),
                               json={"title": "🥤 Напиток", "weight": 30, "ttl_days": 7})).json()
    drink = next(p for p in state["prizes"] if p["title"] == "Напиток")
    assert drink["emoji"] == "🥤" and drink["ttl_days"] == 7 and drink["weight"] == 30
    assert sum(p["chance"] for p in state["prizes"]) == pytest.approx(100, abs=0.2)

    empty = (await client.post("/api/admin/prizes", headers=a(SUPER), json={"weight": 20, "empty": True})).json()
    assert any(p["is_empty"] and p["title"] == "Повезёт в следующий раз" for p in empty["prizes"])

    changed = (await client.patch(f"/api/admin/prizes/{drink['id']}", headers=a(SUPER),
                                  json={"title": "Чай", "weight": 10, "ttl_days": 3})).json()
    tea = next(p for p in changed["prizes"] if p["id"] == drink["id"])
    assert (tea["title"], tea["emoji"], tea["weight"], tea["ttl_days"]) == ("Чай", "🥤", 10, 3)

    gone = (await client.delete(f"/api/admin/prizes/{drink['id']}", headers=a(SUPER))).json()
    assert drink["id"] not in [p["id"] for p in gone["prizes"]]


@pytest.mark.parametrize("body", [{"title": "", "weight": 10}, {"title": "Приз", "weight": 0},
                                  {"title": "Приз", "weight": 10, "ttl_days": 0},
                                  {"title": "x" * 129, "weight": 10}])
async def test_prize_validation(session, telegram, client, body):
    await setup(session, telegram, client)
    r = await client.post("/api/admin/prizes", headers=a(SUPER), json=body)
    assert r.status_code == 422


async def test_cannot_disable_last_prize_or_touch_other_club(session, telegram, client):
    club, _ = await setup(session, telegram, client)
    only = await session.scalar(select(PrizeOption).where(PrizeOption.club_id == club.id))
    r = await client.delete(f"/api/admin/prizes/{only.id}", headers=a(SUPER))
    assert r.status_code == 422 and "последний" in r.json()["detail"]["message"]

    other, _ = await club_with_bot(session, "Заведение Б", TOKEN_B)
    foreign = await session.scalar(select(PrizeOption).where(PrizeOption.club_id == other.id))
    foreign_id = foreign.id
    for method in ("PATCH", "DELETE"):
        r = await client.request(method, f"/api/admin/prizes/{foreign_id}", headers=a(SUPER), json={"weight": 5})
        assert r.status_code == 404
    await session.refresh(foreign)
    assert foreign.active and foreign.weight == 1


async def test_prize_change_notifies_platform_owner(session, telegram, client, platform_on):
    await setup(session, telegram, client)
    telegram.calls.clear()
    await client.post("/api/admin/prizes", headers=a(SUPER), json={"title": "<b>Кофе</b>", "weight": 5})
    sent = [c for c in telegram.of(methods.SendMessage) if c.chat_id == OWNER]
    assert sent and "&lt;b&gt;Кофе" in sent[0].text


async def test_prize_image(session, telegram, client, media):
    club, _ = await setup(session, telegram, client)
    prize = await session.scalar(select(PrizeOption).where(PrizeOption.club_id == club.id))
    r = await client.put(f"/api/admin/prizes/{prize.id}/image", headers={**a(SUPER), "Content-Type": "image/png"},
                         content=png())
    url = next(p for p in r.json()["prizes"] if p["id"] == prize.id)["image_url"]
    assert url and url.startswith(f"/media/{club.id}/") and list(media.glob(f"{club.id}/prize-*"))
    bad = await client.put(f"/api/admin/prizes/{prize.id}/image", headers=a(SUPER), content=b"not an image")
    assert bad.status_code == 422
    cleared = (await client.delete(f"/api/admin/prizes/{prize.id}/image", headers=a(SUPER))).json()
    assert next(p for p in cleared["prizes"] if p["id"] == prize.id)["image_url"] is None
    assert not list(media.glob(f"{club.id}/prize-*"))


# --- Сотрудники и приглашение ссылкой ----------------------------------------------------------


async def invite(client, who=SUPER, role="admin") -> str:
    r = await client.post("/api/admin/staff/invite", headers=a(who), json={"role": role})
    assert r.status_code == 200, r.text
    return r.json()["link"]


async def test_invite_link_makes_admin_once(session, telegram, client):
    club, bot = await setup(session, telegram, client)
    link = await invite(client)
    assert link.startswith("https://t.me/") and "?start=inv_" in link
    payload = link.split("?start=")[1]
    assert len(payload) <= 64
    assert (await session.scalar(select(StaffInvite))).token_hash not in link  # в базе — только хэш

    await bot.send(message_update(f"/start {payload}", user_id=NEWBIE))
    staff = await session.scalar(select(ClubStaff).where(ClubStaff.club_id == club.id, ClubStaff.telegram_id == NEWBIE))
    assert staff is not None and staff.role == StaffRole.ADMIN
    assert any("Вас назначили: админ" in c.text for c in telegram.of(methods.SendMessage))

    telegram.calls.clear()
    await bot.send(message_update(f"/start {payload}", user_id=NEWBIE + 1))
    assert await session.scalar(select(ClubStaff).where(ClubStaff.telegram_id == NEWBIE + 1)) is None
    assert any("недействительно" in c.text for c in telegram.of(methods.SendMessage))


async def test_invite_expired_or_from_other_club(session, telegram, client):
    club, bot = await setup(session, telegram, client)
    other, other_bot = await club_with_bot(session, "Заведение Б", TOKEN_B)
    payload = (await invite(client)).split("?start=")[1]

    await BotClient(client, telegram, other_bot).send(message_update(f"/start {payload}", user_id=NEWBIE))
    assert await session.scalar(select(ClubStaff).where(ClubStaff.telegram_id == NEWBIE)) is None

    await session.execute(update(StaffInvite).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
    await bot.send(message_update(f"/start {payload}", user_id=NEWBIE))
    assert await session.scalar(select(ClubStaff).where(ClubStaff.telegram_id == NEWBIE)) is None


async def test_invite_dies_when_inviter_removed(session, telegram, client, monkeypatch):
    club, bot = await setup(session, telegram, client)
    payload = (await invite(client)).split("?start=")[1]
    await session.execute(update(ClubStaff).where(ClubStaff.telegram_id == SUPER).values(role=StaffRole.ADMIN))
    await bot.send(message_update(f"/start {payload}", user_id=NEWBIE))
    assert await session.scalar(select(ClubStaff).where(ClubStaff.telegram_id == NEWBIE)) is None


async def test_superadmin_invite_only_by_platform_owner(session, telegram, client, monkeypatch):
    club, bot = await setup(session, telegram, client)
    r = await client.post("/api/admin/staff/invite", headers=a(SUPER), json={"role": "owner"})
    assert r.status_code == 403
    monkeypatch.setattr(get_settings(), "platform_owner_ids", str(OWNER))
    payload = (await invite(client, OWNER, "owner")).split("?start=")[1]
    await bot.send(message_update(f"/start {payload}", user_id=NEWBIE))
    roles = {s.telegram_id: s.role for s in await session.scalars(select(ClubStaff).where(ClubStaff.club_id == club.id))}
    assert roles[NEWBIE] == StaffRole.OWNER and roles[SUPER] == StaffRole.ADMIN


async def test_staff_list_and_remove(session, telegram, client):
    club, _ = await setup(session, telegram, client)
    data = (await client.get("/api/admin/staff", headers=a(SUPER))).json()
    by_id = {s["telegram_id"]: s for s in data["items"]}
    assert by_id[SUPER]["removable"] is False and by_id[ADMIN]["removable"] is True
    assert data["can_invite_owner"] is False

    assert (await client.delete(f"/api/admin/staff/{SUPER}", headers=a(SUPER))).status_code == 409
    left = (await client.delete(f"/api/admin/staff/{ADMIN}", headers=a(SUPER))).json()
    assert ADMIN not in [s["telegram_id"] for s in left["items"]]
    assert (await client.get("/api/admin/me", headers=a(ADMIN))).status_code == 403


# --- Оформление --------------------------------------------------------------------------------


async def test_branding_palette_style_prefix_logo(session, telegram, client, media):
    club, _ = await setup(session, telegram, client)
    state = (await client.get("/api/admin/branding", headers=a(ADMIN))).json()
    assert state["custom"] is None and state["style_choice"] is True  # админу — без своего оформления

    changed = (await client.post("/api/admin/branding", headers=a(ADMIN),
                                 json={"palette": "neon", "style": "tiles", "code_prefix": "ca"})).json()
    assert (changed["palette"], changed["style"], changed["code_prefix"]) == ("neon", "tiles", "CA")
    assert (await client.post("/api/admin/branding", headers=a(ADMIN), json={"code_prefix": "1"})).status_code == 422
    assert (await client.post("/api/admin/branding", headers=a(ADMIN), json={"palette": "nope"})).status_code == 422

    logo = (await client.put("/api/admin/branding/logo", headers=a(ADMIN), content=png())).json()
    assert logo["logo_url"].startswith(f"/media/{club.id}/logo-")
    assert (await client.delete("/api/admin/branding/logo", headers=a(ADMIN))).json()["logo_url"] is None
    assert not list(media.glob(f"{club.id}/logo-*"))


async def test_barber_cannot_choose_style(session, telegram, client):
    await setup(session, telegram, client, BusinessType.BARBER)
    r = await client.post("/api/admin/branding", headers=a(SUPER), json={"style": "tiles"})
    assert r.status_code == 422


async def test_custom_branding_draft_and_publish(session, telegram, client, media):
    club, _ = await setup(session, telegram, client)
    draft = (await client.post("/api/admin/branding/custom", headers=a(SUPER),
                               json={"accent": "#ff3366", "font": "play"})).json()["custom"]
    assert draft["has_draft"] and draft["accent"] == "#ff3366" and draft["font"] == "play"
    me = (await client.get("/api/me", headers=a(GUEST))).json()
    assert me["branding"]["custom"]["accent"] is None  # гости черновик не видят

    assert (await client.post("/api/admin/branding/custom", headers=a(SUPER), json={"accent": "#000"})).status_code == 422
    img = await client.put("/api/admin/branding/custom/images/cup", headers=a(SUPER), content=png())
    assert next(i for i in img.json()["custom"]["images"] if i["key"] == "cup")["url"]
    assert (await client.put("/api/admin/branding/custom/images/evil", headers=a(SUPER), content=png())).status_code == 404

    published = (await client.post("/api/admin/branding/custom/publish", headers=a(SUPER))).json()["custom"]
    assert published["has_draft"] is False
    me = (await client.get("/api/me", headers=a(GUEST))).json()
    assert me["branding"]["custom"]["accent"] == "#ff3366" and me["branding"]["custom"]["images"]["cup"]
    assert (await client.post("/api/admin/branding/custom/publish", headers=a(SUPER))).status_code == 409

    await client.delete("/api/admin/branding/custom/accent", headers=a(SUPER))
    discarded = (await client.post("/api/admin/branding/custom/discard", headers=a(SUPER))).json()["custom"]
    assert discarded["accent"] == "#ff3366" and not discarded["has_draft"]
