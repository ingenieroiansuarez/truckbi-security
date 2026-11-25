import { describe, expect, it } from "vitest";
import { REPO_FIGURES } from "../../src/data/content";

// Compara una cifra del sitio con la documentación del repositorio. Como el test de los PDF, revisa archivos fuera de la
// app y no corre dentro de Stryker, cuya copia de trabajo solo tiene la app.
const ADRS = import.meta.glob("../../../../docs/arquitectura/adr/0*.md", { query: "?raw", import: "default", eager: true });

describe("cifras del avance", () => {
  it("el número de decisiones de arquitectura es el de docs/arquitectura/adr (ADV-0014-103)", () => {
    const adr = REPO_FIGURES.find((f) => f.label === "decisiones de arquitectura registradas");
    expect(Object.keys(ADRS).length).toBeGreaterThan(0);
    expect(adr?.value).toBe(String(Object.keys(ADRS).length));
  });
});
