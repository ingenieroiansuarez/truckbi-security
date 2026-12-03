/**
 * Contenido del sitio tomado de la documentación del repo (docs/). Cada bloque cita su fuente.
 * Actualizar aquí cuando cambie el roadmap o la BOM; el sitio no inventa datos del camión.
 */

import type { HardwareId } from "./costs";

export type SprintStatus = "done" | "active" | "pending";

export interface Sprint {
  readonly id: string;
  readonly name: string;
  readonly status: SprintStatus;
}

export interface Phase {
  readonly number: 1 | 2 | 3;
  readonly name: string;
  readonly where: string;
  readonly goal: string;
  readonly exit: readonly string[];
  readonly sprints: readonly Sprint[];
}

/** Fuente: docs/roadmap/ROADMAP.md (vista general) y docs/producto/MVP_Y_FASES.md. */
export const PHASES: readonly Phase[] = [
  {
    number: 1,
    name: "MVP de software",
    where: "Simulación en Windows + WSL2, Docker y CI",
    goal: "Demostrar con evidencia reproducible que detección, persistencia, evidencia y sincronización funcionan sin hardware ni nube real.",
    exit: [
      "Los 21 escenarios pasan y son deterministas (3 replays con hash idéntico)",
      "Pérdida de señal nunca produce alerta ni robo",
      "1.000 kill -9 sin perder un solo evento confirmado",
      "72 h offline sin pérdidas ni duplicados",
      "Revisión externa de seguridad por especialista",
    ],
    sprints: [
      { id: "0", name: "Fundación: metodología, ADRs, contratos", status: "done" },
      { id: "1", name: "Esqueleto, contratos y reloj virtual", status: "done" },
      { id: "2", name: "Journal SQLite, inbox y replay", status: "done" },
      { id: "3", name: "Reducer de estados y motor de reglas", status: "done" },
      { id: "4", name: "Outbox, sincronización y nube mock", status: "active" },
      { id: "5", name: "Simulador web", status: "pending" },
      { id: "6", name: "Identidad, pánico, tamper y auditoría", status: "pending" },
      { id: "7", name: "Evidencia: clips de video cifrados", status: "pending" },
      { id: "7B", name: "Apps Android del operador y del conductor", status: "pending" },
      { id: "8", name: "21 escenarios y campaña de fallas", status: "pending" },
      { id: "9", name: "Empaquetado ARM64 y endurecimiento", status: "pending" },
      { id: "10", name: "Experimento de visión (no bloquea)", status: "pending" },
      { id: "11", name: "Cierre de Fase 1", status: "pending" },
    ],
  },
  {
    number: 2,
    name: "Del software al hardware",
    where: "Banco de pruebas de laboratorio",
    goal: "Correr el mismo software sobre el computador de borde con sensores reales y medir lo que la simulación no mide: energía, temperatura, cortes y latencia.",
    exit: [
      "Mismas transiciones de estado en banco que en simulación",
      "500 cortes abruptos de energía sin journals corruptos",
      "8 h a 60 °C de cabina sin degradar el rendimiento (provisional)",
      "1.000 clips con al menos 99 % de captura",
      "BOM validada con costos y proveedores en Colombia",
    ],
    sprints: [
      { id: "H0", name: "BOM, compra y armado del banco", status: "pending" },
      { id: "H1", name: "Plataforma Raspberry Pi y despliegue", status: "pending" },
      { id: "H2", name: "Sensores vía ESP32 y banco HIL", status: "pending" },
      { id: "H3", name: "Energía, RTC, GNSS y celular", status: "pending" },
      { id: "H4", name: "NFC real, elemento seguro y cámara", status: "pending" },
      { id: "H5", name: "Teltonika e inspección del camión", status: "pending" },
      { id: "H6", name: "OTA firmado, térmica y cierre", status: "pending" },
    ],
  },
  {
    number: 3,
    name: "Del hardware al camión",
    where: "Kenworth T880 y Peterbilt en Colombia",
    goal: "Instalar en camiones reales, operar de forma segura y medir el desempeño durante un piloto de 2 a 5 camiones por 60 a 90 días.",
    exit: [
      "0 incidentes de seguridad causados por el sistema",
      "Dispositivo operativo al menos 99 % del tiempo con el camión encendido",
      "0 eventos confirmados perdidos entre camión y nube",
      "100 % de los simulacros pactados detectados con evidencia",
      "Informe del piloto y decisión de escalar",
    ],
    sprints: [
      { id: "C0", name: "Preparación legal, operativa y de instalación", status: "pending" },
      { id: "C1", name: "Camión 1 en modo sombra (2 semanas o más)", status: "pending" },
      { id: "C2", name: "Ajuste de reglas y alertas activas", status: "pending" },
      { id: "C3", name: "Expansión a 2 a 5 camiones", status: "pending" },
      { id: "C4", name: "Operación del piloto, 60 a 90 días", status: "pending" },
      { id: "C5", name: "Informe del piloto y decisión", status: "pending" },
    ],
  },
];

export interface Port {
  readonly port: string;
  readonly role: string;
  readonly simulated: string;
  readonly physical: string;
}

/** Fuente: docs/arquitectura/ARQUITECTURA.md, tabla de puertos. */
export const PORTS: readonly Port[] = [
  { port: "SensorSource", role: "Puertas, tamper y pánico", simulated: "Fuente simulada por escenario", physical: "ESP32-S3 por serial autenticado" },
  { port: "VideoSource", role: "Cámara de cabina", simulated: "Archivo de video", physical: "Camera Module 3 Wide NoIR" },
  { port: "PowerStatusSource", role: "Energía principal y respaldo", simulated: "Simulada", physical: "Medición de energía y BMS" },
  { port: "PositionSource", role: "Posición del vehículo", simulated: "Coordenadas marcadas como simuladas", physical: "GNSS o Teltonika" },
  { port: "TelemetrySource", role: "Ignición, velocidad, RPM", simulated: "Simulada", physical: "Teltonika (si el modelo lo permite) o J1939 solo lectura" },
  { port: "IdentityVerifier", role: "Identidad del conductor", simulated: "Reto-respuesta simulado", physical: "Lector NFC + elemento seguro" },
  { port: "KeyStore", role: "Llaves de evidencia e identidad", simulated: "En software (solo desarrollo)", physical: "Elemento seguro o TPM 2.0" },
  { port: "EventStore", role: "Journal de eventos", simulated: "SQLite WAL", physical: "SQLite WAL en SSD" },
  { port: "IncidentPublisher", role: "Envío a la nube", simulated: "Nube mock", physical: "TruckBI, tras la auditoría" },
  { port: "Clock", role: "Tiempo", simulated: "Reloj virtual determinista", physical: "Reloj del sistema + RTC + hora GNSS" },
];

export type ModuleStatus = "done" | "active" | "pending";

export interface SoftwareModule {
  readonly name: string;
  readonly what: string;
  readonly tech: string;
  readonly sprint: string;
  readonly status: ModuleStatus;
}

/** Fuente: docs/roadmap/ROADMAP.md y docs/sprints/SPRINT-0{1,2,3}.md. */
export const MODULES: readonly SoftwareModule[] = [
  { name: "Contratos de eventos", what: "Schema v1 con payload tipado por tipo de evento; simulador y hardware emiten lo mismo", tech: "JSON Schema, Pydantic v2", sprint: "1", status: "done" },
  { name: "Reloj virtual e identidad de eventos", what: "Tiempo determinista e IDs reproducibles por semilla", tech: "Python 3.12", sprint: "1", status: "done" },
  { name: "Journal local", what: "Registro append-only que sobrevive a cortes, con deduplicación, replay y retención por prioridad", tech: "SQLite WAL", sprint: "2", status: "done" },
  { name: "Reducer y motor de reglas", what: "Cuatro máquinas de estado y reglas deterministas con traza de causalidad", tech: "Python puro", sprint: "3", status: "done" },
  { name: "Outbox y sincronización", what: "Meta: cada incidente llega a la nube una sola vez, aunque la red falle días", tech: "FastAPI, backoff con jitter", sprint: "4", status: "active" },
  { name: "Simulador web", what: "Operar y reproducir escenarios desde el navegador", tech: "React, TypeScript, Vite", sprint: "5", status: "pending" },
  { name: "Identidad y auditoría", what: "NFC + PIN con reto-respuesta, pánico discreto y registro encadenado por hash", tech: "argon2id, cadena de hashes", sprint: "6", status: "pending" },
  { name: "Evidencia cifrada", what: "Clips de incidente cifrados, recuperables solo por personal autorizado", tech: "AES-256-GCM, llaves envueltas", sprint: "7", status: "pending" },
  { name: "App Android del operador", what: "Recibe incidentes, muestra la evidencia y los cierra en dos pasos firmados", tech: "Kotlin, Android", sprint: "7B", status: "pending" },
  { name: "App Android del conductor", what: "Pánico que llega al camión por un enlace local, sin depender de la nube, e identidad como complemento de NFC + PIN. No puede cerrar ni ocultar un incidente (ADR-0019)", tech: "Kotlin, Android", sprint: "7B", status: "pending" },
  { name: "Imágenes ARM64", what: "El mismo software listo para el computador de borde", tech: "Docker multi-arquitectura", sprint: "9", status: "pending" },
];

export interface BomItem {
  readonly name: string;
  readonly candidate: string;
  readonly why: string;
  readonly group: "computo" | "sensado" | "seguridad" | "energia";
  /** Ilustración del componente (HardwareArt), si la hay. */
  readonly art?: HardwareId;
}

/** Fuente: docs/hardware/HARDWARE.md §2. BOM candidata; se aprueba en el Sprint H0. */
export const BOM: readonly BomItem[] = [
  { group: "computo", name: "Computador de borde", art: "pi5", candidate: "Raspberry Pi 5, 8 GB", why: "Corre el núcleo de decisión. No es de grado automotriz: si falla la prueba térmica o de energía, se evalúa un computador industrial ARM64." },
  { group: "computo", name: "Almacenamiento", art: "ssd", candidate: "SSD USB de 128 a 256 GB", why: "Guarda journal y evidencia. Se valida que respete fsync." },
  { group: "computo", name: "Conectividad", art: "modem", candidate: "Módem LTE y GNSS, o datos del Teltonika", why: "Depende del modelo de Teltonika instalado (U-02)." },
  { group: "sensado", name: "Placa de sensores", art: "esp32", candidate: "ESP32-S3", why: "Antirrebote, supervisión de líneas y protocolo autenticado con la Pi." },
  { group: "sensado", name: "Sensores discretos", art: "sensors", candidate: "2 de puerta, 1 tamper de gabinete, 1 botón de pánico", why: "Supervisados con resistencia de fin de línea: un cable cortado no se confunde con una puerta cerrada." },
  { group: "sensado", name: "Cámara", art: "camera", candidate: "Camera Module 3 Wide NoIR + IR", why: "Solo clips de incidente, sin grabación continua ni biometría." },
  { group: "sensado", name: "IMU (opcional)", candidate: "Acelerómetro y giróscopo", why: "Movimiento sin ignición." },
  { group: "seguridad", name: "Lector NFC", art: "nfc", candidate: "Clase PN532 o lector compatible con DESFire EV3 / NTAG 424 DNA", why: "Lee credenciales de reto-respuesta. MIFARE Classic y solo UID no se aceptan." },
  { group: "seguridad", name: "Elemento seguro", art: "secure-element", candidate: "ATECC608 o TPM 2.0", why: "Llaves de evidencia e identidad del dispositivo fuera del disco." },
  { group: "seguridad", name: "Reloj", art: "cooling-rtc", candidate: "RTC con batería", why: "Hora confiable aunque no haya señal." },
  { group: "computo", name: "Enfriamiento", art: "cooling-rtc", candidate: "Activo", why: "Se valida con la prueba térmica de banco (F2-04)." },
  { group: "energia", name: "Fuente de banco", candidate: "5,1 V / 5 A certificada", why: "Solo en banco. En el camión la reemplaza el DC-DC automotriz." },
  { group: "energia", name: "Protección de E/S", art: "io-protection", candidate: "Optoacopladores o acondicionamiento protegido", why: "Ninguna señal del vehículo llega directa a un GPIO de 3,3 V." },
  { group: "energia", name: "Alimentación en camión", art: "dcdc", candidate: "DC-DC automotriz, fusibles, BMS y batería certificada", why: "Protección contra load dump y transitorios (ISO 7637-2, ISO 16750-2)." },
];

export interface KeyFigure {
  readonly value: string;
  readonly label: string;
  readonly source: string;
}

/** Cifras del repositorio al 24 de noviembre de 2026, medidas sobre main. */
export const REPO_FIGURES: readonly KeyFigure[] = [
  { value: "4.023", label: "tests unitarios y de especificación pasan al cierre del Sprint 3", source: "docs/sprints/SPRINT-03.md" },
  { value: "100 %", label: "de líneas y ramas cubiertas en el núcleo", source: "Compuertas G06 y G07" },
  { value: "18", label: "decisiones de arquitectura registradas", source: "docs/arquitectura/adr" },
  { value: "21", label: "escenarios de amenaza y falla definidos", source: "docs/simulador/ESCENARIOS.md" },
];

export interface Benefit {
  readonly who: string;
  readonly gain: string;
  readonly detail: string;
}

/** Beneficios por actor. Fuente: docs/producto/MVP_Y_FASES.md y las reglas de ADR-0010. Son metas de diseño, no resultados medidos. */
export const BENEFITS: readonly Benefit[] = [
  {
    who: "La flota",
    gain: "Saber qué pasó, en qué orden y con qué prueba",
    detail: "Cada incidente llega con su línea de tiempo, la regla que lo disparó y el clip de video, aunque el camión haya estado horas sin señal.",
  },
  {
    who: "El conductor",
    gain: "Pedir ayuda sin que nadie pueda obligarlo a retirarla",
    detail: "El pánico es discreto y el conductor no puede cerrar un incidente. Un agresor no gana nada forzándolo a apagar la alerta.",
  },
  {
    who: "El operador de monitoreo",
    gain: "Menos falsas alarmas por zonas sin cobertura",
    detail: "Perder la señal se registra como conectividad, no como robo. El operador recibe incidentes con causa explicada, no ruido.",
  },
  {
    who: "La aseguradora o el cliente de la carga",
    gain: "Evidencia que se puede auditar",
    detail: "El registro local está encadenado (una clave del dispositivo para que no se pueda reescribir está prevista, con diseño pendiente) y la evidencia irá cifrada. Las reglas son deterministas: el mismo caso da la misma decisión.",
  },
];

export type Support = "yes" | "no" | "varies";

export interface ComparisonRow {
  readonly feature: string;
  readonly tracker: Support;
  readonly immobilizer: Support;
  readonly dashcam: Support;
  readonly guardian: Support;
}

/**
 * Comparación por categoría de producto, no contra marcas: describe lo típico de cada categoría y puede no
 * aplicar a un producto concreto. La columna de Guardian es el diseño (MVP_Y_FASES.md, ADR-0007 y ADR-0010).
 */
export const COMPARISON_COLUMNS = [
  { id: "tracker", name: "Rastreador GPS típico" },
  { id: "immobilizer", name: "Inmovilizador con corte remoto" },
  { id: "dashcam", name: "Cámara de tablero" },
  { id: "guardian", name: "Guardian" },
] as const;

export const COMPARISON: readonly ComparisonRow[] = [
  { feature: "Decide dentro del camión, sin depender de la red", tracker: "no", immobilizer: "varies", dashcam: "no", guardian: "yes" },
  { feature: "Guarda los eventos aunque se corte la energía", tracker: "varies", immobilizer: "varies", dashcam: "varies", guardian: "yes" },
  { feature: "Une sensores, video y ubicación en un solo incidente", tracker: "no", immobilizer: "no", dashcam: "no", guardian: "yes" },
  { feature: "Explica qué regla disparó cada alerta", tracker: "no", immobilizer: "no", dashcam: "no", guardian: "yes" },
  { feature: "No trata la pérdida de señal como robo", tracker: "varies", immobilizer: "varies", dashcam: "yes", guardian: "yes" },
  { feature: "No actúa sobre el motor ni las puertas", tracker: "yes", immobilizer: "no", dashcam: "yes", guardian: "yes" },
  { feature: "El conductor no puede cerrar la alerta", tracker: "varies", immobilizer: "varies", dashcam: "no", guardian: "yes" },
];

export interface MvpStage {
  readonly id: "MVP 1" | "MVP 2" | "MVP 3";
  readonly phase: 1 | 2 | 3;
  readonly name: string;
  readonly deliverables: readonly string[];
}

/** Los tres MVP siguen las tres fases del roadmap. MVP 1 incluye las dos apps Android por decisión de ian (24 de noviembre de 2026). */
export const MVPS: readonly MvpStage[] = [
  {
    id: "MVP 1",
    phase: 1,
    name: "Software, interfaces y apps",
    deliverables: [
      "Núcleo de borde: contratos, journal, reglas, outbox e identidad",
      "Nube de prueba con ingesta idempotente y acciones firmadas",
      "Simulador web para operar y reproducir escenarios",
      "App Android del operador: recibe incidentes, ve la evidencia y los cierra en dos pasos firmados",
      "App Android del conductor: identidad y pánico por enlace local al camión, sin poder cerrar incidentes (ADR-0019)",
      "21 escenarios de amenaza y falla, revisión externa de seguridad",
    ],
  },
  {
    id: "MVP 2",
    phase: 2,
    name: "Hardware en banco",
    deliverables: [
      "BOM comprada y banco armado",
      "El mismo software sobre Raspberry Pi 5 con sensores reales vía ESP32",
      "Energía, RTC, GNSS, LTE, NFC, elemento seguro y cámara reales",
      "Inspección del camión y lectura del Teltonika si el modelo lo permite, sin enviarle órdenes",
      "Actualización OTA firmada y prueba térmica",
    ],
  },
  {
    id: "MVP 3",
    phase: 3,
    name: "Pruebas en camiones",
    deliverables: [
      "Revisión legal, consentimiento de conductores y protocolo con el operador",
      "Camión 1 en modo sombra por al menos dos semanas",
      "Ajuste de reglas y alertas activas",
      "Piloto de 2 a 5 camiones durante 60 a 90 días",
      "Informe del piloto y decisión de escalar",
    ],
  },
];

export interface ScaleStage {
  readonly trucks: string;
  readonly needs: string;
}

/** Fuente: docs/roadmap/ROADMAP.md, "Después del piloto". Referencia, no planificado. */
export const SCALE_STAGES: readonly ScaleStage[] = [
  { trucks: "5 a 50", needs: "Enrolamiento seguro de dispositivos, certificados, OTA canario y flujos de soporte" },
  { trucks: "50 a 250", needs: "Ingesta durable en la nube, colas, almacenamiento de objetos, control de acceso por roles y consola de flota" },
  { trucks: "250 a 1.000", needs: "Autoescalado, cuotas por cliente, objetivos de servicio, recuperación regional y guardias de respuesta" },
];

export interface Milestone {
  readonly date: string;
  readonly what: string;
  readonly ref: string;
}

/** Fuente: historial de main en GitHub (fechas de fusión). */
export const MILESTONES: readonly Milestone[] = [
  { date: "2026-11-13", what: "Sprint 0: metodología, decisiones de arquitectura, contratos y CI de documentación", ref: "PR #1" },
  { date: "2026-11-13", what: "Sprint 1: esqueleto del monorepo, contratos de eventos y reloj virtual", ref: "PR #2" },
  { date: "2026-11-17", what: "Sprint 2: journal SQLite, inbox, replay y retención por prioridad", ref: "PR #3 a #9" },
  { date: "2026-11-18", what: "Sprint 3: reducer de estados y motor de reglas, con 10 rondas de verificación", ref: "PR #10 a #12" },
  { date: "En revisión", what: "Sprint 4: outbox, sincronización y nube de prueba", ref: "PR #13" },
  { date: "En revisión", what: "Este sitio para inversionistas", ref: "PR #14" },
];

export interface Pillar {
  readonly title: string;
  readonly text: string;
}

/** Qué hace Guardian, en tres verbos. Fuente: docs/producto/MVP_Y_FASES.md y ROADMAP (Sprints 4 y 7). */
export const PILLARS: readonly Pillar[] = [
  { title: "Detecta", text: "Puertas, pánico, tamper, energía, señal celular y GNSS alimentan cuatro máquinas de estado independientes: seguridad, conectividad, energía y salud del equipo." },
  { title: "Documenta", text: "Cada evento entra a un registro local que sobrevive a cortes de energía. Los clips de video del incidente se cifrarán con llaves guardadas fuera del disco (diseño del Sprint 7; hoy el almacén de llaves es simulado)." },
  { title: "Reporta", text: "Sin red, el equipo sigue decidiendo y guarda. Al volver la señal, cada incidente deberá llegar a la nube una sola vez, sin pérdidas ni duplicados: es la meta del Sprint 4, en curso." },
];

/** Reglas no negociables del diseño (CLAUDE.md, reglas 1 a 3). No hay forma de activarlas por configuración. */
/** Lo que hoy prueban los tests sobre las reglas de NEVER (ADV-0014-07, -98). Sale en el sitio y en los PDF. */
export const NEVER_NOTE =
  "Son reglas del diseño. No existe ningún adaptador de salida hacia el vehículo, y no hay forma de activarlas por configuración. Hoy los tests verifican que el núcleo no tiene puertos de actuación; las verificaciones del puente con el Teltonika y del canal con la nube llegan con sus sprints.";

/** Hacia el equipo del camión solo baja esto, siempre firmado, y nada de esto actúa sobre el vehículo (ADV-0014-97). */
export const INBOUND_SIGNED: readonly string[] = [
  "el cierre de un incidente por el operador, en dos acciones firmadas (ADR-0010)",
  "la configuración de las reglas, firmada y versionada",
  "la apertura de una ventana de mantenimiento, firmada por el operador",
  "las actualizaciones del software, firmadas (Fase 2)",
];

/** Los niveles del capítulo Construcción, en orden. index.astro los numera y la cifra del capítulo los cuenta. */
export const LEVELS: readonly string[] = [
  "El software: el mismo núcleo en las tres fases",
  "Módulos",
  "El hardware que se compra",
  "Cómo se conecta",
  "El gabinete, capa por capa",
  "Dónde va cada pieza en el camión",
];

export const NEVER: readonly string[] = [
  "No corta el motor ni inhibe el arranque.",
  "No bloquea puertas ni impide la salida de nadie.",
  "No escribe en el bus CAN ni envía órdenes al Teltonika.",
  "No interfiere señales de radio.",
  "No llama robo a una pérdida de señal: solo la registra como conectividad degradada.",
  "No deja que el conductor cierre un incidente, para que nadie pueda obligarlo a borrar la alerta.",
];

export interface ArchNode {
  readonly kicker: string;
  readonly title: string;
  readonly text: string;
}

/** Las cuatro piezas de la arquitectura y lo que cada una envía a la siguiente. Lo que baja al camión está en INBOUND_SIGNED. */
export const ARCH_NODES: readonly ArchNode[] = [
  { kicker: "El camión", title: "Sensores, cámara y Teltonika", text: "Producen señales. El Teltonika instalado se reutiliza solo para leer, si el modelo lo permite." },
  { kicker: "Guardian en cabina", title: "Decide y guarda", text: "Computador de borde con reglas deterministas y registro local. La evidencia se cifrará desde el Sprint 7. Funciona sin red." },
  { kicker: "Nube", title: "Diseñada para recibir una sola vez", text: "Ingesta idempotente con clientes separados. Primero una nube de prueba; luego TruckBI, tras auditar su API." },
  { kicker: "Operador humano", title: "Decide y escala", text: "Desde la app Android del operador, que se construye en el Sprint 7B. Solo él cierra un incidente, con dos acciones firmadas. El sistema no despacha autoridades." },
];

/** Lo que viaja entre una pieza y la siguiente de ARCH_NODES. */
export const ARCH_LINKS: readonly string[] = ["eventos", "incidentes, cuando hay red", "aviso"];

/** Cómo se trabaja. Fuente: docs/metodologia/METODOLOGIA.md y QUALITY_GATES.md. */
export const METHOD: readonly Pillar[] = [
  { title: "Cada línea tiene test.", text: "100 % de líneas y ramas en el núcleo, más mutation testing." },
  { title: "El autor nunca se revisa a sí mismo.", text: "Revisores adversariales independientes intentan romper cada cambio y sus hallazgos quedan publicados en el repo." },
  { title: "Seguridad y carga en cada sprint.", text: "Fuzzing, tests de abuso, inyección de fallas y perfiles de carga con umbrales que no se pueden relajar." },
  { title: "Todo por pull request.", text: "Cada decisión de arquitectura tiene su ADR y cada sprint su informe." },
];

export interface Step {
  readonly t: string;
  readonly s: string;
}

/** El recorrido de una señal, del sensor al operador. */
export const FLOW: readonly Step[] = [
  { t: "Sensores", s: "Puertas, pánico, tamper, energía, GNSS, cámara" },
  { t: "Evento normalizado", s: "Mismo contrato en simulación y hardware" },
  { t: "Journal local", s: "SQLite WAL, sobrevive a cortes" },
  { t: "Reglas", s: "Reducer determinista y explicable" },
  { t: "Incidente y evidencia", s: "Clip de video y traza de causalidad" },
  { t: "Outbox", s: "Diseñado para esperar la red el tiempo que haga falta (Sprint 4)" },
  { t: "Nube y operador", s: "Diseñada para recibir una sola vez cada evento" },
];

/** De la mesa al camión: los pasos de instalación (ROADMAP, Fase 3). */
export const INSTALL: readonly Step[] = [
  { t: "Inspección del camión", s: "Voltajes, puntos de conexión, J1939 de solo lectura, antenas y temperatura de cabina (H5)." },
  { t: "Diseño de arnés y protecciones", s: "DC-DC automotriz, fusibles y protección contra transitorios (C0)." },
  { t: "Ensayo en banco", s: "Instalación y desinstalación probadas con el arnés real antes de tocar un camión." },
  { t: "Instalación por técnico calificado", s: "Primero un camión. Checklist posinstalación y simulacros pactados con el conductor." },
  { t: "Modo sombra", s: "Al menos dos semanas detectando y registrando sin enviar alertas, para medir falsas alarmas." },
  { t: "Alertas activas", s: "Con el objetivo de falsas alarmas acordado, el operador empieza a recibir avisos." },
];

/** Capas del gabinete Guardian en el orden de armado. Las usan la vista 3D y su lugar en el HTML del servidor. */
export const ASSEMBLY_LAYERS = [
  { name: "Base del gabinete", detail: "Carcasa metálica con interruptor de tamper y entradas de arnés" },
  { name: "Batería de respaldo y BMS", detail: "Pensada para mantener el equipo con el camión apagado; la autonomía se mide en banco (F2-06)" },
  { name: "Fuente DC-DC automotriz", detail: "Protección contra load dump y transitorios, fusibles" },
  { name: "Placa de E/S aislada + ESP32-S3", detail: "Optoacopladores, antirrebote y supervisión de líneas" },
  { name: "Raspberry Pi 5 + RTC + elemento seguro", detail: "El núcleo de decisión; las llaves irán en el elemento seguro, no en el disco" },
  { name: "SSD de datos", detail: "Journal y clips (cifrado previsto en el Sprint 7)" },
  { name: "Módem LTE y GNSS", detail: "O datos del Teltonika, según su modelo" },
  { name: "Tapa con sensor de apertura", detail: "Abrirla genera un evento de tamper" },
] as const;
