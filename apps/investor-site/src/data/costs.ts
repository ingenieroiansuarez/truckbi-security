/**
 * Modelo de costos: qué costaría ejecutar las tres fases contratando una empresa de
 * mecatrónica / ingeniería en Colombia. Es una estimación paramétrica con rangos, no una
 * cotización. Todas las cifras están en millones de COP, antes de IVA.
 *
 * Supuestos y fuentes: apps/investor-site/README.md, sección "Modelo de costos".
 */

export interface Profile {
  readonly id: string;
  readonly name: string;
  /** Tarifa facturada por la empresa, millones de COP por mes de tiempo completo. */
  readonly low: number;
  readonly high: number;
}

export interface TeamSlot {
  readonly profile: string;
  /** Dedicación en tiempo completo equivalente (1 = una persona a tiempo completo). */
  readonly fte: number;
}

export interface Extra {
  readonly name: string;
  readonly low: number;
  readonly high: number;
  readonly note: string;
}

export interface PhaseCost {
  readonly id: "F1" | "F2" | "F3";
  readonly name: string;
  readonly months: readonly [number, number];
  readonly team: readonly TeamSlot[];
  readonly extras: readonly Extra[];
}

export const PROFILES: readonly Profile[] = [
  { id: "pm", name: "Gerencia de proyecto", low: 18, high: 28 },
  { id: "arch", name: "Arquitectura y liderazgo técnico", low: 28, high: 42 },
  { id: "sw", name: "Ingeniería de software sénior", low: 20, high: 32 },
  { id: "fe", name: "Ingeniería frontend", low: 16, high: 26 },
  { id: "qa", name: "QA y automatización de pruebas", low: 14, high: 22 },
  { id: "sec", name: "Ingeniería de seguridad", low: 26, high: 40 },
  { id: "ee", name: "Ingeniería electrónica", low: 18, high: 30 },
  { id: "fw", name: "Ingeniería de firmware", low: 20, high: 32 },
  { id: "tech", name: "Técnico instalador automotriz", low: 7, high: 12 },
];

export const PHASES: readonly PhaseCost[] = [
  {
    id: "F1",
    name: "MVP de software en simulación",
    months: [5, 6],
    team: [
      { profile: "pm", fte: 0.5 },
      { profile: "arch", fte: 1 },
      { profile: "sw", fte: 2 },
      { profile: "fe", fte: 1 },
      { profile: "qa", fte: 1 },
      { profile: "sec", fte: 0.3 },
    ],
    extras: [
      { name: "Revisión externa de seguridad (F1-13)", low: 25, high: 60, note: "Persona o firma especialista, no un agente" },
      { name: "CI, runners y nube de pruebas", low: 4, high: 10, note: "Durante toda la fase" },
    ],
  },
  {
    id: "F2",
    name: "Del software al hardware, en banco",
    months: [4, 5],
    team: [
      { profile: "pm", fte: 0.5 },
      { profile: "arch", fte: 0.5 },
      { profile: "sw", fte: 1 },
      { profile: "ee", fte: 1 },
      { profile: "fw", fte: 1 },
      { profile: "qa", fte: 1 },
      { profile: "sec", fte: 0.2 },
    ],
    extras: [
      { name: "Tres kits de banco (desarrollo, HIL y repuesto)", low: 7.2, high: 12, note: "USD 600 a 1.000 por kit, BOM candidata" },
      { name: "Equipos de laboratorio y banco HIL", low: 20, high: 45, note: "Fuente programable, relés, atenuador RF, instrumentos" },
      { name: "Pruebas térmicas y precumplimiento EMC", low: 15, high: 50, note: "Laboratorio externo" },
      { name: "Revisión eléctrica por persona calificada (F2-07)", low: 6, high: 15, note: "Requisito para salir de banco" },
    ],
  },
  {
    id: "F3",
    name: "Piloto en 2 a 5 camiones",
    months: [6, 7],
    team: [
      { profile: "pm", fte: 0.5 },
      { profile: "arch", fte: 0.5 },
      { profile: "sw", fte: 1 },
      { profile: "ee", fte: 0.5 },
      { profile: "qa", fte: 0.5 },
      { profile: "tech", fte: 0.5 },
    ],
    extras: [
      { name: "Equipos automotrices para 5 camiones", low: 12, high: 24, note: "USD 600 a 1.200 por unidad a bajo volumen" },
      { name: "Instalación y desinstalación (5 camiones)", low: 7.5, high: 17.5, note: "Materiales, arnés y horas de taller" },
      { name: "Asesoría legal: datos personales y grabación (U-06)", low: 12, high: 35, note: "Ley 1581 de 2012, consentimientos" },
      { name: "Datos celulares del piloto", low: 1.8, high: 3.6, note: "5 SIM durante 6 meses" },
      { name: "Nube del piloto y almacenamiento de evidencia", low: 3, high: 9, note: "Si no se usa la nube de TruckBI" },
      { name: "Desplazamientos y viáticos de campo", low: 8, high: 20, note: "Visitas a camión y simulacros" },
    ],
  },
];

/** Reserva para imprevistos sobre el subtotal: 15 % en el escenario bajo, 20 % en el alto. */
export const CONTINGENCY = { low: 0.15, high: 0.2 } as const;

/** Tasa de cambio supuesta por defecto (COP por USD). El visitante puede cambiarla. */
export const DEFAULT_COP_PER_USD = 4000;

export interface Range {
  readonly low: number;
  readonly high: number;
}

export interface PhaseTotals {
  readonly id: PhaseCost["id"];
  readonly name: string;
  readonly labor: Range;
  readonly extras: Range;
  readonly total: Range;
  readonly fte: number;
}

export function findProfile(id: string, profiles: readonly Profile[] = PROFILES): Profile {
  const profile = profiles.find((p) => p.id === id);
  if (!profile) throw new Error(`Perfil desconocido: ${id}`);
  return profile;
}

/** Costo mensual del equipo de una fase (millones COP/mes). */
export function monthlyBurn(phase: PhaseCost, profiles: readonly Profile[] = PROFILES): Range {
  let low = 0;
  let high = 0;
  for (const slot of phase.team) {
    const profile = findProfile(slot.profile, profiles);
    low += slot.fte * profile.low;
    high += slot.fte * profile.high;
  }
  return { low, high };
}

export function phaseTotals(phase: PhaseCost, profiles: readonly Profile[] = PROFILES): PhaseTotals {
  const burn = monthlyBurn(phase, profiles);
  const labor = { low: burn.low * phase.months[0], high: burn.high * phase.months[1] };
  const extras = phase.extras.reduce(
    (acc, e) => ({ low: acc.low + e.low, high: acc.high + e.high }),
    { low: 0, high: 0 },
  );
  return {
    id: phase.id,
    name: phase.name,
    labor,
    extras,
    total: { low: labor.low + extras.low, high: labor.high + extras.high },
    fte: phase.team.reduce((acc, s) => acc + s.fte, 0),
  };
}

export interface ProjectTotals {
  readonly phases: readonly PhaseTotals[];
  readonly subtotal: Range;
  readonly contingency: Range;
  readonly total: Range;
  readonly months: Range;
}

export function projectTotals(
  phases: readonly PhaseCost[] = PHASES,
  profiles: readonly Profile[] = PROFILES,
): ProjectTotals {
  const rows = phases.map((p) => phaseTotals(p, profiles));
  const subtotal = rows.reduce(
    (acc, r) => ({ low: acc.low + r.total.low, high: acc.high + r.total.high }),
    { low: 0, high: 0 },
  );
  const contingency = { low: subtotal.low * CONTINGENCY.low, high: subtotal.high * CONTINGENCY.high };
  const months = phases.reduce(
    (acc, p) => ({ low: acc.low + p.months[0], high: acc.high + p.months[1] }),
    { low: 0, high: 0 },
  );
  return {
    phases: rows,
    subtotal,
    contingency,
    total: { low: subtotal.low + contingency.low, high: subtotal.high + contingency.high },
    months,
  };
}
