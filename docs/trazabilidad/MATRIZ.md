# Matriz de trazabilidad

Requisito o invariante → componente (caso de uso, puerto o adaptador) → tests que lo cubren por nivel. Exigida por METODOLOGIA §2.2: un componente sin fila, o una fila sin test L1 y L2 existentes, bloquea el merge. El CI la verifica con [`tools/check_traceability.py`](../../tools/check_traceability.py): cada módulo público de `packages/*/src` y `apps/*/src` tiene que aparecer en la columna *Componente*, y cada ruta citada tiene que existir.

Niveles: L1 unitario y de especificación, L2 integración, L3 escenario o E2E de la CLI, L6 seguridad. L5 (E2E de sistema) no aplica todavía (desde el Sprint 4).

| Requisito | Componente | L1 | L2 | L3 / E2E | Otros |
|---|---|---|---|---|---|
| Reloj virtual determinista; nunca retrocede; empates FIFO (ROADMAP Sprint 1, ADR-0011) | `guardian_domain.clock` | `tests/unit/domain/test_clock.py`, `tests/spec/test_clock_spec.py` | `tests/integration/test_source_to_validation.py` | `tests/e2e/test_cli_scenarios.py` | INV-04 (orden total) |
| IDs deterministas por semilla (ADR-0011) | `guardian_domain.ids` | `tests/unit/domain/test_ids.py`, `tests/spec/test_ids_spec.py` | `tests/integration/test_determinism_across_processes.py` | `tests/e2e/test_cli_scenarios.py` | |
| Errores de contrato sin filtrar valores (INV-07) | `guardian_contracts.errors` | `tests/unit/contracts/test_errors_and_json.py` | `tests/integration/test_source_to_validation.py` | `tests/e2e/test_cli_scenarios.py` | `tests/security/test_fuzz_event_validator.py` |
| Validación de eventos v1 con `format`, frontera JSON, modelo inmutable (PROTOCOLO §1, ADR-0008) | `guardian_contracts.events` | `tests/unit/contracts/test_events.py`, `tests/spec/test_contracts_event_spec.py`, `tests/spec/test_contracts_parse_spec.py` | `tests/integration/test_source_to_validation.py` | `tests/e2e/test_cli_scenarios.py` | `tests/security/test_fuzz_event_validator.py`, `tests/invariants/test_inv07_schema.py` |
| Validación de escenarios v1 y `count >= len(kinds)` (ESCENARIOS §1) | `guardian_contracts.scenarios` | `tests/unit/contracts/test_scenarios.py`, `tests/spec/test_contracts_scenario_spec.py` | `tests/integration/test_runner_loads_from_disk.py` | `tests/e2e/test_cli_scenarios.py` | |
| Fuente de sensores simulada; solo eventos de entrada (PROTOCOLO §2); cada puerto emite solo sus tipos (ADV-0002-53) | `guardian_adapters.simulated` | `tests/unit/adapters/test_simulated.py` | `tests/integration/test_source_to_validation.py` | `tests/e2e/test_cli_scenarios.py` | `tests/adversarial/test_adv_0002_cge.py` |
| Runner mínimo: reproduce en el reloj virtual, 3 replays, expectativas pendientes (G10) | `guardian_edge.runner` | `tests/unit/edge/test_runner.py` | `tests/integration/test_runner_loads_from_disk.py` | `tests/e2e/test_cli_scenarios.py` | |
| CLI `guardian scenario validate/run` (ROADMAP Sprint 1, E2E) | `guardian_edge.cli` | `tests/unit/edge/test_cli.py` | `tests/integration/test_runner_loads_from_disk.py` | `tests/e2e/test_cli_scenarios.py` | |
| INV-01 (a): sin módulos, símbolos ni dependencias de actuación; lista positiva de capacidades y *audit hook* en ejecución | arquitectura | `tests/invariants/test_inv01_no_actuation.py`, `tests/invariants/test_inv01_runtime_audit.py` | | | G04 |
| INV-06 (arquitectura): dominio sin nube, visión ni adaptadores | arquitectura | `tests/invariants/test_inv06_domain_independent.py` | | | G04 |
| INV-07 (schema): sin PIN, UID ni documento en eventos | contratos | `tests/invariants/test_inv07_schema.py`, `tests/spec/test_contracts_inv07_spec.py` | | | G14 |
| G18: el script de inválidos no da verde en falso (ADV-0001-52) | `tools/check-invalid-examples.sh` | `tests/tools/check-invalid-examples.bats` | | | |
| G17: solo licencias permitidas | `tools/check_licenses.py` | `tests/security/test_check_licenses.py` | | | |
| G19: línea base de validación | `tools/perf/validation_throughput.py` | `tests/load/test_validation_smoke.py` | | | `perf/baselines/validation-throughput.json` |
| Reproducciones adversariales del PR #2 (ADV-0002-01 a 10 y 50 a 57), en verde tras las correcciones | varios | `tests/adversarial/test_adv_0002_ab.py`, `tests/adversarial/test_adv_0002_cge.py` | | | G13 |
| Fuzzing de cierre de sprint con duración mínima de 600 s (QUALITY_GATES §2) | `tools/fuzz_long.sh` | `tests/tools/fuzz_long.bats` | | | L6 |
