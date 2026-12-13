// Иконки и картинки интерфейса гостя — свои SVG вместо эмодзи: выглядят одинаково
// на любом телефоне и не похожи на шаблон. Цвет — currentColor (наследуется от текста).

import { useState, type ReactNode } from "react";
import type { GameType, Sector } from "./api";

export type IconName =
  | "gamepad" | "gift" | "rules" | "volume" | "mute" | "offline" | "lock" | "alert" | "pause"
  | "tool" | "clock" | "back" | "qr" | "check" | "phone" | "x" | "trophy" | "retry"
  | "wheel" | "cup" | "box" | "chevron" | "more" | "shield" | "trash" | "scan" | "briefcase"
  | "users" | "palette" | "plus" | "image" | "link" | "chart" | "search" | "pin" | "store";

const PATHS: Record<IconName, ReactNode> = {
  gamepad: (
    <>
      <path d="M7 6h10a5 5 0 0 1 4.9 6l-.8 4a3 3 0 0 1-5.2 1.4L14 15h-4l-1.9 2.4A3 3 0 0 1 2.9 16l-.8-4A5 5 0 0 1 7 6z" />
      <path d="M6 11h4M8 9v4" />
      <circle cx="15.5" cy="10.5" r=".9" fill="currentColor" stroke="none" />
      <circle cx="17.5" cy="13" r=".9" fill="currentColor" stroke="none" />
    </>
  ),
  gift: (
    <>
      <rect x="3" y="8" width="18" height="4" rx="1" />
      <path d="M5 12v8a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-8M12 8v13" />
      <path d="M12 8S10.5 3 8 3.5 6.5 8 12 8zM12 8s1.5-5 4-4.5S17.5 8 12 8z" />
    </>
  ),
  rules: (
    <>
      <path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z" />
      <path d="M14 3v5h5M9 13h6M9 17h4" />
    </>
  ),
  volume: (
    <>
      <path d="M11 5 6 9H3v6h3l5 4z" />
      <path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13" />
    </>
  ),
  mute: (
    <>
      <path d="M11 5 6 9H3v6h3l5 4z" />
      <path d="m16 9 5 6M21 9l-5 6" />
    </>
  ),
  offline: (
    <>
      <path d="M3 3l18 18" />
      <path d="M8.5 16.4a5 5 0 0 1 7 0M5 12.9a10 10 0 0 1 5-2.7M19 12.9a10 10 0 0 0-2.4-1.6M2 8.8a15 15 0 0 1 4.2-2.6M10.7 5.1A15 15 0 0 1 22 8.8" />
      <circle cx="12" cy="20" r=".9" fill="currentColor" stroke="none" />
    </>
  ),
  lock: (
    <>
      <rect x="4" y="11" width="16" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </>
  ),
  alert: (
    <>
      <path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" />
      <path d="M12 9v4M12 17h.01" />
    </>
  ),
  pause: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M10 9v6M14 9v6" />
    </>
  ),
  tool: <path d="M14.7 6.3a4 4 0 0 0-5.4 5.2L3 17.8V21h3.2l6.3-6.3a4 4 0 0 0 5.2-5.4l-2.6 2.6-2.4-.6-.6-2.4z" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  back: <path d="m15 18-6-6 6-6" />,
  pin: (
    <>
      <path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z" />
      <circle cx="12" cy="9.5" r="2.5" />
    </>
  ),
  store: (
    <>
      <path d="M4 10v10h16V10" />
      <path d="M3 10 5 4h14l2 6c0 1.7-1.3 2.5-3 2.5S15 11.7 15 10c0 1.7-1.3 2.5-3 2.5S9 11.7 9 10c0 1.7-1.3 2.5-3 2.5S3 11.7 3 10z" />
      <path d="M10 20v-5h4v5" />
    </>
  ),
  qr: (
    <>
      <rect x="3" y="3" width="7" height="7" rx="1" />
      <rect x="14" y="3" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="7" rx="1" />
      <path d="M14 14h3v3h-3zM20 14v.01M14 20h.01M17 20h4v-3" />
    </>
  ),
  check: <path d="m5 12 5 5 9-10" />,
  phone: (
    <>
      <rect x="7" y="2" width="10" height="20" rx="2" />
      <path d="M11 18h2" />
    </>
  ),
  x: <path d="M6 6l12 12M18 6 6 18" />,
  trophy: (
    <>
      <path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0z" />
      <path d="M7 6H4a3 3 0 0 0 3 4M17 6h3a3 3 0 0 1-3 4" />
    </>
  ),
  // Линейные значки игр — для строгого вида «Минимализм».
  wheel: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6 5.6 18.4" />
      <circle cx="12" cy="12" r="2" fill="currentColor" stroke="none" />
    </>
  ),
  cup: (
    <>
      <path d="M5 7h14l-1.6 13a1 1 0 0 1-1 .9H7.6a1 1 0 0 1-1-.9z" />
      <path d="M4 4h16v3H4zM6.2 12h11.6" />
    </>
  ),
  box: (
    <>
      <path d="M3 8.5 12 4l9 4.5v7L12 20l-9-4.5z" />
      <path d="m3 8.5 9 4.5 9-4.5M12 13v7" />
    </>
  ),
  chevron: <path d="m9 6 6 6-6 6" />,
  more: (
    <>
      <circle cx="5" cy="12" r="1.4" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />
      <circle cx="19" cy="12" r="1.4" fill="currentColor" stroke="none" />
    </>
  ),
  shield: (
    <>
      <path d="M12 3 5 6v5c0 4.5 3 8.3 7 10 4-1.7 7-5.5 7-10V6z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  trash: (
    <>
      <path d="M4 7h16M10 11v6M14 11v6" />
      <path d="M6 7l1 13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-13M9 7V4h6v3" />
    </>
  ),
  scan: (
    <>
      <path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3" />
      <path d="M4 12h16" />
    </>
  ),
  briefcase: (
    <>
      <rect x="3" y="7" width="18" height="13" rx="2" />
      <path d="M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M3 13h18" />
    </>
  ),
  retry: (
    <>
      <path d="M3 12a9 9 0 1 0 3-6.7L3 8" />
      <path d="M3 3v5h5" />
    </>
  ),
  users: (
    <>
      <circle cx="9" cy="8" r="3.5" />
      <path d="M2.5 20c.6-3.6 3.2-6 6.5-6s5.9 2.4 6.5 6M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.4c2 .8 3.2 2.8 3.5 5.6" />
    </>
  ),
  palette: (
    <>
      <path d="M12 3a9 9 0 0 0 0 18c1.2 0 1.8-.8 1.8-1.7 0-1.2-1-1.6-1-2.6s.8-1.7 1.9-1.7H17a4 4 0 0 0 4-4c0-4.4-4-8-9-8z" />
      <circle cx="7.5" cy="11" r="1" fill="currentColor" stroke="none" />
      <circle cx="10" cy="7" r="1" fill="currentColor" stroke="none" />
      <circle cx="15" cy="7.5" r="1" fill="currentColor" stroke="none" />
    </>
  ),
  plus: <path d="M12 5v14M5 12h14" />,
  image: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <circle cx="9" cy="9.5" r="1.8" />
      <path d="m3 17 5-5 4 4 3-3 6 6" />
    </>
  ),
  link: (
    <>
      <path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" />
      <path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" />
    </>
  ),
  chart: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />,
  search: (
    <>
      <circle cx="11" cy="11" r="6.5" />
      <path d="m20 20-4.2-4.2" />
    </>
  ),
};

export function Icon({ name, size = 20, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg
      className={`icon ${className ?? ""}`}
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  );
}

/** Значок приза: подарок или «пусто». Цвет — от редкости (класс rarity-* у родителя). */
export function PrizeIcon({ empty, size = 22 }: { empty: boolean; size?: number }) {
  return <Icon name={empty ? "x" : "gift"} size={size} className="prize-icon" />;
}

/** Картинка с запасным вариантом: не загрузилась — показываем стандартную. */
export function Picture({ src, size, className, fallback }: {
  src: string | null | undefined;
  size?: number;
  className?: string;
  fallback: ReactNode;
}) {
  const [failed, setFailed] = useState<string | null>(null);
  if (!src || failed === src) return <>{fallback}</>;
  return (
    <img className={`picture ${className ?? ""}`} src={src} alt="" width={size} height={size} draggable={false}
      onError={() => setFailed(src)} />
  );
}

/** Приз: своя картинка клуба или значок. Картинка крупнее значка — чтобы её было видно. */
export function PrizePicture({ prize, size = 22, scale = 1.5 }: {
  prize: Pick<Sector, "is_empty" | "image_url">;
  size?: number;
  scale?: number;
}) {
  return (
    <Picture src={prize.image_url} size={Math.round(size * scale)}
      fallback={<PrizeIcon empty={prize.is_empty} size={size} />} />
  );
}

// --- Картинки игр -------------------------------------------------------------------------

function WheelArt({ size }: { size: number }) {
  const colors = ["#ff3d5a", "#22c55e", "#3b82ff", "#22c55e", "#7c5cff", "#22c55e"];
  const r = 20;
  const sector = (i: number) => {
    const a1 = ((i * 60 - 90) * Math.PI) / 180;
    const a2 = (((i + 1) * 60 - 90) * Math.PI) / 180;
    return `M24 26 L${24 + r * Math.cos(a1)} ${26 + r * Math.sin(a1)} A${r} ${r} 0 0 1 ${24 + r * Math.cos(a2)} ${26 + r * Math.sin(a2)} Z`;
  };
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true">
      <circle cx="24" cy="26" r="22" fill="#0f111a" />
      {colors.map((c, i) => <path key={i} d={sector(i)} fill={c} stroke="#0f111a" strokeWidth="1" />)}
      <circle cx="24" cy="26" r="5" fill="#0f111a" stroke="#ffffff" strokeWidth="1.5" />
      <path d="M20 1h8l-4 8z" fill="#ffffff" />
    </svg>
  );
}

export function CupArt({ size, id = "cup-shade" }: { size?: number; id?: string }) {
  return (
    <svg viewBox="0 0 80 100" width={size ? size * 0.8 : undefined} height={size} aria-hidden="true">
      <path d="M10 10 H70 L61 94 Q40 100 19 94 Z" style={{ fill: "var(--cup, var(--accent))" }} />
      <path d="M10 10 H70 L61 94 Q40 100 19 94 Z" fill={`url(#${id})`} />
      <path d="M16 14 H26 L22 88 H19 Z" fill="#ffffff" opacity="0.22" />
      <path d="M13 34 H67 L66 42 H14 Z" fill="#ffffff" opacity="0.85" />
      <path d="M14.5 50 H65.5 L64.7 56 H15.3 Z" fill="#ffffff" opacity="0.5" />
      <rect x="5" y="3" width="70" height="11" rx="5.5" style={{ fill: "var(--cup, var(--accent))" }} />
      <rect x="5" y="3" width="70" height="11" rx="5.5" fill="#ffffff" opacity="0.28" />
      <defs>
        <linearGradient id={id} x1="0" x2="1">
          <stop offset="0" stopColor="#000" stopOpacity="0" />
          <stop offset="0.65" stopColor="#000" stopOpacity="0.08" />
          <stop offset="1" stopColor="#000" stopOpacity="0.38" />
        </linearGradient>
      </defs>
    </svg>
  );
}

/** Кейс: ящик с крышкой и замком. */
export function CaseArt({ size }: { size: number }) {
  return (
    <svg viewBox="0 0 64 56" width={size} height={size * 0.875} aria-hidden="true">
      <rect x="4" y="20" width="56" height="32" rx="5" fill="#1d6b45" />
      <rect x="4" y="20" width="56" height="32" rx="5" fill="url(#case-shine)" />
      <path d="M8 6h48a4 4 0 0 1 4 4v10H4V10a4 4 0 0 1 4-4z" fill="#22c55e" />
      <path d="M4 20h56" stroke="#0f111a" strokeWidth="2" />
      <path d="M14 6v46M50 6v46" stroke="#0f111a" strokeOpacity="0.35" strokeWidth="3" />
      <rect x="26" y="15" width="12" height="13" rx="2.5" fill="#f5c542" stroke="#0f111a" strokeWidth="1.5" />
      <circle cx="32" cy="21.5" r="1.8" fill="#0f111a" />
      <defs>
        <linearGradient id="case-shine" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fff" stopOpacity="0.12" />
          <stop offset="1" stopColor="#000" stopOpacity="0.25" />
        </linearGradient>
      </defs>
    </svg>
  );
}

export function GameArt({ type, size = 40 }: { type: GameType; size?: number }) {
  if (type === "wheel") return <WheelArt size={size} />;
  if (type === "cups") return <CupArt size={size} id="cup-shade-lobby" />;
  return <CaseArt size={size} />;
}
