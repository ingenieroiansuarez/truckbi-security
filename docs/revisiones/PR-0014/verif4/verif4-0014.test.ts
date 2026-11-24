import { describe, expect, it } from "vitest";
import { chapterProgress, monotonicAnchors, shotAt, SHOTS } from "../src/lib/journey";
import { AUTOMOTIVE_ADDONS, BENCH_KIT, MVP_PURCHASE, PHASES, automotiveUnitUsd, benchKitUsd, mvpPurchaseUsd, sumItems } from "../src/data/costs";

// Verificador 4, PR-0014. Tests de apoyo; no forman parte del PR.
describe("ADV-0014-94: monotonicAnchors con el caso del adversario", () => {
  it("las anclas quedan estrictamente crecientes y chapterProgress nunca retrocede", () => {
    for (const raw of [[0, 500, 100, 50, 900], [0, 0, 0, 0, 0, 0, 0, 0, 0], [900, 800, 700, 600, 500], [0, 500, 100, 50, 40, 30, 20, 1000, 10]]) {
      const a = monotonicAnchors(raw);
      expect(a[0]).toBe(0);
      for (let i = 1; i < a.length; i++) expect(a[i]!).toBeGreaterThan(a[i - 1]!);
      let last = -1;
      for (let y = -10; y <= 1200; y += 1) {
        const { index } = chapterProgress(a, y);
        expect(index).toBeGreaterThanOrEqual(last);
        last = index;
      }
    }
  });
  it("con la expresión vieja el mismo caso retrocedía (control: el test discrimina)", () => {
    const old = (raw: number[]) => raw.map((v, i, all) => (i === 0 ? 0 : Math.max(v, all[i - 1]! + 1)));
    const a = old([0, 500, 100, 50, 900]);
    expect(a.every((v, i) => i === 0 || v > a[i - 1]!)).toBe(false);
  });
});

describe("ADV-0014-95", () => {
  it("shotAt([]) lanza RangeError, no TypeError; con tomas sigue funcionando", () => {
    expect(() => shotAt([], 0, 0)).toThrow(RangeError);
    expect(() => shotAt([], 0, 0)).not.toThrow(TypeError);
    expect(shotAt(SHOTS, 0, 0).id).toBe(SHOTS[0]!.id);
  });
});

describe("ADV-0014-77, -78, -80: aritmética independiente", () => {
  it("unidad = (kit sin caja de banco + DC-DC + batería/BMS + gabinete) × importación", () => {
    const ids = [...BENCH_KIT.filter((i) => i.id !== "bench-case"), ...AUTOMOTIVE_ADDONS].map((i) => i.id);
    expect(ids).toContain("backup-power");
    expect(ids).not.toContain("bench-case");
    const s = sumItems([...BENCH_KIT.filter((i) => i.id !== "bench-case"), ...AUTOMOTIVE_ADDONS]);
    expect(s).toEqual({ low: 672, high: 1349 });
    const u = automotiveUnitUsd();
    expect(Math.round(u.low)).toBe(773);
    expect(Math.round(u.high)).toBe(1821);
    // el kit de banco no cambió de precio al separar la caja (60–150 antes, 40–100 + 20–50 ahora)
    expect(sumItems(BENCH_KIT)).toEqual({ low: 487, high: 819 });
    expect(Math.round(benchKitUsd().low)).toBe(560);
    const m = mvpPurchaseUsd();
    expect([Math.round(m.low), Math.round(m.high)]).toEqual([3658, 9652]);
  });
  it("una sola fila nombra gabinete y la Fase 3 usa la unidad nueva", () => {
    const all = [...BENCH_KIT, ...AUTOMOTIVE_ADDONS];
    expect(all.filter((i) => /gabinete/i.test(i.name)).length).toBe(1);
    const f3 = PHASES.find((p) => p.id === "F3")!.extras.find((e) => /5 camiones/.test(e.name) && e.currency === "USD")!;
    expect(f3.low).toBeCloseTo(automotiveUnitUsd().low * 5, 6);
    // Observación: la nota de la Fase 3 no nombra la batería/BMS (ver informe)
    expect(f3.note).not.toMatch(/BMS|batería/i);
  });
  it("ADV-80: el MVP compra un kit sin repuesto y la Fase 2 tres, uno por uso", () => {
    const bench = MVP_PURCHASE.find((l) => l.id === "bench")!;
    expect(bench.qty).toBe(1);
    expect(bench.note).not.toMatch(/repuesto de piezas|HIL y repuesto/);
    expect(bench.note).toMatch(/no incluye repuesto/);
    const f2 = PHASES.find((p) => p.id === "F2")!.extras.find((e) => /kits de banco/.test(e.name))!;
    expect(f2.name).toMatch(/Tres kits de banco, uno por uso/);
    expect(f2.low).toBeCloseTo(benchKitUsd().low * 3, 6);
  });
});
