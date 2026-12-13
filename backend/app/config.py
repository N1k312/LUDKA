import time
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# .env лежит в корне репозитория; в Docker переменные приходят из окружения.
ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
# Метка запуска API — версия в адресе Mini App (&v=…). Каждая выкладка меняет адрес кнопок,
# и Telegram (особенно на компьютере) не может открыть старую сохранённую копию страницы.
STARTED_AT = str(int(time.time()))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV_FILE, extra="ignore")

    database_url: str
    encryption_key: SecretStr
    public_base_url: str = "http://localhost:8000"
    # Адрес Mini App; по умолчанию — /app/ на том же домене.
    miniapp_url: str | None = None
    env: str = "dev"
    # Бот платформы: через него владелец подключает клубы без консоли.
    platform_bot_token: SecretStr | None = None
    # Картинки оформления клубов (логотипы); раздаются по /media/...
    media_dir: str = str(Path(__file__).resolve().parents[1] / "media")
    # Только для разработки: токен тестового бота для команды connect-bot.
    test_bot_token: SecretStr | None = None

    @property
    def base_url(self) -> str:
        return self.public_base_url.rstrip("/")

    # Запуск на своём компьютере: адрес quick-туннеля cloudflared берётся из его
    # метрик (/quicktunnel), и при смене адреса боты перенастраиваются сами.
    tunnel_metrics_url: str | None = None
    # Те же метрики, видимые с компьютера (для команд app.cli): порт проброшен в compose.server.yml.
    tunnel_local_metrics_url: str = "http://127.0.0.1:2000"

    # Владельцы платформы: Telegram id через запятую. Во всех ботах клубов
    # у них максимальные права: назначают суперадминов и любых сотрудников.
    platform_owner_ids: str = ""

    @property
    def owner_ids(self) -> set[int]:
        return {int(x) for x in self.platform_owner_ids.replace(" ", "").split(",") if x}

    # Персональные данные (закон РК № 94-V): гость без активности дольше этого срока удаляется
    # (services/retention.py, раз в сутки). 730 дней — 24 месяца, решение владельца 2026-12-13.
    guest_retention_days: int = 730
    # Оператор персональных данных для публичной политики (/api/legal/privacy): ФИО или ИП/ТОО и контакт
    # для обращений гостей (e-mail или Telegram). Пусто — в политике «оператор платформы» без имени.
    operator_name: str = ""
    operator_contact: str = ""

    # Сколько секунд initData из Mini App считается свежим.
    init_data_max_age_seconds: int = 24 * 3600

    # Версия в адресе Mini App; None — метка запуска API, "" — без версии (тесты).
    webapp_version: str | None = None

    @property
    def version_param(self) -> str:
        version = STARTED_AT if self.webapp_version is None else self.webapp_version
        return f"&v={version}" if version else ""

    @property
    def webapp_url(self) -> str:
        return self.miniapp_url or f"{self.base_url}/app/"

    def webapp_url_for(self, bot_id: int) -> str:
        """Mini App общий для всех клубов; по ?bot= он узнаёт, через какого бота открыт.

        Подделать параметр бесполезно: initData проверяется токеном именно этого бота.
        """
        return f"{self.webapp_url}?bot={bot_id}{self.version_param}"

    @property
    def platform_webapp_url(self) -> str:
        """Пульт в Mini App: initData подписан токеном бота платформы (routes/platform_auth.py)."""
        return f"{self.webapp_url}?platform=1{self.version_param}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
