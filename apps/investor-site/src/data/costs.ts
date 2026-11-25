/**
 * Modelo de costos: qué costaría ejecutar las tres fases contratando una empresa de
 * mecatrónica o ingeniería en Colombia. Es una estimación paramétrica con rangos, no una
 * cotización. Las cifras de mano de obra están en millones de COP; las compras en el exterior,
 * en USD, y se convierten con la tasa elegida. Todo antes de IVA.
 *
 * Cada número sale de una fuente pública consultada el 24 de noviembre de 2026 (SOURCES) o está
 * marcado como supuesto del autor. Detalle en apps/investor-site/README.md, "Modelo de costos".
 */

import { isValidRate } from "../lib/format";

export type SourceId =
  | "smmlv"
  | "levels-sw"
  | "geeks-sw"
  | "indeed-sw"
  | "levels-embedded"
  | "bebee-embedded"
  | "computrabajo-ee"
  | "nearshore-dx"
  | "nearshore-sourcefit"
  | "nearshore-kore"
  | "trm"
  | "pi5-canakit"
  | "pi5-colombia"
  | "cam3-adafruit"
  | "cam3-platinum"
  | "sim7600-waveshare"
  | "sim7600-robotshop"
  | "dcdc-amazon"
  | "pentest-dragonjar"
  | "pentest-tirescue"
  | "emc-integratr"
  | "emc-compower";

export interface Source {
  readonly id: SourceId;
  readonly label: string;
  readonly url: string;
}

/** Fuentes consultadas el 24 de noviembre de 2026. */
export const SOURCES: readonly Source[] = [
  { id: "smmlv", label: "Salario mínimo 2026: COP 1.750.905; costo para el empleador ≈ 1,58 veces", url: "https://blog.alegra.com/colombia/costo-de-contratar-un-empleado-con-salario-minimo/" },
  { id: "levels-sw", label: "Levels.fyi, ingeniero de software sénior en Colombia: ≈ COP 17,3 M al mes", url: "https://www.levels.fyi/es/t/software-engineer/levels/senior/locations/colombia" },
  { id: "geeks-sw", label: "4Geeks, mediana de ingeniero de software en Colombia: ≈ COP 9,6 M al mes", url: "https://4geeks.com/es/blog/cuanto-gana-un-programador/cuanto-gana-un-programador-en-colombia" },
  { id: "indeed-sw", label: "Indeed Colombia, ingeniero de software, todos los niveles: COP 5,05 M al mes en promedio", url: "https://co.indeed.com/career/ingeniero-de-software/salaries" },
  { id: "levels-embedded", label: "Levels.fyi, software de sistemas embebidos en LATAM: mediana USD 29.376 al año", url: "https://www.levels.fyi/es/t/software-engineer/title/embedded-systems/locations/latam" },
  { id: "bebee-embedded", label: "beBee, ingeniero de sistemas embebidos en Colombia: COP 29,1 a 46,3 M al año", url: "https://bebee.com/co/jobs/role/ingeniero-de-sistemas-embebidos" },
  { id: "computrabajo-ee", label: "Computrabajo, ingeniero electrónico en Colombia: COP 2,2 a 2,6 M al mes en promedio", url: "https://co.computrabajo.com/salarios/ingeniero-electronico" },
  { id: "nearshore-dx", label: "DX Cloudive 2026: sénior USD 45 a 50 por hora; líder o arquitecto USD 55 a 60", url: "https://dxclouditive.com/es/blog/tarifas-desarrolladores-nearshore-2026" },
  { id: "nearshore-sourcefit", label: "Sourcefit 2026: nearshore sénior USD 40 a 70 por hora", url: "https://sourcefit.com/blog/nearshore-vs-offshore-en-el-desarrollo-de-software-cual-realmente-te-ahorra-mas-dinero-en-2026/" },
  { id: "nearshore-kore", label: "Kore BPO 2026: sénior en Colombia USD 50 a 90 por hora", url: "https://korebpo.com/latin-america-staffing-pricing/" },
  { id: "trm", label: "Dólar en Colombia el 24 de noviembre de 2026: COP 3.505,92", url: "https://www.dolar-colombia.com/" },
  { id: "pi5-canakit", label: "CanaKit, Raspberry Pi 5 de 8 GB: USD 175", url: "https://www.canakit.com/raspberry-pi-5-8gb.html" },
  { id: "pi5-colombia", label: "Didácticas Electrónicas (Medellín), Raspberry Pi 5 de 8 GB: COP 809.200", url: "https://www.didacticaselectronicas.com/shop/rpi5-8gb-tarjeta-raspberry-pi-5-8gb-33167" },
  { id: "cam3-adafruit", label: "Adafruit, Camera Module 3 Wide NoIR: USD 38,50", url: "https://www.adafruit.com/product/5660" },
  { id: "cam3-platinum", label: "Platinum Micro, Camera Module 3 Wide NoIR: USD 68,99", url: "https://platinummicro.com/products/raspberry-pi-camera-module-3-wide-noir-sc0875" },
  { id: "sim7600-waveshare", label: "Waveshare, SIM7600G-H 4G HAT con GNSS: USD 111,99", url: "https://www.waveshare.com/sim7600g-h-4g-hat.htm" },
  { id: "sim7600-robotshop", label: "RobotShop, SIM7600G-H 4G HAT (B): USD 117,67", url: "https://www.robotshop.com/products/sim7600g-h-4g-hat-b-raspberry-pi-lte-cat-4-4g-3g2g-support-gnss-global" },
  { id: "dcdc-amazon", label: "Amazon, convertidores sellados 12/24 V a 5 V de consumo: USD 8 a 14. Solo da el piso; un DC-DC automotriz con protección contra transitorios cuesta más (techo supuesto)", url: "https://www.amazon.com/clp/B09DGDQ48H" },
  { id: "pentest-dragonjar", label: "DragonJAR (Colombia): pentest típico de USD 2.000 a 20.000 según alcance", url: "https://www.dragonjar.org/costo-de-pentesting.xhtml" },
  { id: "pentest-tirescue", label: "TI Rescue (Colombia): pentest desde COP 5 M más IVA", url: "https://tirescue.com/servicio-de-pentesting/" },
  { id: "emc-integratr", label: "Integratr 2026: precumplimiento EMC de EUR 1.250 a 2.500 por día de cámara, 2 a 3 días", url: "https://integratr.tech/blog/pre-compliance-testing/" },
  { id: "emc-compower", label: "Com-Power: 2 a 3 días de laboratorio y documentación, USD 3.000 a 8.000", url: "https://www.com-power.com/blog/top-benefits-pre-compliance-emc-testing" },
];

export interface Range {
  readonly low: number;
  readonly high: number;
}

/**
 * Factor prestacional en Colombia para un contrato laboral ordinario: prestaciones sociales
 * (≈ 21,8 %), seguridad social del empleador (≈ 20,5 %) y parafiscales (9 %). Con el salario
 * mínimo el costo es ≈ 1,58 veces (fuente smmlv) porque se suma el auxilio de transporte.
 */
export const PRESTACIONAL = 1.52;

/** Margen de la firma sobre su costo de nómina: cubre gerencia, sede, riesgo y utilidad. Supuesto. */
export const FIRM_MARGIN: Range = { low: 1.3, high: 1.6 };

export interface Profile {
  readonly id: string;
  readonly name: string;
  /** Salario de mercado del perfil sénior, millones de COP por mes. */
  readonly salary: Range;
  readonly basis: string;
  readonly sources: readonly SourceId[];
}

export const PROFILES: readonly Profile[] = [
  {
    id: "pm",
    name: "Gerencia de proyecto",
    salary: { low: 9, high: 15 },
    basis: "Supuesto: misma banda que el software sénior",
    sources: [],
  },
  {
    id: "arch",
    name: "Arquitectura y liderazgo técnico",
    salary: { low: 14, high: 20 },
    basis: "Por encima del sénior. La tarifa alta queda por encima de la referencia nearshore de arquitecto (USD 55 a 60 por hora)",
    sources: ["levels-sw", "nearshore-dx"],
  },
  {
    id: "sw",
    name: "Ingeniería de software sénior",
    salary: { low: 9.6, high: 15 },
    basis: "Entre la mediana y el sénior de Levels.fyi",
    sources: ["geeks-sw", "levels-sw", "indeed-sw"],
  },
  {
    id: "fe",
    name: "Ingeniería frontend",
    salary: { low: 7, high: 12 },
    basis: "Semisénior a sénior",
    sources: ["geeks-sw", "indeed-sw"],
  },
  {
    id: "mobile",
    name: "Desarrollo móvil Android",
    salary: { low: 7, high: 12 },
    basis: "Supuesto: misma banda que frontend",
    sources: ["geeks-sw", "indeed-sw"],
  },
  {
    id: "qa",
    name: "QA y automatización de pruebas",
    salary: { low: 6, high: 10 },
    basis: "Supuesto: por debajo del desarrollo sénior",
    sources: [],
  },
  {
    id: "sec",
    name: "Ingeniería de seguridad",
    salary: { low: 10, high: 17 },
    basis: "Especialista; techo igual al sénior de Levels.fyi",
    sources: ["levels-sw"],
  },
  {
    id: "ee",
    name: "Ingeniería electrónica",
    salary: { low: 5, high: 9 },
    basis: "Sénior de diseño; el promedio de todos los niveles es COP 2,2 a 2,6 M",
    sources: ["computrabajo-ee"],
  },
  {
    id: "fw",
    name: "Ingeniería de firmware",
    salary: { low: 6, high: 10 },
    basis: "Mediana LATAM de embebidos ≈ COP 8,6 M al mes",
    sources: ["levels-embedded", "bebee-embedded"],
  },
  {
    id: "tech",
    name: "Técnico instalador automotriz",
    salary: { low: 2.2, high: 3.5 },
    basis: "Supuesto: 1,3 a 2 salarios mínimos",
    sources: ["smmlv"],
  },
];

/**
 * Contraste: tarifas nearshore publicadas para un sénior en Colombia (fuentes nearshore-dx,
 * nearshore-sourcefit y nearshore-kore). La tarifa alta del software sénior debe caer dentro.
 */
export const NEARSHORE_SENIOR_USD_PER_HOUR: Range = { low: 40, high: 90 };

/** Horas facturables por mes de tiempo completo. */
export const BILLABLE_HOURS_PER_MONTH = 160;

/** Tarifa que factura la firma por mes de tiempo completo: salario × factor prestacional × margen. */
export function profileRate(profile: Profile): Range {
  return {
    low: profile.salary.low * PRESTACIONAL * FIRM_MARGIN.low,
    high: profile.salary.high * PRESTACIONAL * FIRM_MARGIN.high,
  };
}

export type HardwareId =
  | "pi5"
  | "cooling-rtc"
  | "ssd"
  | "camera"
  | "esp32"
  | "nfc"
  | "secure-element"
  | "modem"
  | "sensors"
  | "io-protection"
  | "bench-case"
  | "dcdc"
  | "backup-power"
  | "enclosure";

export interface HardwareItem {
  readonly id: HardwareId;
  readonly name: string;
  /** USD por unidad, precio de lista. */
  readonly low: number;
  readonly high: number;
  readonly sources: readonly SourceId[];
  /** true cuando las fuentes cubren solo una parte del precio (el piso o una de las piezas) y el resto es supuesto. */
  readonly partial?: true;
  /** true para piezas que solo lleva el kit de banco; la unidad para camión las reemplaza (ADV-0014-78). */
  readonly benchOnly?: true;
}

/** Cómo se muestra el origen del precio de una pieza. */
export function priceBasisLabel(item: HardwareItem): string {
  if (item.sources.length === 0) return "Supuesto";
  return item.partial ? "Consultado en parte, el resto es supuesto" : "Precio consultado";
}

/** Kit de banco de la BOM candidata (docs/hardware/HARDWARE.md §2). Sin fuente = supuesto del autor. */
export const BENCH_KIT: readonly HardwareItem[] = [
  { id: "pi5", name: "Raspberry Pi 5, 8 GB", low: 175, high: 231, sources: ["pi5-canakit", "pi5-colombia"] },
  { id: "cooling-rtc", name: "Enfriamiento activo y RTC con batería", low: 10, high: 20, sources: [] },
  { id: "ssd", name: "SSD USB de 256 GB", low: 30, high: 60, sources: [] },
  { id: "camera", name: "Camera Module 3 Wide NoIR e iluminación IR", low: 50, high: 95, sources: ["cam3-adafruit", "cam3-platinum"], partial: true },
  { id: "esp32", name: "Placa ESP32-S3", low: 15, high: 25, sources: [] },
  { id: "nfc", name: "Lector NFC clase PN532", low: 10, high: 40, sources: [] },
  { id: "secure-element", name: "Elemento seguro (ATECC608) o TPM 2.0", low: 5, high: 30, sources: [] },
  { id: "modem", name: "Módem LTE con GNSS (SIM7600G-H)", low: 112, high: 118, sources: ["sim7600-waveshare", "sim7600-robotshop"] },
  { id: "sensors", name: "Sensores de puerta, tamper y botón de pánico", low: 20, high: 50, sources: [] },
  { id: "io-protection", name: "Protección de E/S, conectores y cableado", low: 40, high: 100, sources: [] },
  { id: "bench-case", name: "Caja abierta de banco", low: 20, high: 50, sources: [], benchOnly: true },
];

/**
 * Lo que añade una unidad para camión sobre el kit de banco, que deja la caja de banco. La batería sostiene
 * el sistema sin energía principal (NFR-04, F2-06); su capacidad real se mide en la Fase 2. Supuesto.
 */
export const AUTOMOTIVE_ADDONS: readonly HardwareItem[] = [
  { id: "dcdc", name: "DC-DC automotriz con protección contra transitorios", low: 15, high: 100, sources: ["dcdc-amazon"], partial: true },
  { id: "backup-power", name: "Batería de respaldo certificada, cargador y BMS", low: 130, high: 330, sources: [] },
  { id: "enclosure", name: "Gabinete sellado, arnés y fusibles (reemplaza la caja de banco)", low: 60, high: 150, sources: [] },
];

/** Envío, aranceles y manejo para traer componentes a Colombia, sin IVA. Supuesto. */
export const IMPORT_FACTOR: Range = { low: 1.15, high: 1.35 };

export function sumItems(items: readonly HardwareItem[]): Range {
  return items.reduce((acc, i) => ({ low: acc.low + i.low, high: acc.high + i.high }), { low: 0, high: 0 });
}

/** Costo puesto en Colombia de un kit de banco, USD. */
export function benchKitUsd(): Range {
  const s = sumItems(BENCH_KIT);
  return { low: s.low * IMPORT_FACTOR.low, high: s.high * IMPORT_FACTOR.high };
}

/** Costo puesto en Colombia de una unidad para camión, USD. */
export function automotiveUnitUsd(): Range {
  const s = sumItems([...BENCH_KIT.filter((i) => !i.benchOnly), ...AUTOMOTIVE_ADDONS]);
  return { low: s.low * IMPORT_FACTOR.low, high: s.high * IMPORT_FACTOR.high };
}

export interface TeamSlot {
  readonly profile: string;
  /** Dedicación en tiempo completo equivalente (1 = una persona a tiempo completo). */
  readonly fte: number;
}

export interface Extra {
  readonly name: string;
  /** "COP": millones de pesos. "USD": dólares, se convierten con la tasa elegida. */
  readonly currency: "COP" | "USD";
  readonly low: number;
  readonly high: number;
  readonly note: string;
  readonly sources: readonly SourceId[];
}

export interface PhaseCost {
  readonly id: "F1" | "F2" | "F3";
  readonly name: string;
  readonly months: readonly [number, number];
  readonly team: readonly TeamSlot[];
  readonly extras: readonly Extra[];
}

function scaled(r: Range, n: number): Range {
  return { low: r.low * n, high: r.high * n };
}

/** Dos teléfonos Android de gama media para probar las dos apps, más el registro en Google Play. Supuesto, USD. */
export const TEST_PHONES: Range = { low: 2 * 150 + 25, high: 2 * 350 + 25 };

/** Equipo de laboratorio para el banco HIL. Supuesto, USD. */
export const LAB_EQUIPMENT: Range = { low: 2000, high: 6000 };

const KITS = scaled(benchKitUsd(), 3);
const UNITS = scaled(automotiveUnitUsd(), 5);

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
      { profile: "mobile", fte: 1 },
      { profile: "qa", fte: 1 },
      { profile: "sec", fte: 0.3 },
    ],
    extras: [
      {
        name: "Revisión externa de seguridad (F1-13)",
        currency: "USD",
        low: 6000,
        high: 18000,
        note: "Pentest de borde, sincronización y nube simulada; firma especialista",
        sources: ["pentest-dragonjar", "pentest-tirescue"],
      },
      { name: "CI, runners y nube de pruebas", currency: "COP", low: 4, high: 10, note: "Supuesto, durante toda la fase", sources: [] },
      {
        name: "Teléfonos Android de prueba y cuenta de Google Play",
        currency: "USD",
        low: TEST_PHONES.low,
        high: TEST_PHONES.high,
        note: "Supuesto: dos gamas de teléfono para las apps del operador y del conductor",
        sources: [],
      },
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
      {
        name: "Tres kits de banco, uno por uso: desarrollo, HIL dedicado y repuesto",
        currency: "USD",
        low: KITS.low,
        high: KITS.high,
        note: "BOM candidata con precios de lista, puesta en Colombia; varias piezas son supuesto (ver el detalle por pieza)",
        sources: ["pi5-canakit", "sim7600-waveshare", "cam3-adafruit"],
      },
      {
        name: "Equipos de laboratorio y banco HIL",
        currency: "USD",
        low: LAB_EQUIPMENT.low,
        high: LAB_EQUIPMENT.high,
        note: "Supuesto: fuente programable, osciloscopio, relés, caja RF",
        sources: [],
      },
      {
        name: "Pruebas térmicas y precumplimiento EMC",
        currency: "USD",
        low: 3000,
        high: 9000,
        note: "2 a 3 días de laboratorio externo",
        sources: ["emc-integratr", "emc-compower"],
      },
      {
        name: "Revisión eléctrica por persona calificada (F2-07)",
        currency: "COP",
        low: 6,
        high: 15,
        note: "Supuesto; requisito para salir de banco",
        sources: [],
      },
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
      {
        name: "Equipos automotrices para 5 camiones",
        currency: "USD",
        low: UNITS.low,
        high: UNITS.high,
        note: "Unidad para camión: kit de banco sin la caja de banco, más DC-DC automotriz, batería de respaldo con BMS, gabinete sellado y arnés; varias piezas son supuesto (ver el detalle por pieza)",
        sources: ["pi5-canakit", "sim7600-waveshare", "dcdc-amazon"],
      },
      {
        name: "Instalación y desinstalación (5 camiones)",
        currency: "COP",
        low: 7.5,
        high: 17.5,
        note: "Supuesto: materiales y horas de taller",
        sources: [],
      },
      {
        name: "Asesoría legal: datos personales y grabación (U-06)",
        currency: "COP",
        low: 12,
        high: 35,
        note: "Supuesto; Ley 1581 de 2012, consentimientos",
        sources: [],
      },
      { name: "Datos celulares del piloto", currency: "COP", low: 1.8, high: 3.6, note: "Supuesto: 5 SIM durante 6 meses", sources: [] },
      {
        name: "Nube del piloto y almacenamiento de evidencia",
        currency: "COP",
        low: 3,
        high: 9,
        note: "Supuesto; si no se usa la nube de TruckBI",
        sources: [],
      },
      {
        name: "Desplazamientos y viáticos de campo",
        currency: "COP",
        low: 8,
        high: 20,
        note: "Supuesto: visitas a camión y simulacros",
        sources: [],
      },
    ],
  },
];

/** Reserva para imprevistos sobre el subtotal: 15 % en el escenario bajo, 20 % en el alto. */
export const CONTINGENCY = { low: 0.15, high: 0.2 } as const;

/** Tasa de cambio por defecto (COP por USD), redondeada de la del 24 de noviembre de 2026. */
export const DEFAULT_COP_PER_USD = 3500;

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

/** Un extra en millones de COP con la tasa dada. */
export function extraCop(extra: Extra, copPerUsd: number): Range {
  if (extra.currency === "COP") return { low: extra.low, high: extra.high };
  if (!isValidRate(copPerUsd)) throw new RangeError("La tasa de cambio debe ser un número positivo y finito");
  return { low: (extra.low * copPerUsd) / 1_000_000, high: (extra.high * copPerUsd) / 1_000_000 };
}

/** Costo mensual del equipo de una fase (millones COP/mes). */
export function monthlyBurn(phase: PhaseCost, profiles: readonly Profile[] = PROFILES): Range {
  let low = 0;
  let high = 0;
  for (const slot of phase.team) {
    const rate = profileRate(findProfile(slot.profile, profiles));
    low += slot.fte * rate.low;
    high += slot.fte * rate.high;
  }
  return { low, high };
}

export function phaseTotals(
  phase: PhaseCost,
  copPerUsd: number = DEFAULT_COP_PER_USD,
  profiles: readonly Profile[] = PROFILES,
): PhaseTotals {
  const burn = monthlyBurn(phase, profiles);
  const labor = { low: burn.low * phase.months[0], high: burn.high * phase.months[1] };
  const extras = phase.extras.reduce(
    (acc, e) => {
      const c = extraCop(e, copPerUsd);
      return { low: acc.low + c.low, high: acc.high + c.high };
    },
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
  copPerUsd: number = DEFAULT_COP_PER_USD,
  phases: readonly PhaseCost[] = PHASES,
  profiles: readonly Profile[] = PROFILES,
): ProjectTotals {
  const rows = phases.map((p) => phaseTotals(p, copPerUsd, profiles));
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

export interface PurchaseLine {
  readonly id: "bench" | "truck" | "phones" | "lab";
  readonly name: string;
  readonly qty: number;
  /** USD por unidad, puesto en Colombia. */
  readonly unit: Range;
  readonly note: string;
}

/**
 * Hardware a comprar para lanzar un MVP funcional: un kit de banco para desarrollar, una unidad automotriz
 * para el primer camión, los teléfonos de prueba de las apps y el equipo de laboratorio básico.
 */
export const MVP_PURCHASE: readonly PurchaseLine[] = [
  { id: "bench", name: "Kit de banco", qty: 1, unit: benchKitUsd(), note: "Un solo kit para desarrollar y probar en HIL; no incluye repuesto. En la Fase 2 se pasa a tres, uno por uso" },
  { id: "truck", name: "Unidad para el primer camión", qty: 1, unit: automotiveUnitUsd(), note: "Kit de banco sin la caja de banco, más DC-DC automotriz, batería de respaldo con BMS, gabinete sellado y arnés" },
  { id: "phones", name: "Teléfonos Android y cuenta de Google Play", qty: 1, unit: TEST_PHONES, note: "Supuesto: dos teléfonos de gama media" },
  { id: "lab", name: "Equipo de laboratorio básico", qty: 1, unit: LAB_EQUIPMENT, note: "Supuesto: fuente programable, osciloscopio, relés y caja RF" },
];

/** Total de la compra del MVP en USD. */
export function mvpPurchaseUsd(lines: readonly PurchaseLine[] = MVP_PURCHASE): Range {
  return lines.reduce((acc, l) => ({ low: acc.low + l.qty * l.unit.low, high: acc.high + l.qty * l.unit.high }), { low: 0, high: 0 });
}

/** Supuestos del presupuesto global, tal como se publican en el sitio y en los documentos. */
export const COST_ASSUMPTIONS: readonly string[] = [
  "Tarifa de cada perfil = salario sénior de mercado en Colombia × 1,52 de factor prestacional × 1,3 a 1,6 de margen de la firma. Los salarios salen de Levels.fyi, 4Geeks, Indeed, beBee y Computrabajo (noviembre de 2026). Como contraste, las tarifas nearshore publicadas para sénior en Colombia van de USD 40 a 90 por hora según la fuente; la tarifa alta de arquitectura queda cerca de ese techo, por encima de lo que publica Sourcefit (USD 40 a 70).",
  "Escenario bajo: menos meses, salario bajo y margen bajo. Escenario alto: más meses, salario alto y margen alto.",
  "El MVP 1 incluye una persona de desarrollo Android para las apps del operador y del conductor. Su banda salarial es un supuesto: la misma de frontend.",
  "Duración pensada para un equipo contratado de este tamaño: 5 a 6 meses de software, 4 a 5 de banco y 6 a 7 de piloto con 5 camiones durante 60 a 90 días.",
  "Hardware con precios de lista públicos de la BOM candidata (Raspberry Pi 5, cámara, módem LTE con GNSS), más 15 a 35 % de envío y aranceles. Los componentes sin precio consultado están marcados como supuesto. La BOM real se cotiza en el Sprint H0 (U-04).",
  "Compras en el exterior en dólares, a 3.500 COP por USD (TRM del 24 de noviembre de 2026: 3.505,92).",
];

/** Lo que el presupuesto global no incluye. */
export const COST_EXCLUSIONS: readonly string[] = [
  "IVA del 19 % sobre servicios.",
  "La integración con TruckBI, que depende de auditar su repositorio y su API.",
  "Certificación automotriz y escala más allá de 5 camiones.",
  "La operación del monitoreo 24/7 durante el piloto.",
];
