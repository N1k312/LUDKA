// Разделы админ-панели в Mini App: гости, игры и призы, сотрудники (приглашение ссылкой), оформление,
// карточка заведения (адрес, часы, ссылки, фото — гость видит её во вкладке «Ещё»).
// Какие разделы видны и что можно менять — решает сервер (/api/admin/me → can); здесь только экраны.
// Касса и «Сегодня» — в Admin.tsx.

import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError, VISIT_LABELS, api, type AdminPrize, type BrandingState, type GamesState, type GuestList, type GuestView,
  type StaffState, type VenueForm,
} from "./api";
import { GuestCard } from "./Admin";
import { formatDate } from "./format";
import { Icon } from "./Icon";
import { RARITY_FILL, RARITY_LABEL } from "./rarity";
import { confirmAction, haptic, shareLink } from "./telegram";

const message = (e: unknown) => (e instanceof ApiError ? e.message : "Что-то пошло не так, попробуйте ещё раз");

/** Запрос с «занято» и ошибкой: run(() => api...) → результат или undefined при ошибке. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async <T,>(action: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      const r = await action();
      haptic.notify("success");
      return r;
    } catch (e) {
      haptic.notify("error");
      setError(message(e));
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}

export function Page({ title, onBack, back = "Админ", children }: {
  title: string; onBack: () => void; back?: string; children: ReactNode;
}) {
  return (
    <div className="admin">
      <button className="back-link" onClick={onBack}><Icon name="back" size={16} /> {back}</button>
      <h2 className="page-title">{title}</h2>
      {children}
    </div>
  );
}

export function Loading() {
  return <><div className="sk sk-card" /><div className="sk sk-card" /></>;
}

/** Выбор картинки с телефона: JPG, PNG или WebP до 5 МБ (сервер проверит и сожмёт). */
export function PickImage({ label, busy, onPick }: { label: string; busy: boolean; onPick: (file: File) => void }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <button className="button button-secondary button-small" disabled={busy} onClick={() => input.current?.click()}>
        <Icon name="image" size={16} /> {label}
      </button>
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (file) onPick(file);
      }} />
    </>
  );
}

// --- Гости ---------------------------------------------------------------------------------------

/** back — подпись ссылки «Назад»; onReset — пульт: «Сбросить регистрацию» в карточке гостя. */
export function GuestsPage({ tz, onBack, back, onReset }: {
  tz: string; onBack: () => void; back?: string; onReset?: (guestId: number) => Promise<boolean>;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [list, setList] = useState<GuestList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);

  useEffect(() => {
    let alive = true;
    const timer = setTimeout(() => {
      api.admin.guests(page, query.trim()).then((r) => alive && setList(r), (e) => alive && setError(message(e)));
    }, query ? 350 : 0);
    return () => { alive = false; clearTimeout(timer); };
  }, [page, query, openId]);

  if (openId !== null) return <GuestPage id={openId} tz={tz} onReset={onReset} onBack={() => setOpenId(null)} />;

  return (
    <Page title="Гости" onBack={onBack} back={back}>
      {list?.summary && (
        <p className="muted admin-role">
          Всего {list.summary.total} · зарегистрированы {list.summary.registered} · с призами {list.summary.with_prizes}
        </p>
      )}
      <label className="search">
        <Icon name="search" size={18} />
        <input className="input" value={query} onChange={(e) => { setQuery(e.target.value); setPage(0); }}
          placeholder="Имя, @username, логин или цифры номера" autoComplete="off" spellCheck={false} />
      </label>
      {error && <p className="error-text">{error}</p>}
      {!list ? <Loading /> : list.items.length === 0 ? (
        <p className="muted">{query ? "Никого не нашли." : "Гостей пока нет."}</p>
      ) : (
        <div className="list-group">
          {list.items.map((g) => (
            <button key={g.id} className="list-row admin-row" onClick={() => setOpenId(g.id)}>
              <span className="admin-row-main">
                <span>{g.name}{g.username ? <span className="muted"> @{g.username}</span> : null}</span>
                <span className="muted admin-row-sub">
                  {[g.club_login, g.phone === "—" ? null : g.phone, g.registered ? null : g.status].filter(Boolean).join(" · ")}
                </span>
              </span>
              {g.active_codes > 0 && <span className="pill">{g.active_codes}</span>}
              <Icon name="chevron" size={18} className="game-row-chevron" />
            </button>
          ))}
        </div>
      )}
      {list?.more && <p className="muted">Показаны первые — уточните поиск.</p>}
      {list?.pages !== undefined && list.pages > 1 && (
        <div className="pager">
          <button className="button button-secondary button-small" disabled={page === 0} onClick={() => setPage(page - 1)}>
            <Icon name="back" size={16} />
          </button>
          <span className="muted">{(list.page ?? 0) + 1} из {list.pages}</span>
          <button className="button button-secondary button-small" disabled={page + 1 >= list.pages}
            onClick={() => setPage(page + 1)}>
            <Icon name="chevron" size={16} />
          </button>
        </div>
      )}
    </Page>
  );
}

const CODE_STATUS = { active: "активен", redeemed: "погашен", expired: "истёк" } as const;

function GuestPage({ id, tz, onBack, onReset }: {
  id: number; tz: string; onBack: () => void; onReset?: (guestId: number) => Promise<boolean>;
}) {
  const [view, setView] = useState<GuestView | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const { busy, error, run } = useAction();

  useEffect(() => {
    run(() => api.admin.guest(id)).then((v) => v && setView(v));
  }, [id, run]);

  const redeem = async (code: string) => {
    const r = await run(() => api.admin.redeem(code));
    if (r) setNote(r.result === "redeemed" ? `Погашено: ${r.prize?.title}. Выдайте приз гостю.` : "Не погашено: уже погашен или истёк.");
    const v = await run(() => api.admin.guest(id));
    if (v) setView(v);
  };
  const visit = async () => {
    const v = await run(() => api.admin.visit(id));
    if (v) { setView(v); setNote("Визит отмечен. Гостю отправлено сообщение."); }
  };

  const c = view?.card;
  return (
    <Page title={view?.guest.name ?? "Гость"} onBack={onBack} back="Гости">
      {error && <p className="error-text">{error}</p>}
      {note && <p className="admin-note">{note}</p>}
      {!view ? <Loading /> : (
        <>
          <GuestCard v={view} tz={tz} busy={busy} onVisit={visit} onRedeem={redeem} />
          {c && (
            <section className="admin-card">
              <dl className="admin-facts">
                <dt>Статус</dt><dd>{c.status}</dd>
                <dt>С нами с</dt><dd>{formatDate(c.since, tz)}</dd>
                <dt>Игр</dt><dd>{c.plays}{c.last_play ? `, последняя ${formatDate(c.last_play, tz)}` : ""}</dd>
                {!view.after_visit && c.games_on && (
                  <><dt>Следующая игра</dt><dd>{c.next_play ? formatDate(c.next_play, tz) : "можно сейчас"}</dd></>
                )}
                <dt>Призы</dt><dd>к выдаче {c.active_codes}, выдано {c.redeemed}, сгорело {c.expired}</dd>
              </dl>
              {c.recent.length > 0 && (
                <>
                  <div className="list-caption">Последние призы</div>
                  {c.recent.map((p) => (
                    <div key={p.code} className="admin-prize">
                      <div>
                        <div>{p.title}</div>
                        <div className="muted">{p.code} · {formatDate(p.created_at, tz)}</div>
                      </div>
                      <span className={`status status-${p.status}`}>{CODE_STATUS[p.status]}</span>
                    </div>
                  ))}
                </>
              )}
            </section>
          )}
          {onReset && (
            <button className="button button-secondary" disabled={busy} onClick={async () => {
              if (!(await confirmAction("Сбросить регистрацию гостя? Номер и согласие снимутся, игры и призы останутся."))) return;
              if (await onReset(id)) {
                setNote("Регистрация сброшена: при следующем входе гость снова поделится номером.");
                const v = await run(() => api.admin.guest(id));
                if (v) setView(v);
              }
            }}>Сбросить регистрацию</button>
          )}
        </>
      )}
    </Page>
  );
}

// --- Игры и призы --------------------------------------------------------------------------------

export function GamesPage({ onBack, back }: { onBack: () => void; back?: string }) {
  const [state, setState] = useState<GamesState | null>(null);
  const [editing, setEditing] = useState<AdminPrize | "new" | null>(null);
  const { busy, error, run } = useAction();

  useEffect(() => {
    run(() => api.admin.games()).then((s) => s && setState(s));
  }, [run]);

  const apply = async (action: () => Promise<GamesState>) => {
    const s = await run(action);
    if (s) setState(s);
    return s;
  };

  if (state && editing) {
    const done = (s?: GamesState) => { if (s) { setState(s); setEditing(null); } };
    return editing === "new"
      ? <PrizeForm state={state} onBack={() => setEditing(null)} onDone={done} />
      : <PrizeForm state={state} prize={state.prizes.find((p) => p.id === editing.id) ?? editing}
          onBack={() => setEditing(null)} onDone={done} onState={setState} />;
  }

  const total = state?.prizes.reduce((sum, p) => sum + p.weight, 0) ?? 0;
  return (
    <Page title="Игры и призы" onBack={onBack} back={back}>
      {error && <p className="error-text">{error}</p>}
      {!state ? <Loading /> : (
        <>
          <div className="list-caption">Игры</div>
          <div className="list-group">
            {state.games.map((g) => (
              <label key={g.type} className="list-row">
                <span className="game-row-title">{g.title}</span>
                <input type="checkbox" className="switch" checked={g.enabled} disabled={busy}
                  onChange={(e) => apply(() => api.admin.toggleGame(g.type, e.target.checked))} />
              </label>
            ))}
          </div>

          <div className="list-caption">Как часто играть</div>
          {state.after_visit ? (
            <p className="muted">
              Одна игра — после {(state.visit_words ?? VISIT_LABELS).gen}: отсканируйте QR гостя на кассе, попытка действует {state.visit_days} дней.
            </p>
          ) : (
            <div className="segmented">
              {state.cooldowns.map((c) => (
                <button key={c.seconds} className={c.seconds === state.cooldown_seconds ? "active" : ""} disabled={busy}
                  onClick={() => apply(() => api.admin.cooldown(c.seconds))}>{c.title}</button>
              ))}
            </div>
          )}

          <div className="list-caption">Призы — общие для всех игр</div>
          {state.warnings.map((w) => <p key={w} className="admin-warning">{w}</p>)}
          <div className="list-group">
            {state.prizes.map((p) => (
              <button key={p.id} className="list-row admin-row" onClick={() => setEditing(p)}>
                <span className="rarity-dot" style={{ background: RARITY_FILL[p.rarity][1] }} />
                <span className="admin-row-main">
                  <span>{p.emoji ? `${p.emoji} ` : ""}{p.title}</span>
                  <span className="muted admin-row-sub">
                    {RARITY_LABEL[p.rarity]} · шанс {p.chance}%{p.is_empty ? "" : ` · срок ${p.ttl_days} дн.`}
                  </span>
                </span>
                <Icon name="chevron" size={18} className="game-row-chevron" />
              </button>
            ))}
          </div>
          {state.prizes.length < state.max_prizes && (
            <button className="button button-secondary" onClick={() => setEditing("new")}>
              <Icon name="plus" size={18} /> Добавить приз
            </button>
          )}
          <p className="muted admin-footer">
            Шанс — число: удобно, когда сумма всех равна 100 (сейчас {total}). Гости шансов не видят — только цвет
            редкости. Изменения действуют на новые игры.
          </p>
        </>
      )}
    </Page>
  );
}

function PrizeForm({ state, prize, onBack, onDone, onState }: {
  state: GamesState; prize?: AdminPrize; onBack: () => void; onDone: (s?: GamesState) => void;
  onState?: (s: GamesState) => void;
}) {
  const [empty, setEmpty] = useState(prize?.is_empty ?? false);
  const [title, setTitle] = useState(prize ? `${prize.emoji ? `${prize.emoji} ` : ""}${prize.title}` : "");
  const [weight, setWeight] = useState(prize ? String(prize.weight) : "");
  const [ttl, setTtl] = useState(String(prize?.ttl_days ?? 14));
  const { busy, error, run } = useAction();
  const others = state.prizes.filter((p) => p.id !== prize?.id).reduce((sum, p) => sum + p.weight, 0);
  const w = Number(weight) || 0;
  const chance = w > 0 ? Math.round((w / (others + w)) * 1000) / 10 : 0;

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!prize) {
      onDone(await run(() => api.admin.addPrize({ title, weight: w, empty, ttl_days: empty ? undefined : Number(ttl) })));
      return;
    }
    const before = `${prize.emoji ? `${prize.emoji} ` : ""}${prize.title}`;
    const change: { title?: string; weight?: number; ttl_days?: number } = {};
    if (title.trim() !== before) change.title = title;
    if (w !== prize.weight) change.weight = w;
    if (!prize.is_empty && Number(ttl) !== prize.ttl_days) change.ttl_days = Number(ttl);
    if (Object.keys(change).length === 0) return onBack();
    onDone(await run(() => api.admin.changePrize(prize.id, change)));
  };

  const disable = async () => {
    if (!prize || !(await confirmAction(`Выключить «${prize.title}»? Уже выданные промокоды останутся в силе.`))) return;
    onDone(await run(() => api.admin.disablePrize(prize.id)));
  };

  const image = async (file: File | null) => {
    if (!prize) return;
    const s = await run(() => api.admin.prizeImage(prize.id, file));
    if (s) onState?.(s);
  };

  return (
    <Page title={prize ? "Приз" : "Новый приз"} onBack={onBack} back="Игры и призы">
      <form className="admin-form" onSubmit={save}>
        {!prize && (
          <label className="check-row">
            <input type="checkbox" checked={empty} onChange={(e) => setEmpty(e.target.checked)} />
            <span>Пустой — «повезёт в следующий раз», без промокода</span>
          </label>
        )}
        <label className="field">
          <span>Название{empty ? " (можно не писать)" : ""}</span>
          <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={130}
            placeholder={empty ? "Повезёт в следующий раз" : state.example} />
        </label>
        <label className="field">
          <span>Шанс{w > 0 ? ` — выпадет примерно в ${chance}% игр` : ""}</span>
          <input className="input" inputMode="numeric" value={weight} placeholder="Например, 20"
            onChange={(e) => setWeight(e.target.value.replace(/\D/g, "").slice(0, 6))} />
        </label>
        {!empty && (
          <label className="field">
            <span>Срок промокода, дней</span>
            <input className="input" inputMode="numeric" value={ttl}
              onChange={(e) => setTtl(e.target.value.replace(/\D/g, "").slice(0, 3))} />
          </label>
        )}
        {error && <p className="error-text">{error}</p>}
        <button className="button" type="submit" disabled={busy || (!empty && !title.trim()) || w <= 0}>
          {prize ? "Сохранить" : "Добавить"}
        </button>
      </form>

      {prize && !prize.is_empty && (
        <section className="admin-card">
          <div className="list-caption">Картинка приза</div>
          {prize.image_url ? <img className="admin-image" src={prize.image_url} alt="" /> : (
            <p className="muted">Нет — гости видят значок цвета редкости.</p>
          )}
          <div className="admin-actions">
            <PickImage label={prize.image_url ? "Заменить" : "Загрузить"} busy={busy} onPick={image} />
            {prize.image_url && (
              <button className="button button-secondary button-small" disabled={busy} onClick={() => image(null)}>Убрать</button>
            )}
          </div>
        </section>
      )}
      {prize && (
        <button className="button button-danger" disabled={busy} onClick={disable}>
          <Icon name="trash" size={18} /> Выключить приз
        </button>
      )}
    </Page>
  );
}

// --- Сотрудники ----------------------------------------------------------------------------------

export function StaffPage({ tz, clubName, onBack, back }: {
  tz: string; clubName: string; onBack: () => void; back?: string;
}) {
  const [state, setState] = useState<StaffState | null>(null);
  const [invite, setInvite] = useState<{ link: string; expires_at: string; owner: boolean } | null>(null);
  const [copied, setCopied] = useState(false);
  const { busy, error, run } = useAction();

  useEffect(() => {
    run(() => api.admin.staff()).then((s) => s && setState(s));
  }, [run]);

  const create = async (role: "admin" | "owner") => {
    const r = await run(() => api.admin.invite(role));
    if (r) { setInvite({ ...r, owner: role === "owner" }); setCopied(false); }
  };

  const remove = async (id: number, name: string) => {
    if (!(await confirmAction(`Убрать ${name} из сотрудников? Доступ к админ-панели пропадёт сразу.`))) return;
    const s = await run(() => api.admin.removeStaff(id));
    if (s) setState(s);
  };

  const copy = async () => {
    if (!invite) return;
    try {
      await navigator.clipboard.writeText(invite.link);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  return (
    <Page title="Сотрудники" onBack={onBack} back={back}>
      {error && <p className="error-text">{error}</p>}
      {!state ? <Loading /> : (
        <>
          <div className="list-group">
            {state.items.length === 0 && <p className="muted">Сотрудников пока нет.</p>}
            {state.items.map((s) => (
              <div key={s.telegram_id} className="list-row admin-row">
                <span className="admin-row-main">
                  <span>{s.name}{s.me ? <span className="muted"> · вы</span> : null}</span>
                  <span className="muted admin-row-sub">{s.title}</span>
                </span>
                {s.removable && (
                  <button className="icon-button" aria-label={`Убрать ${s.name}`} disabled={busy}
                    onClick={() => remove(s.telegram_id, s.name)}>
                    <Icon name="trash" size={18} />
                  </button>
                )}
              </div>
            ))}
          </div>

          {invite ? (
            <section className="admin-card tone-ok">
              <div className="admin-status">Ссылка-приглашение готова</div>
              <p className="muted">
                Отправьте её человеку: он откроет бота и станет {invite.owner ? "суперадмином" : "админом"}.
                Ссылка одноразовая, действует до {formatDate(invite.expires_at, tz)}.
              </p>
              <div className="code admin-link">{invite.link}</div>
              <button className="button" onClick={() => shareLink(invite.link, `Приглашение в сотрудники: ${clubName}`)}>
                <Icon name="link" size={18} /> Отправить в Telegram
              </button>
              <button className="button button-secondary" onClick={copy}>{copied ? "Скопировано" : "Скопировать"}</button>
            </section>
          ) : (
            <>
              <button className="button" disabled={busy} onClick={() => create("admin")}>
                <Icon name="plus" size={18} /> Пригласить админа
              </button>
              {state.can_invite_owner && (
                <button className="button button-secondary" disabled={busy} onClick={() => create("owner")}>
                  Пригласить суперадмина
                </button>
              )}
            </>
          )}
          <p className="muted admin-footer">
            Админ проверяет и гасит промокоды, видит гостей и «Сегодня». Ссылка живёт {state.invite_hours} ч и
            срабатывает один раз.
          </p>
        </>
      )}
    </Page>
  );
}

// --- Оформление ----------------------------------------------------------------------------------

/** Открыть игры гостя в предпросмотре черновика (заголовок X-Preview, см. api.ts) или выйти из него. */
export function setPreview(on: boolean) {
  const url = new URL(window.location.href);
  if (on) url.searchParams.set("preview", "1");
  else url.searchParams.delete("preview");
  url.searchParams.set("tab", on ? "games" : "admin");
  window.location.replace(url.toString());
}

export function BrandingPage({ onBack, back }: { onBack: () => void; back?: string }) {
  const [state, setState] = useState<BrandingState | null>(null);
  const [prefix, setPrefix] = useState("");
  const { busy, error, run } = useAction();

  const apply = async (action: () => Promise<BrandingState>) => {
    const s = await run(action);
    if (s) { setState(s); setPrefix(s.code_prefix); }
  };
  useEffect(() => { apply(() => api.admin.branding()); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const c = state?.custom;
  return (
    <Page title="Оформление" onBack={onBack} back={back}>
      {error && <p className="error-text">{error}</p>}
      {!state ? <Loading /> : (
        <>
          {state.style_choice && (
            <>
              <div className="list-caption">Вид</div>
              <div className="segmented">
                {state.styles.map((s) => (
                  <button key={s.key} className={s.key === state.style ? "active" : ""} disabled={busy}
                    onClick={() => apply(() => api.admin.setBranding({ style: s.key }))}>{s.title}</button>
                ))}
              </div>
            </>
          )}
          {state.palette_matters && (
            <>
              <div className="list-caption">Палитра</div>
              <div className="palettes">
                {state.palettes.map((p) => (
                  <button key={p.key} className={`palette ${p.key === state.palette ? "active" : ""}`} disabled={busy}
                    onClick={() => apply(() => api.admin.setBranding({ palette: p.key }))}>
                    <span className="palette-dot" style={{ background: p.accent }} />
                    {p.title}
                  </button>
                ))}
              </div>
            </>
          )}

          <div className="list-caption">Префикс промокодов</div>
          <form className="code-form" onSubmit={(e) => { e.preventDefault(); apply(() => api.admin.setBranding({ code_prefix: prefix })); }}>
            <input className="input" value={prefix} maxLength={4} autoCapitalize="characters"
              onChange={(e) => setPrefix(e.target.value.toUpperCase().replace(/[^A-Z]/g, ""))} />
            <button className="button button-secondary" type="submit" disabled={busy || prefix === state.code_prefix}>
              Сохранить
            </button>
          </form>
          <p className="muted">Новые коды: {state.code_prefix}-XXXXXX. 2–4 латинские буквы.</p>

          <div className="list-caption">Логотип</div>
          <div className="admin-actions">
            {state.logo_url && <img className="admin-logo" src={state.logo_url} alt="" />}
            <PickImage label={state.logo_url ? "Заменить" : "Загрузить"} busy={busy} onPick={(f) => apply(() => api.admin.logo(f))} />
            {state.logo_url && (
              <button className="button button-secondary button-small" disabled={busy}
                onClick={() => apply(() => api.admin.logo(null))}>Убрать</button>
            )}
          </div>

          {c && (
            <>
              <div className="list-caption">Своё оформление</div>
              <section className={`admin-card ${c.has_draft ? "tone-warn" : ""}`}>
                <p className="muted">
                  {c.has_draft
                    ? "Есть изменения, которых гости ещё не видят. Посмотрите и опубликуйте."
                    : "Изменения сначала попадают в черновик — гости увидят их после «Опубликовать»."}
                </p>
                {c.has_draft && (
                  <div className="admin-actions">
                    <button className="button button-small" disabled={busy} onClick={() => apply(() => api.admin.publish())}>
                      Опубликовать
                    </button>
                    <button className="button button-secondary button-small" onClick={() => setPreview(true)}>Предпросмотр</button>
                    <button className="button button-secondary button-small" disabled={busy}
                      onClick={() => apply(() => api.admin.discard())}>Отменить</button>
                  </div>
                )}
              </section>

              <ColorRow label="Цвет кнопок" value={c.accent} busy={busy}
                onPick={(v) => apply(() => api.admin.setCustom({ accent: v }))}
                onReset={() => apply(() => api.admin.removeCustom("accent"))} />
              {!c.minimal && (
                <>
                  <ColorRow label="Обод колеса" value={c.rim} busy={busy}
                    onPick={(v) => apply(() => api.admin.setCustom({ rim: v }))}
                    onReset={() => apply(() => api.admin.removeCustom("rim"))} />
                  <ColorRow label="Фон" value={c.background?.color ?? null} busy={busy}
                    note={c.background?.image_url ? "сейчас картинка" : undefined}
                    onPick={(v) => apply(() => api.admin.setCustom({ background: v }))}
                    onReset={() => apply(() => api.admin.removeCustom("background"))} />
                  <div className="admin-actions">
                    <PickImage label="Картинка фона" busy={busy} onPick={(f) => apply(() => api.admin.customImage("bg_image", f))} />
                  </div>
                </>
              )}

              <div className="list-caption">Шрифт</div>
              <div className="segmented segmented-wrap">
                <button className={!c.font ? "active" : ""} disabled={busy}
                  onClick={() => apply(() => api.admin.removeCustom("font"))}>Стандартный</button>
                {c.fonts.map((f) => (
                  <button key={f.key} className={c.font === f.key ? "active" : ""} disabled={busy}
                    onClick={() => apply(() => api.admin.setCustom({ font: f.key }))}>{f.title.split(" — ")[0]}</button>
                ))}
              </div>

              <div className="list-caption">Картинки игр</div>
              <div className="list-group">
                {c.images.map((img) => (
                  <div key={img.key} className="list-row admin-row">
                    {img.url ? <img className="admin-thumb" src={img.url} alt="" /> : <span className="admin-thumb" />}
                    <span className="admin-row-main">{img.title}</span>
                    <PickImage label={img.url ? "Заменить" : "Загрузить"} busy={busy}
                      onPick={(f) => apply(() => api.admin.customImage(img.key, f))} />
                    {img.url && (
                      <button className="icon-button" aria-label="Убрать" disabled={busy}
                        onClick={() => apply(() => api.admin.removeCustom(img.key))}><Icon name="x" size={16} /></button>
                    )}
                  </div>
                ))}
              </div>
            </>
          )}
        </>
      )}
    </Page>
  );
}

function ColorRow({ label, value, note, busy, onPick, onReset }: {
  label: string; value: string | null; note?: string; busy: boolean;
  onPick: (v: string) => void; onReset: () => void;
}) {
  // Сохраняем, когда цвет выбран (событие change), а не на каждое движение ползунка.
  const input = useRef<HTMLInputElement>(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  useEffect(() => {
    const el = input.current;
    const done = () => el && pick.current(el.value);
    el?.addEventListener("change", done);
    return () => el?.removeEventListener("change", done);
  }, []);
  return (
    <div className="list-row admin-row">
      <span className="admin-row-main">
        <span>{label}</span>
        <span className="muted admin-row-sub">{note ?? value ?? "стандартный"}</span>
      </span>
      <input ref={input} type="color" className="color-input" key={value ?? "none"}
        defaultValue={value && value.length === 7 ? value : "#7c5cff"} disabled={busy} aria-label={label} />
      {(value || note) && (
        <button className="icon-button" aria-label="Сбросить" disabled={busy} onClick={onReset}><Icon name="x" size={16} /></button>
      )}
    </div>
  );
}

// --- Карточка заведения (суперадмин и владелец) ------------------------------------------------

type VenueField = "address" | "hours" | "phone" | "instagram" | "booking" | "map";

const VENUE_FIELDS: { key: VenueField; label: string; placeholder: string; multiline?: boolean; type?: string }[] = [
  { key: "address", label: "Адрес", placeholder: "Алматы, ул. Абая 10" },
  { key: "hours", label: "Часы работы", placeholder: "Ежедневно 10:00–21:00", multiline: true },
  { key: "phone", label: "Телефон", placeholder: "+7 701 123 45 67", type: "tel" },
  { key: "booking", label: "Ссылка «Записаться»", placeholder: "https://… (запись онлайн или WhatsApp)", type: "url" },
  { key: "instagram", label: "Instagram", placeholder: "@barber_king" },
  { key: "map", label: "Ссылка «На карте»", placeholder: "https://2gis.kz/…", type: "url" },
];

export function VenuePage({ onBack, back }: { onBack: () => void; back?: string }) {
  const [state, setState] = useState<VenueForm | null>(null);
  const [form, setForm] = useState<Record<VenueField, string> | null>(null);
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();

  const apply = async (action: () => Promise<VenueForm>) => {
    const s = await run(action);
    if (s) {
      setState(s);
      setForm({ address: s.address, hours: s.hours, phone: s.phone, instagram: s.instagram, booking: s.booking, map: s.map });
    }
    return s;
  };
  useEffect(() => { apply(() => api.admin.info()); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const changed = !!(state && form && VENUE_FIELDS.some((f) => form[f.key] !== state[f.key]));
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!form || !state) return;
    const changes = Object.fromEntries(VENUE_FIELDS.filter((f) => form[f.key] !== state[f.key]).map((f) => [f.key, form[f.key]]));
    if (await apply(() => api.admin.setInfo(changes))) setSaved(true);
  };

  return (
    <Page title="Карточка заведения" onBack={onBack} back={back}>
      <p className="muted">Гости видят её во вкладке «Ещё»: фото, адрес, часы и кнопки. Заполните то, что нужно, остальное можно оставить пустым.</p>
      {error && <p className="error-text">{error}</p>}
      {!state || !form ? <Loading /> : (
        <>
          <div className="list-caption">Фото</div>
          <div className="admin-actions">
            {state.photo_url && <img className="venue-photo-thumb" src={state.photo_url} alt="" />}
            <PickImage label={state.photo_url ? "Заменить" : "Загрузить"} busy={busy} onPick={(f) => apply(() => api.admin.infoPhoto(f))} />
            {state.photo_url && (
              <button className="button button-secondary button-small" disabled={busy}
                onClick={() => apply(() => api.admin.infoPhoto(null))}>Убрать</button>
            )}
          </div>
          <form className="admin-form venue-form" onSubmit={save}>
            {VENUE_FIELDS.map((f) => (
              <label key={f.key} className="field">
                <span className="field-label">{f.label}</span>
                {f.multiline ? (
                  <textarea className="input textarea" rows={2} value={form[f.key]} placeholder={f.placeholder}
                    maxLength={state.limits.hours} onChange={(e) => { setSaved(false); setForm({ ...form, [f.key]: e.target.value }); }} />
                ) : (
                  <input className="input" value={form[f.key]} placeholder={f.placeholder} type={f.type ?? "text"}
                    maxLength={f.key === "address" ? state.limits.address : 300}
                    onChange={(e) => { setSaved(false); setForm({ ...form, [f.key]: e.target.value }); }} />
                )}
              </label>
            ))}
            <button className="button" type="submit" disabled={busy || !changed}>{saved && !changed ? "Сохранено" : "Сохранить"}</button>
          </form>
        </>
      )}
    </Page>
  );
}
