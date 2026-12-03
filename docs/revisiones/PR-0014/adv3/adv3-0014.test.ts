import { describe, expect, it } from "vitest";
import { chapterProgress, shotAt } from "../../src/lib/journey";

/**
 * ADV-0014-94: copia literal del ajuste de monotonía de measureAnchors (src/components/JourneyScene.tsx).
 * measureAnchors no se exporta ni entra en cobertura; aquí se reproduce su expresión tal cual.
 */
const clampLikeMeasureAnchors = (raw: number[]) => raw.map((v, i, all) => (i === 0 ? 0 : Math.max(v, all[i - 1]! + 1)));

describe("ADV-0014-94: el ajuste de measureAnchors no deja las anclas crecientes", () => {
  it("dos anclas seguidas por debajo de la anterior siguen desordenadas", () => {
    const out = clampLikeMeasureAnchors([0, 500, 100, 50, 900]);
    // `all` es el arreglo sin ajustar: el cuarto valor se compara con 100, no con 501.
    expect(out).toEqual([0, 500, 501, 101, 900]);
    const increasing = out.every((v, i) => i === 0 || v > out[i - 1]!);
    expect(increasing, "el comentario de measureAnchors promete anclas crecientes").toBe(true);
  });
  it("con esas anclas, chapterProgress salta de toma hacia atrás al avanzar el scroll", () => {
    const anchors = clampLikeMeasureAnchors([0, 500, 100, 50, 900]);
    expect(chapterProgress(anchors, 400).index).toBe(0);
    expect(chapterProgress(anchors, 520).index).toBe(3); // salta las tomas 1 y 2
  });
});

describe("ADV-0014-95: shotAt sin tomas", () => {
  it("lanza TypeError en lugar de devolver algo definido", () => {
    expect(() => shotAt([], 0, 0)).not.toThrow();
  });
});
