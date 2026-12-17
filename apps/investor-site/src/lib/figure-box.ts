/**
 * Reserva el tamaño de la caja de una cifra mientras cuenta (ADV-0015-01, V2-0013-CI-01).
 *
 * Al contar desde cero, la cifra es más corta que la final: en escritorio y en móvil pasaba a ocupar una línea
 * menos y la lede de abajo subía. `reserveBox` fija el ancho y el alto de la caja en lo que mide con la cifra
 * final; `releaseBox` los quita cuando termina la última cuenta de esa caja (una caja de rango tiene dos), para
 * que la caja vuelva a seguir al ancho de la ventana si después se achica o se gira el teléfono.
 */
export interface FigureBox {
  style: { minWidth: string; minHeight: string };
  dataset: Record<string, string | undefined>;
  getBoundingClientRect(): { width: number; height: number };
}

function active(box: FigureBox): number {
  return Number(box.dataset["counting"]) || 0;
}

export function reserveBox(box: FigureBox): void {
  const n = active(box);
  if (n === 0) {
    const r = box.getBoundingClientRect();
    box.style.minWidth = `${r.width}px`;
    box.style.minHeight = `${r.height}px`;
  }
  box.dataset["counting"] = String(n + 1);
}

export function releaseBox(box: FigureBox): void {
  const n = active(box) - 1;
  if (n > 0) {
    box.dataset["counting"] = String(n);
    return;
  }
  delete box.dataset["counting"];
  box.style.minWidth = "";
  box.style.minHeight = "";
}
