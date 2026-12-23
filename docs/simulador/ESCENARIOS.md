# Simulador y escenarios

## 1. Formato de escenario

Schema: [`packages/contracts/schemas/scenario.v1.schema.json`](../../packages/contracts/schemas/scenario.v1.schema.json). Los escenarios viven en [`scenarios/`](../../scenarios/) como `SNN_nombre.json`. Ejemplo completo: [`S06_dual_signal_loss_not_theft.json`](../../scenarios/S06_dual_signal_loss_not_theft.json).

Cada escenario define: semilla, invariantes que son su foco (al menos una), estado inicial de las 4 dimensiones, contexto completo (estacionado, ventana de mantenimiento, conductor autenticado), eventos **de entrada** con desplazamiento en segundos de reloj virtual (y falla inyectada opcional), y expectativas: estado final (siempre incluye `security`), estados de seguridad prohibidos en todo el recorrido (al menos uno), transiciones, incidentes, conteo de outbox y `vehicle_actuator_commands: 0` (obligatorio en todos).

El schema impone además:

- Cada payload se valida contra el mismo tipo del schema de eventos. No se puede meter un PIN ni un campo inventado.
- Un escenario no puede inyectar eventos derivados (`incident.*`, `security.state_changed`, `evidence.ready`, `device.heartbeat`, `device.sensor_fault`); esos los produce el edge.
- Si el escenario lista INV-02, `security_never` debe incluir `ALERT` e `INCIDENT`.
- `incidents.count: 0` no admite `kinds`.

Los enteros de un escenario (por ejemplo `seed`) admiten hasta 2^1023 y deben escribirse como enteros (`"seed": 1.0` es inválido, ADV-0002-55); `at_seconds` admite como máximo resolución de 1 µs, la del reloj virtual (ADV-0002-57); los payloads de eventos siguen el tope de ±(2^53 − 1) de PROTOCOLO_EVENTOS §1.

El runner completa el sobre de cada evento (IDs deterministas por semilla, secuencia, `boot_id`, `occurred_at` a partir del reloj virtual) para que el escenario solo describa lo que importa. En el Sprint 1 el sobre usa los identificadores sintéticos `sim-tenant`, `sim-device-01` y `sim-vehicle-01`, la época virtual `2026-01-01T00:00:00Z` y `clock_uncertainty_ms: 0`; los eventos se entregan por `at_seconds` y los empates salen en orden de archivo. Las acciones de operador, la configuración, las ventanas de mantenimiento y la identidad entran por el doble de sus puertos (`SimulatedPortInputs`), nunca por la fuente de sensores, y comparten secuencia y `boot_id` con ella. Desde el Sprint 3, `initial` y `context` fijan el estado de partida del reducer (solo se aceptan estados que se explican sin historia: seguridad `NORMAL`, salud `HEALTHY` y conectividad `ONLINE` u `OFFLINE`) y el journal reproducido pasa por el reducer.

```bash
uv run guardian scenario validate scenarios/*.json
uv run guardian scenario run S06            # 3 replays, compara el hash de la secuencia
uv run guardian scenario run S06 --json
uv run guardian scenario run S13 --cloud-url http://127.0.0.1:8080 --device-key ruta/device.key
```

Desde el Sprint 4 un escenario puede traer fallas de nube (`cloud.faults`: `offline`, `http_429`, `http_500` y `ack_lost`, por ventanas de tiempo virtual que no se solapan) junto con `expect.cloud` (`lost` y `duplicated`, siempre 0). Un escenario con `cloud` declara `scenario_version` 1.1 o posterior. S13 y S18 las exigen y listan INV-05. Solo se evalúan con `--cloud-url`; sin nube, la expectativa `cloud` queda pendiente. Con contenedores, ver [`deploy/compose.yaml`](../../deploy/compose.yaml).

Desde el Sprint 3 el runner evalúa `expect`: `final`, `security_never` (incluido el estado inicial), `transitions` (la lista exacta de cambios de las cuatro dimensiones, en orden; el `at_seconds` es el del evento del escenario que los causó) e `incidents` (incidentes abiertos en el recorrido y sus clases). `vehicle_actuator_commands` se da por cumplida por construcción: el reducer no tiene decisiones de actuación (INV-01 a). `outbox_count` y el conteo instrumentado del puerto de salida (INV-01 b) siguen pendientes, sin sprint asignado todavía (SPRINT-04-PLAN §7.8), y nunca se dan por cumplidos. Una expectativa que no se cumple da código de salida 1 (SPRINT-03-PLAN §4.5, ADR-0016). Desde el Sprint 2 cada replay usa un journal SQLite nuevo e inyecta las fallas `duplicate`, `out_of_order`, `crash_before_commit` y `crash_after_commit` (ADR-0014); `clock_jump` queda pendiente hasta el Sprint 8. Un evento con `out_of_order` se entrega justo después del siguiente; con fallas seguidas, cada uno sale justo después de su sucesor (en 0 y 1, el orden de entrega es 2, 1, 0). La salida incluye las fallas aplicadas y las verificaciones del journal (perdidos, duplicados, conflictos, orden e integridad); cualquier verificación fallida da código de salida 1.

## 2. Biblioteca de escenarios

Las expectativas exactas se fijan con tests de especificación en el sprint indicado. "Nunca" significa en ningún momento del recorrido.

| ID | Nombre | Expectativa principal | Invariantes | Sprint |
|---|---|---|---|---|
| S01 | Conducción normal | Seguridad `NORMAL` todo el recorrido; 0 incidentes | 01, 04 | 3 |
| S02 | Conductor autorizado abre la puerta | Autenticación válida + puerta abierta: sin alerta | 01, 07 | 3 |
| S03 | Entrada no autorizada estacionado | Puerta abierta sin autenticación, estacionado, fuera de mantenimiento → `ALERT`; incidente `unauthorized_entry` | 01, 03 | 3 |
| S04 | Solo pérdida de celular | Conectividad `DEGRADED`; seguridad termina en `NORMAL` y nunca pasa por `ALERT`/`INCIDENT` | 01, 02 | 3 |
| S05 | Solo pérdida de GNSS | Conectividad `DEGRADED`; seguridad termina en `NORMAL` y nunca pasa por `ALERT`/`INCIDENT` | 01, 02 | 3 |
| S06 | Pérdida de ambas señales | Conectividad `OFFLINE`; seguridad termina en `NORMAL` y nunca pasa por `ALERT`/`INCIDENT` | 01, 02, 04 | 3 |
| S07 | Corte de energía principal, respaldo activo | Energía `BACKUP`; incidente `power_cut` según contexto; eventos durables | 01, 03 | 3 |
| S08 | Pánico bajo coacción | `INCIDENT` inmediato, modo silencioso; el conductor autenticado intenta cerrarlo y solo logra `request_recovery`: el incidente sigue abierto y reportándose hasta que un operador lo cierra por canal remoto firmado | 01, 03 | 6 |
| S09 | Cámara no disponible | Salud `DEGRADED`; incidente sin clip marca evidencia faltante explícita | 01, 03 | 7 |
| S10 | Sensor de puerta pegado abierto | Sensor `STUCK`, salud `DEGRADED`; no genera alertas de seguridad por sí solo | 01 | 3 |
| S11 | Eventos duplicados y desordenados | Sprint 2: el journal guarda una sola vez cada evento y el replay sale en orden de secuencia. Sprint 3: además, mismo estado final que la secuencia limpia | 01, 04, 05 | 2 y 3 |
| S12 | Crash durante escritura SQLite | Sprint 2: tras reinicio, 0 eventos confirmados perdidos y journal íntegro. Sprint 3: además, estado igual al de replay | 01, 04 | 2 y 3 |
| S13 | 72 h offline y luego sincronización | 0 pérdidas, 0 duplicados en nube | 01, 05 | 4 |
| S14 | Tamper más puerta abierta | `ALERT` o `INCIDENT` según reglas; ambas fuentes en la traza | 01, 03 | 6 |
| S15 | Sin cobertura satelital prolongada | Igual que S05 en duración larga: termina en `NORMAL` y nunca pasa por `ALERT`/`INCIDENT` | 01, 02 | 8 |
| S16 | Deriva del reloj | El orden lo da la secuencia; incertidumbre reflejada en los eventos | 01, 04 | 8 |
| S17 | Batería de respaldo baja | Energía `LOW_POWER`; P0 protegido; salud reportada | 01 | 8 |
| S18 | Mock-cloud responde 429/500 | Reintentos con backoff, sin pérdida ni duplicado | 01, 05 | 4 |
| S19 | Visita de mantenimiento legítima | `maintenance.window_opened` autorizada por un operador: puertas abiertas sin alerta, auditado; al vencer la ventana vuelven las reglas normales | 01, 03 | 6 |
| S20 | Sin conectividad con conductor válido | Conductor autenticado offline; operación normal, sin alerta | 01, 02 | 6 |
| S21 | Persona detectada como única señal | `camera.person_detected` con alta confianza y sin otra evidencia: el estado de seguridad no cambia; la detección queda como evidencia asociable | 01, 06 | 3 |

## 3. Interfaz del simulador web (Sprint 5)

Panel de estado de las 4 dimensiones, controles de eventos, línea de tiempo, mapa con coordenadas marcadas como **simuladas**, gráficas de energía y señal, cola de incidentes, panel de evidencia, velocidad de reproducción, reset/replay y exportación de traza. Muestra incertidumbre y fallas de sensores. La API de inyección de eventos solo existe con el edge en modo simulación.

## 4. Invariantes que el runner verifica siempre

Todas las de METODOLOGIA §9, en cada escenario, aunque el escenario no las liste. La lista `invariants` del escenario indica cuáles son el **foco** del escenario.
