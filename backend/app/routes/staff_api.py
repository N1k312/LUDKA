"""Админ-панель в Mini App: /api/admin/... — касса (проверка и погашение промокода, визит гостя), «Сегодня».

Тот же вход, что у гостя (initData + X-Bot-Id → заведение по боту), плюс роль в этом заведении:
не сотрудник — 403. Логика — те же сервисы, что у админ-панели в боте (bots/admin.py), поэтому
журнал проверок, ограничение перебора и атомарное погашение действуют одинаково.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.admin import VISIT_CODES_SHOWN, notify_guest_credit, notify_guest_redeemed
from app.db import get_session
from app.models import MAX_BIGINT, Club, Guest, RedemptionResult
from app.routes.miniapp import MiniAppContext, api_error, miniapp_context
from app.services import guest_list, stats, visits
from app.services.business import after_visit
from app.services.redemption import FAILED_WINDOW, Outcome, check_code, redeem_code
from app.services.staff import Role, display_name, role_in_club
from app.services.wheel import GAME_TITLES

router = APIRouter(prefix="/api/admin", tags=["admin"])


@dataclass
class StaffContext(MiniAppContext):
    role: Role = Role.ADMIN


async def staff_context(
    ctx: Annotated[MiniAppContext, Depends(miniapp_context)],
    db: Annotated[AsyncSession, Depends(get_session)],
) -> StaffContext:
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
    """Экран гостя по его QR (барбершоп): попытка за визит и призы к погашению."""
    credit = await visits.active_credit(db, guest)
    codes = await visits.active_codes(db, guest)
    return {
        "kind": "guest",
        "guest": guest_json(guest),
        "after_visit": after_visit(club),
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
    return {"role": ctx.role.value, "after_visit": after_visit(ctx.club)}


@router.post("/scan")
async def scan(body: ScanRequest, ctx: Staff, db: Db) -> dict:
    """Отсканированный QR или введённый код: промокод → проверка, QR гостя → экран гостя."""
    text = body.text.strip()
    if visits.is_token(text):
        if not after_visit(ctx.club):
            raise api_error(422, "not_after_visit", "Это QR гостя, а не промокод. Он нужен только барбершопам.")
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
    if outcome.result == RedemptionResult.REDEEMED:
        await notify_guest_redeemed(ctx.bot, outcome, ctx.club)
    return await outcome_json(db, ctx.club, outcome, ctx.user.id)


@router.get("/guests/{guest_id}")
async def guest(guest_id: int, ctx: Staff, db: Db) -> dict:
    return await guest_view(db, ctx.club, await club_guest(db, ctx.club, guest_id))


@router.post("/guests/{guest_id}/visit")
async def visit(guest_id: int, ctx: Staff, db: Db) -> dict:
    if not after_visit(ctx.club):
        raise api_error(422, "not_after_visit", "Попытки за визит есть только у барбершопов")
    await club_guest(db, ctx.club, guest_id)
    try:
        guest, credit = await visits.grant(db, ctx.club, guest_id, ctx.user.id)
    except visits.VisitError as e:
        raise api_error(409, "visit_refused", str(e)) from None
    await db.commit()  # попытка сохраняется до сообщения гостю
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
            "window_days": visits.RETURN_WINDOW_DAYS,
            "total": total, "guests": guests, "returning": returning,
        }
    return data
