const grouping = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 0 });
const oneDecimal = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 1 });
const twoDecimals = new Intl.NumberFormat("es-CO", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export type Currency = "COP" | "USD";

/** Por debajo de 10 se muestra un decimal para no esconder montos pequeños (7,5 → "7,5", no "8"). */
function amount(n: number): string {
  return Math.abs(n) < 10 ? oneDecimal.format(Math.round(n * 10) / 10) : grouping.format(Math.round(n));
}

/** Millones de pesos colombianos, p. ej. 1692 → "$1.692 M"; 7.5 → "$7,5 M". */
export function formatCopMillions(millions: number): string {
  return `$${amount(millions)} M`;
}

export function isValidRate(copPerUsd: number): boolean {
  return Number.isFinite(copPerUsd) && copPerUsd > 0;
}

/** Convierte millones de COP a miles de USD con la tasa dada (COP por USD). */
export function copMillionsToUsdThousands(millions: number, copPerUsd: number): number {
  if (!isValidRate(copPerUsd)) throw new RangeError("La tasa de cambio debe ser un número positivo y finito");
  return (millions * 1_000_000) / copPerUsd / 1_000;
}

/** Miles de dólares: 423.1 → "US$423 mil"; 0.5 → "US$0,5 mil"; desde mil, 1039 → "US$1,04 millones". */
export function formatUsdThousands(thousands: number): string {
  if (Math.round(thousands) >= 1000) return `US$${twoDecimals.format(Math.round(thousands) / 1000)} millones`;
  return `US$${amount(thousands)} mil`;
}

export function formatMoney(millionsCop: number, currency: Currency, copPerUsd: number): string {
  return currency === "COP"
    ? formatCopMillions(millionsCop)
    : formatUsdThousands(copMillionsToUsdThousands(millionsCop, copPerUsd));
}

export const RATE_MIN = 1000;
export const RATE_MAX = 10000;

/**
 * Lee una tasa escrita por el visitante, en formato colombiano o con punto decimal:
 * "3500", "3.500", "4.012,35", "4012,35" y "4012.35". Devuelve null si no es un número
 * o si queda fuera de [RATE_MIN, RATE_MAX].
 */
export function parseRate(text: string): number | null {
  const t = text.replace(/\s/g, "");
  if (!/^[\d.,]+$/.test(t)) return null;
  let normalized: string;
  if (t.includes(",")) {
    // Coma decimal: los puntos solo pueden ser separadores de miles.
    if (t.indexOf(",") !== t.lastIndexOf(",")) return null;
    normalized = t.replace(/\./g, "").replace(",", ".");
  } else if (/^\d{1,3}(\.\d{3})+$/.test(t)) {
    normalized = t.replace(/\./g, "");
  } else {
    normalized = t;
  }
  if (!/^\d+(\.\d+)?$/.test(normalized)) return null;
  const n = Number(normalized);
  return n >= RATE_MIN && n <= RATE_MAX ? n : null;
}
