"""Приглашение в сотрудники ссылкой (админ-панель в Mini App): вместо выбора контакта.

Суперадмин (или владелец платформы) создаёт ссылку t.me/<бот>?start=inv_<токен> и пересылает
её человеку. Тот открывает бота — и становится админом этого заведения. Ссылка одноразовая,
живёт сутки, в базе хранится только SHA-256 токена. Суперадмина пригласить может только
владелец платформы. При открытии ещё раз проверяем, что пригласивший всё ещё вправе это делать.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Club, StaffInvite, StaffRole
from app.services import staff as staff_service
from app.services.staff import Person, Role, StaffError

PREFIX = "inv_"
TTL = timedelta(hours=24)
TOKEN_BYTES = 16  # 22 символа: вместе с префиксом укладывается в 64 символа параметра /start


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create(db: AsyncSession, club: Club, actor_role: Role | None, actor_id: int,
                 role: StaffRole = StaffRole.ADMIN) -> tuple[str, datetime]:
    """Новая ссылка-приглашение: (токен, до какого времени действует)."""
    if role == StaffRole.OWNER and not staff_service.can_assign_superadmin(actor_role):
        raise StaffError("Пригласить суперадмина может только владелец платформы")
    if not staff_service.can_manage_admins(actor_role):
        raise StaffError("Приглашать сотрудников может суперадмин")
    token = secrets.token_urlsafe(TOKEN_BYTES)
    expires_at = datetime.now(UTC) + TTL
    db.add(StaffInvite(club_id=club.id, token_hash=_hash(token), role=role,
                       created_by=actor_id, expires_at=expires_at))
    await db.flush()
    return token, expires_at


def token_from(payload: str | None) -> str | None:
    """Токен из параметра /start или None, если это не приглашение."""
    if not payload or not payload.startswith(PREFIX):
        return None
    token = payload.removeprefix(PREFIX)
    return token if 10 <= len(token) <= 60 else None


async def accept(db: AsyncSession, club: Club, token: str, person: Person) -> StaffRole:
    """Принимает приглашение этого заведения. Чужое, использованное или просроченное — StaffError."""
    now = datetime.now(UTC)
    invite = await db.scalar(
        select(StaffInvite)
        .where(StaffInvite.club_id == club.id, StaffInvite.token_hash == _hash(token))
        .with_for_update()
    )
    if invite is None or invite.used_at is not None or invite.expires_at <= now:
        raise StaffError("Приглашение недействительно: оно уже использовано или прошло больше суток. "
                         "Попросите новую ссылку.")
    inviter_role = await staff_service.role_in_club(db, club, invite.created_by)
    if invite.role == StaffRole.OWNER:
        await staff_service.assign_superadmin(db, club, inviter_role, person)
    else:
        if not staff_service.can_manage_admins(inviter_role):
            raise StaffError("Приглашение недействительно: пригласивший больше не управляет сотрудниками.")
        await staff_service.add_admin(db, club, inviter_role, person)
    await db.execute(update(StaffInvite).where(StaffInvite.id == invite.id).values(used_by=person.telegram_id, used_at=now))
    return invite.role
