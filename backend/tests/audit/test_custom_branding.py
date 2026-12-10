"""Своё оформление клуба: фон, цвета, шрифт, картинки игр и призов, черновик, предпросмотр, права."""

from datetime import UTC, datetime
from io import BytesIO

import pytest
from aiogram import methods
from PIL import Image
from sqlalchemy import select

from app.bots.admin import BRAND_BUTTON, GUEST_FIND
from app.bots.branding_editor import RESET_ALL_ASK, RESET_ALL_YES, RESET_YES
from app.bots.custom_editor import (
    BACKGROUND, COLOR, DISCARD, FONT, FONTS, IMAGE, IMAGES, MENU, PUBLISH, REMOVE,
)
from app.bots.dispatcher import dp
from app.bots.prize_editor import IMAGE as PRIZE_IMAGE
from app.bots.prize_editor import IMAGE_DEL
from app.models import Club, ClubBot, ClubStaff, Guest, Play, PrizeCode, StaffRole
from app.services import branding, clubs, images
from app.services.business import BusinessType
from app.services import custom_branding as custom
from tests.audit.conftest import BOT_A, BOT_B, OWNER, TOKEN_A, TOKEN_B, api, club_with_bot
from tests.audit.test_branding import photo_update
from tests.botkit import BotClient, callback_update, message_update

SUPER, ADMIN, GUEST = 2001, 2002, 555


def picture(size=(200, 300), fmt="PNG", color=(255, 0, 0, 128), mode="RGBA", **kw) -> bytes:
    out = BytesIO()
    Image.new(mode, size, color).save(out, fmt, **kw)
    return out.getvalue()


@pytest.fixture(autouse=True)
def clean_fsm():
    dp.fsm.storage.storage.clear()
    yield
    dp.fsm.storage.storage.clear()


@pytest.fixture
async def arena(session, telegram, client, media):
    club, row = await club_with_bot(session, "Arena", TOKEN_A)
    session.add_all([ClubStaff(club_id=club.id, telegram_id=SUPER, role=StaffRole.OWNER),
                     ClubStaff(club_id=club.id, telegram_id=ADMIN, role=StaffRole.ADMIN)])
    await session.flush()
    return club, BotClient(client, telegram, row), media / str(club.id)


def press(data, user_id=SUPER):
    return callback_update(data, user_id=user_id)


def text(value, user_id=SUPER):
    return message_update(value, user_id=user_id)


async def send_picture(bot, content, user_id=SUPER):
    bot.telegram.files["pic"] = content
    return await bot.send(photo_update("pic", user_id=user_id))


async def me(client, user_id=GUEST, preview=False, token=TOKEN_A, bot_id=BOT_A) -> dict:
    headers = {**api(token, bot_id, user_id), **({"X-Preview": "1"} if preview else {})}
    return (await client.get("/api/me", headers=headers)).json()


# --- Проверка значений ------------------------------------------------------------------------


@pytest.mark.parametrize("raw,expected", [("#1A0B2E", "#1a0b2e"), ("abc", "#aabbcc"), (" #fff ", "#ffffff")])
def test_color_is_normalized(raw, expected):
    assert custom.parse_color(raw) == expected


@pytest.mark.parametrize("raw", ["red", "#12", "#12345g", "url(x)", "#fff;}", "rgb(1,2,3)", "", "#1234567"])
def test_not_a_color_is_rejected(raw):
    with pytest.raises(branding.BrandingError):
        custom.parse_color(raw)


@pytest.mark.parametrize("raw", ["#ffffff", "#ffcc00", "#1a0b2e #ffffff", "#000 #111 #222", ""])
def test_light_or_wrong_background_is_rejected(raw):
    with pytest.raises(branding.BrandingError):
        custom.parse_background(raw)


def test_unreadable_accent_is_rejected_and_text_color_follows():
    with pytest.raises(branding.BrandingError):
        custom.parse_accent("#101010")
    assert custom.parse_accent("#ff4d00") == "#ff4d00"
    assert custom.text_on("#ffe600") == "#10121a" and custom.text_on("#3000ff") == "#ffffff"


# --- Картинки ---------------------------------------------------------------------------------


def test_image_is_shrunk_reencoded_and_keeps_transparency():
    packed = Image.open(BytesIO(images.compress(picture((3000, 1500)), 400)))
    assert packed.format == "WEBP" and packed.size == (400, 200) and packed.mode == "RGBA"


def test_image_metadata_is_removed():
    exif = Image.Exif()
    exif[0x010E] = "секретное место съёмки"
    packed = images.compress(picture(fmt="JPEG", mode="RGB", color=(1, 2, 3), exif=exif), 400)
    assert not Image.open(BytesIO(packed)).getexif()


def huge_png() -> bytes:
    """Файл в пару сотен байт, который распаковался бы в гигабайты."""
    raw = bytearray(picture((64, 64)))
    raw[16:24] = (60000).to_bytes(4, "big") * 2
    return bytes(raw)


@pytest.mark.parametrize("content", [
    b"", b"not an image", b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>", picture()[:60],
    picture(fmt="GIF", mode="P", color=1), picture((8, 8)), huge_png(), b"x" * (images.MAX_BYTES + 1),
])
def test_bad_images_are_rejected(content):
    with pytest.raises(images.ImageError):
        images.compress(content, 400)


# --- Черновик, предпросмотр, публикация -------------------------------------------------------


async def test_draft_is_hidden_until_published(session, client, arena):
    club, bot, folder = arena
    await bot.send(press(BACKGROUND))
    await bot.send(text("#1a0b2e #0b1a2e"))
    await bot.send(press(f"{COLOR}accent"))
    await bot.send(text("ffe600"))
    await bot.send(press(f"{COLOR}rim"))
    await bot.send(text("#000"))
    await bot.send(press(FONTS))
    await bot.send(press(f"{FONT}russo"))
    await bot.send(press(IMAGES))
    await bot.send(press(f"{IMAGE}cup"))
    [done] = await send_picture(bot, picture())
    assert "черновик" in done.text

    guest = await me(client)
    assert guest["preview"] is False and guest["branding"]["custom"]["accent"] is None
    draft = await me(client, SUPER, preview=True)
    c = draft["branding"]["custom"]
    assert draft["preview"] is True and all(g["enabled"] for g in draft["games"])
    assert (c["accent"], c["accent_text"], c["rim"], c["font"]) == ("#ffe600", "#10121a", "#000000", "russo")
    assert c["background"] == {"color": "#1a0b2e", "color2": "#0b1a2e", "image_url": None}

    await bot.send(press(PUBLISH))

    c2 = (await me(client))["branding"]["custom"]
    assert c2 == c
    served = await client.get(c2["images"]["cup"])
    assert served.status_code == 200 and Image.open(BytesIO(served.content)).format == "WEBP"
    assert (await me(client))["branding"]["customized"] is True


@pytest.mark.parametrize("user_id", [GUEST, ADMIN])
async def test_preview_flag_does_not_work_for_others(session, client, arena, user_id):
    club, bot, _ = arena
    await bot.send(press(f"{FONT}play"))
    body = await me(client, user_id, preview=True)
    assert body["preview"] is False and body["branding"]["custom"]["font"] is None


async def test_preview_of_other_club_is_not_visible(session, client, arena):
    club, bot, _ = arena
    other, _ = await club_with_bot(session, "Другой", TOKEN_B)
    custom.set_font(other, "play")
    await session.flush()
    body = await me(client, SUPER, preview=True, token=TOKEN_B, bot_id=BOT_B)
    assert body["preview"] is False and body["branding"]["custom"]["font"] is None


async def test_preview_does_not_let_play(session, client, arena):
    """Предпросмотр меняет только вид: правила игры на сервере прежние."""
    club, _, _ = arena
    r = await client.post("/api/play/cups", headers={**api(TOKEN_A, BOT_A, SUPER), "X-Preview": "1"}, json={"choice": 0})
    assert r.status_code == 403
    session.add(Guest(club_id=club.id, telegram_id=SUPER, phone="+77010000000", consent_at=datetime.now(UTC)))
    await session.flush()
    r = await client.post("/api/play/cups", headers={**api(TOKEN_A, BOT_A, SUPER), "X-Preview": "1"}, json={"choice": 0})
    assert r.status_code == 409 and await session.scalar(select(Play)) is None  # игра выключена


async def test_discard_returns_published_and_removes_files(session, client, arena):
    club, bot, folder = arena
    await bot.send(press(f"{IMAGE}hub"))
    await send_picture(bot, picture())
    await bot.send(press(PUBLISH))
    [published] = folder.glob("hub-*.webp")

    await bot.send(press(f"{IMAGE}hub"))
    await send_picture(bot, picture(color=(0, 255, 0, 255)))
    assert len(list(folder.glob("hub-*.webp"))) == 2  # прежняя ещё видна гостям
    await bot.send(press(DISCARD))

    assert list(folder.glob("hub-*.webp")) == [published]
    assert (await me(client))["branding"]["custom"]["images"]["hub"].endswith(published.name)
    assert "draft" not in (club.branding or {})


async def test_publish_removes_replaced_file(arena):
    _, bot, folder = arena
    for color in ((255, 0, 0, 255), (0, 0, 255, 255)):
        await bot.send(press(BACKGROUND))
        await send_picture(bot, picture(color=color))
        await bot.send(press(PUBLISH))
    assert len(list(folder.glob("bg_image-*.webp"))) == 1


async def test_background_color_replaces_picture_and_can_be_removed(session, client, arena):
    _, bot, folder = arena
    await bot.send(press(BACKGROUND))
    await send_picture(bot, picture())
    await bot.send(press(PUBLISH))
    await bot.send(press(BACKGROUND))
    await bot.send(text("#1a0b2e"))
    await bot.send(press(PUBLISH))
    assert (await me(client))["branding"]["custom"]["background"] == {
        "color": "#1a0b2e", "color2": None, "image_url": None}
    assert list(folder.glob("bg_image-*")) == []

    await bot.send(press(f"{REMOVE}background"))
    await bot.send(press(PUBLISH))
    assert (await me(client))["branding"]["custom"]["background"]["color"] is None


async def test_returning_to_published_values_drops_the_draft(session, arena):
    club, bot, _ = arena
    await bot.send(press(f"{FONT}play"))
    await bot.send(press(f"{FONT}default"))
    assert custom.draft(club) is None
    await bot.send(press(PUBLISH))
    assert bot.telegram.of(methods.AnswerCallbackQuery)[-1].show_alert


# --- Права, ввод, сброс -----------------------------------------------------------------------


@pytest.mark.parametrize("data", [MENU, BACKGROUND, f"{COLOR}accent", FONTS, f"{FONT}play", IMAGES, f"{IMAGE}cup",
                                  f"{REMOVE}cup", PUBLISH, DISCARD, RESET_ALL_ASK, RESET_ALL_YES])
@pytest.mark.parametrize("user_id", [ADMIN, GUEST])
async def test_admin_and_guest_cannot_customize(session, client, arena, data, user_id):
    club, bot, _ = arena
    club.branding = {"palette": "gold", "custom": {"font": "russo"}, "draft": {"custom": {"font": "play"}}}
    await session.flush()
    before = dict(club.branding)

    await bot.send(press(data, user_id))
    await bot.send(text("#1a0b2e", user_id))
    await send_picture(bot, picture(), user_id)

    await session.refresh(club)
    assert club.branding == before


async def test_demoted_superadmin_cannot_finish_input(session, arena):
    club, bot, folder = arena
    await bot.send(press(f"{COLOR}accent"))
    staff = await session.scalar(select(ClubStaff).where(ClubStaff.telegram_id == SUPER))
    staff.role = StaffRole.ADMIN
    await session.flush()
    await bot.send(text("#ff0000"))
    assert custom.draft(club) is None


async def test_bad_values_ask_again(arena):
    club, bot, _ = arena
    await bot.send(press(BACKGROUND))
    [light] = await bot.send(text("#ffffff"))
    [junk] = await send_picture(bot, b"not an image")
    [ok] = await bot.send(text("#1a0b2e"))
    assert "светлый" in light.text and "Нужна картинка" in junk.text and "Сохранено" in ok.text

    await bot.send(press(f"{IMAGE}cup"))
    [expected] = await bot.send(text("стакан"))
    assert "Жду картинку" in expected.text


@pytest.mark.parametrize("data", [f"{IMAGE}../../x", f"{COLOR}body", f"{FONT}comic", f"{REMOVE}logo", "cu:unknown"])
async def test_unknown_keys_are_refused(arena, data):
    club, bot, _ = arena
    await bot.send(press(data))
    assert bot.telegram.of(methods.AnswerCallbackQuery)[-1].show_alert and custom.draft(club) is None


@pytest.mark.parametrize("leave", [BRAND_BUTTON, "/admin", "/cancel"])
async def test_menu_or_command_leaves_input(arena, leave):
    club, bot, _ = arena
    await bot.send(press(f"{COLOR}accent"))
    await bot.send(text(leave))
    await bot.send(text("#ff0000"))
    assert custom.draft(club) is None


async def test_stale_search_state_does_not_catch_color(arena):
    club, bot, _ = arena
    await bot.send(press(GUEST_FIND))
    await bot.send(press(f"{COLOR}accent"))
    await bot.send(text("#ff0000"))
    assert custom.draft(club) == {"accent": "#ff0000"}


async def test_resets(session, arena):
    club, bot, folder = arena
    branding.set_palette(club, "gold")
    branding.set_code_prefix(club, "CA")
    await session.flush()
    await bot.send(press(f"{IMAGE}cup"))
    await send_picture(bot, picture())
    await bot.send(press(PUBLISH))

    await bot.send(press(RESET_YES, ADMIN))  # обычный сброс доступен админу и своё оформление не трогает
    assert branding.resolved(club)["palette"] == "classic" and custom.published(club)["cup"]

    await bot.send(press(RESET_ALL_ASK))
    assert custom.published(club)
    await bot.send(press(RESET_ALL_YES))
    assert club.branding == {"code_prefix": "CA"} and list(folder.glob("*.webp")) == []


async def test_owner_is_notified_on_publish(arena, platform_on):
    _, bot, _ = arena
    await bot.send(press(f"{FONT}play"))
    assert not [m for m in bot.telegram.of(methods.SendMessage) if m.chat_id == OWNER]  # черновик — без уведомлений
    await bot.send(press(PUBLISH))
    [note] = [m for m in bot.telegram.of(methods.SendMessage) if m.chat_id == OWNER]
    assert "изменило оформление" in note.text


async def test_other_club_is_untouched(session, arena):
    _, bot, _ = arena
    other, row = await club_with_bot(session, "Другой", TOKEN_B)
    await BotClient(bot.client, bot.telegram, row).send(press(f"{FONT}play"))  # здесь он гость
    await bot.send(press(f"{FONT}play"))
    await bot.send(press(PUBLISH))
    await session.refresh(other)
    assert other.branding is None


def test_cleanup_keeps_logo_and_prize_pictures(media):
    club = Club(id=9, name="А", branding={"logo": "logo-1.webp"})
    folder = media / "9"
    folder.mkdir()
    for name in ("logo-1.webp", "prize-5-abc.webp", "cup-old.webp", "bg_image-old.webp"):
        (folder / name).write_bytes(b"x")
    custom.cleanup_files(club)
    assert sorted(p.name for p in folder.iterdir()) == ["logo-1.webp", "prize-5-abc.webp"]


# --- Картинки призов --------------------------------------------------------------------------


async def test_prize_picture_is_shown_everywhere_and_can_be_removed(session, client, arena):
    club, bot, folder = arena
    [prize] = await clubs.active_prizes(session, club)
    session.add(Guest(club_id=club.id, telegram_id=GUEST, phone="+77010000000", consent_at=datetime.now(UTC)))
    await session.flush()

    await bot.send(press(f"{PRIZE_IMAGE}{prize.id}"))
    [done] = await send_picture(bot, picture())
    assert "Картинка: своя" in done.text

    h = api(TOKEN_A, BOT_A, GUEST)
    [shown] = (await client.get("/api/games/wheel", headers=h)).json()["prizes"]
    won = (await client.post("/api/spin", headers=h)).json()["prize"]
    [mine] = (await client.get("/api/prizes", headers=h)).json()["prizes"]
    assert shown["image_url"] == won["image_url"] == mine["image_url"]
    assert (await client.get(shown["image_url"])).status_code == 200

    await bot.send(press(f"{IMAGE_DEL}{prize.id}"))
    [shown] = (await client.get("/api/games/wheel", headers=h)).json()["prizes"]
    assert shown["image_url"] is None and list(folder.glob("prize-*")) == []
    assert await session.scalar(select(PrizeCode)) is not None


async def test_new_prize_picture_replaces_file(session, arena):
    club, bot, folder = arena
    [prize] = await clubs.active_prizes(session, club)
    for color in ((1, 2, 3, 255), (200, 2, 3, 255)):
        await bot.send(press(f"{PRIZE_IMAGE}{prize.id}"))
        await send_picture(bot, picture(color=color))
    assert [p.name for p in folder.glob("prize-*")] == [prize.image]


async def test_prize_picture_rights_and_isolation(session, arena):
    club, bot, folder = arena
    other, row = await club_with_bot(session, "Другой", TOKEN_B)
    [foreign] = await clubs.active_prizes(session, other)
    [prize] = await clubs.active_prizes(session, club)
    empty = await clubs.add_prize(session, club, "Пусто", 10, None, is_empty=True)

    for data, user in ((f"{PRIZE_IMAGE}{foreign.id}", SUPER), (f"{PRIZE_IMAGE}{prize.id}", ADMIN),
                       (f"{PRIZE_IMAGE}{empty.id}", SUPER), (f"{PRIZE_IMAGE}{prize.id}", GUEST)):
        await bot.send(press(data, user))
        await send_picture(bot, picture(), user)

    for p in (foreign, prize, empty):
        await session.refresh(p)
        assert p.image is None
    assert not folder.exists() or list(folder.glob("prize-*")) == []


async def test_bad_prize_picture_asks_again(session, arena):
    club, bot, _ = arena
    [prize] = await clubs.active_prizes(session, club)
    await bot.send(press(f"{PRIZE_IMAGE}{prize.id}"))
    [bad] = await send_picture(bot, b"junk")
    [word] = await bot.send(text("картинка"))
    [ok] = await send_picture(bot, picture())
    assert "Нужна картинка" in bad.text and "Жду картинку" in word.text and "Сохранено" in ok.text


async def test_preview_button_opens_this_bot(session, arena):
    """Предпросмотр открывается кнопкой с адресом этого бота."""
    club, bot, _ = arena
    await bot.send(press(MENU))
    [menu] = bot.edited()
    row = await session.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    urls = [b.web_app.url for r in menu.reply_markup.inline_keyboard for b in r if b.web_app]
    assert urls == [f"https://example.test/app/?bot={row.bot_id}&preview=1"]


def buttons_of(message) -> set[str]:
    return {b.callback_data for r in message.reply_markup.inline_keyboard for b in r if b.callback_data}


@pytest.mark.parametrize("kind", [BusinessType.BARBER, BusinessType.COFFEE])
async def test_minimal_style_shows_only_what_guest_sees(session, arena, kind):
    """«Минимализм»: фон, обод, кейс и карточки игр не видны гостю — и в боте их нет."""
    club, bot, _ = arena
    club.business_type = kind
    await session.flush()

    await bot.send(press(MENU))
    [menu] = bot.edited()
    assert BACKGROUND not in buttons_of(menu) and f"{COLOR}rim" not in buttons_of(menu)
    assert {f"{COLOR}accent", FONTS, IMAGES} <= buttons_of(menu)
    assert "Фон:" not in menu.text and "Обод" not in menu.text and "Цвет кнопок: белый" in menu.text

    await bot.send(press(IMAGES))
    [pictures] = bot.edited()
    assert buttons_of(pictures) - {MENU} == {f"{IMAGE}cup", f"{IMAGE}hub"}

    await bot.send(press(f"{COLOR}accent"))
    [ask] = bot.edited()
    assert "белый" in ask.text and "палитр" not in ask.text


async def test_tiles_style_keeps_all_settings(arena):
    _, bot, _ = arena
    await bot.send(press(MENU))
    [menu] = bot.edited()
    assert {BACKGROUND, f"{COLOR}rim", f"{COLOR}accent", FONTS, IMAGES} <= buttons_of(menu)
    await bot.send(press(IMAGES))
    [pictures] = bot.edited()
    assert len(buttons_of(pictures) - {MENU}) == len(custom.IMAGES)
