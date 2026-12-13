"""Гость удаляет свои данные (/forget) — отзыв согласия по закону РК о персональных данных (ст. 8).

Удаляется запись гостя, а вместе с ней (каскадом) игры, промокоды и попытки за визит.
Невыданные призы сгорают. Если гость ещё ждал следующей игры, остаётся только GuestWait —
HMAC вместо Telegram id и время, до которого ждать: иначе удаление обходило бы лимит игр.
"""

from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Club, Guest, GuestWait
from app.services.business import after_visit, profile_of
from app.services.guests import wait_key
from app.services.wheel import next_spin_at


async def forget_guest(db: AsyncSession, club: Club, telegram_id: int) -> bool:
    """Удаляет данные гостя этого заведения. False — данных нет."""
    guest = await db.scalar(select(Guest).where(Guest.club_id == club.id, Guest.telegram_id == telegram_id))
    if guest is None:
        return False
    now = datetime.now(UTC)
    until = await next_spin_at(db, guest, club)
    await db.execute(delete(GuestWait).where(GuestWait.until <= now))  # заодно — истёкшие
    if until is not None:
        key = wait_key(club.id, telegram_id)
        await db.execute(delete(GuestWait).where(GuestWait.club_id == club.id, GuestWait.key == key))
        db.add(GuestWait(club_id=club.id, key=key, until=until))
    await db.delete(guest)
    await db.flush()
    return True


def privacy_sections(club: Club, how_to_delete: str) -> list[tuple[str, str]]:
    """Как обрабатываются данные гостя: (заголовок, текст) — для /privacy и «Мои данные» в Mini App.

    how_to_delete — как удалить именно там: «Команда /forget» или кнопка Mini App.
    """
    profile = profile_of(club)
    visits = ", визиты" if after_visit(club) else ""
    return [
        ("Кто обрабатывает", f"{club.name} — организатор акции, и оператор платформы игр, который "
                             f"обрабатывает данные по поручению {profile.genitive}."),
        ("Какие данные", "Номер телефона, " + ("логин в системе клуба, " if profile.club_login else "")
         + f"имя и имя пользователя Telegram, Telegram ID, игры, призы и промокоды{visits}."),
        ("Зачем", "Чтобы проводить акцию: давать играть по правилам, выдавать и погашать призы, не давать "
                  "участвовать дважды. Приз выбирается автоматически, случайно, по условиям акции."),
        ("Кто видит", f"Сотрудники {profile.genitive} — ваше имя, "
                      + ("логин в клубе, " if profile.club_login else "") + "последние 4 цифры номера. "
                      "Номер целиком нужен только чтобы найти ваш приз."),
        ("Сколько хранятся", "Пока вы участвуете в акции — до отзыва согласия. Если 24 месяца нет никакой "
                             "активности, данные удаляются автоматически."),
        ("Как удалить", f"{how_to_delete}: номер, игры, призы и промокоды удаляются сразу, из резервных копий — "
                        "в течение 14 дней. Невыданные призы сгорят."),
    ]
