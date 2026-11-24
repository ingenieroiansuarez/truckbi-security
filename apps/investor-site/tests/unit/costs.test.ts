import { describe, expect, it } from "vitest";
import {
  AUTOMOTIVE_ADDONS,
  BENCH_KIT,
  BILLABLE_HOURS_PER_MONTH,
  CONTINGENCY,
  DEFAULT_COP_PER_USD,
  FIRM_MARGIN,
  IMPORT_FACTOR,
  LAB_EQUIPMENT,
  MVP_PURCHASE,
  NEARSHORE_SENIOR_USD_PER_HOUR,
  PHASES,
  PRESTACIONAL,
  PROFILES,
  SOURCES,
  TEST_PHONES,
  automotiveUnitUsd,
  benchKitUsd,
  extraCop,
  findProfile,
  monthlyBurn,
  mvpPurchaseUsd,
  phaseTotals,
  priceBasisLabel,
  profileRate,
  projectTotals,
  sumItems,
  type Extra,
  type PhaseCost,
  type Profile,
} from "../../src/data/costs";
import {
  RATE_MAX,
  RATE_MIN,
  copMillionsToUsdThousands,
  formatCopMillions,
  formatMoney,
  formatUsdThousands,
  isValidRate,
  parseRate,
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
    expect(() => extraCop(usd, rate)).toThrow(new RangeError("La tasa de cambio debe ser un número positivo y finito"));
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
    expect(sumItems([{ id: "pi5", name: "a", low: 1, high: 2, sources: [] }, { id: "ssd", name: "b", low: 3, high: 4, sources: [] }])).toEqual({
      low: 4,
      high: 6,
    });
    const s = sumItems(BENCH_KIT);
    expect(benchKitUsd()).toEqual({ low: s.low * IMPORT_FACTOR.low, high: s.high * IMPORT_FACTOR.high });
  });

  it("el MVP 1 incluye desarrollo Android y los teléfonos de prueba de las dos apps", () => {
    const f1 = PHASES[0];
    expect(f1?.team).toContainEqual({ profile: "mobile", fte: 1 });
    expect(findProfile("mobile").salary).toEqual(findProfile("fe").salary);
    const phones = f1?.extras.find((e) => e.name.startsWith("Teléfonos Android"));
    expect(phones).toMatchObject({ currency: "USD", low: TEST_PHONES.low, high: TEST_PHONES.high });
    expect(TEST_PHONES).toEqual({ low: 325, high: 725 });
  });

  it("cada pieza de hardware tiene una ilustración propia", () => {
    const ids = [...BENCH_KIT, ...AUTOMOTIVE_ADDONS].map((i) => i.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("la compra del MVP suma kit de banco, unidad del camión, teléfonos y laboratorio", () => {
    expect(MVP_PURCHASE.map((l) => l.id)).toEqual(["bench", "truck", "phones", "lab"]);
    const total = mvpPurchaseUsd();
    const bench = benchKitUsd();
    const unit = automotiveUnitUsd();
    expect(total.low).toBeCloseTo(bench.low + unit.low + TEST_PHONES.low + LAB_EQUIPMENT.low, 6);
    expect(total.high).toBeCloseTo(bench.high + unit.high + TEST_PHONES.high + LAB_EQUIPMENT.high, 6);
    expect(Math.round(total.low)).toBe(3658);
    expect(Math.round(total.high)).toBe(9652);
    expect(mvpPurchaseUsd([{ id: "lab", name: "x", qty: 3, unit: { low: 1, high: 2 }, note: "" }])).toEqual({ low: 3, high: 6 });
    const s = sumItems([...BENCH_KIT.filter((i) => !i.benchOnly), ...AUTOMOTIVE_ADDONS]);
    expect(unit).toEqual({ low: s.low * IMPORT_FACTOR.low, high: s.high * IMPORT_FACTOR.high });
  });

  it("findProfile falla con un perfil desconocido", () => {
    expect(() => findProfile("nadie")).toThrow("Perfil desconocido");
  });

  it("el total del proyecto real es el documentado en el README", () => {
    const t = projectTotals();
    expect(t.phases).toHaveLength(3);
    expect(Math.round(t.total.low)).toBe(1548);
    expect(Math.round(t.total.high)).toBe(3858);
    expect(t.months).toEqual({ low: 15, high: 18 });
  });
});

describe("formato de moneda", () => {
  it("formatea millones de COP con separador colombiano", () => {
    expect(formatCopMillions(1464.9)).toBe("$1.465 M");
    expect(formatCopMillions(1545.84)).toBe("$1.546 M");
    expect(formatCopMillions(12)).toBe("$12 M");
  });

  it("convierte COP a miles de USD", () => {
    expect(copMillionsToUsdThousands(4, 4000)).toBe(1);
    expect(copMillionsToUsdThousands(1465, DEFAULT_COP_PER_USD)).toBeCloseTo(418.57, 1);
  });

  it.each([0, -1, Number.NaN, Number.POSITIVE_INFINITY])("rechaza una tasa inválida (%s)", (rate) => {
    expect(isValidRate(rate)).toBe(false);
    expect(() => copMillionsToUsdThousands(1, rate)).toThrow(new RangeError("La tasa de cambio debe ser un número positivo y finito"));
  });

  it("no esconde montos pequeños: bajo 10 muestra un decimal", () => {
    expect(formatCopMillions(7.5)).toBe("$7,5 M");
    expect(formatCopMillions(9.94)).toBe("$9,9 M");
    expect(formatCopMillions(10.4)).toBe("$10 M");
    expect(formatCopMillions(1234.56)).toBe("$1.235 M");
    expect(formatMoney(1.8, "USD", 4000)).toBe("US$0,5 mil");
    expect(formatMoney(3, "USD", 10000)).toBe("US$0,3 mil");
  });

  it("redondea, no trunca", () => {
    expect(formatCopMillions(1464.6)).toBe("$1.465 M");
    expect(formatUsdThousands(418.6)).toBe("US$419 mil");
  });

  it("formatea miles de USD y pasa a millones desde mil", () => {
    expect(formatUsdThousands(418.6)).toBe("US$419 mil");
    expect(formatUsdThousands(999.4)).toBe("US$999 mil");
    expect(formatUsdThousands(999.6)).toBe("US$1,00 millones");
    expect(formatUsdThousands(1039.2)).toBe("US$1,04 millones");
  });

  it.each([
    ["3500", 3500],
    ["3.500", 3500],
    ["3.505,92", 3505.92],
    ["4012,35", 4012.35],
    ["4012.35", 4012.35],
    [" 4 000 ", 4000],
    ["1000", 1000],
    ["10000", 10000],
    ["10.000", 10000],
  ] as const)("parseRate lee %j como %d", (text, value) => {
    expect(parseRate(text)).toBe(value);
  });

  it.each(["", "abc", "999", "10001", "999.9", "0", "4,0,1", "1.2.3", "3.5e3", "-3500", ",", "."])(
    "parseRate rechaza %j",
    (text) => {
      expect(parseRate(text)).toBeNull();
    },
  );

  it("los límites de la tasa son 1.000 y 10.000", () => {
    expect([RATE_MIN, RATE_MAX]).toEqual([1000, 10000]);
  });

  it("formatMoney elige la moneda", () => {
    expect(formatMoney(4000, "COP", 4000)).toBe("$4.000 M");
    expect(formatMoney(2000, "USD", 4000)).toBe("US$500 mil");
  });
});

describe("datos publicados del modelo", () => {
  // Cada cifra, nota y fuente que ve un inversionista cambia solo a propósito y queda visible en el PR.
  it("coinciden con la instantánea revisada", () => {
    expect({ SOURCES, PROFILES, PHASES, BENCH_KIT, AUTOMOTIVE_ADDONS, PRESTACIONAL, FIRM_MARGIN, IMPORT_FACTOR, MVP_PURCHASE, TEST_PHONES, LAB_EQUIPMENT }).toMatchSnapshot();
  });
});

describe("priceBasisLabel (V-0014-02)", () => {
  it("sin fuente es supuesto, con fuente completa es consultado y con fuente parcial lo dice", () => {
    const base = { id: "pi5", name: "x", low: 1, high: 2 } as const;
    expect(priceBasisLabel({ ...base, sources: [] })).toBe("Supuesto");
    expect(priceBasisLabel({ ...base, sources: ["pi5-canakit"] })).toBe("Precio consultado");
    expect(priceBasisLabel({ ...base, sources: ["pi5-canakit"], partial: true })).toBe("Consultado en parte, el resto es supuesto");
  });
  it("el DC-DC y la cámara con iluminación IR no se muestran como precio consultado", () => {
    const all = [...BENCH_KIT, ...AUTOMOTIVE_ADDONS];
    expect(priceBasisLabel(all.find((i) => i.id === "dcdc")!)).toBe("Consultado en parte, el resto es supuesto");
    expect(priceBasisLabel(all.find((i) => i.id === "camera")!)).toBe("Consultado en parte, el resto es supuesto");
  });
});

describe("unidad para camión (ADV-0014-77, -78 y -80)", () => {
  it("incluye batería de respaldo con BMS y cargador", () => {
    const names = AUTOMOTIVE_ADDONS.map((i) => i.name).join(" | ");
    expect(names).toMatch(/Batería de respaldo/);
    expect(names).toMatch(/BMS/);
    expect(names).toMatch(/cargador/);
  });
  it("no cobra dos gabinetes: la caja de banco queda fuera de la unidad para camión", () => {
    const benchOnly = BENCH_KIT.filter((i) => i.benchOnly).map((i) => i.id);
    expect(benchOnly).toEqual(["bench-case"]);
    const all = [...BENCH_KIT, ...AUTOMOTIVE_ADDONS];
    expect(all.filter((i) => /gabinete/i.test(i.name)).map((i) => i.id)).toEqual(["enclosure"]);
    const withCase = sumItems([...BENCH_KIT, ...AUTOMOTIVE_ADDONS]);
    const caseItem = BENCH_KIT.find((i) => i.id === "bench-case")!;
    expect(automotiveUnitUsd().low).toBeCloseTo((withCase.low - caseItem.low) * IMPORT_FACTOR.low, 6);
    expect(automotiveUnitUsd().high).toBeCloseTo((withCase.high - caseItem.high) * IMPORT_FACTOR.high, 6);
  });
  it("el MVP y la Fase 2 usan el mismo criterio de kits: uno por uso", () => {
    expect(MVP_PURCHASE.find((l) => l.id === "bench")!.note).toMatch(/no incluye repuesto/);
    const f2 = PHASES.find((p) => p.id === "F2")!;
    expect(f2.extras.some((e) => /uno por uso/.test(e.name))).toBe(true);
  });
});
