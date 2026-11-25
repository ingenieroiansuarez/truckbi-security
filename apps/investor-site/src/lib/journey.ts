/**
 * Guion del viaje de cámara del sitio: cada capítulo de la página tiene una toma (posición de la cámara,
 * punto al que mira y cuánto se ve cada efecto). Al hacer scroll, la escena 3D mezcla la toma del
 * capítulo actual con la siguiente. Es lógica pura para poder probarla sin WebGL.
 */

export type Vec3 = readonly [number, number, number];

/** Efectos de la escena que cambian por capítulo, todos entre 0 y 1. */
export interface ShotFx {
  /** Rayos X: el camión pasa de sólido a holograma. */
  readonly holo: number;
  /** El gabinete Guardian sale de la cabina y se separa en capas. */
  readonly explode: number;
  /** Los datos viajan del camión a la nube y al operador. */
  readonly beams: number;
  /** La cúpula de sensores alrededor del camión. */
  readonly dome: number;
  /** Los tres arcos del roadmap (MVP 1, 2 y 3) sobre la vía. */
  readonly gates: number;
}

export interface Shot extends ShotFx {
  /** Id del elemento de la página que activa la toma. */
  readonly id: string;
  readonly camera: Vec3;
  readonly target: Vec3;
}

const FX0: ShotFx = { holo: 0, explode: 0, beams: 0, dome: 0, gates: 0 };

/** Tomas en el orden de la página. El camión mira hacia +x, con la cabina cerca de x = 3. */
export const SHOTS: readonly Shot[] = [
  { ...FX0, id: "inicio", camera: [14.3, 6, 21.9], target: [-1.5, 1.8, 0] },
  { ...FX0, id: "que-es", camera: [7.5, 3.2, 12.5], target: [1.6, 2.2, 0], holo: 0.45 },
  { ...FX0, id: "diferencia", camera: [-3, 24, 15], target: [-2.5, 0, 0], dome: 1, holo: 0.2 },
  { ...FX0, id: "arquitectura", camera: [-17, 3.2, 11], target: [4, 9, -2], beams: 1, holo: 0.6 },
  { ...FX0, id: "construccion", camera: [9.5, 5, 8.5], target: [1.8, 3.4, 0], holo: 1, explode: 0.45 },
  { ...FX0, id: "presupuesto-hardware", camera: [10, 7.5, 9.5], target: [2.4, 5.6, 0], holo: 1, explode: 1 },
  { ...FX0, id: "costos", camera: [11, 8.5, 17], target: [0.5, 3, 0], holo: 0.55, explode: 0.6 },
  { ...FX0, id: "roadmap", camera: [42, 9.5, 13], target: [18, 1.2, 0], gates: 1, holo: 0.2 },
  { ...FX0, id: "avance", camera: [13, 5.2, -20], target: [-1.5, 1.8, 0] },
];

export function clamp01(n: number): number {
  return Math.min(1, Math.max(0, n));
}

/** Curva suave de 0 a 1: arranca y llega sin golpes. */
export function smoothstep(t: number): number {
  const x = clamp01(t);
  return x * x * (3 - 2 * x);
}

export function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

/**
 * Dónde va el viaje. `anchors` son las posiciones de scroll (crecientes) en las que cada toma queda
 * completa; `y` es el scroll actual. Devuelve el índice de la toma de salida y cuánto se avanzó (0 a 1)
 * hacia la siguiente.
 */
export function chapterProgress(anchors: readonly number[], y: number): { index: number; t: number } {
  const last = anchors.length - 1;
  if (last < 0) return { index: 0, t: 0 };
  if (y <= anchors[0]!) return { index: 0, t: 0 };
  if (y >= anchors[last]!) return { index: last, t: 0 };
  let i = 0;
  while (y >= anchors[i + 1]!) i++;
  // El bucle se detiene en la primera ancla mayor que y, así que el tramo siempre mide más de cero.
  return { index: i, t: (y - anchors[i]!) / (anchors[i + 1]! - anchors[i]!) };
}

/**
 * Anclas medidas en la página, forzadas a crecer: cada una queda al menos 1 px después de la anterior ya
 * ajustada, aunque varias secciones vengan fuera de orden o colapsadas (ADV-0014-94). La primera es 0.
 */
export function monotonicAnchors(raw: readonly number[]): number[] {
  const out: number[] = [];
  for (const v of raw) out.push(out.length === 0 ? 0 : Math.max(v, out[out.length - 1]! + 1));
  return out;
}

function mixVec(a: Vec3, b: Vec3, t: number): Vec3 {
  return [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
}

/** La toma mezclada entre `shots[index]` y la siguiente, con la curva suave aplicada a `t`. `shots` no puede estar vacío. */
export function shotAt(shots: readonly Shot[], index: number, t: number): Shot {
  // Sin tomas no hay cámara que mover: es un error del guion, no un caso que se pueda mostrar (ADV-0014-95).
  if (shots.length === 0) throw new RangeError("shotAt necesita al menos una toma");
  const a = shots[Math.min(Math.max(index, 0), shots.length - 1)]!;
  const b = shots[Math.min(Math.max(index + 1, 0), shots.length - 1)]!;
  const k = smoothstep(t);
  return {
    id: k < 0.5 ? a.id : b.id,
    camera: mixVec(a.camera, b.camera, k),
    target: mixVec(a.target, b.target, k),
    holo: lerp(a.holo, b.holo, k),
    explode: lerp(a.explode, b.explode, k),
    beams: lerp(a.beams, b.beams, k),
    dome: lerp(a.dome, b.dome, k),
    gates: lerp(a.gates, b.gates, k),
  };
}
