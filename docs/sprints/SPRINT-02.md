# Informe de Sprint 2: Journal SQLite, inbox y replay (zona crítica)

- Estado: **en curso.** El PR A (#3) se fusionó el 2026-11-13 con ADV-0003-58 en rojo. ian pidió "toma la mejor decisión" y el PR #4 (rama `fix/sprint-02-adv58-r21`) cierra ADV-0003-58 (evidencia para el reducer) y R21 (`flock` por inodo y marca de agua del último cierre), con su propia revisión adversarial ([PR-0004](../revisiones/PR-0004.md)). Las ambigüedades del especificador y la excepción de tamaño del PR #3 quedan aprobadas como se implementaron (fusión más esa respuesta). El PR B (presupuesto de disco y retención de ADR-0012) está pendiente.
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

## Pendiente

- PR B: presupuesto de disco y sub-reservas, compactación de latidos, agregación de `identity.failed` y `tamper.detected`, schema 1.1 e inundación por motivo, incluida la de P0 en conflicto. La retención tendrá que mover la marca de agua del último cierre en la misma operación (ADR-0014 §10).
- Sprint 3: el reducer debe leer `quarantined()` y `p0_conflicts()` (eventos, `damaged` y `rolled_back`) para fijar la salud (`DEGRADED`), según ROADMAP.
