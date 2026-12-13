"""Пульт в Mini App: /api/platform/... — то же, что бот-пульт, но экранами.

Вход — routes/platform_auth.py (только владельцы платформы). Список заведений с «Требуют внимания»,
новое заведение, карточка, тип, бот, оплата, доступ, правила, QR для кассы, сброс данных.
Игры и призы, гости, сотрудники, оформление и «Сегодня» конкретного заведения — те же /api/admin/*
с заголовком X-Club-Id (routes/staff_api.py). Логика — те же сервисы, что у бота-пульта.
"""

import asyncio
import io
from contextlib import suppress
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
from typing import Annotated

import segno
from aiogram.exceptions import TelegramAPIError, TelegramUnauthorizedError
from aiogram.types import BufferedInputFile
from aiogram.utils.token import TokenValidationError
from aiogram.utils.web_app import WebAppUser
from fastapi import APIRouter, Depends, Header
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.registry import registry
from app.bots.notify import notify_club_owner
from app.bots.setup import BotSetupError, connect_bot
from app.db import get_session
from app.models import MAX_BIGINT, Club, ClubBot, ClubStatus, Guest, Payment, PrizeOption, Subscription
from app.platform_bot.handlers import (
    ACCESS_OFF_TEXT,
    ACCESS_ON_TEXT,
    EXTEND_DAYS,
    RULES_MAX_LENGTH,
    access_mark,
    human_seconds,
    problems,
    refresh_description,
    sub_line,
)
from app.routes.miniapp import api_error
from app.routes.platform_auth import platform_user
from app.platform_bot.setup import platform_bot
from app.services.legal import rules_template
from app.services import clubs, launch, poster, stats, subscription
from app.services.business import PROFILES, BusinessType, after_visit, business_type, profile_of, visit_words
from app.services.qr import start_link
from app.services.staff import Person
from app.services.wheel import GAME_TITLES, GAMES

router = APIRouter(prefix="/api/platform", tags=["platform"])

MARKS = {"🟢": "ok", "⏳": "soon", "⚠️": "unpaid", "⏸": "off"}
ALMATY = ZoneInfo("Asia/Almaty")  # месяц для сводки — по времени владельца платформы
MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
          "ноябрь", "декабрь"]


def owner(authorization: Annotated[str | None, Header()] = None) -> WebAppUser:
    return platform_user(authorization)


Owner = Annotated[WebAppUser, Depends(owner)]
Db = Annotated[AsyncSession, Depends(get_session)]


async def get_club(db: AsyncSession, club_id: int) -> Club:
    club = await db.get(Club, club_id) if 0 < club_id <= MAX_BIGINT else None
    if club is None:
        raise api_error(404, "club_not_found", "Заведение не найдено")
    return club


def plain(text: str) -> str:
    return text.removeprefix("⚠️ ")


def kinds() -> list[dict]:
    return [{"key": k.value, "title": p.title} for k, p in PROFILES.items()]


@router.get("/me")
async def me(user: Owner) -> dict:
    return {"name": user.first_name, "kinds": kinds(), "extend_days": EXTEND_DAYS}


# --- Список и новое заведение ------------------------------------------------------------------


@router.get("/clubs")
async def club_list(user: Owner, db: Db) -> dict:
    rows = (await db.execute(
        select(Club, ClubBot, Subscription)
        .outerjoin(ClubBot, ClubBot.club_id == Club.id)
        .outerjoin(Subscription, Subscription.club_id == Club.id)
        .order_by(Club.id)
    )).all()
    prize_counts = dict((await db.execute(
        select(PrizeOption.club_id, func.count()).where(PrizeOption.active.is_(True)).group_by(PrizeOption.club_id)
    )).all())
    items = []
    for club, club_bot, sub in rows:
        found = problems(club, club_bot, sub, prize_counts.get(club.id, 0))
        items.append({
            "id": club.id, "name": club.name, "kind": profile_of(club).title,
            "bot": club_bot.username if club_bot else None,
            "mark": MARKS[access_mark(club, sub)], "problems": found,
        })
    items.sort(key=lambda c: (not c["problems"], c["id"]))  # сверху — требуют внимания
    return {"items": items, "attention": sum(1 for c in items if c["problems"]),
            "summary": await money_summary(db, [m for _, _, m in ((c, b, access_mark(c, s)) for c, b, s in rows)])}


async def money_summary(db: AsyncSession, marks: list[str]) -> dict:
    """Сводка на главной пульта: сколько заведений оплачено и сколько денег пришло в этом месяце (по Алматы)."""
    now = datetime.now(ALMATY)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = await db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.paid_at >= month_start))
    return {
        "paid": sum(1 for m in marks if m in ("🟢", "⏳")),
        "unpaid": sum(1 for m in marks if m == "⚠️"),
        "off": sum(1 for m in marks if m == "⏸"),
        "month": MONTHS[now.month - 1],
        "month_total": format(Decimal(total).normalize(), "f"),
    }


class NewClub(BaseModel):
    name: str = Field(max_length=200)
    kind: BusinessType


@router.post("/clubs")
async def create(body: NewClub, user: Owner, db: Db) -> dict:
    try:
        name = clubs.clean_name(body.name)
    except ValueError as e:
        raise api_error(422, "bad_name", str(e)) from None
    club = await clubs.create_club(db, name, kind=body.kind, starter_prizes=True)
    await db.commit()
    return await card(db, club)


# --- Карточка ----------------------------------------------------------------------------------


async def card(db: AsyncSession, club: Club) -> dict:
    s = await clubs.club_summary(db, club)
    sub, club_bot, prizes = s["subscription"], s["bot"], s["prizes"]
    configs = await clubs.game_configs(db, club)
    period = await stats.period(db, club)
    disabled = club.status != ClubStatus.ACTIVE
    warnings = []
    if disabled:
        warnings.append("Доступ отключён: гости не могут играть. Данные и бот сохранены.")
    if not sum(p.weight for p in prizes):
        warnings.append("Нет призов — игры не работают")
    # Бот, суперадмин, пустой приз — шаги «Готово к запуску», не предупреждения.
    steps = await launch.steps(db, club, s)
    return {
        "id": club.id, "name": club.name, "kind": business_type(club.business_type).value,
        "kind_title": profile_of(club).title, "after_visit": after_visit(club), "timezone": club.timezone,
        "bot": club_bot.username if club_bot else None,
        "link": start_link(club_bot.username) if club_bot else None,
        "subscription": plain(sub_line(sub, club)), "mark": MARKS[access_mark(club, sub)],
        "disabled": disabled,
        "can_delete": disabled,  # удалить целиком можно только отключённое заведение
        "games": [GAME_TITLES[g] for g in GAMES if configs[g].enabled],
        "prizes": len(prizes),
        "limit": f"после {visit_words(club).gen}" if after_visit(club) else f"раз в {human_seconds(club.cooldown_seconds)}",
        "period": {"plays": period.plays, "redeemed": period.redeemed, "visits": period.visits,
                   "visits_label": visit_words(club).many},
        "owner": Person(s["owner"].telegram_id, s["owner"].first_name, s["owner"].username).title() if s["owner"] else None,
        "admins": len(s["admins"]),
        "rules": club.rules_text,
        "rules_max": RULES_MAX_LENGTH,
        "rules_template": rules_template(club),
        "info": bool(club.info),
        "warnings": warnings,
        # Пока не всё сделано — список шагов, потом null (блок в карточке пропадает).
        "launch": None if all(x.done for x in steps) else [
            {"key": x.key, "title": x.title, "done": x.done, "hint": x.hint, "section": x.section} for x in steps],
    }


@router.get("/clubs/{club_id}")
async def club_card(club_id: int, user: Owner, db: Db) -> dict:
    data = await card(db, await get_club(db, club_id))
    await db.commit()  # могли дописаться настройки игр
    return data


class KindRequest(BaseModel):
    kind: BusinessType


@router.post("/clubs/{club_id}/kind")
async def set_kind(club_id: int, body: KindRequest, user: Owner, db: Db) -> dict:
    club = await get_club(db, club_id)
    if await clubs.set_business_type(db, club, body.kind):
        await db.commit()  # тип сохранён, даже если Telegram не примет описание бота
        await refresh_description(db, club)
    return await card(db, club)


class NameRequest(BaseModel):
    name: str = Field(max_length=200)


@router.put("/clubs/{club_id}/name")
async def rename(club_id: int, body: NameRequest, user: Owner, db: Db) -> dict:
    """Новое название заведения; описание бота в Telegram обновляется (имя бота — в @BotFather)."""
    club = await get_club(db, club_id)
    try:
        changed = await clubs.rename_club(db, club, body.name)
    except ValueError as e:
        raise api_error(422, "bad_name", str(e)) from None
    if changed:
        await db.commit()  # название сохранено, даже если Telegram не примет описание
        await refresh_description(db, club)
    return await card(db, club)


class TokenRequest(BaseModel):
    token: str = Field(max_length=100)


@router.post("/clubs/{club_id}/bot")
async def set_bot(club_id: int, body: TokenRequest, user: Owner, db: Db) -> dict:
    """Подключить бота заведения или обновить токен того же бота. Токен — только зашифрованным в базе."""
    club = await get_club(db, club_id)
    try:
        await connect_bot(db, club, body.token.strip())
    except TokenValidationError:
        raise api_error(422, "bad_token", "Это не похоже на токен бота. Скопируйте токен из @BotFather целиком") from None
    except TelegramUnauthorizedError:
        raise api_error(422, "bad_token", "Telegram отклонил токен. Проверьте его в @BotFather") from None
    except BotSetupError as e:
        raise api_error(422, "bot_setup", str(e)) from None
    await db.commit()
    return await card(db, club)


# --- Оплата и доступ ---------------------------------------------------------------------------


@router.get("/clubs/{club_id}/billing")
async def billing(club_id: int, user: Owner, db: Db) -> dict:
    club = await get_club(db, club_id)
    sub = await db.get(Subscription, club.id)
    payments = list(await db.scalars(
        select(Payment).where(Payment.club_id == club.id).order_by(Payment.paid_at.desc()).limit(10)))
    last = await subscription.last_payment(db, club.id)
    return {
        "subscription": plain(sub_line(sub, club)),
        "extend_days": EXTEND_DAYS,
        # «Как в прошлый раз» — тот же срок и сумма одной кнопкой
        "repeat": {"days": last.days, "amount": format(last.amount.normalize(), "f")} if last else None,
        "payments": [{"paid_at": p.paid_at, "amount": format(p.amount.normalize(), "f"), "currency": p.currency,
                      "comment": p.comment} for p in payments],
        # Последнее продление можно отменить 7 дней (нажали не тот срок)
        "undo": {"at": sub.undo_at, "payment": sub.undo_payment_id is not None}
        if subscription.can_undo(sub) else None,
    }


@router.post("/clubs/{club_id}/undo-extend")
async def undo_extend(club_id: int, user: Owner, db: Db) -> dict:
    club = await get_club(db, club_id)
    sub = await db.get(Subscription, club.id)
    if sub is None or not await subscription.undo_extend(db, sub):
        raise api_error(409, "nothing_to_undo", "Отменять нечего: продлений за последние 7 дней нет")
    await db.commit()
    return await billing(club_id, user, db)


class ExtendRequest(BaseModel):
    days: int
    amount: str | None = Field(default=None, max_length=20)


@router.post("/clubs/{club_id}/extend")
async def extend(club_id: int, body: ExtendRequest, user: Owner, db: Db) -> dict:
    club = await get_club(db, club_id)
    last = await subscription.last_payment(db, club.id)
    if body.days not in EXTEND_DAYS and not (last and last.days == body.days):  # или «как в прошлый раз»
        raise api_error(422, "bad_days", "Такого срока нет")
    amount = None
    if body.amount and body.amount.strip() not in ("", "-"):
        try:
            amount = subscription.parse_amount(body.amount)
        except ValueError as e:
            raise api_error(422, "bad_amount", str(e)) from None
    sub = await db.get(Subscription, club.id)
    if sub is None:
        sub = subscription.new_trial(club.id)
        db.add(sub)
        await db.flush()
    await subscription.extend(db, sub, body.days, amount, "через пульт в Mini App" if amount else None)
    await db.commit()
    return await billing(club_id, user, db)


class AccessRequest(BaseModel):
    enabled: bool


@router.post("/clubs/{club_id}/access")
async def access(club_id: int, body: AccessRequest, user: Owner, db: Db) -> dict:
    club = await get_club(db, club_id)
    changed = await clubs.set_access(db, club, body.enabled)
    await db.commit()  # сначала база, потом Telegram
    if changed:
        await notify_club_owner(db, club, ACCESS_ON_TEXT if body.enabled else ACCESS_OFF_TEXT)
    return await card(db, club)


# --- Правила и QR ------------------------------------------------------------------------------


class RulesRequest(BaseModel):
    text: str = Field(max_length=RULES_MAX_LENGTH + 500)


@router.put("/clubs/{club_id}/rules")
async def rules(club_id: int, body: RulesRequest, user: Owner, db: Db) -> dict:
    club = await get_club(db, club_id)
    text = body.text.strip()
    if not text or len(text) > RULES_MAX_LENGTH:
        raise api_error(422, "bad_rules", f"Правила — от 1 до {RULES_MAX_LENGTH} символов, сейчас {len(text)}")
    club.rules_text = text
    await db.commit()
    return await card(db, club)


async def poster_file(db: AsyncSession, club: Club) -> tuple[bytes, str]:
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    if club_bot is None:
        raise api_error(422, "no_bot", "Сначала подключите бота заведения")
    pdf = await asyncio.to_thread(poster.render, club, start_link(club_bot.username))  # не держим сервер
    return pdf, f"poster-{club_bot.username}.pdf"


@router.get("/clubs/{club_id}/poster")
async def poster_pdf(club_id: int, user: Owner, db: Db) -> Response:
    """Постер A4 для ресепшена: QR, как играть, на русском и казахском."""
    pdf, name = await poster_file(db, await get_club(db, club_id))
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


@router.post("/clubs/{club_id}/poster/send")
async def poster_send(club_id: int, user: Owner, db: Db) -> dict:
    """Постер файлом в бот-пульт: из Mini App скачать файл получается не везде, а из чата — всегда."""
    club = await get_club(db, club_id)
    pdf, name = await poster_file(db, club)
    bot = platform_bot()
    if bot is None:
        raise api_error(422, "no_platform_bot", "Бот платформы не настроен")
    try:
        await bot.send_document(user.id, BufferedInputFile(pdf, filename=name),
                                caption=f"Постер для печати · {club.name}. A4, на русском и казахском.")
    except TelegramAPIError:
        raise api_error(502, "telegram", "Telegram не принял файл — попробуйте ещё раз") from None
    return {"sent": True}


@router.get("/clubs/{club_id}/qr")
async def qr(club_id: int, user: Owner, db: Db) -> Response:
    """QR для кассы — PNG в высоком качестве для печати."""
    club = await get_club(db, club_id)
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    if club_bot is None:
        raise api_error(422, "no_bot", "Сначала подключите бота заведения")
    buffer = io.BytesIO()
    segno.make(start_link(club_bot.username), error="m").save(buffer, kind="png", scale=20, border=4)
    return Response(buffer.getvalue(), media_type="image/png",
                    headers={"Content-Disposition": f'inline; filename="qr-{club_bot.username}.png"'})


# --- Сброс данных ------------------------------------------------------------------------------


@router.get("/clubs/{club_id}/data")
async def data(club_id: int, user: Owner, db: Db) -> dict:
    club = await get_club(db, club_id)
    return {**await clubs.game_data_counts(db, club), "waiting": await clubs.waiting_guests(db, club),
            "after_visit": after_visit(club), "limit": human_seconds(club.cooldown_seconds)}


@router.post("/clubs/{club_id}/reset-waits")
async def reset_waits(club_id: int, user: Owner, db: Db) -> dict:
    club = await get_club(db, club_id)
    waiting = await clubs.reset_cooldowns(db, club)
    await db.commit()
    return {"reset": waiting}


@router.post("/clubs/{club_id}/guests/{guest_id}/reset-registration")
async def reset_registration(club_id: int, guest_id: int, user: Owner, db: Db) -> dict:
    """Снимает номер и согласие гостя (игры и промокоды остаются) — удобно для проверки регистрации."""
    club = await get_club(db, club_id)
    guest = await db.scalar(select(Guest).where(Guest.club_id == club.id, Guest.id == guest_id)) \
        if 0 < guest_id <= MAX_BIGINT else None
    if guest is None:
        raise api_error(404, "guest_not_found", "Гость не найден")
    await clubs.reset_guest_registration(db, club, guest.telegram_id)
    await db.commit()
    return {"reset": True}


class WipeRequest(BaseModel):
    confirm: str = Field(max_length=200)


@router.post("/clubs/{club_id}/wipe")
async def wipe(club_id: int, body: WipeRequest, user: Owner, db: Db) -> dict:
    """Удаляет гостей, игры, промокоды и журнал ЭТОГО заведения — только если прислано его название."""
    club = await get_club(db, club_id)
    if body.confirm.strip().casefold() != club.name.strip().casefold():
        raise api_error(422, "confirm_mismatch", "Название не совпало — ничего не удалено")
    counts = await clubs.wipe_game_data(db, club)
    await db.commit()
    return counts


@router.delete("/clubs/{club_id}")
async def delete_club(club_id: int, body: WipeRequest, user: Owner, db: Db) -> dict:
    """Удаляет заведение целиком — только отключённое и только если прислано его название."""
    club = await get_club(db, club_id)
    if club.status == ClubStatus.ACTIVE:
        raise api_error(409, "club_active", "Сначала отключите доступ заведению")
    if body.confirm.strip().casefold() != club.name.strip().casefold():
        raise api_error(422, "confirm_mismatch", "Название не совпало — ничего не удалено")
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    bot = registry.get(club_bot) if club_bot else None
    name = club.name
    await clubs.delete_club(db, club)
    await db.commit()  # сначала база: сбой Telegram удаление не отменяет
    if club_bot is not None:
        with suppress(TelegramAPIError):
            await bot.delete_webhook()  # бот больше не будет присылать сюда сообщения
        registry.forget(club_bot.bot_id)
    return {"deleted": name}
