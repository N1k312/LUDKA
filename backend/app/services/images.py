"""Проверка и сжатие картинок клуба (Pillow).

Картинка всегда перекодируется в WebP: остаются только пиксели, без метаданных и посторонних
данных в файле. SVG и анимация не принимаются (из анимации берётся первый кадр).
"""

import asyncio
import hashlib
import warnings
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000
MIN_SIDE = 32
FORMATS = ("JPEG", "PNG", "WEBP")
QUALITY = 82


class ImageError(ValueError):
    """Понятная причина отказа."""


def compress(content: bytes, max_side: int) -> bytes:
    if len(content) > MAX_BYTES:
        raise ImageError("Картинка больше 5 МБ")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(BytesIO(content), formats=FORMATS)
        # Размер известен из заголовка: огромную картинку отклоняем, не распаковывая.
        width, height = image.size
        if width * height > MAX_PIXELS:
            raise ImageError("Картинка слишком большая: до 40 мегапикселей")
        if min(width, height) < MIN_SIDE:
            raise ImageError(f"Картинка слишком маленькая: от {MIN_SIDE}×{MIN_SIDE} точек")
        image.load()
        image = ImageOps.exif_transpose(image)
        image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info else "RGB")
        image.thumbnail((max_side, max_side))
        out = BytesIO()
        image.save(out, "WEBP", quality=QUALITY, method=4)
    except ImageError:
        raise
    except Exception as e:  # повреждённый файл или не картинка: Pillow бросает разные ошибки
        raise ImageError("Нужна картинка JPG, PNG или WebP") from e
    return out.getvalue()


async def save(content: bytes, folder: Path, kind: str, max_side: int) -> str:
    """Сжимает (в отдельном потоке, чтобы не держать API) и сохраняет; возвращает имя файла."""
    packed = await asyncio.to_thread(compress, content, max_side)
    name = f"{kind}-{hashlib.sha256(packed).hexdigest()[:16]}.webp"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(packed)
    return name
