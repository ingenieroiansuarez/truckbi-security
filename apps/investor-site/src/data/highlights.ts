/**
 * La cifra que abre cada capítulo: lo que un inversionista debería retener si no lee nada más.
 * Todas salen de content.ts y costs.ts, así que no pueden contradecir el resto del sitio ni los documentos.
 */

import { formatCopMillions } from "../lib/format";
import { ARCH_NODES, BENEFITS, COMPARISON, LEVELS, NEVER, PHASES, REPO_FIGURES, type ComparisonRow, type KeyFigure } from "./content";
import { PHASES as COST_PHASES, mvpPurchaseUsd, projectTotals } from "./costs";

export interface Highlight {
  /** Id de la sección donde va. */
  readonly section: string;
  /** Cifra principal, o el inicio del rango. */
  readonly from: string;
  /** Fin del rango, si la cifra es un rango. */
  readonly to?: string;
  /** Qué significa la cifra, en una frase corta. */
  readonly label: string;
}

const usd = (n: number) => `US$${Math.round(n).toLocaleString("es-CO")}`;

/** Capacidades que Guardian tiene y que ninguna otra categoría de la tabla tiene por completo. */
export function onlyGuardian(rows: readonly ComparisonRow[] = COMPARISON): number {
  return rows.filter((r) => r.guardian === "yes" && r.tracker !== "yes" && r.immobilizer !== "yes" && r.dashcam !== "yes").length;
}

export function highlights(repoFigures: readonly KeyFigure[] = REPO_FIGURES): readonly Highlight[] {
  const purchase = mvpPurchaseUsd();
  const totals = projectTotals();
  const months = COST_PHASES.reduce((a, p) => ({ low: a.low + p.months[0], high: a.high + p.months[1] }), { low: 0, high: 0 });
  const sprints = PHASES.flatMap((p) => p.sprints);
  const done = sprints.filter((s) => s.status === "done").length;
  const tests = repoFigures[0];
  if (!tests) throw new Error("Falta la cifra de tests del repositorio");
  return [
    { section: "que-es", from: String(NEVER.length), label: "cosas que Guardian nunca hace, por diseño: ninguna salida del equipo actúa sobre el vehículo" },
    { section: "beneficios", from: String(BENEFITS.length), label: "actores de la operación ganan algo distinto" },
    { section: "diferencia", from: String(onlyGuardian()), label: `de las ${COMPARISON.length} capacidades comparadas no las cubre por completo ninguna otra categoría de producto` },
    { section: "arquitectura", from: String(ARCH_NODES.length), label: "piezas, y Guardian no tiene ninguna salida que actúe sobre el motor, las puertas, el CAN ni el Teltonika" },
    { section: "construccion", from: String(LEVELS.length), label: "niveles, del software al tornillo" },
    { section: "presupuesto-hardware", from: usd(purchase.low), to: usd(purchase.high), label: "en hardware para lanzar el MVP, puesto en Colombia y sin IVA" },
    { section: "costos", from: formatCopMillions(totals.total.low), to: formatCopMillions(totals.total.high), label: "de pesos por los tres MVP con una firma contratada, antes de IVA" },
    { section: "roadmap", from: String(months.low), to: `${months.high} meses`, label: "para llegar al informe del piloto con un equipo contratado" },
    { section: "mvp", from: `${done} de ${sprints.length}`, label: "sprints terminados entre los tres MVP" },
    { section: "avance", from: tests.value, label: tests.label },
  ];
}

export function highlightFor(section: string, list: readonly Highlight[] = highlights()): Highlight {
  const h = list.find((x) => x.section === section);
  if (!h) throw new Error(`Sección sin cifra: ${section}`);
  return h;
}
