/**
 * Demostración ilustrativa de las reglas v1 de Guardian (ADR-0010, ADR-0016, SPRINT-03-PLAN §4),
 * simplificada para el sitio.
 *
 * No es el reducer del sistema (packages/domain): no tiene ventanas de tiempo ni plazos (R-004,
 * R-006 y R-009 no se simulan), ni configuración firmada, ni varios incidentes a la vez. Sirve para
 * que un visitante vea, con sus propios clics, las garantías centrales:
 * - un evento de señal cambia solo la conectividad, nunca la seguridad (INV-02, ADR-0016);
 * - el pánico abre un incidente; la puerta o el corte de energía con el camión desatendido, una alerta;
 * - el conductor no puede cerrar un incidente; solo el operador, en dos pasos;
 * - sin enlace con la nube, el incidente sigue abierto.
 */

export type Security = "NORMAL" | "SUSPICIOUS" | "ALERT" | "INCIDENT" | "RECOVERY";
export type Connectivity = "ONLINE" | "DEGRADED" | "OFFLINE";
export type Power = "MAIN" | "BACKUP";
export type Evidence = "door_unauthenticated" | "power_main_lost";
export type IncidentKind = "unauthorized_entry" | "power_cut" | "panic";

export interface SimState {
  readonly security: Security;
  readonly cellular: boolean;
  readonly gnss: boolean;
  readonly power: Power;
  readonly driverAuthenticated: boolean;
  readonly incident: IncidentKind | null;
  /** Evidencia vigente. Al cerrar el operador, la del incidente queda archivada con él. */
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

/** ALERT e INCIDENT ya tienen un incidente abierto: la evidencia nueva se le suma. */
function isOpen(security: Security): boolean {
  return security === "ALERT" || security === "INCIDENT";
}

/**
 * R-002 y R-005: evidencia con el vehículo desatendido. Por debajo de ALERT (incluido RECOVERY)
 * abre un incidente nuevo de su clase; con un incidente abierto, queda como evidencia de ese.
 */
function unattended(state: SimState, action: SimAction, item: Evidence, kind: IncidentKind, rule: string): StepResult {
  const marked = withEvidence(state, item);
  if (isOpen(marked.security)) {
    return {
      state: marked,
      entry: { action, rule, outcome: `Queda como evidencia del incidente abierto (${marked.security}).` },
    };
  }
  const label = kind === "power_cut" ? "corte de energía" : "entrada no autorizada";
  return {
    state: { ...marked, security: "ALERT", incident: kind },
    entry: { action, rule, outcome: `Seguridad en ALERT. Se abre un incidente de ${label}.` },
  };
}

function signalChange(state: SimState, action: SimAction, patch: Partial<SimState>, lost: boolean): StepResult {
  const next = { ...state, ...patch };
  const conn = connectivity(next);
  return {
    state: next,
    entry: {
      action,
      rule: "Un evento de señal cambia solo la conectividad (INV-02, ADR-0016)",
      outcome: lost
        ? `Conectividad ${conn}. La seguridad sigue en ${next.security}: perder señal no es un robo.`
        : `Conectividad ${conn}. La seguridad no cambia al recuperar la señal.`,
    },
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
          outcome: "Conductor autenticado. El vehículo ya no está desatendido.",
        },
      };

    case "door_opened":
      if (state.driverAuthenticated) {
        return {
          state,
          entry: { action, rule: "R-002: la puerta solo alerta si el vehículo está desatendido", outcome: "Apertura legítima. Sin alerta." },
        };
      }
      return unattended(state, action, "door_unauthenticated", "unauthorized_entry", "R-002: puerta abierta con el vehículo desatendido");

    case "power_main_lost": {
      const onBackup: SimState = { ...state, power: "BACKUP" };
      if (!state.driverAuthenticated) {
        return unattended(onBackup, action, "power_main_lost", "power_cut", "R-005: corte de energía con el vehículo desatendido");
      }
      const marked = withEvidence(onBackup, "power_main_lost");
      if (marked.security === "NORMAL") {
        return {
          state: { ...marked, security: "SUSPICIOUS" },
          entry: {
            action,
            rule: "R-003: primera evidencia independiente",
            outcome: "Energía en BACKUP. Con el conductor presente es una sospecha: SUSPICIOUS.",
          },
        };
      }
      return {
        state: marked,
        entry: {
          action,
          rule: "R-003: evidencia independiente",
          outcome:
            marked.security === "RECOVERY"
              ? "Energía en BACKUP. Queda como evidencia nueva: la recuperación no termina sola mientras esté vigente."
              : `Energía en BACKUP. Queda registrada como evidencia; la seguridad sigue en ${marked.security}.`,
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
          rule: "R-001: el pánico abre un incidente de inmediato",
          outcome: state.cellular
            ? "INCIDENT en modo silencioso. La cabina no muestra nada y el aviso sale por el enlace celular hacia el operador."
            : "INCIDENT en modo silencioso. Sin enlace celular el aviso queda guardado en el camión y sale cuando vuelva la señal.",
        },
      };

    case "driver_requests_close":
      return {
        state,
        entry: {
          action,
          rule: "R-010: el conductor nunca cierra un incidente",
          outcome:
            state.incident === null
              ? "No hay incidente abierto."
              : "Se registra la solicitud de recuperación y se envía al operador. El incidente sigue abierto.",
        },
      };

    case "operator_close": {
      if (state.incident === null || !isOpen(state.security)) {
        return {
          state,
          entry: {
            action,
            rule: "R-007: el cierre solo actúa sobre un incidente abierto",
            outcome:
              state.security === "SUSPICIOUS"
                ? "No hay incidente que cerrar. Una sospecha vuelve a NORMAL sola cuando vence su evidencia (R-006), algo que esta demo no simula."
                : "No hay incidente abierto que cerrar.",
          },
        };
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
        state: { ...state, security: "RECOVERY", evidence: [] },
        entry: {
          action,
          rule: "R-007: cierre por operador con canal remoto firmado",
          outcome: "Seguridad en RECOVERY. La evidencia queda archivada con el incidente. Falta la confirmación del operador.",
        },
      };
    }

    case "operator_confirm": {
      if (state.security !== "RECOVERY") {
        return {
          state,
          entry: { action, rule: "R-008: confirmación de cierre", outcome: "Primero el operador debe cerrar el incidente." },
        };
      }
      if (!state.cellular) {
        return {
          state,
          entry: { action, rule: "R-008: confirmación de cierre", outcome: "La confirmación no llega sin enlace celular." },
        };
      }
      if (state.evidence.length > 0) {
        return {
          state: { ...state, security: "SUSPICIOUS", incident: null },
          entry: {
            action,
            rule: "R-008 y R-003: cierre con evidencia nueva vigente",
            outcome: "El incidente queda cerrado y auditado, pero la evidencia que llegó después del cierre sigue vigente: SUSPICIOUS.",
          },
        };
      }
      return {
        state: { ...state, security: "NORMAL", incident: null },
        entry: {
          action,
          rule: "R-008: segunda acción del operador",
          outcome: "Seguridad en NORMAL. El incidente queda cerrado y auditado.",
        },
      };
    }
  }
}
