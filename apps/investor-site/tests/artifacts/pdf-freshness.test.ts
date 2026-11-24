import { describe, expect, it } from "vitest";
import { DOCUMENTS } from "../../src/data/documents";
import { STAMP_PATHS, stampOf } from "../../src/lib/doc-stamp";
import saved from "../../public/documentos/stamp.json";

// Revisa un artefacto versionado (los PDF), no la lógica: por eso no corre dentro de Stryker, donde las fuentes
// están instrumentadas y su huella cambia. Corre en `pnpm test` y en CI.

/** Las mismas fuentes que lee scripts/stamp-files.mjs, cargadas por Vite como texto. */
const SOURCES = {
  ...import.meta.glob("../../src/data/**/*", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../../src/lib/format.ts", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../../src/components/doc/**/*", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../../src/pages/documentos/**/*", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../../src/layouts/DocLayout.astro", { query: "?raw", import: "default", eager: true }),
} as Record<string, string>;

describe("documentos descargables", () => {
  it("los PDF publicados se generaron con las fuentes actuales (si falla: pnpm docs:pdf)", () => {
    const files = Object.entries(SOURCES).map(([path, text]) => ({ path: path.replace("../../", ""), text }));
    // Que la lista de arriba cubra exactamente STAMP_PATHS: si se agrega una ruta, este test obliga a cargarla.
    for (const root of STAMP_PATHS) expect(files.some((f) => f.path === root || f.path.startsWith(`${root}/`))).toBe(true);
    expect(saved.documents).toEqual(DOCUMENTS.map((d) => d.slug));
    expect(saved.stamp).toBe(stampOf(files));
  });
});
