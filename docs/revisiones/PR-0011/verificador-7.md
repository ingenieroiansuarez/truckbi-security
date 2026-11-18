# Verificación de PR-0011 (Sprint 3, PR B): verificador 7

- **Worktree:** `/tmp/claude-0/verif-0011g`, rama `verif/0011g`. No hice push.
- **Commit revisado:** `e15511d`. No toqué código de producción ni tests existentes.
- **Mi commit:** `425e8ed` test(adversarial): verificador 7 de las correcciones del PR-0011. Solo agrega `tests/adversarial/test_verif7_0011.py`, de 405 líneas.
- **Entorno:** antes de cada `uv` corrí `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- **Interrupción:** el contenedor se reinició una vez a mitad del trabajo. Fue durante una medición de arranque con 5000 eventos, que terminó con exit 137. Antes de seguir revisé `git status` y `git log`: no había nada sin commitear ni nada commiteado mío. Retomé desde ahí. La medición la repetí con 1000 eventos.
- **Comparación con el código anterior:** extraje `3bc88be` y `06387f2` (`apps/edge/src` y `packages`) con `git archive` en `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v7/old_3bc88be` y `.../v7/old_06387f2`. Corrí mis tests con `PYTHONPATH` apuntando ahí y comprobé que carga ese `projection.py`.
- **Cómo inyecté los errores:**
  - kill -9 simulado con el `fault_hook` real del store en `after_commit`;
  - corrupción en disco simulada con `UPDATE inbox SET raw_sha256 = …`, con la conexión del propio store.

**Resumen:**
- V6-0011-01: **VERIFICADO**.
- V6-0011-02: **VERIFICADO**.
- V6-0011-03: **VERIFICADO**.
- Los tests no se debilitaron.
- Hay dos problemas nuevos, los dos CONFIRMADOS:
  - **V7-0011-01 (Baja):** es una regresión de `e15511d`. Ahora `_resolve` lee todos los candidatos presentes. Si una fila dañada del inbox ocupa un candidato posterior, la proyección no se puede construir y `catch_up` lanza.
  - **V7-0011-02 (Baja):** no es regresión de `e15511d` (ya ocurría con `06387f2`). Es el residual de V6-0011-01: un tic propio dañado se salta en silencio y deja una anomalía `sequence_reused` del edge contra sí mismo.

## Integridad de los tests

| Comando | Resultado |
|---|---|
| `diff docs/revisiones/PR-0011/test_verif6_0011.original.py.txt tests/adversarial/test_verif6_0011.py` | Solo faltan los cuatro bloques `@pytest.mark.xfail(...)`:<br>• V6-0011-01, líneas 349–356 del original;<br>• V6-0011-03, líneas 381–388;<br>• V6-0011-02 por rotación, líneas 438–446;<br>• V6-0011-02 por cuarentena, líneas 468–475.<br>No cambia ninguna otra línea. |
| `git show 3bc88be:tests/adversarial/test_verif6_0011.py \| diff - docs/revisiones/PR-0011/test_verif6_0011.original.py.txt` | Idénticos (rc=0): la copia original es fiel. |
| `git diff --stat 3bc88be..e15511d -- tests` | Cambian tres archivos:<br>• `test_verif6_0011.py`: −33, los cuatro marcadores.<br>• `tests/unit/adapters/test_sqlite_store_projection_api.py`: +21, dos tests nuevos (`present` e `inbox_of` con una fila dañada).<br>• `tests/unit/edge/test_projection_hardening.py`: +30, dos tests nuevos. |
| `git diff 3bc88be..e15511d -- tests/unit \| grep -c '^-[^-]'` | 0: no se borra ni se cambia ninguna línea de los tests unitarios. |
| `git diff 3bc88be..e15511d -- tests/spec tests/faults tests/load \| wc -l` | 0: sin cambios. |

**Observación (Info, no es un debilitamiento):** el test nuevo del autor `test_a_foreign_tick_taken_as_own_that_misses_the_deadline_still_gets_a_tick` fija `live._tick_unreduced = due` a mano. No ejercita el camino real de un tic ajeno en el inbox. Ese camino sí lo cubren `test_v6_0011_03_…` (ahora sin `xfail`) y mi `test_verif7_v6_03_late_forged_tick_then_one_edge_tick`.

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial tests/unit/edge tests/unit/adapters tests/spec/test_projection_spec.py tests/spec/test_projection_hardening_spec.py tests/faults/test_projection_kill9.py`, con mi archivo incluido | `832 passed, 15 xfailed in 642.18s (0:10:42)`, rc=0.<br>• Los 15 xfail son los 12 de antes (ADV-0005-51, ADV-0010-05, -06, -08, -11 y -56, V2-0010-02 y -03, ADV-0011-53 y -58, V2-0011-01 y -02) más mis 3.<br>• Los 4 tests de V6-0011-01 a -03 pasan sin `xfail`. |
| `uv run pytest -q --no-cov -p no:cacheprovider --runxfail tests/adversarial/test_verif6_0011.py` | `11 passed in 6.52s` |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif7_0011.py` | `6 passed, 3 xfailed in 1.21s` |
| `uv run pytest -q --no-cov -p no:cacheprovider --runxfail tests/adversarial/test_verif7_0011.py` | `3 failed, 6 passed`. Cada uno falla en la aserción del defecto:<br>• `Failed: la proyección no se pudo construir: JournalCorrupted(una fila no coincide con su huella)`<br>• `Failed: catch_up lanzó JournalCorrupted(una fila no coincide con su huella); reasons=('catch_up_failed',)`<br>• `AssertionError: anomalías del edge contra sí mismo: ['sequence_reused']; secuencia del tic=2` |
| El mismo `--runxfail` con el código de `3bc88be` | `5 failed, 4 passed`:<br>• **Los 2 tests de V7-0011-01 pasan** con el código viejo: es una regresión de `e15511d`.<br>• Fallan mis 4 tests de evidencia que distinguen `e15511d` de `3bc88be`: el tic propio dañado, `inbox_of` con una fila dañada, el reinicio con los candidatos 0 y 1 liberados (`assert 3 == 2`) y el tic ajeno tardío (`assert 1 == 2`).<br>• V7-0011-02 también falla, porque el constructor lanza (V6-0011-01). |
| El mismo `--runxfail` con el código de `06387f2` | `5 failed, 4 passed`. **V7-0011-02 falla con el mismo mensaje** (`['sequence_reused']`): ya existía antes de `bfb091c`. |
| `uv run ruff format tests/adversarial/test_verif7_0011.py` | `1 file left unchanged` |
| `uv run ruff check tests/adversarial/test_verif7_0011.py` | `All checks passed!`, tras corregir un RUF015 de mi propio archivo |
| `MYPYPATH=tests uv run mypy tests/adversarial/test_verif7_0011.py` | `Success: no issues found in 1 source file` |
| `EXPLAIN QUERY PLAN` de `_SQL_PRESENT_IDS`, con la sonda `scratchpad/v7/plan.py` (SQLite 3.45.1) | `SEARCH journal USING COVERING INDEX sqlite_autoindex_journal_1 (event_id=?)` y `SEARCH inbox USING COVERING INDEX sqlite_autoindex_inbox_1 (event_id=?)`, sobre `LIST SUBQUERY` de `json_each`: usa el índice, sin recorrer las tablas. |
| Sonda `scratchpad/v7/bench.py 1000`: reinicio sobre un journal con 445 derivados escritos, contando llamadas a `SqliteEventStore._rows` | • `e15511d`: `restart s 1.27`, `rows calls 897`.<br>• `3bc88be`: `restart s 1.241`, `rows calls 452`.<br>Ver la nota de costo en "Lo que revisé sin encontrar problema". |

No corrí mutación ni `tools/perf`, por indicación.

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| V6-0011-01 | VERIFICADO | • `test_v6_0011_01_…` (verificador 6) pasa sin `xfail`.<br>• `sqlite_store.py:1300-1311`: `inbox_of` captura `JournalCorrupted` por fila y sigue.<br>• `_move_inbox` (`:1595-1617`) usa el mismo `_decode`, así que lo que `inbox_of` salta, `process_inbox` lo aparta. También vale para una fila válida por huella e inválida por schema.<br>• Mi `test_verif7_v6_01_inbox_of_skips_only_the_damaged_row` comprueba que no corta en la primera fila dañada.<br>• Mi `test_verif7_v6_01_damaged_own_tick_is_not_written_twice` comprueba que **no se reabre la duplicación de V5-0011-02**: un solo `clock.tick` en el journal, 1 fila en cuarentena, el plazo cambia y vivo = replay.<br>• **Residuales:**<br>  – la anomalía propia, V7-0011-02;<br>  – la misma fila dañada alcanzada por `event_json` en `_resolve`, V7-0011-01. |
| V6-0011-02 | VERIFICADO | • Los dos tests del verificador 6 (rotación del recibo agregado y cuarentena) pasan sin `xfail`.<br>• En `projection.py:702-734`, `_resolve` calcula los 8 candidatos y pide `present(ids[1:])` en una lectura (`:714`). Lee `event_json` del candidato 0 y de cada candidato presente (`:717`). Devuelve `None` en el primero que es el mismo derivado; si no hay ninguno, el primer libre no agregado.<br>• Mi `test_verif7_v6_02_restart_does_not_rewrite_any_candidate`: el derivado está en el candidato 2, los ocupantes de 0 y 1 se borran, y una proyección nueva no escribe nada, con la misma `_sequence` y `reasons == ("derived_id_taken",)`.<br>• Mi `test_verif7_v6_02_forged_copy_from_another_device_is_not_taken`: una copia exacta del derivado con otro `device_id` en el candidato 3 no se toma por escrita. El derivado va al candidato 0 y `reasons == ()`. |
| V6-0011-03 | VERIFICADO | • `test_v6_0011_03_…` pasa sin `xfail`.<br>• En `projection.py:619-628`, si después de `process_inbox` y `catch_up` el plazo sigue siendo `due`, se sale de la rama y se escribe un tic por el bucle normal, acotado por `_SEQUENCE_ATTEMPTS`.<br>• Mi `test_verif7_v6_03_late_forged_tick_then_one_edge_tick` con el tic ajeno tardío:<br>  – el primer `tick()` escribe un solo tic propio, con secuencia `forged.sequence + 1`;<br>  – el plazo cambia;<br>  – un segundo `tick(due)` da `False` y siguen 2 tics, sin bucle ni tic doble;<br>  – vivo = replay.<br>• Mi `test_verif7_v6_03_legit_restart_branch_writes_one_tick` con el camino legítimo de V5-0011-02 y la rama nueva: `True` y después `False`, 1 solo tic y 0 anomalías. |

## Problemas nuevos

### V7-0011-01: una fila dañada del inbox en un candidato posterior de un derivado impide construir la proyección y hace lanzar `catch_up`

- **Severidad:** Baja.
  - El efecto es el mismo que el de V6-0011-01: el reducer del edge no arranca mientras la fila siga en el inbox, porque nada llama a `process_inbox` antes del constructor. En vivo da `catch_up_failed` (`FAULT`) y el derivado de un P0 se retrasa.
  - Hacen falta tres cosas juntas:
    - un ocupante cuyo `event_id` es el candidato k ≥ 1 de un derivado, cosa que requiere conocer la fórmula pública (ADV-0011-52);
    - que esa fila quede en el inbox al cortar;
    - que se dañe en disco.
- **Enfoque:** D (fallas de persistencia) y C.
- **Veredicto:** CONFIRMADO. Es una regresión de `e15511d`: los dos tests pasan con `3bc88be`.
- **Ubicación:**
  - `projection.py:714-717`: `_resolve` ahora llama a `event_json` en **cada** candidato presente, también después de haber encontrado el libre (el candidato 0).
  - `sqlite_store.py:1313-1327`: `event_json` lanza `JournalCorrupted("una fila no coincide con su huella")` ante una fila del inbox dañada.
  - Antes de `e15511d`, el recorrido terminaba en el primer candidato libre y no leía los siguientes.
  - La misma fila dañada en el candidato 0 ya lanzaba antes, y sigue lanzando. Esa variante no es nueva.
- **Reproducción:**
  - `test_v7_0011_01_damaged_squatter_on_a_later_candidate_stops_the_projection`:
    - el pánico está en el journal sin derivados (corte entre el commit y los derivados, L4);
    - un ocupante ajeno con el ID del candidato 1 de su `incident.created` queda en el inbox, dañado;
    - se reabre con otro `boot_id`;
    - con `--runxfail` falla en: `Failed: la proyección no se pudo construir: JournalCorrupted(una fila no coincide con su huella)`;
    - con `3bc88be` pasa: el derivado va al candidato 0 y la fila a cuarentena.
  - `test_v7_0011_01_live_catch_up_fails_on_a_damaged_later_candidate`, la variante en vivo:
    - falla en: `Failed: catch_up lanzó JournalCorrupted(una fila no coincide con su huella); reasons=('catch_up_failed',)`.
- **Impacto:**
  - En cada reinicio el constructor lanza, igual que V6-0011-01 antes de su corrección. El edge queda sin proyección y sin derivados de ningún P0.
  - En vivo, el `incident.created` de un pánico no sale hasta que la ingesta pasa el inbox.
- **Corrección propuesta:**
  - En `_resolve`, tratar un `JournalCorrupted` de `event_json` como "ocupado y no es este derivado": seguir con el siguiente candidato y dejar que `process_inbox` aparte la fila.
  - O que `present` y `event_json` no miren el inbox en los candidatos posteriores al libre.
  - O, como ya propusieron los verificadores 5 y 6, que el arranque llame a `process_inbox()` antes de construir la proyección.
  - Un test que lo cubra: una fila dañada en un candidato k ≥ 1, en el constructor y en vivo.

### V7-0011-02: un tic propio dañado en el inbox deja, tras el reinicio, una anomalía `sequence_reused` del edge contra sí mismo

- **Severidad:** Baja.
  - El tic no se duplica: la fila dañada va a cuarentena y en el journal queda uno solo.
  - Pero queda una anomalía de reúso de secuencia atribuida al propio edge. Es la mitad de V5-0011-02 ("…con una anomalía `sequence_reused` del propio edge").
  - Esa anomalía es la señal que se usa para detectar clonación y aquí es falsa.
  - Hacen falta dos cosas: un kill -9 justo después del commit del tic y la corrupción de esa fila.
- **Enfoque:** D y F.
- **Veredicto:** CONFIRMADO.
  - No es una regresión de `e15511d`: con `06387f2` falla con el mismo mensaje, y con `3bc88be` el constructor lanzaba (V6-0011-01).
  - Es el comportamiento que deja la corrección elegida para V6-0011-01.
- **Ubicación:**
  - `sqlite_store.py:1305-1311`: `inbox_of` salta la fila sin informar su secuencia.
  - `projection.py:459-461`: entonces `_sequence` no pasa por ella.
  - En `tick()` (`projection.py:629-` y el bucle), el primer intento usa esa secuencia, recibe `CONFLICT` contra la fila dañada que sigue en el inbox y el store registra `sequence_reused` (`sqlite_store.py:1112-1121`).
  - Después, `process_inbox` la aparta y el segundo intento entra.
- **Reproducción:** `test_v7_0011_02_damaged_own_tick_leaves_a_self_anomaly`.
  - `tick(due)` muere en `after_commit`.
  - Se reabre y se daña la huella del tic del inbox.
  - Se reabre con un tercer `boot_id`, se construye la proyección y se llama a `tick(due)`.
  - Con `--runxfail` falla en: `AssertionError: anomalías del edge contra sí mismo: ['sequence_reused']; secuencia del tic=2`.
- **Impacto:** una anomalía falsa del edge hacia la nube y el operador, y un hueco de secuencia. No hay tic duplicado y el estado no cambia: vivo = replay en el test de evidencia.
- **Corrección propuesta:**
  - Que `inbox_of` devuelva también la secuencia de las filas dañadas del `device_id` (la columna `sequence` del inbox está fuera del JSON), para que el constructor la ocupe.
  - O llamar a `process_inbox()` antes de la proyección al arrancar. Esto cierra también V7-0011-01.

## Lo que revisé sin encontrar problema

- **¿`_resolve` puede tomar por escrito un derivado que no es el mismo?**
  - Solo si la fila coincide en `device_id`, `source`, `event_type`, `causation_id`, `correlation_id`, `payload` e instante (`_same_derived`, `projection.py:388-397`).
  - Con otro `device_id` no se toma: lo prueba mi `test_verif7_v6_02_forged_copy_…`.
  - Con el `device_id` del edge, una copia falsificada en cualquiera de los 8 candidatos suprime el derivado. Antes bastaba ponerla en el candidato 0, así que no es una capacidad nueva: es el riesgo ya registrado de quien declara el `device_id` del edge, que la ingesta del edge rechaza (ADV-0011-51).
- **¿Cuándo elige el candidato libre?**
  - Elige el primero que no está ni en el journal ni en el inbox (`present` y `event_json` usan las mismas dos tablas) y que no está agregado.
  - `is_aggregated` se consulta solo hasta encontrar el primero libre (`free is None`, `:720`).
  - Un candidato posterior con el mismo derivado gana sobre el libre anterior, que es lo pedido.
- **Costo por derivado:**
  - **En vivo**, un derivado nuevo hace `present` (1 lectura, con índice), `event_json(0)` e `is_aggregated(0)`: 3 lecturas, antes 2.
  - **Al reiniciar**, un derivado ya escrito en el candidato 0 hace `present` y `event_json(0)`: 2 lecturas, antes 1. Lo medí: 897 llamadas a `_rows` frente a 452, con 445 derivados.
  - El tiempo medido apenas cambia: 1.27 s frente a 1.241 s, porque domina la reducción.
  - No lo reporto como defecto. Mejora posible: leer primero el candidato 0 y llamar a `present` solo si no es el mismo derivado.
  - `json_each` usa los índices `UNIQUE` de `event_id` (plan de consulta arriba).
- **¿`inbox_of`, al saltar filas dañadas, oculta un tic propio y reabre V5-0011-02?**
  - El tic no se duplica: la fila dañada nunca llega al journal, porque `_move_inbox` usa el mismo `_decode`.
  - Queda la anomalía propia (V7-0011-02).
  - Un tic propio sano junto a una fila dañada sigue reconociéndose: el salto es por fila.
- **¿La rama nueva de `tick()` puede escribir dos tics por un plazo o entrar en un bucle?**
  - Solo escribe si después del `catch_up` el plazo sigue siendo `due`. Con el tic propio legítimo el plazo cambia ("un tick en el plazo produce una decisión", spec), así que devuelve `True` sin escribir. Lo comprueban mi test del camino legítimo y los de los verificadores 5 y 6.
  - `_tick_unreduced` se pone en `None` antes de salir de la rama, así que una segunda llamada no vuelve a entrar.
  - El bucle de escritura está acotado por `_SEQUENCE_ATTEMPTS`.
  - Con el tic ajeno tardío hay exactamente un tic propio, y el siguiente `tick(due)` da `False`.
- **Rama nueva con un `catch_up` que lanza:** la excepción sale antes del `if`. `_tick_unreduced` queda fijado y el reintento vuelve a la rama, igual que en V4-0011-01.

## Lo que no pude revisar

- Mutación y `tools/perf`, por indicación. Solo medí con una sonda propia de 1000 eventos fuera del repo. La de 5000 se cortó con el reinicio del contenedor y no la repetí.
- Errores reales del motor SQLite y del disco: simulé la corrupción con `UPDATE` sobre la conexión del store.
- Una fila válida con un contrato viejo e inválida con el nuevo: por el código cae en el mismo camino que la fila dañada (`_decode`), pero no lo probé.
- El bucle de producción del edge, que todavía no existe. De él depende si el arranque llama a `process_inbox` antes de la proyección, lo que cerraría V7-0011-01 y V7-0011-02.

Archivos:
- `/tmp/claude-0/verif-0011g/tests/adversarial/test_verif7_0011.py`, commit `425e8ed` en la rama `verif/0011g`, sin push.
- Sondas fuera del repo:
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v7/bench.py`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v7/plan.py`
- Salida de la corrida completa: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v7/full.txt`
- Código extraído:
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v7/old_3bc88be`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v7/old_06387f2`
