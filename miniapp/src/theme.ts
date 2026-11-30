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
import type { Branding } from "./api";
import { paintTelegram } from "./telegram";

export const BASE_BG = "#090a10";
// cyrillic-ext — казахские буквы. Файл шрифта скачивается, только когда клуб его выбрал.
const FONTS: Record<string, string> = { russo: '"Russo One"', play: '"Play"', unbounded: '"Unbounded"' };

/** Акцент — свой цвет клуба или палитра (по умолчанию фиолетовая). Фон рисует слой .bg-layer. */
export function applyBranding(b: Branding | undefined) {
  const root = document.documentElement;
  const set = (name: string, value: string | null | undefined) =>
    value ? root.style.setProperty(name, value) : root.style.removeProperty(name);
  const c = b?.custom;
  const bg = c?.background;
  set("--accent", c?.accent ?? b?.accent);
  set("--accent-text", c?.accent_text);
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
  paintTelegram(bg?.color ?? BASE_BG);
}
