import { describe, expect, it } from "vitest";
import {
  CONTINGENCY,
  DEFAULT_COP_PER_USD,
  PHASES,
  PROFILES,
  findProfile,
  monthlyBurn,
  phaseTotals,
  projectTotals,
  type PhaseCost,
} from "../../src/data/costs";
import {
  copMillionsToUsdThousands,
  formatCopMillions,
  formatMoney,
  formatUsdThousands,
} from "../../src/lib/format";

describe("datos del modelo", () => {
  it("cada perfil tiene un rango bajo ≤ alto y positivo", () => {
    for (const p of PROFILES) {
      expect(p.low).toBeGreaterThan(0);
      expect(p.low).toBeLessThanOrEqual(p.high);
    }
  });

  it("cada fase usa perfiles existentes, meses válidos y extras con rango ordenado", () => {
    for (const phase of PHASES) {
      expect(phase.months[0]).toBeLessThanOrEqual(phase.months[1]);
      for (const slot of phase.team) expect(() => findProfile(slot.profile)).not.toThrow();
      for (const e of phase.extras) expect(e.low).toBeLessThanOrEqual(e.high);
    }
  });

  it("no hay perfiles duplicados", () => {
    expect(new Set(PROFILES.map((p) => p.id)).size).toBe(PROFILES.length);
  });
});

describe("cálculo", () => {
  const tiny: PhaseCost = {
    id: "F1",
    name: "prueba",
    months: [2, 3],
    team: [{ profile: "a", fte: 0.5 }],
    extras: [{ name: "x", low: 1, high: 2, note: "" }],
  };
  const profiles = [{ id: "a", name: "A", low: 10, high: 20 }];

  it("monthlyBurn suma dedicación × tarifa", () => {
    expect(monthlyBurn(tiny, profiles)).toEqual({ low: 5, high: 10 });
  });

  it("phaseTotals multiplica por los meses del escenario y suma extras", () => {
    const t = phaseTotals(tiny, profiles);
    expect(t.labor).toEqual({ low: 10, high: 30 });
    expect(t.extras).toEqual({ low: 1, high: 2 });
    expect(t.total).toEqual({ low: 11, high: 32 });
    expect(t.fte).toBe(0.5);
  });

  it("projectTotals aplica la contingencia de cada escenario", () => {
    const t = projectTotals([tiny], profiles);
    expect(t.subtotal).toEqual({ low: 11, high: 32 });
    expect(t.contingency.low).toBeCloseTo(11 * CONTINGENCY.low);
    expect(t.contingency.high).toBeCloseTo(32 * CONTINGENCY.high);
    expect(t.total.low).toBeCloseTo(11 * (1 + CONTINGENCY.low));
    expect(t.months).toEqual({ low: 2, high: 3 });
  });

  it("findProfile falla con un perfil desconocido", () => {
    expect(() => findProfile("nadie")).toThrow("Perfil desconocido");
  });

  it("el total del proyecto real tiene el orden de magnitud documentado en el README", () => {
    const t = projectTotals();
    expect(t.phases).toHaveLength(3);
    expect(Math.round(t.total.low)).toBe(1692);
    expect(Math.round(t.total.high)).toBe(3443);
    expect(t.months).toEqual({ low: 15, high: 18 });
  });
});

describe("formato de moneda", () => {
  it("formatea millones de COP con separador colombiano", () => {
    expect(formatCopMillions(1692.4)).toBe("$1.692 M");
    expect(formatCopMillions(12)).toBe("$12 M");
  });

  it("convierte COP a miles de USD", () => {
    expect(copMillionsToUsdThousands(4, 4000)).toBe(1);
    expect(copMillionsToUsdThousands(1692, DEFAULT_COP_PER_USD)).toBeCloseTo(423);
  });

  it.each([0, -1, Number.NaN])("rechaza una tasa inválida (%s)", (rate) => {
    expect(() => copMillionsToUsdThousands(1, rate)).toThrow(RangeError);
  });

  it("formatea miles de USD", () => {
    expect(formatUsdThousands(423.1)).toBe("US$423 mil");
    expect(formatUsdThousands(1250)).toBe("US$1.250 mil");
  });

  it("formatMoney elige la moneda", () => {
    expect(formatMoney(4000, "COP", 4000)).toBe("$4.000 M");
    expect(formatMoney(4000, "USD", 4000)).toBe("US$1.000 mil");
  });
});
