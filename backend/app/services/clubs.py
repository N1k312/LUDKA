"""Операции суперадмина над клубами — общие для бота платформы и консоли app.cli."""

import shutil
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Club,
    ClubBot,
    ClubStaff,
    ClubStatus,
    GameConfig,
    GameType,
    Guest,
    Play,
    PlayCredit,
    PrizeCode,
    PrizeOption,
    RedemptionLog,
    StaffRole,
    Subscription,
    SubscriptionStatus,
)
from app.services import branding, subscription
from app.services.business import DEFAULT_TYPE, PROFILES, BusinessType

DEFAULT_COOLDOWN_SECONDS = 7 * 24 * 3600
DEFAULT_TIMEZONE = "Asia/Almaty"


async def create_club(
    db: AsyncSession,
    name: str,
    timezone: str = DEFAULT_TIMEZONE,
    kind: BusinessType = DEFAULT_TYPE,
    starter_prizes: bool = False,
) -> Club:
    """Клуб с пробным периодом и тремя играми, лимит — по типу заведения (у клуба 7 дней).

    Колесо включено, стаканчики и кейс выключены: клуб включает их, когда добавит призы.
    starter_prizes — сразу положить готовый набор призов типа (пульт), его можно поменять.
    У не-компьютерных заведений сразу своя палитра; у клуба оформление по умолчанию, как раньше.
    """
    ZoneInfo(timezone)  # неверный часовой пояс — ошибка сразу, а не при показе дат
    profile = PROFILES[kind]
    club = Club(name=name.strip(), timezone=timezone, business_type=kind,
                cooldown_seconds=profile.cooldown_seconds)
    if kind != DEFAULT_TYPE:
        branding.set_palette(club, profile.palette)
    db.add(club)
    await db.flush()
    db.add(subscription.new_trial(club.id))
    for game in GameType:
        db.add(GameConfig(club_id=club.id, game_type=game, enabled=game == GameType.WHEEL))
    await db.flush()
    if starter_prizes:
        for emoji, title, weight, empty in profile.starter_prizes:
            await add_prize(db, club, title, weight, emoji=emoji, is_empty=empty)
    return club


async def set_business_type(db: AsyncSession, club: Club, kind: BusinessType) -> bool:
    """Меняет только слова и подсказки; призы, лимит и оформление клуба остаются. False — тип тот же."""
    if club.business_type == kind:
        return False
    club.business_type = kind
    await db.flush()
    return True


async def set_access(db: AsyncSession, club: Club, enabled: bool) -> bool:
    """Доступ клуба к сервису: владелец платформы отключает его (например, за неоплату) и возвращает.

    Отключение ничего не удаляет: бот, гости, призы и промокоды остаются; гости не могут играть.
    Возврат снимает и старую отмену подписки (canceled), чтобы игры точно заработали.
    False — состояние и так было таким.
    """
    target = ClubStatus.ACTIVE if enabled else ClubStatus.DISABLED
    changed = club.status != target
    club.status = target
    if enabled:
        sub = await db.get(Subscription, club.id)
        if sub is not None and sub.status == SubscriptionStatus.CANCELED:
            sub.status = SubscriptionStatus.PAST_DUE
            sub.status = subscription.compute_status(sub, datetime.now(UTC))
            changed = True
    await db.flush()
    return changed


class GameSettingError(Exception):
    """Понятная причина отказа для ответа в боте."""


async def game_configs(db: AsyncSession, club: Club) -> dict[GameType, GameConfig]:
    """Настройки всех игр клуба; недостающие строки создаются (выключенными).

    INSERT ... ON CONFLICT DO NOTHING: два одновременных запроса (например, гость открыл
    Mini App дважды) не падают на повторной вставке.
    """
    query = select(GameConfig).where(GameConfig.club_id == club.id)
    rows = {GameType(c.game_type): c for c in await db.scalars(query)}
    missing = [game for game in GameType if game not in rows]
    if missing:
        await db.execute(
            pg_insert(GameConfig)
            .values([{"club_id": club.id, "game_type": game, "enabled": False} for game in missing])
            .on_conflict_do_nothing()
        )
        rows = {GameType(c.game_type): c for c in await db.scalars(query)}
    return {game: rows[game] for game in GameType}


async def has_code_prize(db: AsyncSession, club: Club) -> bool:
    """Есть что выиграть: хотя бы один активный приз с промокодом и шансом больше 0."""
    return bool(await db.scalar(
        select(exists().where(
            PrizeOption.club_id == club.id,
            PrizeOption.active.is_(True),
            PrizeOption.is_empty.is_(False),
            PrizeOption.weight > 0,
        ))
    ))


async def set_game_enabled(db: AsyncSession, club: Club, game: GameType, enabled: bool) -> GameConfig:
    configs = await game_configs(db, club)
    if enabled:
        if not await has_code_prize(db, club):
            raise GameSettingError("Сначала добавьте хотя бы один приз с промокодом.")
    elif not any(c.enabled for g, c in configs.items() if g != game):
        raise GameSettingError("Хотя бы одна игра должна оставаться включённой.")
    configs[game].enabled = enabled
    await db.flush()
    return configs[game]


async def add_prize(
    db: AsyncSession,
    club: Club,
    title: str,
    weight: int,
    emoji: str | None = None,
    is_empty: bool = False,
    ttl_days: int = 14,
) -> PrizeOption:
    position = await db.scalar(
        select(func.coalesce(func.max(PrizeOption.position) + 1, 0)).where(
            PrizeOption.club_id == club.id
        )
    )
    prize = PrizeOption(
        club_id=club.id, title=title.strip(), emoji=emoji,
        weight=weight, is_empty=is_empty, ttl_days=ttl_days, position=position,
    )
    db.add(prize)
    await db.flush()
    return prize


async def active_prizes(db: AsyncSession, club: Club) -> list[PrizeOption]:
    """Призы клуба — один список на все игры."""
    return list(await db.scalars(
        select(PrizeOption)
        .where(PrizeOption.club_id == club.id, PrizeOption.active.is_(True))
        .order_by(PrizeOption.position, PrizeOption.id)
    ))


async def set_cooldown(db: AsyncSession, club: Club, seconds: int) -> None:
    """Лимит клуба — один на все игры."""
    club.cooldown_seconds = seconds
    await db.flush()


async def waiting_guests(db: AsyncSession, club: Club) -> int:
    """Сколько гостей клуба сейчас ждут следующей игры."""
    since = datetime.now(UTC) - timedelta(seconds=club.cooldown_seconds)
    if club.cooldown_reset_at is not None:
        since = max(since, club.cooldown_reset_at)
    return await db.scalar(
        select(func.count(func.distinct(Play.guest_id))).where(Play.club_id == club.id, Play.played_at > since)
    )


async def reset_cooldowns(db: AsyncSession, club: Club) -> int:
    """Все гости клуба могут играть сразу. Гости, игры и промокоды не меняются.

    Возвращает, сколько гостей ждали. Следующая игра снова запускает лимит.
    """
    waiting = await waiting_guests(db, club)
    club.cooldown_reset_at = datetime.now(UTC)
    await db.flush()
    return waiting


def split_emoji(text: str) -> tuple[str | None, str]:
    """«🎮 1 час игры» → ("🎮", "1 час игры"); без эмодзи в начале → (None, текст)."""
    text = text.strip()
    first, _, rest = text.partition(" ")
    if rest and first and not any(ch.isalnum() for ch in first):
        return first[:16], rest.strip()
    return None, text


def local(value: datetime, club: Club) -> str:
    return value.astimezone(ZoneInfo(club.timezone)).strftime("%d.%m.%Y %H:%M")


async def club_summary(db: AsyncSession, club: Club) -> dict:
    """Всё, что показывается в карточке клуба."""
    club_bot = await db.scalar(select(ClubBot).where(ClubBot.club_id == club.id))
    sub = await db.get(Subscription, club.id)
    prizes = await active_prizes(db, club)
    staff = list(await db.scalars(select(ClubStaff).where(ClubStaff.club_id == club.id)))
    owner = next((s for s in staff if s.role == StaffRole.OWNER), None)
    return {
        "bot": club_bot,
        "subscription": sub,
        "prizes": prizes,
        "owner": owner,
        "admins": [s for s in staff if s.role == StaffRole.ADMIN],
    }


# --- Сброс данных клуба ---------------------------------------------------------------------


async def game_data_counts(db: AsyncSession, club: Club) -> dict[str, int]:
    """Сколько игровых данных у клуба — показывается перед очисткой."""

    async def count(model, *conditions) -> int:
        return await db.scalar(select(func.count()).select_from(model).where(model.club_id == club.id, *conditions))

    return {
        "guests": await count(Guest),
        "plays": await count(Play),
        "codes": await count(PrizeCode),
        "active_codes": await count(PrizeCode, PrizeCode.redeemed_at.is_(None),
                                    PrizeCode.expires_at > func.now()),
        "log": await count(RedemptionLog),
    }


async def wipe_game_data(db: AsyncSession, club: Club) -> dict[str, int]:
    """Удаляет гостей, игры, промокоды и журнал проверок ТОЛЬКО этого клуба.

    Бот, призы, сотрудники, подписка, оформление и правила остаются.
    Порядок удаления — от зависимых таблиц к главным (промокоды → попытки за визит → игры → гости).
    """
    counts = await game_data_counts(db, club)
    for model in (RedemptionLog, PrizeCode, PlayCredit, Play, Guest):
        await db.execute(delete(model).where(model.club_id == club.id))
    await db.flush()
    return counts


async def reset_guest_registration(db: AsyncSession, club: Club, telegram_id: int) -> bool:
    """Снимает номер и согласие гостя клуба (игры и промокоды остаются). False — такого гостя нет."""
    result = await db.execute(
        update(Guest)
        .where(Guest.club_id == club.id, Guest.telegram_id == telegram_id)
        .values(phone=None, consent_at=None)
    )
    return result.rowcount > 0


NAME_MIN, NAME_MAX = 2, 128


def clean_name(raw: str) -> str:
    """Название заведения: 2–128 символов без лишних пробелов. ValueError — с причиной для экрана."""
    name = " ".join(raw.split())
    if not NAME_MIN <= len(name) <= NAME_MAX:
        raise ValueError(f"Название — от {NAME_MIN} до {NAME_MAX} символов")
    return name


async def rename_club(db: AsyncSession, club: Club, raw: str) -> bool:
    """Новое название (видят гости и сотрудники). False — не изменилось."""
    name = clean_name(raw)
    if name == club.name:
        return False
    club.name = name
    await db.flush()
    return True


async def delete_club(db: AsyncSession, club: Club) -> None:
    """Удаляет заведение целиком: всё, что связано с ним в базе (каскадом), и его картинки.

    Только для отключённого заведения — проверяет вызывающий код. Вебхук бота снимает роут:
    это Telegram, здесь — только база и файлы.
    """
    folder = branding.media_dir() / str(club.id)
    await db.delete(club)
    await db.flush()
    shutil.rmtree(folder, ignore_errors=True)
