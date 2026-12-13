// «Ещё» для гостя: правила, «Мои данные» (как /privacy в боте) и «Удалить мои данные» (как /forget).
// Удаление — отзыв согласия по закону РК о персональных данных; решает и удаляет сервер.

import { type FormEvent, useEffect, useState } from "react";
import { ApiError, api, type Me, type Privacy, type VenueInfo } from "./api";
import { Icon } from "./Icon";
import { haptic, openExternal } from "./telegram";
import { type ThemeChoice, setThemeChoice, themeChoice } from "./theme";

/** onChanged(toGames) — обновить данные; после удаления — вернуться к регистрации на «Играх». */
export function MoreTab({ me, onShowRules, onChanged }: {
  me: Me; onShowRules: () => void; onChanged: (toGames?: boolean) => Promise<void>;
}) {
  const [page, setPage] = useState<"list" | "privacy" | "login">("list");
  const [confirm, setConfirm] = useState(false);
  // Удалять нечего, пока гость не дал ни номера, ни согласия.
  const hasData = me.guest.has_phone || me.guest.has_consent;

  if (page === "privacy") return <PrivacyView onBack={() => setPage("list")} />;
  if (page === "login") {
    return (
      <article className="rules">
        <button className="back-link" onClick={() => setPage("list")}><Icon name="back" size={16} /> Ещё</button>
        <h2>Логин в клубе</h2>
        <LoginForm initial={me.guest.club_login ?? ""} button="Сохранить" onSaved={async () => {
          await onChanged(false);
          setPage("list");
        }} />
      </article>
    );
  }
  return (
    <>
      <h2 className="page-title">Ещё</h2>
      {me.club.info && <VenueCard name={me.club.name} info={me.club.info} />}
      {me.club.style === "minimal" && <ThemePicker />}
      <div className="list-group">
        <button className="list-row" onClick={onShowRules}>
          <Icon name="rules" size={20} />
          <span>Правила акции</span>
          <Icon name="chevron" size={18} className="game-row-chevron" />
        </button>
        {me.guest.login_required && me.guest.club_login && (
          <button className="list-row" onClick={() => setPage("login")}>
            <Icon name="gamepad" size={20} />
            <span>Логин в клубе: {me.guest.club_login}</span>
            <Icon name="chevron" size={18} className="game-row-chevron" />
          </button>
        )}
        <button className="list-row" onClick={() => setPage("privacy")}>
          <Icon name="shield" size={20} />
          <span>Мои данные</span>
          <Icon name="chevron" size={18} className="game-row-chevron" />
        </button>
        {hasData && (
          <button className="list-row list-row-danger" onClick={() => setConfirm(true)}>
            <Icon name="trash" size={20} />
            <span>Удалить мои данные</span>
          </button>
        )}
      </div>
      {confirm && <ForgetModal timer={!me.visit?.required} onClose={() => setConfirm(false)} onDone={onChanged} />}
    </>
  );
}

/** Логин в системе клуба (ПК-клуб): шаг регистрации и смена в «Ещё». Проверяет сервер. */
export function LoginForm({ initial = "", button, onSaved }: { initial?: string; button: string; onSaved: () => Promise<void> }) {
  const [value, setValue] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.login(value);
      haptic.notify("success");
      await onSaved();
    } catch (err) {
      haptic.notify("error");
      setError(err instanceof ApiError ? err.message : "Не получилось, попробуйте ещё раз");
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="login-form" onSubmit={submit}>
      <p className="muted">Логин, под которым вы садитесь за компьютер в клубе. По нему администратор начислит выигранные часы.</p>
      <input
        className="input"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Ваш логин"
        autoCapitalize="none"
        autoComplete="username"
        spellCheck={false}
        maxLength={32}
      />
      {error && <p className="error-text">{error}</p>}
      <button className="button" type="submit" disabled={busy || value.trim().length < 2}>{busy ? "Сохраняем…" : button}</button>
    </form>
  );
}

function PrivacyView({ onBack }: { onBack: () => void }) {
  const [data, setData] = useState<Privacy | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.privacy().then(setData, (e) => setError(e instanceof ApiError ? e.message : "Ошибка загрузки"));
  }, []);
  return (
    <article className="rules">
      <button className="back-link" onClick={onBack}><Icon name="back" size={16} /> Ещё</button>
      <h2>Мои данные</h2>
      {error && <p className="error-text">{error}</p>}
      {data?.sections.map((s) => (
        <section key={s.title} className="privacy-section">
          <div className="privacy-title">{s.title}</div>
          <p className="rules-text">{s.text}</p>
        </section>
      ))}
      {data?.policy_url && (
        <button className="button button-secondary" onClick={() => { haptic.impact("light"); openExternal(data.policy_url!); }}>
          Политика обработки данных
        </button>
      )}
    </article>
  );
}

function ForgetModal({ timer, onClose, onDone }: { timer: boolean; onClose: () => void; onDone: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const forget = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.forget();
      haptic.notify("success");
      setDone(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Не получилось, попробуйте ещё раз");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={done ? undefined : onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-icon"><Icon name={done ? "check" : "trash"} size={40} /></div>
        {done ? (
          <>
            <h2>Данные удалены</h2>
            <p className="muted">Согласие отозвано. Из резервных копий данные исчезнут в течение 14 дней. Чтобы снова участвовать, пройдите регистрацию.</p>
            <button className="button" onClick={() => onDone()}>Понятно</button>
          </>
        ) : (
          <>
            <h2>Удалить ваши данные?</h2>
            <p className="muted">
              Удалятся номер телефона, игры, призы и промокоды — в том числе ещё не полученные. Вернуть их будет нельзя.
              {timer && " Если до следующей игры оставалось время, ожидание сохранится — без номера и имени."}
            </p>
            {error && <p className="error-text">{error}</p>}
            <button className="button button-danger" disabled={busy} onClick={forget}>{busy ? "Удаляем…" : "Да, удалить"}</button>
            <button className="button button-secondary" disabled={busy} onClick={onClose}>Нет</button>
          </>
        )}
      </div>
    </div>
  );
}

/** Карточка заведения: фото, адрес, часы и кнопки. Ссылки готовит сервер (только https:// и tel:). */
function VenueCard({ name, info }: { name: string; info: VenueInfo }) {
  const links = [
    info.booking_url && { label: "Записаться", url: info.booking_url, primary: true },
    info.phone_url && { label: "Позвонить", url: info.phone_url },
    info.map_url && { label: "На карте", url: info.map_url },
    info.instagram_url && { label: "Instagram", url: info.instagram_url },
  ].filter(Boolean) as { label: string; url: string; primary?: boolean }[];
  return (
    <section className="venue-card">
      {info.photo_url && <img className="venue-photo" src={info.photo_url} alt="" />}
      <div className="venue-body">
        <h3 className="venue-name">{name}</h3>
        {info.address && <p className="venue-line"><Icon name="pin" size={16} />{info.address}</p>}
        {info.hours && <p className="venue-line venue-hours"><Icon name="clock" size={16} />{info.hours}</p>}
        {info.phone && <p className="venue-line"><Icon name="phone" size={16} />{info.phone}</p>}
        {links.length > 0 && (
          <div className="venue-actions">
            {links.map((l) => (
              <button key={l.label} className={`button button-small ${l.primary ? "" : "button-secondary"}`}
                onClick={() => { haptic.impact("light"); openExternal(l.url); }}>{l.label}</button>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

const THEMES: { key: ThemeChoice; title: string }[] = [
  { key: "auto", title: "Как в Telegram" },
  { key: "dark", title: "Тёмная" },
  { key: "light", title: "Светлая" },
];

/** Тема приложения (только у вида «Минимализм»): запоминается на этом телефоне. */
function ThemePicker() {
  const [choice, setChoice] = useState<ThemeChoice>(themeChoice);
  return (
    <>
      <div className="list-caption">Тема</div>
      <div className="segmented theme-picker">
        {THEMES.map((t) => (
          <button key={t.key} className={t.key === choice ? "active" : ""} onClick={() => {
            haptic.impact("light");
            setChoice(t.key);
            setThemeChoice(t.key);
          }}>{t.title}</button>
        ))}
      </div>
    </>
  );
}
