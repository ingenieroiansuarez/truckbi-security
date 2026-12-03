// ADV-0014 (enfoques H y C). Cada test expresa lo que exige la documentación o el reducer
// real (packages/domain) y FALLA contra apps/investor-site en el commit a17029e.
import { describe, expect, it } from "vitest";
import { INITIAL_STATE, step, type SimAction, type SimState } from "/home/claude/truckbi-security/apps/investor-site/src/lib/guardian-sim";
import { PHASES } from "/home/claude/truckbi-security/apps/investor-site/src/data/costs";
import { formatMoney } from "/home/claude/truckbi-security/apps/investor-site/src/lib/format";

const run = (a: readonly SimAction[], s: SimState = INITIAL_STATE) => a.reduce((x, y) => step(x, y).state, s);
const SIGNAL: readonly SimAction[] = ["cellular_lost", "gnss_lost", "cellular_restored", "gnss_restored"];
const ALL: readonly SimAction[] = [...SIGNAL, "driver_authenticated", "door_opened", "power_main_lost",
  "power_restored", "panic_pressed", "driver_requests_close", "operator_close", "operator_confirm"];

describe("ADV-0014-01: un evento de señal cambia solo la conectividad (ADR-0016 d2, reducer.py:883)", () => {
  it("perder GNSS no cambia la seguridad aunque haya evidencia previa", () => {
    const before = run(["power_main_lost"]);
    const after = step(before, "gnss_lost").state;
    expect(after.security).toBe(before.security); // falla: NORMAL -> SUSPICIOUS
  });
  it("ninguna acción de señal cambia la seguridad (búsqueda exhaustiva, 4 pasos)", () => {
    const bad: string[] = [];
    const walk = (s: SimState, path: SimAction[], d: number) => {
      if (d === 0) return;
      for (const a of ALL) {
        const n = step(s, a).state;
        if (SIGNAL.includes(a) && n.security !== s.security) bad.push(`${[...path, a].join(" > ")}: ${s.security}->${n.security}`);
        walk(n, [...path, a], d - 1);
      }
    };
    walk(INITIAL_STATE, [], 4);
    expect(bad.slice(0, 3)).toEqual([]); // falla
  });
});

describe("ADV-0014-02: corte de energía desatendido lleva a ALERT (R-005, ADR-0016 d3)", () => {
  it("conductor no autenticado (vehículo desatendido): ALERT", () => {
    expect(step(INITIAL_STATE, "power_main_lost").state.security).toBe("ALERT"); // falla: NORMAL
  });
  it("conductor autenticado: la evidencia sola lleva a SUSPICIOUS (R-003)", () => {
    expect(run(["driver_authenticated", "power_main_lost"]).security).toBe("SUSPICIOUS"); // falla: NORMAL
  });
});

describe("ADV-0014-03: SUSPICIOUS -> RECOVERY es una transición prohibida (rules.py _ALLOWED)", () => {
  it("el operador no 'cierra' una sospecha sin incidente", () => {
    const s = run(["cellular_lost", "power_main_lost", "cellular_restored"]);
    expect(s.security).toBe("SUSPICIOUS");
    expect(s.incident).toBeNull();
    expect(step(s, "operator_close").state.security).toBe("SUSPICIOUS"); // falla: RECOVERY
  });
});

describe("ADV-0014-04: sin enlace, el operador no recibe el aviso del pánico", () => {
  it("el texto no afirma que el operador recibe el aviso si no hay celular", () => {
    const offline = run(["cellular_lost", "gnss_lost"]);
    expect(step(offline, "panic_pressed").entry.outcome).not.toContain("el operador recibe el aviso"); // falla
  });
});

describe("ADV-0014-06: precios en USD fijados en COP no siguen la tasa elegida", () => {
  it("3 kits de USD 600-1.000 deben mostrarse como US$1,8-3,0 mil con cualquier tasa", () => {
    const kits = PHASES[1]!.extras[0]!;
    expect(formatMoney(kits.low, "USD", 5000)).toBe("US$2 mil");  // 1,8 mil -> redondea a 2; falla: US$1 mil
    expect(formatMoney(kits.high, "USD", 5000)).toBe("US$3 mil"); // falla: US$2 mil
  });
});
