/**
 * Demostración ilustrativa de las reglas v1 de Guardian (ADR-0010), simplificada para el sitio.
 *
 * No es el reducer del sistema (packages/domain): no tiene ventanas de tiempo, configuración firmada
 * ni las demás reglas. Sirve para que un visitante vea, con sus propios clics, las garantías centrales:
 * la pérdida de señal sola nunca alerta, el pánico abre un incidente, el conductor no puede cerrarlo
 * y, sin enlace con la nube, el incidente sigue abierto.
 */

export type Security = "NORMAL" | "SUSPICIOUS" | "ALERT" | "INCIDENT" | "RECOVERY";
export type Connectivity = "ONLINE" | "DEGRADED" | "OFFLINE";
export type Power = "MAIN" | "BACKUP";
export type Evidence = "door_unauthenticated" | "power_main_lost";
export type IncidentKind = "unauthorized_entry" | "panic";

export interface SimState {
  readonly security: Security;
  readonly cellular: boolean;
  readonly gnss: boolean;
  readonly power: Power;
  readonly driverAuthenticated: boolean;
  readonly incident: IncidentKind | null;
  readonly evidence: readonly Evidence[];
}

export type SimAction =
  | "cellular_lost"
  | "cellular_restored"
  | "gnss_lost"
  | "gnss_restored"
  | "driver_authenticated"
  | "door_opened"
  | "power_main_lost"
  | "power_restored"
  | "panic_pressed"
  | "driver_requests_close"
  | "operator_close"
  | "operator_confirm";

export interface LogEntry {
  readonly action: SimAction;
  readonly rule: string;
  readonly outcome: string;
}

export interface StepResult {
  readonly state: SimState;
  readonly entry: LogEntry;
}

export const INITIAL_STATE: SimState = {
  security: "NORMAL",
  cellular: true,
  gnss: true,
  power: "MAIN",
  driverAuthenticated: false,
  incident: null,
  evidence: [],
};

export function connectivity(state: Pick<SimState, "cellular" | "gnss">): Connectivity {
  if (state.cellular && state.gnss) return "ONLINE";
  if (!state.cellular && !state.gnss) return "OFFLINE";
  return "DEGRADED";
}

function withEvidence(state: SimState, item: Evidence): SimState {
  return state.evidence.includes(item) ? state : { ...state, evidence: [...state.evidence, item] };
}

/**
 * Regla 2 de ADR-0010: con la señal degradada, la seguridad solo sube si hay evidencia
 * independiente. Una evidencia lleva a SUSPICIOUS; dos, a ALERT. Nunca a INCIDENT, y nunca baja.
 */
export function escalate(state: SimState): SimState {
  if (connectivity(state) === "ONLINE") return state;
  if (state.security !== "NORMAL" && state.security !== "SUSPICIOUS") return state;
  const count = state.evidence.length;
  if (count >= 2) return { ...state, security: "ALERT" };
  if (count === 1) return { ...state, security: "SUSPICIOUS" };
  return state;
}

function signalChange(state: SimState, action: SimAction, patch: Partial<SimState>, lost: boolean): StepResult {
  const next = escalate({ ...state, ...patch });
  const conn = connectivity(next);
  let outcome: string;
  if (next.security !== state.security) {
    outcome = `Conectividad ${conn}. Con evidencia independiente ya registrada, la seguridad pasa a ${next.security}.`;
  } else if (lost) {
    outcome = `Conectividad ${conn}. La seguridad sigue en ${next.security}: perder señal no es un robo.`;
  } else {
    outcome = `Conectividad ${conn}. La seguridad no cambia al recuperar la señal.`;
  }
  return {
    state: next,
    entry: { action, rule: "Pérdida de señal solo cambia la conectividad (INV-02)", outcome },
  };
}

export function step(state: SimState, action: SimAction): StepResult {
  switch (action) {
    case "cellular_lost":
      return signalChange(state, action, { cellular: false }, true);
    case "gnss_lost":
      return signalChange(state, action, { gnss: false }, true);
    case "cellular_restored":
      return signalChange(state, action, { cellular: true }, false);
    case "gnss_restored":
      return signalChange(state, action, { gnss: true }, false);

    case "driver_authenticated":
      return {
        state: { ...state, driverAuthenticated: true },
        entry: {
          action,
          rule: "Identidad del conductor con NFC + PIN (reto-respuesta)",
          outcome: "Conductor autenticado. Abrir la puerta ya no genera alerta.",
        },
      };

    case "door_opened": {
      if (state.driverAuthenticated) {
        return {
          state,
          entry: { action, rule: "Regla 3: puerta con conductor autenticado", outcome: "Apertura legítima. Sin alerta." },
        };
      }
      const marked = withEvidence(state, "door_unauthenticated");
      const alreadyHigh = marked.security === "INCIDENT" || marked.security === "ALERT";
      const raised: SimState = alreadyHigh
        ? marked
        : { ...marked, security: "ALERT", incident: marked.incident ?? "unauthorized_entry" };
      return {
        state: raised,
        entry: {
          action,
          rule: "Regla 3: puerta abierta sin conductor, vehículo estacionado",
          outcome: alreadyHigh
            ? `Queda como evidencia del estado actual (${raised.security}).`
            : "Seguridad en ALERT. Se abre un incidente de entrada no autorizada.",
        },
      };
    }

    case "power_main_lost": {
      const marked = escalate(withEvidence({ ...state, power: "BACKUP" }, "power_main_lost"));
      return {
        state: marked,
        entry: {
          action,
          rule: "Corte de energía principal: entra la batería de respaldo",
          outcome:
            marked.security === state.security
              ? `Energía en BACKUP. Queda registrado como evidencia; la seguridad sigue en ${marked.security}.`
              : `Energía en BACKUP. Junto con la pérdida de señal, la seguridad pasa a ${marked.security}.`,
        },
      };
    }

    case "power_restored":
      return {
        state: { ...state, power: "MAIN" },
        entry: {
          action,
          rule: "Energía principal restablecida",
          outcome: "Energía en MAIN. La evidencia ya registrada se conserva.",
        },
      };

    case "panic_pressed":
      return {
        state: { ...state, security: "INCIDENT", incident: "panic" },
        entry: {
          action,
          rule: "Regla 1: el pánico abre un incidente de inmediato",
          outcome: "INCIDENT en modo silencioso. La cabina no muestra nada; el operador recibe el aviso.",
        },
      };

    case "driver_requests_close":
      return {
        state,
        entry: {
          action,
          rule: "Regla 5: el conductor nunca cierra un incidente",
          outcome:
            state.incident === null
              ? "No hay incidente abierto."
              : "Se registra la solicitud de recuperación y se envía al operador. El incidente sigue abierto.",
        },
      };

    case "operator_close": {
      if (state.security === "NORMAL" || state.security === "RECOVERY") {
        return { state, entry: { action, rule: "Cierre por operador", outcome: "No hay nada que cerrar." } };
      }
      if (!state.cellular) {
        return {
          state,
          entry: {
            action,
            rule: "Sin nube, el incidente sigue abierto (lado seguro)",
            outcome: "La orden firmada del operador no llega sin enlace celular. Nada cambia en el camión.",
          },
        };
      }
      return {
        state: { ...state, security: "RECOVERY" },
        entry: {
          action,
          rule: "Regla 5: cierre por operador con canal remoto firmado",
          outcome: "Seguridad en RECOVERY. Falta la confirmación del operador para volver a NORMAL.",
        },
      };
    }

    case "operator_confirm": {
      if (state.security !== "RECOVERY") {
        return {
          state,
          entry: { action, rule: "Confirmación de cierre", outcome: "Primero el operador debe cerrar el incidente." },
        };
      }
      if (!state.cellular) {
        return {
          state,
          entry: { action, rule: "Confirmación de cierre", outcome: "La confirmación no llega sin enlace celular." },
        };
      }
      return {
        state: { ...state, security: "NORMAL", incident: null, evidence: [] },
        entry: {
          action,
          rule: "Regla 5: segunda acción del operador",
          outcome: "Seguridad en NORMAL. El incidente queda cerrado y auditado.",
        },
      };
    }
  }
}
