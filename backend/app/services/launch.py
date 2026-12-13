"""«Готово к запуску» в карточке заведения: что осталось сделать, прежде чем ставить QR на стойку.

Каждый шаг сервер проверяет сам по данным заведения, руками галочки не ставятся. Список виден в пульте,
пока хотя бы один шаг не сделан; заменяет бумажный чек-лист «Проверка перед запуском» из docs/club-guide.md.
"""

from dataclasses import dataclass

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Club, Play, PrizeCode
from app.services import clubs
from app.services.business import after_visit, profile_of, visit_words


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    done: bool
    hint: str
    section: str | None  # раздел карточки пульта, куда ведёт шаг


async def steps(db: AsyncSession, club: Club, summary: dict | None = None) -> list[Step]:
    s = summary or await clubs.club_summary(db, club)
    prizes = [p for p in s["prizes"] if p.weight > 0]
    configs = await clubs.game_configs(db, club)
    games_on = any(c.enabled for c in configs.values())

    async def any_of(model, *conditions) -> bool:
        return bool(await db.scalar(select(exists().where(model.club_id == club.id, *conditions))))

    played = await any_of(Play)
    redeemed = await any_of(PrizeCode, PrizeCode.redeemed_at.is_not(None))
    staff = profile_of(club).staff
    v = visit_words(club)
    play_hint = (f"Отсканируйте постер как гость, попросите отметить {v.acc} и сыграйте"
                 if after_visit(club) else "Отсканируйте QR для кассы как гость и сыграйте")
    return [
        Step("bot", "Бот подключён", s["bot"] is not None, "Токен из @BotFather", "bot"),
        Step("prizes", "Призы и игры настроены",
             games_on and any(not p.is_empty for p in prizes) and any(p.is_empty for p in prizes),
             "Нужны приз с промокодом, пустой приз и хотя бы одна включённая игра", "games"),
        Step("owner", "Суперадмин назначен", s["owner"] is not None,
             "Пригласите владельца или управляющего заведения", "staff"),
        Step("rules", "Правила акции написаны", bool((club.rules_text or "").strip()),
             "Вставьте шаблон, проверьте и сохраните", "rules"),
        Step("play", "Пробная игра", played, play_hint, "qr"),
        Step("redeem", "Промокод погашен на кассе", redeemed,
             f"Покажите выигранный промокод {staff} — пусть погасит", None),
    ]
