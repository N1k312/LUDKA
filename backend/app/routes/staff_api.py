"""Админ-панель в Mini App: /api/admin/... — касса (проверка и погашение промокода, визит гостя), «Сегодня»,
гости, игры и призы, сотрудники (приглашение ссылкой), оформление.

Тот же вход, что у гостя (initData + X-Bot-Id → заведение по боту), плюс роль в этом заведении:
не сотрудник — 403. Логика — те же сервисы, что у админ-панели в боте (bots/admin.py), поэтому
журнал проверок, ограничение перебора и атомарное погашение действуют одинаково.
"""

from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.admin import VISIT_CODES_SHOWN, notify_guest_credit, notify_guest_redeemed
from app.bots.prize_editor import CLUB_COOLDOWNS, notify_platform
from app.bots.setup import reset_commands
from app.bots.registry import registry
from app.db import get_session
from app.models import MAX_BIGINT, BotStatus, Club, ClubBot, GameType, Guest, PrizeOption, RedemptionResult, StaffRole
from app.routes.miniapp import MiniAppContext, api_error, miniapp_context
from app.routes.platform_auth import platform_user
from app.services import branding, clubs, custom_branding, guest_list, images, invites, stats, venue, visits
from app.services import prizes as prize_service
from app.services.branding import BrandingError
from app.services.business import STYLE_TITLES, after_visit, profile_of, visit_words
from app.services.business import style as business_style
from app.services.redemption import FAILED_WINDOW, Outcome, check_code, redeem_code
from app.services.staff import (
    Person,
    Role,
    StaffError,
    can_assign_superadmin,
    can_customize_branding,
    can_edit_branding,
    can_edit_prizes,
    can_manage_admins,
    display_name,
    list_staff,
    remove_staff,
    role_in_club,
)
from app.services.wheel import GAME_TITLES, GAMES

router = APIRouter(prefix="/api/admin", tags=["admin"])


@dataclass
class StaffContext(MiniAppContext):
    role: Role = Role.ADMIN


async def staff_context(
    db: Annotated[AsyncSession, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    x_bot_id: Annotated[int | None, Header()] = None,
    x_platform: Annotated[str | None, Header()] = None,
    x_club_id: Annotated[int | None, Header()] = None,
) -> StaffContext:
    if x_platform == "1":  # пульт в Mini App: владелец платформы выбирает заведение сам
        user = platform_user(authorization)
        club = await db.get(Club, x_club_id) if x_club_id and 0 < x_club_id <= MAX_BIGINT else None
        if club is None:
            raise api_error(404, "club_not_found", "Заведение не найдено")
        club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
        bot = registry.get(club_bot) if club_bot and club_bot.status == BotStatus.ACTIVE else None
        return StaffContext(club=club, bot=bot, user=user, guest=None, role=Role.PLATFORM_OWNER)
    ctx = await miniapp_context(db, authorization, x_bot_id)
    role = await role_in_club(db, ctx.club, ctx.user.id)
    if role is None:
        raise api_error(403, "forbidden", "Это раздел для сотрудников")
    return StaffContext(**vars(ctx), role=role)


Staff = Annotated[StaffContext, Depends(staff_context)]
Db = Annotated[AsyncSession, Depends(get_session)]


class CodeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class ScanRequest(BaseModel):
    text: str = Field(min_length=1, max_length=128)


def row_json(club: Club, row: guest_list.GuestRow) -> dict:
    icon, label = guest_list.status(row.guest, club)
    return {**guest_json(row.guest), "registered": icon == "✅", "status": label,
            "plays": row.spins, "last_play": row.last_play, "active_codes": row.active_codes}


def card_json(club: Club, card: guest_list.GuestCard) -> dict:
    return {
        **row_json(club, card.row),
        "since": card.row.guest.created_at,
        "redeemed": card.redeemed,
        "expired": card.expired,
        "games_on": card.games_on,
        "next_play": card.next_play,
        "recent": [{"code": c.code, "title": c.title, "status": status.value, "created_at": c.created_at}
                   for c, status in card.recent_codes],
    }


def guest_json(guest: Guest) -> dict:
    """Гость для сотрудника: имя и последние 4 цифры номера, не больше."""
    return {"id": guest.id, "name": guest.first_name or (f"@{guest.username}" if guest.username else "Гость"),
            "username": guest.username, "phone": guest_list.masked_phone(guest), "club_login": guest.club_login}


async def outcome_json(db: AsyncSession, club: Club, outcome: Outcome, admin_id: int) -> dict:
    data: dict = {"kind": "code", "result": outcome.result.value, "code": outcome.code,
                  "prize": None, "guest": None, "redeemed_by": None}
    if outcome.result == RedemptionResult.RATE_LIMITED:
        data["message"] = f"Слишком много неудачных проверок. Подождите до {int(FAILED_WINDOW.total_seconds() // 60)} минут."
    if outcome.prize is None:
        return data
    prize = outcome.prize
    data["prize"] = {"title": prize.title, "created_at": prize.created_at, "expires_at": prize.expires_at,
                     "redeemed_at": prize.redeemed_at}
    data["guest"] = guest_json(outcome.guest)
    if outcome.result == RedemptionResult.ALREADY_REDEEMED:
        data["redeemed_by"] = ("вами" if prize.redeemed_by == admin_id
                               else await display_name(db, club, prize.redeemed_by))
    return data


async def guest_view(db: AsyncSession, club: Club, guest: Guest) -> dict:
    """Карточка гостя (по QR барбершопа или из списка): попытка за визит, призы к погашению, сводка."""
    credit = await visits.active_credit(db, guest)
    codes = await visits.active_codes(db, guest)
    card = await guest_list.card(db, club, guest.id)
    return {
        "card": card_json(club, card) if card else None,
        "kind": "guest",
        "guest": guest_json(guest),
        "after_visit": after_visit(club), "visit_words": visit_labels(club),
        "credit": {"expires_at": credit.expires_at} if credit else None,
        "codes": [{"code": c.code, "title": c.title, "expires_at": c.expires_at} for c in codes[:VISIT_CODES_SHOWN]],
        "more_codes": max(0, len(codes) - VISIT_CODES_SHOWN),
    }


async def club_guest(db: AsyncSession, club: Club, guest_id: int) -> Guest:
    guest = await visits.find_guest(db, club, guest_id) if 0 < guest_id <= MAX_BIGINT else None
    if guest is None:  # чужое заведение и несуществующий гость — одинаково
        raise api_error(404, "guest_not_found", "Гость не найден")
    return guest


@router.get("/me")
async def admin_me(ctx: Staff) -> dict:
    return {"role": ctx.role.value, "after_visit": after_visit(ctx.club), "can": permissions(ctx)}


def permissions(ctx: StaffContext) -> dict:
    """Какие разделы видит сотрудник. Те же правила, что у кнопок /admin в боте."""
    return {
        "prizes": can_edit_prizes(ctx.role),
        "staff": can_manage_admins(ctx.role),
        "branding": can_edit_branding(ctx.role, ctx.club),
        "customize": can_customize_branding(ctx.role),
        "info": can_customize_branding(ctx.role),  # карточка заведения — суперадмин и владелец
    }


def visit_labels(club: Club) -> dict:
    """Слова для экранов сотрудника: «визит» в барбершопе, «покупка» в кофейне."""
    v = visit_words(club)
    return {"acc": v.acc, "gen": v.gen, "many": v.many, "marked": v.marked}


def require(allowed: bool, message: str) -> None:
    if not allowed:
        raise api_error(403, "forbidden", message)


@router.post("/scan")
async def scan(body: ScanRequest, ctx: Staff, db: Db) -> dict:
    """Отсканированный QR или введённый код: промокод → проверка, QR гостя → экран гостя."""
    text = body.text.strip()
    if visits.is_token(text):
        if not after_visit(ctx.club):
            raise api_error(422, "not_after_visit", "Это QR гостя, а не промокод. Здесь игра по времени — QR гостя не нужен.")
        guest_id = visits.guest_id_from_token(ctx.club, text)
        guest = await visits.find_guest(db, ctx.club, guest_id) if guest_id else None
        if guest is None:  # чужое заведение, подделка или удалённый гость
            raise api_error(404, "guest_not_found", "QR гостя не распознан. Попросите гостя открыть игры в боте.")
        return await guest_view(db, ctx.club, guest)
    outcome = await check_code(db, ctx.club, ctx.user.id, text)
    await db.commit()  # журнал проверок
    return await outcome_json(db, ctx.club, outcome, ctx.user.id)


@router.post("/redeem")
async def redeem(body: CodeRequest, ctx: Staff, db: Db) -> dict:
    outcome = await redeem_code(db, ctx.club, ctx.user.id, body.code)
    await db.commit()  # погашение сохраняется до сообщения гостю
    if outcome.result == RedemptionResult.REDEEMED and ctx.bot is not None:
        await notify_guest_redeemed(ctx.bot, outcome, ctx.club)
    return await outcome_json(db, ctx.club, outcome, ctx.user.id)


@router.get("/guests/{guest_id}")
async def guest(guest_id: int, ctx: Staff, db: Db) -> dict:
    return await guest_view(db, ctx.club, await club_guest(db, ctx.club, guest_id))


@router.post("/guests/{guest_id}/visit")
async def visit(guest_id: int, ctx: Staff, db: Db) -> dict:
    if not after_visit(ctx.club):
        raise api_error(422, "not_after_visit", "Здесь игра по времени — отмечать визиты не нужно")
    await club_guest(db, ctx.club, guest_id)
    try:
        guest, credit = await visits.grant(db, ctx.club, guest_id, ctx.user.id)
    except visits.VisitError as e:
        raise api_error(409, "visit_refused", str(e)) from None
    await db.commit()  # попытка сохраняется до сообщения гостю
    if ctx.bot is not None:
        await notify_guest_credit(ctx.bot, guest, ctx.club, credit)
    return await guest_view(db, ctx.club, guest)


@router.get("/today")
async def today(ctx: Staff, db: Db) -> dict:
    s = await stats.today(db, ctx.club)
    club = ctx.club
    data: dict = {
        "plays": s.spins,
        "by_game": [{"title": GAME_TITLES[g], "count": n} for g, n in sorted(s.by_game.items())],
        "codes_issued": s.codes_issued,
        "redeemed": s.redeemed,
        "new_guests": s.new_guests,
        "failed_checks": s.failed_checks,
        "redeemed_by": [{"name": await display_name(db, club, t), "count": n} for t, n in s.redeemed_by.most_common()],
        "visits": None,
        "date": datetime.now(UTC),
    }
    if after_visit(club):
        by_staff = await visits.visits_by_staff(db, club, stats.day_start_utc(club))
        total, guests, returning = await visits.return_stats(db, club)
        data["visits"] = {
            "today": await visits.visits_today(db, club),
            "by_staff": [{"name": await display_name(db, club, t), "count": n} for t, n in by_staff],
            "window_days": visits.RETURN_WINDOW_DAYS, "label": visit_words(club).many,
            "total": total, "guests": guests, "returning": returning,
        }
    return data


# --- Гости -----------------------------------------------------------------------------------


@router.get("/guests")
async def guests(ctx: Staff, db: Db, page: int = 0, q: str = "") -> dict:
    """Список гостей по страницам (сначала недавно игравшие) или поиск: имя, @username, логин, цифры номера."""
    q = q.strip()[:64]
    if q:
        rows, more = await guest_list.search(db, ctx.club, q)
        return {"items": [row_json(ctx.club, r) for r in rows], "more": more, "query": q}
    rows, pages = await guest_list.page(db, ctx.club, max(0, min(page, 100_000)))
    return {"items": [row_json(ctx.club, r) for r in rows], "page": max(0, min(page, pages - 1)), "pages": pages,
            "summary": await guest_list.summary(db, ctx.club)}


# --- Игры и призы (суперадмин и владелец платформы) ------------------------------------------


class GameToggle(BaseModel):
    enabled: bool


class CooldownRequest(BaseModel):
    seconds: int


class NewPrize(BaseModel):
    title: str = Field(default="", max_length=160)
    weight: int
    empty: bool = False
    ttl_days: int = prize_service.DEFAULT_TTL_DAYS


class PrizeChange(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    weight: int | None = None
    ttl_days: int | None = None


def prize_json(prize: PrizeOption, prizes: list[PrizeOption]) -> dict:
    total = sum(p.weight for p in prizes)
    return {
        "id": prize.id, "title": prize.title, "emoji": prize.emoji, "weight": prize.weight,
        "chance": round(prize.weight / total * 100, 1) if total else 0,
        "rarity": prize_service.rarity(prize, prizes), "is_empty": prize.is_empty,
        "ttl_days": prize.ttl_days, "image_url": prize_service.image_url(prize.club_id, prize.image),
    }


async def games_state(db: AsyncSession, club: Club) -> dict:
    configs = await clubs.game_configs(db, club)
    prizes = await clubs.active_prizes(db, club)
    return {
        "games": [{"type": g.value, "title": GAME_TITLES[g], "enabled": configs[g].enabled} for g in GAMES],
        "after_visit": after_visit(club), "visit_words": visit_labels(club),
        "visit_days": visits.CREDIT_TTL_DAYS,
        "cooldown_seconds": club.cooldown_seconds,
        "cooldowns": [{"seconds": s, "title": t} for s, t in CLUB_COOLDOWNS],
        "prizes": [prize_json(p, prizes) for p in prizes],
        "warnings": [w.split(" ", 1)[1].replace("проценты выше", "проценты") for w in prize_service.warnings(prizes)],
        "max_prizes": prize_service.MAX_SECTORS,
        "max_ttl_days": prize_service.MAX_TTL_DAYS,
        "example": profile_of(club).prize_example,
    }


def prizes_editor(ctx: StaffContext) -> None:
    require(can_edit_prizes(ctx.role), "Игры и призы меняет суперадмин")


def prize_error(e: Exception):
    if isinstance(e, prize_service.PrizeNotFound):
        return api_error(404, "prize_not_found", "Приз не найден")
    return api_error(422, "prize_error", str(e).rstrip("."))


@router.get("/games")
async def games(ctx: Staff, db: Db) -> dict:
    prizes_editor(ctx)
    state = await games_state(db, ctx.club)
    await db.commit()  # могли дописаться недостающие настройки игр
    return state


@router.post("/games/{game}")
async def toggle_game(game: str, body: GameToggle, ctx: Staff, db: Db) -> dict:
    prizes_editor(ctx)
    try:
        kind = GameType(game)
        await clubs.set_game_enabled(db, ctx.club, kind, body.enabled)
    except ValueError:
        raise api_error(404, "game_not_found", "Такой игры нет") from None
    except clubs.GameSettingError as e:
        raise api_error(422, "game_error", str(e).rstrip(".")) from None
    await db.commit()
    return await games_state(db, ctx.club)


@router.post("/cooldown")
async def set_cooldown(body: CooldownRequest, ctx: Staff, db: Db) -> dict:
    prizes_editor(ctx)
    if after_visit(ctx.club):
        raise api_error(422, "not_used", f"Здесь игра — после {visit_words(ctx.club).gen}, лимита по дням нет")
    if body.seconds not in {s for s, _ in CLUB_COOLDOWNS}:
        raise api_error(422, "bad_cooldown", "Такого лимита нет")
    await clubs.set_cooldown(db, ctx.club, body.seconds)
    await db.commit()
    await notify_platform(ctx.club, ctx.role, ctx.user, f"лимит на все игры: раз в {body.seconds // 86400} дн.")
    return await games_state(db, ctx.club)


@router.post("/prizes")
async def add_prize(body: NewPrize, ctx: Staff, db: Db) -> dict:
    prizes_editor(ctx)
    try:
        if body.empty and not body.title.strip():
            emoji, title = prize_service.EMPTY_EMOJI, prize_service.EMPTY_TITLE
        else:
            emoji, title = prize_service.parse_title(body.title)
        weight = prize_service.parse_weight(str(body.weight))
        ttl = prize_service.parse_ttl(str(body.ttl_days))
        _, change = await prize_service.create(db, ctx.club, emoji, title, weight, body.empty, ttl)
    except prize_service.PrizeError as e:
        raise prize_error(e) from None
    await db.commit()
    await notify_platform(ctx.club, ctx.role, ctx.user, change)
    return await games_state(db, ctx.club)


@router.patch("/prizes/{prize_id}")
async def change_prize(prize_id: int, body: PrizeChange, ctx: Staff, db: Db) -> dict:
    """Название, шанс и срок — сначала проверяем всё, потом меняем: ошибка не оставит правку наполовину."""
    prizes_editor(ctx)
    changes = []
    try:
        prize = await prize_service.get_active(db, ctx.club, prize_id)
        if body.title is not None:
            prize_service.parse_title(body.title)
        if body.weight is not None:
            prize_service.parse_weight(str(body.weight))
        if body.ttl_days is not None:
            prize_service.parse_ttl(str(body.ttl_days))
            if prize.is_empty:
                raise prize_service.PrizeError("У пустого приза нет промокода и срока")
        if body.title is not None:
            changes.append((await prize_service.rename(db, ctx.club, prize_id, body.title))[1])
        if body.weight is not None:
            changes.append((await prize_service.set_weight(db, ctx.club, prize_id, str(body.weight)))[1])
        if body.ttl_days is not None:
            changes.append((await prize_service.set_ttl(db, ctx.club, prize_id, str(body.ttl_days)))[1])
    except prize_service.PrizeError as e:
        raise prize_error(e) from None
    await db.commit()
    for change in changes:
        await notify_platform(ctx.club, ctx.role, ctx.user, change)
    return await games_state(db, ctx.club)


@router.delete("/prizes/{prize_id}")
async def disable_prize(prize_id: int, ctx: Staff, db: Db) -> dict:
    prizes_editor(ctx)
    try:
        _, change = await prize_service.disable(db, ctx.club, prize_id)
    except prize_service.PrizeError as e:
        raise prize_error(e) from None
    await db.commit()
    await notify_platform(ctx.club, ctx.role, ctx.user, change)
    return await games_state(db, ctx.club)


async def image_body(request: Request) -> bytes:
    """Картинка — телом запроса (JPG, PNG или WebP до 5 МБ); проверяет и сжимает services/images."""
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > images.MAX_BYTES:
        raise api_error(413, "too_big", "Картинка больше 5 МБ")
    content = await request.body()
    if not content:
        raise api_error(422, "no_image", "Пришлите картинку")
    if len(content) > images.MAX_BYTES:
        raise api_error(413, "too_big", "Картинка больше 5 МБ")
    return content


@router.put("/prizes/{prize_id}/image")
async def set_prize_image(prize_id: int, request: Request, ctx: Staff, db: Db) -> dict:
    prizes_editor(ctx)
    content = await image_body(request)
    try:
        _, _, old = await prize_service.set_image(db, ctx.club, prize_id, content)
    except prize_service.PrizeError as e:
        raise prize_error(e) from None
    await db.commit()
    prize_service.drop_image(ctx.club, old)
    return await games_state(db, ctx.club)


@router.delete("/prizes/{prize_id}/image")
async def remove_prize_image(prize_id: int, ctx: Staff, db: Db) -> dict:
    prizes_editor(ctx)
    try:
        _, _, old = await prize_service.remove_image(db, ctx.club, prize_id)
    except prize_service.PrizeError as e:
        raise prize_error(e) from None
    await db.commit()
    prize_service.drop_image(ctx.club, old)
    return await games_state(db, ctx.club)


# --- Сотрудники (суперадмин и владелец платформы) --------------------------------------------


class InviteRequest(BaseModel):
    role: StaffRole = StaffRole.ADMIN


async def staff_state(db: AsyncSession, ctx: StaffContext) -> dict:
    items = []
    for s in await list_staff(db, ctx.club):
        is_owner = s.role == StaffRole.OWNER
        removable = (can_assign_superadmin(ctx.role) if is_owner else can_manage_admins(ctx.role)) and (
            s.telegram_id != ctx.user.id or ctx.role == Role.PLATFORM_OWNER)
        items.append({"telegram_id": s.telegram_id, "name": Person(s.telegram_id, s.first_name, s.username).title(),
                      "role": s.role.value, "title": "суперадмин" if is_owner else "админ",
                      "me": s.telegram_id == ctx.user.id, "removable": removable})
    return {"items": items, "can_invite_owner": can_assign_superadmin(ctx.role),
            "invite_hours": int(invites.TTL.total_seconds() // 3600)}


def staff_manager(ctx: StaffContext) -> None:
    require(can_manage_admins(ctx.role), "Сотрудниками управляет суперадмин")


@router.get("/staff")
async def staff_list(ctx: Staff, db: Db) -> dict:
    staff_manager(ctx)
    return await staff_state(db, ctx)


@router.post("/staff/invite")
async def staff_invite(body: InviteRequest, ctx: Staff, db: Db) -> dict:
    staff_manager(ctx)
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == ctx.club.id))
    if club_bot is None:
        raise api_error(422, "no_bot", "Сначала подключите бота заведения")
    try:
        token, expires_at = await invites.create(db, ctx.club, ctx.role, ctx.user.id, body.role)
    except StaffError as e:
        raise api_error(403, "forbidden", str(e)) from None
    await db.commit()
    return {"link": f"https://t.me/{club_bot.username}?start={invites.PREFIX}{token}",
            "expires_at": expires_at, "role": body.role.value}


@router.delete("/staff/{telegram_id}")
async def staff_remove(telegram_id: int, ctx: Staff, db: Db) -> dict:
    staff_manager(ctx)
    if not 0 < telegram_id <= MAX_BIGINT:
        raise api_error(404, "staff_not_found", "Этот человек уже не сотрудник")
    try:
        await remove_staff(db, ctx.club, ctx.role, ctx.user.id, telegram_id)
    except StaffError as e:
        raise api_error(409, "staff_refused", str(e)) from None
    await db.commit()
    if ctx.bot is not None:
        with suppress(Exception):  # меню команд — не главное: сотрудника в базе уже нет
            await reset_commands(ctx.bot, telegram_id)
    return await staff_state(db, ctx)


# --- Оформление --------------------------------------------------------------------------------


# --- Карточка заведения (суперадмин и владелец платформы) ------------------------------------


class InfoChange(BaseModel):
    """Только присланные поля; пустая строка — убрать."""
    address: str | None = Field(default=None, max_length=venue.ADDRESS_MAX + 50)
    hours: str | None = Field(default=None, max_length=venue.HOURS_MAX + 50)
    phone: str | None = Field(default=None, max_length=64)
    instagram: str | None = Field(default=None, max_length=venue.URL_MAX)
    booking: str | None = Field(default=None, max_length=venue.URL_MAX + 50)
    map: str | None = Field(default=None, max_length=venue.URL_MAX + 50)


def info_editor(ctx: StaffContext) -> None:
    require(can_customize_branding(ctx.role), "Карточку заведения меняет суперадмин")


def venue_error(e: Exception):
    return api_error(422, "venue_error", str(e).rstrip("."))


@router.get("/info")
async def info_get(ctx: Staff) -> dict:
    info_editor(ctx)
    return venue.editor(ctx.club)


@router.put("/info")
async def info_change(body: InfoChange, ctx: Staff, db: Db) -> dict:
    info_editor(ctx)
    try:
        venue.update(ctx.club, body.model_dump(exclude_unset=True))
    except venue.VenueError as e:  # без commit: ничего не сохранится
        raise venue_error(e) from None
    await db.commit()
    return venue.editor(ctx.club)


@router.put("/info/photo")
async def info_photo(request: Request, ctx: Staff, db: Db) -> dict:
    info_editor(ctx)
    content = await image_body(request)
    try:
        old = await venue.set_photo(ctx.club, content)
    except venue.VenueError as e:
        raise venue_error(e) from None
    await db.commit()
    if old is not None:
        old.unlink(missing_ok=True)
    return venue.editor(ctx.club)


@router.delete("/info/photo")
async def info_photo_remove(ctx: Staff, db: Db) -> dict:
    info_editor(ctx)
    old = venue.remove_photo(ctx.club)
    await db.commit()
    if old is not None:
        old.unlink(missing_ok=True)
    return venue.editor(ctx.club)


class BrandingChange(BaseModel):
    palette: str | None = Field(default=None, max_length=32)
    style: str | None = Field(default=None, max_length=16)
    code_prefix: str | None = Field(default=None, max_length=8)


class CustomChange(BaseModel):
    accent: str | None = Field(default=None, max_length=16)
    rim: str | None = Field(default=None, max_length=16)
    background: str | None = Field(default=None, max_length=40)
    font: str | None = Field(default=None, max_length=16)


def branding_state(ctx: StaffContext) -> dict:
    club = ctx.club
    resolved = branding.resolved(club)
    values = custom_branding.editing(club)
    minimal = custom_branding.minimal(club)

    def url(name: str | None) -> str | None:
        return f"/media/{club.id}/{name}" if name else None

    return {
        "palette_matters": branding.palette_matters(club),
        "palettes": [{"key": k, "title": p["title"], "accent": p["accent"]} for k, p in branding.PALETTES.items()],
        "palette": resolved["palette"],
        "style_choice": branding.can_choose_style(club),
        "style": business_style(club),
        "styles": [{"key": k, "title": t} for k, t in STYLE_TITLES.items()],
        "code_prefix": resolved["code_prefix"],
        "logo_url": resolved["logo_url"],
        "custom": None if not can_customize_branding(ctx.role) else {
            "minimal": minimal,
            "has_draft": custom_branding.draft(club) is not None,
            "accent": values.get("accent"),
            "rim": None if minimal else values.get("rim"),
            "background": None if minimal else {
                "color": values.get("bg_color"), "color2": values.get("bg_color2"),
                "image_url": url(values.get(custom_branding.BG_IMAGE))},
            "font": values.get("font"),
            "fonts": [{"key": k, "title": t} for k, t in custom_branding.FONTS.items()],
            "images": [{"key": k, "title": t, "url": url(values.get(k))}
                       for k, (t, _) in custom_branding.images_for(club).items()],
        },
    }


def branding_editor(ctx: StaffContext) -> None:
    require(can_edit_branding(ctx.role, ctx.club), "Оформление этого заведения меняет суперадмин")


def custom_editor(ctx: StaffContext) -> None:
    require(can_customize_branding(ctx.role), "Своё оформление меняет суперадмин")


def branding_error(e: Exception):
    return api_error(422, "branding_error", str(e).rstrip("."))


@router.get("/branding")
async def branding_get(ctx: Staff) -> dict:
    branding_editor(ctx)
    return branding_state(ctx)


@router.post("/branding")
async def branding_change(body: BrandingChange, ctx: Staff, db: Db) -> dict:
    branding_editor(ctx)
    try:
        if body.palette is not None:
            branding.set_palette(ctx.club, body.palette)
        if body.style is not None:
            branding.set_style(ctx.club, body.style)
        if body.code_prefix is not None:
            branding.set_code_prefix(ctx.club, body.code_prefix)
    except BrandingError as e:  # без commit: недоделанная правка не сохранится
        raise branding_error(e) from None
    await db.commit()
    return branding_state(ctx)


@router.put("/branding/logo")
async def logo_set(request: Request, ctx: Staff, db: Db) -> dict:
    branding_editor(ctx)
    try:
        branding.set_image(ctx.club, "logo", await image_body(request))
    except BrandingError as e:
        raise branding_error(e) from None
    await db.commit()
    return branding_state(ctx)


@router.delete("/branding/logo")
async def logo_remove(ctx: Staff, db: Db) -> dict:
    branding_editor(ctx)
    path = branding.image_path(ctx.club, "logo")
    branding.save(ctx.club, {**branding.data(ctx.club), "logo": None})
    await db.commit()
    if path is not None:
        path.unlink(missing_ok=True)
    return branding_state(ctx)


async def custom_saved(ctx: StaffContext, db: AsyncSession) -> dict:
    await db.commit()
    custom_branding.cleanup_files(ctx.club)  # после commit: откат не оставит оформление без картинок
    return branding_state(ctx)


@router.post("/branding/custom")
async def custom_change(body: CustomChange, ctx: Staff, db: Db) -> dict:
    """Меняет черновик своего оформления; гости увидят его после «Опубликовать»."""
    custom_editor(ctx)
    try:
        if body.accent is not None:
            custom_branding.set_color(ctx.club, "accent", body.accent)
        if body.rim is not None:
            custom_branding.set_color(ctx.club, "rim", body.rim)
        if body.background is not None:
            custom_branding.set_background_color(ctx.club, body.background)
        if body.font is not None:
            custom_branding.set_font(ctx.club, body.font)
    except BrandingError as e:  # без commit: недоделанная правка не сохранится
        raise branding_error(e) from None
    return await custom_saved(ctx, db)


@router.delete("/branding/custom/{key}")
async def custom_remove(key: str, ctx: Staff, db: Db) -> dict:
    custom_editor(ctx)
    try:
        if key == "font":
            custom_branding.set_font(ctx.club, "default")
        else:
            custom_branding.remove(ctx.club, "background" if key == custom_branding.BG_IMAGE else key)
    except BrandingError as e:
        raise branding_error(e) from None
    return await custom_saved(ctx, db)


@router.put("/branding/custom/images/{key}")
async def custom_image(key: str, request: Request, ctx: Staff, db: Db) -> dict:
    custom_editor(ctx)
    if key not in custom_branding.IMAGE_KEYS:
        raise api_error(404, "image_not_found", "Такой картинки нет")
    try:
        await custom_branding.set_image(ctx.club, key, await image_body(request))
    except BrandingError as e:
        raise branding_error(e) from None
    return await custom_saved(ctx, db)


@router.post("/branding/custom/publish")
async def custom_publish(ctx: Staff, db: Db) -> dict:
    custom_editor(ctx)
    if not custom_branding.publish(ctx.club):
        raise api_error(409, "nothing_to_publish", "Изменений нет — публиковать нечего")
    return await custom_saved(ctx, db)


@router.post("/branding/custom/discard")
async def custom_discard(ctx: Staff, db: Db) -> dict:
    custom_editor(ctx)
    custom_branding.discard(ctx.club)
    return await custom_saved(ctx, db)
