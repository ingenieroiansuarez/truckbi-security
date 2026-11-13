Actualicé los tests de spec del PR B a SPRINT-02-PLAN §5.5, los escribí desde §5.5, ADR-0012 y el schema, y los subí en el commit **`bde5351`** de la rama `worktree-agent-a5cb6cfe837299bfd` (sin push). Contra el código corregido quedan **22 fallos**: 20 son de compactación y vienen del código (el árbol de trabajo falla también sus propios tests de compactación) y 2 son diferencias entre el código y §5.5.

**Resultado real** de `uv run pytest -q -p no:randomly tests/spec`: `22 failed, 2072 passed, 1 skipped in 55.03s`.

Cómo lo corrí: copié el árbol de `/home/claude/truckbi-security` (rama `feat/sprint-02-retention-budget`, cambios sin commit) al scratchpad y le puse encima mi `tests/spec`. No toqué el checkout compartido. `ruff check` y `ruff format --check tests/spec` pasan.

### Los 22 fallos

1. **Compactación, 20 tests de `test_retention_compaction_spec.py`.** `compact_heartbeats()` lanza `StoreError: error de SQLite: IntegrityError` incluso en el caso básico (por ejemplo, `test_second_compaction_has_nothing_left` falla en la primera llamada). En la misma copia, los tests propios del código también fallan: `tests/unit/adapters/test_sqlite_store_retention.py` y `tests/adversarial/test_adv_0005_cde.py` dan 23 fallos y 57 aprobados juntos, entre ellos `test_chain_at_counts_compacted_rows` y `test_mark_inside_a_gap_is_not_a_rollback`. Esta parte del árbol parece estar a mitad de una edición. No cambié ninguna aserción de compactación por esto.
2. **`test_ranges_are_capped_at_256_per_device`.** Sin presupuesto, el agregado número 257 (que abre el rango 257) sale `REFUSED`. §5.5 dice que, al pasarse de 256, "los dos más viejos se funden" y la secuencia del hueco pasa a agregado viejo. No dice que se rechace. Mi test sigue §5.5.
3. **`test_kill_9_before_commit_does_not_count_the_aggregate`.** Después de un kill -9 real a mitad de la ventana, la re-entrega sale `ACCEPTED`; esperaba `AGGREGATED`. §5.5 dice que al arrancar la ventana vigente deja su cuota y la ventana nueva la retoma, sin distinguir cómo murió el proceso. Con un cierre limpio el código sí la retoma (`test_restart_does_not_give_another_n` pasa). Parece que la cuota no sobrevive a un crash, y ese es justo el caso de un corte de energía (ADV-0005-52).

### Qué cambié y por qué

Los originales de los tres archivos con aserciones cambiadas están literales en `docs/revisiones/PR-0005/`:
- `test_retention_schema_spec.original.py.txt`
- `test_retention_flood_spec.original.py.txt`
- `test_retention_runner_spec.original.py.txt`

En `test_retention_store_spec.py` y `test_retention_compaction_spec.py` solo agregué tests, salvo una aserción del test nuevo de ingest que corregí (ver abajo).

**`tests/spec/test_retention_schema_spec.py`**
- El `aggregate` base de `tamper.detected` ahora lleva `sensor_ids` y `other_sensor_events` (§5.5). Eso arregla los tests que fallaban: kinds, bordes de `count` y `window_s`, orden first/last, 1.1, versiones menores nuevas y campos requeridos, que ahora cubren los siete de tamper.
- Tests nuevos:
  - tamper sin `sensor_ids` o sin `other_sensor_events`, o con solo los cinco campos de §5.4, es inválido;
  - `identity.failed` con esos dos campos es inválido (sigue con cinco);
  - `sensor_ids` acepta 1, 2 y 32 elementos y rechaza vacío, 33, repetidos, `id` inválidos, tipos erróneos y `None`;
  - `other_sensor_events` acepta 0, 1 y 1e9 y rechaza -1, 1e9+1, `bool`, texto, decimal y `None`;
  - el schema no exige que `sensor_ids` venga ordenado (eso lo garantiza el store).

**`tests/spec/test_retention_flood_spec.py`**
- `assert_summary`:
  - exige que el `event_id` sea uuid versión 5;
  - en tamper, exige `sensor_ids` ordenados, distintos, entre 1 y 32 y sacados de los agregados (iguales a todos si hay 32 o menos), y `other_sensor_events` igual a los agregados de sensores que no están en la lista.
  - Esto arregla `every_transaction`, `open_closes_every_open_window`, `flood_without_budget` y `kill_9_between`.
- `test_summary_that_does_not_fit_keeps_the_window_open`:
  - el resumen ahora se cobra del espacio general;
  - en `roomy` se agranda el espacio general y no la reserva P0;
  - después de emitirse, `degraded is False`, el resumen queda en `by_class["flood"]` y `protected` y `critical` quedan en 0;
  - se agrega que una ventana vencida que nadie cerró no degrada.
- `test_flood_by_reason_keeps_both_sub_reserves_intact`, rediseñado:
  - los P0 llegan desde otro dispositivo para no cortar el rango de secuencias del atacante;
  - con el espacio general agotado, el resumen no cabe y la ventana sigue abierta con 247, sin pasar a las reservas;
  - al reabrir con más espacio general sale un solo resumen con el conteo exacto, que va a `flood`;
  - siguen las comprobaciones de P0 guardados, P1 `REFUSED` y ningún `security.state_changed`.
- `test_kill_9_before_commit…`: la re-entrega pasa de `ACCEPTED` a `AGGREGATED` y la ventana queda `(T0, 20, 1)`, por la cuota que sobrevive al arranque.
- Tests nuevos:
  - la cuota sobrevive al arranque;
  - el `event_id` del resumen depende del primer `boot_id`: es igual si el resumen sale al reabrir y distinto con otro primer arranque;
  - `is_aggregated`;
  - el primer tamper de un sensor nuevo entra `ACCEPTED` después de N;
  - tope de 32 sensores guardados;
  - `sensor_ids` con 3 sensores y con más de 32;
  - un resumen falsificado por la fuente es `CONFLICT`, sube `anomaly_overflow()` en 1, no se guarda y no avanza la secuencia;
  - un agregado cobra 64 B por dispositivo nuevo y por rango extra, y libera 64 B al unir rangos;
  - un agregado cuyas filas no caben es `REFUSED`;
  - tope de 256 rangos.

**`tests/spec/test_retention_runner_spec.py`**
- Cambié `runner_without_expiry_leaves_no_summary…` por `…gets_the_summary_from_the_reopen`. Como el runner ahora corre `process_inbox()` al reabrir, el journal tiene 20 individuales más un resumen con `count` 5, y `lost == 0`.
- Tests nuevos:
  - con las fallas `duplicate` y `crash_after_commit` sobre un agregado, `lost == 0`, `duplicated == 0` y la suma de `count` es 5 (ADV-0005-58);
  - con `crash_before_commit` sobre un agregado, no se pierde nada.

**`tests/spec/test_retention_store_spec.py`**
- Test nuevo de `IngestPipeline`: `persisted == 2` y `refused == 3` (ADV-0005-08).
- Corregí ahí mismo una aserción mía: había exigido `inbox_pending() == 2`, pero el pipeline puede mover los eventos al journal. Ahora es `inbox_pending() + journal_count() == 2`.

**`tests/spec/test_retention_compaction_spec.py`**
- Dos tests nuevos de §5.5: un latido con una secuencia ya compactada y otro contenido es `DUPLICATE`, y otro tipo de evento con esa secuencia es `CONFLICT` `sequence_reused`.

### Ambigüedades de §5.5 (las reporto, no las resuelvo; entre paréntesis la lectura que usa el test)
- **R-14:** no está claro si en "hasta 32 sensores guardados por ventana" cuentan los sensores guardados dentro de N. (Los cuento.)
- **R-15:** no se dice si la cuota retomada al arrancar aparece en `open_flood_windows()` antes de que llegue otro evento de esa clave. (No aparece; el código coincide.)
- **R-16:** con más de 32 sensores agregados, no se dice cuáles 32 van en `sensor_ids`. (Solo exijo invariantes.)
- **R-08 queda resuelta:** §5.5 dice que la ventana bloqueada "sigue contando".
- **Posible contradicción con ADR-0012:** según §5.5, un agregado cuyas filas no caben va `REFUSED`, pero ADR-0012 y §5.4 dicen que una inundación que no cabe va `AGGREGATED`. Con el espacio general agotado, cualquier corte en las secuencias del atacante (un P0 suyo en medio o un dispositivo nuevo) hace que las siguientes `identity.failed` y `tamper.detected` sean `REFUSED`, y la fuente las tiene que guardar. Los tests siguen §5.5. Lo tiene que decidir ian.
