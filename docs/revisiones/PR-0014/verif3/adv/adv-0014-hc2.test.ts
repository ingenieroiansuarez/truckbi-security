import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { INITIAL_STATE, step, type SimAction, type SimState } from "../src/lib/guardian-sim";
import { PHASES as COST_PHASES } from "../src/data/costs";
import { PHASES, REPO_FIGURES } from "../src/data/content";

const ROOT = resolve(__dirname, "../../..");
const read = (p: string) => readFileSync(resolve(ROOT, p), "utf8");

const ACTIONS: SimAction[] = ["cellular_lost","cellular_restored","gnss_lost","gnss_restored","driver_authenticated","door_opened","power_main_lost","power_restored","panic_pressed","driver_requests_close","operator_close","operator_confirm"];
function reachable(depth: number): SimState[] {
  const seen = new Map<string, SimState>([[JSON.stringify(INITIAL_STATE), INITIAL_STATE]]);
  let frontier = [INITIAL_STATE];
  for (let d = 0; d < depth; d++) {
    const next: SimState[] = [];
    for (const s of frontier) for (const a of ACTIONS) {
      const t = step(s, a).state; const k = JSON.stringify(t);
      if (!seen.has(k)) { seen.set(k, t); next.push(t); }
    }
    frontier = next;
  }
  return [...seen.values()];
}

describe("ADV-0014-hc2 (C): la regla citada en cada cambio de seguridad es la que el dominio permite", () => {
  it("la tabla del test sale de rules.py, no de una copia (deriva)", () => {
    const py = read("packages/domain/src/guardian_domain/rules.py");
    const pairs = [...py.matchAll(/\(_S\.(\w+), _S\.(\w+)\): (?:frozenset\(\{([^}]*)\}\)|_ESCALATE_ALERT)/g)];
    expect(pairs.length).toBe(12);
    const allowed = new Map<string, string[]>();
    for (const m of pairs) allowed.set(`${m[1]}>${m[2]}`, m[3] ? [...m[3].matchAll(/"(R-\d+)"/g)].map((x) => x[1]!) : ["R-002", "R-004", "R-005"]);
    const bad: string[] = [];
    for (const s of reachable(5)) for (const a of ACTIONS) {
      const r = step(s, a);
      if (r.state.security === s.security) continue;
      const ids = allowed.get(`${s.security}>${r.state.security}`) ?? [];
      if (!ids.some((id) => r.entry.rule.includes(id))) bad.push(`${s.security}>${r.state.security} ${a}: ${r.entry.rule}`);
    }
    expect(bad).toEqual([]);
  });
});

describe("ADV-0014-hc2 (H): contradicciones de documentación", () => {
  it("ADV-0014-73: PRD.md sigue diciendo F1-01 a F1-15 tras agregar F1-16", () => {
    const mvp = read("docs/producto/MVP_Y_FASES.md");
    const prd = read("docs/producto/PRD.md");
    expect(mvp).toContain("| F1-16 |");
    expect(prd).not.toContain("F1-01 a F1-15");
  });

  it("ADV-0014-74: el pánico desde la app del conductor no tiene fuente en el contrato de eventos", () => {
    const schema = JSON.parse(read("packages/contracts/schemas/guardian-event.v1.schema.json"));
    const rule = (schema.allOf as any[]).find((c) => c.if?.properties?.event_type?.const === "panic.pressed");
    const sources: string[] = rule.then.properties.source.enum;
    const roadmap = read("docs/roadmap/ROADMAP.md");
    expect(roadmap).toContain("el conductor presiona pánico y el incidente aparece en la app del operador");
    // Si la app del conductor dispara pánico, el contrato tiene que admitir esa fuente o un ADR decir que la app
    // solo actúa a través de la placa de sensores. Hoy no hay ni lo uno ni lo otro.
    const adrs = read("docs/arquitectura/adr/README.md");
    expect(sources.some((s) => /phone|driver|app|android/.test(s)) || /android/i.test(adrs)).toBe(true);
  });

  it("ADV-0014-75: ningún ADR registra la decisión de stack Kotlin/Android (METODOLOGIA §6)", () => {
    const { readdirSync } = require("node:fs");
    const files: string[] = readdirSync(resolve(ROOT, "docs/arquitectura/adr"));
    const mentions = files.filter((f) => /android|kotlin|móvil/i.test(read(`docs/arquitectura/adr/${f}`)));
    expect(mentions, "ADR que decida Kotlin/Android").not.toEqual([]);
  });

  it("ADV-0014-76: QUALITY_GATES no tiene herramienta de cobertura ni de mutación para Kotlin y el roadmap exige G06/G07 en Kotlin", () => {
    const qg = read("docs/metodologia/QUALITY_GATES.md");
    const roadmap = read("docs/roadmap/ROADMAP.md");
    expect(roadmap).toContain("cobertura G06/G07 en Kotlin");
    expect(/jacoco|kover|pitest|pit\b/i.test(qg)).toBe(true);
  });

  it("control: 13 sprints en el MVP 1 y Sprint 4 en el quinto lugar", () => {
    const f1 = PHASES[0]!.sprints;
    expect(f1.length).toBe(13);
    expect(f1.findIndex((s) => s.status === "active")).toBe(4);
    expect(REPO_FIGURES.find((f) => f.value === "17")).toBeDefined();
    expect(COST_PHASES.length).toBe(3);
  });
});

import { AUTOMOTIVE_ADDONS, BENCH_KIT, MVP_PURCHASE, PHASES as CP, automotiveUnitUsd } from "../src/data/costs";
import { BOM } from "../src/data/content";

describe("ADV-0014-hc2 (H): presupuesto del hardware frente a la BOM y R11", () => {
  it("ADV-0014-77: la unidad para camión no cotiza el BMS, el cargador ni la batería que la BOM sí lista", () => {
    const bomPower = BOM.find((b) => b.name === "Alimentación en camión")!;
    expect(bomPower.candidate).toMatch(/BMS y batería/);
    const priced = [...BENCH_KIT, ...AUTOMOTIVE_ADDONS].map((i) => i.name).join(" | ");
    expect(priced, "alguna fila con costo debe cubrir BMS/batería").toMatch(/BMS|cargador|batería (de respaldo|certificada)/i);
  });

  it("ADV-0014-78: el gabinete se cobra dos veces en la unidad para camión", () => {
    const names = [...BENCH_KIT, ...AUTOMOTIVE_ADDONS].map((i) => i.name).filter((n) => /gabinete/i.test(n));
    expect(names, "una sola fila debería cobrar gabinete").toHaveLength(1);
  });

  it("ADV-0014-79: la propia estimación del sitio supera el objetivo de USD 350–700 (R11) sin decirlo", () => {
    const u = automotiveUnitUsd();
    console.log(`unidad camión puesta en Colombia: ${u.low.toFixed(0)} a ${u.high.toFixed(0)} USD`);
    expect(u.high).toBeLessThanOrEqual(700);
  });

  it("ADV-0014-80: un kit de banco 'para desarrollo, HIL y repuesto' en el MVP y tres kits para lo mismo en la Fase 2", () => {
    const bench = MVP_PURCHASE.find((l) => l.id === "bench")!;
    const f2 = CP.find((p) => p.id === "F2")!.extras.find((e) => /kits de banco/.test(e.name))!;
    expect(bench.note).toMatch(/Desarrollo, pruebas HIL y repuesto/);
    expect(f2.name).toMatch(/Tres kits de banco \(desarrollo, HIL y repuesto\)/);
    expect(bench.qty, "si un kit basta para los tres usos, la Fase 2 no necesita tres").toBe(3);
  });
});

describe("ADV-0014-hc2 (A/C): textos de la demostración que dependen del enlace", () => {
  it("ADV-0014-81: sin celular, la solicitud del conductor 'se envía al operador' igual", () => {
    let s = step(INITIAL_STATE, "panic_pressed").state;
    s = step(s, "cellular_lost").state;
    const r = step(s, "driver_requests_close");
    expect(r.state.security).toBe("INCIDENT");
    expect(r.entry.outcome).not.toMatch(/se envía al operador/);
  });
});
