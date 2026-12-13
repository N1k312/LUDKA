"""API для Mini App: /api/...

Каждый запрос несёт заголовки:
  Authorization: tma <initData>   — данные запуска Mini App от Telegram
  X-Bot-Id: <id бота>             — через какого бота открыт Mini App (из ?bot= в адресе)

Клуб определяется по боту, а подлинность initData проверяется токеном именно
этого бота и свежестью auth_date. Никакой club_id от клиента не принимается.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from aiogram import Bot
from aiogram.utils.web_app import WebAppUser, safe_parse_webapp_init_data
from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.notify import prize_message, send_prize_text
from app.bots.registry import registry
from app.config import get_settings
from app.crypto import decrypt
from app.db import get_session
from app.models import MAX_BIGINT, BotStatus, Club, ClubBot, GameType, Guest, PrizeCode, PrizeOption
from app.services.codes import code_status
from app.services.forget import forget_guest, privacy_sections
from app.services import branding, business, clubs, custom_branding, venue, visits
from app.services.guests import accept_consent, can_play, get_or_create_guest, is_registered, set_login
from app.services.prizes import image_url, rarity
from app.services.staff import ROLE_TITLES, can_customize_branding, role_in_club
from app.services.wheel import (
    CUPS_COUNT,
    GAME_TITLES,
    GAMES,
    SpinError,
    is_available,
    next_spin_at,
    play,
    prize_options,
    wheel_config,
)

router = APIRouter(prefix="/api", tags=["miniapp"])


def api_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


UNAUTHORIZED = ("unauthorized", "Откройте игру из бота клуба")


@dataclass
class MiniAppContext:
    club: Club
    bot: Bot
    user: WebAppUser
    guest: Guest | None


async def miniapp_context(
    db: Annotated[AsyncSession, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    x_bot_id: Annotated[int | None, Header()] = None,
) -> MiniAppContext:
    if (not authorization or not authorization.startswith("tma ")
            or x_bot_id is None or not 0 < x_bot_id <= MAX_BIGINT):
        raise api_error(401, *UNAUTHORIZED)

    club_bot = await db.get(ClubBot, x_bot_id)
    if club_bot is None or club_bot.status != BotStatus.ACTIVE:
        raise api_error(401, *UNAUTHORIZED)

    try:
        data = safe_parse_webapp_init_data(
            decrypt(club_bot.token_encrypted), authorization.removeprefix("tma ")
        )
    except ValueError:
        raise api_error(401, *UNAUTHORIZED) from None

    age = (datetime.now(UTC) - data.auth_date).total_seconds()
    if data.user is None or age > get_settings().init_data_max_age_seconds:
        raise api_error(401, "session_expired", "Сессия устарела — откройте игру из бота заново")

    club = await db.get(Club, club_bot.club_id)
    guest = await db.scalar(
        select(Guest).where(Guest.club_id == club.id, Guest.telegram_id == data.user.id)
    )
    return MiniAppContext(club=club, bot=registry.get(club_bot), user=data.user, guest=guest)


Context = Annotated[MiniAppContext, Depends(miniapp_context)]
Db = Annotated[AsyncSession, Depends(get_session)]


def option_json(o: PrizeOption, options: list[PrizeOption]) -> dict:
    """Приз для гостя: без веса и шанса, только цвет редкости."""
    return {"id": o.id, "title": o.title, "emoji": o.emoji, "is_empty": o.is_empty,
            "rarity": rarity(o, options), "image_url": image_url(o.club_id, o.image)}


async def games_json(db: AsyncSession, ctx: MiniAppContext, registered: bool, preview: bool) -> list[dict]:
    configs = await clubs.game_configs(db, ctx.club)
    has_prize = await clubs.has_code_prize(db, ctx.club)
    wait_until = await next_spin_at(db, ctx.guest, ctx.club) if registered else None  # один на все игры
    games = []
    for game in GAMES:
        config = configs[game]
        games.append({
            "type": game.value,
            "title": GAME_TITLES[game],
            # Пока в клубе нечего выиграть, игры гостю не показываем, даже включённые.
            "enabled": preview or (config.enabled and has_prize),
            "cooldown_seconds": ctx.club.cooldown_seconds,
            "next_play_at": wait_until,
        })
    return games


@router.get("/me")
async def me(ctx: Context, db: Db, x_preview: Annotated[str | None, Header()] = None) -> dict:
    # Предпросмотр черновика оформления — только тем, кто может его менять; остальным флаг не действует.
    role = await role_in_club(db, ctx.club, ctx.user.id)
    preview = x_preview == "1" and can_customize_branding(role)
    registered = ctx.guest is not None and can_play(ctx.club, ctx.guest)
    config = await wheel_config(db, ctx.club.id)
    wait_until = await next_spin_at(db, ctx.guest, ctx.club) if registered else None
    games = await games_json(db, ctx, registered, preview)
    visit = await visit_json(db, ctx, registered)
    await db.commit()  # game_configs мог дописать недостающие настройки
    return {
        "games": games,
        "club": {"name": ctx.club.name, "timezone": ctx.club.timezone, "words": business.words(ctx.club),
                 "style": business.style(ctx.club), "info": venue.public(ctx.club)},
        "guest": {
            "first_name": ctx.user.first_name,
            "registered": registered,
            # Шаги регистрации для экрана в Mini App (сам номер во фронтенд не отдаётся).
            "has_phone": ctx.guest is not None and ctx.guest.phone is not None,
            "has_consent": ctx.guest is not None and ctx.guest.consent_at is not None,
            # ПК-клуб: логин в системе клуба (свой — гостю можно показать). login_required — шаг регистрации.
            "login_required": business.club_login(ctx.club),
            "club_login": ctx.guest.club_login if ctx.guest else None,
        },
        "available": preview or await is_available(db, ctx.club),
        "wheel": {
            "enabled": config is not None and config.enabled,
            "cooldown_seconds": ctx.club.cooldown_seconds,
            "next_spin_at": wait_until,
        },
        "branding": {**branding.resolved(ctx.club), "custom": custom_branding.resolved(ctx.club, preview)},
        "preview": preview,
        "visit": visit,
        # Сотруднику — вкладка «Админ» (права всё равно проверяются в /api/admin/*).
        "staff": {"role": role.value, "title": ROLE_TITLES[role]} if role else None,
    }


async def visit_json(db: AsyncSession, ctx: MiniAppContext, registered: bool) -> dict | None:
    """Режим «после визита» (барбершоп): есть ли попытка и личный QR гостя. None — игра по таймеру."""
    if not business.after_visit(ctx.club):
        return None
    if not registered:
        return {"required": True, "has_credit": False, "expires_at": None, "qr": None}
    credit = await visits.active_credit(db, ctx.guest)
    return {"required": True, "has_credit": credit is not None,
            "expires_at": credit.expires_at if credit else None, "qr": visits.guest_token(ctx.guest)}


@router.post("/consent")
async def consent(ctx: Context, db: Db) -> dict:
    """Согласие с правилами из Mini App. Номер телефона по-прежнему приходит только боту
    собственным контактом гостя (requestContact) и проверяется там."""
    guest = ctx.guest or await get_or_create_guest(db, ctx.club, ctx.user)
    await accept_consent(db, guest)
    await db.commit()
    return {"registered": can_play(ctx.club, guest), "has_consent": True}


class LoginRequest(BaseModel):
    login: str = Field(max_length=64)


@router.post("/login")
async def club_login(body: LoginRequest, ctx: Context, db: Db) -> dict:
    """Логин гостя в системе клуба (ПК-клуб): шаг регистрации и смена в «Ещё»."""
    if not business.club_login(ctx.club):
        raise api_error(422, "login_not_used", "Логин здесь не нужен")
    if ctx.guest is None or not is_registered(ctx.guest):
        raise api_error(403, "registration_required", "Сначала поделитесь номером телефона")
    try:
        login = await set_login(db, ctx.guest, body.login)
    except ValueError as e:
        raise api_error(422, "bad_login", str(e)) from None
    await db.commit()
    return {"club_login": login, "registered": can_play(ctx.club, ctx.guest)}


async def visible_options(db: AsyncSession, club: Club) -> list[PrizeOption]:
    """Призы, которые можно выиграть. Приз с шансом 0 гостю не показываем: иначе он выглядел бы
    «очень редким», хотя выпасть не может."""
    return [o for o in await prize_options(db, club.id) if o.weight > 0]


async def prizes_of(db: AsyncSession, club: Club) -> list[dict]:
    options = await visible_options(db, club)
    return [option_json(o, options) for o in options]


@router.get("/wheel")
async def wheel(ctx: Context, db: Db) -> dict:
    return {"sectors": await prizes_of(db, ctx.club)}


@router.get("/games/{game}")
async def game_prizes(game: GameType, ctx: Context, db: Db) -> dict:
    return {"prizes": await prizes_of(db, ctx.club)}


class PlayRequest(BaseModel):
    choice: int | None = Field(default=None, ge=0, lt=CUPS_COUNT)


@router.post("/spin")
async def do_spin(ctx: Context, db: Db, background: BackgroundTasks):
    return await do_play(GameType.WHEEL, ctx, db, background)


@router.post("/play/{game}")
async def do_play(
    game: GameType, ctx: Context, db: Db, background: BackgroundTasks,
    body: Annotated[PlayRequest | None, Body()] = None,
):
    if ctx.guest is None:
        raise api_error(403, "registration_required", "Сначала зарегистрируйтесь в боте")
    try:
        result = await play(db, ctx.club, ctx.guest.id, game, body.choice if body else None)
    except SpinError as e:
        # До отказа ничего не записано; блокировка гостя снимется при закрытии сессии.
        status = {"cooldown": 429, "registration_required": 403, "bad_choice": 422}.get(e.code, 409)
        return JSONResponse(
            status_code=status,
            content={
                "detail": {
                    "code": e.code,
                    "message": e.message,
                    "next_spin_at": e.next_spin_at.isoformat() if e.next_spin_at else None,
                }
            },
        )
    await db.commit()

    if result.code is not None:
        # Сообщение с промокодом — после ответа: гость сразу видит выигрыш, а не ждёт Telegram.
        # Выигрыш уже в базе, промокод — в ответе и в «Мои призы»; сбой отправки ничего не отменяет.
        text = prize_message(ctx.club, result.option, result.code)
        background.add_task(send_prize_text, ctx.bot, ctx.user.id, ctx.club.id, text)

    options = await visible_options(db, ctx.club)
    prize = option_json(result.option, options)
    return {
        "prize": prize,
        "sector": prize,  # старое имя поля для колеса
        "layout": [option_json(o, options) for o in result.layout] if result.layout else None,
        "code": (
            {"code": result.code.code, "expires_at": result.code.expires_at}
            if result.code
            else None
        ),
        "next_spin_at": result.next_spin_at,
    }


@router.get("/prizes")
async def prizes(ctx: Context, db: Db) -> dict:
    if ctx.guest is None:
        return {"prizes": []}
    now = datetime.now(UTC)
    rows = await db.execute(
        select(PrizeCode, PrizeOption.emoji, PrizeOption.image)
        .join(
            PrizeOption,
            (PrizeOption.club_id == PrizeCode.club_id) & (PrizeOption.id == PrizeCode.prize_option_id),
        )
        .where(PrizeCode.club_id == ctx.club.id, PrizeCode.guest_id == ctx.guest.id)
        .order_by(PrizeCode.created_at.desc())
    )
    return {
        "prizes": [
            {
                "code": c.code,
                "title": c.title,
                "emoji": emoji,
                "image_url": image_url(c.club_id, image),
                "status": code_status(c, now),
                "created_at": c.created_at,
                "expires_at": c.expires_at,
                "redeemed_at": c.redeemed_at,
            }
            for c, emoji, image in rows
        ]
    }


@router.get("/rules")
async def rules(ctx: Context) -> dict:
    return {"club": ctx.club.name, "rules": ctx.club.rules_text, "words": business.words(ctx.club)}


@router.get("/privacy")
async def privacy(ctx: Context) -> dict:
    """«Мои данные»: тот же текст, что у /privacy в боте."""
    sections = privacy_sections(ctx.club, "Кнопка «Удалить мои данные» ниже или команда /forget в боте")
    return {"club": ctx.club.name, "sections": [{"title": t, "text": x} for t, x in sections]}


@router.post("/forget")
async def forget(ctx: Context, db: Db) -> dict:
    """Гость удаляет свои данные (отзыв согласия) — как /forget в боте. Подтверждение — в Mini App."""
    deleted = await forget_guest(db, ctx.club, ctx.user.id)
    await db.commit()
    return {"deleted": deleted}
