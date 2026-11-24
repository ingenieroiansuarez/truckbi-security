import { describe, expect, it } from "vitest";
import { COMPARISON, NEVER, REPO_FIGURES } from "../../src/data/content";
import { COST_ASSUMPTIONS, COST_EXCLUSIONS, mvpPurchaseUsd, projectTotals } from "../../src/data/costs";
import { DOCUMENTS, pdfPath, printPath } from "../../src/data/documents";
import { highlightFor, highlights, onlyGuardian } from "../../src/data/highlights";
import { cyrb53, stampOf } from "../../src/lib/doc-stamp";
import { easeOutCubic, figureAt, formatFigure, parseFigure } from "../../src/lib/figures";
import { formatCopMillions } from "../../src/lib/format";


describe("cifras que cuentan", () => {
  it("separa prefijo, valor y sufijo en formato colombiano", () => {
    expect(parseFigure("US$3.658")).toEqual({ prefix: "US$", value: 3658, decimals: 0, suffix: "" });
    expect(parseFigure("$1.548 M")).toEqual({ prefix: "$", value: 1548, decimals: 0, suffix: " M" });
    expect(parseFigure("4 de 26")).toEqual({ prefix: "", value: 4, decimals: 0, suffix: " de 26" });
    expect(parseFigure("$7,5 M")).toEqual({ prefix: "$", value: 7.5, decimals: 1, suffix: " M" });
    expect(parseFigure("100 %")).toEqual({ prefix: "", value: 100, decimals: 0, suffix: " %" });
    expect(parseFigure("1.234.567")).toEqual({ prefix: "", value: 1234567, decimals: 0, suffix: "" });
    expect(parseFigure("sin número")).toBeNull();
  });

  it("vuelve a escribir la cifra igual que el original", () => {
    for (const text of ["US$3.658", "$1.548 M", "4 de 26", "$7,5 M", "100 %", "4.023", "0"]) {
      const parts = parseFigure(text);
      expect(parts).not.toBeNull();
      if (parts) expect(formatFigure(parts, parts.value)).toBe(text);
    }
  });

  it("la curva sale rápido, frena al final y se recorta a [0, 1]", () => {
    expect(easeOutCubic(0)).toBe(0);
    expect(easeOutCubic(1)).toBe(1);
    expect(easeOutCubic(0.5)).toBeCloseTo(0.875);
    expect(easeOutCubic(-1)).toBe(0);
    expect(easeOutCubic(2)).toBe(1);
  });

  it("cuenta desde cero y termina exactamente en la cifra real", () => {
    const parts = parseFigure("US$3.658");
    if (!parts) throw new Error("sin cifra");
    expect(figureAt(parts, 0)).toBe("US$0");
    expect(figureAt(parts, 0.5)).toBe("US$3.201");
    expect(figureAt(parts, 1)).toBe("US$3.658");
    expect(figureAt(parts, 3)).toBe("US$3.658");
    const dec = parseFigure("$7,5 M");
    if (!dec) throw new Error("sin cifra");
    expect(figureAt(dec, 0.5)).toBe("$6,6 M");
  });
});

describe("la cifra de cada capítulo sale de los datos", () => {
  const list = highlights();

  it("hay una por capítulo, en el orden de la página", () => {
    expect(list.map((h) => h.section)).toEqual(["que-es", "beneficios", "diferencia", "arquitectura", "construccion", "presupuesto-hardware", "costos", "roadmap", "mvp", "avance"]);
  });

  it("los montos coinciden con los del presupuesto", () => {
    const p = mvpPurchaseUsd();
    const t = projectTotals();
    expect(highlightFor("presupuesto-hardware")).toMatchObject({ from: `US$${Math.round(p.low).toLocaleString("es-CO")}`, to: `US$${Math.round(p.high).toLocaleString("es-CO")}` });
    expect(highlightFor("costos")).toMatchObject({ from: formatCopMillions(t.total.low), to: formatCopMillions(t.total.high) });
    expect(highlightFor("roadmap")).toMatchObject({ from: "15", to: "18 meses" });
    expect(highlightFor("mvp").from).toBe("4 de 26");
    expect(highlightFor("avance").from).toBe(REPO_FIGURES[0]?.value);
    expect(highlightFor("que-es").label).toContain(`${NEVER.length} cosas`);
  });

  it("solo cuenta las capacidades que ninguna otra categoría cubre por completo", () => {
    expect(onlyGuardian()).toBe(5);
    expect(highlightFor("diferencia").label).toContain(`${COMPARISON.length} capacidades`);
    const row = { feature: "x", tracker: "no", immobilizer: "no", dashcam: "no", guardian: "yes" } as const;
    expect(onlyGuardian([row])).toBe(1);
    expect(onlyGuardian([{ ...row, guardian: "varies" }])).toBe(0);
    expect(onlyGuardian([{ ...row, tracker: "yes" }])).toBe(0);
    expect(onlyGuardian([{ ...row, immobilizer: "yes" }])).toBe(0);
    expect(onlyGuardian([{ ...row, dashcam: "yes" }])).toBe(0);
  });

  it("falla con claridad si falta un dato", () => {
    expect(() => highlightFor("no-existe")).toThrow("Sección sin cifra: no-existe");
    expect(() => highlights([])).toThrow("Falta la cifra de tests del repositorio");
  });
});

describe("texto publicado de los documentos y las cifras", () => {
  // Cada título y rótulo que ve un inversionista cambia solo a propósito, como en content.test.ts.
  it("coincide con la instantánea revisada", () => {
    expect({ DOCUMENTS, highlights: highlights() }).toMatchSnapshot();
  });
});

describe("documentos descargables", () => {
  it("cinco documentos con rutas propias; el dossier lo trae todo", () => {
    expect(DOCUMENTS.map((d) => d.slug)).toEqual(["dossier-completo", "resumen-ejecutivo", "presupuesto", "roadmap", "arquitectura-y-seguridad"]);
    const all = new Set(DOCUMENTS.slice(1).flatMap((d) => d.parts));
    expect(new Set(DOCUMENTS[0]?.parts)).toEqual(all);
    const doc = DOCUMENTS[2];
    if (!doc) throw new Error("falta el documento");
    expect(pdfPath(doc)).toBe("/documentos/presupuesto.pdf");
    expect(printPath(doc)).toBe("/documentos/presupuesto");
  });

  it("los supuestos y exclusiones del presupuesto se publican completos", () => {
    expect(COST_ASSUMPTIONS).toHaveLength(6);
    expect(COST_EXCLUSIONS[0]).toBe("IVA del 19 % sobre servicios.");
  });

  it("la huella no depende del orden ni del fin de línea, y cambia con el contenido", () => {
    const a = { path: "a.ts", text: "x\r\ny" };
    const b = { path: "b.ts", text: "z" };
    expect(stampOf([a, b])).toBe(stampOf([b, { path: "a.ts", text: "x\ny" }]));
    expect(stampOf([a, b])).not.toBe(stampOf([a, { path: "b.ts", text: "zz" }]));
    expect(stampOf([{ path: "c\\d.ts", text: "" }])).toBe(stampOf([{ path: "c/d.ts", text: "" }]));
    expect(stampOf([a, a])).toBe(stampOf([a, a]));
    expect(cyrb53("")).toMatch(/^[0-9a-f]{14}$/);
    expect(cyrb53("a")).not.toBe(cyrb53("b"));
    expect(cyrb53("a", 1)).not.toBe(cyrb53("a"));
    expect(cyrb53("hola")).toBe(cyrb53("hola"));
  });

  it("la huella es estable entre versiones: valores fijados", () => {
    // Si cambian, los stamp.json publicados dejan de coincidir aunque los PDF estén al día.
    expect(cyrb53("")).toMatchSnapshot();
    expect(cyrb53("Guardian nunca corta el motor")).toMatchSnapshot();
    expect(cyrb53("Guardian nunca corta el motor", 7)).toMatchSnapshot();
    const files = [
      { path: "src/data/b.ts", text: "dos" },
      { path: "src/data/a.ts", text: "uno" },
      { path: "src/data/c.ts", text: "tres" },
      { path: "src/data/a.ts", text: "uno" },
    ];
    expect(stampOf(files)).toMatchSnapshot();
    expect(stampOf([...files].reverse())).toBe(stampOf(files));
  });
});
