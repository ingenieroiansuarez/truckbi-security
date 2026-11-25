import { describe, expect, it } from "vitest";
import { INITIAL_STATE, connectivity, step, type SimAction, type SimState } from "../../src/lib/guardian-sim";

function run(actions: readonly SimAction[], from: SimState = INITIAL_STATE): SimState {
  return actions.reduce((s, a) => step(s, a).state, from);
}

const ALL_ACTIONS: readonly SimAction[] = [
  "cellular_lost",
  "cellular_restored",
  "gnss_lost",
  "gnss_restored",
  "driver_authenticated",
  "door_opened",
  "power_main_lost",
  "power_restored",
  "panic_pressed",
  "driver_requests_close",
  "operator_close",
  "operator_confirm",
];

const SIGNAL: readonly SimAction[] = ["cellular_lost", "cellular_restored", "gnss_lost", "gnss_restored"];

/** Visita todos los estados alcanzables desde INITIAL_STATE en hasta `depth` pasos. */
function reachable(depth: number): SimState[] {
  const seen = new Map<string, SimState>([[JSON.stringify(INITIAL_STATE), INITIAL_STATE]]);
  let frontier: SimState[] = [INITIAL_STATE];
  for (let d = 0; d < depth; d++) {
    const next: SimState[] = [];
    for (const s of frontier) {
      for (const a of ALL_ACTIONS) {
        const t = step(s, a).state;
        const k = JSON.stringify(t);
        if (!seen.has(k)) {
          seen.set(k, t);
          next.push(t);
        }
      }
    }
    frontier = next;
  }
  return [...seen.values()];
}

const REACHABLE = reachable(5);

describe("estado inicial", () => {
  it("parte en línea, con energía principal, sin conductor ni incidente", () => {
    expect(INITIAL_STATE).toEqual({
      security: "NORMAL",
      cellular: true,
      gnss: true,
      power: "MAIN",
      driverAuthenticated: false,
      incident: null,
      evidence: [],
    });
  });

  it("recuperar cada enlace restablece solo ese enlace", () => {
    const off = run(["cellular_lost", "gnss_lost"]);
    expect(step(off, "cellular_restored").state).toEqual({ ...off, cellular: true });
    expect(step(off, "gnss_restored").state).toEqual({ ...off, gnss: true });
  });
});

describe("connectivity", () => {
  it("deriva ONLINE, DEGRADED y OFFLINE de los dos enlaces", () => {
    expect(connectivity({ cellular: true, gnss: true })).toBe("ONLINE");
    expect(connectivity({ cellular: false, gnss: true })).toBe("DEGRADED");
    expect(connectivity({ cellular: true, gnss: false })).toBe("DEGRADED");
    expect(connectivity({ cellular: false, gnss: false })).toBe("OFFLINE");
  });
});

describe("INV-02 y ADR-0016: un evento de señal cambia solo la conectividad", () => {
  it("la búsqueda alcanza estados en todos los niveles de seguridad", () => {
    const levels = new Set(REACHABLE.map((s) => s.security));
    expect([...levels].sort()).toEqual(["ALERT", "INCIDENT", "NORMAL", "RECOVERY", "SUSPICIOUS"]);
  });

  it("desde cualquier estado alcanzable (5 pasos), una acción de señal no cambia nada más que los enlaces", () => {
    for (const s of REACHABLE) {
      for (const a of SIGNAL) {
        const t = step(s, a).state;
        expect({ ...t, cellular: s.cellular, gnss: s.gnss }).toEqual(s);
      }
    }
  });

  it("la evidencia previa no se amplifica al caer la señal", () => {
    const authed = run(["driver_authenticated", "power_main_lost"]);
    expect(authed.security).toBe("SUSPICIOUS");
    expect(run(["gnss_lost", "cellular_lost"], authed).security).toBe("SUSPICIOUS");
  });

  it("explica que perder señal no es un robo, y que recuperarla no cambia la seguridad", () => {
    const lost = step(INITIAL_STATE, "cellular_lost").entry;
    expect(lost.outcome).toContain("no es un robo");
    expect(lost.rule).toContain("INV-02");
    expect(step(INITIAL_STATE, "gnss_restored").entry.outcome).toContain("no cambia");
  });
});

describe("energía (R-005 y R-003)", () => {
  it("el corte con el vehículo desatendido lleva a ALERT y abre un incidente de corte de energía", () => {
    const r = step(INITIAL_STATE, "power_main_lost");
    expect(r.state.power).toBe("BACKUP");
    expect(r.state.security).toBe("ALERT");
    expect(r.state.incident).toBe("power_cut");
    expect(r.entry.rule).toContain("R-005");
  });

  it("el corte con el conductor presente es una sospecha", () => {
    const r = step(run(["driver_authenticated"]), "power_main_lost");
    expect(r.state.security).toBe("SUSPICIOUS");
    expect(r.state.evidence).toEqual(["power_main_lost"]);
    expect(r.entry.rule).toContain("R-003");
  });

  it("un segundo corte con el conductor presente no duplica la evidencia ni cambia la seguridad", () => {
    const s = run(["driver_authenticated", "power_main_lost", "power_restored"]);
    const r = step(s, "power_main_lost");
    expect(r.state.evidence).toEqual(["power_main_lost"]);
    expect(r.state.security).toBe("SUSPICIOUS");
    expect(r.entry.outcome).toContain("sigue en SUSPICIOUS");
  });

  it("restablecer la energía conserva la evidencia", () => {
    const s = run(["power_main_lost", "power_restored"]);
    expect(s.power).toBe("MAIN");
    expect(s.evidence).toEqual(["power_main_lost"]);
  });

  it("con un incidente abierto, el corte desatendido queda como evidencia de ese incidente", () => {
    const r = step(run(["panic_pressed"]), "power_main_lost");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.state.incident).toBe("panic");
    expect(r.state.evidence).toContain("power_main_lost");
    expect(r.entry.outcome).toContain("incidente abierto");
  });
});

describe("puertas e identidad (R-002)", () => {
  it("puerta con el vehículo desatendido abre ALERT y un incidente de entrada no autorizada", () => {
    const r = step(INITIAL_STATE, "door_opened");
    expect(r.state.security).toBe("ALERT");
    expect(r.state.incident).toBe("unauthorized_entry");
    expect(r.entry.outcome).toContain("entrada no autorizada");
  });

  it("puerta con conductor autenticado no alerta", () => {
    const authed = step(INITIAL_STATE, "driver_authenticated");
    expect(authed.state.driverAuthenticated).toBe(true);
    const r = step(authed.state, "door_opened");
    expect(r.state).toBe(authed.state);
    expect(r.entry.outcome).toContain("Sin alerta");
  });

  it("abrir la puerta dos veces deja un solo incidente en ALERT", () => {
    const once = run(["door_opened"]);
    const r = step(once, "door_opened");
    expect(r.state).toEqual(once);
    expect(r.entry.outcome).toContain("(ALERT)");
  });

  it("puerta durante un incidente de pánico conserva INCIDENT y su tipo", () => {
    const r = step(run(["panic_pressed"]), "door_opened");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.state.incident).toBe("panic");
    expect(r.state.evidence).toContain("door_unauthenticated");
  });

  it("puerta desde SUSPICIOUS sube a ALERT", () => {
    const s = run(["driver_authenticated", "power_main_lost"]);
    expect(step({ ...s, driverAuthenticated: false }, "door_opened").state.security).toBe("ALERT");
  });

  it("puerta en RECOVERY abre un incidente nuevo de su clase", () => {
    const rec = run(["panic_pressed", "operator_close"]);
    expect(rec.security).toBe("RECOVERY");
    const s = step(rec, "door_opened").state;
    expect(s.security).toBe("ALERT");
    expect(s.incident).toBe("unauthorized_entry");
  });

  it("corte desatendido en RECOVERY abre un incidente nuevo de corte de energía", () => {
    const s = run(["panic_pressed", "operator_close", "power_main_lost"]);
    expect(s.security).toBe("ALERT");
    expect(s.incident).toBe("power_cut");
  });
});

describe("pánico y cierre (R-001, R-007, R-008, R-010)", () => {
  it("pánico con enlace abre INCIDENT silencioso y el aviso sale al operador", () => {
    const r = step(INITIAL_STATE, "panic_pressed");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.state.incident).toBe("panic");
    expect(r.entry.outcome).toContain("silencioso");
    expect(r.entry.outcome).toContain("sale por el enlace celular");
  });

  it("pánico sin enlace celular no promete entrega: el aviso queda guardado en el camión", () => {
    const r = step(run(["cellular_lost", "gnss_lost"]), "panic_pressed");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.entry.outcome).toContain("queda guardado");
    expect(r.entry.outcome).not.toContain("hacia el operador");
  });

  it("el conductor no puede cerrar un incidente", () => {
    const open = run(["driver_authenticated", "panic_pressed"]);
    const r = step(open, "driver_requests_close");
    expect(r.state).toBe(open);
    expect(r.entry.outcome).toContain("sigue abierto");
  });

  it("ADV-0014-81: sin enlace celular la solicitud del conductor no dice que llegó al operador", () => {
    const r = step(run(["panic_pressed", "cellular_lost"]), "driver_requests_close");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.entry.outcome).toContain("queda guardada");
    expect(r.entry.outcome).not.toContain("se envía al operador");
    expect(r.entry.outcome).toContain("sigue abierto");
  });

  it("con enlace celular la solicitud del conductor se envía al operador", () => {
    const r = step(run(["panic_pressed"]), "driver_requests_close");
    expect(r.entry.outcome).toContain("se envía al operador");
  });

  it("la solicitud del conductor sin incidente lo indica", () => {
    expect(step(INITIAL_STATE, "driver_requests_close").entry.outcome).toBe("No hay incidente abierto.");
  });

  it("sin enlace celular la orden del operador no llega y el incidente sigue abierto", () => {
    const open = run(["panic_pressed", "cellular_lost"]);
    const r = step(open, "operator_close");
    expect(r.state).toBe(open);
    expect(r.entry.rule).toContain("lado seguro");
  });

  it("el operador cierra a RECOVERY, archiva la evidencia y confirma a NORMAL", () => {
    const rec = step(run(["door_opened", "panic_pressed"]), "operator_close");
    expect(rec.state.security).toBe("RECOVERY");
    expect(rec.state.evidence).toEqual([]);
    const done = step(rec.state, "operator_confirm");
    expect(done.state.security).toBe("NORMAL");
    expect(done.state.incident).toBeNull();
  });

  it("V-0014-01: confirmar con evidencia nueva lleva a NORMAL (R-008) y la evidencia no se borra", () => {
    const rec = run(["driver_authenticated", "panic_pressed", "operator_close"]);
    const r = step(rec, "power_main_lost");
    expect(r.state.security).toBe("RECOVERY");
    expect(r.entry.outcome).toContain("evidencia nueva");
    const done = step(r.state, "operator_confirm");
    expect(done.state.security).toBe("NORMAL");
    expect(done.entry.rule).toContain("R-008");
    expect(done.entry.outcome).toContain("queda registrada");
    expect(done.state.evidence).toEqual(["power_main_lost"]);
    expect(done.state.incident).toBeNull();
  });

  it("cerrar una sospecha no la convierte en RECOVERY", () => {
    const s = run(["driver_authenticated", "power_main_lost"]);
    const r = step(s, "operator_close");
    expect(r.state).toBe(s);
    expect(r.entry.outcome).toContain("R-006");
  });

  it.each([
    ["NORMAL", INITIAL_STATE],
    ["RECOVERY", run(["panic_pressed", "operator_close"])],
  ] as const)("cerrar en %s no cambia nada", (_label, s) => {
    const r = step(s, "operator_close");
    expect(r.state).toBe(s);
    expect(r.entry.outcome).toBe("No hay incidente abierto que cerrar.");
  });

  it("confirmar sin cierre previo no cambia nada", () => {
    const open = run(["panic_pressed"]);
    const r = step(open, "operator_confirm");
    expect(r.state).toBe(open);
    expect(r.entry.outcome).toContain("Primero");
  });

  it("confirmar sin enlace celular no cambia nada", () => {
    const rec = run(["panic_pressed", "operator_close", "cellular_lost"]);
    const r = step(rec, "operator_confirm");
    expect(r.state).toBe(rec);
    expect(r.entry.outcome).toContain("no llega");
  });
});

/** Copia de SECURITY_TRANSITIONS en packages/domain/src/guardian_domain/rules.py: los únicos cambios de seguridad permitidos. */
const ALLOWED_TRANSITIONS = new Set([
  "NORMAL>SUSPICIOUS",
  "NORMAL>ALERT",
  "NORMAL>INCIDENT",
  "SUSPICIOUS>NORMAL",
  "SUSPICIOUS>ALERT",
  "SUSPICIOUS>INCIDENT",
  "ALERT>INCIDENT",
  "ALERT>RECOVERY",
  "INCIDENT>RECOVERY",
  "RECOVERY>NORMAL",
  "RECOVERY>ALERT",
  "RECOVERY>INCIDENT",
]);

describe("propiedades sobre todos los estados alcanzables (5 pasos)", () => {
  it("V-0014-01: todo cambio de seguridad alcanzable está en la tabla de reglas del dominio", () => {
    for (const s of REACHABLE) {
      for (const a of ALL_ACTIONS) {
        const t = step(s, a).state;
        if (t.security !== s.security) expect(ALLOWED_TRANSITIONS.has(`${s.security}>${t.security}`), `${s.security}>${t.security} con ${a}`).toBe(true);
      }
    }
  });

  it("solo el pánico produce INCIDENT", () => {
    for (const s of REACHABLE) {
      for (const a of ALL_ACTIONS) {
        const t = step(s, a).state;
        if (t.security === "INCIDENT" && s.security !== "INCIDENT") expect(a).toBe("panic_pressed");
      }
    }
  });

  it("RECOVERY, ALERT e INCIDENT siempre tienen un incidente; NORMAL nunca", () => {
    for (const s of REACHABLE) {
      if (s.security === "NORMAL") expect(s.incident).toBeNull();
      else if (s.security !== "SUSPICIOUS") expect(s.incident).not.toBeNull();
    }
  });

  it("solo el operador saca la seguridad de INCIDENT, y solo con enlace celular", () => {
    for (const s of REACHABLE.filter((x) => x.security === "INCIDENT")) {
      for (const a of ALL_ACTIONS) {
        const t = step(s, a).state;
        if (t.security !== "INCIDENT") {
          expect(a).toBe("operator_close");
          expect(s.cellular).toBe(true);
        }
      }
    }
  });

  it("el conductor nunca saca la seguridad de INCIDENT (exhaustivo hasta 5 pasos sin operador)", () => {
    const driverSide = ALL_ACTIONS.filter((a) => a !== "operator_close" && a !== "operator_confirm");
    const walk = (s: SimState, depth: number): void => {
      expect(s.security).toBe("INCIDENT");
      if (depth === 0) return;
      for (const a of driverSide) walk(step(s, a).state, depth - 1);
    };
    walk(run(["panic_pressed"]), 5);
  });

  it("cada paso devuelve una entrada de registro con la acción", () => {
    for (const a of ALL_ACTIONS) {
      const r = step(INITIAL_STATE, a);
      expect(r.entry.action).toBe(a);
      expect(r.entry.rule.length).toBeGreaterThan(0);
      expect(r.entry.outcome.length).toBeGreaterThan(0);
    }
  });
});

describe("textos de la demostración", () => {
  // Las reglas y explicaciones que lee el visitante, desde todos los estados alcanzables.
  it("coinciden con la instantánea revisada", () => {
    const texts = new Set<string>();
    for (const s of REACHABLE) for (const a of ALL_ACTIONS) {
      const e = step(s, a).entry;
      texts.add(`${a} | ${e.rule} | ${e.outcome}`);
    }
    expect([...texts].sort()).toMatchSnapshot();
  });
});
