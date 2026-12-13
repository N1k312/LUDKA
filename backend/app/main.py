import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.registry import registry
from app.db import SessionLocal, engine, get_session
from app.logging_setup import install_redaction, setup_logging
from app.platform_bot.setup import configure_platform_bot
from app.routes import legal, miniapp, platform, platform_api, staff_api, telegram
from app.config import get_settings
from app.services.subscription import refresh_statuses
from app.bots.notify import send_payment_reminders
from app.services.retention import delete_inactive_guests
from app.services.tunnel import watch_tunnel

setup_logging()
logger = logging.getLogger(__name__)


SUBSCRIPTION_CHECK_SECONDS = 600
RETENTION_CHECK_SECONDS = 24 * 3600
RETENTION_FIRST_DELAY_SECONDS = 300  # не в момент запуска: сначала боты и туннель


async def watch_subscriptions() -> None:
    """Раз в 10 минут: статусы подписок по датам и напоминания об оплате (суперадмину и в пульт)."""
    while True:
        try:
            async with SessionLocal() as db:
                await refresh_statuses(db)
                await db.commit()
                await send_payment_reminders(db)
        except Exception:
            logger.exception("Не удалось обновить статусы подписок или напомнить об оплате")
        await asyncio.sleep(SUBSCRIPTION_CHECK_SECONDS)


async def watch_retention() -> None:
    """Раз в сутки: удаление гостей без активности дольше срока хранения (services/retention.py)."""
    await asyncio.sleep(RETENTION_FIRST_DELAY_SECONDS)
    while True:
        try:
            async with SessionLocal() as db:
                await delete_inactive_guests(db)
        except Exception:
            logger.exception("Не удалось удалить неактивных гостей")
        await asyncio.sleep(RETENTION_CHECK_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    install_redaction()  # на случай, если uvicorn пересоздал обработчики
    tasks = [asyncio.create_task(watch_subscriptions()), asyncio.create_task(watch_retention())]
    if get_settings().tunnel_metrics_url:
        # Адрес туннеля неизвестен до первого опроса: боты (и бот платформы) настроятся в нём.
        tasks.append(asyncio.create_task(watch_tunnel(SessionLocal)))
    else:
        try:
            await configure_platform_bot()
        except Exception:
            logger.exception("Не удалось настроить бота платформы")
    yield
    for task in tasks:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    await registry.close()
    await engine.dispose()


app = FastAPI(title="Club Loyalty Games", lifespan=lifespan)
app.include_router(platform.router)  # /tg/platform — раньше /tg/{bot_id}
app.include_router(telegram.router)
app.include_router(legal.router)  # /api/legal/privacy — публичная, раньше /api/*
app.include_router(miniapp.router)
app.include_router(staff_api.router)
app.include_router(platform_api.router)

# Картинки оформления клубов (логотипы). Наружу их пропускает веб-сервер.
Path(get_settings().media_dir).mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=get_settings().media_dir), name="media")


@app.get("/health")
async def health(session: AsyncSession = Depends(get_session)):
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health check: database unavailable")
        return JSONResponse(status_code=503, content={"status": "error", "db": "unavailable"})
    return {"status": "ok", "db": "ok"}
