// Клиент API бэкенда. Каждый запрос подписан initData от Telegram,
// а X-Bot-Id говорит серверу, через какого бота открыт Mini App (?bot= в адресе).

import { tg } from "./telegram";
import { mockFetch, mockShareContact } from "./mock";

export type ImageKey = "card_wheel" | "card_cups" | "card_case" | "cup" | "case" | "hub";

/** null — стандартное. */
export interface CustomBranding {
  accent: string | null;
  accent_text: string | null;
  rim: string | null;
  font: string | null;
  background: { color: string | null; color2: string | null; image_url: string | null };
  images: Record<ImageKey, string | null>;
}

export interface Branding {
  palette: string;
  accent: string;
  wheel: string[];
  empty: string;
  rim: string;
  code_prefix: string;
  logo_url: string | null;
  /** Своё оформление клуба; нет у сервера старой версии. */
  custom?: CustomBranding;
  /** false — клуб не настраивал оформление: цвета кнопок берутся из темы Telegram. */
  customized: boolean;
}

export type GameType = "wheel" | "cups" | "case";

/** Редкость приза — по его доле среди призов игры. Самих шансов сервер не отдаёт. */
export type Rarity = "legendary" | "rare" | "common" | "empty";

export interface Game {
  type: GameType;
  title: string;
  enabled: boolean;
  cooldown_seconds: number;
  next_play_at: string | null;
}

/** Слова типа заведения: «Игры кофейни», «бариста». Нет у сервера старой версии. */
export interface Words {
  type: string;
  genitive: string;
  dative: string;
  staff: string;
  /** За что начисляется попытка: «визит» (барбершоп) или «покупка» (кофейня). Нет у сервера старой версии. */
  visit?: string;
  visit_gen?: string;
  visit_acc?: string;
  visits?: string;
  after_each?: string;
  marker?: string;
}

/** Слова экранов сотрудника: «Попытка за визит», «после покупки». */
export interface VisitLabels {
  acc: string;
  gen: string;
  many: string;
  marked: string;
}

export const VISIT_LABELS: VisitLabels = { acc: "визит", gen: "визита", many: "визитов", marked: "Визит отмечен" };

export const CLUB_WORDS: Words = { type: "club", genitive: "клуба", dative: "клубу", staff: "администратору" };

const VISIT_WORDS = { visit: "визит", visit_gen: "визита", visit_acc: "визит", visits: "визитов",
  after_each: "после каждого визита", marker: "мастер" };

export function wordsOf(words?: Words): Required<Words> {
  return { ...CLUB_WORDS, ...VISIT_WORDS, ...words } as Required<Words>;
}

/** Игра после визита (барбершоп). null/нет — игра по таймеру. */
export interface Visit {
  required: boolean;
  has_credit: boolean;
  expires_at: string | null;
  /** Содержимое личного QR гостя; null — гость ещё не зарегистрирован. */
  qr: string | null;
}

/** Вид Mini App по типу заведения: строгий (барбершоп, кофейня) или игровой (ПК-клуб). */
export type Style = "minimal" | "tiles";

export interface Me {
  club: { name: string; timezone: string; words?: Words; style?: Style; info?: VenueInfo | null };
  guest: {
    first_name: string;
    registered: boolean;
    has_phone: boolean;
    has_consent: boolean;
    /** ПК-клуб: логин в системе клуба — обязательный шаг регистрации. Нет у сервера старой версии. */
    login_required?: boolean;
    club_login?: string | null;
  };
  available: boolean;
  games: Game[];
  wheel: { enabled: boolean; cooldown_seconds: number | null; next_spin_at: string | null };
  branding: Branding;
  /** Предпросмотр черновика оформления: играть нельзя. */
  preview?: boolean;
  visit?: Visit | null;
  /** Сотрудник этого заведения — вкладка «Админ». null — гость. */
  staff?: { role: "platform_owner" | "superadmin" | "admin"; title: string } | null;
}

export interface Privacy {
  club: string;
  sections: { title: string; text: string }[];
  policy_url?: string;  // публичная политика обработки данных (/api/legal/privacy)
}

// --- Админ-панель (касса) ----------------------------------------------------------------

export interface AdminGuest {
  id: number;
  name: string;
  username: string | null;
  /** Последние 4 цифры: «…1285». */
  phone: string;
  /** Логин в системе клуба (ПК-клуб). */
  club_login?: string | null;
}

export type CodeResult = "valid" | "redeemed" | "already_redeemed" | "expired" | "not_found" | "rate_limited";

export interface CodeCheck {
  kind: "code";
  result: CodeResult;
  code: string;
  message?: string;
  prize: { title: string; created_at: string; expires_at: string; redeemed_at: string | null } | null;
  guest: AdminGuest | null;
  redeemed_by: string | null;
}

/** Экран гостя по его QR (барбершоп): визит и призы к погашению. */
export interface GuestView {
  kind: "guest";
  guest: AdminGuest;
  after_visit: boolean;
  visit_words?: VisitLabels;
  credit: { expires_at: string } | null;
  codes: { code: string; title: string; expires_at: string }[];
  more_codes: number;
  /** Сводка по гостю; нет у сервера старой версии. */
  card?: GuestCardInfo | null;
}

export type ScanResult = CodeCheck | GuestView;

/** Права сотрудника: какие разделы админ-панели ему видны (решает сервер). */
export interface AdminCan {
  prizes: boolean;
  staff: boolean;
  branding: boolean;
  customize: boolean;
  /** Карточка заведения (суперадмин и владелец). Нет у сервера старой версии. */
  info?: boolean;
}

/** Карточка заведения для гостя: готовые ссылки (только https://, телефон — tel:). */
export interface VenueInfo {
  address: string | null;
  hours: string | null;
  phone: string | null;
  phone_url: string | null;
  booking_url: string | null;
  map_url: string | null;
  instagram: string | null;
  instagram_url: string | null;
  photo_url: string | null;
}

/** Форма карточки: значения как ввели («» — пусто). */
export interface VenueForm {
  address: string;
  hours: string;
  phone: string;
  instagram: string;
  booking: string;
  map: string;
  photo_url: string | null;
  limits: { address: number; hours: number };
}

export interface AdminMe {
  role: "platform_owner" | "superadmin" | "admin";
  after_visit: boolean;
  can: AdminCan;
}

/** Строка списка гостей. */
export interface GuestRow extends AdminGuest {
  registered: boolean;
  status: string;
  plays: number;
  last_play: string | null;
  active_codes: number;
}

export interface GuestCardInfo extends GuestRow {
  since: string;
  redeemed: number;
  expired: number;
  games_on: boolean;
  next_play: string | null;
  recent: { code: string; title: string; status: PrizeStatus; created_at: string }[];
}

export interface GuestList {
  items: GuestRow[];
  page?: number;
  pages?: number;
  more?: boolean;
  summary?: { total: number; registered: number; with_prizes: number };
}

export interface AdminPrize {
  id: number;
  title: string;
  emoji: string | null;
  weight: number;
  /** Настоящий шанс, %. */
  chance: number;
  rarity: Rarity;
  is_empty: boolean;
  ttl_days: number;
  image_url: string | null;
}

export interface GamesState {
  games: { type: GameType; title: string; enabled: boolean }[];
  after_visit: boolean;
  visit_words?: VisitLabels;
  visit_days: number;
  cooldown_seconds: number;
  cooldowns: { seconds: number; title: string }[];
  prizes: AdminPrize[];
  warnings: string[];
  max_prizes: number;
  max_ttl_days: number;
  example: string;
}

export interface StaffMember {
  telegram_id: number;
  name: string;
  role: "owner" | "admin";
  title: string;
  me: boolean;
  removable: boolean;
}

export interface StaffState {
  items: StaffMember[];
  can_invite_owner: boolean;
  invite_hours: number;
}

export interface BrandingState {
  palette_matters: boolean;
  palettes: { key: string; title: string; accent: string }[];
  palette: string;
  style_choice: boolean;
  style: Style;
  styles: { key: Style; title: string }[];
  code_prefix: string;
  logo_url: string | null;
  /** Своё оформление — только суперадмину; null — нет прав. */
  custom: {
    minimal: boolean;
    has_draft: boolean;
    accent: string | null;
    rim: string | null;
    background: { color: string | null; color2: string | null; image_url: string | null } | null;
    font: string | null;
    fonts: { key: string; title: string }[];
    images: { key: string; title: string; url: string | null }[];
  } | null;
}

export interface Today {
  plays: number;
  by_game: { title: string; count: number }[];
  codes_issued: number;
  redeemed: number;
  new_guests: number;
  failed_checks: number;
  redeemed_by: { name: string; count: number }[];
  visits: {
    today: number;
    by_staff: { name: string; count: number }[];
    window_days: number;
    /** «визитов» или «покупок». */
    label?: string;
    total: number;
    guests: number;
    returning: number;
  } | null;
}

export interface Sector {
  id: number;
  title: string;
  emoji: string | null;
  is_empty: boolean;
  rarity: Rarity;
  /** Картинка приза; null — стандартный значок. */
  image_url?: string | null;
}

export interface SpinResult {
  prize: Sector;
  /** Стаканчики: что было под каждым (выбранный — под индексом выбора). */
  layout: Sector[] | null;
  code: { code: string; expires_at: string } | null;
  /** null — режим «после визита»: следующая игра после следующего визита. */
  next_spin_at: string | null;
}

export type PrizeStatus = "active" | "redeemed" | "expired";

export interface Prize {
  code: string;
  title: string;
  emoji: string | null;
  image_url?: string | null;
  status: PrizeStatus;
  created_at: string;
  expires_at: string;
  redeemed_at: string | null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public nextSpinAt: string | null = null,
  ) {
    super(message);
  }
}

const params = new URLSearchParams(window.location.search);
const botId = params.get("bot");
/** Пульт владельца платформы: Mini App открыт из бота-пульта (?platform=1). */
export const isPlatform = params.has("platform");
/** Заведение, открытое в пульте: разделы /admin/* идут от его имени (заголовок X-Club-Id). */
let platformClub: number | null = null;
export function setPlatformClub(id: number | null): void {
  platformClub = id;
}
/** Мок-режим: интерфейс без Telegram и бэкенда, только при `npm run dev` и ?mock. */
export const isMock = import.meta.env.DEV && params.has("mock");

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

// Настройки, которые видны в самом приложении: оформление, игры, призы, лимит.
const SETTINGS_PATHS = ["/admin/branding", "/admin/games", "/admin/prizes", "/admin/cooldown", "/admin/info"];
const SETTINGS_EVENT = "app:settings-changed";

/** Подписка на «настройки заведения изменились» — приложение перечитывает /me и сразу применяет. */
export function onSettingsChanged(callback: () => void): () => void {
  window.addEventListener(SETTINGS_EVENT, callback);
  return () => window.removeEventListener(SETTINGS_EVENT, callback);
}

async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
  const result = await send<T>(method, path, body);
  if (method !== "GET" && SETTINGS_PATHS.some((p) => path.startsWith(p))) {
    window.dispatchEvent(new Event(SETTINGS_EVENT));
  }
  return result;
}

async function send<T>(method: Method, path: string, body?: unknown): Promise<T> {
  if (isMock) return mockFetch<T>(method, path, body);
  const file = body instanceof Blob;

  const initData = tg?.initData;
  if (!initData || (!botId && !isPlatform)) {
    throw new ApiError(401, "unauthorized", isPlatform ? "Откройте пульт из бота платформы" : "Откройте игру из бота клуба");
  }
  const who: Record<string, string> = isPlatform
    ? { "X-Platform": "1", ...(platformClub ? { "X-Club-Id": String(platformClub) } : {}) }
    : { "X-Bot-Id": botId! };
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: {
        Authorization: `tma ${initData}`,
        ...who,
        ...(params.has("preview") ? { "X-Preview": "1" } : {}),
        ...(body === undefined ? {} : { "Content-Type": file ? (body as Blob).type || "application/octet-stream" : "application/json" }),
      },
      body: body === undefined ? undefined : file ? (body as Blob) : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network", "Нет связи с сервером. Проверьте интернет");
  }
  if (response.ok && response.headers.get("content-type")?.startsWith("image/")) {
    return (await response.blob()) as T;
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const d = data?.detail ?? {};
    throw new ApiError(
      response.status,
      d.code ?? "error",
      d.message ?? "Что-то пошло не так, попробуйте позже",
      d.next_spin_at ?? null,
    );
  }
  return data as T;
}

export interface PlatformClubRow {
  id: number;
  name: string;
  kind: string;
  bot: string | null;
  /** ok — оплачено, soon — скоро к оплате, unpaid — не оплачено, off — доступ отключён. */
  mark: "ok" | "soon" | "unpaid" | "off";
  problems: string[];
}

export interface PlatformCard {
  id: number;
  name: string;
  kind: string;
  kind_title: string;
  after_visit: boolean;
  timezone: string;
  bot: string | null;
  link: string | null;
  subscription: string;
  mark: PlatformClubRow["mark"];
  disabled: boolean;
  /** Удалить целиком можно только отключённое заведение. */
  can_delete?: boolean;
  games: string[];
  prizes: number;
  limit: string;
  period: { plays: number; redeemed: number; visits: number; visits_label?: string };
  owner: string | null;
  admins: number;
  rules: string | null;
  rules_max: number;
  rules_template?: string;  // шаблон правил под тип заведения (services/legal.py)
  /** Карточка заведения для гостя заполнена. */
  info?: boolean;
  warnings: string[];
  /** «Готово к запуску»: шаги, пока не все сделаны; null — всё готово. */
  launch: { key: string; title: string; done: boolean; hint: string; section: string | null }[] | null;
}

export interface PlatformBilling {
  subscription: string;
  extend_days: number[];
  /** «Как в прошлый раз»: срок и сумма последней оплаты. */
  repeat: { days: number; amount: string } | null;
  payments: { paid_at: string; amount: string; currency: string; comment: string | null }[];
  /** Последнее продление можно отменить 7 дней: когда продлили и была ли записана оплата. */
  undo?: { at: string; payment: boolean } | null;
}

/** Сводка на главной пульта. */
export interface PlatformSummary {
  paid: number;
  unpaid: number;
  off: number;
  month: string;
  month_total: string;
}

export interface PlatformData {
  guests: number;
  plays: number;
  codes: number;
  active_codes: number;
  log: number;
  waiting: number;
  after_visit: boolean;
  limit: string;
}

export const api = {
  me: () => request<Me>("GET", "/me"),
  prizesOf: (game: GameType) => request<{ prizes: Sector[] }>("GET", `/games/${game}`).then((r) => r.prizes),
  play: (game: GameType, choice?: number) =>
    request<SpinResult>("POST", `/play/${game}`, choice === undefined ? undefined : { choice }),
  prizes: () => request<{ prizes: Prize[] }>("GET", "/prizes").then((r) => r.prizes),
  rules: () => request<{ club: string; rules: string | null; words?: Words }>("GET", "/rules"),
  consent: () => request<{ registered: boolean }>("POST", "/consent"),
  privacy: () => request<Privacy>("GET", "/privacy"),
  forget: () => request<{ deleted: boolean }>("POST", "/forget"),
  login: (login: string) => request<{ club_login: string; registered: boolean }>("POST", "/login", { login }),
  admin: {
    scan: (text: string) => request<ScanResult>("POST", "/admin/scan", { text }),
    redeem: (code: string) => request<CodeCheck>("POST", "/admin/redeem", { code }),
    guest: (id: number) => request<GuestView>("GET", `/admin/guests/${id}`),
    visit: (id: number) => request<GuestView>("POST", `/admin/guests/${id}/visit`),
    today: () => request<Today>("GET", "/admin/today"),
    me: () => request<AdminMe>("GET", "/admin/me"),
    guests: (page: number, q = "") =>
      request<GuestList>("GET", `/admin/guests?${new URLSearchParams(q ? { q } : { page: String(page) })}`),
    games: () => request<GamesState>("GET", "/admin/games"),
    toggleGame: (game: GameType, enabled: boolean) => request<GamesState>("POST", `/admin/games/${game}`, { enabled }),
    cooldown: (seconds: number) => request<GamesState>("POST", "/admin/cooldown", { seconds }),
    addPrize: (p: { title: string; weight: number; empty: boolean; ttl_days?: number }) =>
      request<GamesState>("POST", "/admin/prizes", p),
    changePrize: (id: number, p: { title?: string; weight?: number; ttl_days?: number }) =>
      request<GamesState>("PATCH", `/admin/prizes/${id}`, p),
    disablePrize: (id: number) => request<GamesState>("DELETE", `/admin/prizes/${id}`),
    prizeImage: (id: number, file: Blob | null) =>
      file ? request<GamesState>("PUT", `/admin/prizes/${id}/image`, file) : request<GamesState>("DELETE", `/admin/prizes/${id}/image`),
    staff: () => request<StaffState>("GET", "/admin/staff"),
    invite: (role: "admin" | "owner") => request<{ link: string; expires_at: string }>("POST", "/admin/staff/invite", { role }),
    removeStaff: (id: number) => request<StaffState>("DELETE", `/admin/staff/${id}`),
    info: () => request<VenueForm>("GET", "/admin/info"),
    setInfo: (changes: Partial<Omit<VenueForm, "photo_url" | "limits">>) => request<VenueForm>("PUT", "/admin/info", changes),
    infoPhoto: (file: Blob | null) =>
      file ? request<VenueForm>("PUT", "/admin/info/photo", file) : request<VenueForm>("DELETE", "/admin/info/photo"),
    branding: () => request<BrandingState>("GET", "/admin/branding"),
    setBranding: (b: { palette?: string; style?: Style; code_prefix?: string }) => request<BrandingState>("POST", "/admin/branding", b),
    logo: (file: Blob | null) =>
      file ? request<BrandingState>("PUT", "/admin/branding/logo", file) : request<BrandingState>("DELETE", "/admin/branding/logo"),
    setCustom: (c: { accent?: string; rim?: string; background?: string; font?: string }) =>
      request<BrandingState>("POST", "/admin/branding/custom", c),
    removeCustom: (key: string) => request<BrandingState>("DELETE", `/admin/branding/custom/${key}`),
    customImage: (key: string, file: Blob) => request<BrandingState>("PUT", `/admin/branding/custom/images/${key}`, file),
    publish: () => request<BrandingState>("POST", "/admin/branding/custom/publish"),
    discard: () => request<BrandingState>("POST", "/admin/branding/custom/discard"),
  },
  platform: {
    me: () => request<{ name: string; kinds: { key: string; title: string }[]; extend_days: number[] }>("GET", "/platform/me"),
    clubs: () => request<{ items: PlatformClubRow[]; attention: number; summary?: PlatformSummary }>("GET", "/platform/clubs"),
    create: (name: string, kind: string) => request<PlatformCard>("POST", "/platform/clubs", { name, kind }),
    card: (id: number) => request<PlatformCard>("GET", `/platform/clubs/${id}`),
    rename: (id: number, name: string) => request<PlatformCard>("PUT", `/platform/clubs/${id}/name`, { name }),
    kind: (id: number, kind: string) => request<PlatformCard>("POST", `/platform/clubs/${id}/kind`, { kind }),
    bot: (id: number, token: string) => request<PlatformCard>("POST", `/platform/clubs/${id}/bot`, { token }),
    billing: (id: number) => request<PlatformBilling>("GET", `/platform/clubs/${id}/billing`),
    extend: (id: number, days: number, amount: string) =>
      request<PlatformBilling>("POST", `/platform/clubs/${id}/extend`, { days, amount }),
    undoExtend: (id: number) => request<PlatformBilling>("POST", `/platform/clubs/${id}/undo-extend`),
    access: (id: number, enabled: boolean) => request<PlatformCard>("POST", `/platform/clubs/${id}/access`, { enabled }),
    rules: (id: number, text: string) => request<PlatformCard>("PUT", `/platform/clubs/${id}/rules`, { text }),
    qr: (id: number) => request<Blob>("GET", `/platform/clubs/${id}/qr`),
    posterSend: (id: number) => request<{ sent: boolean }>("POST", `/platform/clubs/${id}/poster/send`),
    data: (id: number) => request<PlatformData>("GET", `/platform/clubs/${id}/data`),
    resetWaits: (id: number) => request<{ reset: number }>("POST", `/platform/clubs/${id}/reset-waits`),
    resetGuest: (id: number, guestId: number) =>
      request<{ reset: boolean }>("POST", `/platform/clubs/${id}/guests/${guestId}/reset-registration`),
    wipe: (id: number, confirm: string) =>
      request<Record<string, number>>("POST", `/platform/clubs/${id}/wipe`, { confirm }),
    remove: (id: number, confirm: string) =>
      request<{ deleted: string }>("DELETE", `/platform/clubs/${id}`, { confirm }),
  },
};

/**
 * Попросить номер телефона: Telegram показывает системное окно и отправляет
 * собственный контакт гостя боту — бот проверяет его и сохраняет номер.
 * Возвращает false, если гость отказался или клиент Telegram слишком старый.
 */
export function shareContact(): Promise<boolean> {
  if (isMock) return mockShareContact();
  return new Promise((resolve) => {
    if (!tg?.requestContact || !tg.isVersionAtLeast("6.9")) return resolve(false);
    tg.requestContact((shared) => resolve(shared));
  });
}

export const canShareContact = () => isMock || Boolean(tg?.requestContact && tg.isVersionAtLeast("6.9"));
