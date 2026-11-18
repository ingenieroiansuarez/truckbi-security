# Verificación de PR-0011 (Sprint 3, PR B): verificador 1

- Worktree: `/tmp/claude-0/verif-0011`, rama `verif/0011`, sin push. No toqué código de producción ni tests existentes.
- Commit: `42f838f` test(adversarial): verificación de las correcciones del PR-0011. Agrega solo `tests/adversarial/test_verif_0011.py`.
- Antes de cada `uv`: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

**Resumen:** 19 hallazgos verificados y 2 no verificados (-53 y -58), en los dos casos por el test, no por el código. Encontré 4 problemas nuevos: dos introducidos por las correcciones (V0011-01, Alta, y V0011-02, Media), uno sin corregir de ADV-0011-05 en el runner (V0011-03) y uno de documentación (V0011-04).

## Integridad de los tests adversariales

Comando: `diff docs/revisiones/PR-0011/test_adv_0011_{abh,cefg}.original.py.txt tests/adversarial/test_adv_0011_{abh,cefg}.py`

- Solo se quitaron marcadores `xfail`, y en `abh` el import de `JournalCorrupted`, que solo usaba un marcador.
- Ninguna aserción cambió.
- -53 y -58 conservan su `xfail(strict=True)`.

Los tests del especificador (`tests/spec/`) solo los cambia el commit `82e5117` (cuarta pasada del especificador). Los commits del autor solo ajustan sus propios tests unitarios a las columnas nuevas y al orden nuevo de las marcas.

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:randomly tests/adversarial tests/spec/test_projection_hardening_spec.py tests/unit/edge` | `388 passed, 10 xfailed in 103.37s`. De esos xfail, solo 2 son del PR-0011 (-53 y -58); el resto son riesgos previos ya registrados. |
| `uv run pytest -q --no-cov -p no:randomly --runxfail tests/adversarial/test_adv_0011_cefg.py -k "53 or 58"` | `2 failed`. -53: `assert [True, False, False] == [True, True, True]`. -58: `152893 -> 182794 bytes`. |
| `uv run pytest -q --no-cov -p no:randomly tests/faults/test_projection_kill9.py` | `1 passed in 198.27s` (100 iteraciones; ahora exige tics, marcas y un paso con varios derivados) |
| `uv run pytest -q --no-cov -p no:randomly tests/spec tests/unit tests/integration tests/e2e tests/load/test_projection_load.py` | `4033 passed, 1 skipped in 307.77s` |
| `uv run pytest -q --no-cov -p no:randomly tests/adversarial/test_verif_0011.py` | `4 passed, 2 xfailed in 67.13s` |
| `uv run pytest ... --runxfail tests/adversarial/test_verif_0011.py -k v0011_0` | `2 failed`, cada uno en la aserción del defecto (detalle abajo) |
| `uv run ruff format` + `ruff check` sobre `test_verif_0011.py` | `All checks passed!` |
| `uv run mypy` sobre `test_verif_0011.py` | 2 errores por `_support` sin stubs, los mismos que da `test_adv_0011_cefg.py` |

No corrí mutación ni la carga completa de `tools/perf` (solo `tests/load/test_projection_load.py`).

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| ADV-0011-51 / -03 | VERIFICADO | Los tests -51 y -03 pasan sin `xfail`: la proyección ya no lanza y el reinicio arranca. Leí el código: `_sequence` es propio del edge y un derivado inválido da `derived_invalid` (FAULT) sin detener la reducción. Hay una regresión nueva en la reconstrucción de la secuencia: V0011-01. |
| ADV-0011-01 | VERIFICADO | El test pasa. `_SQL_PLACE_MARKS` corre por cada arrival en `_move_inbox`, también si la fila va a cuarentena, y nada más borra filas del inbox ni anomalías (lo comprobé con grep). `catch_up` solo toma marcas con `reduce_after` asignado y `<= last_position`, igual que el replay. |
| ADV-0011-02 | VERIFICADO | El test pasa. `_journal` usa `journal_rows` cuando la base está vuelta atrás, y `store_health` da FAULT. |
| ADV-0011-52 / -04 | VERIFICADO | Los dos tests pasan. `_same_derived` compara dispositivo, fuente, tipo, causa, correlación, payload e instante; un ID ocupado pasa al candidato `k` y la salud da `derived_id_taken`. |
| ADV-0011-53 | NO VERIFICADO por el test; el código está corregido | Ver la sección "Los dos que siguen en xfail". |
| ADV-0011-55 | VERIFICADO | El test pasa. La caché de marcas lee `WHERE id > seen`. Info: mientras haya una marca sin lugar, `_SQL_MARK_PLACES` vuelve a leer `(id, reduce_after)` de todas las anomalías; son enteros, así que el costo es bajo. |
| ADV-0011-56 | VERIFICADO | El test pasa. Revisé las intercalaciones: una marca registrada después de leer `last` tiene `reduce_after >= last`; si es igual, va al final del lote, en el mismo lugar que en el replay. |
| ADV-0011-58 | NO VERIFICADO por el test; el código está corregido | Ver la sección "Los dos que siguen en xfail". |
| ADV-0011-59 | VERIFICADO | El test pasa. `flood_evidence(store, owner)` filtra por `FloodWindow.vehicle`. El residual S3B-54 ya está registrado para ian. |
| ADV-0011-05 | VERIFICADO en la proyección | El test pasa y `tick` devuelve según el recibo. Sigue abierto en el runner: V0011-03. |
| ADV-0011-06 / -54 | VERIFICADO en lo pedido; con una regresión nueva | Los dos tests pasan. La ventana `LINK_REORDER_WINDOW` introduce V0011-02. |
| ADV-0011-07 | VERIFICADO | El test pasa. Además, `test_verif_0011_07_...` es una propiedad con hypothesis de 150 ejemplos, con hasta 8 aperturas en 4 días. Comprueba que ningún periodo de 24 h pase de 12 h, con un oráculo propio que evalúa todos los quiebres, y que un recorte sea el máximo posible (1 µs más viola el tope). Pasa. |
| ADV-0011-08 | VERIFICADO | El test pasa. El hijo del L4 escribe tamper, su conflicto `sequence_reused`, tics y pasos con varios derivados, y el oráculo pasa `mark_id`. El L4 pasa. |
| ADV-0011-57 | VERIFICADO | El test pasa. `_new_incident_id` toma el siguiente candidato si el ID ya está entre los incidentes o en `closed_ids`. |
| ADV-0011-09 | VERIFICADO | El test pasa. Un P0 en conflicto que no es pánico no mueve el reloj y solo aplica `_damage`. |
| ADV-0011-10 | VERIFICADO | ADR-0017, Consecuencias, está corregido. El especificador quitó la exclusión de las ventanas abiertas y agregó `test_property_live_state_equals_replay_with_open_flood_windows`, que pasa. |
| ADV-0011-11 | VERIFICADO; el texto nuevo trae contradicciones | El plan §6.5 ya describe la escritura de los derivados que faltan, pero el texto nuevo dice cosas falsas: V0011-04. |
| ADV-0011-12 | VERIFICADO (documentado) | ADR-0017, Consecuencias, y el plan §6.4 lo registran. |

### Los dos que siguen en xfail: veredicto propio

**ADV-0011-53. El autor tiene razón: el test no puede pasar con un código correcto.**

- Mi test `test_verif_0011_53_tick_with_taken_id_still_expires_the_deadline` está parametrizado con y sin el ID del tic ocupado. En los dos casos da `[True, False, False]`, `next_deadline() is None` tras el primer tic y la puerta `STUCK`.
- Sin ataque, el único tic lleva el ID base. Con ataque, lleva otro candidato y `reasons` contiene `derived_id_taken`.
- Así, `[True, True, True]` exigiría escribir tics sin plazo, lo que contradice §6.5 ("Si el próximo plazo ya venció…"). El defecto que el test describe (ningún plazo vence) está corregido.
- Recomiendo que ian declare inválida la aserción `wrote == [True, True, True]`. Solo él puede hacerlo.

**ADV-0011-58. El autor tiene razón: el test mide el calentamiento de cachés acotadas.**

- Con tracemalloc, desde los 2500 eventos reducidos la memoria queda plana: 152485 B a los 1000, 186464 a los 2500, 182881 a los 4000, 184925 a los 6000, 185064 a los 8000 y 184899 a los 10000. `len(steps) == 256` todo el tiempo.
- Entre 1000 y 2500 crecen sobre todo `json/decoder.py` (+9,6 KB), `jsonschema/_types.py` (+8,3 KB) y `sqlite_store.py` (+8,3 KB). Entre 4000 y 10000, `projection.py` crece +1,5 KB (30 objetos en 6000 eventos), así que no es lineal.
- Mi test `test_verif_0011_58_memory_is_flat_once_the_bounded_caches_are_warm` mide de 2500 a 5000 eventos, crece menos del 5 % y pasa.
- El test original mide el tramo 1000→2500 con un umbral relativo del 5 % sobre unos 150 KB, por eso falla.
- Recomiendo que ian decida si acepta la medición tras el calentamiento como criterio.

## Problemas nuevos

### V0011-01: al reiniciar, un derivado que quedó REFUSED choca con la secuencia propia del edge; con 64 choques no se escribe nunca y la salud queda FAULT

- Severidad: **Alta** (resultado incorrecto en un caso realista de la zona crítica: un derivado de auditoría perdido, INV-03 y §6.1)
- Enfoque: A/D
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/projection.py`, `__init__` (`self._sequence = 0`), `_resolve` (sube `_sequence` solo al reconocer un derivado del paso que se reduce) y `_store_derived` (`if queue: self._reasons.add("edge_sequence_exhausted")`: lo que queda en la cola se descarta y no pasa a `_unwritten`). El store usa una sola época por dispositivo (`DEVICE_EPOCH`), así que la secuencia del edge es única entre arranques.
- Reproducción: `test_v0011_01_restart_rewrites_a_refused_derived_without_colliding_with_its_own`. Con `--runxfail` falla en `AssertionError: 64 anomalías sequence_reused de los derivados del edge`.
  - El espacio general está lleno. Un pánico (CRITICAL) entra, pero su `security.state_changed` (PROTECTED) recibe REFUSED y queda en `unwritten`.
  - Siguen 69 pánicos más, cuyos `incident.updated` (CRITICAL) sí se escriben, con secuencias 1 a 70.
  - Reinicio con boot nuevo y espacio liberado. Al reducir el paso 1, `_sequence` vale 1, porque los derivados de los pasos siguientes todavía no se vieron. Cada intento choca con un derivado propio.
  - Sonda con 3 pánicos posteriores: 3 anomalías `sequence_reused` del edge y el derivado sí se escribe.
  - Sonda con 70: 64 anomalías, `state_changed escritos 0`, `reasons ('edge_sequence_exhausted',)`, `health FAULT`, `unwritten 0`.
  - Cada reinicio repite el ciclo y agrega 64 anomalías P0 del propio edge.
- Impacto:
  - Bajo presión de almacenamiento (backlog offline) más un corte de energía, el edge pierde para siempre un derivado de seguridad y queda en FAULT.
  - Ensucia el registro de integridad con anomalías falsas del propio edge y gasta el espacio de anomalías.
  - Con el código anterior (`next_sequence`) esto no pasaba.
- Corrección propuesta:
  - En el `catch_up` del arranque, juntar los derivados que faltan y escribirlos después de recorrer todo el journal, cuando `_sequence` ya es el máximo propio. O hacer una primera pasada que reconozca los derivados propios antes de escribir.
  - Que lo que queda en la cola por `edge_sequence_exhausted` pase a `_unwritten` y no se descarte.

### V0011-02: `LINK_REORDER_WINDOW` hace que un evento de enlace que llega más de 5 min tarde tape, sin plazo, una pérdida real posterior

- Severidad: Media. No viola INV-02, pero la dimensión de conectividad queda mal sin límite de tiempo. Antes de la corrección, ese evento se ignoraba.
- Enfoque: A/C
- Veredicto: CONFIRMADO
- Ubicación: `packages/domain/src/guardian_domain/reducer.py` `_connectivity` (`seen[link] - LINK_REORDER_WINDOW <= at < seen[link]`) y SPRINT-03-PLAN §6.3.
- Reproducción: `test_v0011_02_late_restored_older_than_the_window_does_not_hide_a_newer_loss`.
  - Llega `restored` en t=950, luego `cellular_lost` en t=1000, y después un `restored` tardío fechado en t=600, 400 s más viejo que la pérdida.
  - Una hora más tarde (reloj de reglas en t=4601) la conectividad sigue `ONLINE` con `lost_links == ()`. Con `--runxfail` falla en `assert 'cellular' in ()`.
  - Con un atraso de 200 s, dentro de la ventana, se ignora bien y queda `DEGRADED`.
- Impacto:
  - Un reintento tardío de una fuente oculta una pérdida de enlace real mientras no llegue otro evento de ese enlace, cosa que con el enlace caído puede no ocurrir.
  - El riesgo que registra PR-0011.md ("hasta 5 min de adelanto puede ocultar una pérdida real durante ese tiempo") no cubre este caso, que no tiene plazo.
- Corrección propuesta: ignorar un evento más viejo que `seen[link]` siempre que `seen[link]` sea creíble (`seen[link] <= state.clock + tolerancia`), y aplicarlo solo cuando `seen[link]` está adelantado al reloj de reglas. Así se cierra ADV-0011-06 sin abrir el atraso.

### V0011-03: el runner ignora el `False` de `tick()` (residual de ADV-0011-05)

- Severidad: Baja
- Enfoque: A
- Veredicto: PLAUSIBLE. Lo confirmé leyendo el código; no escribí test.
- Ubicación: `apps/edge/src/guardian_edge/runner.py` `tick_until`. Hace `live.tick(due)  # el plazo ya venció: siempre escribe` y luego `cast(GuardianEvent, live.last_tick)`.
- Impacto:
  - Si el store rechaza el tic (REFUSED, `derived_id_exhausted` o `edge_sequence_exhausted`), `last_tick` es el tic anterior y su `at_seconds` se sobrescribe con otro instante.
  - Si no hubo tic antes, es `None` y lanza `AttributeError`.
  - El bucle termina en `RuntimeError("... el reducer no quita sus plazos")`, que atribuye mal la causa.
  - ADV-0011-05 lo señalaba y la corrección no lo cubrió.
- Corrección propuesta: comprobar el retorno de `tick` y cortar con un error que diga que el store no aceptó el tic.

### V0011-04: el plan §6.5 nuevo afirma cosas que el código no cumple

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Las frases que no se cumplen:
  - "Cada derivado se busca por su `event_id` (`event`)": el código usa `event_json` (`_resolve`), sin revalidar el schema.
  - "Al reiniciar se escriben solo los que faltan, renumerados sin huecos": una secuencia ocupada se salta y deja huecos, y en V0011-01 hay choques.
  - "Sin otras fuentes coincide con `store.next_sequence(edge.device_id)`": en la sonda de V0011-01, sin otras fuentes, `_sequence` arranca en 1 mientras `next_sequence` vale 71.
- Corrección propuesta: alinear el texto al corregir V0011-01.

## Otras observaciones (Info, sin hallazgo)

- `IngestPipeline.offer` devuelve el mismo `False` para "cola llena, reintenta" y para "rechazado para siempre" (`rejected_foreign`). Una fuente no puede distinguirlos salvo por el contador.
- Ningún código de producción construye `IngestPipeline(edge=...)`: el único uso, `tools/perf/journal_load.py`, no lo pasa. La protección de la ingesta contra -51 y -59 hoy depende del cableado futuro. La robustez de la proyección sí está en el código.

## Lo que revisé sin encontrar problema

- Vivo = replay con lotes, cuarentena (`test_a_quarantined_row_still_places_the_mark`) y marcas sin lugar.
- El reinicio normal, sin REFUSED: las propiedades del especificador con operaciones `restart` y el L4 pasan.
- La búsqueda binaria del tope de mantenimiento: es monótona y la propiedad con oráculo propio pasa.
- La caché de marcas: las anomalías nunca se borran (grep), y `reduce_after` solo pasa de `NULL` a un valor.
- El tic con ID ocupado, la detección de tics propios al reiniciar (`_note_own_tick`) y el decorado de `derived_events` sin validar al renumerar, que tiene la comprobación de `MAX_SEQUENCE`.

## Lo que no pude revisar

- Mutación: no se corrió, por indicación.
- La carga completa de `tools/perf/projection_load.py` (live, restart y conflicts con sus cifras): solo corrí `tests/load/test_projection_load.py`, que pasa. No medí el arranque con journals de millones de filas; el autor ya lo registra como riesgo.
- La concurrencia real entre la ingesta en otro hilo y la proyección: ese cableado todavía no existe.
- La migración desde bases escritas con la versión anterior de la proyección. Si un derivado viejo difiere del que da el reducer corregido (por ejemplo, el `incident_id` de -57), el reinicio lo trataría como ID ocupado y escribiría otro. Hoy no hay datos de producción, así que no lo probé.
