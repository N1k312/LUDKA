import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  api,
  canShareContact,
  isMock,
  shareContact,
  type Branding,
  type ImageKey,
  type Game,
  type GameType,
  type Me,
  type Prize,
  type Sector,
  type SpinResult,
  type Words,
  onSettingsChanged,
  wordsOf,
} from "./api";
import { CaseGame, type CaseHandle } from "./CaseGame";
import { GiftGame } from "./GiftGame";
import { Confetti } from "./Confetti";
import { Cups } from "./Cups";
import { formatCountdown, formatDate, formatWaitShort } from "./format";
import { PrizeList, QrImage, QrModal } from "./Prizes";
import { GameArt, Icon, Picture, type IconName } from "./Icon";
import { GAME_META, RARITY_LABEL, rarityOf } from "./rarity";
import { setSoundEnabled, soundEnabled, unlock as unlockSound } from "./sound";
import { goFullscreen, haptic, inTelegram, tg } from "./telegram";
import { applyBranding, minimalButton, onThemeChange } from "./theme";
import { Wheel, type WheelHandle } from "./Wheel";
import { AdminTab } from "./Admin";
import { LoginForm, MoreTab } from "./More";

type Tab = "games" | "prizes" | "rules" | "qr" | "more" | "admin";

const params = new URLSearchParams(window.location.search);
const TABS: Tab[] = ["games", "prizes", "rules", "qr", "more", "admin"];
const initialTab: Tab = TABS.find((t) => t === params.get("tab")) ?? "games";
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const VISIT_POLL_MS = 3000;
const WAIT_POLL_MS = 15 * 60 * 1000;
export function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [tab, setTab] = useState<Tab>(initialTab);
  const [game, setGame] = useState<GameType | null>(null);
  const [sound, setSound] = useState(soundEnabled());

  const load = useCallback(async () => {
    try {
      setMe(await api.me());
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "error", "Что-то пошло не так"));
    }
  }, []);

  useEffect(() => {
    tg?.ready();
    tg?.expand();
    goFullscreen();
    load();
  }, [load]);

  const [themeTick, setThemeTick] = useState(0);
  useEffect(() => onThemeChange(() => setThemeTick((n) => n + 1)), []);
  useEffect(() => applyBranding(me?.branding, me?.club.style), [me?.branding, me?.club.style, themeTick]);

  // Изменили оформление, игры или призы во вкладке «Админ» — тема и лобби обновляются сразу.
  // Вернулись в приложение (свернули и открыли) — тоже перечитываем: настройки мог поменять другой сотрудник.
  // Во время игры не трогаем, чтобы не мешать анимации.
  const playing = useRef(false);
  playing.current = game !== null;
  useEffect(() => {
    let timer: number | undefined;
    const refresh = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => { if (!playing.current) load(); }, 300);
    };
    const visible = () => { if (document.visibilityState === "visible") refresh(); };
    const off = onSettingsChanged(refresh);
    document.addEventListener("visibilitychange", visible);
    return () => {
      off();
      document.removeEventListener("visibilitychange", visible);
      window.clearTimeout(timer);
    };
  }, [load]);

  // Игра после визита/покупки: пока у гостя нет попытки и приложение на экране, раз в несколько секунд
  // спрашиваем сервер — мастер или бариста отметил, и игра открывается сама, без «свернуть-открыть».
  // Не дольше WAIT_POLL_MS подряд: забытое открытое приложение не нагружает сервер (вернулись в него — /me перечитается).
  const locked = me ? visitLocked(me) : false;
  useEffect(() => {
    if (!locked) return;
    const started = Date.now();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "visible" || playing.current) return;
      if (Date.now() - started > WAIT_POLL_MS) return window.clearInterval(timer);
      api.me().then((fresh) => {
        if (visitLocked(fresh)) return;
        haptic.notify("success");
        setMe(fresh);
        setTab((t) => (t === "qr" ? "games" : t)); // гость показывал QR — сразу к играм
      }, () => { /* нет связи — попробуем в следующий раз */ });
    }, VISIT_POLL_MS);
    return () => window.clearInterval(timer);
  }, [locked]);

  // Системная кнопка «Назад»: из игры — в лобби, с других вкладок — к играм.
  useEffect(() => {
    const button = tg?.BackButton;
    if (!inTelegram || !button) return;
    const back = () => {
      if (!game) return setTab(tab === "rules" ? "more" : "games");
      setGame(null);
      load(); // лимит один на все игры — таймеры в лобби должны быть свежими
    };
    if (tab === "games" && !game) button.hide();
    else button.show();
    button.onClick(back);
    return () => button.offClick(back);
  }, [tab, game, load]);

  if (error) {
    const offline = error.code === "network";
    return (
      <Screen>
        <Notice icon={offline ? "offline" : error.status === 401 ? "lock" : "alert"} title={offline ? "Нет связи" : error.message}>
          {offline && <p>Проверьте интернет и попробуйте ещё раз.</p>}
          {error.status !== 401 && <button className="button" onClick={load}>Повторить</button>}
        </Notice>
      </Screen>
    );
  }
  if (!me) return <Skeleton />;

  const b = me.branding;
  // В предпросмотре смотрим игры без регистрации: играть в нём всё равно нельзя.
  const registered = me.guest.registered || Boolean(me.preview);
  const current = game ? me.games.find((g) => g.type === game) : undefined;
  // «Минимализм» с игрой после визита (барбершоп): вкладка «Мой QR» вместо «Правил», правила — в ней.
  const minimal = me.club.style === "minimal";
  const qrTab = minimal && Boolean(me.visit?.required);
  const staff = Boolean(me.staff);
  const switchTab = (t: Tab) => {
    setTab(t);
    setGame(null);
  };

  return (
    <Screen>
      <header className="header">
        {b.logo_url && <img className="logo" src={b.logo_url} alt="" />}
        <div>
          <div className="club-name">{me.club.name}</div>
          <div className="header-sub">Игры {wordsOf(me.club.words).genitive}</div>
        </div>
        {isMock && <span className="badge">мок</span>}
        {me.preview && <span className="badge badge-preview">предпросмотр</span>}
        <button
          className="icon-button"
          aria-label={sound ? "Выключить звук" : "Включить звук"}
          onClick={() => {
            setSoundEnabled(!sound);
            setSound(!sound);
          }}
        >
          <Icon name={sound ? "volume" : "mute"} size={19} />
        </button>
      </header>

      <main className="content">
        {tab === "games" && !registered && (
          <Registration me={me} onChanged={load} onShowRules={() => switchTab("rules")} />
        )}
        {tab === "games" && registered && !current && (
          <Lobby me={me} minimal={minimal} onOpen={setGame} onShowQr={qrTab ? () => switchTab("qr") : undefined} />
        )}
        {tab === "games" && registered && current && (
          <GameScreen
            key={current.type}
            me={me}
            game={current}
            onBack={() => {
              setGame(null);
              load();
            }}
            onChanged={load}
            onShowPrizes={() => switchTab("prizes")}
          />
        )}
        {tab === "prizes" && <PrizesTab me={me} showQr={!qrTab} />}
        {tab === "rules" && <RulesTab />}
        {tab === "qr" && <QrTab me={me} />}
        {tab === "more" && (
          <MoreTab
            me={me}
            onShowRules={() => switchTab("rules")}
            onChanged={async (toGames = true) => {
              await load();
              if (toGames) switchTab("games");
            }}
          />
        )}
        {tab === "admin" && (staff ? <AdminTab me={me} /> : <Notice icon="lock" title="Это раздел для сотрудников" />)}
      </main>

      <nav className="tabs">
        <TabButton active={tab === "games"} onClick={() => switchTab("games")} icon="gamepad" label="Игры" />
        <TabButton active={tab === "prizes"} onClick={() => switchTab("prizes")} icon="gift" label={minimal ? "Призы" : "Мои призы"} />
        {qrTab && <TabButton active={tab === "qr"} onClick={() => switchTab("qr")} icon="qr" label="Мой QR" />}
        <TabButton active={tab === "more" || tab === "rules"} onClick={() => switchTab("more")} icon="more" label="Ещё" />
        {staff && <TabButton active={tab === "admin"} onClick={() => switchTab("admin")} icon="briefcase" label="Админ" />}
      </nav>
    </Screen>
  );
}

// --- Лобби ------------------------------------------------------------------------------

const CARD_IMAGE: Record<GameType, ImageKey> = { wheel: "card_wheel", cups: "card_cups", case: "card_case" };

const LINE_ICON: Record<GameType, IconName> = { wheel: "wheel", cups: "cup", case: "gift" };

/** В «Минимализме» кейс выглядит как подарок — и называется так же. */
const gameTitle = (g: Game, minimal: boolean) => (minimal && g.type === "case" ? "Подарок" : g.title);
const gameAction = (type: GameType, minimal: boolean) =>
  minimal && type === "case" ? "Открыть подарок" : GAME_META[type].action;

function Lobby({
  me,
  minimal,
  onOpen,
  onShowQr,
}: {
  me: Me;
  minimal: boolean;
  onOpen: (game: GameType) => void;
  onShowQr?: () => void;
}) {
  const games = me.games.filter((g) => g.enabled);
  const waiting = games.some((g) => g.next_play_at);
  const now = useNow(waiting ? 1000 : null);

  if (!me.available) {
    return (
      <Notice icon="pause" title="Акция временно недоступна">
        <p>Уже выигранные призы можно получить по промокоду у администратора.</p>
      </Notice>
    );
  }
  if (games.length === 0) return <Notice icon="tool" title="Игры сейчас выключены" />;
  const locked = visitLocked(me);
  const open = (type: GameType) => {
    haptic.impact("light");
    onOpen(type);
  };

  if (minimal) {
    const w = wordsOf(me.club.words);
    const waits = games.map((g) => (g.next_play_at ? new Date(g.next_play_at).getTime() - now : 0));
    const allWait = waits.every((ms) => ms > 0);
    const [title, sub] = me.visit?.has_credit
      ? ["У вас 1 попытка", me.visit.expires_at ? `до ${formatDate(me.visit.expires_at, me.club.timezone)}` : ""]
      : locked
        ? [`Игра откроется после ${w.visit_gen}`, `Покажите свой QR ${w.staff}`]
        : allWait
          ? ["Следующая игра", `через ${formatWaitShort(Math.min(...waits))}`]
          : ["Попытка ждёт вас", games.length > 1 ? "Выберите игру — попытка одна на все" : "Сыграйте и выиграйте приз"];
    return (
      <>
        <div className="status-line">
          <div className="status-title">{title}</div>
          <div className="status-sub">{sub}</div>
        </div>
        {locked && onShowQr && me.visit?.qr ? (
          <button className="button status-action" onClick={onShowQr}><Icon name="qr" size={18} /> Показать мой QR</button>
        ) : (
          locked && me.visit?.qr && <VisitCard me={me} qr={me.visit.qr} />
        )}
        <div className="game-list">
          {games.map((g, i) => (
            <button key={g.type} className="game-row" onClick={() => open(g.type)}>
              <Icon name={LINE_ICON[g.type]} size={22} />
              <span className="game-row-title">{gameTitle(g, true)}</span>
              {!locked && !allWait && waits[i] > 0 && <span className="game-row-wait">{formatWaitShort(waits[i])}</span>}
              <Icon name="chevron" size={18} className="game-row-chevron" />
            </button>
          ))}
        </div>
      </>
    );
  }

  return (
    <>
      <div className="hero">
        <h2>Привет, {me.guest.first_name}!</h2>
        <p className="muted">
          {me.visit?.has_credit && me.visit.expires_at
            ? `У вас есть попытка за ${wordsOf(me.club.words).visit_acc} — до ${formatDate(me.visit.expires_at, me.club.timezone)}. Выбирайте игру.`
            : locked
              ? `${capitalize(wordsOf(me.club.words).after_each)} — новая попытка выиграть приз ${wordsOf(me.club.words).genitive}.`
              : games.length > 1
              ? "Выбирайте любую игру — попытка одна на все."
              : `Играйте и выигрывайте призы ${wordsOf(me.club.words).genitive}.`}
        </p>
      </div>
      {locked && me.visit?.qr && <VisitCard me={me} qr={me.visit.qr} />}
      <div className="games">
        {games.map((g) => {
          const meta = GAME_META[g.type];
          const wait = g.next_play_at ? new Date(g.next_play_at).getTime() - now : 0;
          return (
            <button
              key={g.type}
              className="game-card"
              onClick={() => open(g.type)}
            >
              <span className="game-art" aria-hidden="true"><Picture src={me.branding.custom?.images[CARD_IMAGE[g.type]]} size={56}
                  fallback={<GameArt type={g.type} size={38} />} /></span>
              <span className="game-main">
                <span className="game-title">{g.title}</span>
                <span className="game-sub">{meta.sub}</span>
              </span>
              {locked ? (
                <span className="pill pill-wait">После {wordsOf(me.club.words).visit_gen}</span>
              ) : wait > 0 ? (
                <span className="pill pill-wait"><Icon name="clock" size={13} /> {formatWaitShort(wait)}</span>
              ) : (
                <span className="pill pill-ready">Играть</span>
              )}
            </button>
          );
        })}
      </div>
      <div className="legend">
        <span className="rarity-legendary">очень редкий</span>
        <span className="rarity-rare">редкий</span>
        <span className="rarity-common">обычный</span>
      </div>
    </>
  );
}

/** Режим «после визита» (барбершоп) и попытки нет — играть нельзя, показываем QR гостя. */
function visitLocked(me: Me): boolean {
  return !!me.visit?.required && !me.visit.has_credit;
}

function VisitCard({ me, qr }: { me: Me; qr: string }) {
  const w = wordsOf(me.club.words);
  return (
    <section className="visit-card">
      <div className="visit-title">Игра откроется после {w.visit_gen}</div>
      <p className="visit-text">Покажите этот QR {w.staff} — вам начислят попытку, и можно будет сыграть. По нему же выдают выигранные призы.</p>
      <QrImage value={qr} size={200} />
    </section>
  );
}

// --- Экран игры -------------------------------------------------------------------------

function GameScreen({
  me,
  game,
  onBack,
  onChanged,
  onShowPrizes,
}: {
  me: Me;
  game: Game;
  onBack: () => void;
  onChanged: () => void;
  onShowPrizes: () => void;
}) {
  const minimal = me.club.style === "minimal";
  const action = gameAction(game.type, minimal);
  const wheelRef = useRef<WheelHandle>(null);
  const caseRef = useRef<CaseHandle>(null);
  const [prizes, setPrizes] = useState<Sector[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<SpinResult | null>(null);
  const [playError, setPlayError] = useState<string | null>(null);
  const [nextAt, setNextAt] = useState<string | null>(game.next_play_at);
  const [round, setRound] = useState(0);
  const now = useNow(nextAt ? 1000 : null);
  const b = me.branding;
  const custom = b.custom;
  // Цвет кнопки Telegram (MainButton) — как у кнопок на странице: в «Минимализме» белая (в светлой теме — чёрная).
  const accent = custom?.accent ?? (minimal ? minimalButton().accent : b.accent);
  const accentText = custom?.accent_text ?? (minimal ? minimalButton().text : "#ffffff");

  useEffect(() => {
    api.prizesOf(game.type).then(setPrizes, () => setPrizes([]));
  }, [game.type]);

  const waitMs = nextAt ? new Date(nextAt).getTime() - now : 0;
  const ready = me.available && game.enabled && (prizes?.length ?? 0) > 0;
  const locked = visitLocked(me);
  const canPlay = ready && !busy && !result && waitMs <= 0 && !me.preview && !locked;

  /** Ход на сервере. null — отказ: лимит или ошибка (сообщение уже показано). */
  const request = async (choice?: number): Promise<SpinResult | null> => {
    unlockSound();
    setPlayError(null);
    setBusy(true);
    haptic.impact("medium");
    try {
      return await api.play(game.type, choice);
    } catch (e) {
      const err = e instanceof ApiError ? e : null;
      if (err?.code === "cooldown" && err.nextSpinAt) {
        setNextAt(err.nextSpinAt);
        onChanged();
      } else if (err?.code === "visit_required") {
        setPlayError(err.message);
        onChanged();
      } else setPlayError(err?.message ?? "Что-то пошло не так, попробуйте позже");
      haptic.notify("error");
      setBusy(false);
      return null;
    }
  };

  const finish = (res: SpinResult) => {
    haptic.notify(res.prize.is_empty ? "warning" : "success");
    setResult(res);
    setNextAt(res.next_spin_at);
    setBusy(false);
  };

  /** Колесо и кейс: кнопка «Играть». Стаканчики запускаются нажатием на стаканчик. */
  const start = async () => {
    if (!canPlay || game.type === "cups") return;
    const res = await request();
    if (!res) return;
    if (game.type === "wheel") await wheelRef.current?.spinTo(res.prize.id);
    else await caseRef.current?.roll(res.prize);
    finish(res);
  };

  // Главная кнопка Telegram внизу экрана.
  const startRef = useRef(start);
  startRef.current = start;
  useEffect(() => {
    const mb = tg?.MainButton;
    if (!inTelegram || !mb) return;
    const onClick = () => startRef.current();
    if (game.type !== "cups" && busy) {
      mb.setParams({ text: "Играем…", is_visible: true, is_active: false });
      mb.showProgress();
    } else if (game.type !== "cups" && canPlay) {
      mb.hideProgress();
      mb.setParams({ text: action, is_visible: true, is_active: true, color: accent, text_color: accentText });
    } else {
      mb.hideProgress();
      mb.hide();
    }
    mb.onClick(onClick);
    return () => mb.offClick(onClick);
  }, [canPlay, busy, game.type, action, accent, accentText]);
  useEffect(() => () => tg?.MainButton?.hide(), []);

  const close = () => {
    setResult(null);
    setRound((r) => r + 1);
    onChanged();
  };

  return (
    <div className="game-screen">
      {!inTelegram && <button className="back-link" onClick={onBack}><Icon name="back" size={16} /> Все игры</button>}
      <h2>{gameTitle(game, minimal)}</h2>
      {game.type === "cups" && <p className="muted game-hint">Под одним из стаканчиков может быть приз. Выберите один.</p>}

      {!prizes ? (
        <div className="sk sk-wheel" />
      ) : prizes.length === 0 ? (
        <Notice icon="tool" title="Призы ещё не настроены" />
      ) : (
        <>
          {game.type === "wheel" && (
            <Wheel
              ref={wheelRef}
              sectors={prizes}
              colors={custom?.rim ? { ...b, rim: custom.rim } : b}
              hubImage={custom?.images.hub}
              idle={!busy && !result}
              minimal={minimal}
            />
          )}
          {game.type === "cups" && (
            <Cups
              key={round}
              disabled={!canPlay}
              cupImage={custom?.images.cup}
              onPick={(i) => request(i)}
              onRevealed={finish}
            />
          )}
          {game.type === "case" && (minimal ? (
            <GiftGame key={round} ref={caseRef} prizes={prizes} />
          ) : (
            <CaseGame key={round} ref={caseRef} prizes={prizes} caseImage={custom?.images.case} />
          ))}
        </>
      )}

      {me.preview && <p className="muted game-hint">Это предпросмотр оформления: играть здесь нельзя.</p>}
      {locked && !result && !me.preview && me.visit?.qr && <VisitCard me={me} qr={me.visit.qr} />}
      {waitMs > 0 && !busy && !me.preview ? (
        <div className="cooldown">
          <div className="cooldown-label">Следующая игра через</div>
          <div className="cooldown-timer">{formatCountdown(waitMs)}</div>
        </div>
      ) : (
        !inTelegram && game.type !== "cups" && ready && (
          <button className="button button-spin" disabled={!canPlay} onClick={start}>
            {busy ? "Играем…" : action}
          </button>
        )
      )}
      {playError && <p className="error-text">{playError}</p>}

      {result && (
        <ResultModal
          result={result}
          branding={b}
          minimal={minimal}
          timeZone={me.club.timezone}
          onClose={close}
          onShowPrizes={() => {
            close();
            onShowPrizes();
          }}
        />
      )}
    </div>
  );
}

function ResultModal({
  result,
  branding,
  minimal,
  timeZone,
  onClose,
  onShowPrizes,
}: {
  result: SpinResult;
  branding: Branding;
  minimal: boolean;
  timeZone: string;
  onClose: () => void;
  onShowPrizes: () => void;
}) {
  const { prize, code } = result;
  const level = rarityOf(prize);
  const [showQr, setShowQr] = useState(false);
  if (showQr && code) {
    return <QrModal prize={{ code: code.code, title: prize.title, emoji: prize.emoji }} onClose={() => setShowQr(false)} />;
  }
  return (
    <div className="modal-backdrop" onClick={onClose}>
      {code && (
        <Confetti
          colors={
            level === "legendary"
              ? ["#ff3d5a", "#ffd166", "#ffffff"]
              : minimal
                ? ["#e5e5e7", "#c9a45c", "#8e8e93"] // «Минимализм»: серебристые искры, цветные — только для очень редкого
                : branding.wheel
          }
        />
      )}
      <div className={`modal rarity-${level}`} onClick={(e) => e.stopPropagation()}>
        <div className="modal-icon">
          <Picture
            src={prize.image_url}
            size={72}
            fallback={<Icon name={prize.is_empty ? "retry" : level === "legendary" || level === "rare" ? "trophy" : "gift"} size={44} />}
          />
        </div>
        {code ? (
          <>
            <span className="rarity-tag">{RARITY_LABEL[level]}</span>
            <h2>Вы выиграли!</h2>
            <p className="modal-prize">{prize.title}</p>
            <div className="code">{code.code}</div>
            <p className="muted">
              Действует до {formatDate(code.expires_at, timeZone)}. Промокод также отправлен в чат с ботом.
            </p>
            <button className="button" onClick={() => setShowQr(true)}><Icon name="qr" size={18} /> Показать админу</button>
            <button className="button button-secondary" onClick={onShowPrizes}>Мои призы</button>
          </>
        ) : (
          <>
            <h2>{prize.title}</h2>
            <p className="muted">В этот раз без приза. Возвращайтесь позже!</p>
            <button className="button" onClick={onClose}>Понятно</button>
          </>
        )}
      </div>
    </div>
  );
}

// --- Регистрация прямо в Mini App -------------------------------------------------------

function Registration({ me, onChanged, onShowRules }: { me: Me; onChanged: () => Promise<void>; onShowRules: () => void }) {
  const [busy, setBusy] = useState<"consent" | "phone" | null>(null);
  const [hint, setHint] = useState<string | null>(null);
  const { has_consent: consent, has_phone: phone } = me.guest;
  const loginStep = phone && consent && Boolean(me.guest.login_required) && !me.guest.club_login;

  const accept = async () => {
    setBusy("consent");
    setHint(null);
    try {
      await api.consent();
      haptic.notify("success");
      await onChanged();
    } catch (e) {
      setHint(e instanceof ApiError ? e.message : "Не получилось, попробуйте ещё раз");
    } finally {
      setBusy(null);
    }
  };

  const sharePhone = async () => {
    setBusy("phone");
    setHint(null);
    try {
      if (!(await shareContact())) {
        setHint("Без номера участвовать нельзя: по нему администратор находит ваш приз.");
        return;
      }
      // Контакт уходит боту, бот проверяет и сохраняет номер — ждём, пока это отразится.
      for (let i = 0; i < 14; i++) {
        await sleep(1500);
        const fresh = await api.me();
        if (fresh.guest.has_phone) {
          haptic.notify("success");
          await onChanged();
          return;
        }
      }
      setHint("Номер пока не дошёл. Откройте чат с ботом и нажмите /start.");
    } catch (e) {
      setHint(e instanceof ApiError ? e.message : "Не получилось, попробуйте ещё раз");
    } finally {
      setBusy(null);
    }
  };

  const agreement = (
    <p className="muted">
      {phone ? "Принимая правила" : "Отправляя номер"}, вы соглашаетесь с правилами акции и даёте согласие{" "}
      {wordsOf(me.club.words).dative} «{me.club.name}» и оператору платформы игр, который работает по его поручению,
      на сбор и обработку номера телефона, {me.guest.login_required ? "логина в системе клуба, " : ""}имени и данных
      Telegram, истории игр и призов — для проведения акции и
      выдачи призов, в том числе на передачу через Telegram и Cloudflare, серверы которых могут быть за рубежом.
      Приз выбирается автоматически, случайно. Номер видит только «{me.club.name}» — по нему найдут ваш приз.
      Подробнее — «Ещё» → «Мои данные»; там же можно отозвать согласие и удалить данные.
    </p>
  );

  // Один шаг (решение владельца 2026-12-05): «Поделиться номером» — это и согласие с правилами.
  // Гость, давший номер раньше без согласия, принимает правила отдельной кнопкой.
  const shareAndAccept = async () => {
    if (!consent) {
      setBusy("consent");
      try {
        await api.consent();
      } catch (e) {
        setHint(e instanceof ApiError ? e.message : "Не получилось, попробуйте ещё раз");
        setBusy(null);
        return;
      }
    }
    await sharePhone();
  };

  if (loginStep) {
    return (
      <div className="register">
        <h2>Последний шаг</h2>
        <section className="step">
          <div className="step-head">
            <span className="step-num">2</span>
            <span className="step-title">Логин в клубе</span>
          </div>
          <LoginForm button="Готово" onSaved={onChanged} />
        </section>
      </div>
    );
  }

  return (
    <div className="register">
      <h2>{me.guest.login_required ? "Два шага до игр" : "Один шаг до игр"}</h2>
      <p className="muted">Это бесплатно. Призы забираете по промокоду.</p>

      <section className="step">
        <div className="step-head">
          <span className="step-num">{phone ? <Icon name="check" size={15} /> : "1"}</span>
          <span className="step-title">{phone ? "Правила акции" : "Номер телефона"}</span>
        </div>
        {agreement}
        <div className="step-actions">
          {phone ? (
            <button className="button" disabled={busy !== null} onClick={accept}>
              {busy === "consent" ? "Сохраняем…" : "Принимаю правила"}
            </button>
          ) : canShareContact() ? (
            <button className="button" disabled={busy !== null} onClick={shareAndAccept}>
              {busy !== null ? "Ждём номер…" : <><Icon name="phone" size={18} /> Поделиться номером</>}
            </button>
          ) : (
            <button className="button" onClick={() => tg?.close()}>Отправить номер в чате с ботом</button>
          )}
          <button className="button button-secondary" onClick={onShowRules}>Читать правила</button>
        </div>
      </section>

      {hint && <p className="error-text">{hint}</p>}
    </div>
  );
}

// --- Мои призы и правила -------------------------------------------------------------

function PrizesTab({ me, showQr }: { me: Me; showQr: boolean }) {
  const timeZone = me.club.timezone;
  const [prizes, setPrizes] = useState<Prize[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.prizes().then(setPrizes, (e) => setError(e instanceof ApiError ? e.message : "Ошибка загрузки"));
  }, []);

  if (error) return <Notice icon="alert" title={error} />;
  if (!prizes) return <ListSkeleton />;
  if (prizes.length === 0) {
    return (
      <Notice icon="gift" title="Призов пока нет">
        <p>Играйте — выигранные промокоды появятся здесь.</p>
      </Notice>
    );
  }
  const qr = showQr ? me.visit?.qr : null;
  return (
    <>
      {qr && prizes.some((p) => p.status === "active") && (
        <section className="visit-card">
          <div className="visit-title">Ваш QR</div>
          <p className="visit-text">Покажите его {wordsOf(me.club.words).staff} — выдадут приз и отметят {wordsOf(me.club.words).visit_acc}.</p>
          <QrImage value={qr} size={180} />
        </section>
      )}
      <PrizeList prizes={prizes} timeZone={timeZone} />
    </>
  );
}

/** «Мой QR» (барбершоп в «Минимализме»): QR гостя для визита и призов. Правила — в «Ещё». */
function QrTab({ me }: { me: Me }) {
  const qr = me.visit?.qr;
  return (
    <>
      <h2 className="page-title">Мой QR</h2>
      {qr ? (
        <section className="visit-card">
          <QrImage value={qr} size={220} />
          <div className="visit-title">Покажите {wordsOf(me.club.words).staff}</div>
          <p className="visit-text">После {wordsOf(me.club.words).visit_gen} откроется игра. По этому же QR выдают призы.</p>
        </section>
      ) : (
        <Notice icon="lock" title="QR появится после регистрации" />
      )}
    </>
  );
}

function RulesTab() {
  const [rules, setRules] = useState<{ club: string; rules: string | null; words?: Words } | null>(null);
  useEffect(() => {
    api.rules().then(setRules, () => setRules({ club: "", rules: null }));
  }, []);
  if (!rules) return <ListSkeleton />;
  const w = wordsOf(rules.words);
  return (
    <article className="rules">
      <h2>Правила акции</h2>
      <p className="rules-text">{rules.rules ?? `Правила акции уточняйте у администратора ${w.genitive}.`}</p>
      <p className="muted">Игра бесплатная. Призы — бонусы {w.genitive}, они не обмениваются на деньги.</p>
      <p className="muted">Как обрабатываются ваши данные и как их удалить — «Ещё» → «Мои данные».</p>
    </article>
  );
}

// --- Мелочи ----------------------------------------------------------------------------

function Screen({ children }: { children: React.ReactNode }) {
  return (
    <>
      <div className="bg-layer" aria-hidden="true" />
      <div className="screen">{children}</div>
    </>
  );
}

function Skeleton() {
  return (
    <Screen>
      <div className="header"><div className="sk sk-title" /></div>
      <main className="content" aria-busy="true" aria-label="Загрузка">
        <div className="games">
          {[0, 1, 2].map((i) => <div key={i} className="sk sk-card" />)}
        </div>
      </main>
    </Screen>
  );
}

function ListSkeleton() {
  return (
    <div className="prizes" aria-busy="true" aria-label="Загрузка">
      {[0, 1, 2].map((i) => <div key={i} className="sk sk-card" />)}
    </div>
  );
}

function Notice({ icon, title, children }: { icon: IconName; title: string; children?: React.ReactNode }) {
  return (
    <div className="notice">
      <div className="notice-icon"><Icon name={icon} size={34} /></div>
      <h2>{title}</h2>
      {children}
    </div>
  );
}

function TabButton({ active, onClick, icon, label }: { active: boolean; onClick: () => void; icon: IconName; label: string }) {
  return (
    <button className={`tab ${active ? "tab-active" : ""}`} onClick={onClick}>
      <Icon name={icon} size={21} className="tab-icon" />
      <span>{label}</span>
    </button>
  );
}

/** Текущее время, обновляемое с интервалом (для таймера). */
function useNow(intervalMs: number | null): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (intervalMs === null) return;
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
