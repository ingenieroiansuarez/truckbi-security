/**
 * Contenido del sitio tomado de la documentación del repo (docs/). Cada bloque cita su fuente.
 * Actualizar aquí cuando cambie el roadmap o la BOM; el sitio no inventa datos del camión.
 */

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
  { port: "TelemetrySource", role: "Ignición, velocidad, RPM", simulated: "Simulada", physical: "Teltonika o J1939 solo lectura" },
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
  { name: "Imágenes ARM64", what: "El mismo software listo para el computador de borde", tech: "Docker multi-arquitectura", sprint: "9", status: "pending" },
];

export interface BomItem {
  readonly name: string;
  readonly candidate: string;
  readonly why: string;
  readonly group: "computo" | "sensado" | "seguridad" | "energia";
}

/** Fuente: docs/hardware/HARDWARE.md §2. BOM candidata; se aprueba en el Sprint H0. */
export const BOM: readonly BomItem[] = [
  { group: "computo", name: "Computador de borde", candidate: "Raspberry Pi 5, 8 GB", why: "Corre el núcleo de decisión. No es de grado automotriz: si falla la prueba térmica o de energía, se evalúa un computador industrial ARM64." },
  { group: "computo", name: "Almacenamiento", candidate: "SSD USB de 128 a 256 GB", why: "Guarda journal y evidencia. Se valida que respete fsync." },
  { group: "computo", name: "Conectividad", candidate: "Módem LTE y GNSS, o datos del Teltonika", why: "Depende del modelo de Teltonika instalado (U-02)." },
  { group: "sensado", name: "Placa de sensores", candidate: "ESP32-S3", why: "Antirrebote, supervisión de líneas y protocolo autenticado con la Pi." },
  { group: "sensado", name: "Sensores discretos", candidate: "2 de puerta, 1 tamper de gabinete, 1 botón de pánico", why: "Supervisados con resistencia de fin de línea: un cable cortado no se confunde con una puerta cerrada." },
  { group: "sensado", name: "Cámara", candidate: "Camera Module 3 Wide NoIR + IR", why: "Solo clips de incidente, sin grabación continua ni biometría." },
  { group: "sensado", name: "IMU (opcional)", candidate: "Acelerómetro y giróscopo", why: "Movimiento sin ignición." },
  { group: "seguridad", name: "Lector NFC", candidate: "Clase PN532 o lector compatible con DESFire EV3 / NTAG 424 DNA", why: "Lee credenciales de reto-respuesta. MIFARE Classic y solo UID no se aceptan." },
  { group: "seguridad", name: "Elemento seguro", candidate: "ATECC608 o TPM 2.0", why: "Llaves de evidencia e identidad del dispositivo fuera del disco." },
  { group: "seguridad", name: "Reloj", candidate: "RTC con batería", why: "Hora confiable aunque no haya señal." },
  { group: "computo", name: "Enfriamiento", candidate: "Activo", why: "Se valida con la prueba térmica de banco (F2-04)." },
  { group: "energia", name: "Fuente de banco", candidate: "5,1 V / 5 A certificada", why: "Solo en banco. En el camión la reemplaza el DC-DC automotriz." },
  { group: "energia", name: "Protección de E/S", candidate: "Optoacopladores o acondicionamiento protegido", why: "Ninguna señal del vehículo llega directa a un GPIO de 3,3 V." },
  { group: "energia", name: "Alimentación en camión", candidate: "DC-DC automotriz, fusibles, BMS y batería certificada", why: "Protección contra load dump y transitorios (ISO 7637-2, ISO 16750-2)." },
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
  { value: "17", label: "decisiones de arquitectura registradas", source: "docs/arquitectura/adr" },
  { value: "21", label: "escenarios de amenaza y falla definidos", source: "docs/simulador/ESCENARIOS.md" },
];
