// Tests del verificador independiente de PR-0014. Fuera del repo; se copian un momento a
// apps/investor-site/tests/unit/ para correrlos y se borran después.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  INITIAL_STATE,
  step,
  type Security,
  type SimAction,
  type SimState,
} from "../../src/lib/guardian-sim";
import {
  PHASES,
  findProfile,
  extraCop,
  phaseTotals,
  projectTotals,
  profileRate,
  benchKitUsd,
  automotiveUnitUsd,
  BENCH_KIT,
  BILLABLE_HOURS_PER_MONTH,
  NEARSHORE_SENIOR_USD_PER_HOUR,
  DEFAULT_COP_PER_USD,
} from "../../src/data/costs";
import {
  copMillionsToUsdThousands,
  formatMoney,
  formatUsdThousands,
  parseRate,
} from "../../src/lib/format";

const ALL: readonly SimAction[] = [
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
const run = (a: readonly SimAction[], s: SimState = INITIAL_STATE) => a.reduce((x, y) => step(x, y).state, s);

/** Todos los estados alcanzables (búsqueda en anchura, sin límite: el espacio es finito). */
function reachable(): { states: SimState[]; paths: Map<string, SimAction[]> } {
  const key = (s: SimState) => JSON.stringify(s);
  const paths = new Map<string, SimAction[]>([[key(INITIAL_STATE), []]]);
  const queue: SimState[] = [INITIAL_STATE];
  const states: SimState[] = [];
  while (queue.length > 0) {
    const s = queue.shift()!;
    states.push(s);
    for (const a of ALL) {
      const n = step(s, a).state;
      if (!paths.has(key(n))) {
        paths.set(key(n), [...paths.get(key(s))!, a]);
        queue.push(n);
      }
    }
  }
  return { states, paths };
}
const { states: REACHABLE, paths: PATHS } = reachable();
const pathOf = (s: SimState) => PATHS.get(JSON.stringify(s))!.join(" > ");

// Copia de rules.py _ALLOWED (packages/domain/src/guardian_domain/rules.py), fuente de verdad.
const ALLOWED: Record<string, readonly string[]> = {
  "NORMAL>SUSPICIOUS": ["R-003"],
  "NORMAL>ALERT": ["R-002", "R-004", "R-005"],
  "NORMAL>INCIDENT": ["R-001"],
  "SUSPICIOUS>NORMAL": ["R-006"],
  "SUSPICIOUS>ALERT": ["R-002", "R-004", "R-005"],
  "SUSPICIOUS>INCIDENT": ["R-001"],
  "ALERT>INCIDENT": ["R-001"],
  "ALERT>RECOVERY": ["R-007"],
  "INCIDENT>RECOVERY": ["R-007"],
  "RECOVERY>NORMAL": ["R-008", "R-009"],
  "RECOVERY>ALERT": ["R-002", "R-004", "R-005"],
  "RECOVERY>INCIDENT": ["R-001"],
};

describe("espacio de estados de la demostración", () => {
  it("es finito y no trivial", () => {
    expect(REACHABLE.length).toBeGreaterThan(20);
  });
});

describe("ADV-0014-01 / -51: una acción de señal cambia solo cellular/gnss, desde todo estado alcanzable", () => {
  it("nunca cambia seguridad, incidente, evidencia, energía ni conductor", () => {
    const bad: string[] = [];
    for (const s of REACHABLE) {
      for (const a of SIGNAL) {
        const n = step(s, a).state;
        const { cellular: _c1, gnss: _g1, ...restBefore } = s;
        const { cellular: _c2, gnss: _g2, ...restAfter } = n;
        if (JSON.stringify(restBefore) !== JSON.stringify(restAfter)) bad.push(`${pathOf(s)} > ${a}`);
      }
    }
    expect(bad).toEqual([]);
  });
  it("el caso original: corte de energía y luego GNSS perdido", () => {
    const before = run(["power_main_lost"]);
    expect(step(before, "gnss_lost").state.security).toBe(before.security);
    const att = run(["driver_authenticated", "power_main_lost"]);
    expect(step(att, "cellular_lost").state.security).toBe(att.security);
  });
  it("solo con acciones de señal, desde el inicio, nunca sale de NORMAL (6 pasos)", () => {
    const seqs: SimAction[][] = [[]];
    for (let d = 0; d < 6; d++) {
      for (const seq of seqs.splice(0)) for (const a of SIGNAL) seqs.push([...seq, a]);
      for (const seq of seqs) expect(run(seq).security).toBe("NORMAL");
    }
  });
});

describe("ADV-0014-02 / -52: R-005 y R-003", () => {
  it("corte desatendido con señal completa: ALERT con incidente power_cut", () => {
    const s = step(INITIAL_STATE, "power_main_lost").state;
    expect(s.security).toBe("ALERT");
    expect(s.incident).toBe("power_cut");
  });
  it("corte con conductor autenticado: SUSPICIOUS (R-003), sin incidente", () => {
    const s = run(["driver_authenticated", "power_main_lost"]);
    expect(s.security).toBe("SUSPICIOUS");
    expect(s.incident).toBeNull();
  });
  it("el resultado no depende de la señal", () => {
    for (const pre of [[], ["cellular_lost"], ["cellular_lost", "gnss_lost"]] as SimAction[][]) {
      expect(run([...pre, "power_main_lost"]).security).toBe("ALERT");
      expect(run(["driver_authenticated", ...pre, "power_main_lost"]).security).toBe("SUSPICIOUS");
    }
  });
});

describe("ADV-0014-03 / -53: el operador no cierra lo que no es un incidente abierto", () => {
  it("operator_close desde NORMAL, SUSPICIOUS o RECOVERY no cambia el estado", () => {
    const bad: string[] = [];
    for (const s of REACHABLE) {
      if (s.security === "ALERT" || s.security === "INCIDENT") continue;
      const n = step(s, "operator_close").state;
      if (JSON.stringify(n) !== JSON.stringify(s)) bad.push(pathOf(s));
    }
    expect(bad).toEqual([]);
  });
  it("RECOVERY, ALERT e INCIDENT siempre tienen incidente; NORMAL y SUSPICIOUS nunca", () => {
    const bad: string[] = [];
    for (const s of REACHABLE) {
      const needs = s.security === "RECOVERY" || s.security === "ALERT" || s.security === "INCIDENT";
      if (needs !== (s.incident !== null)) bad.push(`${s.security}/${s.incident}: ${pathOf(s)}`);
    }
    expect(bad).toEqual([]);
  });
  it("reproducción equivalente: SUSPICIOUS atendido y cierre del operador", () => {
    const s = run(["driver_authenticated", "power_main_lost"]);
    expect(s.security).toBe("SUSPICIOUS");
    const r = step(s, "operator_close");
    expect(r.state).toEqual(s);
    expect(r.entry.outcome).not.toMatch(/cerrado/);
  });
});

describe("ADV-0014-04: pánico sin enlace celular", () => {
  it("no afirma que el operador reciba el aviso", () => {
    for (const pre of [["cellular_lost"], ["cellular_lost", "gnss_lost"]] as SimAction[][]) {
      const out = step(run(pre), "panic_pressed").entry.outcome;
      expect(out).not.toMatch(/operador recibe/);
      expect(out).toMatch(/guardado en el camión/);
    }
  });
});

describe("ADV-0014-54: RECOVERY", () => {
  const recovery = () => run(["panic_pressed", "operator_close"]);
  it("puerta desatendida en RECOVERY abre un incidente de entrada no autorizada", () => {
    const s = step(recovery(), "door_opened").state;
    expect(s.security).toBe("ALERT");
    expect(s.incident).toBe("unauthorized_entry");
  });
  it("corte desatendido en RECOVERY abre un incidente power_cut y la confirmación no lo borra", () => {
    const s = run(["power_main_lost", "operator_confirm"], recovery());
    expect(s.security).toBe("ALERT");
    expect(s.incident).toBe("power_cut");
    expect(s.evidence).toContain("power_main_lost");
  });
  it("la evidencia llegada en RECOVERY no se pierde en silencio al confirmar", () => {
    const rec = run(["driver_authenticated", "panic_pressed", "operator_close", "power_main_lost"]);
    expect(rec.security).toBe("RECOVERY");
    expect(rec.evidence).toEqual(["power_main_lost"]);
    const after = step(rec, "operator_confirm").state;
    expect(after.evidence).toEqual(["power_main_lost"]);
  });
});

describe("V-0014-01: toda transición de seguridad está permitida por rules.py y la cita la regla que la permite", () => {
  it("ninguna transición prohibida desde ningún estado alcanzable", () => {
    const bad: string[] = [];
    for (const s of REACHABLE) {
      for (const a of ALL) {
        const r = step(s, a);
        const from: Security = s.security;
        const to: Security = r.state.security;
        if (from === to) continue;
        const allowed = ALLOWED[`${from}>${to}`];
        if (!allowed) {
          bad.push(`PROHIBIDA ${from}->${to} por ${a} (regla citada: "${r.entry.rule}") tras ${pathOf(s)}`);
        } else if (!allowed.some((id) => r.entry.rule.includes(id))) {
          bad.push(`${from}->${to} por ${a} cita "${r.entry.rule}", permitidas ${allowed.join(",")}`);
        }
      }
    }
    expect([...new Set(bad)]).toEqual([]);
  });
  it("caso mínimo: R-008 con evidencia vigente lleva a NORMAL, como el reducer real", () => {
    const rec = run(["driver_authenticated", "panic_pressed", "operator_close", "power_main_lost"]);
    expect(step(rec, "operator_confirm").state.security).toBe("NORMAL");
  });
});

describe("INV-03 / ADR-0010 regla 5 en la demostración", () => {
  it("ninguna acción del conductor ni de señal saca de ALERT o INCIDENT", () => {
    const nonOperator = ALL.filter((a) => a !== "operator_close" && a !== "operator_confirm");
    const bad: string[] = [];
    for (const s of REACHABLE) {
      if (s.security !== "ALERT" && s.security !== "INCIDENT") continue;
      for (const a of nonOperator) {
        const to = step(s, a).state.security;
        if (to !== "ALERT" && to !== "INCIDENT") bad.push(`${pathOf(s)} > ${a} -> ${to}`);
      }
    }
    expect(bad).toEqual([]);
  });
  it("sin enlace celular, las acciones del operador no cambian nada", () => {
    for (const s of REACHABLE.filter((x) => !x.cellular)) {
      expect(step(s, "operator_close").state).toEqual(s);
      expect(step(s, "operator_confirm").state).toEqual(s);
    }
  });
  it("driver_requests_close nunca cambia el estado", () => {
    for (const s of REACHABLE) expect(step(s, "driver_requests_close").state).toEqual(s);
  });
});

describe("ADV-0014-55: formato de moneda y tasa", () => {
  it("montos pequeños no se muestran como US$0", () => {
    expect(formatMoney(1.8, "USD", 4000)).toBe("US$0,5 mil");
    expect(formatMoney(1.8, "USD", 3500)).not.toBe("US$0 mil");
  });
  it("ninguna fila del modelo se muestra como US$0 mil o $0 M con cualquier tasa válida", () => {
    const bad: string[] = [];
    for (let rate = 1000; rate <= 10000; rate += 250) {
      for (const p of PHASES) {
        for (const e of p.extras) {
          const c = extraCop(e, rate);
          for (const v of [c.low, c.high]) {
            for (const cur of ["USD", "COP"] as const) {
              const f = formatMoney(v, cur, rate);
              if (/^(US)?\$0 (mil|M)$/.test(f)) bad.push(`${p.id} ${e.name} ${rate} ${cur} ${f}`);
            }
          }
        }
      }
    }
    expect(bad).toEqual([]);
  });
  it("tasas no finitas o no positivas lanzan RangeError", () => {
    for (const r of [Number.POSITIVE_INFINITY, Number.NaN, 0, -1]) {
      expect(() => copMillionsToUsdThousands(1, r)).toThrow(RangeError);
    }
  });
  it("el paso a millones es coherente alrededor de 1.000", () => {
    expect(formatUsdThousands(999.4)).toBe("US$999 mil");
    expect(formatUsdThousands(999.6)).toBe("US$1,00 millones");
  });
});

describe("ADV-0014-57: parseRate", () => {
  it.each([
    ["999", null],
    ["1000", 1000],
    ["1.000", 1000],
    ["10000", 10000],
    ["10.000", 10000],
    ["10001", null],
    ["10.001", null],
    ["999.9", null],
    ["999,9", null],
    ["3.505,92", 3505.92],
    ["4012,35", 4012.35],
    ["4012.35", 4012.35],
    ["4200.50", 4200.5],
    ["4.012.35", null],
    ["4,012.35", null],
    ["1,2,3", null],
    ["", null],
    ["abc", null],
    ["1e3", null],
    ["-3500", null],
    ["3500.", null],
    [",5", null],
  ])("parseRate(%j) = %j", (text, expected) => {
    expect(parseRate(text)).toBe(expected);
  });
});

describe("ADV-0014-06 / -58: los rubros en USD siguen la tasa", () => {
  it("en USD, cada rubro cotizado en dólares muestra su valor en dólares con cualquier tasa", () => {
    const bad: string[] = [];
    for (const rate of [1000, 2000, 3500, 5000, 10000]) {
      for (const p of PHASES) {
        for (const e of p.extras.filter((x) => x.currency === "USD")) {
          const c = extraCop(e, rate);
          const shown = formatMoney(c.low, "USD", rate);
          if (shown !== formatUsdThousands(e.low / 1000)) bad.push(`${e.name} @${rate}: ${shown}`);
        }
      }
    }
    expect(bad).toEqual([]);
  });
  it("en COP, el hardware importado se encarece al subir la tasa", () => {
    const kit = PHASES[1]!.extras.find((e) => e.name.startsWith("Tres kits"))!;
    expect(extraCop(kit, 5000).low).toBeGreaterThan(extraCop(kit, 3500).low);
    expect(projectTotals(5000).total.low).toBeGreaterThan(projectTotals(3500).total.low);
  });
});

describe("ADV-0014-56 (adaptado a la API actual): filas redondeadas frente al total", () => {
  it("por fase, la suma de filas redondeadas es igual al total redondeado (COP, tasa por defecto)", () => {
    const bad: string[] = [];
    for (const phase of PHASES) {
      const t = phaseTotals(phase);
      for (const k of ["low", "high"] as const) {
        const months = k === "low" ? phase.months[0] : phase.months[1];
        const rows = [
          ...phase.team.map((s) => Math.round(s.fte * profileRate(findProfile(s.profile))[k] * months)),
          ...phase.extras.map((e) => Math.round(extraCop(e, DEFAULT_COP_PER_USD)[k])),
        ];
        const sum = rows.reduce((a, b) => a + b, 0);
        if (sum !== Math.round(t.total[k])) bad.push(`${phase.id}.${k}: filas=${sum} total=${Math.round(t.total[k])}`);
      }
    }
    expect(bad).toEqual([]);
  });
});

describe("modelo de costos frente a su README y a sus fuentes", () => {
  const readme = readFileSync(new URL("../../README.md", import.meta.url), "utf8");
  it("el total del README coincide con el código", () => {
    const t = projectTotals();
    const fmt = (n: number) => Math.round(n).toLocaleString("es-CO");
    expect(readme).toContain(fmt(t.total.low));
    expect(readme).toContain(fmt(t.total.high));
  });
  it("kit puesto en Colombia: USD 560 a 1.106 como dice el README", () => {
    const k = benchKitUsd();
    expect(Math.round(k.low)).toBe(560);
    expect(Math.round(k.high)).toBe(1106);
    expect(automotiveUnitUsd().low).toBeGreaterThan(k.low);
  });
  it("la tarifa alta del software sénior cae dentro de las tarifas nearshore publicadas", () => {
    const usdHour = (profileRate(findProfile("sw")).high * 1e6) / DEFAULT_COP_PER_USD / BILLABLE_HOURS_PER_MONTH;
    expect(usdHour).toBeGreaterThanOrEqual(NEARSHORE_SENIOR_USD_PER_HOUR.low);
    expect(usdHour).toBeLessThanOrEqual(NEARSHORE_SENIOR_USD_PER_HOUR.high);
  });
  it("informativo: parte del kit de banco sin fuente (supuesto) frente a la fila que muestra fuentes", () => {
    const sum = (f: (i: (typeof BENCH_KIT)[number]) => boolean, k: "low" | "high") =>
      BENCH_KIT.filter(f).reduce((a, i) => a + i[k], 0);
    const shareLow = sum((i) => i.sources.length === 0, "low") / sum(() => true, "low");
    const shareHigh = sum((i) => i.sources.length === 0, "high") / sum(() => true, "high");
    console.log(`kit: supuesto sin fuente = ${(shareLow * 100).toFixed(0)} % (bajo), ${(shareHigh * 100).toFixed(0)} % (alto)`);
    const kitRow = PHASES[1]!.extras.find((e) => e.name.startsWith("Tres kits"))!;
    // La fila publica tres fuentes y ninguna marca de supuesto, aunque una parte del costo es supuesto.
    expect(kitRow.sources.length).toBeGreaterThan(0);
    expect(shareLow).toBeGreaterThan(0.25);
  });
});
