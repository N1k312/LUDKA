"""Напоминания об оплате и «Как в прошлый раз».

Суперадмину заведения — через бот заведения: за 3 дня до конца срока, когда срок прошёл и через неделю
неоплаты; каждое — один раз на срок, пропущенные этапы не догоняются. Владельцу в пульт — только два
последних. Продление начинает напоминания заново, отключённым заведениям не пишем.
"""

from datetime import timedelta

from aiogram import methods
from sqlalchemy import select

from app.bots.notify import send_payment_reminders
from app.models import ClubStaff, ClubStatus, Payment, StaffRole, Subscription
from app.services import subscription
from tests.audit.conftest import OWNER, TOKEN_A, club_with_bot, nav
from tests.audit.test_platform_app import p  # заголовки пульта в Mini App

SUPER = 5003
DAY = timedelta(days=1)


async def setup_club(session, name="Arena"):
    club, _ = await club_with_bot(session, name, TOKEN_A)
    session.add(ClubStaff(club_id=club.id, telegram_id=SUPER, role=StaffRole.OWNER, first_name="Супер"))
    await session.flush()
    return club, await session.get(Subscription, club.id)


def sent_to(telegram, chat_id):
    return [m.text for m in telegram.of(methods.SendMessage) if m.chat_id == chat_id]


async def test_stages_once_each(session, telegram, platform_on):
    club, sub = await setup_club(session)
    until = subscription.paid_until(sub)

    telegram.calls.clear()
    assert await send_payment_reminders(session, until - 10 * DAY) == 0  # рано

    assert await send_payment_reminders(session, until - 2 * DAY) == 1
    [soon] = sent_to(telegram, SUPER)
    assert "пробный период заканчивается" in soon and not sent_to(telegram, OWNER)
    assert await send_payment_reminders(session, until - DAY) == 0  # второй раз не пишем

    telegram.calls.clear()
    assert await send_payment_reminders(session, until + timedelta(hours=1)) == 1
    assert "закончился" in sent_to(telegram, SUPER)[0]
    assert "срок оплаты закончился" in sent_to(telegram, OWNER)[0]

    telegram.calls.clear()
    assert await send_payment_reminders(session, until + 8 * DAY) == 1
    assert "не оплачен 8 дн." in sent_to(telegram, SUPER)[0]
    assert "не оплачено 8 дн." in sent_to(telegram, OWNER)[0]
    assert await send_payment_reminders(session, until + 30 * DAY) == 0  # дальше — тишина


async def test_skipped_stages_send_only_latest(session, telegram, platform_on):
    """Сервер был выключен: при включении — одно напоминание о текущем этапе, не три подряд."""
    _, sub = await setup_club(session)
    telegram.calls.clear()
    assert await send_payment_reminders(session, subscription.paid_until(sub) + 9 * DAY) == 1
    assert len(sent_to(telegram, SUPER)) == 1


async def test_extend_restarts_reminders(session, telegram, platform_on):
    _, sub = await setup_club(session)
    until = subscription.paid_until(sub)
    await send_payment_reminders(session, until + DAY)
    await subscription.extend(session, sub, 30, now=until + DAY)
    new_until = subscription.paid_until(sub)

    telegram.calls.clear()
    assert await send_payment_reminders(session, new_until - 5 * DAY) == 0
    assert await send_payment_reminders(session, new_until - 2 * DAY) == 1
    assert "оплаченный период заканчивается" in sent_to(telegram, SUPER)[0]


async def test_disabled_club_not_reminded(session, telegram, platform_on):
    club, sub = await setup_club(session)
    club.status = ClubStatus.DISABLED
    await session.flush()
    telegram.calls.clear()
    assert await send_payment_reminders(session, subscription.paid_until(sub) + 2 * DAY) == 0
    assert not telegram.of(methods.SendMessage)


async def test_no_superadmin_still_marks_and_tells_owner(session, telegram, platform_on):
    club, _ = await club_with_bot(session, "Без суперадмина", TOKEN_A)
    sub = await session.get(Subscription, club.id)
    telegram.calls.clear()
    assert await send_payment_reminders(session, subscription.paid_until(sub) + DAY) == 1
    assert sent_to(telegram, OWNER) and not sent_to(telegram, SUPER)


async def test_repeat_last_payment_in_app(session, telegram, client, platform_on):
    club, _ = await setup_club(session)
    assert (await client.get(f"/api/platform/clubs/{club.id}/billing", headers=p())).json()["repeat"] is None
    await client.post(f"/api/platform/clubs/{club.id}/extend", headers=p(), json={"days": 90, "amount": "50 000"})
    billing = (await client.get(f"/api/platform/clubs/{club.id}/billing", headers=p())).json()
    assert billing["repeat"] == {"days": 90, "amount": "50000"}
    r = await client.post(f"/api/platform/clubs/{club.id}/extend", headers=p(),
                          json={"days": 90, "amount": billing["repeat"]["amount"]})
    assert r.status_code == 200
    days = list(await session.scalars(select(Payment.days).where(Payment.club_id == club.id)))
    assert days == [90, 90]


async def test_repeat_last_payment_in_chat(session, telegram, pbot):
    club, sub = await setup_club(session)
    await subscription.extend(session, sub, 30, subscription.parse_amount("20000"))
    before = subscription.paid_until(sub)
    await pbot.send(nav("sub", club.id))
    markup = telegram.of((methods.EditMessageText, methods.SendMessage))[-1].reply_markup
    assert markup.inline_keyboard[0][0].text == "🔁 Как в прошлый раз: 30 дн. · 20 000 ₸"
    await pbot.send(nav("sub_repeat", club.id))
    assert "на 30 дн." in pbot.texts()[-1]
    await pbot.send(nav("sub_repeat_yes", club.id))
    assert "продлена" in pbot.texts()[-1]
    await session.refresh(sub)
    assert subscription.paid_until(sub) == before + timedelta(days=30)
    assert len(list(await session.scalars(select(Payment).where(Payment.club_id == club.id)))) == 2


async def test_stranger_cannot_repeat_payment(session, telegram, pbot):
    club, sub = await setup_club(session)
    await subscription.extend(session, sub, 30, subscription.parse_amount("20000"))
    before = subscription.paid_until(sub)
    await pbot.send(nav("sub_repeat_yes", club.id, user_id=4242))
    await session.refresh(sub)
    assert subscription.paid_until(sub) == before
