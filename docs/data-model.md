# Модель данных

Источник правды — `backend/app/models.py` и миграции в `backend/migrations/versions/`. Этот файл — карта. «Клуб» (`clubs`, `club_id`) здесь и в коде — любое заведение: ПК-клуб, барбершоп или кофейня.

## Таблицы

| Таблица | Ключ | Важное |
| --- | --- | --- |
| `clubs` | id | name, timezone (`Asia/Almaty`), **business_type** (`club` / `coffee` / `barber` — тип заведения, см. ниже), **status** (`active` / `disabled` — доступ отключён владельцем платформы), `rules_text`, `branding` (JSONB), **info** (JSONB — карточка заведения для гостя: `address`, `hours`, `phone`, `instagram` (имя аккаунта), `booking`, `map` (только `https://`), `photo` (файл в `MEDIA_DIR/<club_id>/`); менять только через `services/venue.py`), **cooldown_seconds** (лимит — один на все игры, по умолчанию 604800), **cooldown_reset_at** (сброс ожидания всем: игры до этого момента в лимит не считаются) |
| `club_bots` | **bot_id** (Telegram id бота) | club_id UNIQUE (один бот на клуб), `token_encrypted` (Fernet), `webhook_secret`, status |
| `club_staff` | id | club_id, telegram_id, role `owner` (= суперадмин клуба) / `admin`, first_name, username. UNIQUE (club_id, telegram_id); частичный UNIQUE «один owner на клуб» |
| `guests` | id | club_id, telegram_id, username, first_name, phone (`+цифры`), club_login (логин в системе ПК-клуба, до 32 символов; `Profile.club_login`), consent_at. UNIQUE (club_id, telegram_id), (club_id, phone), (club_id, id) |
| `games_config` | (club_id, game_type) | game_type `wheel` / `cups` / `case`; enabled. У нового клуба включено только колесо |
| `prize_options` | id | club_id, title (список один на все игры), emoji, weight ≥ 0, is_empty, ttl_days, position, `image` (файл картинки приза), **active** (удаление = выключение) |
| `plays` | id | club_id, guest_id, game_type (`wheel` / `cups` / `case` — для статистики, лимит общий), prize_option_id, played_at |
| `staff_invites` | id | приглашение в сотрудники ссылкой из Mini App: club_id, token_hash (SHA-256 токена, сам токен не хранится), role, created_by, expires_at (сутки), used_by/used_at — ссылка одноразовая. Логика — `services/invites.py` |
| `guest_waits` | (club_id, key) | ожидание гостя, удалившего данные (`/forget`): key — HMAC от (заведение, Telegram id) на `ENCRYPTION_KEY`, until — когда можно играть; ни номера, ни id. `wheel.next_spin_at` смотрит сюда, если у гостя нет игр; «Сбросить ожидание всем» действует и на эти записи. Истёкшие стираются при следующем `/forget`. Логика — `services/forget.py` |
| `play_credits` | id | попытки за визит или покупку (барбершоп, кофейня): club_id, guest_id (составной FK на гостя), granted_by (telegram_id сотрудника), granted_at, expires_at (+14 дней), used_at, play_id (составной FK на игру). Логика — `services/visits.py` |
| `prize_codes` | **code** (UNIQUE на платформе) | club_id, guest_id, prize_option_id, play_id, title (копия на момент выдачи), expires_at, redeemed_at, redeemed_by (telegram_id) |
| `redemption_log` | id | club_id, code (без FK — пишутся и несуществующие), admin_id, action `check`/`redeem`, result |
| `subscriptions` | club_id | status `trial`/`active`/`past_due` («не оплачено», игры работают)/`canceled` (только старая консольная отмена), trial_ends_at, current_period_end, reminded_until + reminder_stage (о каком сроке «оплачено до» и какое напоминание об оплате уже ушло: 1 — за 3 дня, 2 — срок прошёл, 3 — неделя неоплаты); undo_at, undo_period_end, undo_status, undo_payment_id — для «Отменить последнее продление» (одно продление, 7 дней, `subscription.undo_extend`) |
| `payments` | id | club_id, amount NUMERIC(12,2) > 0, currency `KZT`, paid_at, days (на сколько дней продлили — кнопка «Как в прошлый раз»; у старых записей пусто), comment |

Владельцы платформы в базе не хранятся — `PLATFORM_OWNER_IDS` в `.env`.

## Изоляция клубов в самой базе

`plays` и `prize_codes` ссылаются на гостей, призы и игры **составными** внешними ключами `(club_id, id)`. База не даст связать гостя клуба А с призом клуба Б, даже если код ошибётся. Удаление клуба каскадом удаляет его данные.

## Тип заведения (`clubs.business_type`)

Справочник — `services/business.py::PROFILES`: слова для гостя (родительный «кофейни», дательный «кофейне», предложный «в кофейне», кому показать промокод — «бариста»), перечень бонусов для приветствия и описания бота, пример приза для подсказок, готовый набор призов, палитра и лимит по умолчанию (барбершоп — 30 дней, остальные — 7; у барбершопа и кофейни лимит не действует — игра после визита/покупки), `admins_edit_branding` (мастерам барбершопа оформление не показывается), `club_login` (логин в системе — только ПК-клуб), вид Mini App `style` (`minimal` — барбершоп и кофейня, `tiles` — ПК-клуб; `/api/me` → `club.style`). Игры, призы и промокоды у всех типов одинаковые. Старые клубы — `club` (миграция `f1b2c3d4e5a6`), неизвестное значение тоже читается как `club`. Mini App получает слова в `/api/me` → `club.words` и `/api/rules` → `words`. Новый тип: значение в `BusinessType`, запись в `PROFILES`, строка в CHECK-ограничении (миграцией).

**Игра после визита** (`Profile.after_visit` — у барбершопа «после визита», у кофейни «после покупки»; слова — `Profile.visit`: `VISIT` / `PURCHASE`, `business.visit_words(club)`): лимит по времени не действует, `play` списывает неиспользованную попытку из `play_credits` (иначе ошибка `visit_required`). Попытку начисляет сотрудник: сканирует личный QR гостя `VISIT-<guest_id>-<HMAC>` (подпись от клуба и гостя на `ENCRYPTION_KEY`, QR другого клуба не подходит) или нажимает «Отметить визит» / «Отметить покупку» в карточке гостя. Попытки не копятся (одна неиспользованная), визит одному гостю — раз в сутки по времени клуба. Mini App получает `/api/me` → `visit` (`required`, `has_credit`, `expires_at`, `qr`).

## `clubs.branding` (JSONB)

```json
{"palette": "neon", "style": "minimal", "code_prefix": "CA", "logo": "logo-<sha>.png",
 "custom": {"accent": "#ffe600", "rim": "#000000", "font": "russo", "bg_color": "#1a0b2e", "bg_color2": "#0b1a2e",
            "bg_image": "bg_image-<sha>.webp", "cup": "cup-<sha>.webp"},
 "draft": {"custom": {}}}
```

`style` — вид Mini App, который выбрал ПК-клуб («minimal» или «tiles»). Учитывается только у типов с `Profile.style_choice` (сейчас ПК-клуб); у барбершопа и кофейни вид всегда «Минимализм» (`business.style`). В «Минимализме» из своего оформления действуют только цвет кнопок, шрифт и картинки центра колеса и стаканчика (`custom_branding.images_for`).

Пусто/`null` — оформление по умолчанию. `custom` — своё оформление, его видят гости; `draft` — черновик, виден только редактору в предпросмотре (`services/custom_branding.py`: проверка цветов, публикация, `cleanup_files` — удаление лишних файлов **после commit**). Картинки перекодируются в WebP (`services/images.py`). Старые ключи `hub_label`, `texts`, `banner` не используются (в `/api/me` поля `hub_label` и `texts` пустые — для Mini App, открытого до обновления). Палитры — `services/branding.py::PALETTES`: в Mini App из палитры берутся акцент (кнопки, подсветка, стаканчики), обод колеса и цвета конфетти; секторы колеса окрашены по редкости призов, фон тёмный (у «Минимализма» гость может включить светлую тему — выбор хранится на телефоне, не в базе). Картинки лежат в `MEDIA_DIR/<club_id>/`, раздаются как `/media/<club_id>/<file>`. Менять JSONB только через функции `services/branding.py` (они присваивают новый словарь, иначе SQLAlchemy не увидит изменение).

## Игры и редкость

- Игры: `wheel` (колесо), `cups` (стаканчики, 1 из 6), `case` (кейс). Логика — `services/wheel.py` (`play`), лимит и призы — **общие для всех игр**: после любой игры остальные ждут `clubs.cooldown_seconds` (считается от последней записи `plays` гостя).
- Настройки игр клуба — `clubs.game_configs`: недостающие строки `games_config` создаются выключенными (у клубов, созданных до игр, их добавила миграция `b7c1d2e3f405`). Включить игру можно, только если в клубе есть приз с промокодом; выключить последнюю включённую нельзя. Гость видит игру, только если она включена **и** в клубе есть активный приз с промокодом и весом больше 0 (`clubs.has_code_prize`). Общий список и лимит ввела миграция `c4e8a1f20b96`: при переносе оставались призы одной игры, остальные выключались.
- В клубе до 12 призов; выключить последний приз или последний приз с промокодом нельзя.
- Стаканчики: в момент выбора сервер разыгрывает все 6 по весам призов, гость получает выбранный и видит остальные.
- Призы с весом 0 (выпасть не могут) гостю не показываются вовсе.
- Гостю отдаётся не вес, а **редкость** (`services/prizes.py::rarity`): доля приза ≤ 5% — `legendary` (красный), ≤ 20% — `rare` (синий), иначе `common` (зелёный), пустой — `empty`.

## Промокоды

`<PREFIX>-XXXXXX`: префикс клуба (2–4 латинские буквы, по умолчанию `GG`) + 6 символов из алфавита без 0/O/1/I/L (`services/codes.py::ALPHABET`). Ввод админа нормализуется (`services/redemption.py::normalize_code`): регистр, пробел/дефис, префикс можно не вводить — подставится префикс клуба.

## Миграции

- Изменил модель → `.venv\Scripts\alembic revision --autogenerate -m "что изменилось"` → просмотреть файл миграции → `alembic upgrade head`.
- `alembic check` должен говорить «No new upgrade operations detected».
- В Docker миграции применяются автоматически при старте `api`.
