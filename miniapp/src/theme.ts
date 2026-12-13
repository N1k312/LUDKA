// Оформление клуба: цвета, фон и шрифт. Значения проверены сервером (custom_branding.py).

import "@fontsource/play/cyrillic-ext-400.css";
import "@fontsource/play/cyrillic-400.css";
import "@fontsource/play/cyrillic-ext-700.css";
import "@fontsource/play/cyrillic-700.css";
import "@fontsource/play/latin-400.css";
import "@fontsource/play/latin-700.css";
import "@fontsource/russo-one/cyrillic-400.css";
import "@fontsource/russo-one/latin-400.css";
import "@fontsource/unbounded/cyrillic-ext-400.css";
import "@fontsource/unbounded/cyrillic-400.css";
import "@fontsource/unbounded/cyrillic-ext-700.css";
import "@fontsource/unbounded/cyrillic-700.css";
import "@fontsource/unbounded/latin-400.css";
import "@fontsource/unbounded/latin-700.css";
import type { Branding, Style } from "./api";
import { paintTelegram, tg } from "./telegram";

export const BASE_BG = "#090a10";
export const MINIMAL_BG = "#000000";
export const MINIMAL_LIGHT_BG = "#f2f2f7";
export const MINIMAL_ACCENT = "#ffffff";

// --- Светлая тема (2026-12-13): только у вида «Минимализм»; игровой вид «Плитка» всегда тёмный. ---
// Гость выбирает во вкладке «Ещё»: как в Telegram (по умолчанию), тёмная или светлая. Хранится на телефоне.
export type ThemeChoice = "auto" | "dark" | "light";
const THEME_KEY = "app-theme";
const THEME_EVENT = "app:theme-changed";

export function themeChoice(): ThemeChoice {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "dark" || v === "light" ? v : "auto";
  } catch {
    return "auto";
  }
}

export function setThemeChoice(choice: ThemeChoice): void {
  try {
    if (choice === "auto") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, choice);
  } catch {
    /* без localStorage выбор просто не запомнится */
  }
  window.dispatchEvent(new Event(THEME_EVENT));
}

function systemLight(): boolean {
  if (tg?.colorScheme) return tg.colorScheme === "light";
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ?? false;
}

/** Светлая ли сейчас тема «Минимализма». */
export function isLight(): boolean {
  const choice = themeChoice();
  return choice === "auto" ? systemLight() : choice === "light";
}

/** Тема сменилась: гость выбрал в «Ещё» или поменял тему Telegram. */
export function onThemeChange(callback: () => void): () => void {
  window.addEventListener(THEME_EVENT, callback);
  tg?.onEvent("themeChanged", callback);
  return () => {
    window.removeEventListener(THEME_EVENT, callback);
    tg?.offEvent("themeChanged", callback);
  };
}

/** Кнопки «Минимализма» по умолчанию: белые на тёмном, чёрные на светлом. */
export function minimalButton(): { accent: string; text: string } {
  return isLight() ? { accent: "#000000", text: "#ffffff" } : { accent: MINIMAL_ACCENT, text: "#000000" };
}
// cyrillic-ext — казахские буквы. Файл шрифта скачивается, только когда клуб его выбрал.
const FONTS: Record<string, string> = { russo: '"Russo One"', play: '"Play"', unbounded: '"Unbounded"' };

/** Акцент — свой цвет клуба или палитра (по умолчанию фиолетовая). Фон рисует слой .bg-layer.
 *  «Минимализм» (барбершоп, кофейня): чёрный фон, белые кнопки; палитра и свой фон не действуют,
 *  свой цвет кнопок — действует. */
export function applyBranding(b: Branding | undefined, style: Style | undefined) {
  const root = document.documentElement;
  const set = (name: string, value: string | null | undefined) =>
    value ? root.style.setProperty(name, value) : root.style.removeProperty(name);
  const minimal = style === "minimal";
  const light = minimal && isLight();
  root.dataset.style = minimal ? "minimal" : "tiles";
  root.dataset.theme = light ? "light" : "dark";
  const c = b?.custom;
  const bg = minimal ? undefined : c?.background;
  const button = minimalButton();
  set("--accent", c?.accent ?? (minimal ? button.accent : b?.accent));
  set("--accent-text", c?.accent_text ?? (minimal ? button.text : null));
  set("--bg", bg?.color);
  set("--font", c?.font ? FONTS[c.font] : null);
  set("--font-synthesis", c?.font === "russo" ? "none" : null); // у Russo One нет жирного начертания
  set(
    "--bg-fill",
    bg?.image_url
      ? `linear-gradient(rgba(9, 10, 16, 0.7), rgba(9, 10, 16, 0.82)), url("${bg.image_url}")`
      : bg?.color
        ? `linear-gradient(${bg.color}, ${bg.color2 ?? bg.color})`
        : null,
  );
  root.classList.toggle("custom-bg", Boolean(bg?.image_url || bg?.color));
  paintTelegram(bg?.color ?? (light ? MINIMAL_LIGHT_BG : minimal ? MINIMAL_BG : BASE_BG));
}
