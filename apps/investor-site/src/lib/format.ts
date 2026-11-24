const grouping = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 0 });

export type Currency = "COP" | "USD";

/** Millones de pesos colombianos, p. ej. 1692 → "$1.692 M". */
export function formatCopMillions(millions: number): string {
  return `$${grouping.format(Math.round(millions))} M`;
}

/** Convierte millones de COP a miles de USD con la tasa dada (COP por USD). */
export function copMillionsToUsdThousands(millions: number, copPerUsd: number): number {
  if (!(copPerUsd > 0)) throw new RangeError("La tasa de cambio debe ser un número positivo");
  return (millions * 1_000_000) / copPerUsd / 1_000;
}

/** Miles de dólares, p. ej. 423.1 → "US$423 mil". */
export function formatUsdThousands(thousands: number): string {
  return `US$${grouping.format(Math.round(thousands))} mil`;
}

export function formatMoney(millionsCop: number, currency: Currency, copPerUsd: number): string {
  return currency === "COP"
    ? formatCopMillions(millionsCop)
    : formatUsdThousands(copMillionsToUsdThousands(millionsCop, copPerUsd));
}
