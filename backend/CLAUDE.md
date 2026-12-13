# backend — FastAPI + aiogram

Перед работой: [../docs/architecture.md](../docs/architecture.md), для ботов — [../docs/bots.md](../docs/bots.md), для тестов — [../docs/testing.md](../docs/testing.md).

## Где что

| Путь | Что |
| --- | --- |
| `app/main.py` | приложение, роутеры, `/media`, фоновые задачи |
| `app/config.py` | настройки из `.env` (`get_settings()`); в тестах меняются через `monkeypatch.setattr(get_settings(), …)` |
| `app/models.py` | все таблицы, `MAX_BIGINT` |
| `app/routes/` | `telegram.py` (вебхуки клубов), `platform.py` (вебхук пульта), `miniapp.py` (`/api/*`), `staff_api.py` (`/api/admin/*` — вся админ-панель в Mini App: касса, гости, игры и призы, сотрудники, оформление, карточка заведения), `platform_api.py` + `platform_auth.py` (`/api/platform/*` — пульт в Mini App), `legal.py` (публичная политика `/api/legal/privacy`) |
| `app/bots/` | `handlers.py` гость, `admin.py` админ-панель, `prize_editor.py` «🎮 Игры и призы», `branding_editor.py` «🎨 Оформление», `custom_editor.py` «✨ Своё оформление», `images.py` картинка из сообщения, `setup.py` подключение/настройка бота, `registry.py` кэш `Bot`, `notify.py` сообщения вне диалога, `dispatcher.py` порядок роутеров |
| `app/platform_bot/` | пульт: `handlers.py`, `setup.py` (вебхук, секрет), `dispatcher.py` |
| `app/services/` | логика без Telegram: `wheel` (все три игры: `play`, лимиты, `GAMES`), `prizes` (редактор призов, редкость), `clubs` (клубы, настройки игр), `codes`, `redemption`, `guests`, `guest_list`, `visits` (игра после визита/покупки: QR гостя, попытки), `forget` (`/forget` и «Мои данные»), `staff`, `subscription`, `branding`, `custom_branding` (своё оформление), `images` (сжатие картинок), `stats`, `tunnel`, `qr`, `poster` (постер A4 в PDF), `launch` («Готово к запуску» в карточке пульта), `venue` (карточка заведения для гостя), `invites` (приглашение сотрудника ссылкой), `retention` (автоудаление неактивных гостей), `legal` (шаблон правил, политика данных) |
| `app/cli.py` | консольные команды владельца платформы (`python -m app.cli --help`) — запасной путь, призы и лимит общие для всех игр |
| `migrations/versions/` | миграции Alembic |
| `tests/`, `tests/audit/` | тесты (см. docs/testing.md) |

## Соглашения

- Бизнес-логика — в `services/`, обработчики Telegram и роуты только вызывают её и форматируют ответ.
- Ответы ботов — HTML (`parse_mode` по умолчанию), пользовательские строки — `html.quote`.
- Даты в базе — UTC, в сообщениях — часовой пояс клуба (`bots/notify.py::local_datetime`).
- Новые `callback_data`: префиксы `p:` (пульт, `Nav`), `g:` (гости), `pz:` (игры и призы клуба), `br:` (оформление клуба), `cu:` (своё оформление), `redeem:`, `v:` (визит или покупка гостя), `staff:rm:`, `admin:`, `consent:`, `guest:` — ≤ 64 байт.
- Призы и лимит — общие для всех игр клуба (`clubs.active_prizes`, `clubs.cooldown_seconds`); `GameType` нужен только для выключателя игры и записи `plays`.
- Ошибки Telegram после записи в базу не должны откатывать запись: `await db.commit()` до ответа или `suppress(TelegramAPIError)`.
- Venv: `.venv/Scripts/python` (Windows). Вывод тестов — с `PYTHONIOENCODING=utf-8`.
