"""Оформление клуба: палитра, префикс промокодов, логотип. Меняют сотрудники клуба и владелец платформы.

Хранится в clubs.branding (JSONB). Пустое поле — оформление по умолчанию, как было раньше.
Картинки (логотип) лежат на сервере в MEDIA_DIR/<club_id>/ и раздаются по /media/...
Ссылки на файлы Telegram не используются: в них есть токен бота.
"""

import hashlib
import re
from pathlib import Path

from app.config import get_settings
from app.models import Club
from app.services import business

DEFAULT_PALETTE = "classic"
DEFAULT_CODE_PREFIX = "GG"
IMAGE_MAX_BYTES = 5 * 1024 * 1024
IMAGE_KINDS = ("logo",)

# Вопросы и подсказки — общие для бота клуба и пульта.
PREFIX_ASK = (
    "🏷 Отправьте префикс промокодов — 2–4 латинские буквы, например <code>CA</code>.\n\n"
    "Уже выданные коды не меняются и продолжают гаситься: при ручном вводе "
    "старого кода админ вводит его целиком, с прежним префиксом."
)
LOGO_ASK = (
    "🖼 Логотип: отправьте картинку фото или файлом (JPG, PNG, до 5 МБ). "
    "Квадратный, лучше на прозрачном или однотонном фоне — он показывается в шапке Mini App."
)
RESET_ASK = "Сбросить палитру и логотип к стандартным? Префикс промокодов и своё оформление останутся."
RESET_ALL_ASK = ("Сбросить всё оформление к стандартному: палитру, логотип, свой фон, цвета, шрифт и картинки игр, "
                 "в том числе черновик? Префикс промокодов и картинки призов останутся.")

# accent — кнопки и выделения; wheel — сектора по кругу; empty — пустой сектор; rim — обод колеса.
PALETTES: dict[str, dict] = {
    "classic": {"title": "Классика", "accent": "#7c5cff", "empty": "#5b6475", "rim": "#232733",
                "wheel": ["#7c5cff", "#ff5c8a", "#ffb03b", "#2ec4b6", "#4d8cff", "#ff7a45", "#a35cff", "#22c55e"]},
    "neon": {"title": "Неон", "accent": "#00d4ff", "empty": "#3a3f55", "rim": "#0d0f1a",
             "wheel": ["#00d4ff", "#ff2bd6", "#7cff4f", "#ffe600", "#7a5cff", "#ff6b2b"]},
    "sunset": {"title": "Закат", "accent": "#ff6b35", "empty": "#6d597a", "rim": "#2b1b2e",
               "wheel": ["#ff6b35", "#f7c548", "#e84855", "#f49d37", "#c2185b", "#ff9f80"]},
    "ocean": {"title": "Океан", "accent": "#1e88e5", "empty": "#546e7a", "rim": "#0f2233",
              "wheel": ["#1e88e5", "#00acc1", "#3949ab", "#26a69a", "#4fc3f7", "#5c6bc0"]},
    "forest": {"title": "Лес", "accent": "#2e7d32", "empty": "#6d6d5f", "rim": "#1b2a1c",
               "wheel": ["#2e7d32", "#66bb6a", "#00796b", "#c0ca33", "#8d6e63", "#43a047"]},
    "gold": {"title": "Золото", "accent": "#c9a227", "empty": "#4a4a4a", "rim": "#111111",
             "wheel": ["#c9a227", "#2b2b2b", "#e0b84c", "#3d3d3d", "#a8841a", "#575757"]},
}

PREFIX_RE = re.compile(r"^[A-Z]{2,4}$")


class BrandingError(ValueError):
    """Понятная причина отказа для ответа владельцу."""


def data(club: Club) -> dict:
    return dict(club.branding or {})


def code_prefix(club: Club) -> str:
    return data(club).get("code_prefix") or DEFAULT_CODE_PREFIX


def save(club: Club, updated: dict) -> None:
    # Новый словарь, чтобы SQLAlchemy увидел изменение JSONB.
    club.branding = {k: v for k, v in updated.items() if v not in (None, "", {})} or None


def set_palette(club: Club, key: str) -> None:
    if key not in PALETTES:
        raise BrandingError("Такой палитры нет")
    save(club, {**data(club), "palette": key})


def can_choose_style(club: Club) -> bool:
    return business.profile_of(club).style_choice


def set_style(club: Club, key: str) -> None:
    """Вид Mini App («Минимализм» или «Плитка») — только там, где тип заведения разрешает выбор."""
    if not can_choose_style(club):
        raise BrandingError("Вид этого заведения выбрать нельзя")
    if key not in business.STYLES:
        raise BrandingError("Такого вида нет")
    save(club, {**data(club), "style": key})


STYLE_ASK = (
    "🧩 <b>Вид Mini App</b>\n\n"
    "«Плитка» — тёмные карточки игр с цветом палитры.\n"
    "«Минимализм» — чёрный фон, игры списком, белые кнопки (палитра в нём не нужна).\n\n"
    "Выберите:"
)


def set_code_prefix(club: Club, prefix: str) -> None:
    prefix = prefix.strip().upper()
    if not PREFIX_RE.match(prefix):
        raise BrandingError("Префикс — от 2 до 4 латинских букв, например CA")
    save(club, {**data(club), "code_prefix": prefix})


def media_dir() -> Path:
    return Path(get_settings().media_dir)


def image_path(club: Club, kind: str) -> Path | None:
    name = data(club).get(kind)
    return media_dir() / str(club.id) / name if name else None


def image_url(club: Club, kind: str) -> str | None:
    name = data(club).get(kind)
    return f"/media/{club.id}/{name}" if name else None


def _image_extension(content: bytes) -> str:
    if content.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    raise BrandingError("Нужна картинка JPG, PNG или WebP")


def set_image(club: Club, kind: str, content: bytes) -> Path:
    """Сохраняет логотип; прежний файл удаляется."""
    if kind not in IMAGE_KINDS:
        raise BrandingError("Неизвестная картинка")
    if len(content) > IMAGE_MAX_BYTES:
        raise BrandingError("Картинка больше 5 МБ")
    ext = _image_extension(content)
    folder = media_dir() / str(club.id)
    folder.mkdir(parents=True, exist_ok=True)
    old = image_path(club, kind)
    name = f"{kind}-{hashlib.sha256(content).hexdigest()[:12]}.{ext}"
    (folder / name).write_bytes(content)
    if old is not None and old.name != name:
        old.unlink(missing_ok=True)
    save(club, {**data(club), kind: name})
    return folder / name


def reset(club: Club, everything: bool = False) -> None:
    """Сбрасывает палитру и логотип; everything — ещё и своё оформление с черновиком
    (файлы картинок убирает custom_branding.cleanup_files после commit).

    Префикс кодов остаётся: иначе ручной ввод старых кодов без префикса сломается.
    """
    for kind in IMAGE_KINDS:
        path = image_path(club, kind)
        if path is not None:
            path.unlink(missing_ok=True)
    keep = ("code_prefix",) if everything else ("code_prefix", "custom", "draft")
    save(club, {k: v for k, v in data(club).items() if k in keep})


MINIMAL_COLORS = "Цвета: чёрный фон и белые кнопки (вид «Минимализм», палитра не нужна)"


def palette_matters(club: Club) -> bool:
    """В «Минимализме» (барбершоп, кофейня) цвета Mini App постоянные — палитра ни на что не влияет."""
    return business.style(club) != "minimal"


def summary(club: Club) -> list[str]:
    """Строки для экрана «Оформление» в боте клуба и пульте (HTML)."""
    prefix = code_prefix(club)
    colors = (MINIMAL_COLORS if not palette_matters(club)
              else f"Палитра: {PALETTES[resolved(club)['palette']]['title']}")
    view = ([f"Вид: {business.STYLE_TITLES[business.style(club)]}"] if can_choose_style(club) else [])
    return [
        *view,
        colors,
        f"Префикс промокодов: {prefix} (новые коды: <code>{prefix}-XXXXXX</code>)",
        f"Логотип: {'есть' if image_path(club, 'logo') else 'нет'}",
    ]


def resolved(club: Club) -> dict:
    """Оформление для Mini App со значениями по умолчанию."""
    b = data(club)
    palette_key = b.get("palette") if b.get("palette") in PALETTES else DEFAULT_PALETTE
    palette = PALETTES[palette_key]
    return {
        "palette": palette_key,
        "accent": palette["accent"],
        "wheel": palette["wheel"],
        "empty": palette["empty"],
        "rim": palette["rim"],
        "code_prefix": b.get("code_prefix") or DEFAULT_CODE_PREFIX,
        "logo_url": image_url(club, "logo"),
        "customized": any(b.get(k) for k in ("palette", "code_prefix", "logo", "custom")),
        # Надписи колеса и своих текстов больше нет; поля нужны Mini App, открытому до обновления.
        "hub_label": "",
        "texts": {"win": None, "lose": None},
    }
