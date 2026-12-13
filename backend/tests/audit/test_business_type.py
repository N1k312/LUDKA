"""Тип заведения: компьютерный клуб, кофейня, барбершоп (этап 1 — слова, призы, палитра).

Игры и промокоды у всех типов одинаковые; проверяется, что гость видит слова своего заведения,
пульт создаёт заведение нужного типа с готовыми призами, а смена типа ничего, кроме слов, не трогает.
"""

import pytest
from aiogram import methods
from sqlalchemy import select

from app.bots.admin import GAMES_BUTTON, GUESTS_BUTTON, PICK_ADMIN, STAFF_BUTTON, TODAY_BUTTON
from app.models import Club, ClubStaff, Guest, StaffRole
from app.platform_bot.handlers import KINDS
from app.bots.branding_editor import MENU as BR_MENU
from app.bots.branding_editor import STYLE as BR_STYLE
from app.bots.branding_editor import STYLES as BR_STYLES
from app.services import branding, business, clubs, visits
from app.services.business import PROFILES, STYLES, BusinessType, business_type, words
from app.services.prizes import PrizeError, parse_new_prize
from tests.audit.conftest import BOT_A, TOKEN_A, api, club_with_bot, nav, register, say
from tests.botkit import BotClient, callback_update, message_update, users_shared_update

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
        assert p.style in STYLES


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
    # Кофейня — игра после покупки: без отметки играть нельзя
    blocked = await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))
    assert blocked.status_code == 409 and "после покупки" in blocked.json()["detail"]["message"]
    guest = await session.scalar(select(Guest).where(Guest.club_id == club.id))
    await visits.grant(session, club, guest.id, staff_id=1)
    telegram.calls.clear()
    await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, GUEST))
    prize_text = telegram.of(methods.SendMessage)[-1].text
    assert "Покажите промокод бариста кофейни" in prize_text

    me = (await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert me["club"]["words"] == {"type": "coffee", "genitive": "кофейни", "dative": "кофейне",
                                   "staff": "бариста", "visit": "покупка", "visit_gen": "покупки",
                                   "visit_acc": "покупку", "visits": "покупок",
                                   "after_each": "после каждой покупки", "marker": "бариста"}
    assert me["visit"]["required"] is True
    assert me["club"]["style"] == "minimal"  # кофейня — строгий вид, как барбершоп
    rules = (await client.get("/api/rules", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert rules["words"]["genitive"] == "кофейни"


async def test_computer_club_texts_unchanged(session, telegram, client):
    club, club_bot = await club_with_bot(session, "Arena", TOKEN_A)
    bot = BotClient(client, telegram, club_bot)
    await bot.send(message_update("/start", user_id=GUEST))
    first = telegram.of(methods.SendMessage)[-1].text
    assert "бот клуба" in first and "часы игры" in first
    assert words(club)["genitive"] == "клуба"
    me = (await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))).json()
    assert me["club"]["style"] == "tiles"  # ПК-клуб — игровой вид


def test_barbershop_gets_minimal_style():
    assert PROFILES[BusinessType.BARBER].style == "minimal"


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
    assert "💈" in pbot.texts()[-1]  # карточка с новым типом
    assert "после визита" in pbot.texts()[-1] and "раз в" not in pbot.texts()[-1]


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


async def test_barbershop_staff_never_see_club_word(session, telegram, client):
    """Сотрудники барбершопа видят «барбершоп», а не «клуб», на всех экранах админ-панели."""
    club, club_bot = await club_with_bot(session, "Barber King", TOKEN_A)
    club.business_type = BusinessType.BARBER
    session.add(ClubStaff(club_id=club.id, telegram_id=1001, role=StaffRole.OWNER))
    await session.flush()
    bot = BotClient(client, telegram, club_bot)

    replies = []
    for text in ("/admin", GUESTS_BUTTON, STAFF_BUTTON, TODAY_BUTTON, GAMES_BUTTON):
        replies += await bot.send(message_update(text, user_id=1001))
    replies += await bot.send(users_shared_update(PICK_ADMIN, 2002, user_id=1001))

    texts = [m.text for m in replies]
    assert any("Админ-панель барбершопа" in t for t in texts)
    assert any("Сотрудники барбершопа" in t for t in texts)
    assert any("админ барбершопа" in t for t in texts)  # ответ суперадмину и приветствие новому
    assert not [t for t in texts if "клуб" in t.lower()]


# --- Вид Mini App: ПК-клуб выбирает «Минимализм» или «Плитка» ------------------------------


async def test_club_chooses_style_in_pult_and_guest_gets_it(session, pbot, client):
    club, row = await club_with_bot(session, "Arena", TOKEN_A)
    assert business.style(club) == "tiles"

    await pbot.send(nav("brand", club.id))
    assert "Вид: Плитка" in pbot.texts()[-1]
    await pbot.send(nav("brand_styles", club.id))
    await pbot.send(nav("brand_style", club.id, STYLES.index("minimal")))
    await session.refresh(club)
    assert business.style(club) == "minimal"
    card = pbot.texts()[-1]
    assert "Вид сохранён" in card and "Вид: Минимализм" in card and "Палитра" not in card

    response = await client.get("/api/me", headers=api(TOKEN_A, BOT_A, GUEST))
    assert response.json()["club"]["style"] == "minimal"


async def test_staff_chooses_style_in_club_bot(session, client, telegram):
    club, row = await club_with_bot(session, "Arena", TOKEN_A)
    session.add(ClubStaff(club_id=club.id, telegram_id=2001, role=StaffRole.OWNER))
    await session.flush()
    bot = BotClient(client, telegram, row)

    await bot.send(callback_update(BR_MENU, user_id=2001))
    assert BR_STYLES in {b.callback_data for r in bot.edited()[-1].reply_markup.inline_keyboard for b in r}
    await bot.send(callback_update(f"{BR_STYLE}minimal", user_id=2001))
    await session.refresh(club)
    assert business.style(club) == "minimal"


@pytest.mark.parametrize("kind", [BusinessType.BARBER, BusinessType.COFFEE])
async def test_style_is_fixed_for_barber_and_coffee(session, pbot, kind):
    club, _ = await club_with_bot(session, "Barber", TOKEN_A)
    club.business_type = kind
    await session.flush()

    await pbot.send(nav("brand", club.id))
    assert "Вид:" not in pbot.texts()[-1]
    await pbot.send(nav("brand_style", club.id, STYLES.index("tiles")))
    await session.refresh(club)
    assert business.style(club) == "minimal"
    assert "постоянный" in pbot.answers()[-1].text or "нельзя" in pbot.answers()[-1].text
    with pytest.raises(branding.BrandingError):
        branding.set_style(club, "tiles")
