# Tests de `tests/adversarial/test_adv_0005_cde.py` ajustados a la corrección

Mantengo los cuatro hallazgos (53, 54, 55 y 57). Ajusté sus tests a la corrección sin aflojar lo que cada uno exige, y la corrección del autor pasa todos los tests de mi archivo salvo uno nuevo, ADV-0005-59: un hallazgo sobre la propia corrección de 50.

**Archivo final:** `tests/adversarial/test_adv_0005_cde.py`, en la rama `adv/0005-cde`, commit `8c70c1c` (ya en origin). El original sigue literal en `docs/revisiones/PR-0005/test_adv_0005_cde.original.py.txt` y en el commit `c88b6e0`.

## Resultados reales

| Contra | Comando | Resultado |
|---|---|---|
| Código original del PR | `uv run pytest -q -p no:randomly tests/adversarial/test_adv_0005_cde.py` en mi worktree | 12 failed, 1 passed (pasa el 59, que no aplica sin sal), sin errores |
| Corrección del autor (sin commit) | `/home/claude/truckbi-security/.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider tests/adversarial/test_adv_0005_cde.py` desde mi worktree; los paquetes se cargan de `/home/claude/truckbi-security/packages` | 12 passed, 1 failed (`test_adv0005_59…`) |

`ruff check` y `ruff format` quedaron limpios.

## Nota literal de lo que cambié y por qué

- **ADV-0005-53 (`test_adv0005_53_aggregated_flood_grows_tables_outside_the_budget`).**
  - La precondición pasó de `statuses <= {AGGREGATED, ACCEPTED}` a `statuses <= {AGGREGATED, ACCEPTED, REFUSED}`.
  - Motivo: el contrato corregido responde `REFUSED` (sin ACK, la fuente conserva el evento) cuando la fila nueva de `devices` no cabe. Es una de las salidas que propuse.
  - Las aserciones del hallazgo no cambiaron: `aggregated_ranges ≤ AGGREGATED_RECEIPTS` y `devices ≤ AGGREGATED_RECEIPTS`.
- **ADV-0005-53b (nuevo, `test_adv0005_53b_gapped_sequences_of_one_device_grow_ranges_without_bound`).**
  - Cubre la variante de un solo dispositivo con secuencias salteadas, que no paga `ROW_COST`.
  - Contra el original da 6 499 rangos y falla. Contra la corrección pasa gracias a `RANGE_CAP`.
- **ADV-0005-54 (`test_adv0005_54_runner_checks_cannot_see_a_lost_aggregate`).**
  - Tienes razón: mi `lossy` borraba `flood_windows` en cada transacción y, con el cierre al inicio de cada una, nunca quedaba un `AGGREGATED` que perder. Bajo el contrato nuevo, la precondición era falsa.
  - Ahora el reemplazo es `_retention._store_summary` por una función vacía. La ventana se cierra con sus 5 agregados, pero el resumen nunca llega al inbox.
  - Agregué la precondición explícita: el journal tiene 20 `identity.failed` individuales de 25 entregados.
  - La aserción no cambió: `not report.journal_checks.ok`. El original falla (`lost=0`) y la corrección pasa, porque su `lost` suma `|aggregated| - Σcount`.
- **ADV-0005-55 (`test_adv0005_55_flood_on_one_sensor_masks_a_tamper_on_another`).**
  - La precondición pasó de `is S.AGGREGATED` a `in {ACCEPTED, AGGREGATED}`: los dos son ACK, y la corrección elige `ACCEPTED`.
  - La aserción quedó igual de estricta: `cam-cargo-1` tiene que aparecer en el journal, como `sensor_id` de un evento o dentro de `aggregate.sensor_ids`. Leer `sensor_ids` permite que también valga una corrección que agregue el evento sin perder el sensor.
- **ADV-0005-57 (`test_adv0005_57_a_source_can_inject_a_forged_summary`, ahora con dos casos).**
  - `[tamper]`: el evento forjado se arma con lo que el schema vigente acepte. Primero se intenta con `sensor_ids` y `other_sensor_events`; si da `ContractViolation` (schema original), se arma sin ellos.
  - `[identity]` (nuevo): usa un `identity.failed` 1.1 con `aggregate`, que no cambió entre versiones del schema.
  - Aserción ampliada: el recibo no es `ACCEPTED` y ningún evento con `aggregate` llega al journal.
- **Fixture `_close_leaked_stores` (autouse).** Cierra al final de cada test los stores que un test rojo dejó abiertos al fallar. Sin él, los tests 50 dejaban un `ResourceWarning` que pytest convertía en un ERROR en el teardown del test 53. No cambia ninguna aserción y no usa `__func__`, que INV-01 prohíbe.
- **50, 50b, 50c, 51, 52 y 58** quedan sin cambios en sus aserciones.
  - Aviso sobre los tres de 50: pasan contra la corrección en parte porque el atacante ya no calcula el id con la fórmula vieja. Por eso agregué el 59.

## Hallazgo nuevo sobre la corrección

### ADV-0005-59: ocupar los 32 ids candidatos impide para siempre que el resumen llegue al journal

- Severidad: Media
- Enfoque: E, C
- Veredicto: CONFIRMADO en simulación, PLAUSIBLE en producción.
- Ubicación: `/home/claude/truckbi-security/packages/adapters/src/guardian_adapters/_retention.py`, en `_summary_raw` (líneas 501-514 de la versión que leí) y en `_SUMMARY_ID_TRIES = 32`.
  - La sal es el primer `boot_id` del store (`_SQL_FIRST_BOOT`).
  - El comentario dice "una fuente no puede calcular de antemano el `event_id` del resumen". Pero ese `boot_id` viaja en el sobre de los eventos: en el runner, la fuente simulada usa justamente el `boot_id` del store.
- Reproducción: `test_adv0005_59_occupying_every_summary_id_suppresses_the_summary`.
  - La fuente calcula `uuid5(NS, f"{boot_id}:{first.event_id}:{k}")` para k de 0 a 31 y ocupa los 32 ids con eventos `door.opened`.
  - El pánico entra: la denegación de servicio de 50 sí quedó corregida.
  - Pero tras vencer la ventana, cerrar y reabrir 1 h después, el journal no tiene ningún resumen: la ventana queda bloqueada para siempre, contando y en `degraded`.
- Impacto:
  - Con 32 eventos baratos, una fuente hostil logra que el conteo de una inundación (identidad o sabotaje) nunca se vuelva evidencia en el journal, que es lo que leerá el reducer del Sprint 3.
  - En producción depende de que la fuente conozca el primer `boot_id` del edge. No es secreto: aparece en los eventos del edge y en la nube.
- Corrección propuesta:
  - Usar una sal secreta y aleatoria del store (generada en la migración y nunca emitida), o un UUID aleatorio guardado en `flood_windows` al abrir la ventana.
  - Y que el resumen nunca dependa de un número finito de ids libres: por ejemplo, si todos están ocupados, generar `uuid4()` y guardarlo en la ventana para que el replay sea determinista.
- Estado: Abierto
