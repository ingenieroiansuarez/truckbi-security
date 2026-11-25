/**
 * Documentos descargables. Cada uno es una página imprimible de /documentos/ que se genera con los mismos datos del
 * sitio; scripts/build-pdfs.mjs la imprime a PDF en public/documentos/. Un test falla si los datos cambian y los PDF
 * no se regeneraron.
 */

export type DocPart = "resumen" | "producto" | "arquitectura" | "hardware" | "costos" | "roadmap" | "avance";

export interface SiteDocument {
  readonly slug: string;
  readonly title: string;
  /** Para quién es y qué responde, en una frase. */
  readonly forWhom: string;
  readonly parts: readonly DocPart[];
}

export const DOCUMENTS: readonly SiteDocument[] = [
  {
    slug: "dossier-completo",
    title: "Dossier completo",
    forWhom: "Todo el sitio en un solo documento, para leerlo con calma o reenviarlo.",
    parts: ["resumen", "producto", "arquitectura", "hardware", "costos", "roadmap", "avance"],
  },
  {
    slug: "resumen-ejecutivo",
    title: "Resumen ejecutivo",
    forWhom: "Qué es, qué nunca hace, cuánto cuesta y en qué va. Para una primera lectura.",
    parts: ["resumen"],
  },
  {
    slug: "presupuesto",
    title: "Presupuesto",
    forWhom: "Hardware del MVP pieza por pieza y el costo de los tres MVP con sus supuestos y fuentes.",
    parts: ["hardware", "costos"],
  },
  {
    slug: "roadmap",
    title: "Roadmap y MVP",
    forWhom: "Los tres MVP, sus sprints, sus criterios de salida y el avance real del repositorio.",
    parts: ["roadmap", "avance"],
  },
  {
    slug: "arquitectura-y-seguridad",
    title: "Arquitectura y seguridad",
    forWhom: "Cómo está construido, por qué no puede actuar sobre el camión y cómo se prueba.",
    parts: ["producto", "arquitectura"],
  },
];

/** Ruta pública del PDF de un documento. */
export function pdfPath(doc: SiteDocument): string {
  return `/documentos/${doc.slug}.pdf`;
}

/** Ruta de la página imprimible de la que sale el PDF. */
export function printPath(doc: SiteDocument): string {
  return `/documentos/${doc.slug}`;
}
