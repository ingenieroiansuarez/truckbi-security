import { describe, expect, it } from "vitest";
import {
  INITIAL_STATE,
  connectivity,
  escalate,
  step,
  type SimAction,
  type SimState,
} from "../../src/lib/guardian-sim";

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

describe("connectivity", () => {
  it("deriva ONLINE, DEGRADED y OFFLINE de los dos enlaces", () => {
    expect(connectivity({ cellular: true, gnss: true })).toBe("ONLINE");
    expect(connectivity({ cellular: false, gnss: true })).toBe("DEGRADED");
    expect(connectivity({ cellular: true, gnss: false })).toBe("DEGRADED");
    expect(connectivity({ cellular: false, gnss: false })).toBe("OFFLINE");
  });
});

describe("INV-02: la pérdida de señal sola nunca alerta", () => {
  it.each([
    [["cellular_lost"]],
    [["gnss_lost"]],
    [["cellular_lost", "gnss_lost"]],
    [["cellular_lost", "gnss_lost", "cellular_restored", "gnss_restored", "gnss_lost"]],
  ] as const)("secuencia %j deja la seguridad en NORMAL", (seq) => {
    const s = run(seq);
    expect(s.security).toBe("NORMAL");
    expect(s.incident).toBeNull();
  });

  it("ninguna secuencia solo de señal llega a ALERT o INCIDENT (exhaustivo hasta 6 pasos)", () => {
    const signal: readonly SimAction[] = ["cellular_lost", "cellular_restored", "gnss_lost", "gnss_restored"];
    const walk = (s: SimState, depth: number): void => {
      expect(["NORMAL"]).toContain(s.security);
      if (depth === 0) return;
      for (const a of signal) walk(step(s, a).state, depth - 1);
    };
    walk(INITIAL_STATE, 6);
  });

  it("explica que perder señal no es un robo", () => {
    expect(step(INITIAL_STATE, "cellular_lost").entry.outcome).toContain("no es un robo");
    expect(step(INITIAL_STATE, "cellular_lost").entry.rule).toContain("INV-02");
  });

  it("recuperar la señal no baja la seguridad", () => {
    const suspicious = run(["power_main_lost", "cellular_lost"]);
    expect(suspicious.security).toBe("SUSPICIOUS");
    const r = step(suspicious, "cellular_restored");
    expect(r.state.security).toBe("SUSPICIOUS");
    expect(r.entry.outcome).toContain("no cambia");
  });
});

describe("escalate (regla 2)", () => {
  it("no hace nada con señal completa", () => {
    const s: SimState = { ...INITIAL_STATE, evidence: ["power_main_lost", "door_unauthenticated"] };
    expect(escalate(s)).toBe(s);
  });

  it("una evidencia con señal degradada lleva a SUSPICIOUS y dos a ALERT", () => {
    const base: SimState = { ...INITIAL_STATE, cellular: false };
    expect(escalate({ ...base, evidence: ["power_main_lost"] }).security).toBe("SUSPICIOUS");
    expect(escalate({ ...base, evidence: ["power_main_lost", "door_unauthenticated"] }).security).toBe("ALERT");
    expect(escalate({ ...base, security: "SUSPICIOUS", evidence: ["power_main_lost", "door_unauthenticated"] }).security).toBe("ALERT");
  });

  it("sin evidencia no cambia nada", () => {
    const s: SimState = { ...INITIAL_STATE, cellular: false };
    expect(escalate(s)).toBe(s);
  });

  it.each(["ALERT", "INCIDENT", "RECOVERY"] as const)("nunca baja ni toca %s", (security) => {
    const s: SimState = { ...INITIAL_STATE, cellular: false, security, evidence: ["power_main_lost"] };
    expect(escalate(s)).toBe(s);
  });
});

describe("energía", () => {
  it("el corte sin pérdida de señal queda como evidencia sin cambiar la seguridad", () => {
    const r = step(INITIAL_STATE, "power_main_lost");
    expect(r.state.power).toBe("BACKUP");
    expect(r.state.security).toBe("NORMAL");
    expect(r.state.evidence).toEqual(["power_main_lost"]);
    expect(r.entry.outcome).toContain("sigue en NORMAL");
  });

  it("el corte con señal perdida sube a SUSPICIOUS", () => {
    const r = step(run(["gnss_lost"]), "power_main_lost");
    expect(r.state.security).toBe("SUSPICIOUS");
    expect(r.entry.outcome).toContain("pasa a SUSPICIOUS");
  });

  it("la evidencia previa sube la seguridad cuando luego cae la señal", () => {
    const r = step(run(["power_main_lost"]), "gnss_lost");
    expect(r.state.security).toBe("SUSPICIOUS");
    expect(r.entry.outcome).toContain("pasa a SUSPICIOUS");
  });

  it("no duplica la misma evidencia", () => {
    expect(run(["power_main_lost", "power_restored", "power_main_lost"]).evidence).toEqual(["power_main_lost"]);
  });

  it("restablecer la energía conserva la evidencia", () => {
    const s = run(["power_main_lost", "power_restored"]);
    expect(s.power).toBe("MAIN");
    expect(s.evidence).toEqual(["power_main_lost"]);
  });
});

describe("puertas e identidad (regla 3)", () => {
  it("puerta sin conductor abre ALERT y un incidente de entrada no autorizada", () => {
    const r = step(INITIAL_STATE, "door_opened");
    expect(r.state.security).toBe("ALERT");
    expect(r.state.incident).toBe("unauthorized_entry");
    expect(r.entry.outcome).toContain("ALERT");
  });

  it("puerta con conductor autenticado no alerta", () => {
    const authed = step(INITIAL_STATE, "driver_authenticated");
    expect(authed.state.driverAuthenticated).toBe(true);
    const r = step(authed.state, "door_opened");
    expect(r.state.security).toBe("NORMAL");
    expect(r.entry.outcome).toContain("Sin alerta");
  });

  it("puerta durante un incidente de pánico conserva INCIDENT y el tipo de incidente", () => {
    const r = step(run(["panic_pressed"]), "door_opened");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.state.incident).toBe("panic");
    expect(r.state.evidence).toContain("door_unauthenticated");
    expect(r.entry.outcome).toContain("INCIDENT");
  });

  it("puerta desde SUSPICIOUS sube a ALERT", () => {
    const s = run(["cellular_lost", "power_main_lost", "door_opened"]);
    expect(s.security).toBe("ALERT");
  });

  it("puerta en RECOVERY reabre ALERT conservando el incidente", () => {
    const rec: SimState = { ...INITIAL_STATE, security: "RECOVERY", incident: "panic" };
    const s = step(rec, "door_opened").state;
    expect(s.security).toBe("ALERT");
    expect(s.incident).toBe("panic");
  });
});

describe("pánico y cierre (reglas 1 y 5)", () => {
  it("pánico abre INCIDENT silencioso", () => {
    const r = step(INITIAL_STATE, "panic_pressed");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.state.incident).toBe("panic");
    expect(r.entry.outcome).toContain("silencioso");
  });

  it("el conductor no puede cerrar un incidente", () => {
    const open = run(["driver_authenticated", "panic_pressed"]);
    const r = step(open, "driver_requests_close");
    expect(r.state).toBe(open);
    expect(r.entry.outcome).toContain("sigue abierto");
  });

  it("la solicitud del conductor sin incidente lo indica", () => {
    expect(step(INITIAL_STATE, "driver_requests_close").entry.outcome).toBe("No hay incidente abierto.");
  });

  it("sin enlace celular la orden del operador no llega y el incidente sigue abierto", () => {
    const open = run(["panic_pressed", "cellular_lost"]);
    const r = step(open, "operator_close");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.entry.rule).toContain("lado seguro");
  });

  it("el operador cierra a RECOVERY y confirma a NORMAL", () => {
    const rec = step(run(["panic_pressed"]), "operator_close");
    expect(rec.state.security).toBe("RECOVERY");
    const done = step(rec.state, "operator_confirm");
    expect(done.state.security).toBe("NORMAL");
    expect(done.state.incident).toBeNull();
    expect(done.state.evidence).toEqual([]);
  });

  it.each(["NORMAL", "RECOVERY"] as const)("cerrar en %s no cambia nada", (security) => {
    const s: SimState = { ...INITIAL_STATE, security };
    const r = step(s, "operator_close");
    expect(r.state).toBe(s);
    expect(r.entry.outcome).toContain("No hay nada");
  });

  it("confirmar sin cierre previo no cambia nada", () => {
    const open = run(["panic_pressed"]);
    const r = step(open, "operator_confirm");
    expect(r.state).toBe(open);
    expect(r.entry.outcome).toContain("Primero");
  });

  it("confirmar sin enlace celular no cambia nada", () => {
    const rec: SimState = { ...INITIAL_STATE, security: "RECOVERY", cellular: false };
    const r = step(rec, "operator_confirm");
    expect(r.state).toBe(rec);
    expect(r.entry.outcome).toContain("no llega");
  });
});

describe("propiedades generales", () => {
  it("solo el pánico produce INCIDENT (exhaustivo hasta 4 pasos)", () => {
    const walk = (s: SimState, panicked: boolean, depth: number): void => {
      if (!panicked) expect(s.security).not.toBe("INCIDENT");
      if (depth === 0) return;
      for (const a of ALL_ACTIONS) walk(step(s, a).state, panicked || a === "panic_pressed", depth - 1);
    };
    walk(INITIAL_STATE, false, 4);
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
