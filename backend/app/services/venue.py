"""Карточка заведения для гостя: фото, адрес, часы работы, телефон и кнопки «Записаться», Instagram, «На карте».

Заполняют суперадмин и владелец платформы (Mini App → «Админ» → «Карточка заведения»), гость видит её
вверху вкладки «Ещё». Хранится в clubs.info (JSON), фото — в /media/<club_id>/ как картинки призов.

Ссылки — только https://: в Mini App их открывает Telegram, javascript: и прочие схемы не пропускаем.
Телефон — рабочий номер заведения (не персональные данные гостя), его показывают целиком.
"""

import re
from pathlib import Path

from app.models import Club
from app.services import images
from app.services.branding import media_dir

ADDRESS_MAX = 200
HOURS_MAX = 300
URL_MAX = 300
PHOTO_SIDE = 1280

TEXT_FIELDS = {"address": ADDRESS_MAX, "hours": HOURS_MAX}
URL_FIELDS = ("booking", "map")
FIELDS = (*TEXT_FIELDS, "phone", "instagram", *URL_FIELDS)

URL_RE = re.compile(r"^https://[^\s<>\"']+$")
INSTAGRAM_RE = re.compile(r"^(?:https?://(?:www\.)?instagram\.com/)?@?([A-Za-z0-9._]{1,30})/?(?:\?.*)?$")
PHONE_RE = re.compile(r"^\+?[\d\s()\-]{5,24}$")


class VenueError(ValueError):
    """Понятная причина отказа."""


def data(club: Club) -> dict:
    return dict(club.info or {})


def _clean(key: str, raw: str | None) -> str | None:
    value = (raw or "").strip()
    if not value:
        return None
    if key in TEXT_FIELDS:
        if len(value) > TEXT_FIELDS[key]:
            raise VenueError(f"Слишком длинно: до {TEXT_FIELDS[key]} символов")
        return value
    if key == "phone":
        if not PHONE_RE.match(value) or len(re.sub(r"\D", "", value)) < 5:
            raise VenueError("Телефон — цифры, например +7 701 123 45 67")
        return value
    if key == "instagram":
        m = INSTAGRAM_RE.match(value)
        if not m:
            raise VenueError("Instagram — имя аккаунта, например @barber_king, или ссылка на него")
        return m.group(1)
    if len(value) > URL_MAX or not URL_RE.match(value):
        raise VenueError("Ссылка должна начинаться с https://")
    return value


def update(club: Club, changes: dict[str, str | None]) -> None:
    """Меняет только присланные поля; пустая строка — убрать поле. Ошибка — ничего не меняется."""
    current = data(club)
    for key, raw in changes.items():
        if key not in FIELDS:
            raise VenueError("Неизвестное поле")
        current[key] = _clean(key, raw)
    club.info = {k: v for k, v in current.items() if v}


def photo_path(club: Club) -> Path | None:
    name = data(club).get("photo")
    return media_dir() / str(club.id) / name if name else None


async def set_photo(club: Club, content: bytes) -> Path | None:
    """Сжимает и сохраняет фото; возвращает прежний файл — удалить после commit."""
    old = photo_path(club)
    try:
        name = await images.save(content, media_dir() / str(club.id), "venue", PHOTO_SIDE)
    except images.ImageError as e:
        raise VenueError(str(e)) from None
    club.info = {**data(club), "photo": name}
    return old if old is not None and old.name != name else None


def remove_photo(club: Club) -> Path | None:
    old = photo_path(club)
    club.info = {k: v for k, v in data(club).items() if k != "photo"} or None
    return old


def editor(club: Club) -> dict:
    """Для формы: значения как есть и адрес фото."""
    d = data(club)
    return {**{k: d.get(k) or "" for k in FIELDS}, "photo_url": public(club)["photo_url"] if d else None,
            "limits": {"address": ADDRESS_MAX, "hours": HOURS_MAX}}


def public(club: Club) -> dict | None:
    """Карточка для гостя: готовые ссылки. None — заведение ничего не заполнило."""
    d = data(club)
    if not d:
        return None
    phone = d.get("phone")
    return {
        "address": d.get("address"),
        "hours": d.get("hours"),
        "phone": phone,
        "phone_url": f"tel:{'+' if phone.startswith('+') else ''}{re.sub(r'[^0-9]', '', phone)}" if phone else None,
        "booking_url": d.get("booking"),
        "map_url": d.get("map"),
        "instagram": d.get("instagram"),
        "instagram_url": f"https://instagram.com/{d['instagram']}" if d.get("instagram") else None,
        "photo_url": f"/media/{club.id}/{d['photo']}" if d.get("photo") else None,
    }
