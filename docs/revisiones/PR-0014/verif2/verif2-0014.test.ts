// Verificador 2 de PR-0014. Se copia un momento a apps/investor-site/tests/unit/ y se borra.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { INITIAL_STATE, step, type SimAction, type SimState } from "../../src/lib/guardian-sim";
import {
  AUTOMOTIVE_ADDONS, BENCH_KIT, BILLABLE_HOURS_PER_MONTH, DEFAULT_COP_PER_USD, NEARSHORE_SENIOR_USD_PER_HOUR,
  PHASES, PROFILES, SOURCES, findProfile, profileRate,
} from "../../src/data/costs";

const ACTIONS: SimAction[] = ["cellular_lost","cellular_restored","gnss_lost","gnss_restored","driver_authenticated","door_opened","power_main_lost","power_restored","panic_pressed","driver_requests_close","operator_close","operator_confirm"] as SimAction[];
// Tabla copiada a mano de packages/domain/src/guardian_domain/rules.py (_ALLOWED), con sus reglas.
const ALLOWED: Record<string, string[]> = {
  "NORMAL>SUSPICIOUS": ["R-003"], "NORMAL>ALERT": ["R-002","R-004","R-005"], "NORMAL>INCIDENT": ["R-001"],
  "SUSPICIOUS>NORMAL": ["R-006"], "SUSPICIOUS>ALERT": ["R-002","R-004","R-005"], "SUSPICIOUS>INCIDENT": ["R-001"],
  "ALERT>INCIDENT": ["R-001"], "ALERT>RECOVERY": ["R-007"], "INCIDENT>RECOVERY": ["R-007"],
  "RECOVERY>NORMAL": ["R-008","R-009"], "RECOVERY>ALERT": ["R-002","R-004","R-005"], "RECOVERY>INCIDENT": ["R-001"],
};
const key = (s: SimState) => JSON.stringify(s);
function reachableAll(): SimState[] {
  const seen = new Map<string, SimState>([[key(INITIAL_STATE), INITIAL_STATE]]);
  const q = [INITIAL_STATE];
  while (q.length) { const s = q.shift()!; for (const a of ACTIONS) { const t = step(s, a).state; const k = key(t); if (!seen.has(k)) { seen.set(k, t); q.push(t); } } }
  return [...seen.values()];
}

describe("V-0014-01 (verificador 2)", () => {
  const ALLR = reachableAll();
  it("las acciones listadas son todas las que acepta step (ninguna lanza)", () => {
    for (const a of ACTIONS) expect(() => step(INITIAL_STATE, a)).not.toThrow();
  });
  it("sin límite de profundidad: toda transición de seguridad está permitida y cita una regla que la permite", () => {
    const bad: string[] = [];
    for (const s of ALLR) for (const a of ACTIONS) {
      const r = step(s, a); if (r.state.security === s.security) continue;
      const k = `${s.security}>${r.state.security}`; const ok = ALLOWED[k];
      if (!ok) bad.push(`PROHIBIDA ${k} por ${a}`);
      else if (!ok.some((id) => r.entry.rule.includes(id))) bad.push(`${k} por ${a} cita "${r.entry.rule}"`);
    }
    console.log(`estados alcanzables: ${ALLR.length}`);
    expect([...new Set(bad)]).toEqual([]);
  });
  it("operator_confirm desde RECOVERY con enlace celular siempre da NORMAL, haya o no evidencia", () => {
    let withEv = 0, without = 0;
    for (const s of ALLR) {
      if (s.security !== "RECOVERY") continue;
      const r = step(s, "operator_confirm");
      if (r.state.security !== "RECOVERY") { expect(r.state.security).toBe("NORMAL"); expect(r.state.incident).toBeNull(); if (s.evidence.length) withEv++; else without++; }
    }
    expect(withEv).toBeGreaterThan(0); expect(without).toBeGreaterThan(0);
  });
  it("la evidencia registrada no se borra al confirmar", () => {
    for (const s of ALLR) if (s.security === "RECOVERY") { const r = step(s, "operator_confirm"); expect(r.state.evidence).toEqual(s.evidence); }
  });
  it("la tabla del test del autor coincide con rules.py", () => {
    const py = readFileSync(new URL("../../../../packages/domain/src/guardian_domain/rules.py", import.meta.url), "utf8");
    const pairs = [...py.matchAll(/\(_S\.(\w+), _S\.(\w+)\):/g)].map((m) => `${m[1]}>${m[2]}`).sort();
    expect(pairs).toEqual(Object.keys(ALLOWED).sort());
    const t = readFileSync(new URL("./guardian-sim.test.ts", import.meta.url), "utf8");
    const author = [...t.matchAll(/"([A-Z]+>[A-Z]+)"/g)].map((m) => m[1]).sort();
    expect(author).toEqual(pairs);
  });
});

describe("V-0014-03 (verificador 2)", () => {
  const usdHour = (id: string) => (profileRate(findProfile(id)).high * 1e6) / DEFAULT_COP_PER_USD / BILLABLE_HOURS_PER_MONTH;
  it("el texto dice el mismo rango que el código", () => {
    const page = readFileSync(new URL("../../src/pages/index.astro", import.meta.url), "utf8");
    expect(NEARSHORE_SENIOR_USD_PER_HOUR).toEqual({ low: 40, high: 90 });
    expect(page).toContain("USD 40 a 90 por hora");
    expect(page).not.toContain("USD 40 a 70 por hora según");
  });
  it("informativo: tarifas altas por perfil frente al techo y frente a la fuente citada del arquitecto", () => {
    const rows = PROFILES.map((p) => `${p.id}=${usdHour(p.id).toFixed(1)}`);
    console.log(`USD/h alto: ${rows.join(" ")}`);
    for (const p of PROFILES) expect(usdHour(p.id)).toBeLessThanOrEqual(NEARSHORE_SENIOR_USD_PER_HOUR.high);
    const dx = SOURCES.find((s) => s.id === "nearshore-dx")!.label;
    console.log(`arch basis: "${findProfile("arch").basis}" | fuente: "${dx}" | arch alto ${usdHour("arch").toFixed(1)} USD/h`);
  });
});

describe("V-0014-02 / ADV-0014-05 (verificador 2)", () => {
  it("las filas del kit y de las unidades declaran que hay supuestos", () => {
    const kit = PHASES[1]!.extras.find((e) => e.name.startsWith("Tres kits"))!;
    const units = PHASES[2]!.extras.find((e) => /unidad|Equipos automotrices/i.test(e.name))!;
    expect(kit.note).toMatch(/supuesto/i); expect(units.note).toMatch(/supuesto/i);
  });
  it("informativo: piezas marcadas 'Precio consultado' cuyo rango la fuente no sostiene entero", () => {
    const labels = Object.fromEntries(SOURCES.map((s) => [s.id, s.label]));
    for (const i of [...BENCH_KIT, ...AUTOMOTIVE_ADDONS]) if (i.sources.length) console.log(`${i.id} ${i.low}-${i.high}: ${i.sources.map((s) => labels[s]).join(" | ")}`);
  });
});
