"""Бот клуба → «🎨 Оформление»: палитра, префикс, логотип; права, изоляция клубов, уведомления."""

import pytest
from aiogram import methods
from sqlalchemy import select

from app.bots.admin import BRAND_BUTTON, GAMES_BUTTON, GUEST_FIND, TODAY_BUTTON
from app.bots.branding_editor import CODE_PREFIX, LOGO, MENU, PALETTE, PALETTES, RESET_ASK, RESET_YES
from app.bots.dispatcher import dp
from app.models import ClubBot, ClubStaff, StaffRole
from app.services import branding
from tests.audit.conftest import BOT_A, OWNER, TOKEN_A, TOKEN_B, api, club_with_bot
from tests.audit.test_branding import PNG, photo_update
from tests.botkit import BotClient, callback_update, message_update

SUPER, ADMIN, GUEST = 2001, 2002, 555


@pytest.fixture(autouse=True)
def clean_fsm():
    dp.fsm.storage.storage.clear()
    yield
    dp.fsm.storage.storage.clear()


@pytest.fixture
async def club_bot(session, telegram, client, media):
    club, row = await club_with_bot(session, "Arena", TOKEN_A)
    session.add_all([ClubStaff(club_id=club.id, telegram_id=SUPER, role=StaffRole.OWNER),
                     ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN)])
    await session.flush()
    return club, BotClient(client, telegram, row)


def press(data, user_id=SUPER):
    return callback_update(data, user_id=user_id)


def text(value, user_id=SUPER):
    return message_update(value, user_id=user_id)


async def current(session, club) -> dict:
    await session.refresh(club)
    return branding.resolved(club)


@pytest.mark.parametrize("who", [SUPER, ADMIN])
async def test_staff_changes_everything(session, client, club_bot, who):
    club, bot = club_bot

    [menu] = await bot.send(text(BRAND_BUTTON, who))
    labels = [b.text for row in menu.reply_markup.inline_keyboard for b in row]
    assert labels[:5] == ["🧩 Вид", "🎨 Палитра", "🖼 Логотип", "🏷 Префикс кодов", "↩️ Сбросить"]
    assert ("✨ Своё оформление" in labels) == (who == SUPER)  # админу — только простые настройки

    await bot.send(press(PALETTES, who))
    await bot.send(press(f"{PALETTE}neon", who))
    await bot.send(press(CODE_PREFIX, who))
    await bot.send(text("ca", who))
    await bot.send(press(LOGO, who))
    bot.telegram.files["logo-file"] = PNG
    [done] = await bot.send(photo_update("logo-file", user_id=who))

    b = await current(session, club)
    assert (b["palette"], b["code_prefix"]) == ("neon", "CA") and "Сохранено" in done.text
    me = (await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))).json()["branding"]
    assert me["palette"] == "neon" and (await client.get(me["logo_url"])).content == PNG


async def test_reset_asks_first_and_keeps_prefix(session, club_bot):
    club, bot = club_bot
    branding.set_palette(club, "gold")
    branding.set_code_prefix(club, "CA")
    await session.flush()

    await bot.send(press(RESET_ASK))
    assert (await current(session, club))["palette"] == "gold"
    await bot.send(press(RESET_YES))

    b = await current(session, club)
    assert (b["palette"], b["code_prefix"]) == ("classic", "CA")


async def test_bad_values_ask_again(session, club_bot):
    club, bot = club_bot
    await bot.send(press(CODE_PREFIX))
    [bad] = await bot.send(text("1A"))
    [good] = await bot.send(text("GO"))
    assert "латинских" in bad.text and "Сохранено" in good.text

    await bot.send(press(LOGO))
    [not_image] = await bot.send(text("логотип"))
    [pdf] = await bot.send(message_update(user_id=SUPER, document={
        "file_id": "d", "file_unique_id": "d", "mime_type": "application/pdf", "file_size": 10}))
    [big] = await bot.send(message_update(user_id=SUPER, document={
        "file_id": "d", "file_unique_id": "d", "mime_type": "image/png", "file_size": branding.IMAGE_MAX_BYTES + 1}))
    assert "Жду картинку" in not_image.text and "Нужна картинка" in pdf.text and "5 МБ" in big.text

    await bot.send(press(f"{PALETTE}rainbow"))
    assert bot.telegram.of(methods.AnswerCallbackQuery)[-1].show_alert
    b = await current(session, club)
    assert (b["palette"], b["code_prefix"], b["logo_url"]) == ("classic", "GO", None)


@pytest.mark.parametrize("data", [MENU, PALETTES, f"{PALETTE}neon", CODE_PREFIX, LOGO, RESET_ASK, RESET_YES])
async def test_guest_cannot_change(session, club_bot, data):
    club, bot = club_bot
    user_id = GUEST
    branding.set_code_prefix(club, "CA")
    branding.set_palette(club, "gold")
    await session.flush()

    await bot.send(press(data, user_id=user_id))
    await bot.send(text("XX", user_id=user_id))
    await bot.send(photo_update("logo-file", user_id=user_id))

    b = await current(session, club)
    assert (b["palette"], b["code_prefix"], b["logo_url"]) == ("gold", "CA", None)


async def test_admin_sees_branding_but_not_prizes(club_bot):
    _, bot = club_bot
    [panel] = await bot.send(text("/admin", user_id=ADMIN))
    labels = [b.text for row in panel.reply_markup.keyboard for b in row]
    assert BRAND_BUTTON in labels and GAMES_BUTTON not in labels


async def test_guest_button_text_does_not_open_branding(club_bot):
    _, bot = club_bot
    replies = await bot.send(text(BRAND_BUTTON, user_id=GUEST))
    assert not any("Палитра" in r.text for r in replies)


async def test_removed_staff_cannot_finish_input(session, club_bot):
    club, bot = club_bot
    await bot.send(press(CODE_PREFIX, ADMIN))
    staff = await session.scalar(select(ClubStaff).where(ClubStaff.telegram_id == ADMIN))
    await session.delete(staff)
    await session.flush()

    await bot.send(text("XX", ADMIN))

    assert (await current(session, club))["code_prefix"] == "GG"


async def test_other_club_is_not_touched(session, club_bot):
    _, bot = club_bot
    other, _ = await club_with_bot(session, "Другой", TOKEN_B)

    await bot.send(press(f"{PALETTE}neon"))

    assert (await current(session, other))["palette"] == "classic"
    foreign = BotClient(bot.client, bot.telegram, await session.scalar(
        select(ClubBot).where(ClubBot.club_id == other.id)))
    await foreign.send(press(f"{PALETTE}gold"))  # сотрудник чужого клуба здесь — обычный гость
    assert (await current(session, other))["palette"] == "classic"


@pytest.mark.parametrize("leave", [TODAY_BUTTON, GAMES_BUTTON, BRAND_BUTTON, "/admin", "/cancel"])
async def test_menu_or_command_leaves_input(session, club_bot, leave):
    club, bot = club_bot
    await bot.send(press(CODE_PREFIX))
    await bot.send(text(leave))
    await bot.send(text("XX"))
    assert (await current(session, club))["code_prefix"] == "GG"


async def test_brand_button_leaves_guest_search(club_bot):
    _, bot = club_bot
    await bot.send(press(GUEST_FIND))
    [reply] = await bot.send(text(BRAND_BUTTON))
    assert "Оформление" in reply.text


async def test_branding_change_does_not_bother_platform_owner(session, club_bot, platform_on):
    """В пульт — только важное: оформление владельцу платформы не присылается."""
    _, bot = club_bot
    await bot.send(press(f"{PALETTE}neon"))
    await bot.send(press(RESET_YES))
    assert not [m for m in bot.telegram.of(methods.SendMessage) if m.chat_id == OWNER]


async def test_stale_button_answers(club_bot):
    _, bot = club_bot
    await bot.send(press("br:unknown"))
    assert bot.telegram.of(methods.AnswerCallbackQuery)[-1].show_alert
