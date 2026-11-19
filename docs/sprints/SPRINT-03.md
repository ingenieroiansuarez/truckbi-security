# Informe de Sprint 3: reducer de estados, motor de reglas e incidentes (zona crítica)

- Estado: **cerrado.** ian fusionó el PR A (#10) y el PR B (#11) el 2026-11-18.
- Objetivo (ROADMAP): el sistema decide de forma determinista, explicable y segura.
- Plan: [SPRINT-03-PLAN.md](SPRINT-03-PLAN.md). Revisiones: [PR-0010](../revisiones/PR-0010.md) y [PR-0011](../revisiones/PR-0011.md).

## Entregado

**PR A (#10): la decisión.**

- `guardian_domain.state`, `rules` y `reducer`: las cuatro dimensiones de ADR-0010, reglas declarativas versionadas, tabla de transiciones (permitidas y prohibidas), configuración con límites duros y `reduce(estado, evento, config)` puro con traza de causalidad (INV-03). Incluye el flujo de `incident.action` de ADR-0010 regla 5.
- Runner: evalúa `expect` sobre el journal reproducido; G10 exige el mismo hash de estado en los 3 replays.
- Escenarios S01–S05, S07, S10 y S21, y S06, S11 y S12 con expectativas de estado.
- Propiedades de INV-02 (edge), INV-03, INV-04 e INV-06.

**PR B (#11): el reducer en el edge vivo.**

- `guardian_edge.projection.LiveProjection`: reduce el journal en el orden del replay mientras llega, escribe los derivados con ID determinista y, al reiniciar, solo escribe lo que falta. `catch_up` es atómico; un error deja la salud en `FAULT` (`catch_up_failed`).
- `clock.tick` (schema 1.2): un evento del edge, no compactable, para que venzan los plazos sin eventos nuevos.
- Migración 6: marcas de conflicto con `reduce_after`. Un P0 en conflicto entra al reducer; un pánico en conflicto abre `INCIDENT` y marca `DEGRADED` (decisión de ian, 2026-11-17).
- Señales del store para la salud: `quarantined()`, `p0_conflicts()`, `budget().degraded` y `open_flood_windows()`.
- R-042 y R-043; tope acumulado de ventanas de mantenimiento; `link_seen` para enlaces fuera de orden.

## Pruebas (resultados reales al fusionar el PR #11)

| Nivel | Resultado |
|---|---|
| L0 | ruff, mypy e invariantes en verde |
| L1 | `tests/unit tests/spec`: 4023 pasan, 1 omitido; líneas y ramas al 100 % |
| L2 a L5 | 487 pasan y 15 `xfail` estrictos documentados en PR-0011 |
| L4 | 100 kill -9 de la proyección (tics, marcas y pasos con varios derivados) |
| L7 | proyección viva a 50 eventos/s: p95 de 0,34 s por lote de 1 s, RSS estable; reinicio sin reescrituras |
| G08 | en el CI de ian sobre los archivos cambiados |

La carga sigue siendo orientativa sin máquina de referencia (U-11).

## Revisión adversarial

- PR A: especificador, dos adversarios y 4 verificadores ([PR-0010](../revisiones/PR-0010.md)).
- PR B: especificador (4 pasadas), dos adversarios y 10 verificadores ([PR-0011](../revisiones/PR-0011.md)). 51 hallazgos; todo lo corregido quedó verificado.
- Decisión de ian del 2026-11-18 sobre el PR B: los tests de ADV-0011-53, ADV-0011-58 y el de V8-0011-03 son inválidos; V2-0011-01 y -02 se aceptan como riesgo hasta el PR de la hora de recepción del edge; V7-0011-02, V8-0011-02 y V10-0011-01 se aceptan como riesgo hasta el bucle de producción del edge.

## Pendiente para sprints siguientes

- **Hora de recepción del edge** (V2-0011-01 y -02): que la regla de enlaces fuera de orden juzgue con una hora que la fuente no controla. PR propio, antes del Sprint 8 (deriva de reloj).
- **Bucle de producción del edge**: ingesta, `process_inbox` al arrancar y la proyección en un solo proceso. Cierra V7-0011-02, V8-0011-02 y V10-0011-01, y decide qué hacer ante un `catch_up` que falla una y otra vez. También cablea `IngestPipeline(edge=...)`.
- Reinicio lento con journals grandes (revalida cada fila): punto de control del estado.
- S3B-54: ventana de inundación por vehículo en el store.
- G08: `guardian_contracts/__init__.py` sin mutantes y fuera de `EXEMPT` (decisión de ian pendiente desde el PR #10).
