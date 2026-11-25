import { describe, expect, it } from "vitest";
import {
  BENEFITS,
  BOM,
  COMPARISON,
  COMPARISON_COLUMNS,
  MILESTONES,
  MODULES,
  MVPS,
  PHASES,
  PORTS,
  REPO_FIGURES,
  SCALE_STAGES,
  PILLARS,
  NEVER,
  ARCH_NODES,
  ARCH_LINKS,
  METHOD,
  FLOW,
  INSTALL,
  INBOUND_SIGNED,
  LEVELS,
  NEVER_NOTE,
} from "../../src/data/content";

const ALL = { PHASES, PORTS, MODULES, BOM, REPO_FIGURES, BENEFITS, COMPARISON, COMPARISON_COLUMNS, MVPS, SCALE_STAGES, MILESTONES, PILLARS, NEVER, ARCH_NODES, ARCH_LINKS, METHOD, FLOW, INSTALL, INBOUND_SIGNED, LEVELS, NEVER_NOTE: [NEVER_NOTE] };

describe("contenido del sitio", () => {
  it("hay tres fases en orden con sprints únicos", () => {
    expect(PHASES.map((p) => p.number)).toEqual([1, 2, 3]);
    const ids = PHASES.flatMap((p) => p.sprints.map((s) => s.id));
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("hay exactamente un sprint activo y ninguno hecho después de él", () => {
    const all = PHASES.flatMap((p) => p.sprints);
    const active = all.findIndex((s) => s.status === "active");
    expect(all.filter((s) => s.status === "active")).toHaveLength(1);
    expect(all.slice(active + 1).every((s) => s.status === "pending")).toBe(true);
    expect(all.slice(0, active).every((s) => s.status === "done")).toBe(true);
  });

  it("ningún puerto es de actuación (ADR-0007)", () => {
    const forbidden = /\b(actuat\w*|immobil\w*|inmoviliz\w*|engine|motor|lock|bloque\w*|can_write|jam\w*)\b/i;
    for (const p of PORTS) expect(`${p.port} ${p.role} ${p.physical}`).not.toMatch(forbidden);
  });

  it("ningún texto promete corte de motor, bloqueo de puertas ni escritura CAN", () => {
    // NEVER es la lista de negaciones: se excluye del barrido y se exige que cada frase sea una negación.
    const { NEVER: negations, ...rest } = ALL;
    expect(JSON.stringify(rest)).not.toMatch(/corta(r)? el motor|bloquea(r)? (las )?puertas|escrib(e|ir) en (el )?(bus )?CAN/i);
    for (const n of negations) expect(n).toMatch(/^No /);
  });

  it("cada cifra del repo cita su fuente", () => {
    for (const f of REPO_FIGURES) expect(f.source.length).toBeGreaterThan(0);
  });

  it("hay tres MVP, uno por fase y en orden", () => {
    expect(MVPS.map((m) => [m.id, m.phase])).toEqual([
      ["MVP 1", 1],
      ["MVP 2", 2],
      ["MVP 3", 3],
    ]);
    for (const m of MVPS) expect(m.deliverables.length).toBeGreaterThan(0);
  });

  it("el MVP 1 tiene las dos apps Android, en módulos, sprints y entregables (decisión de ian, 2026-11-24)", () => {
    const mvp1 = MVPS[0]?.deliverables.join(" ") ?? "";
    expect(mvp1).toContain("App Android del operador");
    expect(mvp1).toContain("App Android del conductor");
    expect(MODULES.filter((m) => m.name.startsWith("App Android")).map((m) => m.sprint)).toEqual(["7B", "7B"]);
    expect(PHASES[0]?.sprints.some((s) => s.id === "7B")).toBe(true);
  });

  it("regla 3: la app del conductor nunca cierra incidentes, y ningún texto se lo atribuye", () => {
    const driver = MODULES.find((m) => m.name === "App Android del conductor");
    expect(driver?.what).toMatch(/no puede cerrar/i);
    expect(JSON.stringify(ALL)).not.toMatch(/conductor (puede )?cierra|conductor cerrar[aá]/i);
  });

  it("la comparación solo usa los tres valores y Guardian cumple todas las filas de su diseño", () => {
    expect(COMPARISON_COLUMNS.map((c) => c.id)).toEqual(["tracker", "immobilizer", "dashcam", "guardian"]);
    for (const r of COMPARISON) {
      for (const c of COMPARISON_COLUMNS) expect(["yes", "no", "varies"]).toContain(r[c.id]);
      expect(r.guardian).toBe("yes");
    }
  });

  it("los hitos fusionados tienen fecha ISO y los demás están en revisión", () => {
    for (const m of MILESTONES) expect(m.date).toMatch(/^(\d{4}-\d{2}-\d{2}|En revisión)$/);
    expect(BENEFITS.length).toBeGreaterThan(0);
    expect(SCALE_STAGES.map((s) => s.trucks)).toEqual(["5 a 50", "50 a 250", "250 a 1.000"]);
  });

  it("la BOM cubre los cuatro grupos", () => {
    expect(new Set(BOM.map((b) => b.group))).toEqual(new Set(["computo", "sensado", "seguridad", "energia"]));
  });
});

describe("reglas que el texto no puede perder", () => {
  it("lo que Guardian nunca hace cubre las reglas 1 a 3 de CLAUDE.md", () => {
    const text = NEVER.join(" ");
    expect(text).toContain("No corta el motor ni inhibe el arranque.");
    expect(text).toContain("No escribe en el bus CAN ni envía órdenes al Teltonika.");
    expect(text).toContain("No llama robo a una pérdida de señal");
    expect(text).toContain("No deja que el conductor cierre un incidente");
  });

  it("la arquitectura tiene un enlace menos que piezas: la cadena va en una sola dirección", () => {
    expect(ARCH_LINKS).toHaveLength(ARCH_NODES.length - 1);
    expect(ARCH_NODES.map((n) => n.kicker)).toEqual(["El camión", "Guardian en cabina", "Nube", "Operador humano"]);
  });
});

describe("texto publicado", () => {
  // El sitio es para inversionistas: cualquier cambio de contenido debe ser intencional y verse en el PR.
  it("coincide con la instantánea revisada", () => {
    expect(ALL).toMatchSnapshot();
  });
});
