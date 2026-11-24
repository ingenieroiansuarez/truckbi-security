import { describe, expect, it } from "vitest";
import { SHOTS, chapterProgress, clamp01, lerp, monotonicAnchors, shotAt, smoothstep, type Shot } from "../../src/lib/journey";
import { SECTIONS } from "../e2e/support/sections";

describe("clamp01", () => {
  it("deja pasar valores dentro del rango y recorta los de afuera", () => {
    expect(clamp01(0.3)).toBe(0.3);
    expect(clamp01(-0.5)).toBe(0);
    expect(clamp01(1.7)).toBe(1);
    expect(clamp01(0)).toBe(0);
    expect(clamp01(1)).toBe(1);
  });
});

describe("smoothstep", () => {
  it("vale 0, 0,5 y 1 en los extremos y el centro", () => {
    expect(smoothstep(0)).toBe(0);
    expect(smoothstep(0.5)).toBe(0.5);
    expect(smoothstep(1)).toBe(1);
  });
  it("arranca más lento que una recta y recorta fuera del rango", () => {
    expect(smoothstep(0.25)).toBeCloseTo(0.15625, 10);
    expect(smoothstep(0.75)).toBeCloseTo(0.84375, 10);
    expect(smoothstep(-3)).toBe(0);
    expect(smoothstep(4)).toBe(1);
  });
});

describe("lerp", () => {
  it("interpola entre dos valores", () => {
    expect(lerp(2, 10, 0)).toBe(2);
    expect(lerp(2, 10, 1)).toBe(10);
    expect(lerp(2, 10, 0.25)).toBe(4);
  });
});

describe("chapterProgress", () => {
  const anchors = [0, 100, 300, 300, 600];

  it("sin anclas se queda en la primera toma", () => {
    expect(chapterProgress([], 50)).toEqual({ index: 0, t: 0 });
  });
  it("antes de la primera ancla y justo en ella está en la toma 0", () => {
    expect(chapterProgress(anchors, -20)).toEqual({ index: 0, t: 0 });
    expect(chapterProgress(anchors, 0)).toEqual({ index: 0, t: 0 });
  });
  it("después de la última ancla y justo en ella está en la última toma", () => {
    expect(chapterProgress(anchors, 600)).toEqual({ index: 4, t: 0 });
    expect(chapterProgress(anchors, 9000)).toEqual({ index: 4, t: 0 });
  });
  it("entre dos anclas devuelve la fracción recorrida", () => {
    expect(chapterProgress(anchors, 50)).toEqual({ index: 0, t: 0.5 });
    expect(chapterProgress(anchors, 100)).toEqual({ index: 1, t: 0 });
    expect(chapterProgress(anchors, 250)).toEqual({ index: 1, t: 0.75 });
    expect(chapterProgress(anchors, 450)).toEqual({ index: 3, t: 0.5 });
  });
  it("salta las anclas repetidas en lugar de dividir por cero", () => {
    expect(chapterProgress(anchors, 300)).toEqual({ index: 3, t: 0 });
  });
  it("con anclas desordenadas o repetidas no produce NaN", () => {
    // Un ancla menor que la anterior (una sección colapsada en móvil) no debe producir NaN.
    expect(chapterProgress([0, 200, 100, 400], 150)).toEqual({ index: 0, t: 0.75 });
    expect(chapterProgress([0, 0], 0)).toEqual({ index: 0, t: 0 });
  });
});

const A: Shot = { id: "a", camera: [0, 0, 0], target: [10, 20, 30], holo: 0, explode: 1, beams: 0, dome: 1, gates: 0 };
const B: Shot = { id: "b", camera: [10, 20, 40], target: [0, 0, 0], holo: 1, explode: 0, beams: 1, dome: 0, gates: 1 };

describe("shotAt", () => {
  it("en t = 0 es la toma de salida y en t = 1 la de llegada", () => {
    expect(shotAt([A, B], 0, 0)).toEqual(A);
    expect(shotAt([A, B], 0, 1)).toEqual(B);
  });
  it("mezcla con la curva suave todos los campos", () => {
    const m = shotAt([A, B], 0, 0.25);
    const k = 0.15625;
    expect(m.camera).toEqual([10 * k, 20 * k, 40 * k]);
    expect(m.target[0]).toBeCloseTo(10 - 10 * k, 10);
    expect(m.target[1]).toBeCloseTo(20 - 20 * k, 10);
    expect(m.target[2]).toBeCloseTo(30 - 30 * k, 10);
    expect(m.holo).toBeCloseTo(k, 10);
    expect(m.explode).toBeCloseTo(1 - k, 10);
    expect(m.beams).toBeCloseTo(k, 10);
    expect(m.dome).toBeCloseTo(1 - k, 10);
    expect(m.gates).toBeCloseTo(k, 10);
  });
  it("el id cambia a la toma de llegada al pasar la mitad", () => {
    expect(shotAt([A, B], 0, 0.49).id).toBe("a");
    expect(shotAt([A, B], 0, 0.5).id).toBe("b");
  });
  it("en la última toma no hay siguiente: se queda quieta", () => {
    expect(shotAt([A, B], 1, 0.7)).toEqual(B);
  });
  it("sin tomas lanza un error claro (ADV-0014-95)", () => {
    expect(() => shotAt([], 0, 0)).toThrow(RangeError);
    expect(() => shotAt([], 0, 0)).toThrow("al menos una toma");
  });
  it("índices fuera de rango se recortan", () => {
    expect(shotAt([A, B], -3, 0)).toEqual(A);
    expect(shotAt([A, B], 9, 0)).toEqual(B);
  });
});

describe("SHOTS", () => {
  it("empieza en la portada y cada toma apunta a una sección o subsección que existe en el orden de la página", () => {
    expect(SHOTS[0]!.id).toBe("inicio");
    const order = SHOTS.slice(1).map((s) => SECTIONS.indexOf(s.id as (typeof SECTIONS)[number]));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });
  it("todos los efectos están entre 0 y 1", () => {
    for (const s of SHOTS) {
      for (const v of [s.holo, s.explode, s.beams, s.dome, s.gates]) {
        expect(v).toBeGreaterThanOrEqual(0);
        expect(v).toBeLessThanOrEqual(1);
      }
    }
  });
  it("el gabinete solo se despieza en los capítulos de construcción y presupuesto", () => {
    const exploding = SHOTS.filter((s) => s.explode > 0).map((s) => s.id);
    expect(exploding).toEqual(["construccion", "presupuesto-hardware", "costos"]);
    expect(SHOTS.find((s) => s.id === "presupuesto-hardware")!.explode).toBe(1);
  });
  it("los datos viajan a la nube solo en la arquitectura y los arcos solo en el roadmap", () => {
    expect(SHOTS.filter((s) => s.beams > 0).map((s) => s.id)).toEqual(["arquitectura"]);
    expect(SHOTS.filter((s) => s.gates > 0).map((s) => s.id)).toEqual(["roadmap"]);
    expect(SHOTS.filter((s) => s.dome > 0).map((s) => s.id)).toEqual(["diferencia"]);
  });
  it("cada cámara y cada punto de mira son tres números finitos y distintos entre sí", () => {
    for (const s of SHOTS) {
      for (const v of [s.camera, s.target]) {
        expect(v).toHaveLength(3);
        expect(v.every((n) => Number.isFinite(n))).toBe(true);
      }
      expect(s.camera).not.toEqual(s.target);
    }
  });
  it("el guion de cámara es el aprobado en el rediseño (cambiarlo es una decisión de diseño)", () => {
    expect(SHOTS.map((s) => [s.id, s.camera, s.target])).toEqual([
      ["inicio", [14.3, 6, 21.9], [-1.5, 1.8, 0]],
      ["que-es", [7.5, 3.2, 12.5], [1.6, 2.2, 0]],
      ["diferencia", [-3, 24, 15], [-2.5, 0, 0]],
      ["arquitectura", [-17, 3.2, 11], [4, 9, -2]],
      ["construccion", [9.5, 5, 8.5], [1.8, 3.4, 0]],
      ["presupuesto-hardware", [10, 7.5, 9.5], [2.4, 5.6, 0]],
      ["costos", [11, 8.5, 17], [0.5, 3, 0]],
      ["roadmap", [42, 9.5, 13], [18, 1.2, 0]],
      ["avance", [13, 5.2, -20], [-1.5, 1.8, 0]],
    ]);
  });
});

describe("monotonicAnchors (ADV-0014-94)", () => {
  it("la primera es 0 y las demás crecen respecto de la anterior ya ajustada", () => {
    expect(monotonicAnchors([0, 500, 100, 50, 900])).toEqual([0, 500, 501, 502, 900]);
    expect(monotonicAnchors([300, 100, 400])).toEqual([0, 100, 400]);
    expect(monotonicAnchors([0, 0, 0])).toEqual([0, 1, 2]);
    expect(monotonicAnchors([])).toEqual([]);
  });
  it("con anclas ya crecientes no cambia nada salvo la primera", () => {
    expect(monotonicAnchors([7, 10, 20, 35])).toEqual([0, 10, 20, 35]);
  });
});
