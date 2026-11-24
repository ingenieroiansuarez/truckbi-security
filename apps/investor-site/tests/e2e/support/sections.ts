/** Las diez secciones pedidas por ian (24 de noviembre de 2026), en orden, más la de documentos que pidió ese mismo día. */
export const SECTIONS = [
  "que-es",
  "beneficios",
  "diferencia",
  "arquitectura",
  "construccion",
  "presupuesto-hardware",
  "costos",
  "roadmap",
  "mvp",
  "avance",
  "documentos",
] as const;

/** Secciones y subsecciones que se recorren para hidratar todas las islas. */
export const SCROLL_TARGETS = [...SECTIONS.slice(0, 3), "pruebelo", "arquitectura", "software", "hardware", "ensamblaje", ...SECTIONS.slice(5)] as const;
