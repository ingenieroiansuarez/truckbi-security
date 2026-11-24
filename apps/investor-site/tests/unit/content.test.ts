import { describe, expect, it } from "vitest";
import { BOM, MODULES, PHASES, PORTS, REPO_FIGURES } from "../../src/data/content";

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
    const text = JSON.stringify({ PHASES, PORTS, MODULES, BOM, REPO_FIGURES });
    expect(text).not.toMatch(/corta(r)? el motor|bloquea(r)? (las )?puertas|escrib(e|ir) en (el )?(bus )?CAN/i);
  });

  it("cada cifra del repo cita su fuente", () => {
    for (const f of REPO_FIGURES) expect(f.source.length).toBeGreaterThan(0);
  });

  it("la BOM cubre los cuatro grupos", () => {
    expect(new Set(BOM.map((b) => b.group))).toEqual(new Set(["computo", "sensado", "seguridad", "energia"]));
  });
});

describe("texto publicado", () => {
  // El sitio es para inversionistas: cualquier cambio de contenido debe ser intencional y verse en el PR.
  it("coincide con la instantánea revisada", () => {
    expect({ PHASES, PORTS, MODULES, BOM, REPO_FIGURES }).toMatchSnapshot();
  });
});
