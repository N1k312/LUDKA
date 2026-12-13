// Пульт владельца платформы в Mini App (?platform=1, открывается из бота-пульта).
// Список заведений с «Требуют внимания», новое заведение, карточка; внутри заведения — те же разделы,
// что у админ-панели (AdminPanel.tsx, запросы с X-Club-Id), плюс оплата, бот, тип, правила, QR, доступ, сброс.
// Права и решения — на сервере (/api/platform/*, только владельцу платформы).

import { type FormEvent, useCallback, useEffect, useState } from "react";
import {
  ApiError, api, setPlatformClub, type PlatformBilling, type PlatformCard, type PlatformClubRow, type PlatformData,
  type PlatformSummary, type Today,
} from "./api";
import { TodayCard } from "./Admin";
import { BrandingPage, GamesPage, GuestsPage, Loading, Page, StaffPage, VenuePage, useAction } from "./AdminPanel";
import { formatDate } from "./format";
import { Icon, type IconName } from "./Icon";
import { confirmAction, goFullscreen, tg } from "./telegram";

type Kinds = { key: string; title: string }[];
const MARK: Record<PlatformClubRow["mark"], { color: string; title: string }> = {
  ok: { color: "#22c55e", title: "оплачено" },
  soon: { color: "#ffb03b", title: "скоро к оплате" },
  unpaid: { color: "#ff4d5e", title: "не оплачено" },
  off: { color: "#8f8daa", title: "доступ отключён" },
};

export function PlatformApp() {
  const [kinds, setKinds] = useState<Kinds>([]);
  const [error, setError] = useState<string | null>(null);
  const [clubId, setClubId] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    document.title = "Пульт";
    tg?.ready();
    tg?.expand();
    goFullscreen();
    api.platform.me().then((r) => setKinds(r.kinds), (e) => setError(e instanceof ApiError ? e.message : "Нет связи"));
  }, []);

  const open = (id: number | null) => {
    setPlatformClub(id);
    setClubId(id);
    setCreating(false);
    window.scrollTo(0, 0);
  };

  let screen;
  if (error) screen = <div className="notice"><div className="notice-icon"><Icon name="lock" size={34} /></div><h2>{error}</h2></div>;
  else if (creating) screen = <NewClub kinds={kinds} onBack={() => setCreating(false)} onCreated={open} />;
  else if (clubId !== null) screen = <ClubScreen id={clubId} kinds={kinds} onBack={() => open(null)} onDeleted={() => open(null)} />;
  else screen = <ClubList onOpen={open} onNew={() => setCreating(true)} />;

  return (
    <>
      <div className="bg-layer" aria-hidden="true" />
      <div className="screen">
      {clubId === null && !creating && (  // шапка — только на главной, внутри заведения не занимает место
        <header className="header">
          <div>
            <div className="club-name">Пульт</div>
            <div className="header-sub">управление заведениями</div>
          </div>
        </header>
      )}
      <main className="content platform">{screen}</main>
      </div>
    </>
  );
}

function ClubList({ onOpen, onNew }: { onOpen: (id: number) => void; onNew: () => void }) {
  const [list, setList] = useState<{ items: PlatformClubRow[]; attention: number; summary?: PlatformSummary } | null>(null);
  const { error, run } = useAction();
  useEffect(() => { run(() => api.platform.clubs()).then((r) => r && setList(r)); }, [run]);

  return (
    <div className="admin">
      <h2 className="page-title">Заведения{list ? ` · ${list.items.length}` : ""}</h2>
      {error && <p className="error-text">{error}</p>}
      {!list ? <Loading /> : (
        <>
          {list.summary && list.items.length > 0 && (
            <section className="admin-card platform-summary">
              <div className="admin-status">Пришло за {list.summary.month}: {money(list.summary.month_total)} ₸</div>
              <p className="muted">
                Оплачено {list.summary.paid} · не оплачено {list.summary.unpaid}
                {list.summary.off ? ` · отключено ${list.summary.off}` : ""}
              </p>
            </section>
          )}
          <p className="muted admin-role">
            {list.items.length === 0 ? "Заведений пока нет — создайте первое."
              : list.attention ? `Требуют внимания: ${list.attention}` : "Всё в порядке: все оплачены, боты подключены."}
          </p>
          <div className="list-group">
            {list.items.map((c) => (
              <button key={c.id} className="list-row admin-row" onClick={() => onOpen(c.id)}>
                <span className="rarity-dot" style={{ background: MARK[c.mark].color }} title={MARK[c.mark].title} />
                <span className="admin-row-main">
                  <span>{c.name}</span>
                  <span className={`admin-row-sub ${c.problems.length ? "text-warn" : "muted"}`}>
                    {c.problems.length ? c.problems.join("; ") : `${c.kind}${c.bot ? ` · @${c.bot}` : ""}`}
                  </span>
                </span>
                <Icon name="chevron" size={18} className="game-row-chevron" />
              </button>
            ))}
          </div>
        </>
      )}
      <button className="button" onClick={onNew}><Icon name="plus" size={18} /> Новое заведение</button>
      <p className="muted admin-footer platform-legend">
        {Object.values(MARK).map((m) => (
          <span key={m.title}><span className="rarity-dot" style={{ background: m.color }} /> {m.title}</span>
        ))}
      </p>
    </div>
  );
}

function NewClub({ kinds, onBack, onCreated }: { kinds: Kinds; onBack: () => void; onCreated: (id: number) => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState(kinds[0]?.key ?? "club");
  const { busy, error, run } = useAction();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const c = await run(() => api.platform.create(name, kind));
    if (c) onCreated(c.id);
  };
  return (
    <Page title="Новое заведение" onBack={onBack} back="Заведения">
      <form className="admin-form" onSubmit={submit}>
        <label className="field">
          <span>Название</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={128} placeholder="Например, Cyber Arena" />
        </label>
        <div className="field">
          <span>Тип — от него зависят слова для гостей, примеры и готовые призы</span>
          <div className="segmented segmented-wrap">
            {kinds.map((k) => (
              <button type="button" key={k.key} className={k.key === kind ? "active" : ""} onClick={() => setKind(k.key)}>{k.title}</button>
            ))}
          </div>
        </div>
        {error && <p className="error-text">{error}</p>}
        <button className="button" type="submit" disabled={busy || name.trim().length < 2}>Создать</button>
        <p className="muted">Сразу появятся примерные призы и пробный период 14 дней. Дальше — подключить бота и пригласить суперадмина.</p>
      </form>
    </Page>
  );
}

type Section = "card" | "today" | "guests" | "games" | "staff" | "branding" | "venue" | "billing" | "bot" | "kind" | "rules" | "qr"
  | "data" | "name" | "delete";

function ClubScreen({ id, kinds, onBack, onDeleted }: { id: number; kinds: Kinds; onBack: () => void; onDeleted: () => void }) {
  const [card, setCard] = useState<PlatformCard | null>(null);
  const [section, setSection] = useState<Section>("card");
  const { busy, error, run } = useAction();

  const reload = useCallback(() => { run(() => api.platform.card(id)).then((c) => c && setCard(c)); }, [id, run]);
  useEffect(reload, [reload]);
  useEffect(() => { window.scrollTo(0, 0); }, [section]);

  const toCard = () => { setSection("card"); reload(); };
  if (!card) return <Page title="Заведение" onBack={onBack} back="Заведения">{error ? <p className="error-text">{error}</p> : <Loading />}</Page>;

  const back = card.name;
  const tz = card.timezone;
  switch (section) {
    case "today": return <TodayPage name={card.name} onBack={toCard} />;
    case "guests": return <GuestsPage tz={tz} onBack={toCard} back={back}
      onReset={async (guestId) => Boolean(await api.platform.resetGuest(id, guestId).catch(() => null))} />;
    case "games": return <GamesPage onBack={toCard} back={back} />;
    case "staff": return <StaffPage tz={tz} clubName={card.name} onBack={toCard} back={back} />;
    case "branding": return <BrandingPage onBack={toCard} back={back} />;
    case "venue": return <VenuePage onBack={toCard} back={back} />;
    case "billing": return <BillingPage id={id} tz={tz} back={back} onBack={toCard} />;
    case "bot": return <BotPage card={card} onBack={toCard} onSaved={(c) => { setCard(c); setSection("card"); }} />;
    case "kind": return <KindPage card={card} kinds={kinds} onBack={toCard} onSaved={(c) => { setCard(c); setSection("card"); }} />;
    case "rules": return <RulesPage card={card} onBack={toCard} onSaved={(c) => { setCard(c); setSection("card"); }} />;
    case "qr": return <QrPage card={card} onBack={toCard} />;
    case "data": return <DataPage card={card} onBack={toCard} />;
    case "name": return <NamePage card={card} onBack={toCard} onSaved={(c) => { setCard(c); setSection("card"); }} />;
    case "delete": return <DeletePage card={card} onBack={toCard} onDeleted={onDeleted} />;
  }

  const access = async () => {
    if (!card.disabled && !(await confirmAction(
      `Отключить доступ «${card.name}»? Гости не смогут играть, выданные промокоды можно будет погасить. Суперадмин получит сообщение.`))) return;
    const c = await run(() => api.platform.access(id, card.disabled));
    if (c) setCard(c);
  };

  const row = (icon: IconName, label: string, s: Section, note?: string) => (
    <button className="list-row" onClick={() => setSection(s)}>
      <Icon name={icon} size={20} />
      <span className="admin-row-main"><span>{label}</span>{note && <span className="muted admin-row-sub">{note}</span>}</span>
      <Icon name="chevron" size={18} className="game-row-chevron" />
    </button>
  );

  return (
    <Page title={card.name} onBack={onBack} back="Заведения">
      <p className="muted admin-role">{card.kind_title}{card.bot ? ` · @${card.bot}` : ""}</p>
      {error && <p className="error-text">{error}</p>}
      <section className={`admin-card tone-${card.mark === "ok" ? "ok" : card.mark === "soon" ? "warn" : "bad"}`}>
        <div className="admin-status">{card.subscription}</div>
        <dl className="admin-facts">
          <dt>Игры</dt><dd>{card.games.join(", ") || "выключены"} · призов {card.prizes} · {card.limit}</dd>
          <dt>За 30 дней</dt><dd>{card.after_visit ? `${card.period.visits_label ?? "визитов"} ${card.period.visits} · ` : ""}игр {card.period.plays} · выдано {card.period.redeemed}</dd>
          <dt>Суперадмин</dt><dd>{card.owner ?? "не назначен"} · админов {card.admins}</dd>
        </dl>
      </section>
      {card.warnings.map((w) => <p key={w} className="admin-warning">{w}</p>)}
      {card.launch && <LaunchSteps key={card.id} steps={card.launch} onOpen={(s) => setSection(s as Section)} />}

      <div className="list-caption">Заведение</div>
      <div className="list-group">
        {row("chart", "Сегодня", "today")}
        {row("users", "Гости", "guests")}
        {row("gift", "Игры и призы", "games")}
        {row("briefcase", "Сотрудники", "staff", card.owner ? undefined : "пригласите суперадмина")}
        {row("palette", "Оформление", "branding")}
        {row("store", "Карточка заведения", "venue", card.info ? undefined : "не заполнена")}
      </div>

      <div className="list-caption">Настройки</div>
      <div className="list-group">
        {row("clock", "Оплата", "billing")}
        {row("link", "Бот", "bot", card.bot ? `@${card.bot}` : "не подключён")}
        {row("qr", "QR для кассы", "qr")}
        {row("rules", "Правила акции", "rules", card.rules ? "заданы" : "не заданы")}
        {row("store", "Название", "name", card.name)}
        {row("tool", "Тип заведения", "kind", card.kind_title)}
      </div>

      <div className="list-caption danger-caption">Опасная зона</div>
      <div className="list-group">
        {row("trash", "Сброс данных", "data", "ожидание, регистрация гостя, очистка")}
        {card.can_delete && row("trash", "Удалить заведение", "delete", "целиком, без возврата")}
      </div>
      <button className={`button ${card.disabled ? "" : "button-secondary"}`} disabled={busy} onClick={access}>
        {card.disabled ? "Вернуть доступ" : "Отключить доступ"}
      </button>
      {!card.disabled && <p className="muted admin-footer">Удалить заведение целиком можно после отключения доступа.</p>}
    </Page>
  );
}

/** «Готово к запуску»: галочки ставит сервер; нажатие на несделанный шаг открывает его раздел. */
function LaunchSteps({ steps, onOpen }: { steps: NonNullable<PlatformCard["launch"]>; onOpen: (section: string) => void }) {
  const done = steps.filter((s) => s.done).length;
  const [open, setOpen] = useState(false);  // свёрнуто одной строкой — карточка короче
  const next = steps.find((s) => !s.done);
  if (!open) return (
    <div className="list-group launch-steps">
      <button className="list-row" onClick={() => setOpen(true)}>
        <span className="launch-mark" />
        <span className="admin-row-main">
          <span>Готово к запуску: {done} из {steps.length}</span>
          {next && <span className="muted admin-row-sub">Дальше: {next.hint || next.title}</span>}
        </span>
        <Icon name="chevron" size={18} className="game-row-chevron launch-chevron" />
      </button>
    </div>
  );
  return (
    <>
      <button className="list-caption launch-toggle" onClick={() => setOpen(false)}>Готово к запуску: {done} из {steps.length} · свернуть</button>
      <div className="list-group launch-steps">
        {steps.map((s) => {
          const body = (
            <>
              <span className={`launch-mark ${s.done ? "is-done" : ""}`}>{s.done ? <Icon name="check" size={14} /> : null}</span>
              <span className="admin-row-main">
                <span>{s.title}</span>
                {!s.done && <span className="muted admin-row-sub">{s.hint}</span>}
              </span>
              {!s.done && s.section && <Icon name="chevron" size={18} className="game-row-chevron" />}
            </>
          );
          return !s.done && s.section
            ? <button key={s.key} className="list-row" onClick={() => onOpen(s.section!)}>{body}</button>
            : <div key={s.key} className={`list-row ${s.done ? "launch-done" : ""}`}>{body}</div>;
        })}
      </div>
    </>
  );
}

function TodayPage({ name, onBack }: { name: string; onBack: () => void }) {
  const [today, setToday] = useState<Today | null>(null);
  const load = useCallback(() => { api.admin.today().then(setToday, () => undefined); }, []);
  useEffect(load, [load]);
  return <Page title="Сегодня" onBack={onBack} back={name}><TodayCard today={today} onRefresh={load} /></Page>;
}

/** «20000» → «20 000». */
function money(raw: string): string {
  const [int, frac] = raw.replace(/\s/g, "").replace(",", ".").split(".");
  return int.replace(/\B(?=(\d{3})+(?!\d))/g, " ") + (frac ? `,${frac}` : "");
}

function BillingPage({ id, tz, back, onBack }: { id: number; tz: string; back: string; onBack: () => void }) {
  const [state, setState] = useState<PlatformBilling | null>(null);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  useEffect(() => { run(() => api.platform.billing(id)).then((s) => s && setState(s)); }, [id, run]);

  const extend = async (days: number, sum = amount) => {
    const text = sum.trim() ? `Продлить на ${days} дней с оплатой ${money(sum)} ₸?` : `Продлить на ${days} дней без записи оплаты?`;
    if (!(await confirmAction(text))) return;
    const s = await run(() => api.platform.extend(id, days, sum));
    if (s) { setState(s); setAmount(""); setNote(`Продлено: ${s.subscription}.`); }
  };
  const undo = async () => {
    const what = state?.undo?.payment ? "Срок вернётся к прежнему, запись об оплате удалится." : "Срок вернётся к прежнему.";
    if (!(await confirmAction(`Отменить последнее продление? ${what}`))) return;
    const s = await run(() => api.platform.undoExtend(id));
    if (s) { setState(s); setNote(`Продление отменено: ${s.subscription}.`); }
  };

  return (
    <Page title="Оплата" onBack={onBack} back={back}>
      {error && <p className="error-text">{error}</p>}
      {note && <p className="admin-note">{note}</p>}
      {!state ? <Loading /> : (
        <>
          <section className="admin-card"><div className="admin-status">{state.subscription}</div></section>
          {state.repeat && (
            <button className="button" disabled={busy} onClick={() => extend(state.repeat!.days, state.repeat!.amount)}>
              Как в прошлый раз: +{state.repeat.days} дней · {money(state.repeat.amount)} ₸
            </button>
          )}
          <label className="field">
            <span>Сумма оплаты, ₸ (пусто — продлить без оплаты)</span>
            <input className="input" inputMode="numeric" value={amount} placeholder="Например, 20000"
              onChange={(e) => setAmount(e.target.value.replace(/[^\d\s.,]/g, "").slice(0, 12))} />
          </label>
          <div className="admin-actions">
            {state.extend_days.map((d) => (
              <button key={d} className="button button-small" disabled={busy} onClick={() => extend(d)}>+{d} дней</button>
            ))}
          </div>
          <div className="list-caption">Последние оплаты</div>
          {state.payments.length === 0 ? <p className="muted">Оплат ещё не было.</p> : (
            <div className="list-group">
              {state.payments.map((p) => (
                <div key={p.paid_at} className="list-row admin-row">
                  <span className="admin-row-main">
                    <span>{money(p.amount)} {p.currency === "KZT" ? "₸" : p.currency}</span>
                    <span className="muted admin-row-sub">{formatDate(p.paid_at, tz)}{p.comment ? ` · ${p.comment}` : ""}</span>
                  </span>
                </div>
              ))}
            </div>
          )}
          {state.undo && (
            <button className="button button-secondary" disabled={busy} onClick={undo}>Отменить последнее продление</button>
          )}
          <p className="muted admin-footer">
            Срок продлевается, только когда вы отмечаете оплату здесь. Если заведение не заплатило, игры не останавливаются —
            отключите доступ сами в карточке заведения.
          </p>
        </>
      )}
    </Page>
  );
}

function BotPage({ card, onBack, onSaved }: { card: PlatformCard; onBack: () => void; onSaved: (c: PlatformCard) => void }) {
  const [token, setToken] = useState("");
  const { busy, error, run } = useAction();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const c = await run(() => api.platform.bot(card.id, token));
    setToken("");  // токен не держим на экране
    if (c) onSaved(c);
  };
  return (
    <Page title="Бот заведения" onBack={onBack} back={card.name}>
      <p className="muted">
        {card.bot ? `Подключён @${card.bot}. Чтобы обновить токен этого бота (после «Revoke» в @BotFather), вставьте новый.`
          : "1. Владелец заведения открывает @BotFather → /newbot, имя — название заведения. 2. Вставьте сюда токен вида 123456789:AA…"}
      </p>
      <form className="admin-form" onSubmit={submit}>
        <input className="input" type="password" value={token} onChange={(e) => setToken(e.target.value)}
          placeholder="Токен из @BotFather" autoComplete="off" spellCheck={false} />
        {error && <p className="error-text">{error}</p>}
        <button className="button" type="submit" disabled={busy || token.trim().length < 20}>
          {card.bot ? "Обновить токен" : "Подключить"}
        </button>
      </form>
      <p className="muted admin-footer">Токен хранится только в зашифрованном виде. Вебхук, кнопка «Открыть приложение» и описание бота настроятся сами.</p>
    </Page>
  );
}

function KindPage({ card, kinds, onBack, onSaved }: {
  card: PlatformCard; kinds: Kinds; onBack: () => void; onSaved: (c: PlatformCard) => void;
}) {
  const { busy, error, run } = useAction();
  return (
    <Page title="Тип заведения" onBack={onBack} back={card.name}>
      <p className="muted">Меняет слова для гостей, описание бота и примеры призов. Призы, лимит и оформление останутся.</p>
      <div className="list-group">
        {kinds.map((k) => (
          <button key={k.key} className="list-row" disabled={busy} onClick={async () => {
            if (k.key === card.kind) return onBack();
            const c = await run(() => api.platform.kind(card.id, k.key));
            if (c) onSaved(c);
          }}>
            <span className="game-row-title">{k.title}</span>
            {k.key === card.kind && <Icon name="check" size={18} />}
          </button>
        ))}
      </div>
      {error && <p className="error-text">{error}</p>}
    </Page>
  );
}

function RulesPage({ card, onBack, onSaved }: { card: PlatformCard; onBack: () => void; onSaved: (c: PlatformCard) => void }) {
  const [text, setText] = useState(card.rules ?? "");
  const { busy, error, run } = useAction();
  return (
    <Page title="Правила акции" onBack={onBack} back={card.name}>
      <form className="admin-form" onSubmit={async (e) => {
        e.preventDefault();
        const c = await run(() => api.platform.rules(card.id, text));
        if (c) onSaved(c);
      }}>
        <textarea className="input textarea" value={text} onChange={(e) => setText(e.target.value)} rows={12}
          maxLength={card.rules_max} placeholder="Организатор, кто участвует, как выдаются призы, сроки…" />
        <p className="muted">{text.length} из {card.rules_max}. Гости видят правила в приложении и по /rules.</p>
        {card.rules_template && text !== card.rules_template && (
          <button type="button" className="button button-secondary" disabled={busy}
            onClick={() => {
              if (text.trim() && !window.confirm("Заменить текст правил шаблоном?")) return;
              setText(card.rules_template!.slice(0, card.rules_max));
            }}>
            {text.trim() ? "Заменить шаблоном" : "Вставить шаблон"}
          </button>
        )}
        {error && <p className="error-text">{error}</p>}
        <button className="button" type="submit" disabled={busy || !text.trim() || text === card.rules}>Сохранить</button>
      </form>
    </Page>
  );
}

function QrPage({ card, onBack }: { card: PlatformCard; onBack: () => void }) {
  const [url, setUrl] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const { busy, error, run } = useAction();
  const sendPoster = async () => {
    const r = await run(() => api.platform.posterSend(card.id));
    if (r) setSent(true);
  };
  useEffect(() => {
    let made: string | null = null;
    if (card.bot) run(() => api.platform.qr(card.id)).then((b) => { if (b) { made = URL.createObjectURL(b); setUrl(made); } });
    return () => { if (made) URL.revokeObjectURL(made); };
  }, [card.id, card.bot, run]);
  return (
    <Page title="QR для кассы" onBack={onBack} back={card.name}>
      {!card.bot ? <p className="muted">Сначала подключите бота заведения.</p> : (
        <>
          {error && <p className="error-text">{error}</p>}
          {url ? <img className="platform-qr" src={url} alt="QR для кассы" /> : <Loading />}
          {card.link && <div className="code admin-link">{card.link}</div>}
          {url && <a className="button" href={url} download={`qr-${card.bot}.png`}>Скачать для печати</a>}
          <button className="button" disabled={busy || sent} onClick={sendPoster}>
            {sent ? "Постер отправлен в чат пульта" : "Постер A4 — прислать в чат"}
          </button>
          <p className="muted admin-footer">Постер — PDF для печати: QR, как играть, на русском и казахском. Придёт файлом в этот бот.</p>
          <p className="muted admin-footer">Гость сканирует QR у кассы — открывается бот заведения. Если скачивание не сработало, нажмите на картинку и удерживайте.</p>
        </>
      )}
    </Page>
  );
}

function DataPage({ card, onBack }: { card: PlatformCard; onBack: () => void }) {
  const [data, setData] = useState<PlatformData | null>(null);
  const [confirm, setConfirm] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const load = useCallback(() => { run(() => api.platform.data(card.id)).then((d) => d && setData(d)); }, [card.id, run]);
  useEffect(load, [load]);

  const resetWaits = async () => {
    if (!(await confirmAction(`Сбросить ожидание всем гостям «${card.name}»? Они смогут сыграть сразу. Отменить нельзя.`))) return;
    const r = await run(() => api.platform.resetWaits(card.id));
    if (r) { setNote(`Ожидание сброшено у гостей: ${r.reset}.`); load(); }
  };
  const wipe = async () => {
    if (!(await confirmAction("Удалить всех гостей, игры, промокоды и журнал этого заведения? Вернуть можно только из бэкапа."))) return;
    const r = await run(() => api.platform.wipe(card.id, confirm));
    if (r) { setConfirm(""); setNote(`Очищено: гостей ${r.guests}, игр ${r.plays}, промокодов ${r.codes}.`); load(); }
  };

  return (
    <Page title="Сброс данных" onBack={onBack} back={card.name}>
      {error && <p className="error-text">{error}</p>}
      {note && <p className="admin-note">{note}</p>}
      {!data ? <Loading /> : (
        <>
          <p className="muted">
            Гостей {data.guests} · игр {data.plays} · промокодов {data.codes} (активных {data.active_codes}) · журнал {data.log}
          </p>
          {!data.after_visit && (
            <section className="admin-card">
              <div className="admin-status">Сбросить ожидание всем</div>
              <p className="muted">Сейчас ждут игры: {data.waiting}. После сброса все сыграют сразу, дальше — раз в {data.limit}.</p>
              <button className="button button-secondary" disabled={busy} onClick={resetWaits}>Сбросить ожидание</button>
            </section>
          )}
          <section className="admin-card">
            <div className="admin-status">Сбросить регистрацию гостя</div>
            <p className="muted">Откройте «Гости» → гость → «Сбросить регистрацию». Номер и согласие снимутся, игры и призы останутся.</p>
          </section>
          <section className="admin-card tone-bad">
            <div className="admin-status">Очистить игровые данные</div>
            <p className="muted">
              Удаляет всех гостей, игры, промокоды и журнал проверок этого заведения. Бот, призы, сотрудники, подписка,
              оформление и правила остаются. Отменить нельзя — только из ежедневного бэкапа.
            </p>
            <label className="field">
              <span>Для подтверждения напишите название: {card.name}</span>
              <input className="input" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
            </label>
            <button className="button button-danger" disabled={busy || confirm.trim().toLowerCase() !== card.name.trim().toLowerCase()}
              onClick={wipe}>Очистить</button>
          </section>
        </>
      )}
    </Page>
  );
}

function NamePage({ card, onBack, onSaved }: { card: PlatformCard; onBack: () => void; onSaved: (c: PlatformCard) => void }) {
  const [name, setName] = useState(card.name);
  const { busy, error, run } = useAction();
  const clean = name.trim().replace(/\s+/g, " ");
  return (
    <Page title="Название" onBack={onBack} back={card.name}>
      <form className="admin-form" onSubmit={async (e) => {
        e.preventDefault();
        const c = await run(() => api.platform.rename(card.id, clean));
        if (c) onSaved(c);
      }}>
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={128} autoFocus />
        {error && <p className="error-text">{error}</p>}
        <button className="button" type="submit" disabled={busy || clean.length < 2 || clean === card.name}>Сохранить</button>
      </form>
      <p className="muted admin-footer">
        Название видят гости и сотрудники в приложении, в правилах и на постере. Описание бота обновится само;
        имя бота в списке чатов Telegram меняется в @BotFather.
      </p>
    </Page>
  );
}

function DeletePage({ card, onBack, onDeleted }: { card: PlatformCard; onBack: () => void; onDeleted: () => void }) {
  const [confirm, setConfirm] = useState("");
  const { busy, error, run } = useAction();
  const remove = async () => {
    if (!(await confirmAction(`Удалить «${card.name}» навсегда? Вернуть можно только из бэкапа.`))) return;
    const r = await run(() => api.platform.remove(card.id, confirm));
    if (r) onDeleted();
  };
  return (
    <Page title="Удалить заведение" onBack={onBack} back={card.name}>
      <section className="admin-card tone-bad">
        <div className="admin-status">Удаляется всё</div>
        <p className="muted">
          Гости, игры, промокоды, призы, сотрудники, оплаты, оформление, картинки и правила. Бот перестанет отвечать
          (сам бот в Telegram останется у владельца заведения). Отменить нельзя — только из ежедневного бэкапа.
        </p>
        <label className="field">
          <span>Для подтверждения напишите название: {card.name}</span>
          <input className="input" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
        </label>
        {error && <p className="error-text">{error}</p>}
        <button className="button button-danger" disabled={busy || confirm.trim().toLowerCase() !== card.name.trim().toLowerCase()}
          onClick={remove}>Удалить навсегда</button>
      </section>
    </Page>
  );
}
