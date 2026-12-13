// Мок бэкенда для разработки интерфейса в обычном браузере: /app/?mock
// Варианты: ?mock=unregistered, ?mock=unavailable, ?mock=cooldown, ?mock=slow (медленная загрузка),
// ?mock=offline (нет связи). Оформление клуба: &brand=neon|sunset|ocean|forest|gold (+ &logo); своё оформление: &custom, &custom=color, &font=russo|play|unbounded; &preview; тип заведения: &kind=coffee|barber; &staff — сотрудник (вкладка «Админ»).
// В production-сборку не попадает (isMock ложен вне `npm run dev`).

import type {
  AdminPrize, Branding, BrandingState, CodeCheck, CustomBranding, Game, GameType, GamesState, GuestRow, GuestView, Me,
  Prize, Sector, SpinResult, StaffState, Style, Today, Words,
} from "./api";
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
  coffee: { type: "coffee", genitive: "кофейни", dative: "кофейне", staff: "бариста", visit: "покупка",
    visit_gen: "покупки", visit_acc: "покупку", visits: "покупок", after_each: "после каждой покупки", marker: "бариста" },
  barber: { type: "barber", genitive: "барбершопа", dative: "барбершопу", staff: "мастеру или администратору" },
};
const mockWords: Words | undefined = MOCK_WORDS[params.get("kind") ?? ""];
// Вид — по типу заведения, как на сервере; &style=minimal|tiles — принудительно.
const mockStyle: Style = (params.get("style") as Style | null) ?? (mockWords ? "minimal" : "tiles");
// Барбершоп — игра после визита, кофейня — после покупки; &visit=credit — попытка уже начислена.
const afterVisit = ["barber", "coffee"].includes(params.get("kind") ?? "");
const OPENED_AT = Date.now();
const mockVisit = afterVisit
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
      club: { name: brandKey ? "Cyber Arena" : "Тестовый клуб", timezone: "Asia/Almaty", words: mockWords, style: brandTouched ? brand.style : mockStyle,
              info: params.has("noinfo") ? null : venuePublic() },
      guest: { first_name: "Никита", registered: hasConsent && hasPhone && (!loginRequired || !!clubLogin),
               has_phone: hasPhone, has_consent: hasConsent, login_required: loginRequired, club_login: clubLogin },
      available: variant !== "unavailable",
      games: (["wheel", "cups", "case"] as GameType[]).map((type): Game => ({
        type, title: TITLES[type], enabled: true, cooldown_seconds: 7 * 24 * 3600, next_play_at: nextAt,
      })),
      wheel: { enabled: true, cooldown_seconds: 7 * 24 * 3600, next_spin_at: nextAt },
      branding: brandTouched
        ? { ...branding, ...PALETTES[brand.palette], palette: brand.palette, code_prefix: brand.code_prefix,
            logo_url: brand.logo_url, customized: true }
        : branding,
      preview: params.has("preview"),
      // &visit=later — мастер «отметит» через 6 секунд после открытия (проверка, что игра откроется сама).
      visit: mockVisit && params.get("visit") === "later" && Date.now() - OPENED_AT > 6000
        ? { ...mockVisit, has_credit: true } : mockVisit,
      staff: !params.has("staff") ? null
        : params.get("staff") === "owner" ? { role: "superadmin", title: "суперадмин" } : { role: "admin", title: "админ" },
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
      policy_url: "https://example.com/api/legal/privacy",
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
  if (path.startsWith("/platform/")) return mockPlatform<T>(method, path, body);
  throw new ApiError(404, "not_found", "Не найдено");
}

// --- Пульт владельца платформы (?platform) ---------------------------------------------------
const KINDS = [{ key: "club", title: "Компьютерный клуб" }, { key: "coffee", title: "Кофейня" },
  { key: "barber", title: "Барбершоп" }];
const pClubs = [
  { id: 1, name: "Cyber Arena", kind: "club", bot: "cyberarena_bot", mark: "ok", owner: "Артём", rules: "Правила акции…", disabled: false },
  { id: 2, name: "Барбер Кинг", kind: "barber", bot: "barberking_bot", mark: "unpaid", owner: null, rules: null, disabled: false },
  { id: 3, name: "Кофе Тайм", kind: "coffee", bot: null, mark: "soon", owner: null, rules: null, disabled: false },
];
const pPayments: { paid_at: string; amount: string; currency: string; comment: string | null }[] = [
  { paid_at: "2026-11-12T10:00:00Z", amount: "20000", currency: "KZT", comment: "через пульт" },
];
function pCard(c: (typeof pClubs)[number]) {
  const kindTitle = KINDS.find((k) => k.key === c.kind)!.title;
  const warnings = [
    ...(c.disabled ? ["Доступ отключён: гости не могут играть. Данные и бот сохранены."] : []),
  ];
  const steps = [
    { key: "bot", title: "Бот подключён", done: !!c.bot, hint: "Токен из @BotFather", section: "bot" },
    { key: "prizes", title: "Призы и игры настроены", done: true, hint: "", section: "games" },
    { key: "owner", title: "Суперадмин назначен", done: !!c.owner, hint: "Пригласите владельца или управляющего заведения", section: "staff" },
    { key: "rules", title: "Правила акции написаны", done: !!c.rules, hint: "Вставьте шаблон, проверьте и сохраните", section: "rules" },
    { key: "play", title: "Пробная игра", done: !!c.bot && !!c.owner, hint: "Отсканируйте QR для кассы как гость и сыграйте", section: "qr" },
    { key: "redeem", title: "Промокод погашен на кассе", done: !!c.bot && !!c.owner, hint: "Покажите выигранный промокод администратору — пусть погасит", section: null },
  ];
  return {
    id: c.id, name: c.name, kind: c.kind, kind_title: kindTitle, after_visit: c.kind !== "club", timezone: "Asia/Almaty",
    bot: c.bot, link: c.bot ? `https://t.me/${c.bot}?start=desk` : null,
    subscription: c.disabled ? "доступ отключён" : c.mark === "unpaid" ? "не оплачено с 08.12.2026 — уже 5 дней, игры работают" : c.mark === "soon" ? "пробный до 14.12.2026" : "оплачено до 12.01.2027",
    mark: c.disabled ? "off" : c.mark, disabled: c.disabled, can_delete: c.disabled, games: ["Колесо", "Кейс"], prizes: 6,
    limit: c.kind === "barber" ? "после визита" : c.kind === "coffee" ? "после покупки" : "раз в 7 дн.",
    period: { plays: 128, redeemed: 41, visits: c.kind === "club" ? 0 : 37, visits_label: c.kind === "coffee" ? "покупок" : "визитов" },
    owner: c.owner, admins: 2, rules: c.rules, rules_max: 3500,
    rules_template: "1. Организатор акции — " + c.name + ". Организатор отвечает за выдачу призов.\n2. Участие бесплатное.\n3. Приз не обменивается на деньги.", warnings,
    launch: steps.every((x) => x.done) ? null : steps,
  };
}
function pFind(path: string) {
  const c = pClubs.find((x) => x.id === Number(path.split("/")[3]));
  if (!c) throw new ApiError(404, "club_not_found", "Заведение не найдено");
  return c;
}
let pUndo: { at: string; payment: boolean } | null = null;
function pBilling(c: (typeof pClubs)[number]) {
  const last = pPayments[0];
  return { subscription: pCard(c).subscription, extend_days: [30, 90, 365], payments: pPayments,
    repeat: last ? { days: 30, amount: last.amount } : null, undo: pUndo };
}
function mockPlatform<T>(method: string, path: string, body: unknown): T {
  const b = (body ?? {}) as Record<string, unknown>;
  if (path === "/platform/me") return { name: "Артём", kinds: KINDS, extend_days: [30, 90, 365] } as T;
  if (path === "/platform/clubs" && method === "GET") {
    const items = pClubs.map((c) => {
      const card = pCard(c);
      const problems = [...(c.mark === "unpaid" ? ["не оплачено с 08.12.2026 — уже 5 дней"] : []), ...(c.bot ? [] : ["бот не подключён"])];
      return { id: c.id, name: c.name, kind: card.kind_title, bot: c.bot, mark: card.mark, problems };
    }).sort((x, y) => Number(!x.problems.length) - Number(!y.problems.length));
    const marks = items.map((i) => i.mark);
    const summary = { paid: marks.filter((m) => m === "ok" || m === "soon").length, unpaid: marks.filter((m) => m === "unpaid").length,
      off: marks.filter((m) => m === "off").length, month: "декабрь", month_total: "60000" };
    return { items, attention: items.filter((i) => i.problems.length).length, summary } as T;
  }
  if (path === "/platform/clubs" && method === "POST") {
    const name = String(b.name ?? "").trim();
    if (name.length < 2) throw new ApiError(422, "bad_name", "Название — от 2 до 128 символов");
    const c = { id: pClubs.length + 1, name, kind: String(b.kind), bot: null, mark: "soon", owner: null, rules: null, disabled: false };
    pClubs.push(c);
    return pCard(c) as T;
  }
  const c = pFind(path);
  const tail = path.split("/").slice(4).join("/");
  if (tail === "" && method === "GET") return pCard(c) as T;
  if (tail === "kind") { c.kind = String(b.kind); return pCard(c) as T; }
  if (tail === "name") {
    const name = String(b.name ?? "").trim();
    if (name.length < 2) throw new ApiError(422, "bad_name", "Название — от 2 до 128 символов");
    c.name = name;
    return pCard(c) as T;
  }
  if (tail === "" && method === "DELETE") {
    if (!c.disabled) throw new ApiError(409, "club_active", "Сначала отключите доступ заведению");
    if (String(b.confirm ?? "").trim().toLowerCase() !== c.name.toLowerCase()) throw new ApiError(422, "confirm_mismatch", "Название не совпало — ничего не удалено");
    pClubs.splice(pClubs.indexOf(c), 1);
    return { deleted: c.name } as T;
  }
  if (tail === "bot") {
    const token = String(b.token ?? "");
    if (!/^\d+:[\w-]{30,}$/.test(token)) throw new ApiError(422, "bad_token", "Это не похоже на токен бота. Скопируйте токен из @BotFather целиком");
    c.bot = c.bot ?? `${c.name.toLowerCase().replace(/[^a-z]/g, "") || "club"}_bot`;
    return pCard(c) as T;
  }
  if (tail === "poster/send") return { sent: true } as T;
  if (tail === "billing") return pBilling(c) as T;
  if (tail === "extend") {
    if (b.amount) pPayments.unshift({ paid_at: new Date().toISOString(), amount: String(b.amount).replace(/\s/g, ""), currency: "KZT", comment: "через пульт в Mini App" });
    c.mark = "ok";
    pUndo = { at: new Date().toISOString(), payment: Boolean(b.amount) };
    return pBilling(c) as T;
  }
  if (tail === "undo-extend") {
    if (!pUndo) throw new ApiError(409, "nothing_to_undo", "Отменять нечего");
    if (pUndo.payment) pPayments.shift();
    pUndo = null;
    c.mark = "unpaid";
    return pBilling(c) as T;
  }
  if (tail === "access") { c.disabled = !b.enabled; return pCard(c) as T; }
  if (tail === "rules") { c.rules = String(b.text ?? "").trim(); return pCard(c) as T; }
  if (tail === "qr") return new Blob([QR_PNG], { type: "image/png" }) as T;
  if (tail === "data") return { guests: 57, plays: 128, codes: 49, active_codes: 8, log: 63, waiting: 12, after_visit: c.kind === "barber", limit: "7 дн." } as T;
  if (tail === "reset-waits") return { reset: 12 } as T;
  if (tail.endsWith("reset-registration")) return { reset: true } as T;
  if (tail === "wipe") {
    if (String(b.confirm ?? "").trim().toLowerCase() !== c.name.toLowerCase()) throw new ApiError(422, "confirm_mismatch", "Название не совпало — ничего не удалено");
    return { guests: 57, plays: 128, codes: 49, log: 63 } as T;
  }
  throw new ApiError(404, "not_found", "Не найдено");
}
// 1×1 белый PNG — вместо настоящего QR в моке.
const QR_PNG = Uint8Array.from(atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="), (ch) => ch.charCodeAt(0));

// --- Касса (&staff) ---------------------------------------------------------------------
const adminGuest = { id: 1, name: "Никита", username: "nikita", phone: "…1285",
  club_login: params.get("kind") ? null : "nikita_77" };
let redeemed = false;
let credit = false;

const guestRows: GuestRow[] = [
  { ...adminGuest, registered: true, status: "регистрация завершена", plays: 6, last_play: iso(Date.now() - DAY), active_codes: 1 },
  { id: 2, name: "Аружан", username: "aru", phone: "…4410", club_login: params.get("kind") ? null : "aru_pro",
    registered: true, status: "регистрация завершена", plays: 2, last_play: iso(Date.now() - 3 * DAY), active_codes: 0 },
  { id: 3, name: "Дамир", username: null, phone: "—", club_login: null, registered: false,
    status: "нет номера телефона", plays: 0, last_play: null, active_codes: 0 },
];

function guestView(): GuestView {
  return {
    card: { ...guestRows[0], active_codes: redeemed ? 0 : 1, since: iso(Date.now() - 30 * DAY), redeemed: redeemed ? 3 : 2,
      expired: 1, games_on: true, next_play: iso(Date.now() + 2 * DAY),
      recent: [{ code: "GG-9QW2TR", title: "1 час игры", status: redeemed ? "redeemed" : "active", created_at: iso(Date.now() - DAY) },
               { code: "GG-K7M2PA", title: "Напиток", status: "expired", created_at: iso(Date.now() - 20 * DAY) }] },
    kind: "guest", guest: adminGuest, after_visit: afterVisit, visit_words: mockLabels(),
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

// Игры и призы, сотрудники, оформление — состояние живёт до перезагрузки страницы.
const barber = params.get("kind") === "barber";
let games: GamesState = {
  games: [{ type: "wheel", title: "Колесо", enabled: true }, { type: "cups", title: "Стаканчики", enabled: true },
          { type: "case", title: "Кейс", enabled: false }],
  after_visit: afterVisit, visit_words: mockLabels(), visit_days: 14, cooldown_seconds: 7 * 86400,
  cooldowns: [{ seconds: 86400, title: "1 день" }, { seconds: 3 * 86400, title: "3 дня" },
              { seconds: 7 * 86400, title: "7 дней" }, { seconds: 30 * 86400, title: "30 дней" }],
  prizes: [], warnings: [], max_prizes: 12, max_ttl_days: 365, example: "🎮 1 час игры",
};
let prizeRows: Omit<AdminPrize, "chance" | "rarity">[] = [
  { id: 1, title: "1 час игры", emoji: "🎮", weight: 40, is_empty: false, ttl_days: 14, image_url: null },
  { id: 2, title: "Напиток", emoji: "🥤", weight: 15, is_empty: false, ttl_days: 7, image_url: null },
  { id: 3, title: "Ночной пакет", emoji: "🌙", weight: 5, is_empty: false, ttl_days: 14, image_url: null },
  { id: 4, title: "Повезёт в следующий раз", emoji: "😔", weight: 40, is_empty: true, ttl_days: 14, image_url: null },
];
let nextPrizeId = 5;

function gamesState(): GamesState {
  const total = prizeRows.reduce((s, p) => s + p.weight, 0);
  const prizes = prizeRows.map((p) => {
    const share = total ? p.weight / total : 0;
    const rarity = p.is_empty ? "empty" : share <= 0.05 ? "legendary" : share <= 0.2 ? "rare" : "common";
    return { ...p, chance: Math.round(share * 1000) / 10, rarity } as AdminPrize;
  });
  return { ...games, prizes, warnings: total === 100 ? [] : [`Сумма шансов ${total}, а не 100: проценты пересчитаны автоматически.`] };
}

let staff: StaffState = {
  items: [{ telegram_id: 1, name: "Вы", role: "owner", title: "суперадмин", me: true, removable: false },
          { telegram_id: 2, name: "Аня (@anya)", role: "admin", title: "админ", me: false, removable: true }],
  can_invite_owner: false, invite_hours: 24,
};

// Поменяли оформление во вкладке «Админ» — /me отдаёт новое (как сервер).
let brandTouched = false;
let brand: BrandingState = {
  palette_matters: !barber, palettes: Object.entries(PALETTES).map(([key, p]) => ({ key, title: key, accent: p.accent })),
  palette: "classic", style_choice: !params.get("kind"), style: mockStyle ?? "tiles",
  styles: [{ key: "minimal", title: "Минимализм" }, { key: "tiles", title: "Плитка" }],
  code_prefix: "GG", logo_url: null,
  custom: { minimal: barber, has_draft: false, accent: null, rim: null,
    background: barber ? null : { color: null, color2: null, image_url: null }, font: null,
    fonts: [{ key: "russo", title: "Russo One — игровой" }, { key: "play", title: "Play — строгий" },
            { key: "unbounded", title: "Unbounded — широкий" }],
    images: [{ key: "cup", title: "Стаканчик", url: null }, { key: "hub", title: "Центр колеса", url: null }] },
};

function admin2<T>(method: string, path: string, body: unknown): T | undefined {
  const owner = params.get("staff") === "owner";
  const b = (body ?? {}) as Record<string, unknown>;
  const forbid = (text: string) => { throw new ApiError(403, "forbidden", text); };
  const image = () => (body instanceof Blob ? URL.createObjectURL(body) : null);
  if (method === "GET" && path === "/admin/me") {
    return { role: owner ? "superadmin" : "admin", after_visit: barber,
      can: { prizes: owner, staff: owner, branding: owner || !barber, customize: owner, info: owner } } as T;
  }
  if (method === "GET" && path.startsWith("/admin/guests?")) {
    const q = new URLSearchParams(path.split("?")[1]).get("q")?.toLowerCase();
    if (q) {
      const items = guestRows.filter((g) => [g.name, g.username, g.club_login, g.phone].some((v) => v?.toLowerCase().includes(q)));
      return { items, more: false } as T;
    }
    return { items: guestRows, page: 0, pages: 1, summary: { total: 3, registered: 2, with_prizes: 1 } } as T;
  }
  if (path.startsWith("/admin/games") || path.startsWith("/admin/prizes") || path === "/admin/cooldown") {
    if (!owner) forbid("Игры и призы меняет суперадмин");
    const id = Number(path.split("/")[3]);
    const prize = prizeRows.find((p) => p.id === id);
    if (method === "POST" && path.startsWith("/admin/games/")) {
      games = { ...games, games: games.games.map((g) => (g.type === path.split("/")[3] ? { ...g, enabled: Boolean(b.enabled) } : g)) };
      if (!games.games.some((g) => g.enabled)) {
        games.games[0].enabled = true;
        throw new ApiError(422, "game_error", "Хотя бы одна игра должна оставаться включённой");
      }
    } else if (path === "/admin/cooldown") {
      games = { ...games, cooldown_seconds: Number(b.seconds) };
    } else if (method === "POST" && path === "/admin/prizes") {
      const title = String(b.title ?? "").trim();
      const weight = Number(b.weight);
      if (!b.empty && !title) throw new ApiError(422, "prize_error", "Название — от 1 до 128 символов");
      if (!(weight >= 1)) throw new ApiError(422, "prize_error", "Шанс — целое число от 1 до 100000, например 20");
      const [emoji, ...rest] = title.split(" ");
      const hasEmoji = /\p{Extended_Pictographic}/u.test(emoji ?? "");
      prizeRows = [...prizeRows, { id: nextPrizeId++, title: b.empty && !title ? "Повезёт в следующий раз" : hasEmoji ? rest.join(" ") : title,
        emoji: hasEmoji ? emoji : b.empty ? "😔" : null, weight, is_empty: Boolean(b.empty), ttl_days: Number(b.ttl_days ?? 14), image_url: null }];
    } else if (prize && method === "PATCH") {
      prizeRows = prizeRows.map((p) => (p.id === id ? { ...p, ...(b.title ? { title: String(b.title) } : {}),
        ...(b.weight ? { weight: Number(b.weight) } : {}), ...(b.ttl_days ? { ttl_days: Number(b.ttl_days) } : {}) } : p));
    } else if (prize && method === "DELETE" && path.endsWith("/image")) {
      prizeRows = prizeRows.map((p) => (p.id === id ? { ...p, image_url: null } : p));
    } else if (prize && method === "PUT") {
      prizeRows = prizeRows.map((p) => (p.id === id ? { ...p, image_url: image() } : p));
    } else if (prize && method === "DELETE") {
      if (prizeRows.filter((p) => !p.is_empty).length === 1 && !prize.is_empty) {
        throw new ApiError(422, "prize_error", "Нельзя выключить последний приз с промокодом: останутся только пустые");
      }
      prizeRows = prizeRows.filter((p) => p.id !== id);
    } else if (method !== "GET") {
      throw new ApiError(404, "prize_not_found", "Приз не найден");
    }
    return gamesState() as T;
  }
  if (path.startsWith("/admin/staff")) {
    if (!owner) forbid("Сотрудниками управляет суперадмин");
    if (method === "POST") {
      return { link: "https://t.me/test_club_bot?start=inv_Q2x5mN8pR4tV7wZ1aB3cD", expires_at: iso(Date.now() + DAY) } as T;
    }
    if (method === "DELETE") staff = { ...staff, items: staff.items.filter((s) => s.telegram_id !== Number(path.split("/")[3])) };
    return staff as T;
  }
  if (path === "/admin/info") {
    if (method === "PUT") Object.assign(venue, Object.fromEntries(Object.entries(b).map(([k, v]) => [k, String(v ?? "")])));
    return { ...venue, limits: { address: 200, hours: 300 } } as T;
  }
  if (path === "/admin/info/photo") {
    venue.photo_url = method === "PUT" ? "https://picsum.photos/seed/barber/1280/720" : null;
    return { ...venue, limits: { address: 200, hours: 300 } } as T;
  }
  if (path.startsWith("/admin/branding")) {
    if (!owner && barber) forbid("Оформление этого заведения меняет суперадмин");
    const c = brand.custom!;
    const draft = (values: Partial<NonNullable<BrandingState["custom"]>>) => {
      if (!owner) forbid("Своё оформление меняет суперадмин");
      brand = { ...brand, custom: { ...c, ...values, has_draft: true } };
    };
    if (method !== "GET") brandTouched = true;
    if (method === "POST" && path === "/admin/branding") {
      if (b.code_prefix !== undefined && !/^[A-Z]{2,4}$/.test(String(b.code_prefix))) {
        throw new ApiError(422, "branding_error", "Префикс — от 2 до 4 латинских букв, например CA");
      }
      brand = { ...brand, ...(b as Partial<BrandingState>) };
    } else if (path === "/admin/branding/logo") {
      brand = { ...brand, logo_url: method === "PUT" ? image() : null };
    } else if (path === "/admin/branding/custom") {
      if (b.accent) draft({ accent: String(b.accent) });
      if (b.rim) draft({ rim: String(b.rim) });
      if (b.background) draft({ background: { color: String(b.background), color2: null, image_url: null } });
      if (b.font) draft({ font: String(b.font) });
    } else if (path.startsWith("/admin/branding/custom/images/")) {
      const key = path.split("/").pop();
      if (key === "bg_image") draft({ background: { color: null, color2: null, image_url: image() } });
      else draft({ images: c.images.map((i) => (i.key === key ? { ...i, url: image() } : i)) });
    } else if (method === "DELETE" && path.startsWith("/admin/branding/custom/")) {
      const key = path.split("/").pop()!;
      if (key === "font" || key === "accent" || key === "rim") draft({ [key]: null });
      else if (key === "background" || key === "bg_image") draft({ background: { color: null, color2: null, image_url: null } });
      else draft({ images: c.images.map((i) => (i.key === key ? { ...i, url: null } : i)) });
    } else if (path.endsWith("/publish")) {
      if (!c.has_draft) throw new ApiError(409, "nothing_to_publish", "Изменений нет — публиковать нечего");
      brand = { ...brand, custom: { ...c, has_draft: false } };
    } else if (path.endsWith("/discard")) {
      brand = { ...brand, custom: { ...c, has_draft: false } };
    }
    return { ...brand, custom: owner ? brand.custom : null } as T;
  }
  return undefined;
}

function mockAdmin<T>(key: string, body: unknown): T {
  const [method, path] = key.split(" ");
  const extra = admin2<T>(method, path, body);
  if (extra !== undefined) return extra;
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

// --- Карточка заведения ----------------------------------------------------------------------
const venue = {
  address: "Алматы, ул. Абая 10", hours: "Пн–Пт 10:00–21:00\nСб–Вс 11:00–20:00", phone: "+7 701 123 45 67",
  instagram: "barber_king", booking: "https://wa.me/77011234567", map: "https://2gis.kz/almaty",
  photo_url: "https://picsum.photos/seed/barber/1280/720" as string | null,
};
function venuePublic() {
  return {
    address: venue.address || null, hours: venue.hours || null, phone: venue.phone || null,
    phone_url: venue.phone ? `tel:+${venue.phone.replace(/\D/g, "")}` : null,
    booking_url: venue.booking || null, map_url: venue.map || null, instagram: venue.instagram || null,
    instagram_url: venue.instagram ? `https://instagram.com/${venue.instagram}` : null, photo_url: venue.photo_url,
  };
}

function mockLabels() {
  return params.get("kind") === "coffee"
    ? { acc: "покупку", gen: "покупки", many: "покупок", marked: "Покупка отмечена" }
    : { acc: "визит", gen: "визита", many: "визитов", marked: "Визит отмечен" };
}
