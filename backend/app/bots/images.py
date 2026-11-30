"""Картинка из сообщения Telegram (фото или файл) — общее для бота клуба и пульта."""

from aiogram.types import Message

from app.services.branding import IMAGE_MAX_BYTES, BrandingError


async def read_image(message: Message) -> bytes:
    """Содержимое картинки. Формат по содержимому проверяет branding.set_image."""
    if message.photo:
        file_id = message.photo[-1].file_id  # самый крупный размер
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        if (message.document.file_size or 0) > IMAGE_MAX_BYTES:
            raise BrandingError("Картинка больше 5 МБ")
        file_id = message.document.file_id
    else:
        raise BrandingError("Нужна картинка JPG, PNG или WebP")
    return (await message.bot.download(file_id)).read()
