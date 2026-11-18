# Informe del especificador, segunda pasada: Sprint 3, PR B (especificador-2)

Hice la segunda pasada en el commit **`0bf6860`**, en mi worktree. Con ella la suite de especificación queda en **5 fallos contra la implementación de b3cd985**, y los 5 señalan fallos de la implementación o un desfase con el plan. Ninguno es un error de los tests. El más serio es F-1: la proyección viva se cae cuando un pánico llega en RECOVERY después de vencido el plazo, y ese pánico no se escribe.

**Commit**

| | |
|---|---|
| Commit | **`0bf6860`** `test(sprint-03): segunda pasada de la especificación del PR B según el plan vigente` |
| Base | `b3cd985`, la cabeza de `feat/sprint-03-reducer-journal`, que ya contiene mi `9945156` como `49d54b5` |
| Rama local | `spec/sprint-03-b-2` en el worktree `/tmp/claude-0/spec-s3b` |
| Push | No hice push |
| Repo principal | No toqué `/home/claude/truckbi-security`; solo lo leí con `git show` y `git diff` |
| Cambios | 12 archivos, 421 líneas añadidas y 87 borradas |
| Fuentes | Solo leí documentación: `SPRINT-03-PLAN.md` §6, ADR-0017, ADR-0012 y PROTOCOLO_EVENTOS en b3cd985, más el diff de docs desde a5d4744. |

No leí la implementación. Sí ejecuté los tests contra ella. En los fallos solo miré lo que muestra pytest: la traza y, en un caso, `--showlocals`.

## 1. Cambios por punto del coordinador

### Punto 1: tope de puertas (`test_reducer_live_rules_spec.py`)

Reescribí el docstring del módulo y los 5 tests según §6.3 y ADR-0017 en su forma vigente:
- con `doors_open` lleno sale la puerta más vieja;
- la que llega entra;
- R-043 es una señal, no un rechazo;
- una puerta STUCK sigue en `doors_open`, como fija V3-0010-02.

| Test anterior | Test nuevo | Qué comprueba ahora |
|---|---|---|
| `test_r043_the_rejected_door_still_counts_as_evidence` | `test_r043_the_door_that_overflows_still_counts_as_evidence` | La puerta 33 da R-002 y R-043. |
| (nuevo) | `test_r043_the_door_that_overflows_enters_and_the_oldest_leaves` | `doors_open` pasa a ser `door-01..31` más `door-extra`. |
| `test_r043_health_comes_back_when_doors_open_is_not_full` | (mismo nombre) | Cierra `door-01`, que sigue dentro, y no `door-00`. |
| `test_r043_health_stays_degraded_while_still_full` | (mismo nombre) | Cierra `door-00`, la que salió, y la salud sigue DEGRADED. |
| `test_r043_the_door_that_did_not_enter_is_never_stuck` | `test_r043_the_evicted_door_is_never_stuck_and_the_new_one_is` | `door-00` no se declara; `door-extra` y `door-01..31` sí. |
| `test_stuck_door_leaves_doors_open_and_makes_room` | `test_stuck_door_stays_in_doors_open` | La puerta STUCK sigue en `doors_open`; su `door.closed` la saca y la devuelve a OK. |
| (nuevo) | `test_stuck_door_still_takes_a_place_in_doors_open` | La STUCK ocupa sitio; con la puerta 33 sale ella, la más vieja; R-043 no produce transición porque la salud ya está DEGRADED. |
| `test_all_doors_stuck_leave_room_for_a_new_one` | `test_all_doors_stuck_a_new_one_still_enters` | Misma comprobación, nombre y docstring según el plan vigente. |

El plan vigente también trae reglas nuevas del tope de mantenimiento. Añadí 9 tests para ellas, y todos pasan contra la implementación:
- un `window_id` ya concedido no se vuelve a conceder, y su control con otro id sí se concede;
- no se puede alargar una ventana, y sí acortarla;
- con 32 concesiones en 24 h se rechaza la siguiente, y con 31 todavía se concede;
- la ventana del contexto inicial cuenta, parametrizado con y sin ella;
- cerrar antes no devuelve lo concedido, y el control comprueba que el cierre sí termina la ventana.

Estas reglas resuelven S3B-26 y S3B-27.

### Punto 2: specs del Sprint 2 frente a §6.7

Añadí a `conftest.py`, y al namespace `spec`, tres piezas nuevas.

| Pieza | Qué hace |
|---|---|
| `journal_inputs(journal)` | Devuelve la parte de entrada: todo lo que no viene de `sim-edge-01`. |
| `journal_edge_part(journal)` | Devuelve la parte del edge y la comprueba: solo derivados y `clock.tick`, source `edge`, secuencia contigua desde 0, y en cada derivado una causa que aparece antes en el journal. |
| `journal_edge_device` | El identificador `sim-edge-01`. |

Lo que el Sprint 2 exigía de `report.journal` se exige igual, byte a byte, sobre la parte de entrada, y además se comprueba la parte del edge.

**`test_journal_runner_spec.py`**
- `_assert_complete_journal(spec, report)` revisa la parte de entrada y llama a `journal_edge_part`. Las comparaciones con `delivered` y los arranques (`boot_id`) también se hacen sobre la parte de entrada.
- `duplicate` y `clock_jump` siguen exigiendo el journal **completo** idéntico al de la secuencia limpia.
- En los crashes, la parte del edge se compara con la de la secuencia limpia por `(sequence, event_type, occurred_at)`, como pide L4.
- Con `out_of_order`, la parte del edge **ya no se compara** con la de la secuencia limpia. La causa está en el plan: la reducción va en orden de commit, y un `connectivity.*` que llega tarde se ignora. Por ejemplo, con `{2: out_of_order}` no queda ningún derivado y en limpio hay dos. Ver S3B-38.

**`test_retention_runner_spec.py`**: el orden y el último evento se comprueban sobre la parte de entrada.

**`test_journal_scenarios_spec.py`**
- El nivel journal y el JSON de la CLI se comprueban sobre la parte de entrada; el resto del JSON tiene que ser derivados o tics.
- En S12 los arranques se comprueban sobre la parte de entrada.
- `test_s11_journal_equals_the_clean_sequence` exige la parte de entrada idéntica y fija la parte del edge: con fallas, solo las transiciones del GNSS; en limpio, las celulares y las del GNSS.
- **Cambio necesario:** quito la aserción `journal_hashes` igual al de la secuencia limpia, porque el hash cubre el journal completo y sus derivados difieren.

### Punto 3: oráculo de `due_at`

El caso `"…Z\n"` sale de `test_clock_tick_due_at_must_be_utc`. Ahora va en un test aparte, `test_clock_tick_due_at_rejects_a_trailing_newline`, sin el oráculo `jsonschema` (su `$` acepta el salto de línea final). Exige el rechazo del validador real en `$.payload.due_at`, igual que `test_non_canonical_utc_strings_are_rejected` del Sprint 1.

### Punto 4 (ian): escenarios S10 y S11 y sus specs

**Archivos de escenario**
- `scenarios/S10_door_sensor_stuck_open.json`: la transición de salud pasa de `at_seconds: 140` a **130** y la descripción se actualiza.
- `scenarios/S11_duplicated_and_out_of_order_events.json`: quito las transiciones celulares de t=10 y t=12; quedan las del GNSS en t=20 y t=25. La descripción explica que el `cellular_lost` viejo se ignora.

**`test_reducer_scenarios_spec.py`**: el oráculo independiente ya no pliega `report.journal` en orden de secuencia. Ahora:
- reconstruye el orden de commit desde `report.delivered`, tomando la primera aparición de cada `event_id`;
- mete cada `clock.tick` del edge antes de la primera entrada con un instante mayor;
- no reduce los derivados;
- falla si queda algún tic después del último evento.

Ver S3B-39.

**`test_runner_live_spec.py`**
- El tic del plazo debe salir de `sim-edge-01`, con `occurred_at == due_at`.
- `at_seconds` vale exactamente 610 (antes también se aceptaba `None`), y en S10 la transición está en 130 con el tic a `00:02:10Z`.
- Test nuevo `test_runner_writes_no_tick_after_the_last_event`.

### Punto 5: causa de R-009

Ninguna spec del PR A esperaba también el `close` como causa. Reforcé `test_reducer_incidents_spec.py::test_r009_recovery_times_out_without_new_evidence` con `updated.cause_event_ids == (tick.event_id,)`, y pasa.

## 2. Comandos y resultados reales

No ejecuté mutación ni la suite de carga.

| Comando | Resultado |
|---|---|
| `uv run pytest -q tests/spec` en b3cd985 **antes** de esta pasada | `55 failed, 2966 passed, 1 skipped in 332.47s` |
| `uv run ruff check tests/spec` / `ruff format tests/spec` | `All checks passed!` (3 archivos reformateados) |
| `uv run pytest -q tests/spec` sobre **0bf6860** | **`5 failed, 3032 passed, 1 skipped in 164.89s`** |
| Suites fuera de spec, **sin** mis cambios (`git stash`): `tests/adversarial`, `integration`, `e2e`, `invariants`, `faults`, `unit`, `security`, `tools` | `28 failed, 1207 passed, 8 xfailed` |
| Las mismas suites **con** mis cambios | `25 failed, 1210 passed, 8 xfailed` |

Las suites fuera de spec no tienen ningún fallo nuevo por mis cambios. Arreglan tres:
- `tests/e2e/test_cli_scenarios.py::test_every_scenario_is_deterministic_x3_json[S10…]`
- `…[S11…]`
- `tests/invariants/test_inv01_runtime_audit.py::test_scenarios_run_without_system_capabilities`

Los 25 fallos que quedan ya estaban en b3cd985 y son tests del autor que no puedo tocar:
- 17 en `tests/unit/edge/test_runner.py`, contando los 4 casos de `test_send_tracks_acks_by_status`;
- 2 en `tests/unit/edge/test_cli.py`, 2 en `tests/unit/edge/test_projection.py` y 2 en `tests/unit/edge/test_mutation_targets.py`;
- `tests/integration/test_runner_loads_from_disk.py::test_every_repo_scenario_loads_and_replays_identically`, por el mismo motivo de S3B-22;
- `tests/e2e/test_cli_scenarios.py::test_s11_s12_journal_level_expectations`;
- `tests/unit/test_check_traceability.py::test_real_matrix_is_complete`.

Recuento de tests en los archivos que cambiaron:

| Archivo | Tests |
|---|---:|
| `test_reducer_live_rules_spec.py` | 62 (antes 50) |
| `test_projection_spec.py` | 61 (antes 58) |
| `test_runner_live_spec.py` | 21 (antes 20) |
| `test_clock_tick_spec.py` | 44 |

## 3. Los 5 fallos que quedan: hallazgos para el autor

Ninguno es un fallo de los tests; todos señalan la implementación o la documentación.

- **F-1 (grave): la proyección viva se cae cuando un pánico llega en RECOVERY después de vencer el plazo.**
  - **Qué hace el reducer:** en un mismo paso emite el `IncidentUpdated` del cierre por R-009 y el `IncidentOpened` del pánico nuevo.
  - **Qué falla:** el `incident.updated` cerrado sale con `security_state: INCIDENT`, que es el estado de después del paso. El schema exige RECOVERY o NORMAL cuando el estado es `closed`. `derived_events` lanza `ContractViolation $.payload.security_state` y el pánico no se escribe.
  - **Cómo se reproduce:** pasa con un pánico normal y con uno en conflicto. Lo encontró la propiedad de hypothesis y lo fija el test nuevo `test_projection_spec.py::test_r009_close_of_a_panic_writes_a_valid_incident_updated[panic|panic_in_conflict]`. Con el tic como descubridor pasa.
  - **Tests que fallan:** esos dos casos y `test_projection_properties_spec.py::test_property_ticks_only_when_a_deadline_is_due`.
- **F-2: orden de las decisiones.** El plan §4 dice que, dentro de un grupo, las transiciones van por dimensión: seguridad, conectividad, energía, salud. Con la puerta 33 desatendida, la implementación emite R-043 (salud) antes que R-002 (seguridad). Falla `test_r043_the_door_that_overflows_still_counts_as_evidence`.
- **F-3: ID de los derivados de un conflicto.** b3cd985 da a los derivados de un conflicto un ID propio, pero el plan §6.5 sigue diciendo `uuid5(NS_DERIVED, f"{cause}:{i}")` para todos. Falla `test_panic_in_conflict_live_opens_incident_and_degrades`, y también fallaría el caso `panic_in_conflict` de F-1 aunque se arregle. Ver S3B-40.

## 4. Ambigüedades nuevas o resueltas

- **Resueltas por el plan vigente:** S3B-01, S3B-02, S3B-19, S3B-21, S3B-22, S3B-26, S3B-27 y la parte de S3B-29 que toca a R-009. Quedan **sustituidas** S3B-05 y S3B-06 en su lectura de "la puerta no entra"; las mantengo para "reabrir una puerta ya abierta" y para la regla que vuelve la salud a HEALTHY.
- **Cambio en S10 y S11 (ian):** cambié las transiciones esperadas en los archivos de escenario según el plan. En S10 la transición pasa a t=130. En S11 la caída celular de t=10 se ignora. ESCENARIOS.md probablemente siga describiendo lo anterior y debe revisarlo el autor.
- **S3B-37 (ian):** el plan no deja claro si R-043 salta solo cuando entra la puerta 33 o también con 32 justas. "Con causa el `door.opened` que lo llenó" puede leerse de las dos formas. Los tests fijan que solo salta al desbordar (`test_r043_not_with_exactly_32_doors`), con causa la puerta 33.
- **S3B-38 (ian):** con `out_of_order`, los derivados y las transiciones dependen del orden de entrega. Por ejemplo, invertir el lost y el restored del GNSS hace que la conectividad no se degrade nunca. Eso cambia lo que significa la falla `out_of_order` del Sprint 2. Los tests ya no comparan la parte del edge con la de la secuencia limpia; solo exigen que la corrida sea determinista.
- **S3B-39:** no está definido si el runner hace el tic antes o después de un evento del mismo instante que el plazo. El oráculo pone el tic antes de la primera entrada con instante **mayor** que el suyo. Ningún escenario del repo tiene ese empate.
- **S3B-40:** hay que documentar en §6.5 la fórmula de ID de los derivados de un conflicto. Hasta entonces, los tests siguen la fórmula escrita y fallan (F-3).
- **S3B-41:** no hice copia "antes de la segunda pasada" de las specs del Sprint 2 que modifiqué. Para PR-0010 sí se dejó una en `docs/revisiones`. Ahora queda en el historial de git (`a5d4744`). Si se quiere esa copia, la tiene que poner quien mantiene `docs/revisiones`.
