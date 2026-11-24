import { useReducer, type CSSProperties } from "react";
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

interface Model {
  readonly state: SimState;
  readonly log: readonly LogEntry[];
}

type Msg = { type: "act"; action: SimAction } | { type: "reset" };

function reducer(model: Model, msg: Msg): Model {
  if (msg.type === "reset") return { state: INITIAL_STATE, log: [] };
  const r = step(model.state, msg.action);
  return { state: r.state, log: [r.entry, ...model.log].slice(0, 8) };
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
}

const GROUPS: readonly { title: string; who: string; controls: readonly Control[] }[] = [
  {
    title: "Señal",
    who: "Lo que pasa en la carretera",
    controls: [
      { action: "cellular_lost", label: "Perder celular" },
      { action: "gnss_lost", label: "Perder GNSS" },
      { action: "cellular_restored", label: "Recuperar celular" },
      { action: "gnss_restored", label: "Recuperar GNSS" },
    ],
  },
  {
    title: "Camión",
    who: "Sensores y conductor",
    controls: [
      { action: "driver_authenticated", label: "Autenticar conductor" },
      { action: "door_opened", label: "Abrir puerta" },
      { action: "power_main_lost", label: "Cortar energía" },
      { action: "power_restored", label: "Restablecer energía" },
      { action: "panic_pressed", label: "Presionar pánico" },
      { action: "driver_requests_close", label: "Conductor intenta cerrar" },
    ],
  },
  {
    title: "Operador",
    who: "Canal remoto firmado",
    controls: [
      { action: "operator_close", label: "Cerrar incidente" },
      { action: "operator_confirm", label: "Confirmar cierre" },
    ],
  },
];

const SCRIPTS: readonly { label: string; actions: readonly SimAction[] }[] = [
  { label: "Solo se pierde la señal", actions: ["cellular_lost", "gnss_lost"] },
  { label: "Pánico bajo coacción", actions: ["driver_authenticated", "panic_pressed", "driver_requests_close"] },
  { label: "Entrada no autorizada", actions: ["door_opened"] },
  { label: "Corte de energía sin conductor", actions: ["cellular_lost", "power_main_lost"] },
];

export default function SimDemo() {
  const [model, dispatch] = useReducer(reducer, { state: INITIAL_STATE, log: [] });
  const { state, log } = model;
  const conn = connectivity(state);

  const runScript = (actions: readonly SimAction[]) => {
    dispatch({ type: "reset" });
    for (const action of actions) dispatch({ type: "act", action });
  };

  return (
    <div className="sim">
      <div className="sim-state">
        <div className="sim-security">
          <span className="sim-k">Seguridad</span>
          <ol className="sim-ladder" aria-label="Estados de seguridad">
            {ORDER.map((s) => (
              <li
                key={s}
                data-active={s === state.security}
                style={{ "--c": SECURITY_COLOR[s] } as CSSProperties}
              >
                {SECURITY_LABEL[s]}
              </li>
            ))}
          </ol>
        </div>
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
            <dd>
              {state.incident === null ? "Ninguno" : INCIDENT_LABEL[state.incident]}
            </dd>
          </div>
        </dl>
        <p className="sim-current" data-testid="security" data-value={state.security}>
          Estado de seguridad: <strong style={{ color: SECURITY_COLOR[state.security] }}>{SECURITY_LABEL[state.security]}</strong>
        </p>
      </div>

      <div className="sim-controls">
        <div className="sim-scripts">
          <span className="sim-k">Casos guiados</span>
          <div className="sim-row">
            {SCRIPTS.map((s) => (
              <button key={s.label} type="button" className="btn" onClick={() => runScript(s.actions)}>
                {s.label}
              </button>
            ))}
            <button type="button" className="btn" onClick={() => dispatch({ type: "reset" })}>
              Reiniciar
            </button>
          </div>
        </div>
        {GROUPS.map((g) => (
          <fieldset key={g.title} className="sim-group">
            <legend>
              {g.title} <span className="muted">{g.who}</span>
            </legend>
            <div className="sim-row">
              {g.controls.map((c) => (
                <button
                  key={c.action}
                  type="button"
                  className="btn sim-btn"
                  data-action={c.action}
                  onClick={() => dispatch({ type: "act", action: c.action })}
                >
                  {c.label}
                </button>
              ))}
            </div>
          </fieldset>
        ))}
      </div>

      <p className="sr-only" aria-live="polite" aria-atomic="true" data-testid="announce">
        {log[0] ? `${SECURITY_LABEL[state.security]}. ${log[0].rule}. ${log[0].outcome}` : ""}
      </p>

      <div className="sim-log">
        <span className="sim-k">Qué decidió Guardian y por qué</span>
        {log.length === 0 ? (
          <p className="muted">Pulse cualquier botón o un caso guiado. Cada decisión muestra la regla que la causó.</p>
        ) : (
          <ol data-testid="log">
            {log.map((e, i) => (
              <li key={`${log.length - i}`}>
                <span className="sim-rule">{e.rule}</span>
                <span>{e.outcome}</span>
              </li>
            ))}
          </ol>
        )}
      </div>

      <style>{`
        .sim { display: grid; gap: 1.5rem; grid-template-columns: minmax(0, 1fr); }
        @media (min-width: 900px) { .sim { grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); } .sim-log { grid-column: 1 / -1; } }
        .sim-state, .sim-controls, .sim-log { background: var(--asphalt-raised); border: 1px solid var(--asphalt-line); border-radius: var(--radius-m); padding: 1.25rem; min-width: 0; }
        .sim-k { display: block; font-stretch: 75%; font-weight: 700; color: var(--fog-dim); margin-bottom: .6rem; }
        .sim-ladder { list-style: none; margin: 0 0 1.25rem; padding: 0; display: grid; gap: .35rem; }
        .sim-ladder li { padding: .5rem .8rem; border-radius: var(--radius-s); border: 1px solid var(--asphalt-line); color: var(--fog-dim); font-stretch: 112%; font-weight: 700; transition: background 200ms var(--ease-out), color 200ms var(--ease-out), border-color 200ms var(--ease-out); }
        .sim-ladder li[data-active="true"] { background: color-mix(in srgb, var(--c) 22%, transparent); border-color: var(--c); color: var(--fog); }
        .sim-dims { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .75rem 1rem; margin: 0; }
        .sim-dims dt { font-size: var(--step--1); color: var(--fog-dim); }
        .sim-dims dd { margin: 0; font-weight: 600; }
        .sim-current { margin-top: 1rem; font-size: var(--step--1); color: var(--fog-dim); }
        .sim-controls { display: grid; gap: 1.1rem; }
        .sim-group { border: 0; margin: 0; padding: 0; min-width: 0; }
        .sim-group legend { padding: 0; margin-bottom: .55rem; font-weight: 700; }
        .sim-group legend .muted { font-weight: 400; margin-left: .35rem; font-size: var(--step--1); }
        .sim-row { display: flex; flex-wrap: wrap; gap: .5rem; }
        .sim-btn { font-weight: 500; }
        .sim-log ol { list-style: none; margin: 0; padding: 0; display: grid; gap: .6rem; }
        .sim-log li { display: grid; gap: .15rem; padding-bottom: .6rem; border-bottom: 1px solid var(--asphalt-line); }
        .sim-log li:first-child .sim-rule { color: var(--marking); }
        .sim-rule { font-stretch: 75%; font-weight: 700; color: var(--fog-dim); }
      `}</style>
    </div>
  );
}
