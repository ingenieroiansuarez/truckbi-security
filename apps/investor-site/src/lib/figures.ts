/**
 * Cifras que cuentan hacia arriba al entrar en pantalla. El HTML lleva siempre la cifra final; el contador solo
 * la reescribe mientras anima, así que sin JavaScript, con movimiento reducido o para un lector de pantalla se lee
 * la cifra real. Formato colombiano: punto de miles y coma decimal.
 */

export interface FigureParts {
  readonly prefix: string;
  readonly value: number;
  readonly decimals: number;
  readonly suffix: string;
}

const NUMBER = /(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?/;

/** Separa "US$3.658" en prefijo, valor y sufijo. Devuelve null si el texto no tiene número. */
export function parseFigure(text: string): FigureParts | null {
  const m = NUMBER.exec(text);
  if (!m || m[1] === undefined) return null;
  const decimals = m[2]?.length ?? 0;
  const value = Number(`${m[1].replaceAll(".", "")}${decimals > 0 ? `.${m[2]}` : ""}`);
  return { prefix: text.slice(0, m.index), value, decimals, suffix: text.slice(m.index + m[0].length) };
}

/** Escribe la cifra con el mismo prefijo, sufijo y decimales que el original. */
export function formatFigure(parts: FigureParts, value: number): string {
  const n = value.toLocaleString("es-CO", { minimumFractionDigits: parts.decimals, maximumFractionDigits: parts.decimals });
  return `${parts.prefix}${n}${parts.suffix}`;
}

/** Curva de salida cúbica: arranca rápido y frena al llegar. t se recorta a [0, 1]. */
export function easeOutCubic(t: number): number {
  const c = Math.min(1, Math.max(0, t));
  return 1 - (1 - c) ** 3;
}

/** El valor que se muestra en el instante t (0 a 1) de la cuenta. Al final es exactamente el valor real. */
export function figureAt(parts: FigureParts, t: number): string {
  if (t >= 1) return formatFigure(parts, parts.value);
  const scale = 10 ** parts.decimals;
  return formatFigure(parts, Math.round(parts.value * easeOutCubic(t) * scale) / scale);
}
