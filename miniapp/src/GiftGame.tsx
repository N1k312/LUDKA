// «Подарок» — кейс в виде «Минимализм» (барбершоп, кофейня; согласовано 2026-12-10):
// коробка трясётся всё сильнее, крышка отлетает, приз выпрыгивает, за ним — лучи цвета
// редкости и искры. Выигрыш уже выбран сервером, здесь только показ.

import { forwardRef, useImperativeHandle, useMemo, useState } from "react";
import type { Sector } from "./api";
import type { CaseHandle } from "./CaseGame";
import { PrizePicture } from "./Icon";
import { MUTED_FILL, RARITY_LABEL, byRarity, rarityOf } from "./rarity";
import { haptic, reducedMotion } from "./telegram";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const SPARKS = 14;
const RAYS = 12;

type Phase = "idle" | "shake" | "open";

export const GiftGame = forwardRef<CaseHandle, { prizes: Sector[] }>(function GiftGame({ prizes }, ref) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [prize, setPrize] = useState<Sector | null>(null);
  // Направления искр — один раз на игру.
  const sparks = useMemo(
    () =>
      Array.from({ length: SPARKS }, (_, i) => {
        const a = Math.random() * 2 * Math.PI;
        const d = 60 + Math.random() * 70;
        return { dx: d * Math.cos(a), dy: d * Math.sin(a) - 30, size: 3 + Math.random() * 4, kind: i % 3 };
      }),
    [],
  );

  useImperativeHandle(ref, () => ({
    async roll(p: Sector) {
      const calm = reducedMotion();
      setPrize(p);
      if (!calm) {
        setPhase("shake");
        for (let i = 0; i < 4; i++) {
          haptic.impact(i < 2 ? "light" : "medium");
          await sleep(220);
        }
      }
      setPhase("open");
      await sleep(calm ? 300 : 900);
    },
  }));

  const level = prize ? rarityOf(prize) : "common";
  return (
    <>
      <div className={`gift gift-${phase} rarity-${level}`} aria-hidden="true">
        <svg className="gift-rays" viewBox="-150 -150 300 300">
          {Array.from({ length: RAYS }, (_, i) => {
            const a = (i / RAYS) * 2 * Math.PI;
            const b = a + 0.12;
            return <path key={i} d={`M0 0 L${150 * Math.cos(a)} ${150 * Math.sin(a)} L${150 * Math.cos(b)} ${150 * Math.sin(b)} Z`} />;
          })}
        </svg>
        {sparks.map((s, i) => (
          <span
            key={i}
            className={`gift-spark gift-spark-${s.kind}`}
            style={{ "--dx": `${s.dx}px`, "--dy": `${s.dy}px`, width: s.size, height: s.size } as React.CSSProperties}
          />
        ))}
        {prize && (
          <div className="gift-prize" style={{ background: MUTED_FILL[level][1] }}>
            <PrizePicture prize={prize} size={22} />
            <span>{prize.is_empty ? "Пусто" : prize.title}</span>
          </div>
        )}
        <svg className="gift-box" viewBox="0 0 146 124">
          <rect x="8" y="34" width="130" height="88" rx="8" fill="#7a2328" />
          <rect x="8" y="34" width="130" height="12" fill="#5e1a1e" />
          <rect x="65" y="34" width="16" height="88" fill="#e5e5e7" />
          <g className="gift-lid">
            <rect x="0" y="14" width="146" height="28" rx="6" fill="#8e2a2f" />
            <rect x="65" y="14" width="16" height="28" fill="#e5e5e7" />
            <path d="M73 14 C56 -16 34 -8 48 10 Z M73 14 C90 -16 112 -8 98 10 Z" fill="#e5e5e7" />
          </g>
        </svg>
      </div>
      <p className="muted game-hint">Что может выпасть:</p>
      <div className="chips">
        {byRarity(prizes).map((p) => (
          <span key={p.id} className={`chip rarity-${rarityOf(p)}`} title={RARITY_LABEL[rarityOf(p)]}>
            <PrizePicture prize={p} size={14} /> {p.is_empty ? "Пусто" : p.title}
          </span>
        ))}
      </div>
    </>
  );
});
