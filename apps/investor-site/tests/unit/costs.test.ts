import { describe, expect, it } from "vitest";
import {
  AUTOMOTIVE_ADDONS,
  BENCH_KIT,
  BILLABLE_HOURS_PER_MONTH,
  CONTINGENCY,
  DEFAULT_COP_PER_USD,
  FIRM_MARGIN,
  IMPORT_FACTOR,
  NEARSHORE_SENIOR_USD_PER_HOUR,
  PHASES,
  PRESTACIONAL,
  PROFILES,
  SOURCES,
  automotiveUnitUsd,
  benchKitUsd,
  extraCop,
  findProfile,
  monthlyBurn,
  phaseTotals,
  profileRate,
  projectTotals,
  sumItems,
  type Extra,
  type PhaseCost,
  type Profile,
} from "../../src/data/costs";
import {
  copMillionsToUsdThousands,
  formatCopMillions,
  formatMoney,
  formatUsdThousands,
} from "../../src/lib/format";

const sourceIds = new Set(SOURCES.map((s) => s.id));

describe("datos del modelo", () => {
  it("cada perfil tiene un salario positivo con bajo ≤ alto", () => {
    for (const p of PROFILES) {
      expect(p.salary.low).toBeGreaterThan(0);
      expect(p.salary.low).toBeLessThanOrEqual(p.salary.high);
    }
  });

  it("cada fase usa perfiles existentes, meses válidos y extras con rango ordenado", () => {
    for (const phase of PHASES) {
      expect(phase.months[0]).toBeLessThanOrEqual(phase.months[1]);
      for (const slot of phase.team) expect(() => findProfile(slot.profile)).not.toThrow();
      for (const e of phase.extras) expect(e.low).toBeLessThanOrEqual(e.high);
    }
  });

  it("no hay perfiles ni fuentes duplicados", () => {
    expect(new Set(PROFILES.map((p) => p.id)).size).toBe(PROFILES.length);
    expect(sourceIds.size).toBe(SOURCES.length);
  });

  it("toda fuente citada existe y toda fuente es un enlace https", () => {
    const cited = [
      ...PROFILES.flatMap((p) => p.sources),
      ...PHASES.flatMap((ph) => ph.extras.flatMap((e) => e.sources)),
      ...BENCH_KIT.flatMap((i) => i.sources),
      ...AUTOMOTIVE_ADDONS.flatMap((i) => i.sources),
    ];
    for (const id of cited) expect(sourceIds.has(id)).toBe(true);
    for (const s of SOURCES) expect(s.url).toMatch(/^https:\/\//);
  });

  it("lo que no cita fuente lo dice: los extras sin fuente se rotulan como supuesto", () => {
    for (const e of PHASES.flatMap((ph) => ph.extras)) {
      if (e.sources.length === 0) expect(e.note).toMatch(/supuesto/i);
    }
  });

  it("la tarifa alta del software sénior cae dentro de las tarifas nearshore publicadas", () => {
    const high = profileRate(findProfile("sw")).high;
    const usdPerHour = (high * 1_000_000) / DEFAULT_COP_PER_USD / BILLABLE_HOURS_PER_MONTH;
    expect(usdPerHour).toBeGreaterThanOrEqual(NEARSHORE_SENIOR_USD_PER_HOUR.low);
    expect(usdPerHour).toBeLessThanOrEqual(NEARSHORE_SENIOR_USD_PER_HOUR.high);
  });

  it("el kit de banco puesto en Colombia queda en el orden de la BOM consultada", () => {
    const kit = benchKitUsd();
    expect(Math.round(kit.low)).toBe(560);
    expect(Math.round(kit.high)).toBe(1106);
    const unit = automotiveUnitUsd();
    expect(unit.low).toBeGreaterThan(kit.low);
    expect(unit.high).toBeGreaterThan(kit.high);
  });
});

describe("cálculo", () => {
  const profiles: Profile[] = [{ id: "a", name: "A", salary: { low: 10, high: 20 }, basis: "", sources: [] }];
  const tiny: PhaseCost = {
    id: "F1",
    name: "prueba",
    months: [2, 3],
    team: [{ profile: "a", fte: 0.5 }],
    extras: [
      { name: "x", currency: "COP", low: 1, high: 2, note: "", sources: [] },
      { name: "y", currency: "USD", low: 1000, high: 2000, note: "", sources: [] },
    ],
  };
  const rateLow = 10 * PRESTACIONAL * FIRM_MARGIN.low;
  const rateHigh = 20 * PRESTACIONAL * FIRM_MARGIN.high;

  it("profileRate es salario × factor prestacional × margen", () => {
    expect(profileRate(profiles[0] as Profile)).toEqual({ low: rateLow, high: rateHigh });
  });

  it("monthlyBurn suma dedicación × tarifa", () => {
    const b = monthlyBurn(tiny, profiles);
    expect(b.low).toBeCloseTo(0.5 * rateLow);
    expect(b.high).toBeCloseTo(0.5 * rateHigh);
  });

  it("extraCop deja los pesos igual y convierte los dólares con la tasa", () => {
    const [cop, usd] = tiny.extras as [Extra, Extra];
    expect(extraCop(cop, 1)).toEqual({ low: 1, high: 2 });
    expect(extraCop(usd, 4000)).toEqual({ low: 4, high: 8 });
  });

  it.each([0, -1, Number.NaN])("extraCop rechaza una tasa inválida en dólares (%s)", (rate) => {
    const usd = tiny.extras[1] as Extra;
    expect(() => extraCop(usd, rate)).toThrow(RangeError);
  });

  it("phaseTotals multiplica por los meses del escenario y suma extras convertidos", () => {
    const t = phaseTotals(tiny, 4000, profiles);
    expect(t.labor.low).toBeCloseTo(0.5 * rateLow * 2);
    expect(t.labor.high).toBeCloseTo(0.5 * rateHigh * 3);
    expect(t.extras).toEqual({ low: 5, high: 10 });
    expect(t.total.low).toBeCloseTo(t.labor.low + 5);
    expect(t.fte).toBe(0.5);
  });

  it("subir la tasa encarece solo lo que se compra en dólares", () => {
    const a = phaseTotals(tiny, 3000, profiles);
    const b = phaseTotals(tiny, 4000, profiles);
    expect(b.labor).toEqual(a.labor);
    expect(b.extras.low - a.extras.low).toBeCloseTo(1);
  });

  it("projectTotals aplica la contingencia de cada escenario", () => {
    const t = projectTotals(4000, [tiny], profiles);
    const sub = phaseTotals(tiny, 4000, profiles).total;
    expect(t.subtotal).toEqual(sub);
    expect(t.contingency.low).toBeCloseTo(sub.low * CONTINGENCY.low);
    expect(t.contingency.high).toBeCloseTo(sub.high * CONTINGENCY.high);
    expect(t.total.high).toBeCloseTo(sub.high * (1 + CONTINGENCY.high));
    expect(t.months).toEqual({ low: 2, high: 3 });
  });

  it("sumItems y el factor de importación", () => {
    expect(sumItems([{ name: "a", low: 1, high: 2, sources: [] }, { name: "b", low: 3, high: 4, sources: [] }])).toEqual({
      low: 4,
      high: 6,
    });
    const s = sumItems(BENCH_KIT);
    expect(benchKitUsd()).toEqual({ low: s.low * IMPORT_FACTOR.low, high: s.high * IMPORT_FACTOR.high });
  });

  it("findProfile falla con un perfil desconocido", () => {
    expect(() => findProfile("nadie")).toThrow("Perfil desconocido");
  });

  it("el total del proyecto real es el documentado en el README", () => {
    const t = projectTotals();
    expect(t.phases).toHaveLength(3);
    expect(Math.round(t.total.low)).toBe(1465);
    expect(Math.round(t.total.high)).toBe(3637);
    expect(t.months).toEqual({ low: 15, high: 18 });
  });
});

describe("formato de moneda", () => {
  it("formatea millones de COP con separador colombiano", () => {
    expect(formatCopMillions(1464.9)).toBe("$1.465 M");
    expect(formatCopMillions(12)).toBe("$12 M");
  });

  it("convierte COP a miles de USD", () => {
    expect(copMillionsToUsdThousands(4, 4000)).toBe(1);
    expect(copMillionsToUsdThousands(1465, DEFAULT_COP_PER_USD)).toBeCloseTo(418.57, 1);
  });

  it.each([0, -1, Number.NaN])("rechaza una tasa inválida (%s)", (rate) => {
    expect(() => copMillionsToUsdThousands(1, rate)).toThrow(RangeError);
  });

  it("formatea miles de USD y pasa a millones desde mil", () => {
    expect(formatUsdThousands(418.6)).toBe("US$419 mil");
    expect(formatUsdThousands(999.4)).toBe("US$999 mil");
    expect(formatUsdThousands(999.6)).toBe("US$1,00 millones");
    expect(formatUsdThousands(1039.2)).toBe("US$1,04 millones");
  });

  it("formatMoney elige la moneda", () => {
    expect(formatMoney(4000, "COP", 4000)).toBe("$4.000 M");
    expect(formatMoney(2000, "USD", 4000)).toBe("US$500 mil");
  });
});
