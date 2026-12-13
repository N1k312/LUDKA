# miniapp — React + Vite + TypeScript

Перед работой: [../docs/architecture.md](../docs/architecture.md) (как Mini App получает клуб и авторизуется), [../docs/bots.md](../docs/bots.md) (кнопки, открывающие Mini App).

## Файлы

| Файл | Что |
| --- | --- |
| `src/App.tsx` | экраны: регистрация, лобби игр, экран игры, выигрыш, призы, правила; MainButton/BackButton; акцент клуба |
| `src/Wheel.tsx` | колесо на SVG: цвет сектора = редкость, вращение в покое, докрутка до сектора от сервера; в «Минимализме» — приглушённые цвета (`MUTED_FILL`), огоньки, щелчки стрелки, мигание выигрыша |
| `src/Cups.tsx` | «Стаканчики»: 6 штук без перемешивания, поднимается выбранный, потом остальные (`layout` с сервера) |
| `src/CaseGame.tsx` | «Кейс»: лента призов докручивается до выигрыша; остальные предметы — для вида |
| `src/GiftGame.tsx` | «Подарок» — кейс в «Минимализме»: коробка трясётся, крышка отлетает, приз выпрыгивает, лучи и искры цвета редкости |
| `src/theme.ts` | оформление клуба: цвета, фон (слой `.bg-layer`), шрифты (@fontsource, OFL); вид заведения — `<html data-style="minimal">` (строгий: барбершоп, кофейня и ПК-клуб, если выбрал) или игровой; у «Минимализма» — светлая тема `data-theme="light"` (`themeChoice`/`setThemeChoice`, выбор в «Ещё», по умолчанию как в Telegram) |
| `src/rarity.ts` | цвета и названия редкости, оформление карточек игр |
| `src/Icon.tsx` | свои SVG-иконки (`Icon`, `PrizeIcon`) и картинки игр (`GameArt`, `CupArt`, `CaseArt`) — **вместо эмодзи** |
| `src/Prizes.tsx` | «Мои призы», сортировка, QR на весь экран (`QrModal`) |
| `src/More.tsx` | вкладка «Ещё»: карточка заведения (`VenueCard`, если заполнена), «Тема» (`ThemePicker`, только «Минимализм»), правила, «Мои данные» (`/api/privacy`), «Удалить мои данные» (`/api/forget`) с подтверждением |
| `src/Admin.tsx` | вкладка «Админ» (только при `me.staff`): касса — сканер `showScanQrPopup` → `/api/admin/scan`, ввод кода, «Погасить», экран гостя и «Отметить визит»; меню разделов по `can` из `/api/admin/me`; «Сегодня». Эмодзи здесь не нужны — те же иконки |
| `src/Platform.tsx` | пульт владельца платформы (`?platform=1`, заголовок `X-Platform`): список заведений, новое, карточка, оплата, бот, тип, правила, QR, доступ, сброс; разделы заведения — из `AdminPanel.tsx` (`setPlatformClub` → `X-Club-Id`) |
| `src/AdminPanel.tsx` | разделы: «Гости», «Игры и призы», «Сотрудники» (ссылка-приглашение, `shareLink`), «Оформление» (черновик, `setPreview` → `?preview=1`), «Карточка заведения» (`VenuePage`). Картинки — `File` телом запроса |
| `src/Scanner.tsx` | режим `?scan=1` для админа: сканер Telegram → `sendData` боту (промокод или QR гостя `VISIT-…` для отметки визита) |
| `src/api.ts` | запросы с `initData` и `X-Bot-Id`, типы, `shareContact()`; после изменения оформления, игр, призов или лимита — событие `onSettingsChanged`, `App.tsx` перечитывает `/me` и сразу применяет (и при возврате в приложение) |
| `src/telegram.ts` | типы `Telegram.WebApp`, `haptic`, `goFullscreen`, `reducedMotion` |
| `src/mock.ts` | мок бэкенда — **только** `npm run dev` с `?mock` |
| `src/sound.ts`, `src/Confetti.tsx`, `src/format.ts`, `src/styles.css` | звук, конфетти, форматы дат, стили (тёмные; светлая тема — блок `[data-theme="light"]` в конце, `--accent` клуба, `--r-*` — цвета редкости) |

## Проверка в браузере без Telegram

`npm run dev`, затем `http://127.0.0.1:5173/app/?mock`. Варианты: `?mock=unregistered`, `=unavailable`, `=cooldown`, `=slow`, `=offline`; оформление клуба: `&brand=neon|sunset|ocean|forest|gold` и `&logo`; своё оформление: `&custom`, `&custom=color`, `&font=russo|play|unbounded`; `&preview` — предпросмотр; тип заведения: `&kind=coffee|barber` (вид «Минимализм»; барбершоп — экран «после визита», `&visit=credit` — попытка есть), вид принудительно — `&style=minimal|tiles`; вкладка: `&tab=prizes`; сотрудник — `&staff` (вкладка «Админ», `&tab=admin`; `&staff=owner` — суперадмин со всеми разделами), «Ещё» — `&tab=more`; пульт — `?mock&platform&staff=owner`. В браузерном превью панель может быть скрыта — анимации там идут медленно, скриншоты запаздывают; надёжнее `get_page_text`.

## Правила

- Мок не должен попадать в production-сборку: после `npm run build` в `dist/assets/*.js` нет `mockShareContact`.
- Mini App ничего не решает: приз, лимит, регистрация — на сервере. Никаких `club_id` от клиента (исключение — пульт: `X-Club-Id` сервер принимает только от владельца платформы).
- Шансы гостю не показываются: сервер отдаёт только `rarity`.
- **Без эмодзи в интерфейсе гостя**: иконки — из `Icon.tsx` (нужна новая — дорисуй SVG там же), эмодзи приза из базы не выводится — вместо него картинка клуба или `PrizeIcon` в цвете редкости (`PrizePicture`). Исключение — `Scanner.tsx` (экран админа).
- Новые поля API — сначала в `backend` и типах `api.ts`, затем в `mock.ts`.
- Анимации — с учётом `reducedMotion()`.
