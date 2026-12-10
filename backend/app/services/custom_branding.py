"""Своё оформление клуба: фон, цвета, шрифт, картинки игр. Меняют суперадмин клуба и владелец платформы.

Хранится внутри clubs.branding:
  "custom": {...}              — опубликовано, видят гости
  "draft": {"custom": {...}}   — черновик, видит только редактор в предпросмотре (?preview=1)
Файлы лишних картинок удаляет cleanup_files — вызывать ПОСЛЕ commit, чтобы откат не оставил
оформление без картинок.

Цвета проверяются: фон — тёмный (интерфейс и текст светлые), цвет кнопок — заметный на фоне,
текст на кнопке сам становится тёмным или белым. Свой CSS и HTML не принимаются.
"""

import re

from app.models import Club
from app.services import branding, business, images
from app.services.branding import BrandingError

BASE_BG = "#090a10"
# ключ → (название, наибольшая сторона в точках)
IMAGES: dict[str, tuple[str, int]] = {
    "card_wheel": ("Карточка «Колесо»", 256),
    "card_cups": ("Карточка «Стаканчики»", 256),
    "card_case": ("Карточка «Кейс»", 256),
    "cup": ("Стаканчик", 400),
    "case": ("Кейс", 640),
    "hub": ("Центр колеса", 256),
}
# В «Минимализме» (барбершоп, кофейня) фон и обод постоянные, кейс показан подарком, а игры —
# списком со значками: эти настройки там ни на что не влияют, и в боте их не показываем.
MINIMAL_IMAGES = ("cup", "hub")


def minimal(club: Club) -> bool:
    return business.style(club) == "minimal"


def images_for(club: Club) -> dict[str, tuple[str, int]]:
    """Картинки, которые видны гостю в виде этого заведения."""
    return {k: v for k, v in IMAGES.items() if k in MINIMAL_IMAGES} if minimal(club) else IMAGES


BG_IMAGE = "bg_image"
BG_SIDE = 1600
IMAGE_KEYS = (BG_IMAGE, *IMAGES)
COLORS = {"accent": "Цвет кнопок", "rim": "Обод колеса"}
FONTS = {"russo": "Russo One — игровой", "play": "Play — строгий", "unbounded": "Unbounded — широкий"}
HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


# --- Цвета -----------------------------------------------------------------------------------


def parse_color(text: str) -> str:
    match = HEX_RE.match(text.strip())
    if not match:
        raise BrandingError("Цвет — в виде #1a0b2e (решётка и 6 знаков: цифры и буквы a–f)")
    value = match.group(1).lower()
    return "#" + ("".join(ch * 2 for ch in value) if len(value) == 3 else value)


def luminance(color: str) -> float:
    def channel(raw: str) -> float:
        c = int(raw, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(color[1:3]) + 0.7152 * channel(color[3:5]) + 0.0722 * channel(color[5:7])


def contrast(a: str, b: str) -> float:
    """Контраст по WCAG: от 1 (не отличить) до 21."""
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def parse_accent(text: str) -> str:
    color = parse_color(text)
    if contrast(color, BASE_BG) < 3:
        raise BrandingError("Цвет слишком тёмный: кнопки сольются с фоном. Выберите светлее или ярче")
    return color


def parse_rim(text: str) -> str:
    return parse_color(text)


def parse_background(text: str) -> tuple[str, str | None]:
    """Один цвет или два через пробел — плавный переход сверху вниз."""
    parts = text.split()
    if not 1 <= len(parts) <= 2:
        raise BrandingError("Отправьте один цвет или два через пробел, например #1a0b2e #0b1a2e")
    colors = [parse_color(p) for p in parts]
    if any(contrast("#ffffff", c) < 9 for c in colors):
        raise BrandingError("Фон слишком светлый: белый текст не будет видно. Выберите темнее")
    return colors[0], colors[1] if len(colors) == 2 else None


def text_on(color: str) -> str:
    return "#ffffff" if contrast("#ffffff", color) >= contrast("#10121a", color) else "#10121a"


# --- Черновик и публикация -------------------------------------------------------------------


def published(club: Club) -> dict:
    return dict(branding.data(club).get("custom") or {})


def draft(club: Club) -> dict | None:
    """Черновик или None, если его нет. Пустой словарь — «убрать всё своё оформление»."""
    raw = branding.data(club).get("draft")
    return dict(raw.get("custom") or {}) if raw else None


def editing(club: Club) -> dict:
    current = draft(club)
    return published(club) if current is None else current


def _save_draft(club: Club, values: dict) -> None:
    values = {k: v for k, v in values.items() if v}
    data = branding.data(club)
    # Черновик, который ничего не меняет, не нужен.
    data["draft"] = None if values == published(club) else {"custom": values}
    branding.save(club, data)


def set_values(club: Club, **values: str | None) -> None:
    """Меняет черновик; None убирает значение."""
    _save_draft(club, {**editing(club), **values})


def set_color(club: Club, key: str, text: str) -> None:
    parse = {"accent": parse_accent, "rim": parse_rim}.get(key)
    if parse is None:
        raise BrandingError("Неизвестный цвет")
    set_values(club, **{key: parse(text)})


def set_background_color(club: Club, text: str) -> None:
    """Цвет заменяет картинку фона."""
    first, second = parse_background(text)
    set_values(club, bg_color=first, bg_color2=second, **{BG_IMAGE: None})


def set_font(club: Club, key: str) -> None:
    if key != "default" and key not in FONTS:
        raise BrandingError("Такого шрифта нет")
    set_values(club, font=None if key == "default" else key)


async def set_image(club: Club, key: str, content: bytes) -> None:
    if key not in IMAGE_KEYS:
        raise BrandingError("Неизвестная картинка")
    side = BG_SIDE if key == BG_IMAGE else IMAGES[key][1]
    try:
        name = await images.save(content, branding.media_dir() / str(club.id), key, side)
    except images.ImageError as e:
        raise BrandingError(str(e)) from e
    set_values(club, **{key: name})


def remove(club: Club, key: str) -> None:
    if key == "background":
        set_values(club, bg_color=None, bg_color2=None, **{BG_IMAGE: None})
    elif key in COLORS or key in IMAGES:
        set_values(club, **{key: None})
    else:
        raise BrandingError("Неизвестная настройка")


def publish(club: Club) -> bool:
    """False — публиковать нечего."""
    values = draft(club)
    if values is None:
        return False
    data = branding.data(club)
    data["custom"], data["draft"] = values, None
    branding.save(club, data)
    return True


def discard(club: Club) -> bool:
    if draft(club) is None:
        return False
    branding.save(club, {**branding.data(club), "draft": None})
    return True


def cleanup_files(club: Club) -> None:
    """Удаляет картинки оформления, которых нет ни в опубликованном, ни в черновике.

    Логотип и картинки призов не трогает.
    """
    used = {values.get(key) for values in (published(club), draft(club) or {}) for key in IMAGE_KEYS}
    folder = branding.media_dir() / str(club.id)
    for path in folder.glob("*.webp") if folder.exists() else ():
        if path.name.rsplit("-", 1)[0] in IMAGE_KEYS and path.name not in used:
            path.unlink(missing_ok=True)


# --- Как показать ----------------------------------------------------------------------------


def resolved(club: Club, preview: bool = False) -> dict:
    """Для Mini App. Незаданное — None: Mini App берёт стандартное."""
    v = editing(club) if preview else published(club)

    def url(key: str) -> str | None:
        return f"/media/{club.id}/{v[key]}" if v.get(key) else None

    accent = v.get("accent")
    return {
        "accent": accent,
        "accent_text": text_on(accent) if accent else None,
        "rim": v.get("rim"),
        "font": v.get("font"),
        "background": {"color": v.get("bg_color"), "color2": v.get("bg_color2"), "image_url": url(BG_IMAGE)},
        "images": {key: url(key) for key in IMAGES},
    }


def summary(club: Club) -> list[str]:
    v = editing(club)
    if v.get(BG_IMAGE):
        background = "картинка"
    elif v.get("bg_color"):
        background = v["bg_color"] + (f" → {v['bg_color2']}" if v.get("bg_color2") else "")
    else:
        background = "стандартный"
    images = images_for(club)
    count = sum(1 for key in images if v.get(key))
    font = f"Шрифт: {FONTS.get(v.get('font'), 'стандартный')}"
    pictures = f"Картинки игр: {count} из {len(images)}"
    if minimal(club):
        return [f"Цвет кнопок: {v.get('accent') or 'белый'}", font, pictures]
    return [
        f"Фон: {background}",
        f"Цвет кнопок: {v.get('accent') or 'из палитры'}",
        f"Обод колеса: {v.get('rim') or 'из палитры'}",
        font,
        pictures,
    ]
