# Платформа мини-игр лояльности для заведений: ПК-клубы, барбершопы, кофейни

У каждого заведения свой Telegram-бот с Mini App: гости бесплатно играют в колесо, стаканчики и кейс («Подарок») и выигрывают бонусы заведения по промокоду. Всё делается в Mini App: сотрудник гасит код и настраивает игры, призы, сотрудников и оформление во вкладке «Админ», владелец платформы управляет всеми заведениями в пульте (Mini App из бота-пульта). Команды ботов остались запасным путём.

Как гость получает попытку, зависит от типа заведения: в ПК-клубе — раз в N дней, в барбершопе — после визита (мастер сканирует QR гостя), в кофейне — после покупки (бариста сканирует QR гостя). В коде заведение по-прежнему называется `club`.

Требования — [requirments.md](requirments.md), план работ — [plan.md](plan.md), подключение заведения — [deploy/connect-club.md](../deploy/connect-club.md), руководство для заведений — [club-guide.md](club-guide.md), памятка мастерам — [barber-guide.md](barber-guide.md), документация для разработки — [architecture.md](architecture.md) и остальные файлы этой папки, путеводитель по коду — [code-guide.md](code-guide.md).

## Структура

| Папка | Что внутри |
| --- | --- |
| `backend/` | FastAPI, боты aiogram (боты клубов и пульт), работа с базой, тесты |
| `miniapp/` | Mini App на React + Vite + TypeScript: лобби игр, колесо, стаканчики, кейс, экран «после визита/покупки» с QR гостя, призы, «Ещё» (карточка заведения, правила, мои данные), вкладка «Админ» для сотрудников, пульт владельца |
| `deploy/` | Рабочий запуск на своём компьютере: Caddy, туннель, бэкапы |
| `docs/` | Этот файл, требования, план, архитектура, модель данных, боты, безопасность, эксплуатация, тесты, решения, руководства для заведений |

## Первый запуск

1. Запустить Docker Desktop.
2. Скопировать `.env.example` в `.env` и заполнить пароль базы и `ENCRYPTION_KEY` (команда генерации ключа — в самом файле).

## Запуск всего проекта

```bash
docker compose up -d --build
```

Проверка: http://127.0.0.1:8000/health должен вернуть `{"status":"ok","db":"ok"}`. Документация API: http://127.0.0.1:8000/docs.

Остановить:

```bash
docker compose down
```

## Разработка бэкенда без Docker

База всё равно запускается в Docker:

```bash
docker compose up -d db
```

Окружение Python (один раз):

```bash
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

Тесты и линтер (подробно — [docs/testing.md](testing.md)):

```bash
cd backend
set PYTHONIOENCODING=utf-8
.venv\Scripts\python -m pytest -q -p no:cacheprovider -p no:logging --tb=line
```

```bash
cd backend
.venv\Scripts\python -m pyflakes app tests
```

API с автоперезагрузкой при изменении кода:

```bash
cd backend
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Тесты используют отдельную базу `<имя>_test`, она пересоздаётся при каждом запуске, данные разработки не трогаются.

## Миграции и тестовые данные

Применить миграции (в Docker это происходит автоматически при старте `api`):

```bash
cd backend
.venv\Scripts\alembic upgrade head
```

После изменения моделей в `app/models.py` создать новую миграцию:

```bash
cd backend
.venv\Scripts\alembic revision --autogenerate -m "что изменилось"
```

Создать клуб-пилот с колесом и призами (повторный запуск ничего не дублирует; стаканчики и кейс включаются в боте после добавления призов):

```bash
cd backend
.venv\Scripts\python -m app.seed
```

## Mini App

Зависимости (один раз):

```bash
cd miniapp
npm install
```

Dev-сервер с горячей перезагрузкой: http://127.0.0.1:5173/app/. Он же проксирует `/api`, `/tg`, `/health` и `/media` в бэкенд на порту 8000.

```bash
cd miniapp
npm run dev
```

Без Telegram интерфейс открывается только в мок-режиме с тестовыми данными всех трёх игр: `/app/?mock`, а также `?mock=unregistered`, `=unavailable`, `=cooldown`, `=slow`, `=offline`; оформление клуба — `&brand=neon|sunset|ocean|forest|gold`, логотип — `&logo`, своё оформление — `&custom`; тип заведения — `&kind=coffee|barber` (экран «после визита/покупки», `&visit=credit` — попытка есть, `&visit=later` — «отметят» через 6 секунд), вид — `&style=minimal|tiles`; вкладки — `&tab=prizes|more|admin`; сотрудник — `&staff` (`&staff=owner` — суперадмин); пульт — `?mock&platform&staff=owner`. Полный список — `miniapp/CLAUDE.md`. В production-сборку мок не попадает.

Сборка (проверка типов + `dist/`):

```bash
cd miniapp
npm run build
```

## Бот и Mini App в Telegram при разработке

Telegram требует HTTPS и для вебхуков, и для Mini App, поэтому наружу открывается dev-сервер Mini App туннелем cloudflared, а он передаёт API и вебхуки в бэкенд.

1. Запустить бэкенд (`docker compose up -d --build`), Mini App (`npm run dev` в `miniapp`) и туннель:

   ```bash
   cloudflared tunnel --url http://127.0.0.1:5173
   ```

2. Скопировать адрес вида `https://….trycloudflare.com` из вывода в `PUBLIC_BASE_URL` в `.env` и пересоздать API:

   ```bash
   docker compose up -d
   ```

3. Первый раз — подключить бота к клубу (токен берётся из `TEST_BOT_TOKEN`):

   ```bash
   cd backend
   .venv\Scripts\python -m app.cli connect-bot --club-id 1
   ```

   При следующих запусках адрес туннеля меняется — достаточно перенастроить вебхуки и кнопку Mini App:

   ```bash
   cd backend
   .venv\Scripts\python -m app.cli refresh-webhooks
   ```

Остальные консольные команды (запасной путь, обычно всё делается в пульте в Mini App): `.venv\Scripts\python -m app.cli --help`.

## Рабочий запуск на своём компьютере (без VPS и домена)

Компьютер (ваш или ПК в клубе) работает как сервер. Всё поднимается одной командой:

| Сервис | Что делает |
| --- | --- |
| `db` | PostgreSQL |
| `api` | FastAPI + боты всех клубов |
| `web` | Caddy: собранный Mini App на `/app/`, проксирует `/api`, `/tg`, `/health`, `/media` в `api` |
| `tunnel` | cloudflared: публичный HTTPS-адрес `https://….trycloudflare.com` |
| `backup` | Бэкап базы и картинок клубов сразу при старте и затем раз в сутки в `BACKUP_DIR` |

```bash
docker compose -f docker-compose.yml -f deploy/compose.server.yml up -d --build
```

**Адрес туннеля меняется при каждом перезапуске** — это нормально: API раз в минуту спрашивает его у cloudflared и при смене сам перенастраивает вебхуки и кнопку «Открыть приложение» у всех ботов (в логах `api`: «Новый адрес туннеля», затем «Все боты перенастроены»). Новый адрес выдерживается 90 секунд, чтобы Telegram успел его увидеть, поэтому после включения компьютера боты начинают отвечать примерно через 2 минуты; сообщения за это время не теряются. QR-коды у кассы ведут на `t.me/<бот>` и не меняются. Кнопки «Открыть приложение» в *старых* сообщениях бота после смены адреса не откроются — гостю достаточно нажать кнопку «Открыть приложение» у поля ввода или отправить `/start`. После каждой выкладки адрес Mini App получает новую метку версии (`&v=…`), поэтому Telegram не показывает старую сохранённую страницу.

Статус и логи:

```bash
docker compose -f docker-compose.yml -f deploy/compose.server.yml ps
```

```bash
docker compose -f docker-compose.yml -f deploy/compose.server.yml logs -f api
```

Остановить:

```bash
docker compose -f docker-compose.yml -f deploy/compose.server.yml down
```

### Чтобы платформа работала сама

1. Docker Desktop → Settings → General → включить **Start Docker Desktop when you sign in**. Все сервисы с `restart: unless-stopped` поднимутся после перезагрузки сами.
2. Windows → Параметры → Система → Питание: **сон — никогда** (при подключении к сети). Пока компьютер спит или выключен, бот не отвечает.
3. Если компьютер может перезагрузиться без вас (обновления Windows), включите автовход в Windows — Docker Desktop стартует только после входа в систему.

### Бэкапы

Файлы `bot-ГГГГ-ММ-ДД_ЧЧММ.sql.gz` (база) и `media-….tar.gz` (картинки клубов) в папке `BACKUP_DIR` из `.env` (по умолчанию `./backups`), хранятся `BACKUP_KEEP_DAYS` дней. В бэкапе есть телефоны гостей — папку никому не открывать. Чтобы копии пережили потерю компьютера, укажите внешний диск или облако **с серверами в Казахстане** (Google Drive и OneDrive не подходят — закон РК о персональных данных, ст. 12; подробно — [operations.md](operations.md)) и перезапустите стек.

Восстановление (база должна быть запущена):

```bash
gunzip -c backups/bot-2026-11-17_1008.sql.gz | docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

### Режим разработки и рабочий режим — не одновременно

Оба поднимают свой туннель и переключают на себя вебхуки ботов. Перед разработкой остановите рабочий стек (`down`), после — запустите снова.

## База в DBeaver

Хост `localhost`, порт `5432`; пользователь, пароль и имя базы — из `.env` (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`).
