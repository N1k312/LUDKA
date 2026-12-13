"""Карточка заведения: суперадмин заполняет в Mini App, гость видит в /api/me; ссылки — только https."""

import pytest

from app.models import ClubStaff, StaffRole
from app.services import venue
from tests.audit.conftest import BOT_A, BOT_B, TOKEN_A, TOKEN_B, api, club_with_bot
from tests.audit.test_admin_panel import png

SUPER, ADMIN, GUEST = 4101, 4102, 4103


async def setup(session):
    club, _ = await club_with_bot(session, "Барбер", TOKEN_A)
    session.add_all([ClubStaff(club_id=club.id, telegram_id=SUPER, role=StaffRole.OWNER),
                     ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN)])
    await session.flush()
    return club


async def test_superadmin_fills_card_and_guest_sees_links(session, telegram, client, media):
    club = await setup(session)
    h = api(TOKEN_A, BOT_A, SUPER)
    assert (await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))).json()["club"]["info"] is None
    assert (await client.get("/api/admin/me", headers=h)).json()["can"]["info"] is True

    r = await client.put("/api/admin/info", headers=h, json={
        "address": " Алматы, Абая 10 ", "hours": "Пн–Пт 10–21\nСб–Вс 11–20", "phone": "+7 701 123-45-67",
        "instagram": "https://www.instagram.com/barber.king/", "booking": "https://wa.me/77011234567",
        "map": "https://2gis.kz/almaty/firm/1"})
    assert r.status_code == 200 and r.json()["instagram"] == "barber.king" and r.json()["address"] == "Алматы, Абая 10"
    photo = await client.put("/api/admin/info/photo", headers={**h, "Content-Type": "image/png"}, content=png())
    assert photo.status_code == 200 and photo.json()["photo_url"].startswith(f"/media/{club.id}/venue-")

    info = (await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))).json()["club"]["info"]
    assert info["phone_url"] == "tel:+77011234567" and info["instagram_url"] == "https://instagram.com/barber.king"
    assert info["booking_url"] == "https://wa.me/77011234567" and info["photo_url"] == photo.json()["photo_url"]
    assert (await client.get(info["photo_url"])).status_code == 200

    # Пустая строка убирает поле; остальные не трогаются
    r = (await client.put("/api/admin/info", headers=h, json={"phone": ""})).json()
    assert r["phone"] == "" and r["address"] == "Алматы, Абая 10"
    old = venue.photo_path(club)
    assert (await client.delete("/api/admin/info/photo", headers=h)).json()["photo_url"] is None
    assert not old.exists()


@pytest.mark.parametrize("field,value", [
    ("booking", "javascript:alert(1)"), ("booking", "http://example.com"), ("map", "https://a b"),
    ("instagram", "<script>"), ("phone", "позвоните"), ("address", "x" * 201),
])
async def test_bad_values_rejected_and_nothing_saved(session, telegram, client, field, value):
    club = await setup(session)
    h = api(TOKEN_A, BOT_A, SUPER)
    await client.put("/api/admin/info", headers=h, json={"address": "Абая 10"})
    r = await client.put("/api/admin/info", headers=h, json={"hours": "10–21", field: value})
    assert r.status_code == 422
    await session.refresh(club)
    assert club.info == {"address": "Абая 10"}


async def test_only_superadmin_edits_and_clubs_are_isolated(session, telegram, client):
    await setup(session)
    other, _ = await club_with_bot(session, "Б", TOKEN_B)
    assert (await client.put("/api/admin/info", headers=api(TOKEN_A, BOT_A, ADMIN), json={"address": "x"})).status_code == 403
    assert (await client.get("/api/admin/me", headers=api(TOKEN_A, BOT_A, ADMIN))).json()["can"]["info"] is False
    assert (await client.put("/api/admin/info", headers=api(TOKEN_A, BOT_A, GUEST), json={"address": "x"})).status_code == 403
    await client.put("/api/admin/info", headers=api(TOKEN_A, BOT_A, SUPER), json={"address": "Абая 10"})
    assert (await client.get("/api/me", headers=api(TOKEN_B, BOT_B, GUEST))).json()["club"]["info"] is None
    await session.refresh(other)
    assert other.info is None
