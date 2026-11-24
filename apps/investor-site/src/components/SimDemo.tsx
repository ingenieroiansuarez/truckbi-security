import { useEffect, useReducer, useRef, useState, type CSSProperties } from "react";
import {
  INITIAL_STATE,
  connectivity,
  step,
  type IncidentKind,
  type LogEntry,
  type Security,
  type SimAction,
  type SimState,
} from "../lib/guardian-sim";
import { usePrefersReducedMotion } from "./webgl";

/**
 * Simulador de reglas. El camión de la izquierda muestra en vivo lo que el visitante cambia (señal, energía,
 * puerta, conductor, pánico) y el halo toma el color del estado de seguridad. Los casos guiados se reproducen paso a
 * paso con una frase por paso; con movimiento reducido se aplican de una vez.
 */

interface Model {
  readonly state: SimState;
  readonly log: readonly LogEntry[];
  /** Última acción aplicada, para animar la pieza del camión que cambió. */
  readonly last: SimAction | null;
  /** Cuenta de acciones, para reiniciar la animación aunque se repita la misma. */
  readonly n: number;
}

type Msg = { type: "act"; action: SimAction } | { type: "reset" };

const EMPTY: Model = { state: INITIAL_STATE, log: [], last: null, n: 0 };

function reducer(model: Model, msg: Msg): Model {
  if (msg.type === "reset") return EMPTY;
  const r = step(model.state, msg.action);
  return { state: r.state, log: [r.entry, ...model.log].slice(0, 8), last: msg.action, n: model.n + 1 };
}

const SECURITY_LABEL: Record<Security, string> = {
  NORMAL: "Normal",
  SUSPICIOUS: "Sospecha",
  ALERT: "Alerta",
  INCIDENT: "Incidente",
  RECOVERY: "Recuperación",
};

const SECURITY_COLOR: Record<Security, string> = {
  NORMAL: "var(--state-normal)",
  SUSPICIOUS: "var(--state-suspicious)",
  ALERT: "var(--state-alert)",
  INCIDENT: "var(--state-incident)",
  RECOVERY: "var(--state-recovery)",
};

const INCIDENT_LABEL: Record<IncidentKind, string> = {
  panic: "Pánico",
  power_cut: "Corte de energía",
  unauthorized_entry: "Entrada no autorizada",
};

const ORDER: readonly Security[] = ["NORMAL", "SUSPICIOUS", "ALERT", "INCIDENT", "RECOVERY"];

interface Control {
  readonly action: SimAction;
  readonly label: string;
  readonly icon: IconName;
}

const GROUPS: readonly { title: string; who: string; controls: readonly Control[] }[] = [
  {
    title: "Señal",
    who: "Lo que pasa en la carretera",
    controls: [
      { action: "cellular_lost", label: "Perder celular", icon: "cell-off" },
      { action: "gnss_lost", label: "Perder GNSS", icon: "sat-off" },
      { action: "cellular_restored", label: "Recuperar celular", icon: "cell" },
      { action: "gnss_restored", label: "Recuperar GNSS", icon: "sat" },
    ],
  },
  {
    title: "Camión",
    who: "Sensores y conductor",
    controls: [
      { action: "driver_authenticated", label: "Autenticar conductor", icon: "badge" },
      { action: "door_opened", label: "Abrir puerta", icon: "door" },
      { action: "power_main_lost", label: "Cortar energía", icon: "plug-off" },
      { action: "power_restored", label: "Restablecer energía", icon: "plug" },
      { action: "panic_pressed", label: "Presionar pánico", icon: "panic" },
      { action: "driver_requests_close", label: "Conductor intenta cerrar", icon: "lock" },
    ],
  },
  {
    title: "Operador",
    who: "Canal remoto firmado",
    controls: [
      { action: "operator_close", label: "Cerrar incidente", icon: "sign" },
      { action: "operator_confirm", label: "Confirmar cierre", icon: "check" },
    ],
  },
];

interface Story {
  readonly label: string;
  readonly lesson: string;
  readonly steps: readonly { action: SimAction; say: string }[];
}

const STORIES: readonly Story[] = [
  {
    label: "Solo se pierde la señal",
    lesson: "Una zona sin cobertura no es un robo: Guardian lo anota como conectividad degradada y sigue en Normal.",
    steps: [
      { action: "cellular_lost", say: "El camión entra a una zona sin cobertura celular." },
      { action: "gnss_lost", say: "También se pierde el GNSS, por ejemplo en un túnel." },
    ],
  },
  {
    label: "Pánico bajo coacción",
    lesson: "El conductor puede ser obligado a cancelar. Por eso nada que haga el conductor cierra el incidente.",
    steps: [
      { action: "driver_authenticated", say: "El conductor se identifica con su tarjeta NFC y su PIN." },
      { action: "panic_pressed", say: "Presiona el botón de pánico discreto." },
      { action: "driver_requests_close", say: "Un agresor lo obliga a intentar cerrar la alerta." },
    ],
  },
  {
    label: "Entrada no autorizada",
    lesson: "Con el camión desatendido, abrir una puerta es evidencia. Con el conductor identificado, no alerta.",
    steps: [{ action: "door_opened", say: "Alguien abre una puerta sin que haya un conductor identificado." }],
  },
  {
    label: "Corte de energía sin conductor",
    lesson: "Con el vehículo desatendido, un corte de energía basta para escalar a alerta (R-005). La pérdida de señal no suma.",
    steps: [
      { action: "cellular_lost", say: "Se pierde la señal celular: no cuenta como evidencia." },
      { action: "power_main_lost", say: "Cortan la energía principal y el equipo pasa a su batería de respaldo." },
    ],
  },
];

const STEP_MS = 1500;

export default function SimDemo() {
  const [model, dispatch] = useReducer(reducer, EMPTY);
  const { state, log, last, n } = model;
  const conn = connectivity(state);
  const reduced = usePrefersReducedMotion();
  const [story, setStory] = useState<{ index: number; at: number } | null>(null);
  const timer = useRef<number | null>(null);

  const stop = () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  };
  useEffect(() => stop, []);

  const play = (index: number) => {
    stop();
    dispatch({ type: "reset" });
    const s = STORIES[index];
    if (!s) return;
    if (reduced) {
      for (const st of s.steps) dispatch({ type: "act", action: st.action });
      setStory({ index, at: s.steps.length });
      return;
    }
    setStory({ index, at: 0 });
    const next = (at: number) => {
      const st = s.steps[at];
      if (!st) {
        setStory({ index, at: s.steps.length });
        return;
      }
      dispatch({ type: "act", action: st.action });
      setStory({ index, at: at + 1 });
      timer.current = window.setTimeout(() => next(at + 1), STEP_MS);
    };
    timer.current = window.setTimeout(() => next(0), 350);
  };

  const act = (action: SimAction) => {
    stop();
    setStory(null);
    dispatch({ type: "act", action });
  };

  const reset = () => {
    stop();
    setStory(null);
    dispatch({ type: "reset" });
  };

  const current = story ? STORIES[story.index] : undefined;
  const caption = current
    ? story && story.at > 0
      ? (current.steps[story.at - 1]?.say ?? "")
      : "Preparando el caso…"
    : log[0]
      ? log[0].outcome
      : "Toque un caso guiado o cualquier botón. El camión y el halo muestran qué cambió.";
  const done = current !== undefined && story !== null && story.at >= current.steps.length;

  return (
    <div className="sim" style={{ "--sc": SECURITY_COLOR[state.security] } as CSSProperties}>
      <div className="sim-stage">
        <ol className="sim-ladder" aria-label="Estados de seguridad">
          {ORDER.map((s) => (
            <li key={s} data-active={s === state.security} style={{ "--c": SECURITY_COLOR[s] } as CSSProperties}>
              {SECURITY_LABEL[s]}
            </li>
          ))}
        </ol>
        <TruckPanel state={state} last={last} n={n} />
        <p className="sim-caption" data-done={done}>
          {current && <span className="sim-story">{current.label}{story && story.at > 0 ? `, paso ${Math.min(story.at, current.steps.length)} de ${current.steps.length}` : ""}</span>}
          <span key={`${n}-${story?.at ?? -1}`} className="sim-say">{caption}</span>
          {done && current && <span className="sim-lesson">{current.lesson}</span>}
        </p>
        <dl className="sim-dims">
          <div>
            <dt>Conectividad</dt>
            <dd data-testid="conn" data-value={conn}>
              {conn === "ONLINE" ? "En línea" : conn === "DEGRADED" ? "Degradada" : "Sin señal"}
            </dd>
          </div>
          <div>
            <dt>Energía</dt>
            <dd>{state.power === "MAIN" ? "Principal" : "Respaldo"}</dd>
          </div>
          <div>
            <dt>Conductor</dt>
            <dd>{state.driverAuthenticated ? "Autenticado" : "Sin autenticar"}</dd>
          </div>
          <div>
            <dt>Incidente</dt>
            <dd>{state.incident === null ? "Ninguno" : INCIDENT_LABEL[state.incident]}</dd>
          </div>
        </dl>
        <p className="sim-current" data-testid="security" data-value={state.security}>
          Estado de seguridad: <strong>{SECURITY_LABEL[state.security]}</strong>
        </p>
      </div>

      <div className="sim-controls">
        <div className="sim-scripts">
          <span className="sim-k">1. Vea un caso completo</span>
          <div className="sim-stories">
            {STORIES.map((s, i) => (
              <button key={s.label} type="button" className="sim-storybtn" aria-pressed={story?.index === i} onClick={() => play(i)}>
                <Icon name="play" />
                {s.label}
              </button>
            ))}
          </div>
        </div>
        <span className="sim-k">2. O provoque usted cada evento</span>
        {GROUPS.map((g) => (
          <fieldset key={g.title} className="sim-group">
            <legend>
              {g.title} <span className="muted">{g.who}</span>
            </legend>
            <div className="sim-row">
              {g.controls.map((c) => (
                <button key={c.action} type="button" className="sim-btn" data-action={c.action} onClick={() => act(c.action)}>
                  <Icon name={c.icon} />
                  {c.label}
                </button>
              ))}
            </div>
          </fieldset>
        ))}
        <button type="button" className="btn sim-reset" onClick={reset}>
          Reiniciar
        </button>
      </div>

      <p className="sr-only" aria-live="polite" aria-atomic="true" data-testid="announce">
        {log[0] ? `${SECURITY_LABEL[state.security]}. ${log[0].rule}. ${log[0].outcome}` : ""}
      </p>

      <div className="sim-log">
        <span className="sim-k">Qué decidió Guardian y por qué</span>
        {log.length === 0 ? (
          <p className="muted">Cada decisión aparece aquí con la regla que la causó.</p>
        ) : (
          <ol data-testid="log">
            {log.map((e, i) => (
              <li key={`${n - i}`}>
                <span className="sim-rule">{e.rule}</span>
                <span>{e.outcome}</span>
              </li>
            ))}
          </ol>
        )}
      </div>

      <style>{`
        .sim { display: grid; gap: 1.25rem; grid-template-columns: minmax(0, 1fr); }
        @media (min-width: 960px) { .sim { grid-template-columns: minmax(0, 7fr) minmax(0, 5fr); } .sim-log { grid-column: 1 / -1; } }
        .sim-stage, .sim-controls, .sim-log { background: var(--asphalt-raised); border: 1px solid var(--asphalt-line); border-radius: var(--radius-m); padding: 1.1rem; min-width: 0; }
        .sim-stage { display: grid; gap: .9rem; align-content: start; box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--sc) 30%, transparent); transition: box-shadow 400ms var(--ease-out); }
        .sim-k { display: block; font-weight: 700; color: var(--fog); margin-bottom: .55rem; }
        .sim-ladder { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: .3rem; }
        .sim-ladder li { text-align: center; padding: .45rem .2rem; border-radius: var(--radius-s); border: 1px solid var(--asphalt-line); color: var(--fog-dim); font-size: var(--step--1); font-weight: 700; transition: background-color 300ms var(--ease-out), color 300ms var(--ease-out), border-color 300ms var(--ease-out), transform 300ms var(--ease-out); }
        .sim-ladder li[data-active="true"] { background: color-mix(in srgb, var(--c) 26%, transparent); border-color: var(--c); color: var(--fog); transform: translateY(-2px); }
        .sim-caption { margin: 0; min-height: 4.2rem; display: grid; gap: .2rem; align-content: start; }
        .sim-story { font-size: var(--step--1); color: var(--marking); font-weight: 700; }
        .sim-say { font-size: var(--step-1); font-weight: 600; line-height: 1.35; animation: sim-say 380ms var(--ease-out) both; }
        @keyframes sim-say { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
        .sim-lesson { margin-top: .35rem; padding: .55rem .75rem; border-left: 3px solid var(--secure); background: var(--tint-2); color: var(--fog); font-size: var(--step--1); }
        .sim-dims { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .6rem 1rem; margin: 0; }
        @media (max-width: 560px) { .sim-dims { grid-template-columns: repeat(2, minmax(0, 1fr)); } .sim-ladder li { font-size: .68rem; } }
        .sim-dims dt { font-size: var(--step--1); color: var(--fog-dim); }
        .sim-dims dd { margin: 0; font-weight: 600; }
        .sim-current { margin: 0; font-size: var(--step--1); color: var(--fog-dim); }
        .sim-current strong { color: var(--sc); }
        .sim-controls { display: grid; gap: 1rem; align-content: start; }
        .sim-stories { display: grid; gap: .45rem; }
        .sim-storybtn { display: flex; align-items: center; gap: .65rem; width: 100%; min-height: 48px; padding: .6rem .9rem; border-radius: var(--radius-m); border: 1px solid var(--asphalt-line); background: var(--asphalt-high); color: var(--fog); font: inherit; font-weight: 650; text-align: left; cursor: pointer; transition: border-color var(--dur-short) var(--ease-out), background-color var(--dur-short) var(--ease-out); }
        .sim-storybtn:hover { border-color: var(--marking); }
        .sim-storybtn[aria-pressed="true"] { border-color: var(--marking); background: color-mix(in srgb, var(--marking) 16%, var(--asphalt-high)); }
        .sim-storybtn svg { color: var(--marking); flex: none; }
        .sim-group { border: 0; margin: 0; padding: 0; min-width: 0; }
        .sim-group legend { padding: 0; margin-bottom: .45rem; font-weight: 700; font-size: var(--step--1); color: var(--fog-dim); }
        .sim-group legend .muted { font-weight: 400; margin-left: .35rem; }
        .sim-row { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .4rem; }
        .sim-btn { display: flex; align-items: center; gap: .5rem; min-height: 44px; padding: .45rem .65rem; border-radius: var(--radius-s); border: 1px solid var(--asphalt-line); background: var(--asphalt); color: var(--fog); font: inherit; font-size: var(--step--1); font-weight: 600; text-align: left; cursor: pointer; transition: border-color var(--dur-short) var(--ease-out), transform var(--dur-short) var(--ease-out); }
        .sim-btn:hover { border-color: var(--marking); }
        .sim-btn:active { transform: scale(.97); }
        .sim-btn svg { flex: none; color: var(--marking); }
        .sim-btn[data-action="panic_pressed"] svg { color: var(--state-incident); }
        .sim-reset { justify-self: start; }
        .sim-log ol { list-style: none; margin: 0; padding: 0; display: grid; gap: .5rem; }
        .sim-log li { display: grid; gap: .15rem; padding: .55rem .7rem; border-radius: var(--radius-s); background: var(--asphalt); border-left: 3px solid var(--asphalt-line); }
        .sim-log li:first-child { border-left-color: var(--sc); animation: sim-say 380ms var(--ease-out) both; }
        .sim-log li:first-child .sim-rule { color: var(--marking); }
        .sim-rule { font-stretch: 75%; font-weight: 700; color: var(--fog-dim); }
        @media (prefers-reduced-motion: reduce) { .sim-say, .sim-log li:first-child { animation: none; } }
      `}</style>
    </div>
  );
}

type IconName = "cell" | "cell-off" | "sat" | "sat-off" | "badge" | "door" | "plug" | "plug-off" | "panic" | "lock" | "sign" | "check" | "play";

function Icon({ name }: { name: IconName }) {
  const common = { width: 18, height: 18, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
  const off = name.endsWith("-off") ? <path d="M3 3l18 18" /> : null;
  switch (name) {
    case "cell":
    case "cell-off":
      return <svg {...common}><path d="M4 20v-3M9 20v-7M14 20V9M19 20V4" />{off}</svg>;
    case "sat":
    case "sat-off":
      return <svg {...common}><path d="M13 7l4 4M5 13l6 6M8 10l6 6-3 3-6-6zM15 3l6 6-3 3-6-6z" />{off}</svg>;
    case "badge":
      return <svg {...common}><rect x="4" y="3" width="16" height="18" rx="2" /><circle cx="12" cy="10" r="3" /><path d="M8 17h8" /></svg>;
    case "door":
      return <svg {...common}><path d="M5 21V3h10v18M15 5l4 1v14l-4 1M11 12h.01" /></svg>;
    case "plug":
    case "plug-off":
      return <svg {...common}><path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4" />{off}</svg>;
    case "panic":
      return <svg {...common}><circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="4" fill="currentColor" /></svg>;
    case "lock":
      return <svg {...common}><rect x="5" y="11" width="14" height="10" rx="2" /><path d="M8 11V7a4 4 0 0 1 8 0v4" /></svg>;
    case "sign":
      return <svg {...common}><path d="M4 20h16M6 16l9-9 3 3-9 9H6z" /></svg>;
    case "check":
      return <svg {...common}><path d="M5 12l5 5 9-10" /></svg>;
    case "play":
      return <svg {...common} width={22} height={22}><circle cx="12" cy="12" r="10" /><path d="M10 8l6 4-6 4z" fill="currentColor" /></svg>;
  }
}

/** Camión de perfil con sus indicadores. Todo lo que dice ya está en texto en el panel: el dibujo es decorativo. */
function TruckPanel({ state, last, n }: { state: SimState; last: SimAction | null; n: number }) {
  const alarm = state.security === "ALERT" || state.security === "INCIDENT";
  const flash = (a: SimAction) => (last === a ? "sim-flash" : undefined);
  return (
    <svg className="sim-truck" viewBox="0 0 640 260" aria-hidden="true" data-alarm={alarm}>
      <defs>
        <radialGradient id="sim-halo" cx="50%" cy="60%" r="55%">
          <stop offset="0%" stopColor="currentColor" stopOpacity=".38" />
          <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
        </radialGradient>
      </defs>
      <g className="sim-halo-g" style={{ color: "var(--sc)" }}>
        <ellipse cx="320" cy="170" rx="300" ry="95" fill="url(#sim-halo)" />
        <ellipse className="sim-ring" cx="320" cy="222" rx="250" ry="18" fill="none" stroke="currentColor" strokeWidth="2" />
      </g>
      {/* Remolque y cabina. */}
      <rect x="40" y="70" width="330" height="120" rx="6" fill="var(--asphalt-high)" stroke="var(--asphalt-line)" strokeWidth="2" />
      <path d="M380 190V92q0-10 10-10h70l40 56v52z" fill="var(--asphalt-high)" stroke="var(--fog-dim)" strokeWidth="2" />
      <path d="M398 98h58l28 38h-86z" fill="var(--asphalt)" stroke="var(--fog-dim)" strokeWidth="1.5" />
      <rect x="500" y="140" width="80" height="50" rx="6" fill="var(--asphalt-high)" stroke="var(--fog-dim)" strokeWidth="2" />
      <rect x="370" y="188" width="220" height="8" rx="3" fill="var(--asphalt-line)" />
      {[100, 165, 410, 470, 545].map((cx) => (
        <g key={cx}>
          <circle cx={cx} cy="205" r="22" fill="var(--asphalt)" stroke="var(--fog-dim)" strokeWidth="2" />
          <circle cx={cx} cy="205" r="8" fill="var(--asphalt-line)" />
        </g>
      ))}
      {/* Puerta de la cabina: se entreabre al abrirla. */}
      <g key={`door-${n}`} className={flash("door_opened")}>
        <rect x="398" y="140" width="56" height="44" rx="3" fill="none" stroke={last === "door_opened" ? "var(--state-suspicious)" : "var(--fog-dim)"} strokeWidth="2" className={last === "door_opened" ? "sim-door" : undefined} />
      </g>
      {/* Gabinete Guardian en la cabina. */}
      <rect x="462" y="150" width="26" height="20" rx="3" fill="var(--asphalt)" stroke="var(--sc)" strokeWidth="2" />
      <circle cx="475" cy="160" r="3" fill="var(--sc)" className="sim-led" />
      {/* Conductor: insignia cuando está identificado. */}
      <g transform="translate(420 104)">
        <circle cx="10" cy="10" r="9" fill="none" stroke={state.driverAuthenticated ? "var(--secure)" : "var(--fog-dim)"} strokeWidth="2" strokeDasharray={state.driverAuthenticated ? undefined : "3 3"} />
        {state.driverAuthenticated && <path d="M5 10l4 4 6-7" stroke="var(--secure)" strokeWidth="2.4" fill="none" />}
      </g>
      {/* Pánico: pulso rojo. */}
      {state.incident === "panic" && (
        <g>
          <circle cx="440" cy="128" r="7" fill="var(--state-incident)" />
          <circle key={`p-${n}`} cx="440" cy="128" r="7" fill="none" stroke="var(--state-incident)" strokeWidth="2" className="sim-pulse" />
        </g>
      )}
      {/* Señal celular: barras sobre la cabina. */}
      <g transform="translate(560 40)" className={flash(state.cellular ? "cellular_restored" : "cellular_lost")}>
        {[0, 1, 2, 3].map((i) => (
          <rect key={i} x={i * 9} y={24 - i * 7} width="6" height={8 + i * 7} rx="1.5" fill={state.cellular ? "var(--secure)" : "var(--asphalt-line)"} />
        ))}
        {!state.cellular && <path d="M-2 -2l38 38" stroke="var(--state-suspicious)" strokeWidth="2.5" />}
      </g>
      {/* GNSS: satélite. */}
      <g transform="translate(500 22)" className={flash(state.gnss ? "gnss_restored" : "gnss_lost")}>
        <path d="M8 14l8 8M2 20l8 8M6 18l8-8 8 8-8 8z" stroke={state.gnss ? "var(--secure)" : "var(--asphalt-line)"} strokeWidth="2.4" fill="none" />
        {!state.gnss && <path d="M-2 4l34 34" stroke="var(--state-suspicious)" strokeWidth="2.5" />}
      </g>
      {/* Energía: batería en el remolque. */}
      <g transform="translate(60 88)" className={flash(state.power === "MAIN" ? "power_restored" : "power_main_lost")}>
        <rect width="46" height="22" rx="4" fill="none" stroke={state.power === "MAIN" ? "var(--secure)" : "var(--state-suspicious)"} strokeWidth="2" />
        <rect x="46" y="7" width="4" height="8" rx="1" fill={state.power === "MAIN" ? "var(--secure)" : "var(--state-suspicious)"} />
        <rect x="4" y="4" width={state.power === "MAIN" ? 38 : 14} height="14" rx="2" fill={state.power === "MAIN" ? "var(--secure)" : "var(--state-suspicious)"} className="sim-charge" />
        <text x="58" y="16" className="sim-svg-t">{state.power === "MAIN" ? "Energía del camión" : "Batería de respaldo"}</text>
      </g>
      {/* Operador: una línea hacia la nube cuando hay señal. */}
      <g transform="translate(60 22)">
        <rect width="150" height="32" rx="8" fill="var(--asphalt)" stroke={state.cellular ? "var(--marking)" : "var(--asphalt-line)"} strokeDasharray={state.cellular ? undefined : "4 4"} />
        <text x="12" y="21" className="sim-svg-t">{state.cellular ? "Operador en línea" : "Operador sin enlace"}</text>
      </g>
      <style>{`
        .sim-truck { width: 100%; height: auto; display: block; }
        .sim-svg-t { fill: var(--fog); font: 600 13px var(--font); }
        .sim-halo-g { transition: color 500ms var(--ease-out); }
        @media (prefers-reduced-motion: no-preference) {
          .sim-truck[data-alarm="true"] .sim-ring { animation: sim-ring 1.4s var(--ease-out) infinite; transform-origin: 320px 222px; }
          @keyframes sim-ring { from { transform: scale(.9); opacity: 1; } to { transform: scale(1.08); opacity: .15; } }
          .sim-pulse { animation: sim-pulse 1.2s var(--ease-out) infinite; transform-box: fill-box; transform-origin: center; }
          @keyframes sim-pulse { from { transform: scale(1); opacity: 1; } to { transform: scale(3.2); opacity: 0; } }
          .sim-flash { animation: sim-flash 700ms var(--ease-out); transform-box: fill-box; transform-origin: center; }
          @keyframes sim-flash { 0% { transform: scale(1.25); } 100% { transform: scale(1); } }
          .sim-door { animation: sim-door 900ms var(--ease-out) both; transform-box: fill-box; transform-origin: left center; }
          @keyframes sim-door { 0% { transform: none; } 40% { transform: perspective(200px) rotateY(-50deg); } 100% { transform: perspective(200px) rotateY(-28deg); } }
          .sim-led { animation: sim-led 1.6s steps(2) infinite; }
          @keyframes sim-led { 50% { opacity: .25; } }
          .sim-charge { transition: width 500ms var(--ease-out); }
          html[data-motion-paused] .sim-ring, html[data-motion-paused] .sim-pulse, html[data-motion-paused] .sim-led { animation-play-state: paused; }
        }
      `}</style>
    </svg>
  );
}
