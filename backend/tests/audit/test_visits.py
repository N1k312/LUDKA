"""Барбершоп: игра после визита. Сотрудник сканирует QR гостя → попытка → гость играет один раз.

Проверяется: QR гостя (подпись, чужой клуб), начисление и его ограничения, игра списывает
попытку, права сотрудников, ПК-клуб не затронут, карточка гостя, «Сегодня», очистка данных.
"""

from datetime import UTC, datetime, timedelta

from aiogram import methods
from sqlalchemy import func, select

from app.bots.admin import BRAND_BUTTON, GUEST_CARD, TODAY_BUTTON, VISIT_NO, VISIT_OK, VISIT_REDEEM
from app.models import ClubStaff, Guest, Play, PlayCredit, PrizeCode, StaffRole
from app.services import clubs, visits
from app.services.business import BusinessType
from tests.audit.conftest import BOT_A, TOKEN_A, TOKEN_B, api, club_with_bot, register
from tests.botkit import BotClient, callback_update, message_update, web_app_data_update

GUEST, ADMIN, STRANGER = 555, 5001, 7777


async def barbershop(session, telegram, client, name="Барбер", token=TOKEN_A):
    club, club_bot = await club_with_bot(session, name, token)
    club.business_type = BusinessType.BARBER
    session.add(ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN))
    await session.flush()
    return club, BotClient(client, telegram, club_bot)


async def guest_of(session, club, telegram_id=GUEST) -> Guest:
    return await session.scalar(select(Guest).where(Guest.club_id == club.id, Guest.telegram_id == telegram_id))


async def credits(session, club) -> list[PlayCredit]:
    return list(await session.scalars(select(PlayCredit).where(PlayCredit.club_id == club.id)))


async def scan_and_grant(bot: BotClient, guest: Guest, staff=ADMIN):
    [ask] = await bot.send(web_app_data_update(visits.guest_token(guest), user_id=staff))
    return ask, await bot.send(callback_update(f"{VISIT_OK}{guest.id}", user_id=staff))


# --- QR гостя ---------------------------------------------------------------------------


async def test_token_is_signed_and_bound_to_club(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    other, _ = await club_with_bot(session, "Другой", TOKEN_B)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)
    token = visits.guest_token(guest)

    assert visits.guest_id_from_token(club, token) == guest.id
    assert visits.guest_id_from_token(other, token) is None  # QR другого клуба
    forged = token.replace(f"VISIT-{guest.id}-", f"VISIT-{guest.id + 1}-")
    assert visits.guest_id_from_token(club, forged) is None
    assert visits.guest_id_from_token(club, "GG-ABCDEF") is None


# --- Путь гостя ----------------------------------------------------------------------------


async def test_full_visit_flow(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)
    headers = api(TOKEN_A, BOT_A, GUEST)

    me = (await client.get("/api/me", headers=headers)).json()
    assert me["visit"] == {"required": True, "has_credit": False, "expires_at": None,
                           "qr": visits.guest_token(guest)}
    r = await client.post("/api/play/wheel", headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "visit_required"

    ask, sent = await scan_and_grant(bot, guest)
    assert "…1285" in ask.text and ask.reply_markup.inline_keyboard[0][0].text == "💈 Отметить визит"
    assert "Визит отмечен" in bot.edited()[-1].text
    note = next(m for m in sent if m.chat_id == GUEST)
    assert "Спасибо за визит" in note.text and note.reply_markup.inline_keyboard[0][0].text == "Открыть приложение"
    [credit] = await credits(session, club)
    assert credit.granted_by == ADMIN and credit.used_at is None

    me = (await client.get("/api/me", headers=headers)).json()
    assert me["visit"]["has_credit"] and me["games"][0]["next_play_at"] is None
    r = await client.post("/api/play/wheel", headers=headers)
    assert r.status_code == 200 and r.json()["next_spin_at"] is None
    await session.refresh(credit)
    assert credit.used_at is not None and credit.play_id is not None

    r = await client.post("/api/play/wheel", headers=headers)  # попытка одна
    assert r.json()["detail"]["code"] == "visit_required"
    assert await session.scalar(select(func.count()).select_from(Play)) == 1


async def test_credit_rules(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)

    await scan_and_grant(bot, guest)
    await scan_and_grant(bot, guest)  # не копятся
    assert "неиспользованная" in telegram.of(methods.AnswerCallbackQuery)[-1].text
    assert len(await credits(session, club)) == 1

    await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))
    await scan_and_grant(bot, guest)  # тот же день — нельзя
    assert "Сегодня визит" in telegram.of(methods.AnswerCallbackQuery)[-1].text
    assert len(await credits(session, club)) == 1


async def test_expired_credit_does_not_play(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)
    session.add(PlayCredit(club_id=club.id, guest_id=guest.id, granted_by=ADMIN,
                           granted_at=datetime.now(UTC) - timedelta(days=20),
                           expires_at=datetime.now(UTC) - timedelta(days=6)))
    await session.flush()
    r = await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))
    assert r.json()["detail"]["code"] == "visit_required"


async def test_unregistered_guest_gets_no_credit(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await bot.send(message_update("/start", user_id=GUEST))  # номер не дал
    guest = await guest_of(session, club)
    await scan_and_grant(bot, guest)
    assert "регистрацию" in telegram.of(methods.AnswerCallbackQuery)[-1].text
    assert await credits(session, club) == []


async def test_cancel_grants_nothing(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    await bot.send(web_app_data_update(visits.guest_token(await guest_of(session, club)), user_id=ADMIN))
    await bot.send(callback_update(VISIT_NO, user_id=ADMIN))
    assert await credits(session, club) == []


# --- Права и изоляция -------------------------------------------------------------------------


async def test_guest_cannot_grant_himself(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)
    await bot.send(callback_update(f"{VISIT_OK}{guest.id}", user_id=GUEST))
    await bot.send(callback_update(f"{VISIT_OK}{guest.id}", user_id=STRANGER))
    await bot.send(web_app_data_update(visits.guest_token(guest), user_id=GUEST))
    assert await credits(session, club) == []


async def test_staff_of_other_club_cannot_grant(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    other, other_bot = await barbershop(session, telegram, client, "Другой", TOKEN_B)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)

    # Админ барбершопа Б сканирует QR гостя барбершопа А в своём боте.
    [reply] = await other_bot.send(web_app_data_update(visits.guest_token(guest), user_id=ADMIN))
    assert "не распознан" in reply.text
    await other_bot.send(callback_update(f"{VISIT_OK}{guest.id}", user_id=ADMIN))
    assert "не найден" in telegram.of(methods.AnswerCallbackQuery)[-1].text
    assert await credits(session, club) == [] and await credits(session, other) == []


async def test_computer_club_keeps_timer(session, telegram, client):
    club, club_bot = await club_with_bot(session, "Arena", TOKEN_A)
    session.add(ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN))
    await session.flush()
    bot = BotClient(client, telegram, club_bot)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)

    me = (await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert me["visit"] is None
    [reply] = await bot.send(web_app_data_update(visits.guest_token(guest), user_id=ADMIN))
    assert "только у барбершопов" in reply.text
    await bot.send(callback_update(f"{VISIT_OK}{guest.id}", user_id=ADMIN))
    assert await credits(session, club) == []
    assert (await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))).status_code == 200
    r = await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))
    assert r.json()["detail"]["code"] == "cooldown"


# --- Сотруднику: карточка гостя, «Сегодня», очистка ----------------------------------------


async def test_guest_card_marks_visit_and_today_counts(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)

    await bot.send(callback_update(f"{GUEST_CARD}{guest.id}:0", user_id=ADMIN))
    card = bot.edited()[-1]
    assert "Попытка за визит: нет" in card.text
    assert card.reply_markup.inline_keyboard[0][0].callback_data == f"{VISIT_OK}{guest.id}"

    await bot.send(callback_update(f"{VISIT_OK}{guest.id}", user_id=ADMIN))
    await bot.send(callback_update(f"{GUEST_CARD}{guest.id}:0", user_id=ADMIN))
    card = bot.edited()[-1]
    assert "Попытка за визит: есть" in card.text
    assert all(b.callback_data != f"{VISIT_OK}{guest.id}" for row in card.reply_markup.inline_keyboard for b in row)

    [today] = await bot.send(message_update(TODAY_BUTTON, user_id=ADMIN))
    assert "Отмечено визитов: 1" in today.text


async def test_wipe_removes_credits(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)
    await scan_and_grant(bot, guest)
    await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))
    await clubs.wipe_game_data(session, club)
    assert await credits(session, club) == []


# --- Один QR гостя: визит и призы ---------------------------------------------------------


async def add_code(session, club, guest, code="GGTEST01") -> PrizeCode:
    prize = PrizeCode(code=code, club_id=club.id, guest_id=guest.id,
                      prize_option_id=(await clubs.active_prizes(session, club))[0].id, title="Скидка 20%",
                      expires_at=datetime.now(UTC) + timedelta(days=14))
    session.add(prize)
    await session.flush()
    return prize


async def test_one_qr_shows_prizes_and_redeems(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)
    code = await add_code(session, club, guest)

    [card] = await bot.send(web_app_data_update(visits.guest_token(guest), user_id=ADMIN))
    assert "Призы к погашению" in card.text and code.title in card.text
    buttons = [b.callback_data for row in card.reply_markup.inline_keyboard for b in row]
    assert buttons == [f"{VISIT_OK}{guest.id}", f"{VISIT_REDEEM}{code.code}"]

    sent = await bot.send(callback_update(f"{VISIT_REDEEM}{code.code}", user_id=ADMIN))
    await session.refresh(code)
    assert code.redeemed_by == ADMIN
    after = bot.edited()[-1]
    assert "Погашено" in after.text and "Призов к погашению нет" in after.text
    # Визит можно отметить с того же экрана.
    assert after.reply_markup.inline_keyboard[0][0].callback_data == f"{VISIT_OK}{guest.id}"
    assert any("Приз получен" in m.text for m in sent if m.chat_id == GUEST)

    await bot.send(callback_update(f"{VISIT_REDEEM}{code.code}", user_id=ADMIN))  # повторно — не гасится
    assert "Не погашено" in bot.edited()[-1].text


async def test_scan_redeem_is_staff_only_and_club_bound(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    other, other_bot = await barbershop(session, telegram, client, "Другой", TOKEN_B)
    await register(bot, GUEST, "77010001285")
    guest = await guest_of(session, club)
    code = await add_code(session, club, guest, "GGTEST02")

    await bot.send(callback_update(f"{VISIT_REDEEM}{code.code}", user_id=GUEST))
    await bot.send(callback_update(f"{VISIT_REDEEM}{code.code}", user_id=STRANGER))
    await other_bot.send(callback_update(f"{VISIT_REDEEM}{code.code}", user_id=ADMIN))
    assert "не найден" in telegram.of(methods.AnswerCallbackQuery)[-1].text
    await session.refresh(code)
    assert code.redeemed_at is None


# --- Мастерам — без «Оформления»; статистика визитов ------------------------------------------


def keyboard_texts(reply) -> list[str]:
    return [b.text for row in reply.reply_markup.keyboard for b in row]


async def test_barber_admins_have_no_branding(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    session.add(ClubStaff(club_id=club.id, telegram_id=STRANGER, role=StaffRole.OWNER))
    await session.flush()

    [menu] = await bot.send(message_update("/admin", user_id=ADMIN))
    assert BRAND_BUTTON not in keyboard_texts(menu) and "Оформление" not in menu.text
    [reply] = await bot.send(message_update(BRAND_BUTTON, user_id=ADMIN))
    assert "суперадмин" in reply.text
    palette = club.branding
    await bot.send(callback_update("br:pal:neon", user_id=ADMIN))
    assert "суперадмин" in telegram.of(methods.AnswerCallbackQuery)[-1].text
    await session.refresh(club)
    assert club.branding == palette

    [menu] = await bot.send(message_update("/admin", user_id=STRANGER))  # владельцу барбершопа — можно
    assert BRAND_BUTTON in keyboard_texts(menu)


async def test_computer_club_admin_keeps_branding(session, telegram, client):
    club, club_bot = await club_with_bot(session, "Arena", TOKEN_A)
    session.add(ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN))
    await session.flush()
    [menu] = await BotClient(client, telegram, club_bot).send(message_update("/admin", user_id=ADMIN))
    assert BRAND_BUTTON in keyboard_texts(menu)


async def test_today_shows_visits_by_staff_and_returning_guests(session, telegram, client):
    club, bot = await barbershop(session, telegram, client)
    await register(bot, GUEST, "77010001285")
    await register(bot, STRANGER, "77010009999")
    first, second = await guest_of(session, club), await guest_of(session, club, STRANGER)
    long_ago = datetime.now(UTC) - timedelta(days=20)
    session.add(PlayCredit(club_id=club.id, guest_id=first.id, granted_by=ADMIN, granted_at=long_ago,
                           expires_at=long_ago + timedelta(days=14), used_at=long_ago))
    await session.flush()
    await scan_and_grant(bot, first)
    await scan_and_grant(bot, second)

    [today] = await bot.send(message_update(TODAY_BUTTON, user_id=ADMIN))
    assert "Отмечено визитов: 2" in today.text
    assert "Визиты по мастерам:" in today.text and "— 2" in today.text
    assert "визитов 3, гостей 2, из них пришли снова 1 (50%)" in today.text
