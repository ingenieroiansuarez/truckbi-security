# Roadmap sprint por sprint

Este documento es el mapa de principio a fin. Toda sesión que trabaje en el repo empieza aquí: busca el **sprint activo**, lee su objetivo y criterios de salida, y no hace trabajo de sprints futuros sin acuerdo de ian.

**Sprint activo: Sprint 4 (Outbox, sincronización y nube mock).** El Sprint 0 se cerró con el PR #1 y el Sprint 1 con el PR #2 (13 de noviembre de 2026); el Sprint 2 con los PR #3 a #9 (14 a 17 de noviembre) y el Sprint 3 con los PR #10 y #11 (18 de noviembre), todos fusionados por ian.

## Cómo leer este roadmap

- Un sprint es una **unidad de alcance**, no una fecha. Duración nominal: 1 a 2 semanas. Las duraciones se recalibran con la velocidad medida al cerrar los Sprints 2 y 4.
- **Todos** los sprints cumplen la [Definición de Hecho de sprint](../metodologia/METODOLOGIA.md#51-definición-de-hecho-de-un-sprint) y tienen prueba de seguridad y de carga. Un sprint sin código ni hardware que medir pide una exención de carga explícita, que solo vale con la aprobación escrita de ian. En cada sprint se detalla **qué** se prueba en cada categoría; las categorías que no se listan siguen la DoD general (por ejemplo, todo código nuevo lleva unitarios, integración y E2E aunque la línea no lo repita).
- "Adv" lista los enfoques **adicionales**. Los enfoques **A, B y C son siempre obligatorios** en todo sprint con código (H y C en sprints solo de documentación). Ver [PRUEBAS_ADVERSARIALES.md](../metodologia/PRUEBAS_ADVERSARIALES.md) §3.
- **(zona crítica)** marca los sprints que tocan una zona crítica de METODOLOGIA §3.2: llevan al menos dos adversarios independientes y tests de especificación previos.
- Las compuertas e invariantes se exigen desde el sprint de su columna *Desde* (QUALITY_GATES y METODOLOGIA §9).
- Nomenclatura: "Sprint N" es un sprint; "SNN" (dos dígitos) es un escenario; "TB-N" es un paso de la línea de integración con TruckBI; "T0N" es una amenaza.
- Las incógnitas (U-xx) están en [INCOGNITAS.md](INCOGNITAS.md).
- Al cerrar un sprint se escribe `docs/sprints/SPRINT-NN.md` y se actualiza la línea "Sprint activo".

## Vista general

```text
FASE 1 · MVP de software
  Sprint 0  Fundación (documentación y CI de docs)          ✓ PR #1
  Sprint 1  Esqueleto, contratos y reloj virtual            ✓ PR #2
  Sprint 2  Journal SQLite, inbox y replay                  ✓ PR #3 a #9
  Sprint 3  Reducer de estados y motor de reglas            ✓ PR #10 y #11
  Sprint 4  Outbox, sincronización y nube mock              ← en curso
  Sprint 5  Simulador web
  Sprint 6  Identidad, pánico, tamper y auditoría
  Sprint 7  Evidencia: video de archivo, clips y cifrado
  Sprint 7B Apps Android del operador y del conductor
  Sprint 8  Biblioteca completa de escenarios y campaña de fallas
  Sprint 9  Empaquetado ARM64 y endurecimiento
  Sprint 10 Experimento de visión (no bloquea la salida)
  Sprint 11 Cierre de Fase 1
  Líneas paralelas: TB (integración TruckBI), M (mantenimiento)

FASE 2 · Del software al hardware (banco)
  H0  BOM, compra y armado del banco
  H1  Plataforma Raspberry Pi y despliegue
  H2  Sensores discretos vía ESP32 y banco HIL
  H3  Energía, RTC, GNSS y celular
  H4  NFC real, elemento seguro y cámara real
  H5  Teltonika e inspección del camión
  H6  OTA firmado, térmica y cierre de Fase 2

FASE 3 · Del hardware al camión (piloto)
  C0  Preparación legal, operativa y de instalación
  C1  Camión 1 en modo sombra
  C2  Ajuste de reglas y activación de alertas en camión 1
  C3  Expansión a 2–5 camiones
  C4  Operación del piloto (60–90 días)
  C5  Informe del piloto y decisión
```

---

## FASE 1: MVP de software

### Sprint 0: Fundación

- **Objetivo:** dejar la metodología, el MVP, el roadmap, la arquitectura y los contratos escritos y revisados antes de escribir código.
- **Entregables:** `CLAUDE.md`, metodología, protocolo adversarial, compuertas de calidad, MVP y fases, roadmap, incógnitas, ADRs 0001–0012, protocolo de eventos y schema v1 corregidos, escenarios, modelo de amenazas, registro de riesgos, hardware, auditoría TruckBI, plantilla de PR, CI de documentación (G14, G18, G23).
- **Tests:** no hay código de aplicación. CI valida schemas y ejemplos (G18), secretos (G14) y documentación (G23).
- **Adv (zona crítica):** H (documentación), C (invariantes) y G (contratos), con dos adversarios independientes y un verificador distinto.
- **Seguridad:** gitleaks con reglas propias para PIN, UID y cédula; acciones del CI fijadas por SHA; modelo de amenazas inicial; ataque adversarial a los schemas (enfoques C, E, G).
- **Carga:** no hay código que medir. Exención de carga **aprobada por ian el 13 de noviembre de 2026** (decisión 1 del PR #1).
- **Salida:** PR revisado adversarialmente, hallazgos cerrados y fusionado por ian.

### Sprint 1: Esqueleto, contratos y reloj virtual (zona crítica)

- **Objetivo:** monorepo ejecutable con todas las compuertas de CI encendidas desde el primer archivo de código.
- **Entregables:**
  - Monorepo según ADR-0006: `uv` workspace para Python 3.12, `pnpm` para TS (solo estructura de TS en este sprint).
  - CI con G01, G02, G04–G07, G09, G10, G13–G18, G23.
  - `packages/contracts`: schema v1 con payload tipado por `event_type`, modelos Pydantic v2 generados o validados contra el schema, schema de escenarios.
  - `packages/domain`: reloj virtual determinista (`Clock` puerto + `VirtualClock`), generador de IDs determinista por semilla.
  - Fuente de sensores simulada (`SimulatedSensorSource`) que produce eventos válidos.
  - Runner de escenarios mínimo (carga, valida, reproduce eventos en el reloj virtual).
  - Tests de arquitectura INV-01 (a) e INV-06; test de schema INV-07.
  - Tests en `bats` para `tools/check-invalid-examples.sh` (excepción del Sprint 0, aprobada por ian el 13 de noviembre de 2026).
  - Matriz de trazabilidad inicial `docs/trazabilidad/MATRIZ.md`.
- **Unitarios:** reloj virtual (avance, orden, empates), validación de cada tipo de evento, generador de IDs.
- **Integración:** fuente simulada → validación → lista de eventos; runner carga escenarios desde disco.
- **E2E:** CLI `guardian scenario validate` y `guardian scenario run S06` cargan el escenario, reproducen sus eventos en el reloj virtual y reportan la secuencia entregada. Las aserciones de estado (`expect`) se activan en el Sprint 3, cuando existe el reducer; hasta entonces el runner las informa como "pendiente (Sprint 3)" sin darlas por cumplidas.
- **Adv:** A, B, C, G. Tests de especificación del reloj y del schema escritos por un especificador.
- **Seguridad:** G15–G17; fuzzing del validador de eventos (hypothesis, entradas arbitrarias JSON).
- **Carga:** línea base de throughput de validación de eventos (eventos/s) guardada en `perf/baselines/`.
- **Salida:** `guardian scenario run` funciona; todas las compuertas activas en verde; INV-01/06/07 en verde.

### Sprint 2: Journal SQLite, inbox y replay (zona crítica)

- **Objetivo:** ningún evento aceptado se pierde ni se duplica, aunque el proceso muera.
- **Entregables:** `EventStore` sobre SQLite WAL con disciplina de un solo escritor; migraciones versionadas; inbox con deduplicación por `event_id`; secuencia de dispositivo persistida (ADR-0011); replay ordenado; `PRAGMA integrity_check` al arrancar; presupuesto de disco y política de retención por prioridad (ADR-0012); harness de inyección de fallas (kill -9, disco lleno, WAL truncado).
- **Unitarios:** reglas de orden, deduplicación, cálculo de presupuesto, migraciones (cada una).
- **Integración:** SQLite real: append, replay, reinicio, migración de versión N a N+1.
- **E2E:** S11 y S12 con sus expectativas del Sprint 2 (nivel journal: sin pérdidas, sin duplicados, replay en orden de secuencia). Test de que cada tipo de evento tiene prioridad en ADR-0012.
- **Adv:** D.
- **Seguridad:** tests de abuso de persistencia (tamaños, rutas, inyección SQL vía payload); revisión de permisos de archivo de la base.
- **Carga:** P1 (ingesta sostenida) y P2 (ráfaga) contra el journal en la máquina de referencia (QUALITY_GATES §0, se registra en `perf/REFERENCIA.md`). La medición puede endurecer los umbrales provisionales, nunca relajarlos sin el procedimiento de bajar umbral. Inundación de `identity.failed` y de `tamper.detected`, un test por cada motivo, contra las dos sub-reservas (ADR-0012, T25).
- **Salida:** 100 iteraciones de kill -9 en CI sin pérdidas (1 000 en el cierre de fase); P1 y P2 en verde; mutación activada (G08).

### Sprint 3: Reducer de estados, motor de reglas e incidentes (zona crítica)

- **Objetivo:** el sistema decide de forma determinista, explicable y segura.
- **Entregables:** reducer puro de estados ortogonales (seguridad, conectividad, energía, salud del dispositivo; ADR-0010); motor de reglas con reglas declarativas versionadas y traza de causalidad por decisión; decisiones de incidente en el dominio (`incident.created/updated`, `security.state_changed`), incluido el flujo de `incident.action` de ADR-0010 regla 5 en el edge; escenarios S01–S07, S10, S21 en verde, y S11–S12 con sus expectativas de estado. El reducer lee del store la cuarentena (`quarantined()`), la evidencia de P0 en conflicto (`p0_conflicts()`), `budget().degraded` y las ventanas de inundación abiertas (`open_flood_windows()`, con sus `sensor_ids`): un `tamper.detected` agregado cuenta como evidencia desde su ventana, antes de que su resumen llegue al journal (ADR-0012, ADV-0005-56); un P0 en conflicto marca `DEGRADED` la salud de su dispositivo con el evento en la traza; una fila en cuarentena, `damaged > 0` o `rolled_back` (del store entero, no de un dispositivo) marcan `DEGRADED` la salud de todos (ADV-0003-58, decisión de ian del 2026-11-13); si un `panic.pressed` en conflicto también abre el flujo de pánico lo fija el especificador del Sprint 3 con ian.
- **Unitarios:** cada transición de cada máquina de estados; cada regla con sus casos verdadero/falso; tabla de transiciones completa (también las prohibidas).
- **Integración:** journal → reducer → proyección; reinicio → mismo estado.
- **E2E:** S01–S07, S10, S11, S12, S21; replay ×3 con hash idéntico.
- **Adv:** H. Tests de especificación de esos escenarios escritos por un especificador antes de implementar.
- **Seguridad:** property-based test de INV-02 (ninguna secuencia de pérdidas de señal, latidos ausentes y fallas por enlace llega a `ALERT` ni a `INCIDENT`); intento adversarial de forzar `INCIDENT`, cerrar un incidente sin operador o emitir comandos con secuencias manipuladas; límites duros de configuración (ADR-0010 regla 7).
- **Carga:** evaluación de reglas p95 ≤ 500 ms con 50 eventos/s; reducer con 1 millón de eventos en replay (tiempo y memoria).
- **Salida:** esos escenarios deterministas; INV-02 (edge), INV-03, INV-04 e INV-06 (S21) en verde con propiedades.

### Sprint 4: Outbox, sincronización y nube mock (zona crítica)

- **Objetivo:** los incidentes llegan a la nube una y solo una vez, aunque la red falle durante días.
- **Entregables:** outbox transaccional de incidentes y eventos; cliente de sincronización con backoff exponencial y jitter, cola acotada, ACK por evento; `apps/mock-cloud` (FastAPI) con `POST /v1/devices/{device_id}/events:batch`, `GET /v1/devices/{device_id}/config`, `GET /v1/vehicles/{vehicle_id}/guardian/status`; `GET /v1/devices/{device_id}/actions` con acciones de operador firmadas; autenticación por dispositivo (credencial por dispositivo, tenant ligado a la credencial, nunca al payload); ADR del canal de acciones firmadas y de la credencial de dispositivo; monitor de latidos en mock-cloud que muestra la ausencia de latidos solo como conectividad (INV-02 en la nube); validaciones de ingest que el schema no puede expresar (PROTOCOLO §1); puerto de salida instrumentado y lista negativa de rutas (INV-01 b y c); negociación de versión de schema; Docker Compose edge + mock-cloud.
- **Unitarios:** backoff, ventanas de reintento, mapeo de ACK, autorización.
- **Integración:** edge ↔ mock-cloud reales; 429/500/timeouts; reinicio a mitad de lote.
- **E2E:** S13 (72 h offline y sincronización), S18 (429/500); E2E de contrato de cada endpoint.
- **Adv:** D, E, F, G.
- **Seguridad:** suite de cruce de tenants; replay de lotes; suplantación de dispositivo; OWASP ZAP baseline contra mock-cloud; trivy y SBOM (G21, G22).
- **Carga:** P3 (backlog 72 h) y P4 (250 dispositivos en mock-cloud con k6).
- **Salida:** INV-05, INV-01 (b, c) e INV-02 en la nube en verde; 0 cruces de tenant; P3 y P4 en verde.

### Sprint 5: Simulador web

- **Objetivo:** ian puede operar, ver y reproducir escenarios desde el navegador.
- **Entregables:** `apps/simulator` (React + TS + Vite) con tipos generados del schema (sin contratos duplicados a mano); panel de estado, controles de eventos, línea de tiempo, inyección de fallas, velocidad de reproducción, reset/replay, exportación de traza; mapa con coordenadas marcadas como simuladas; la UI solo lee proyecciones y envía eventos por la API, nunca muta estado directo.
- **Unitarios:** componentes y hooks (vitest), cobertura G06/G07 en TS.
- **Integración:** cliente de API contra edge real en Compose.
- **E2E:** Playwright: correr S01, S03, S06 y S07 desde la UI y verificar estado e incidentes; exportar traza y reproducirla.
- **Adv:** E, H.
- **Seguridad:** CSP estricta, sin `dangerouslySetInnerHTML`, XSS vía campos de evento, CORS de la API local restringido, la API de inyección de eventos solo disponible en modo simulación.
- **Carga:** stream de estado (SSE/WebSocket) con 20 clientes y 50 eventos/s; tiempo de render de la línea de tiempo con 10 000 eventos.
- **Salida:** G03 y G12 en verde; demo de escenarios desde la UI.

### Sprint 6: Identidad, pánico, tamper y auditoría (zona crítica)

- **Objetivo:** el conductor se autentica sin que un UID copiado o un PIN robado basten, y toda acción de alta severidad queda auditada.
- **Entregables:** `IdentityVerifier` simulado con reto-respuesta (modelo de credencial tipo DESFire EV3/NTAG 424, ADR pendiente en H4); PIN con argon2id, límite de intentos y bloqueo progresivo; opción de PIN de coacción evaluada en ADR (decisión de ian, U-12); flujo de pánico discreto con cierre solo por operador; ventanas de mantenimiento autorizadas; tamper; registro de auditoría inmutable lógico (hash encadenado); escenarios S08, S14, S19, S20.
- **Unitarios:** verificación de reto, anti-replay, contadores de intentos, cadena de hashes, tope duro de duración de la ventana de mantenimiento en el edge (12 h; un `expires_at` mayor se recorta o se rechaza y queda auditado).
- **Integración:** identidad → reducer → incidente → auditoría.
- **E2E:** S08, S14, S19, S20; manipulación del log de auditoría detectada.
- **Adv:** E.
- **Seguridad:** fuerza bruta de PIN, replay de respuesta NFC, credencial de otro dispositivo, timing de comparación, conductor coaccionado intentando cerrar un incidente, test de propiedades de INV-07 (PIN y UID inyectados no aparecen en eventos, logs ni archivos).
- **Carga:** 100 intentos de autenticación/s con rechazo correcto y sin bloquear la ingesta de otros eventos.
- **Salida:** 100 % de acciones de alta severidad auditadas; INV-07 en verde.

### Sprint 7: Evidencia: video de archivo, clips y cifrado (zona crítica)

- **Objetivo:** cada incidente produce un clip cifrado, recuperable solo por quien está autorizado y borrado cuando vence su retención.
- **Entregables:** `VideoSource` desde archivo; búfer circular de pre-evento; extracción de clip; cifrado AES-256-GCM con llaves por clip envueltas por una llave maestra de un `KeyStore` abstracto (en software en Fase 1, elemento seguro en Fase 2); retención configurable; `POST /v1/incidents/{incident_id}/evidence:init` con URL de carga de corta duración en mock-cloud; escenario S09 (cámara no disponible).
- **Unitarios:** cálculo de ventana de clip, envoltura de llaves, metadatos, retención.
- **Integración:** video → clip → cifrado → disco → carga a mock-cloud → descarga y descifrado.
- **E2E:** S03 y S09 con evidencia; retención borra el clip y deja registro.
- **Adv:** D, E.
- **Seguridad:** clip ilegible sin llave, llave equivocada, nonce reutilizado (debe ser imposible), path traversal en nombre de clip, URL de carga vencida o reutilizada, metadatos que filtran datos personales.
- **Carga:** 10 clips concurrentes cifrándose mientras la ingesta corre a P1; presupuesto de disco al llenarse.
- **Salida:** F1-10 demostrado.

### Sprint 7B: Apps Android del operador y del conductor (zona crítica)

Decisión de ian del 24 de noviembre de 2026: el MVP 1 incluye dos APK. La arquitectura está en [ADR-0019](../arquitectura/adr/0019-apps-android-y-panico-desde-el-telefono.md): Kotlin nativo, pánico del teléfono por enlace local al edge (fuente `driver_app`), y la identidad del teléfono nunca marca el vehículo como atendido. **Antes de empezar:** PR de metodología con las herramientas de cobertura y mutación para Kotlin en QUALITY_GATES (ADV-0014-76).

- **Objetivo:** el operador atiende incidentes desde un teléfono y el conductor se identifica y pide ayuda desde el suyo, sin que la app del conductor pueda cerrar ni ocultar un incidente (regla 3, ADR-0010).
- **Entregables:** `apps/operator-android` (Kotlin): cola de incidentes, línea de tiempo, evidencia con URL de corta duración, cierre en dos acciones firmadas (R-007 y R-008) contra el canal de acciones del Sprint 4. `apps/driver-android` (Kotlin): identidad (complemento de NFC + PIN, nunca reemplazo) y pánico discreto; ninguna pantalla, API ni intent para cerrar, confirmar o descartar un incidente. Ambas sin datos personales reales ni secretos en el APK; llaves en el Android Keystore.
- **Unitarios:** view models, firma de acciones, validación de respuestas (cobertura G06/G07 en Kotlin).
- **Integración:** cada app contra mock-cloud y edge reales en Compose.
- **E2E:** emulador Android: el operador cierra y confirma un incidente de S03; el conductor presiona pánico y el incidente aparece en la app del operador; sin red hacia la nube, el pánico abre `INCIDENT` en el edge y el journal lo registra, y al volver la red llega al operador (ADR-0019); el conductor intenta cerrar y no puede.
- **Adv:** C, E, H.
- **Seguridad:** test de arquitectura de que el APK del conductor no contiene rutas de cierre; repetición y falsificación de acciones firmadas; almacenamiento local cifrado; certificado fijado; análisis estático del APK (MobSF o equivalente).
- **Carga:** 20 operadores conectados recibiendo incidentes a P1.
- **Salida:** F1-16 demostrado.

### Sprint 8: Biblioteca completa de escenarios y campaña de fallas (zona crítica)

- **Objetivo:** los 21 escenarios pasan y el sistema sobrevive a todo lo que se le puede hacer en simulación.
- **Entregables:** S15, S16, S17 y cualquier escenario faltante de S01–S21; modelo de reloj con deriva e incertidumbre; batería baja; campaña de 1 000 kill -9; 200 secuencias aleatorias por propiedad.
- **Unitarios:** manejo de deriva e incertidumbre del reloj; estados de energía.
- **Integración:** fallas combinadas (crash + red caída + disco casi lleno).
- **E2E:** S01–S21 × 3 replays; prueba de 30 días simulados (F1-05).
- **Adv:** D, F.
- **Seguridad:** barrido completo de sprint + fuzzing ≥ 10 min de todos los parsers.
- **Carga:** P5 (soak de 8 h).
- **Salida:** F1-01, F1-02, F1-04, F1-05 demostrados.

### Sprint 9: Empaquetado ARM64 y endurecimiento (zona crítica)

- **Objetivo:** el software está listo para pasar a la Raspberry Pi sin sorpresas.
- **Entregables:** imágenes Docker linux/amd64 y linux/arm64; Compose de demo; configuración versionada (`ConfigurationProvider`); diagnósticos del dispositivo; README de demo para Windows + WSL2; usuario no-root, sistema de archivos de solo lectura donde aplique.
- **Unitarios:** carga y validación de configuración, versionado.
- **Integración:** la suite L2 dentro del contenedor amd64 y arm64 (QEMU).
- **E2E:** demo completa con Compose desde un clon limpio.
- **Adv:** D, E, G.
- **Seguridad:** trivy sin críticos, SBOM, hardening del contenedor (capabilities, seccomp): el proceso del edge corre sin `CAP_NET_RAW` y sin nodos `/dev` de bus CAN ni serial salvo los de solo lectura que declare un ADR, como defensa en ejecución de INV-01 (residuo de INV-01 a, PR #2).
- **Carga:** P1 en arm64 por QEMU (indicativo, no vinculante; el vinculante es P6 en la Pi en el Sprint H1).
- **Salida:** G20 en verde; F1-11 y F1-12 demostrados.

### Sprint 10: Experimento de visión (no bloquea la salida de Fase 1)

- **Objetivo:** saber con datos si un detector de personas en el borde vale la pena.
- **Entregables:** arnés de benchmark ONNX en PC; al menos dos modelos candidatos con licencia revisada; informe con FPS, latencia, memoria y precisión sobre un conjunto de prueba documentado; tarjeta de modelo (hash, procedencia, licencia); integración opcional como fuente de evidencia `camera.person_detected` que **no** puede disparar acciones.
- **Unitarios:** pre y posprocesamiento, filtro de privacidad.
- **Integración:** video de archivo → detector → evento.
- **E2E:** S21 con el detector real sobre video de archivo: la detección agrega evidencia sin cambiar el estado de seguridad.
- **Adv:** H.
- **Seguridad:** licencias de pesos y datos (G17); INV-06.
- **Carga:** FPS sostenido con la ingesta a P1.
- **Salida:** informe aprobado por ian; decisión de incluir o no visión en Fase 2.

### Sprint 11: Cierre de Fase 1

- **Objetivo:** demostrar todos los criterios F1-01 a F1-16.
- **Entregables:** corrida completa de todas las compuertas; revisión externa de seguridad por especialista (F1-13); corrección de hallazgos; demo de ian (F1-12); informe de cierre de Fase 1.
- **Pruebas:** todas las suites completas, mutación completa, P1–P5 en la máquina de referencia, prueba de 30 días, barrido de seguridad completo.
- **Adv:** revisión adversarial completa de todo lo corregido en el sprint (A, B, C + los que aplique), además de la revisión externa F1-13.
- **Seguridad:** barrido completo + DAST + fuzzing + revisión externa.
- **Carga:** P1–P5 vinculantes.
- **Salida:** ian firma el cierre de Fase 1.

### Línea paralela TB: integración con TruckBI

Empieza cuando ian comparta el repositorio de TruckBI (U-01). No bloquea Sprint 1–Sprint 4.

| Paso | Contenido | Salida |
|---|---|---|
| TB-1 | Auditoría de solo lectura del repo TruckBI según [AUDITORIA_TRUCKBI.md](../integracion/AUDITORIA_TRUCKBI.md). Sin escrituras ni credenciales de producción. | Informe de auditoría |
| TB-2 | ADR de integración: mapeo de entidades, endpoints, autenticación, tenants, migraciones aditivas | ADR aprobado por ian |
| TB-3 | `TruckBIAdapter` que implementa los mismos puertos que el mock; tests de contrato contra staging; lista negativa de rutas de inmovilización (INV-01 c); revisión adversarial A, B, C, E, G (zona crítica); pruebas de seguridad (auth, tenants) y P4 contra staging | Contratos, INV-01 c y P4 en verde en staging (después del Sprint 4) |

### Línea paralela M: mantenimiento

Necesita historial de taller de 6 a 24 meses (U-09). No bloquea la Fase 1.

| Paso | Contenido | Salida |
|---|---|---|
| M0 | Auditoría de datos: completitud, huecos de kilometraje, duplicados, taxonomía | Diccionario de datos e informe de calidad |
| M1 | Reglas deterministas: servicio vencido, reparaciones recurrentes, costo por km | Panel con confianza y datos faltantes explícitos |
| M2 | Backtesting de modelos solo si hay suficientes fallas etiquetadas | Informe de backtest y tarjeta de modelo, o decisión de no usar ML |

---

## FASE 2: Del software al hardware (banco)

Cada sprint de Fase 2 mantiene las compuertas de la Fase 1 y agrega tests HIL (L8). Las pruebas de carga se hacen **en la Pi**.

### Sprint H0: BOM, compra y armado del banco (zona crítica)

- **Objetivo:** tener el banco armado de forma segura.
- **Entregables:** BOM de banco con costos y proveedores en Colombia (aprobada por ian); compra; armado; diseño de acondicionamiento de señales (optoacopladores o divisores con protección, nunca señal directa a GPIO de 3,3 V); plan de revisión eléctrica.
- **Entregables adicionales:** umbrales P6 para la Pi fijados desde los NFR, **antes** de medir (QUALITY_GATES §0).
- **Pruebas:** checklist de seguridad eléctrica del banco; prueba de humo de cada componente.
- **Adv:** H y C sobre la BOM, el diseño de acondicionamiento y los umbrales P6.
- **Seguridad:** seguridad eléctrica del banco (protecciones, fusibles, aislamiento de E/S); proveedores y procedencia de componentes.
- **Carga:** prueba de humo de carga del software de Fase 1 en la Pi recién armada (P1 corto) para validar el banco; no vinculante.
- **Salida:** banco energizado y revisado; resuelve U-04 a nivel de banco.

### Sprint H1: Plataforma Raspberry Pi y despliegue (zona crítica)

- **Objetivo:** el software de Fase 1 corre en la Pi igual que en CI.
- **Entregables:** imagen de SO base reproducible; despliegue de la imagen arm64; SSD USB para datos; arranque automático; watchdog de hardware; sincronización de hora; medición P6 contra los umbrales fijados en H0 (no se fijan umbrales nuevos en H1).
- **Unitarios / integración:** los mismos de Fase 1 corriendo en la Pi.
- **E2E:** S01–S21 en la Pi con fuentes simuladas.
- **Adv:** D, F.
- **Seguridad:** hardening del SO (usuarios, SSH con llave, firewall, servicios mínimos).
- **Carga:** P6 (P1–P3 en la Pi) contra los umbrales fijados en H0.
- **Salida:** F2-02 parcial (con fuentes simuladas).

### Sprint H2: Sensores discretos vía ESP32 y banco HIL (zona crítica)

- **Objetivo:** puertas, tamper y pánico reales producen los mismos eventos que el simulador.
- **Entregables:** firmware del ESP32-S3 (lectura con antirrebote, latido, detección de cable cortado); protocolo Pi ↔ ESP32 autenticado y con secuencia; adaptadores `SensorSource` físicos; banco HIL automatizado que acciona entradas (relés controlados) y verifica eventos.
- **Unitarios:** firmware (tests en host) y adaptador.
- **Integración:** ESP32 real ↔ Pi.
- **E2E:** escenarios S02, S03, S08, S10, S14 en el banco HIL.
- **Adv:** D, E.
- **Seguridad:** suplantación del ESP32 en el bus, cable cortado vs. sensor abierto, inyección en el puerto serial.
- **Carga:** ráfagas de cambios de entrada (rebote extremo).
- **Salida:** F2-01 para sensores discretos.

### Sprint H3: Energía, RTC, GNSS y celular (zona crítica)

- **Objetivo:** el equipo sobrevive a cortes de energía y reporta conectividad real con honestidad.
- **Entregables:** monitoreo de energía principal/respaldo; RTC con batería; adaptadores GNSS y celular; campaña de 500 cortes abruptos; medición de consumo.
- **Unitarios / integración:** adaptadores de energía, RTC, GNSS y módem, con el hardware real en L2.
- **E2E:** S04–S07, S13, S15–S17 en el banco.
- **Adv:** D.
- **Seguridad:** pérdida de señal real (jaula de Faraday o atenuador, nunca un inhibidor) para validar INV-02.
- **Carga:** backlog real en SSD tras 72 h sin celular (puede ser acelerado con inyección).
- **Salida:** F2-03 y F2-06.

### Sprint H4: NFC real, elemento seguro y cámara real (zona crítica)

- **Objetivo:** identidad y evidencia protegidas por hardware.
- **Entregables:** lector NFC con credenciales de reto-respuesta (ADR de credencial); elemento seguro o TPM para llaves; cámara real con búfer circular; campaña de 1 000 disparos de clip y 1 000 lecturas NFC.
- **Unitarios / integración:** adaptador NFC, `KeyStore` sobre elemento seguro, adaptador de cámara, con el hardware real en L2.
- **E2E:** S02, S03, S08, S09 en el banco con NFC y cámara reales.
- **Adv:** E.
- **Seguridad:** clonación de tarjeta, replay de respuesta, extracción de llaves del almacenamiento.
- **Carga:** clip + cifrado + ingesta simultáneos en la Pi.
- **Salida:** F2-05 y F2-08 (parte de llaves).

### Sprint H5: Teltonika e inspección del camión (zona crítica)

- **Objetivo:** conocer de verdad el camión y el rastreador antes de diseñar la instalación.
- **Entregables:** identificación del modelo y firmware del Teltonika (U-02); adaptador de solo lectura si el modelo lo permite; visita técnica al Kenworth T880: voltajes medidos, puntos de conexión aprobados, conector de diagnóstico, disponibilidad de J1939 de solo lectura (U-03), ubicación de antenas y cámara, temperatura de cabina (U-05).
- **Unitarios / integración / E2E:** si hay adaptador: parser del protocolo con fixtures reales grabados, integración con el equipo en banco, escenarios S04–S07 alimentados por el Teltonika.
- **Adv:** G, H (también sobre el informe de inspección).
- **Seguridad:** INV-01 para el Teltonika: allowlist de mensajes salientes (solo ACK de lectura) con test; fuzzing del parser del protocolo.
- **Carga:** ráfaga de registros del Teltonika (backlog del rastreador al reconectar).
- **Salida:** F2-10; informe de inspección.

### Sprint H6: OTA firmado, térmica y cierre de Fase 2 (zona crítica)

- **Objetivo:** demostrar todos los criterios F2-01 a F2-12.
- **Entregables:** actualizaciones firmadas con rollback; prueba térmica de 8 h; BOM final validada; revisión eléctrica por persona calificada; informe de cierre de Fase 2.
- **Pruebas:** todas las suites, HIL completo, P6.
- **Adv:** E, D sobre OTA y rollback; revisión de todo lo corregido.
- **Seguridad:** actualización con firma inválida, downgrade, rollback forzado, interrupción de energía a mitad de actualización (T12).
- **Carga:** P6 completo y prueba térmica de 8 h con carga P1.
- **Salida:** ian firma el cierre de Fase 2.

---

## FASE 3: Del hardware al camión (piloto)

### Sprint C0: Preparación legal, operativa y de instalación (zona crítica)

- **Entregables:** revisión legal de datos y grabación (U-06); formato de consentimiento de conductores; protocolo de respuesta con el operador de monitoreo (U-08); diseño de arnés e instalación para el camión con protecciones automotrices (fusibles, protección contra transitorios, DC-DC automotriz); procedimiento de instalación, desinstalación y recuperación probado en banco; plan de comunicación con conductores.
- **Pruebas:** procedimiento de instalación y desinstalación ensayado en banco con el arnés real; prueba eléctrica del arnés.
- **Adv:** H y C sobre el protocolo con el operador, el consentimiento y el procedimiento de instalación.
- **Seguridad:** revisión de privacidad (minimización, retención) y del protocolo de respuesta ante coacción.
- **Carga:** P6 con el arnés y la fuente automotriz definitivos en banco.
- **Salida:** requisitos para instalar en un camión cumplidos (MVP_Y_FASES, Fase 3).

### Sprint C1: Camión 1 en modo sombra (zona crítica)

- **Entregables:** instalación en un camión por técnico calificado; modo sombra (detecta y registra, no alerta) durante ≥ 2 semanas; telemetría de salud.
- **Pruebas:** checklist post-instalación; simulacros pactados con el conductor; conciliación edge ↔ nube diaria.
- **Adv:** revisión adversarial de cualquier cambio de software o configuración del sprint (A, B, C).
- **Seguridad:** verificación de que el modo sombra no envía alertas y de que los datos de campo cumplen la retención; revisión de accesos.
- **Carga:** medición real de tasas de eventos y de backlog en el camión; comparación con P1–P3.
- **Salida:** línea base de falsas alarmas y disponibilidad.

### Sprint C2: Ajuste de reglas y activación de alertas en camión 1

- **Entregables:** ajuste de reglas con datos de modo sombra (cada cambio por PR, con escenario nuevo que reproduzca el caso real); objetivo de falsas alarmas acordado con ian; activación de alertas a operador.
- **Pruebas:** nuevos escenarios derivados del campo en la suite; simulacros.
- **Adv (zona crítica):** A, B, C + H sobre cada cambio de reglas, con dos adversarios: un cambio de reglas en un camión real es un cambio de dominio.
- **Seguridad:** INV-02 revalidado con los datos reales de pérdida de señal del modo sombra; configuración firmada.
- **Carga:** P1 y P3 con la configuración nueva.
- **Salida:** camión 1 con alertas activas y estable.

### Sprint C3: Expansión a 2–5 camiones

- **Entregables:** instalación en los camiones restantes; OTA por anillos (1 camión, luego el resto).
- **Pruebas:** checklist por camión; simulacros por camión (F3-05).
- **Adv (zona crítica):** A, B, C + D, E sobre el proceso de OTA por anillos.
- **Seguridad:** OTA firmado en campo, rollback probado en el primer anillo.
- **Carga:** ingesta de 2–5 dispositivos reales más 250 virtuales en la nube del piloto (P4).
- **Salida:** flota piloto operando.

### Sprint C4: Operación del piloto (60–90 días)

- **Entregables:** operación con revisión semanal de métricas; cada incidente o falsa alarma real se convierte en escenario de regresión; soporte.
- **Adv:** cada PR del sprint sigue la metodología completa.
- **Seguridad:** revisión semanal de accesos a evidencia y de alertas de seguridad; barrido de dependencias y contenedores.
- **Carga:** seguimiento semanal de backlog, latencias y disco frente a P1–P3.
- **Salida:** datos completos para F3-01 a F3-08.

### Sprint C5: Informe del piloto y decisión

- **Entregables:** informe del piloto (F3-09); riesgos residuales; decisión de escalar, ajustar o detener.
- **Adv:** H y C sobre el informe: que ninguna cifra afirme más de lo que miden los datos.
- **Seguridad:** registro de riesgos final y plan de mitigación para escalar.
- **Carga:** proyección de capacidad a 50 camiones con las tasas medidas en el piloto.
- **Salida:** ian firma el informe (F3-10).

---

## Después del piloto (referencia, no planificado)

Etapas de escala del handoff, a planificar solo con datos del piloto:

- **5–50 camiones:** enrolamiento seguro de dispositivos, certificados, OTA canario, flujos de soporte.
- **50–250:** ingesta durable en la nube, colas, almacenamiento de objetos, RBAC, consola de flota.
- **250–1 000:** autoescalado, cuotas por tenant, SLOs, recuperación regional, guardias de respuesta a incidentes.

Cualquier proyecto de inhibición de arranque es independiente de este roadmap y requiere su propio caso de seguridad (ADR-0007).
