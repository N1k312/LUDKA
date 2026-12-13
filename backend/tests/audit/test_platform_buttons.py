"""Пульт: обход всех кнопок. Начинаем с меню и нажимаем каждую кнопку, до которой можно дойти.

Ни одна кнопка не должна падать, молчать или открывать пустой экран — у всех трёх типов заведений.
"""

from collections import deque
from datetime import UTC, datetime, timedelta

import pytest
from aiogram import methods
from aiogram.types import InlineKeyboardMarkup

from app.models import BusinessType, Guest, Subscription
from app.platform_bot.handlers import Nav
from app.services import clubs, subscription
from tests.audit.conftest import BOT_A, TOKEN_A, TOKEN_B, api, club_with_bot, nav, say

# Кнопки, которые меняют данные необратимо или уводят из заведения: их нажатие проверяют свои тесты.
SKIP = {"access_off_yes", "wait_reset_yes", "brand_reset_yes", "sub_repeat_yes"}


def buttons(calls) -> list[str]:
    found = []
    for c in calls:
        markup = getattr(c, "reply_markup", None)
        if isinstance(markup, InlineKeyboardMarkup):
            found += [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]
    return found


@pytest.mark.parametrize("kind", list(BusinessType))
async def test_every_platform_button_answers(session, pbot, telegram, kind):
    club = await clubs.create_club(session, "Проверка", kind=kind, starter_prizes=True)
    await session.flush()

    await pbot.send(say("/start"))
    queue = deque(buttons(telegram.calls) + [Nav(action="club", club_id=club.id).pack()])
    seen: set[str] = set()
    silent, crashed = [], []
    while queue:
        data = queue.popleft()
        if data in seen:
            continue
        seen.add(data)
        nv = Nav.unpack(data)
        if nv.action in SKIP:
            continue
        await pbot.send(say("/cancel"))  # каждое нажатие — с чистого состояния
        status = await pbot.send(nav(nv.action, nv.club_id, nv.arg))
        if status != 200:
            crashed.append((data, status))
            continue
        shown = [t for t in pbot.texts() if t and t.strip()]
        answered = telegram.of(methods.AnswerCallbackQuery)
        files = telegram.of(methods.SendDocument) + telegram.of(methods.SendPhoto)
        if not (shown or files or any(a.text for a in answered)):
            silent.append(data)
        queue.extend(buttons(telegram.calls))

    assert not crashed, crashed
    assert not silent, silent
    # Обход дошёл до всех разделов карточки, включая оформление.
    reached = {Nav.unpack(d).action for d in seen}
    for action in ("bot", "prizes", "games", "brand", "brand_image",
                   "brand_prefix", "brand_reset", "sub", "rules", "qr", "kind", "data", "super"):
        assert action in reached, action
    # Палитра — только там, где она что-то меняет: в «Минимализме» цвета постоянные.
    assert ("brand_palettes" in reached) == (kind == BusinessType.COMPUTER_CLUB)


# --- Простой пульт: главный экран, карточка, «⚙️ Ещё» ---------------------------------------


def labels(telegram) -> list[str]:
    markup = [c.reply_markup for c in telegram.calls if isinstance(getattr(c, "reply_markup", None),
                                                                   InlineKeyboardMarkup)][-1]
    return [b.text for row in markup.inline_keyboard for b in row]


async def test_home_lists_clubs_and_what_needs_attention(session, pbot, telegram):
    ok, _ = await club_with_bot(session, "Порядок", TOKEN_A)
    await subscription.extend(session, await session.get(Subscription, ok.id), 30)
    debtor, _ = await club_with_bot(session, "Должник", TOKEN_B)
    (await session.get(Subscription, debtor.id)).trial_ends_at = datetime.now(UTC) - timedelta(days=5)
    no_bot = await clubs.create_club(session, "Без бота")
    await session.flush()

    for action in ("menu", "clubs", "billing"):  # «🏢 Заведения» и «💳 К оплате» в старых сообщениях — сюда же
        await pbot.send(nav(action))
        text = pbot.texts()[-1]
        assert "Заведения · 3" in text and "Требуют внимания" in text
        assert "Должник — не оплачено" in text and "уже 5 дней" in text
        assert "Без бота — бот не подключён; нет призов" in text and "Порядок —" not in text
        buttons = labels(telegram)
        assert buttons[0] == "📱 Открыть пульт в приложении"
        assert buttons[1:3] == ["⚠️ 🎮 Должник", "⚠️ 🎮 Без бота"]  # проблемные — первыми
        assert "🟢 🎮 Порядок" in buttons and buttons[-1] == "➕ Новое заведение"
    assert no_bot.id


async def test_home_says_all_is_well(session, pbot):
    club, _ = await club_with_bot(session, "Arena", TOKEN_A)
    await subscription.extend(session, await session.get(Subscription, club.id), 30)
    await session.flush()
    await pbot.send(nav("menu"))
    assert "Всё в порядке" in pbot.texts()[-1]


async def test_start_opens_app_and_hides_chat_pult(session, pbot, telegram):
    """По /start — пульт в приложении; кнопки чата спрятаны за «Запасной пульт в чате», он работает."""
    await club_with_bot(session, "Arena", TOKEN_A)
    await pbot.send(say("/start"))
    assert "Пульт — в приложении" in pbot.texts()[-1]
    assert labels(telegram) == ["📱 Открыть пульт", "Запасной пульт в чате"]
    await pbot.send(nav("menu"))
    assert "Заведения · 1" in pbot.texts()[-1]


async def test_card_has_four_buttons_and_more(session, pbot, telegram):
    club, _ = await club_with_bot(session, "Arena", TOKEN_A)
    await pbot.send(nav("club", club.id))
    assert labels(telegram) == ["🎮 Игры и призы", "💳 Оплата", "🔲 QR для кассы", "⚙️ Ещё", "⬅️ Заведения"]

    await pbot.send(nav("more", club.id))
    assert labels(telegram) == ["🤖 Бот", "👑 Суперадмин", "📜 Правила", "🎨 Оформление", "🏷 Тип заведения",
                                "⏸ Отключить доступ", "🧹 Сброс данных", "⬅️ К заведению"]


async def test_card_shows_month_numbers(session, pbot, telegram, client):
    club, row = await club_with_bot(session, "Arena", TOKEN_A)
    session.add(Guest(club_id=club.id, telegram_id=555, phone="+77010000000", consent_at=datetime.now(UTC), club_login="player"))
    await session.flush()
    assert (await client.post("/api/play/wheel", headers=api(TOKEN_A, BOT_A, 555))).status_code == 200

    await pbot.send(nav("club", club.id))
    assert "За 30 дней: игр 1 · призов выдано 0" in pbot.texts()[-1]

    club.business_type = BusinessType.BARBER
    await session.flush()
    await pbot.send(nav("club", club.id))
    assert "За 30 дней: визитов 0 · игр 1" in pbot.texts()[-1]


async def test_disabled_club_can_be_restored_from_card(session, pbot, telegram):
    club, _ = await club_with_bot(session, "Arena", TOKEN_A)
    await pbot.send(nav("access_off_yes", club.id))
    assert "▶️ Вернуть доступ" in labels(telegram)
