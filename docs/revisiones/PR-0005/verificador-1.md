# Verificación independiente del PR #5 (`feat/sprint-02-retention-budget`, commit `f465a67`)

## Resumen

Todos los hallazgos marcados como corregidos quedan VERIFICADOS, salvo ADV-0005-60, que queda NO VERIFICADO porque la corrección documental está incompleta. ADV-0005-06 cumple la decisión de ian y no es más débil que lo que ella exige. La corrección del kill -9 que encontró el especificador también queda verificada.

Tengo un hallazgo nuevo, N-01, de severidad Baja. ADV-0005-51 es el único test rojo de toda la suite.

## Entorno y método

**Dónde trabajé.**
- Hice `git fetch` y el commit de origin es `f465a67`, igual que el HEAD local.
- Trabajé en un worktree propio y separado: `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v3`, con su propio `.venv`.
- No modifiqué `/home/claude/truckbi-security`: `git status` sigue limpio. No hice push.
- El worktree sigue registrado. Para quitarlo: `git worktree remove --force <ruta>`.

**Integridad de los tests.**
- `tests/adversarial/test_adv_0005_ab.py` y `test_adv_0005_cde.py` son idénticos a los de `origin/adv/0005-ab` (`b773105`) y `origin/adv/0005-cde` (`2b675ef`). El autor no los tocó.
- Los `tests/spec/test_retention_*` son idénticos al commit del especificador `59d47aa`.
- Las copias `.py.txt` coinciden byte a byte con sus commits:
  - `870ff9b`, `7f2422a` y `12824c4` (A+B);
  - `c88b6e0` y `8c70c1c` (C+D+E);
  - `8ad6edf` (los originales de spec) y `bde5351` (la ronda 2 de spec).

**Mutantes.** Los apliqué a mano con un script y restauré cada archivo después: `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/vmut/run.py`. Cada mutante corrió contra `tests/unit` y `tests/spec` con `-x`.

**Sondas propias.** Están en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/vprobe/test_vprobe.py`. No las agregué al repo. Son 5 y pasan las 5 (`5 passed`).

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q -p no:randomly tests` | `1 failed, 3054 passed, 1 skipped in 301.12s` |
| `uv run ruff check` | `All checks passed!` |
| `uv run ruff format --check` | `187 files already formatted` |
| `uv run mypy` | `Success: no issues found in 20 source files` |
| `uv run python tools/check_traceability.py` | `11 módulos públicos, 0 errores` |
| Los dos archivos adversariales juntos | `1 failed, 27 passed` |
| El test de kill -9 de spec junto con `tests/faults/test_flood_kill9.py`, 3 veces | `2 passed` las 3 veces |

- **El único fallo** de la suite es `tests/adversarial/test_adv_0005_cde.py::test_adv0005_51_forged_compaction_hides_a_panic_without_trace` (ADV-0005-51, abierto a propósito). Falla con `el pánico desapareció sin rastro; replay = ['door.opened', 'door.opened']`.
- **El salto** es `test_retention_policy_spec.py:203`: `total_bytes=None` es válido. Ya estaba desde `32912c9` y es legítimo.
- **Marcas de salto o falla esperada:** no hay `xfail` ni `skip` en los tests adversariales, en los de spec de retención ni en `test_sqlite_store_retention.py`.

## Resultado por hallazgo

### Adversario A+B (`tests/adversarial/test_adv_0005_ab.py`)

**Cómo verifiqué que los tests ejercitan el caso.** Instrumenté `receive` y `receive_many` y conté los estados de cada test.

- **ADV-0005-01: VERIFICADO.**
  - El test pasa, sin cambios respecto del original.
  - **M18b** (el resumen entra con el límite `PROTECTED`): lo mata `test_summary_that_does_not_fit_keeps_the_window_open`.
  - **M18a** (el resumen se cobra en el bucket `protected`): lo mata `test_summary_is_charged_to_the_flood_bucket`.
- **ADV-0005-02, 02b y 02c: VERIFICADO.**
  - Los tres pasan sin cambios. Pero usan la fórmula vieja del id, así que hoy pasan en parte porque el id ya no se predice.
  - Lo cerré con 3 sondas que usan la fórmula de §5.5:
    - el candidato `k=0` ya está en el journal y después corre `process_inbox`;
    - el `k=0` es el recibo de un agregado;
    - de `k=0` a `k=4` están en el inbox con la ventana abierta al reabrir.
  - En los tres casos no se lanza ninguna excepción, el pánico entra y el resumen toma el siguiente `k` libre, con el conteo correcto. La re-entrega del agregado del `k=0` da `DUPLICATE`.
- **ADV-0005-03: VERIFICADO.**
  - El test pasa, sin cambios.
  - **M03** (`blocked` o `aggregated >= 0`) y **M03b** (la lógica original, `aggregated > 0`): los mata `test_summary_that_does_not_fit_keeps_the_window_open`.
  - Una sonda confirma que `degraded` vuelve a `False` cuando el resumen bloqueado cabe.
- **ADV-0005-04: VERIFICADO.**
  - El evento forjado da `CONFLICT`.
  - El ajuste de la ronda 2 solo agrega `sensor_ids` y `other_sensor_events` para que el evento siga siendo válido según el schema. La aserción es la misma.
- **ADV-0005-05: VERIFICADO.**
  - El test pasa, sin cambios.
  - Mutante **LOST** (`+ max(0, |agg| - Σcount)` reemplazado por `+ 0`): lo mata `test_aggregated_acks_count_through_their_summary`.
- **ADV-0005-07: VERIFICADO.**
  - El ajuste cambia "1 fila" por "filas ≤ 1 + espacio/64, todas cobradas". Es la cota de §5.5 y no afloja lo que pedía el hallazgo (que las filas queden acotadas y cobradas).
  - El test sí agrega: 4 `AGGREGATED`, y el resto `REFUSED` cuando se acaba el espacio.
- **ADV-0005-08: VERIFICADO.**
  - El test pasa, sin cambios.
  - Mutante **PERSIST** (volver a contar los `REFUSED` como persistidos): lo mata `test_refused_is_not_counted_as_persisted`.
- **ADV-0005-09: VERIFICADO.**
  - Pasa con 3000 latidos aceptados y compactados.
  - El ajuste mide el crecimiento en lugar de una cota absoluta que quedaba por debajo del piso del esquema. Es lo que pedía el hallazgo.
- **ADV-0005-10: VERIFICADO.**
  - Mutante **FRESH** (quitar la excepción del sensor nuevo): lo mata `test_tamper_on_a_new_sensor_is_stored_and_sensors_are_capped`.
  - La aserción del test no se aflojó: el sensor tiene que aparecer en el journal, uno a uno o en `sensor_ids`.
- **ADV-0005-11: VERIFICADO.** Cada mutante hace fallar al menos un test de `tests/unit` o de `tests/spec`.

  | Mutante | Test que lo mata |
  |---|---|
  | M14 (`>=` reemplazado por `>` en `aggregated_slot`) | `tests/unit/adapters/test_sqlite_store_retention.py::test_old_redelivery_of_the_highest_aggregate_is_not_added` |
  | M18 (a y b) | Los dos de ADV-0005-01 |
  | M03 | `tests/spec/test_retention_flood_spec.py::test_summary_that_does_not_fit_keeps_the_window_open` |
  | M06, M06b y M06c (`min`/`max` reemplazados por primero/último, en conjunto y por separado) | `test_heartbeats_out_of_order_keep_min_and_max` |

- **ADV-0005-12: VERIFICADO.** PROTOCOLO_EVENTOS §3.1 tiene la tabla de los cinco estados, con lo que es ACK y lo que hace la fuente en cada uno. Incluye `refused` (la fuente lo conserva y `next_sequence` no avanza) y el `conflict` por un `aggregate` forjado.
- **ADV-0005-13: VERIFICADO**, con la reserva de N-01.
  - El test pasa.
  - Mutante **F13** (alcance `device_id` en lugar de `"*"`): lo mata el test adversarial 13, pero ningún test de `tests/unit` ni de `tests/spec` lo mata.
- **ADV-0005-14: VERIFICADO.**
  - El pánico atrasado entra `ACCEPTED` y llega al journal.
  - La precondición que aceptaba `REFUSED` (ronda 3) ya no se usa: los 260 agregados salen `AGGREGATED`.
  - Mutante **CAP** (no descartar el rango más viejo): lo mata `test_range_cap_drops_the_oldest_range`.
- **ADV-0005-15: VERIFICADO.**
  - Con el tope lleno, la inundación siguiente vuelve a recibir `AGGREGATED`.
  - Mutante **RD** (no contar `ranges_dropped`): lo matan el test unitario y `test_dropped_ranges_are_counted`.

### Adversario C+D+E (`tests/adversarial/test_adv_0005_cde.py`)

- **ADV-0005-50, 50b y 50c: VERIFICADO.** Los tests pasan sin cambios. Las sondas de la fórmula nueva (las de ADV-0005-02) y el test 59 cubren la colisión real.
- **ADV-0005-52: VERIFICADO.**
  - El test pasa sin cambios: 595 agregados y `config.applied` `ACCEPTED`.
  - Mutante **Q52** (no retomar la cuota al arrancar): lo mata `test_quota_survives_a_restart_inside_the_window`.
  - `tests/faults/test_flood_kill9.py` se reforzó: ahora exige `[20, 0, 0, …]` individuales por arranque.
- **ADV-0005-53 y 53b: VERIFICADO.**
  - En el 53, con el espacio general agotado, casi todo sale `REFUSED`. Es lo que permite §5.5, y la cota que se exige se mantiene.
  - El 53b sí ejercita la cota: 6499 agregados de un solo dispositivo, con los rangos acotados por `RANGE_CAP`.
- **ADV-0005-54: VERIFICADO.**
  - El ajuste reemplaza `_store_summary` en lugar de `close_windows` y agrega una precondición explícita. La aserción `not ok` es la misma.
  - Mutante **REOPEN** (quitar el `process_inbox()` al reabrir): lo mata `test_runner_without_expiry_gets_the_summary_from_the_reopen`.
- **ADV-0005-55: VERIFICADO.** Lo mata el mismo mutante FRESH. La aserción del test es la misma.
- **ADV-0005-56 (documental): VERIFICADO.** ROADMAP, Sprint 3: el reducer lee `open_flood_windows()` con sus `sensor_ids`. ADR-0012 dice lo mismo en la línea 49.
- **ADV-0005-57 ([tamper] e [identity]): VERIFICADO.** Los dos dan `CONFLICT` y nada con `aggregate` llega al journal.
- **ADV-0005-58: VERIFICADO.**
  - El test pasa (hay `DUPLICATE` en la re-entrega).
  - Mutante **R58** (quitar `is_aggregated`): lo mata `test_duplicate_of_an_aggregate_counts_as_aggregated`.
- **ADV-0005-59: VERIFICADO.** El resumen llega al journal con los 32 candidatos ocupados. El bucle de búsqueda no tiene tope.
- **ADV-0005-60 (documental): NO VERIFICADO.**
  - **Lo que está bien:**
    - ADR-0014 §11, R23 (probabilidad Baja, impacto Alta, residual de 51 explícito), ADR-0012 y SPRINT-02-PLAN ya describen los tramos.
    - De ADR-0014 §10 se sacó la frase de las lápidas.
  - **Lo que queda:**
    - `packages/adapters/src/guardian_adapters/_retention.py:14-16`: el docstring del módulo sigue diciendo "Un latido compactado queda como lápida: conserva su huella y su eslabón (la cadena y la marca de agua no cambian, ADR-0014 §10)". Es justo lo que el hallazgo pedía corregir.
    - ADR-0014 §10 (línea 24) sigue afirmando sin salvedad que la marca "Detecta … un `DELETE` o un `UPDATE` de evidencia", y que "la retención del PR B solo borra … latidos compactados". No menciona el residual de ADV-0005-51, que lo contradice: un tramo forjado borra cualquier fila sin que la marca lo vea. ADV-0005-60 pedía el residual dicho explícitamente también en §10.

### ADV-0005-06, reemplazado por la decisión de ian: VERIFICADO

El test `test_adv_0005_06_aggregated_tamper_is_evidence_from_the_open_window` exige más de lo que pide la decisión ("el reducer lee las ventanas abiertas", registrada en ADR-0012 línea 49):
- la evidencia en `open_flood_windows()` desde la misma transacción, con `aggregated == 1`, `stored == 0`, `started_at` y el sensor;
- `critical` y `protected` en 0, aunque la reserva de 4096 B tenía lugar;
- `degraded` encendido cuando la ventana vence sin espacio;
- el resumen exacto cuando hay espacio: `count == 1`, `sensor_ids`, `other_sensor_events == 0`, los instantes y el cobro en el bucket `flood`.

El original de la ronda 3 exigía el tamper uno a uno en el journal, que es lo que la decisión descartó.

Una sonda propia agrega un caso: con la política ajustada y un reinicio, la ventana bloqueada sigue visible con su sensor y `degraded` en `True`, y sigue contando (`aggregated` sube a 2).

### El hallazgo del especificador (kill -9 real): VERIFICADO

- `test_kill_9_before_commit_does_not_count_the_aggregate` pasa, y exige que el hijo muera con `-SIGKILL`.
- Mutante **K9** (no restaurar `stored_sensors` desde la cuota al arrancar): el test vuelve a fallar con la re-entrega en `ACCEPTED`.
- El único cambio en el test es `ACCEPTED`, que pasa a `AGGREGATED`, más la aserción de la ventana `(T0, 20, 1)`. Es lo que dice §5.5.

## Hallazgo nuevo

### N-01: la corrección de ADV-0005-13 solo la protege un test que mutmut no corre

- **Severidad:** Baja (enfoque B, calidad de los tests).
- **Ubicación:**
  - `packages/adapters/src/guardian_adapters/sqlite_store.py:988`;
  - `tests/unit/adapters/test_sqlite_store_retention.py::test_summary_from_a_source_is_counted_as_forged`;
  - `tests/spec/test_retention_flood_spec.py::test_forged_summary_from_a_source_is_conflict`.
- **Reproducción:**
  1. En la línea 988, cambiar `(_FORGED_SUMMARY, _ANY_DEVICE)` por `(_FORGED_SUMMARY, event.device_id)`.
  2. Correr `pytest -q -p no:randomly tests/unit tests/spec`: da `2734 passed, 1 skipped` y el mutante sobrevive.
  3. Solo lo mata `tests/adversarial/test_adv_0005_ab.py::test_adv_0005_13_…`.
- **Por qué importa:**
  - `pyproject.toml:152` le dice a mutmut que corra solo `tests/unit` y `tests/spec`, así que la mutación oficial no ve esta corrección.
  - Los dos tests usan un único `device_id` y no miran la columna del alcance.
- **Corrección propuesta:** un test unitario con dos o más `device_id` forjados que exija una sola fila de `anomaly_overflow` con `kind='forged_summary'`.

## Observaciones (no son hallazgos)

- No existe `docs/revisiones/PR-0005.md`. CLAUDE.md pide consolidar ahí los hallazgos.
- El especificador (R-10) y C+D+E señalaron tres riesgos que siguen abiertos y que debe aceptar ian:
  - Con el espacio general agotado, una inundación desde un dispositivo nuevo o con huecos sale `REFUSED`, no `AGGREGATED`, como permite §5.5. Eso contrasta con el "va AGGREGATED" de ADR-0012 y §5.4.
  - El resumen de una ventana bloqueada conserva el `window_s` original aunque cubra horas.
  - El runner trata un `REFUSED` como entregado y no lo reintenta.
- El residual que señaló A+B en la ronda 4 está documentado en §5.5: una re-entrega muy tardía de un rango descartado se vuelve a contar e infla el conteo.

## Riesgos que quedan

- ADV-0005-51 sigue abierto y espera la decisión de ian.
- La documentación de ADV-0005-60 está incompleta (§10 y el docstring de `_retention.py`).
- N-01.
