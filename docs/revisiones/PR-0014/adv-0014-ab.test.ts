import { describe, expect, it } from "vitest";
import { INITIAL_STATE, step, type SimAction, type SimState } from "../../src/lib/guardian-sim";
import { PHASES, PROFILES, findProfile, phaseTotals, projectTotals } from "../../src/data/costs";
import { copMillionsToUsdThousands, formatMoney } from "../../src/lib/format";

const run = (a: readonly SimAction[], s: SimState = INITIAL_STATE) => a.reduce((x, y) => step(x, y).state, s);
const SIGNAL: readonly SimAction[] = ["cellular_lost", "cellular_restored", "gnss_lost", "gnss_restored"];

describe("ADV-0014-51: un evento de señal nunca cambia la seguridad (ADR-0016 decisión 3, INV-02 por construcción)", () => {
  it("power_main_lost y luego gnss_lost", () => {
    const before = run(["power_main_lost"]);
    const r = step(before, "gnss_lost");
    expect(r.state.security).toBe(before.security); // falla: NORMAL -> SUSPICIOUS
  });
  it("la etiqueta de la regla no contradice el resultado", () => {
    const r = step(run(["power_main_lost"]), "cellular_lost");
    // falla: rule dice "solo cambia la conectividad (INV-02)" y outcome dice "la seguridad pasa a SUSPICIOUS"
    expect(r.entry.rule.includes("solo cambia la conectividad") && r.state.security !== "NORMAL").toBe(false);
  });
});

describe("ADV-0014-52: reglas v1 reales R-005 y R-003 con señal completa", () => {
  it("R-005: corte de energía desatendido con señal completa lleva a ALERT", () => {
    expect(step(INITIAL_STATE, "power_main_lost").state.security).toBe("ALERT"); // falla: NORMAL
  });
  it("R-003: una evidencia sin pérdida de señal lleva al menos a SUSPICIOUS", () => {
    expect(step(INITIAL_STATE, "power_main_lost").state.security).not.toBe("NORMAL"); // falla
  });
});

describe("ADV-0014-53: RECOVERY sin incidente (estado imposible según R-007)", () => {
  it("el operador no puede 'cerrar' un SUSPICIOUS sin incidente", () => {
    const s = run(["power_main_lost", "gnss_lost", "operator_close"]);
    expect(s.incident).toBeNull();
    expect(s.security).not.toBe("RECOVERY"); // falla: RECOVERY con incident null
  });
});

describe("ADV-0014-54: evidencia nueva en RECOVERY se ignora y luego se borra", () => {
  it("corte de energía en RECOVERY no deja rastro tras confirmar", () => {
    const s = run(["panic_pressed", "operator_close", "power_main_lost", "operator_confirm"]);
    expect(s.power).toBe("BACKUP");
    // R-005 abriría un incidente nuevo; aquí termina en NORMAL sin evidencia aunque sigue en respaldo
    expect(s.security === "NORMAL" && s.evidence.length === 0).toBe(false); // falla
  });
  it("puerta en RECOVERY reabre ALERT pero etiqueta el incidente como pánico", () => {
    const s = run(["panic_pressed", "operator_close", "door_opened"]);
    expect(s.security).toBe("ALERT");
    expect(s.incident).toBe("unauthorized_entry"); // falla: 'panic'
  });
});

describe("ADV-0014-55: formato de moneda pierde costos pequeños", () => {
  it("1,8 M COP a 4.000 COP/USD no puede mostrarse como US$0", () => {
    expect(formatMoney(1.8, "USD", 4000)).not.toBe("US$0 mil"); // falla
  });
  it("la fila de datos celulares del piloto en USD", () => {
    const e = PHASES[2]!.extras.find((x) => x.name.startsWith("Datos celulares"))!;
    expect(formatMoney(e.low, "USD", 4000)).not.toMatch(/US\$0 mil/); // falla
  });
  it("tasa Infinity se acepta y da 0", () => {
    expect(() => copMillionsToUsdThousands(1, Number.POSITIVE_INFINITY)).toThrow(RangeError); // falla
  });
});

describe("ADV-0014-56: las filas mostradas no suman el total mostrado", () => {
  it("por fase, suma de filas redondeadas = total redondeado (COP)", () => {
    const bad: string[] = [];
    for (const phase of PHASES) {
      const t = phaseTotals(phase);
      for (const k of ["low", "high"] as const) {
        const months = k === "low" ? phase.months[0] : phase.months[1];
        const rows = [
          ...phase.team.map((s) => Math.round(s.fte * findProfile(s.profile)[k] * months)),
          ...phase.extras.map((e) => Math.round(e[k])),
        ];
        const sum = rows.reduce((a, b) => a + b, 0);
        if (sum !== Math.round(t.total[k])) bad.push(`${phase.id}.${k}: filas=${sum} total=${Math.round(t.total[k])}`);
      }
    }
    expect(bad).toEqual([]);
  });
  it("suma de fases mostrada + contingencia = total mostrado", () => {
    const p = projectTotals();
    const shown = p.phases.reduce((a, r) => a + Math.round(r.total.low), 0);
    expect(shown).toBe(Math.round(p.subtotal.low));
    void PROFILES;
  });
});
