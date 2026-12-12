"""Вход в Mini App из бота-пульта: initData подписан токеном бота платформы (PLATFORM_BOT_TOKEN).

Заголовки: Authorization: tma <initData> и X-Platform: 1 (вместо X-Bot-Id). Пускаем только
владельцев платформы (PLATFORM_OWNER_IDS); остальным — 403. Заведение для разделов админ-панели
(/api/admin/*) выбирается заголовком X-Club-Id — это можно только владельцу платформы, ему и так
доступны все заведения.
"""

from datetime import UTC, datetime

from aiogram.utils.web_app import WebAppUser, safe_parse_webapp_init_data

from app.config import get_settings
from app.platform_bot.setup import platform_token
from app.routes.miniapp import UNAUTHORIZED, api_error
from app.services.staff import is_platform_owner


def platform_user(authorization: str | None) -> WebAppUser:
    token = platform_token()
    if token is None or not authorization or not authorization.startswith("tma "):
        raise api_error(401, *UNAUTHORIZED)
    try:
        data = safe_parse_webapp_init_data(token, authorization.removeprefix("tma "))
    except ValueError:
        raise api_error(401, *UNAUTHORIZED) from None
    age = (datetime.now(UTC) - data.auth_date).total_seconds()
    if data.user is None or age > get_settings().init_data_max_age_seconds:
        raise api_error(401, "session_expired", "Сессия устарела — откройте пульт из бота заново")
    if not is_platform_owner(data.user.id):
        raise api_error(403, "forbidden", "Пульт — только для владельца платформы")
    return data.user
