// Мок бэкенда для разработки интерфейса в обычном браузере: /app/?mock
// Варианты: ?mock=unregistered, ?mock=unavailable, ?mock=cooldown, ?mock=slow (медленная загрузка),
// ?mock=offline (нет связи). Оформление клуба: &brand=neon|sunset|ocean|forest|gold (+ &logo); своё оформление: &custom, &custom=color, &font=russo|play|unbounded; &preview; тип заведения: &kind=coffee|barber; &staff — сотрудник (вкладка «Админ»).
// В production-сборку не попадает (isMock ложен вне `npm run dev`).

import type { Branding, CodeCheck, CustomBranding, Game, GameType, GuestView, Me, Prize, Sector, SpinResult, Style, Today, Words } from "./api";
import { ApiError } from "./api";

const params = new URLSearchParams(window.location.search);
const variant = params.get("mock") ?? "";
const DAY = 24 * 3600 * 1000;

const PALETTES: Record<string, Omit<Branding, "palette" | "code_prefix" | "logo_url" | "customized">> = {
  classic: { accent: "#7c5cff", empty: "#5b6475", rim: "#232733",
             wheel: ["#7c5cff", "#ff5c8a", "#ffb03b", "#2ec4b6", "#4d8cff", "#ff7a45"] },
  neon: { accent: "#00d4ff", empty: "#3a3f55", rim: "#0d0f1a",
          wheel: ["#00d4ff", "#ff2bd6", "#7cff4f", "#ffe600", "#7a5cff", "#ff6b2b"] },
  sunset: { accent: "#ff6b35", empty: "#6d597a", rim: "#2b1b2e",
            wheel: ["#ff6b35", "#f7c548", "#e84855", "#f49d37", "#c2185b", "#ff9f80"] },
  ocean: { accent: "#1e88e5", empty: "#546e7a", rim: "#0f2233",
           wheel: ["#1e88e5", "#00acc1", "#3949ab", "#26a69a", "#4fc3f7", "#5c6bc0"] },
  forest: { accent: "#2e7d32", empty: "#6d6d5f", rim: "#1b2a1c",
            wheel: ["#2e7d32", "#66bb6a", "#00796b", "#c0ca33", "#8d6e63", "#43a047"] },
  gold: { accent: "#c9a227", empty: "#4a4a4a", rim: "#111111",
          wheel: ["#c9a227", "#2b2b2b", "#e0b84c", "#3d3d3d", "#a8841a", "#575757"] },
};
const brandKey = params.get("brand") ?? "";
// &kind=coffee|barber — слова типа заведения («Игры кофейни») и вид «Минимализм».
const MOCK_WORDS: Record<string, Words> = {
  coffee: { type: "coffee", genitive: "кофейни", dative: "кофейне", staff: "бариста" },
  barber: { type: "barber", genitive: "барбершопа", dative: "барбершопу", staff: "мастеру или администратору" },
};
const mockWords: Words | undefined = MOCK_WORDS[params.get("kind") ?? ""];
// Вид — по типу заведения, как на сервере; &style=minimal|tiles — принудительно.
const mockStyle: Style = (params.get("style") as Style | null) ?? (mockWords ? "minimal" : "tiles");
// Барбершоп — игра после визита; &visit=credit — попытка уже начислена.
const mockVisit = params.get("kind") === "barber"
  ? { required: true, has_credit: params.get("visit") === "credit",
      expires_at: new Date(Date.now() + 14 * 86400e3).toISOString(), qr: "VISIT-1-0123456789abcdef" }
  : null;
const LOGO = "data:image/svg+xml," + encodeURIComponent(
  "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'><rect width='64' height='64' rx='14' fill='#111'/>" +
  "<text x='32' y='42' font-size='28' font-family='Arial' font-weight='700' text-anchor='middle' fill='#00d4ff'>CA</text></svg>");

const art = (color: string) => "data:image/svg+xml," + encodeURIComponent(
  `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'><circle cx='32' cy='32' r='30' fill='${color}'/></svg>`);
const PHOTO = "data:image/svg+xml," + encodeURIComponent(
  "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 200'><rect width='100' height='200' fill='#ffcc00'/>" +
  "<circle cx='50' cy='60' r='40' fill='#ffffff'/></svg>");
// &custom — картинки и цвета, &custom=color — фон цветом.
const CUSTOM: CustomBranding = {
  accent: "#ffe600", accent_text: "#10121a", rim: "#ff00aa", font: params.get("font") ?? "russo",
  background: params.get("custom") === "color"
    ? { color: "#1a0b2e", color2: "#0b1a2e", image_url: null }
    : { color: null, color2: null, image_url: PHOTO },
  images: { card_wheel: art("#f00"), card_cups: null, card_case: "/broken.webp", cup: art("#0ff"), case: art("#0f0"), hub: art("#fff") },
};

const branding: Branding = {
  palette: PALETTES[brandKey] ? brandKey : "classic",
  ...(PALETTES[brandKey] ?? PALETTES.classic),
  code_prefix: brandKey ? "CA" : "GG",
  logo_url: params.has("logo") ? LOGO : null,
  customized: Boolean(brandKey),
  custom: params.has("custom") ? CUSTOM : undefined,
};

// Призы общие для всех игр.
const sectors: Sector[] = [
  { id: 1, title: "1 час игры", emoji: "🎮", is_empty: false, rarity: "common",
    image_url: params.has("custom") ? art("#ff8800") : null },
  { id: 2, title: "Энергетик", emoji: "🥤", is_empty: false, rarity: "common" },
  { id: 3, title: "Повезёт в следующий раз", emoji: "😔", is_empty: true, rarity: "empty" },
  { id: 4, title: "Скидка 10%", emoji: "💸", is_empty: false, rarity: "rare" },
  { id: 5, title: "2 часа игры", emoji: "🎮", is_empty: false, rarity: "rare" },
  { id: 6, title: "3 часа игры", emoji: "🏆", is_empty: false, rarity: "legendary" },
];
const TITLES: Record<GameType, string> = { wheel: "Колесо", cups: "Стаканчики", case: "Кейс" };
const LOOK = { common: 8, empty: 6, rare: 3, legendary: 1 } as const;
const draw = (list: Sector[]) => {
  const total = list.reduce((s, p) => s + LOOK[p.rarity], 0);
  let r = Math.random() * total;
  for (const p of list) if ((r -= LOOK[p.rarity]) < 0) return p;
  return list[0];
};

const iso = (ms: number) => new Date(ms).toISOString();
// Лимит один на все игры.
let nextAt: string | null = variant === "cooldown" ? iso(Date.now() + 3 * DAY + 4000) : null;
let hasConsent = variant !== "unregistered";
let hasPhone = variant !== "unregistered";
// ПК-клуб (без &kind): логин в системе клуба; ?mock=nologin — номер есть, логина нет.
const loginRequired = !params.get("kind");
let clubLogin: string | null = variant === "unregistered" || variant === "nologin" ? null : "nikita_77";

const prizes: Prize[] = [
  {
    code: `${branding.code_prefix}-7K3M9Q`, title: "Энергетик", emoji: "🥤", status: "redeemed",
    created_at: iso(Date.now() - 9 * DAY), expires_at: iso(Date.now() + 5 * DAY),
    redeemed_at: iso(Date.now() - 8 * DAY),
  },
  {
    code: `${branding.code_prefix}-9QW2TR`, title: "1 час игры", emoji: "🎮", status: "active",
    created_at: iso(Date.now() - 12 * DAY), expires_at: iso(Date.now() + 2 * DAY - 3600_000),
    redeemed_at: null,
  },
  {
    code: `${branding.code_prefix}-4XH2PB`, title: "Скидка 10%", emoji: "💸", status: "expired",
    created_at: iso(Date.now() - 30 * DAY), expires_at: iso(Date.now() - 16 * DAY),
    redeemed_at: null,
  },
];

const randomCode = () =>
  `${branding.code_prefix}-` +
  Array.from({ length: 6 }, () => "23456789ABCDEFGHJKMNPQRSTUVWXYZ"[Math.floor(Math.random() * 31)]).join("");

/** Имитация: гость поделился номером, бот его сохранил. */
export async function mockShareContact(): Promise<boolean> {
  await new Promise((r) => setTimeout(r, 600));
  hasPhone = true;
  return true;
}

export async function mockFetch<T>(method: string, path: string, body?: unknown): Promise<T> {
  await new Promise((r) => setTimeout(r, variant === "slow" ? 2500 : 300));
  if (variant === "offline") throw new ApiError(0, "network", "Нет связи с сервером. Проверьте интернет");
  const key = `${method} ${path}`;

  if (key === "GET /me") {
    const me: Me = {
      club: { name: brandKey ? "Cyber Arena" : "Тестовый клуб", timezone: "Asia/Almaty", words: mockWords, style: mockStyle },
      guest: { first_name: "Никита", registered: hasConsent && hasPhone && (!loginRequired || !!clubLogin),
               has_phone: hasPhone, has_consent: hasConsent, login_required: loginRequired, club_login: clubLogin },
      available: variant !== "unavailable",
      games: (["wheel", "cups", "case"] as GameType[]).map((type): Game => ({
        type, title: TITLES[type], enabled: true, cooldown_seconds: 7 * 24 * 3600, next_play_at: nextAt,
      })),
      wheel: { enabled: true, cooldown_seconds: 7 * 24 * 3600, next_spin_at: nextAt },
      branding,
      preview: params.has("preview"),
      visit: mockVisit,
      staff: params.has("staff") ? { role: "admin", title: "админ" } : null,
    };
    return me as T;
  }
  if (key === "POST /consent") {
    hasConsent = true;
    return { registered: hasConsent && hasPhone } as T;
  }
  if (key === "GET /wheel") return { sectors } as T;
  const gameMatch = path.match(/^\/games\/(wheel|cups|case)$/);
  if (method === "GET" && gameMatch) return { prizes: sectors } as T;
  if (key === "GET /prizes") return { prizes } as T;
  if (key === "GET /rules") {
    return {
      club: "Тестовый клуб",
      words: mockWords,
      rules:
        "1. Играть можно один раз в 7 дней — в любую игру на выбор.\n2. Приз выдаётся по промокоду у администратора клуба.\n" +
        "3. Промокод действует 14 дней с момента выигрыша.\n4. Призы не обмениваются на деньги.",
    } as T;
  }
  const playMatch = path.match(/^\/play\/(wheel|cups|case)$/);
  if (method === "POST" && playMatch) {
    const game = playMatch[1] as GameType;
    if (nextAt) throw new ApiError(429, "cooldown", "Следующая игра ещё недоступна", nextAt);
    const list = sectors;
    const choice = (body as { choice?: number } | undefined)?.choice ?? 0;
    const layout = game === "cups" ? Array.from({ length: 6 }, () => draw(list)) : null;
    const prize = layout ? layout[choice] : draw(list);
    nextAt = iso(Date.now() + 7 * DAY);
    const code = prize.is_empty ? null : { code: randomCode(), expires_at: iso(Date.now() + 14 * DAY) };
    if (code) {
      prizes.unshift({
        code: code.code, title: prize.title, emoji: prize.emoji, status: "active",
        created_at: iso(Date.now()), expires_at: code.expires_at, redeemed_at: null,
      });
    }
    const result: SpinResult = { prize, layout, code, next_spin_at: nextAt };
    return result as T;
  }
  if (key === "GET /privacy") {
    return {
      club: "Тестовый клуб",
      sections: [
        { title: "Кто обрабатывает", text: "Тестовый клуб — организатор акции, и оператор платформы игр." },
        { title: "Какие данные", text: "Номер телефона, имя и имя пользователя Telegram, Telegram ID, игры, призы и промокоды." },
        { title: "Как удалить", text: "Кнопка «Удалить мои данные» ниже: номер, игры, призы и промокоды удаляются сразу." },
      ],
    } as T;
  }
  if (key === "POST /login") {
    const login = ((body as { login?: string })?.login ?? "").trim();
    if (login.length < 2) throw new ApiError(422, "bad_login", "Логин — от 2 до 32 символов");
    clubLogin = login;
    return { club_login: login, registered: true } as T;
  }
  if (key === "POST /forget") {
    hasConsent = false;
    hasPhone = false;
    clubLogin = null;
    return { deleted: true } as T;
  }
  if (path.startsWith("/admin/")) return mockAdmin<T>(key, body);
  throw new ApiError(404, "not_found", "Не найдено");
}

// --- Касса (&staff) ---------------------------------------------------------------------
const adminGuest = { id: 1, name: "Никита", username: "nikita", phone: "…1285",
  club_login: params.get("kind") ? null : "nikita_77" };
let redeemed = false;
let credit = false;

function guestView(): GuestView {
  return {
    kind: "guest", guest: adminGuest, after_visit: params.get("kind") === "barber",
    credit: credit ? { expires_at: iso(Date.now() + 14 * DAY) } : null,
    codes: redeemed ? [] : [{ code: "GG-9QW2TR", title: "1 час игры", expires_at: iso(Date.now() + 2 * DAY) }],
    more_codes: 0,
  };
}

function codeCheck(code: string, result: CodeCheck["result"]): CodeCheck {
  return {
    kind: "code", result, code,
    prize: result === "not_found" ? null : { title: "1 час игры", created_at: iso(Date.now() - DAY),
      expires_at: iso(Date.now() + 13 * DAY), redeemed_at: result === "already_redeemed" ? iso(Date.now() - 3600e3) : null },
    guest: result === "not_found" ? null : adminGuest,
    redeemed_by: result === "already_redeemed" ? "вами" : null,
  };
}

function mockAdmin<T>(key: string, body: unknown): T {
  const b = (body ?? {}) as { text?: string; code?: string };
  if (key === "POST /admin/scan") {
    const text = (b.text ?? "").trim().toUpperCase();
    if (text.startsWith("VISIT-")) return guestView() as T;
    if (!text.includes("9QW2TR")) return codeCheck(text, "not_found") as T;
    return codeCheck("GG-9QW2TR", redeemed ? "already_redeemed" : "valid") as T;
  }
  if (key === "POST /admin/redeem") {
    const result = redeemed ? "already_redeemed" : "redeemed";
    redeemed = true;
    return codeCheck("GG-9QW2TR", result) as T;
  }
  if (key === "GET /admin/guests/1") return guestView() as T;
  if (key === "POST /admin/guests/1/visit") {
    if (credit) throw new ApiError(409, "visit_refused", "Попытка уже начислена");
    credit = true;
    return guestView() as T;
  }
  if (key === "GET /admin/today") {
    const today: Today = {
      plays: 12, by_game: [{ title: "Колесо", count: 8 }, { title: "Стаканчики", count: 4 }], codes_issued: 7,
      redeemed: redeemed ? 4 : 3, new_guests: 2, failed_checks: 1,
      redeemed_by: [{ name: "Аня", count: 2 }, { name: "Вы", count: redeemed ? 2 : 1 }],
      visits: params.get("kind") === "barber"
        ? { today: credit ? 6 : 5, by_staff: [{ name: "Аня", count: 3 }], window_days: 60, total: 40, guests: 25, returning: 9 }
        : null,
    };
    return today as T;
  }
  throw new ApiError(404, "not_found", "Не найдено");
}
