// Колесо фортуны на SVG. Результат приходит с сервера, колесо лишь докручивается до него.
// Цвет сектора — редкость приза; обод и точка в центре — из оформления клуба.
// В покое колесо медленно вращается (кроме режима «уменьшить движение»).
// «Минимализм»: приглушённые цвета редкости, тусклые огоньки по ободу, стрелка щёлкает
// на каждом секторе, выигравший сектор мигает.

import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import type { Sector } from "./api";
import { PrizeIcon } from "./Icon";
import { MUTED_FILL, RARITY_FILL, rarityOf } from "./rarity";
import { tick as soundTick } from "./sound";
import { haptic, reducedMotion } from "./telegram";

const RADIUS = 100;
const IDLE_DEG_PER_SEC = 4;
const MINIMAL_BULBS = 18;

export interface WheelColors {
  wheel: string[];
  empty: string;
  rim: string;
}

export interface WheelHandle {
  /** Докрутить колесо до сектора; промис завершается, когда колесо остановилось. */
  spinTo(sectorId: number): Promise<void>;
}

const point = (angleDeg: number, r: number) => {
  const a = (angleDeg * Math.PI) / 180;
  return [r * Math.sin(a), -r * Math.cos(a)] as const; // 0° — вверх, по часовой стрелке
};

function sectorPath(center: number, step: number): string {
  const [x1, y1] = point(center - step / 2, RADIUS);
  const [x2, y2] = point(center + step / 2, RADIUS);
  const large = step > 180 ? 1 : 0;
  return `M0 0 L${x1} ${y1} A${RADIUS} ${RADIUS} 0 ${large} 1 ${x2} ${y2} Z`;
}

/** Делит название на строки до ~11 символов, максимум 3 строки. */
function wrap(title: string, max = 11): string[] {
  const lines: string[] = [];
  let line = "";
  for (const word of title.split(" ")) {
    if (line && (line + " " + word).length > max) {
      lines.push(line);
      line = word;
    } else {
      line = line ? `${line} ${word}` : word;
    }
  }
  if (line) lines.push(line);
  return lines.length > 3 ? [...lines.slice(0, 2), lines.slice(2).join(" ").slice(0, max - 1) + "…"] : lines;
}

// Плавное замедление к концу (как у настоящего колеса).
const easeOut = (t: number) => 1 - Math.pow(1 - t, 4);

interface Props {
  sectors: Sector[];
  colors: WheelColors;
  /** Своя картинка в центре колеса. */
  hubImage?: string | null;
  /** Медленное вращение в покое. */
  idle?: boolean;
  /** Вид «Минимализм». */
  minimal?: boolean;
}

export const Wheel = forwardRef<WheelHandle, Props>(function Wheel(
  { sectors, colors, hubImage, idle = true, minimal = false },
  ref,
) {
  const groupRef = useRef<SVGGElement>(null);
  const pointerRef = useRef<SVGGElement>(null);
  const [winner, setWinner] = useState<number | null>(null);
  const rotation = useRef(0);
  const spinning = useRef(false);
  const step = 360 / Math.max(sectors.length, 1);

  const apply = (rot: number) => {
    rotation.current = rot;
    groupRef.current?.setAttribute("transform", `rotate(${rot})`);
  };

  // Вращение в покое.
  useEffect(() => {
    if (!idle || reducedMotion()) return;
    let frame = 0;
    let last = performance.now();
    const loop = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      if (!spinning.current) apply(rotation.current + IDLE_DEG_PER_SEC * Math.min(dt, 0.1));
      frame = requestAnimationFrame(loop);
    };
    frame = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(frame);
  }, [idle]);

  const sectorUnderPointer = (rot: number) => {
    const angle = (((-rot % 360) + 360) % 360 + step / 2) % 360;
    return Math.floor(angle / step);
  };

  /** Стрелка отклоняется на секторе и возвращается — как язычок настоящего колеса. */
  const flick = () => {
    const p = pointerRef.current;
    if (!minimal || !p) return;
    p.classList.remove("wheel-flick");
    void p.getBoundingClientRect(); // перезапуск CSS-анимации
    p.classList.add("wheel-flick");
  };

  useImperativeHandle(ref, () => ({
    spinTo(sectorId: number) {
      spinning.current = true;
      setWinner(null);
      const calm = reducedMotion();
      const duration = calm ? 1500 : 5200;
      const turns = calm ? 1 : 6;
      const index = sectors.findIndex((s) => s.id === sectorId);
      const target = index < 0 ? 0 : index;
      // Небольшое случайное смещение внутри сектора — только для вида, приз уже выбран сервером.
      const jitter = (Math.random() - 0.5) * step * 0.6;
      const start = rotation.current;
      const desired = (((-(target * step + jitter)) % 360) + 360) % 360;
      const current = ((start % 360) + 360) % 360;
      const end = start + turns * 360 + ((desired - current + 360) % 360);

      return new Promise<void>((resolve) => {
        const t0 = performance.now();
        let lastSector = sectorUnderPointer(start);
        const frame = (now: number) => {
          const t = Math.min(1, (now - t0) / duration);
          const rot = start + (end - start) * easeOut(t);
          apply(rot);
          const s = sectorUnderPointer(rot);
          if (s !== lastSector) {
            lastSector = s;
            haptic.tick();
            soundTick();
            flick();
          }
          if (t < 1) requestAnimationFrame(frame);
          else {
            spinning.current = false;
            if (!minimal || calm) return resolve();
            setWinner(target); // выигравший сектор мигает, потом окно выигрыша
            setTimeout(resolve, 700);
          }
        };
        requestAnimationFrame(frame);
      });
    },
  }));

  return (
    <svg className={`wheel ${minimal ? "wheel-minimal" : ""}`} viewBox="-112 -118 224 230" role="img"
      aria-label="Колесо фортуны">
      <circle r={RADIUS + 8} fill={minimal ? "#1c1c1e" : colors.rim} />
      <g ref={groupRef}>
        {sectors.map((s, i) => {
          const center = i * step;
          const fill = (minimal ? MUTED_FILL : RARITY_FILL)[rarityOf(s)][i % 2];
          const lines = wrap(s.title);
          return (
            <g key={s.id}>
              <path d={sectorPath(center, step)} fill={fill} stroke={minimal ? "#000" : "#0f111a"} strokeWidth="1.6"
                className={winner === i ? "wheel-win" : undefined} />
              <g transform={`rotate(${center})`}>
                {s.image_url ? (
                  <image href={s.image_url} x={-10} y={-94} width={20} height={20} preserveAspectRatio="xMidYMid meet" />
                ) : (
                  <g transform="translate(-6.5 -89)" style={{ color: "#ffffff" }} opacity={0.9}>
                    <PrizeIcon empty={s.is_empty} size={13} />
                  </g>
                )}
                <text y={-62} className="wheel-label">
                  {lines.map((l, k) => (
                    <tspan key={k} x={0} dy={k === 0 ? 0 : 8.5}>{l}</tspan>
                  ))}
                </text>
              </g>
            </g>
          );
        })}
      </g>
      {minimal
        ? Array.from({ length: MINIMAL_BULBS }, (_, i) => {
            const [x, y] = point((i * 360) / MINIMAL_BULBS, RADIUS + 4);
            return <circle key={i} cx={x} cy={y} r={1.8} className={`wheel-led wheel-led-${i % 2}`} />;
          })
        : Array.from({ length: sectors.length }, (_, i) => {
            const [x, y] = point(i * step + step / 2, RADIUS + 4);
            return <circle key={i} cx={x} cy={y} r={2} className="wheel-bulb" />;
          })}
      <circle r={16} className="wheel-hub" style={minimal ? { fill: "#e5e5e7", stroke: "none" } : { stroke: "var(--accent)" }} />
      {hubImage ? (
        <>
          <clipPath id="wheel-hub-clip"><circle r={14} /></clipPath>
          <image href={hubImage} x={-14} y={-14} width={28} height={28} clipPath="url(#wheel-hub-clip)"
            preserveAspectRatio="xMidYMid slice" />
        </>
      ) : (
        <circle r={5} style={{ fill: minimal ? "#000" : "var(--accent)" }} />
      )}
      <g ref={pointerRef} className="wheel-pointer-g">
        <path d="M-10 -116 L10 -116 L0 -94 Z" className="wheel-pointer" />
      </g>
    </svg>
  );
});
