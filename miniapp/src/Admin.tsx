// Админ-панель в Mini App (вкладка «Админ», видна только сотрудникам): касса, «Сегодня» и меню разделов —
// гости, игры и призы, сотрудники, оформление (AdminPanel.tsx; видны по правам из /api/admin/me).
// Сканер Telegram → /api/admin/scan: промокод — проверка и «Погасить», QR гостя барбершопа — визит и его призы.
// Права и всё решение — на сервере (/api/admin/*); здесь только экран.

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, VISIT_LABELS, api, type AdminCan, type AdminGuest, type CodeCheck, type GuestView, type Me, type ScanResult, type Today } from "./api";
import { BrandingPage, GamesPage, GuestsPage, StaffPage, VenuePage, setPreview } from "./AdminPanel";
import { formatDate } from "./format";
import { Icon, type IconName } from "./Icon";
import { haptic, tg } from "./telegram";

const message = (e: unknown) => (e instanceof ApiError ? e.message : "Что-то пошло не так, попробуйте ещё раз");

type Section = "home" | "guests" | "games" | "staff" | "branding" | "venue";

export function AdminTab({ me }: { me: Me }) {
  const [section, setSection] = useState<Section>("home");
  const [can, setCan] = useState<AdminCan | null>(null);
  useEffect(() => {
    api.admin.me().then((r) => setCan(r.can), () => undefined);
  }, []);
  useEffect(() => { window.scrollTo(0, 0); }, [section]);

  const home = () => setSection("home");
  if (section === "guests") return <GuestsPage tz={me.club.timezone} onBack={home} />;
  if (section === "games") return <GamesPage onBack={home} />;
  if (section === "staff") return <StaffPage tz={me.club.timezone} clubName={me.club.name} onBack={home} />;
  if (section === "branding") return <BrandingPage onBack={home} />;
  if (section === "venue") return <VenuePage onBack={home} />;
  return <Cashier me={me} can={can} onOpen={setSection} />;
}

function MenuRow({ icon, label, onClick }: { icon: IconName; label: string; onClick: () => void }) {
  return (
    <button className="list-row" onClick={onClick}>
      <Icon name={icon} size={20} />
      <span className="game-row-title">{label}</span>
      <Icon name="chevron" size={18} className="game-row-chevron" />
    </button>
  );
}

function Cashier({ me, can, onOpen }: { me: Me; can: AdminCan | null; onOpen: (s: Section) => void }) {
  const tz = me.club.timezone;
  const [result, setResult] = useState<ScanResult | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState("");
  const [today, setToday] = useState<Today | null>(null);
  const scanner = !!tg && tg.isVersionAtLeast("6.4");

  const loadToday = useCallback(() => {
    api.admin.today().then(setToday, () => undefined);
  }, []);
  useEffect(loadToday, [loadToday]);

  const run = async (action: () => Promise<ScanResult>, done?: string) => {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const r = await action();
      setResult(r);
      if (done) setNote(done);
      haptic.notify(r.kind === "code" && !["valid", "redeemed"].includes(r.result) ? "warning" : "success");
      loadToday();
    } catch (e) {
      haptic.notify("error");
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const check = (text: string) => run(() => api.admin.scan(text));

  const scan = () => {
    if (!tg || !scanner) return;
    tg.showScanQrPopup({ text: "Наведите камеру на QR промокода или гостя" }, (text) => {
      check(text);
      return true;
    });
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (code.trim()) check(code);
  };

  const redeem = (value: string, guestId?: number) =>
    run(async () => {
      const r = await api.admin.redeem(value);
      if (guestId === undefined) return r;
      // С экрана гостя: показываем его экран заново — можно погасить следующий или отметить визит.
      const view = await api.admin.guest(guestId);
      setNote(r.result === "redeemed" ? `Погашено: ${r.prize?.title}. Выдайте приз гостю.` : "Не погашено: уже погашен или истёк.");
      return view;
    });

  const visit = (guestId: number) => run(() => api.admin.visit(guestId), "Визит отмечен. Гостю отправлено сообщение.");

  return (
    <div className="admin">
      <h2 className="page-title">Касса</h2>
      <p className="muted admin-role">{me.club.name} · {me.staff?.title}</p>

      {scanner ? (
        <button className="button button-scan" disabled={busy} onClick={scan}>
          <Icon name="scan" size={22} /> Сканировать QR
        </button>
      ) : (
        <p className="muted">Сканер работает в мобильном Telegram. Здесь можно ввести код вручную.</p>
      )}

      <form className="code-form" onSubmit={submit}>
        <input
          className="input"
          value={code}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
          placeholder="Промокод"
          autoCapitalize="characters"
          autoComplete="off"
          spellCheck={false}
          maxLength={20}
        />
        <button className="button button-secondary" type="submit" disabled={busy || !code.trim()}>Проверить</button>
      </form>

      {error && <p className="error-text">{error}</p>}
      {note && <p className="admin-note">{note}</p>}
      {result?.kind === "code" && <CodeCard r={result} tz={tz} busy={busy} onRedeem={() => redeem(result.code)} />}
      {result?.kind === "guest" && (
        <GuestCard v={result} tz={tz} busy={busy} onVisit={() => visit(result.guest.id)}
          onRedeem={(c) => redeem(c, result.guest.id)} />
      )}

      {me.preview && (
        <button className="button button-secondary" onClick={() => setPreview(false)}>Выйти из предпросмотра</button>
      )}

      <div className="list-caption">Управление</div>
      <div className="list-group">
        <MenuRow icon="users" label="Гости" onClick={() => onOpen("guests")} />
        {can?.prizes && <MenuRow icon="gift" label="Игры и призы" onClick={() => onOpen("games")} />}
        {can?.staff && <MenuRow icon="briefcase" label="Сотрудники" onClick={() => onOpen("staff")} />}
        {can?.branding && <MenuRow icon="palette" label="Оформление" onClick={() => onOpen("branding")} />}
        {can?.info && <MenuRow icon="store" label="Карточка заведения" onClick={() => onOpen("venue")} />}
      </div>

      <TodayCard today={today} onRefresh={loadToday} />
    </div>
  );
}

function who(g: AdminGuest) {
  return `${g.name}${g.username ? ` (@${g.username})` : ""}, телефон ${g.phone}`;
}

/** Логин в системе клуба — крупно: по нему админ начисляет часы. */
function Login({ g }: { g: AdminGuest }) {
  return g.club_login ? <><dt>Логин</dt><dd className="admin-login">{g.club_login}</dd></> : null;
}

const STATUS: Record<CodeCheck["result"], { title: string; tone: "ok" | "warn" | "bad" }> = {
  valid: { title: "Действителен", tone: "ok" },
  redeemed: { title: "Погашен. Выдайте приз гостю", tone: "ok" },
  already_redeemed: { title: "Уже погашен", tone: "warn" },
  expired: { title: "Истёк", tone: "bad" },
  not_found: { title: "Не найден", tone: "bad" },
  rate_limited: { title: "Слишком много неудачных проверок", tone: "bad" },
};

function CodeCard({ r, tz, busy, onRedeem }: { r: CodeCheck; tz: string; busy: boolean; onRedeem: () => void }) {
  const s = STATUS[r.result];
  return (
    <section className={`admin-card tone-${s.tone}`}>
      <div className="admin-status">{s.title}</div>
      <div className="code admin-code">{r.code}</div>
      {r.message && <p className="muted">{r.message}</p>}
      {r.prize && r.guest && (
        <dl className="admin-facts">
          <dt>Приз</dt><dd>{r.prize.title}</dd>
          <dt>Гость</dt><dd>{who(r.guest)}</dd>
          <Login g={r.guest} />
          <dt>Выдан</dt><dd>{formatDate(r.prize.created_at, tz)}</dd>
          {r.result === "already_redeemed" && r.prize.redeemed_at ? (
            <><dt>Погашен</dt><dd>{formatDate(r.prize.redeemed_at, tz)}{r.redeemed_by ? `, ${r.redeemed_by}` : ""}</dd></>
          ) : (
            <><dt>Действует до</dt><dd>{formatDate(r.prize.expires_at, tz)}</dd></>
          )}
        </dl>
      )}
      {r.result === "valid" && (
        <button className="button" disabled={busy} onClick={onRedeem}><Icon name="check" size={18} /> Погасить</button>
      )}
    </section>
  );
}

export function GuestCard({ v, tz, busy, onVisit, onRedeem }: {
  v: GuestView; tz: string; busy: boolean; onVisit: () => void; onRedeem: (code: string) => void;
}) {
  const vw = v.visit_words ?? VISIT_LABELS;
  return (
    <section className="admin-card">
      <div className="admin-status">{who(v.guest)}</div>
      {v.guest.club_login && <dl className="admin-facts"><Login g={v.guest} /></dl>}
      {v.after_visit && (
        v.credit ? (
          <p className="muted">Попытка за {vw.acc}: есть, до {formatDate(v.credit.expires_at, tz)}</p>
        ) : (
          <>
            <p className="muted">Попытка за {vw.acc}: нет</p>
            <button className="button" disabled={busy} onClick={onVisit}>Отметить {vw.acc}</button>
          </>
        )
      )}
      <div className="list-caption">Призы к погашению</div>
      {v.codes.length === 0 ? (
        <p className="muted">Призов к погашению нет.</p>
      ) : (
        v.codes.map((c) => (
          <div key={c.code} className="admin-prize">
            <div>
              <div>{c.title}</div>
              <div className="muted">до {formatDate(c.expires_at, tz)}</div>
            </div>
            <button className="button button-small" disabled={busy} onClick={() => onRedeem(c.code)}>Погасить</button>
          </div>
        ))
      )}
      {v.more_codes > 0 && <p className="muted">…и ещё {v.more_codes}: погасите первые, остальные появятся.</p>}
    </section>
  );
}

export function TodayCard({ today, onRefresh }: { today: Today | null; onRefresh: () => void }) {
  return (
    <section className="admin-today">
      <div className="admin-today-head">
        <div className="list-caption">Сегодня</div>
        <button className="icon-button" aria-label="Обновить" onClick={onRefresh}><Icon name="retry" size={17} /></button>
      </div>
      {!today ? (
        <div className="sk sk-card" />
      ) : (
        <>
          <div className="stat-grid">
            {today.visits && <Stat label={capitalize(today.visits.label ?? "визитов")} value={today.visits.today} />}
            <Stat label="Игр" value={today.plays} />
            <Stat label="Выдано призов" value={today.codes_issued} />
            <Stat label="Погашено" value={today.redeemed} />
            <Stat label="Новых гостей" value={today.new_guests} />
          </div>
          {today.by_game.length > 1 && (
            <p className="muted">{today.by_game.map((g) => `${g.title} ${g.count}`).join(" · ")}</p>
          )}
          {today.visits && today.visits.by_staff.length > 0 && (
            <People title="Кто отмечал" rows={today.visits.by_staff} />
          )}
          {today.redeemed_by.length > 0 && <People title="Кто гасил" rows={today.redeemed_by} />}
          {today.visits && today.visits.guests > 0 && (
            <p className="muted">
              За {today.visits.window_days} дней: {today.visits.label ?? "визитов"} {today.visits.total}, гостей {today.visits.guests}, пришли снова{" "}
              {today.visits.returning} ({Math.round((100 * today.visits.returning) / today.visits.guests)}%)
            </p>
          )}
          {today.failed_checks > 0 && <p className="muted">Проверок с неверным кодом: {today.failed_checks}</p>}
        </>
      )}
    </section>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="stat">
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}

function People({ title, rows }: { title: string; rows: { name: string; count: number }[] }) {
  return (
    <div className="admin-people">
      <div className="muted">{title}</div>
      {rows.map((r) => (
        <div key={r.name} className="admin-person"><span>{r.name}</span><span>{r.count}</span></div>
      ))}
    </div>
  );
}

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
