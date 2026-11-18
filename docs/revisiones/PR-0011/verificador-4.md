# Verificación de PR-0011 (Sprint 3, PR B): verificador 4

- Worktree: `/tmp/claude-0/verif-0011d`, rama `verif/0011d`, sin push. Revisé el commit `46e3ae2`. No toqué código de producción ni tests existentes.
- Mi commit: `3cc1fc8` test(adversarial): verificador 4 de las correcciones del PR-0011. Solo agrega `tests/adversarial/test_verif4_0011.py` (331 líneas).
- Antes de cada `uv` corrí `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- El contenedor se reinició a mitad del trabajo. En ese momento solo había leído y comparado archivos. El worktree seguía limpio en `46e3ae2` y retomé desde ahí. No se perdió nada que se hubiera escrito.
- Para comparar con el código anterior extraje `402c8bd` (`apps/edge/src` y `packages`) con `git archive` a `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v4/old_402c8bd`. Corrí mis tests con `PYTHONPATH` apuntando ahí y comprobé que carga ese `projection.py`.
- Los errores del store los simulé con dobles (`monkeypatch`):
  - `event_json` y `process_inbox` lanzan `StoreError`.
  - `receive_many` devuelve `REFUSED` para los lotes del edge sin escribir.

**Resumen:**
- V2-0011-03 y V3-0011-01, -02, -03 y -05: **VERIFICADOS**.
- V3-0011-04: **VERIFICADO** por el camino del hallazgo, que es una excepción dentro del `catch_up` de `tick()`. El mismo defecto sigue por un camino vecino: si lanza `process_inbox` (o `receive`) dentro de `tick()` (V4-0011-01, que ya existía en 402c8bd).
- Los tests no se debilitaron.
- Problemas nuevos: 3.
  - V4-0011-01 y -02 ya existían antes de 46e3ae2. Caen en la zona que se me pidió (el tic y el `CONFLICT` por un evento ajeno con el mismo `event_id`).
  - V4-0011-03 es una regresión de 46e3ae2.

## Integridad de los tests

| Comando | Resultado |
|---|---|
| `diff docs/revisiones/PR-0011/test_verif3_0011.original.py.txt tests/adversarial/test_verif3_0011.py` | Solo faltan los cuatro bloques `@pytest.mark.xfail(...)`, de V3-0011-01 (líneas 278–284 del original), -02 (313–320), -03 (352–358) y -04 (393–398). No cambia ninguna aserción ni ninguna otra línea. |
| `git show 402c8bd:tests/adversarial/test_verif3_0011.py \| diff - docs/revisiones/PR-0011/test_verif3_0011.original.py.txt` | Idénticos: la copia original es fiel. |
| `git diff --stat 402c8bd..46e3ae2 -- tests/spec tests/adversarial` | `tests/adversarial/test_verif3_0011.py \| 28 ----` (1 archivo, 28 líneas borradas). Son solo esos cuatro marcadores. `tests/spec` no cambia. |
| `grep -n xfail tests/adversarial/test_verif2_0011.py` | V2-0011-01 (línea 221) y -02 (244) siguen con `xfail(strict=True)`. En la corrida aparecen como XFAIL. |
| `git diff 402c8bd..46e3ae2 -- tests/unit` | Solo agrega 5 tests a `tests/unit/edge/test_projection_hardening.py`. No toca ninguno existente. |
| `git diff 402c8bd..46e3ae2 --stat` | En producción solo cambia `apps/edge/src/guardian_edge/projection.py` (+49/−?). El resto son documentos (ADR-0017, plan §6.5, PR-0011.md, verificador-3.md y la copia original). |

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial tests/unit/edge tests/spec/test_projection_spec.py tests/spec/test_projection_hardening_spec.py tests/faults/test_projection_kill9.py`, sobre 46e3ae2 sin mi archivo (la colección empezó antes de crearlo) | `478 passed, 12 xfailed in 519.00s`, salida 0.<br>• Los xfail del PR-0011 son ADV-0011-53, ADV-0011-58, V2-0011-01 y -02.<br>• Los otros 8 son riesgos previos ya registrados: ADV-0005-51, ADV-0010-05, -06, -08, -11 y -56, y V2-0010-02 y -03.<br>• Los 7 tests de `test_verif3_0011.py` pasan sin `xfail`.<br>• 478 = 466 de la corrida del verificador 3 + 7 de su archivo + 5 unitarios nuevos del autor. |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif3_0011.py tests/adversarial/test_verif2_0011.py` | `11 passed, 2 xfailed in 138.44s` |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif4_0011.py` | `2 passed, 3 xfailed in 7.34s` |
| `uv run pytest -q --no-cov -p no:cacheprovider --runxfail tests/adversarial/test_verif4_0011.py` | `3 failed, 2 passed in 7.09s`. Cada test falla en la aserción del defecto (ver abajo). |
| El mismo `--runxfail` con el código de 402c8bd (`PYTHONPATH=<old>/packages/{domain,adapters,contracts}/src:<old>/apps/edge/src`) | `4 failed, 1 passed`.<br>• Fallan mis dos tests de evidencia, que distinguen 46e3ae2 de 402c8bd; el primero da `('edge_sequence_exhausted',) == ()`.<br>• Fallan V4-0011-01 y -02, que ya existían.<br>• V4-0011-03 pasa, porque antes `_store_derived` hacía `append`: es una regresión de 46e3ae2. |
| `uv run ruff format` / `uv run ruff check` sobre mi archivo | `1 file left unchanged` / `All checks passed!` |
| `MYPYPATH=tests uv run mypy tests/adversarial/test_verif4_0011.py` | `Success: no issues found in 1 source file` |
| Sonda `scratchpad/v4/probe_pend.py`: `_store_derived` de N pendientes con el store que rechaza, más un `catch_up` que los reintenta | En 46e3ae2:<br>• N=2000: 1,72 s y 1,48 s<br>• N=4000: 4,67 s y 4,75 s<br>• N=8000: 12,07 s y 12,59 s<br>• N=16000: 35,84 s y 36,49 s<br>En 402c8bd: 1,54, 3,24, 6,62 y 12,84 s (lineal). La máquina estaba cargada por la corrida completa, así que los absolutos tienen ruido. Las dos versiones se midieron en la misma condición. |
| Sonda `scratchpad/v4/probe_stale.py` (`_tick_unreduced` viejo, ver "revisado sin problema") | Tras el tic fallido y un `catch_up` externo que sí termina, `_tick_unreduced` queda en 00:10. Los plazos nuevos dan 00:20 o ninguno: nunca 00:10. |

No corrí mutación ni `tools/perf`, por indicación.

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| V2-0011-03 | VERIFICADO | • `test_v2_0011_03_…` pasa sin `xfail`.<br>• El reintento de pendientes ya está dentro del `try` (`projection.py:514-516`) y la vuelta atrás restaura `_unwritten` (`:520`).<br>• `test_verif3_rollback_after_a_written_batch_…` y `test_verif3_crash_between_live_batches_…` pasan.<br>• Mi `test_verif4_error_after_retry_wrote_restores_without_duplicates` cubre el caso que faltaba: el reintento escribe los 2 pendientes y después `_reduce_new` lanza. Tras el error:<br>  – `unwritten == 2` con derivados que ya están escritos;<br>  – `reasons` es `{"catch_up_failed"}` y la salud `FAULT`.<br>  Tras el siguiente `catch_up` con el store sano:<br>  – cada `(event_type, causation_id)` aparece una vez y las secuencias no se repiten;<br>  – `_sequence` avanza solo por el derivado nuevo;<br>  – no hay anomalías, `reasons == ()` y el estado es igual al replay.<br>• Con 402c8bd ese test falla. |
| V3-0011-01 | VERIFICADO | • `test_v3_0011_01_…` pasa sin `xfail`.<br>• `self._retry_unwritten()` está en `:515`, dentro del `try`.<br>• Si algo lanza, el `except` (`:518-522`) restaura la copia de `_unwritten` tomada en `:513`.<br>• Pasa el unitario del autor `test_a_failed_retry_keeps_the_unwritten`. |
| V3-0011-02 | VERIFICADO | • `test_v3_0011_02_…` pasa sin `xfail`.<br>• Hay tres defensas: la restauración de `_unwritten`; `_pend` (`:720-723`), que deduplica por `event_id`; y `_written` (`:725-730`), que toma por escrito un `CONFLICT` cuyo `event_id` ya es ese mismo derivado.<br>• Mi `test_verif4_retry_of_an_already_written_pending_is_silent` pasa. Un pendiente ya escrito se descarta sin gastar secuencias, y el mismo derivado dos veces en una tanda no da motivos ni pendientes y gasta como mucho 2 secuencias.<br>• Ver V4-0011-03 por el costo de `_pend` y V4-0011-02 por el caso del ID ajeno, que la corrección no cubre. |
| V3-0011-03 | VERIFICADO (lo que se corrigió) | • `test_v3_0011_03_…` pasa: tras los `catch_up` fallidos, `health` no es `HEALTHY`.<br>• `catch_up_failed` es `FAULT` (`:419`): se agrega en el `except` (`:521`) y se borra con el primer `catch_up` que termina bien (`:523`).<br>• Pasa el unitario `test_a_failed_catch_up_is_a_fault_until_one_succeeds`.<br>• **Sigue igual**, como dice el autor: la proyección queda congelada mientras el error se repita. Qué hace el bucle de producción queda para cuando exista. Lo dejo como riesgo, no como hallazgo nuevo. |
| V3-0011-04 | VERIFICADO por el camino del hallazgo, con residual | • `test_v3_0011_04_…` pasa: si el `catch_up` de `tick()` lanza, el siguiente `tick` solo reduce (`:597-602`, `_tick_unreduced`).<br>• Pasa el unitario `test_a_tick_whose_catch_up_failed_is_not_written_again`.<br>• **Residual:** si lo que lanza es `process_inbox()` (`:628`), justo después de que el store aceptó el tic, `_tick_unreduced` no se fijó y `_sequence` no avanzó. Se escribe un segundo tic (V4-0011-01). |
| V3-0011-05 | VERIFICADO | ADR-0017:27 ya describe las tandas "al llenarse" y lo que vuelve atrás y lo que no, en línea con el plan §6.5. |
| V2-0011-01 / -02 | Sin cambios (para ian) | Siguen en `xfail(strict=True)` con el texto original. |

## Problemas nuevos

### V4-0011-01: si `process_inbox` lanza en `tick()` después de que el store aceptó el tic, el `tick()` siguiente escribe otro tic por el mismo plazo, con una anomalía del propio edge

- **Severidad:** Baja. Es el residual de V3-0011-04 por otro camino.
  - Agrega un tic de más al journal y una anomalía `sequence_reused` propia por cada reintento que falle.
  - Deja `derived_id_taken` (`DEGRADED`) para siempre, aunque no hay ningún ataque.
  - Vivo = replay se mantiene.
- **Enfoque:** D (fallas de persistencia) / G
- **Veredicto:** CONFIRMADO, con inyección de fallo. Ya existía en 402c8bd (el test falla igual allí).
- **Ubicación:** `apps/edge/src/guardian_edge/projection.py:627-635`.
  - `receive(tick)` confirma el tic en el inbox.
  - `process_inbox()` lanza antes de `self._sequence = sequence + 1` y de `self._tick_unreduced = due`.
- **Reproducción:** `test_v4_0011_01_error_in_tick_process_inbox_writes_another_tick`.
  - Un `tamper.detected` con su plazo.
  - En `tick(due)`, la primera llamada a `process_inbox` lanza `StoreError`.
  - Después, `tick(due + 1 s)` con el store sano.
  - Con `--runxfail` falla en `AssertionError: 2 clock.tick para el plazo 2026-01-01T00:10:00+00:00; anomalías del edge=['sequence_reused'], reasons=('derived_id_taken',)`.
- **Impacto:**
  - El segundo `tick` usa la misma secuencia. `_free_tick_id` encuentra ocupado su propio ID, que está en el inbox, y elige otro candidato: `derived_id_taken`.
  - El store da `sequence_reused`, una anomalía del edge contra sí mismo, y escribe un tic más en la secuencia siguiente.
  - Mientras el error siga, se repite en cada reintento. Contradice ADR-0017 decisión 2 (el journal no crece con tics vacíos) y ensucia la tabla de anomalías.
- **Corrección propuesta:**
  - Fijar `_sequence = sequence + 1`, `_last_tick` y `_tick_unreduced = due` justo después del `receive` aceptado y antes de `process_inbox()`.
  - O meter `process_inbox` y `catch_up` en el mismo bloque que mantiene `_tick_unreduced`.
  - Además, reconocer en `_free_tick_id` un tic propio del mismo plazo que ya está en el inbox.

### V4-0011-02: un pendiente cuyo `event_id` ocupó entretanto un evento ajeno nunca se escribe: 64 secuencias quemadas y 64 anomalías del edge en cada `catch_up`, y `FAULT` permanente

- **Severidad:** Media.
  - El `incident.created` de un pánico no llega nunca al journal, aunque el store ya tenga espacio.
  - Cada `catch_up` quema 64 secuencias del edge y crea 64 anomalías `event_id_reused`. En mi reproducción, 2 `catch_up` dieron 130 secuencias y 128 anomalías.
  - Las anomalías tienen alcance `*`: un P0 como `incident.created` no lleva tope por cantidad, solo el del espacio, así que crecen hasta llenar el espacio general.
  - Con el runner llamando cada segundo, el edge agota `MAX_SEQUENCE` y el espacio de anomalías.
  - Ya existe un riesgo registrado parecido ("ocupar los 8 candidatos"), pero aquí basta con ocupar **un** ID y el daño no tiene tope.
- **Enfoque:** C (cruce de fuentes / IDs) / D
- **Veredicto:** CONFIRMADO, con un doble (`REFUSED` para el edge) y un evento ajeno real en el store. Ya existía en 402c8bd. La corrección `_written` de 46e3ae2 no lo cubre: el `CONFLICT` sí viene de un evento ajeno, así que `_written` devuelve `False` (correcto) y el bucle de 64 reintentos sigue.
- **Ubicación:**
  - `projection.py:732-743` (`_retry_unwritten`): `_resolve(e.model_dump(...))` encuentra el ID ocupado por otro evento y devuelve **otro candidato**. La comprensión solo lo usa como filtro (`is not None`) y reenvía `e` con su `event_id` original.
  - `:708-711`: cada `CONFLICT` (`event_id_reused`) que no es `_written` vuelve a la cola con una secuencia nueva, hasta `_SEQUENCE_ATTEMPTS`.
  - `:712-716`: al final vuelve a `_unwritten` con `edge_sequence_exhausted`, y el ciclo se repite en el `catch_up` siguiente.
- **Reproducción:** `test_v4_0011_02_pending_whose_id_a_foreign_event_took_is_never_written`.
  - Un pánico cuyos 2 derivados reciben `REFUSED`.
  - Otra fuente, `sim-other-01`, envía un `door.opened` con el `event_id` del `incident.created` pendiente (la fórmula del ID es pública, ADV-0011-52).
  - Se libera espacio y se hacen 2 `catch_up`.
  - Con `--runxfail` falla en `AssertionError: incident.created escrito=1, unwritten=1, secuencias quemadas=130, anomalías del edge=128, reasons=('derived_id_taken', 'edge_sequence_exhausted')`.
  - El "escrito=1" es otro `incident.created`. El pendiente sigue en `unwritten`.
- **Impacto:**
  - Con la ingesta, el evento ajeno entra: `IngestPipeline(edge=...)` solo rechaza el `device_id` del edge o de otro vehículo.
  - Una fuente comprometida del mismo vehículo, que espere a que el store rechace un derivado (store lleno, que es justo el caso de presión), deja ese derivado sin escribir y degrada al edge sin límite.
  - **Variante que no probé:** el mismo bucle se daría si el ID lo ocupa un evento `AGGREGATED`. `_SQL_SEEN_EVENT_ID` más `aggregated_receipt` lo ven, pero `event_json` no. `_resolve` lo daría por libre ya en el primer intento.
- **Corrección propuesta:**
  - En `_retry_unwritten`, reenviar el candidato que devolvió `_resolve` (`validate_event(resolved)`), no `e`.
  - En `_store_derived`, ante un `CONFLICT` por `event_id_reused` que no es `_written`, volver a resolver el ID (`_resolve`) en vez de gastar una secuencia nueva con el mismo ID.
  - Para la variante de agregados: que `_resolve` consulte también los recibos agregados (por ejemplo con `has_event` más `is_aggregated`, o una lectura del store que vea lo mismo que `_SQL_SEEN_EVENT_ID`).

### V4-0011-03: `_pend` es cuadrático en el número de pendientes

- **Severidad:** Baja (rendimiento). Con el store sin espacio para los derivados del edge, cada `catch_up` vuelve a pasar todos los pendientes por `_pend`.
  - Con 16 000 pendientes, un `catch_up` tarda 36,5 s contra 12,9 s en 402c8bd.
  - Mientras tanto la proyección no reduce nada nuevo: un pánico posterior tarda decenas de segundos en llegar al estado vivo.
  - `_unwritten` no tiene tope, igual que antes.
- **Enfoque:** F (carga y recursos)
- **Veredicto:** CONFIRMADO, por conteo determinista y por tiempos. Es una regresión de 46e3ae2: el test pasa con 402c8bd, que hacía `append`.
- **Ubicación:**
  - `projection.py:720-723`: `all(e.event_id != event.event_id for e in self._unwritten)` recorre la lista entera por cada derivado.
  - `:708` y `:716` lo llaman por cada derivado rechazado.
  - `_retry_unwritten` (`:735`) vacía `_unwritten` y vuelve a pasar todo por ahí.
- **Reproducción:** `test_v4_0011_03_pend_is_quadratic`. Cuenta las llamadas a `UUID.__eq__` durante `_store_derived` de 3000 pendientes rechazados.
  - Con `--runxfail` falla en `AssertionError: 4498500 comparaciones de UUID para 3000 pendientes`, que es N²/2.
  - Tiempos en `scratchpad/v4/probe_pend.py` (tabla de arriba): la curva de 46e3ae2 crece más rápido que lineal, la de 402c8bd es lineal.
- **Impacto:**
  - Hace falta un store lleno para los derivados del edge durante un tiempo, con muchos pasos que generan derivados. Por ejemplo, un arranque con un journal grande sin derivados y sin espacio, o una inundación de P0.
  - El costo lineal de base (unos 0,8 ms por pendiente en cada `catch_up`, por renumerar con `model_copy` y por `_resolve`) ya existía. Lo dejo como riesgo.
- **Corrección propuesta:**
  - Mantener un `set` de `event_id` pendientes junto a la lista (o un `dict` ordenado por `event_id`).
  - Acotar `_unwritten`: por ejemplo, reintentar solo hasta `PENDING_LIMIT` por `catch_up`, o no reintentar mientras el store siga sin espacio.

## Lo que revisé sin encontrar problema

- **La vuelta atrás con pendientes ya escritos.** Si el reintento escribe y después `_reduce_new` lanza, `_unwritten` vuelve con derivados que ya están en el journal. El reintento siguiente los descarta con `_resolve`, porque el candidato 0 es su propio `event_id` y `_same_derived` los reconoce. No hay duplicados, anomalías ni secuencias gastadas (test de evidencia 1). No restaurar `_sequence` sigue siendo correcto.
- **`_written`: ¿toma por escrito algo que no lo está?**
  - Solo da `True` si la fila con ese `event_id` coincide con el derivado en `device_id` (el del edge), `source`, `event_type`, `causation_id`, `correlation_id`, `payload` y `occurred_at`.
  - Un evento ajeno con el mismo ID y otro `device_id` da `False` (confirmado en V4-0011-02, donde el problema es lo contrario).
  - El único falso positivo posible es una copia exacta con el `device_id` del edge. Es el mismo riesgo ya registrado de `_resolve` (la fórmula del ID es pública y la ingesta rechaza el `device_id` del edge). `_written` no lo agrega.
  - Un `CONFLICT` por secuencia ocupada (`sequence_reused`) con un ID que no está escrito da `False`, así que se reintenta como antes.
  - `event_json` lee el journal y el inbox, y siempre se llama después de `process_inbox`.
  - Un `JournalCorrupted` de `event_json` se propaga, así que hay vuelta atrás y `catch_up_failed`.
- **`_tick_unreduced`: ¿se salta un tic necesario o deja de escribir uno nuevo?**
  - El valor solo se compara con `next_deadline()` del estado confirmado.
  - Si un `catch_up` externo reduce el tic, el plazo cambia, así que `_tick_unreduced` queda viejo pero no coincide. Mi sonda dio plazos nuevos de 00:20 o ninguno.
  - Con el reloj de reglas ya en el plazo o más allá, un plazo nuevo es estrictamente posterior, así que el valor viejo no hace saltar un tic.
  - Si el `catch_up` de la rama `_tick_unreduced == due` vuelve a lanzar, el valor se mantiene y no se escribe otro tic.
  - Si el tic quedara sin reducir por otra razón (por ejemplo, en cuarentena), el `catch_up` de esa rama termina bien, `_tick_unreduced` vuelve a `None` y el `tick` siguiente escribe uno nuevo. No se queda sin escribir para siempre: el costo es una llamada con `True` sin escribir.
  - El único caso abierto es el de V4-0011-01 (otra posición de la excepción).
- **`catch_up_failed`:**
  - Se agrega ante `BaseException`, incluidas `SystemExit` y `KeyboardInterrupt`.
  - Un `catch_up` que termina bien lo borra, también el anidado de `tick()`.
  - En el constructor, una excepción no entrega el objeto.
  - Los demás motivos siguen siendo deterministas y fijos, igual que antes.
- **Las tandas en vivo después de la vuelta atrás** (el test del verificador 3 y el kill -9 simulado y real): pasan.

## Lo que no pude revisar

- Mutación y `tools/perf`, por indicación.
- Mi archivo no entró en la corrida grande: la colección empezó antes de crearlo. Lo corrí aparte (`2 passed, 3 xfailed`). No volví a correr los 478 con él.
- La variante de V4-0011-02 con un ID ocupado por un evento `AGGREGATED`: la deduje del código (`_SQL_SEEN_EVENT_ID`, `aggregated_receipt` y `event_json`), pero no la reproduje.
- Errores reales del motor SQLite: usé dobles. Que `process_inbox` falle después de un `receive` confirmado es PLAUSIBLE en la práctica (el mismo tipo de E/S que en V3-0011-03 y -04). Lo demostré con un doble.
- El bucle de producción ante un error repetido de `catch_up` o `tick` todavía no existe. De él dependen cuánto dura la congelación de V3-0011-03 y cuántos tics extra deja V4-0011-01.

Archivos:
- `/tmp/claude-0/verif-0011d/tests/adversarial/test_verif4_0011.py`, commit `3cc1fc8` en la rama `verif/0011d`, sin push.
- Sondas fuera del repo:
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v4/probe_pend.py`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v4/probe_stale.py`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v4/probe_door.py`
- Salida de la corrida completa: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v4_base.txt`
