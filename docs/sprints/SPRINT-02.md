# Informe de Sprint 2: Journal SQLite, inbox y replay (zona crítica)

- Estado: **PR B abierto (#5), a la espera de ian.** El PR A (#3) y el PR #4 están fusionados: el #4 cerró ADV-0003-58 (evidencia para el reducer) y R21 (`flock` por inodo y marca de agua), con su revisión [PR-0004](../revisiones/PR-0004.md). El PR B (#5, rama `feat/sprint-02-retention-budget`) entrega el presupuesto de disco y la retención de ADR-0012 y cierra el sprint cuando ian lo fusione. Queda un test rojo, ADV-0005-51, que depende de la decisión de ian sobre la compactación.
- Objetivo (ROADMAP): journal local SQLite WAL con un solo escritor, inbox con deduplicación, replay ordenado, migraciones, `integrity_check` y harness de fallas; S11 y S12 a nivel journal.
- Plan: [SPRINT-02-PLAN.md](SPRINT-02-PLAN.md).

## Entregado en el PR A

- `guardian_domain.retention`: prioridad P0, P1 o P2 por tipo de evento, igual a ADR-0012.
- `guardian_adapters.sqlite_store`:
  - WAL con `synchronous=FULL`; ACK solo después del commit; un escritor por candado de SQLite.
  - Inbox con deduplicación; anomalías `sequence_reused` y `event_id_reused` guardadas completas (tope de 64 para lo que no es P0).
  - Cuarentena para filas dañadas del inbox, sin bloquear lo posterior.
  - Cadena de hash por fila con cabeza aparte y verificación de la última secuencia aceptada en cada replay.
  - Migraciones versionadas y consecutivas con huella; `integrity_check` al abrir.
  - Rutas sin symlinks ni `..`, fuera de `/proc`, `/sys` y `/dev`, directorio 0700 y archivos 0600, cabecera SQLite verificada antes de tocar nada; autorizador que niega `ATTACH`.
- `guardian_edge.ingest`: cola acotada con un escritor único, rechazos explícitos (`rejected_full`, `rejected_stopped`), callbacks aislados y drenaje al detener.
- Runner y CLI: cada replay sobre un journal nuevo, con las fallas `duplicate`, `out_of_order`, `crash_before_commit` y `crash_after_commit` inyectadas de verdad; `clock_jump` sigue pendiente (Sprint 8).
- Escenarios S11 y S12 (del especificador).
- CI: G08 (mutación sobre lo cambiado), G11 (fallas) y G19 (carga del journal); `long-runs.yml` para la mutación completa, 1000 kills y P1 de 600 s.
- ADR-0014 (propuesto); ADR-0013 aceptado. Amenazas T29 a T31; riesgos R18 a R21.

## Pruebas (resultados reales en el contenedor de desarrollo)

| Nivel | Comando | Resultado |
|---|---|---|
| L0 | `ruff check .`, `ruff format --check .`, `mypy`, `lint-imports`, `tools/check_traceability.py` | sin errores; 4 contratos, 0 rotos; 11 módulos, 0 errores |
| L1 | `pytest tests/unit tests/spec --cov --cov-branch --cov-fail-under=100` | 2 054 pasan; líneas y ramas al 100 % |
| L2 a L7 | `pytest tests/integration tests/e2e tests/invariants tests/adversarial tests/security tests/faults tests/load` | 264 pasan y 1 falla: `test_adv58_reused_sequence_does_not_hide_a_panic` (ADV-0003-58, decisión de ian) |
| L3 | `guardian scenario run` sobre cada `scenarios/S*.json` | todos deterministas en 3 replays |
| L6 | bandit, semgrep (reglas fijadas), gitleaks (historial) | 0 hallazgos en los tres |
| G08 | `tools/mutation.py run` sobre los archivos fuente cambiados y `check_mutation.py --only` | guardian_edge 97,55 %, guardian_adapters 92,11 %; `retention.py` exento (tabla de módulo) |

La carga sigue siendo orientativa sin máquina de referencia (U-11): ver [perf/REFERENCIA.md](../../perf/REFERENCIA.md).

## Revisión adversarial

Ver [PR-0003.md](../revisiones/PR-0003.md). Hubo un especificador independiente, dos adversarios (A+B y C+D+E) y dos rondas de verificador. Se encontraron 26 hallazgos (3 altos, 12 medios, 11 bajos): 24 están corregidos y 22 de ellos verificados. Quedan abiertos para ian ADV-0003-58 (un pánico con una secuencia ya usada) y N2 (enlace duro más copia del WAL, riesgo R21).

## Entregado en el PR B (#5)

- `guardian_domain.retention`: `RetentionClass` (crítica, protegida, inundación, contexto, telemetría) y `RetentionPolicy` con reservas anidadas y límites duros.
- Schema 1.1: `payload.aggregate` opcional en `identity.failed` y `tamper.detected`.
- `guardian_adapters.sqlite_store` (migración 4) y `_retention`:
  - Presupuesto lógico por clase, con una reserva P0 que contiene a la crítica. Lo que no cabe es `REFUSED` y la fuente reintenta.
  - Inundación por `(tipo, motivo)`: `N` eventos uno a uno por ventana, luego `AGGREGATED` y un resumen al vencer o al reabrir. El primer evento de un sensor nuevo siempre entra uno a uno. La cuota sobrevive a un reinicio.
  - El resumen se cobra en el espacio general; una fuente no puede inyectar uno (`CONFLICT`, `forged_summary`).
  - Compactación de latidos: la fila se borra y queda un tramo en `journal_gaps`; la cadena y la marca de agua se verifican a través de los tramos.
  - `budget()` con `degraded`, `ranges_dropped` y el uso por clase; `open_flood_windows()` para el reducer.
- Ingest y runner: contador `refused` aparte, `AGGREGATED` no cuenta como perdido y `JournalChecks` cuenta los agregados a través de sus resúmenes.
- Documentación: ADR-0012 (implementación y decisión de ian sobre ADV-0005-06), ADR-0014 §10 y §11, PROTOCOLO_EVENTOS §3.1, SPRINT-02-PLAN §5.5, T25, T31, R23 y `perf/REFERENCIA.md`.

Pruebas del PR B, revisión ([PR-0005](../revisiones/PR-0005.md)) y mutación: ver la descripción del PR #5. Hubo 28 hallazgos (6 altos, 18 medios, 4 bajos); 27 están corregidos y verificados y ADV-0005-51 queda abierto para ian.

## Pendiente

- V3-01 decidido por ian el 2026-11-14: `degraded` marca la saturación. Va en el PR #9 junto con V6-01, V7-01, V8-01 y V9-01, de los verificadores 6 a 11. ian aceptó como riesgo los dos residuales, V10-01 y V11-01, el 2026-11-14. La saturación se calcula con el espacio. Por cada límite se guarda el rechazo más grande, y se borra cuando entra un evento de tamaño mayor o igual. En un límite más alto, solo si la reserva entre los dos límites alcanza para el rechazo. Así, ni agregados que abren y funden rangos ni un rechazo chico ajeno la apagan. ian decidió además el 2026-11-14 la compactación (borrar filas con tramos hasta la firma del Sprint 7; ADV-0005-51 aceptado como riesgo, R23, con su test como `xfail` estricto) y R-04 (un pánico en conflicto con el disco lleno solo se cuenta).
- Sprint 3: el reducer debe leer `quarantined()`, `p0_conflicts()`, `budget().degraded` y `open_flood_windows()` para fijar la salud (`DEGRADED`) y ver los sabotajes agregados, según ROADMAP.
