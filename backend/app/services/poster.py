"""Постер для ресепшена или кассы: A4, PDF для печати — название, как играть, QR на бота, на русском и казахском.

Монохромный (чёрное на белом): печатается на любом принтере, подходит к строгому виду барбершопа и
кофейни. Тексты — по типу заведения (после визита или по таймеру). Логотип заведения, если он есть, — сверху.

Казахский текст простой; перед массовой печатью его стоит показать носителю языка.
"""

import io
import logging
from dataclasses import dataclass
from pathlib import Path

import segno
from PIL import Image, ImageDraw, ImageFont

from app.models import Club
from app.services import branding
from app.services.business import BusinessType, after_visit, business_type, profile_of, visit_words

logger = logging.getLogger(__name__)

DPI = 300
WIDTH, HEIGHT = 2480, 3508  # A4 при 300 dpi
MARGIN = 190
INK = (17, 17, 17)
MUTED = (110, 110, 110)

# Шрифты с кириллицей и казахскими буквами: DejaVu в контейнере (fonts-dejavu-core), Arial — на Windows.
REGULAR_FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf")
BOLD_FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf")

# Кому показать промокод — по-казахски, в дательном падеже.
KK_STAFF = {
    BusinessType.COMPUTER_CLUB: "әкімшіге",
    BusinessType.COFFEE: "баристаға",
    BusinessType.BARBER: "шеберге немесе әкімшіге",
}


@dataclass(frozen=True)
class PosterText:
    headline: str
    steps: tuple[str, ...]
    footer: str


def texts(club: Club) -> tuple[PosterText, PosterText]:
    """(русский, казахский) — шаги по типу заведения."""
    profile = profile_of(club)
    kk_staff = KK_STAFF[business_type(club.business_type)]
    scan_ru = "Наведите камеру телефона на QR-код"
    scan_kk = "Телефон камерасын QR-кодқа бағыттаңыз"
    open_ru = f"Откройте бот {profile.genitive} и поделитесь номером телефона"
    open_kk = "Ботты ашып, телефон нөміріңізбен бөлісіңіз"
    if after_visit(club):
        v = visit_words(club)
        ru = PosterText(
            f"После {v.gen} — игра с призом",
            (scan_ru, open_ru,
             f"После {v.gen} {v.marker} отметит вас — нажмите «Открыть приложение» и сыграйте",
             f"Выигрыш — промокод: покажите его {profile.staff}"),
            f"Участие бесплатное. Одна игра за {v.acc}. Правила акции — в боте.",
        )
        kk = PosterText(
            f"{v.after_kk} — сыйлықты ойын",
            (scan_kk, open_kk,
             f"{v.after_kk} {v.marker_kk} сізді белгілейді — «Открыть приложение» батырмасын басып, ойнаңыз",
             f"Ұтыс — промокод: оны {kk_staff} көрсетіңіз"),
            f"Қатысу тегін. {v.per_kk} — бір ойын. Акция ережелері — ботта.",
        )
    else:
        ru = PosterText(
            "Сыграйте и выиграйте бонус",
            (scan_ru, open_ru, "Нажмите «Открыть приложение» и выберите игру",
             f"Выигрыш — промокод: покажите его {profile.staff}"),
            "Участие бесплатное. Правила акции — в боте.",
        )
        kk = PosterText(
            "Ойнаңыз да, бонус ұтып алыңыз",
            (scan_kk, open_kk, "«Открыть приложение» батырмасын басып, ойынды таңдаңыз",
             f"Ұтыс — промокод: оны {kk_staff} көрсетіңіз"),
            "Қатысу тегін. Акция ережелері — ботта.",
        )
    return ru, kk


def _font(candidates: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont:
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    logger.warning("Нет шрифта с кириллицей для постера — буквы могут не отобразиться")
    return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if draw.textlength(candidate, font=font) <= width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    return lines + [line] if line else lines


class _Writer:
    def __init__(self, image: Image.Image):
        self.draw = ImageDraw.Draw(image)
        self.y = MARGIN

    def text(self, text: str, font, fill=INK, center=False, gap=0.3, indent=0, width=WIDTH - 2 * MARGIN) -> None:
        size = font.size
        for line in _wrap(self.draw, text, font, width - indent):
            x = (WIDTH - self.draw.textlength(line, font=font)) / 2 if center else MARGIN + indent
            self.draw.text((x, self.y), line, font=font, fill=fill)
            self.y += int(size * 1.25)
        self.y += int(size * gap)

    def steps(self, steps: tuple[str, ...], font, number_font) -> None:
        for i, step in enumerate(steps, 1):
            self.draw.text((MARGIN, self.y), f"{i}.", font=number_font, fill=INK)
            self.text(step, font, indent=int(font.size * 1.6), gap=0.35)

    def rule(self) -> None:
        self.y += 50
        self.draw.line((MARGIN, self.y, WIDTH - MARGIN, self.y), fill=(200, 200, 200), width=4)
        self.y += 90


def render(club: Club, link: str) -> bytes:
    """PDF A4 с QR на ссылку бота. Всё — по данным заведения, ничего не берётся от клиента.

    Если длинное название или логотип не дают уместиться на лист, всё понемногу уменьшается.
    """
    for scale in (1.0, 0.93, 0.86, 0.79, 0.72):
        image, bottom = _layout(club, link, scale)
        if bottom <= HEIGHT - MARGIN // 2:
            break
    else:
        logger.warning("Постер заведения %s не уместился на A4 (%s px)", club.id, bottom)
    out = io.BytesIO()
    image.save(out, "PDF", resolution=DPI)
    return out.getvalue()


def _layout(club: Club, link: str, scale: float) -> tuple[Image.Image, int]:
    def size(px: int) -> int:
        return int(px * scale)

    image = Image.new("RGB", (WIDTH, HEIGHT), "white")
    w = _Writer(image)
    title, headline = _font(BOLD_FONTS, size(160)), _font(BOLD_FONTS, size(100))
    body, small = _font(REGULAR_FONTS, size(74)), _font(REGULAR_FONTS, size(54))
    number, sub = _font(BOLD_FONTS, size(74)), _font(BOLD_FONTS, size(80))
    kk_body, kk_number = _font(REGULAR_FONTS, size(62)), _font(BOLD_FONTS, size(62))
    ru, kk = texts(club)

    logo = branding.image_path(club, "logo")
    if logo is not None and logo.exists():
        try:
            with Image.open(logo) as source:
                mark = source.convert("RGBA")
                mark.thumbnail((size(360), size(360)))
                image.paste(mark, ((WIDTH - mark.width) // 2, w.y), mark)
                w.y += mark.height + 50
        except OSError:  # битый файл логотипа — постер всё равно нужен
            logger.warning("Не удалось открыть логотип заведения %s для постера", club.id)

    w.text(club.name, title, center=True, gap=0.2)
    w.text(ru.headline, headline, center=True, gap=0.6)

    buffer = io.BytesIO()
    segno.make(link, error="m").save(buffer, kind="png", scale=1, border=2)
    buffer.seek(0)
    side = size(1200)
    with Image.open(buffer) as raw:
        code = raw.convert("RGB").resize((side, side), Image.Resampling.NEAREST)
    image.paste(code, ((WIDTH - side) // 2, w.y))
    w.y += side + 40
    w.text(link.removeprefix("https://"), small, fill=MUTED, center=True, gap=0.6)

    w.steps(ru.steps, body, number)
    w.text(ru.footer, small, fill=MUTED, gap=0.2)
    w.rule()
    w.text(kk.headline, sub, gap=0.5)
    w.steps(kk.steps, kk_body, kk_number)
    w.text(kk.footer, small, fill=MUTED, gap=0.2)
    return image, w.y
