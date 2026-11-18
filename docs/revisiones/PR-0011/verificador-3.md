# Verificación de PR-0011 (Sprint 3, PR B): verificador 3

- Worktree: `/tmp/claude-0/verif-0011c`, rama `verif/0011c`, sin push. Revisé el commit `12fe313`. No toqué código de producción ni tests existentes.
- Mi commit: `132f725` test(adversarial): verificador 3 de las correcciones del PR-0011. Solo agrega `tests/adversarial/test_verif3_0011.py`.
- Antes de cada `uv` corrí `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- Para comparar con el código anterior extraje `a6400bf` con `git archive` (`apps/edge/src` y `packages`) a `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/old_a6400bf`. Corrí los mismos tests con `PYTHONPATH` apuntando ahí. No creé otro worktree.
- Los errores del store los simulé con dobles (`monkeypatch`):
  - `event_json` lanza `StoreError`.
  - `receive_many` devuelve `REFUSED` para los derivados del edge sin escribir nada.
  - `receive_many` lanza `SystemExit` para simular el `kill -9`.

**Resumen:**
- V2-0011-03: **NO VERIFICADO**. La reproducción del verificador 2 pasa y la vuelta atrás funciona dentro de `_reduce_new`. Pero el mismo defecto sigue por `_retry_unwritten`: un error a mitad de un `catch_up` pierde derivados sin dejar rastro (V3-0011-01). La vuelta atrás además introduce tres regresiones: V3-0011-02, -03 y -04.
- V2-0011-04: **VERIFICADO**, con un costo de arranque que se puede medir (ver abajo).
- V2-0011-05: **VERIFICADO**. Queda una frase inexacta nueva en el ADR (V3-0011-05, Info).
- V2-0011-01 y -02 siguen en `xfail(strict=True)` sin cambios.
- Los tests del adversario y del especificador no se debilitaron.
- Problemas nuevos: 5.

## Integridad de los tests

| Comando | Resultado |
|---|---|
| `diff docs/revisiones/PR-0011/test_verif2_0011.original.py.txt tests/adversarial/test_verif2_0011.py` | Solo faltan los dos bloques `@pytest.mark.xfail(...)`: el de V2-0011-03 (líneas 268–274 del original) y el de V2-0011-04 (342–347). No cambió ninguna aserción ni ninguna otra línea. |
| `git show a6400bf:tests/adversarial/test_verif2_0011.py \| diff - docs/revisiones/PR-0011/test_verif2_0011.original.py.txt` | Idénticos: la copia original es fiel. |
| `git diff --stat a6400bf..12fe313 -- tests/spec tests/adversarial` | `tests/adversarial/test_verif2_0011.py \| 13 -------------` (1 archivo, 13 líneas borradas): son solo esos dos marcadores. `tests/spec` no cambia. |
| `grep -n xfail tests/adversarial/test_verif2_0011.py` | V2-0011-01 (línea 221) y V2-0011-02 (línea 244) siguen con `xfail(strict=True)` y el mismo motivo. En la corrida completa aparecen como XFAIL. |
| `git diff --stat a6400bf..12fe313` | El código de producción solo cambia en `apps/edge/src/guardian_edge/projection.py`: el reducer y el store no cambian. Se agregan 3 tests unitarios en `tests/unit/edge/test_projection_hardening.py` y ninguno existente se toca. |

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial tests/unit/edge tests/spec/test_projection_spec.py tests/spec/test_projection_hardening_spec.py tests/faults/test_projection_kill9.py` (sobre 12fe313, sin mi archivo) | `466 passed, 12 xfailed in 486.80s`, salida 0. Los xfail del PR-0011 son ADV-0011-53, ADV-0011-58, V2-0011-01 y V2-0011-02. Los otros 8 son riesgos previos ya registrados (ADV-0005-51, ADV-0010-05/06/08/11/56, V2-0010-02/03). `test_v2_0011_03_…` y `test_v2_0011_04_…` pasan sin `xfail`. |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif3_0011.py` | `3 passed, 4 xfailed in 17.82s` |
| `uv run pytest -q --no-cov -p no:cacheprovider --runxfail tests/adversarial/test_verif3_0011.py` | `4 failed, 3 passed in 17.81s`. Cada test falla en la aserción del defecto (ver abajo). |
| Los tests V3-0011-01, -03 y -04 con `--runxfail` y el código de `a6400bf` (`PYTHONPATH=<old>/packages/{domain,adapters,contracts}/src:<old>/apps/edge/src`) | `1 failed, 2 passed`. Pasan -03 y -04, así que son regresiones de 12fe313. -01 falla igual, así que ya existía y la corrección no lo cubre. -02 no se puede correr sobre a6400bf: allí no existen `PENDING_LIMIT` ni las tandas. |
| `uv run ruff format` / `uv run ruff check` sobre mi archivo | `1 file left unchanged` / `All checks passed!` |
| `MYPYPATH=tests uv run mypy tests/adversarial/test_verif3_0011.py` | `Success: no issues found in 1 source file`. Sin `MYPYPATH` da los mismos errores de `_support` sin stubs que `test_verif2_0011.py`. |
| Sonda de tiempo de arranque (`scratchpad/probe_time.py`) con la máquina cargada por la corrida completa | Con 2000 entradas sin derivados: 16,06 s en 12fe313 contra 11,21 s en a6400bf (+43 %). Con 200: 2,0 s contra 1,59 s. Un arranque sin nada que falte cuesta lo mismo (3,97 s contra 4,0 s). |

No corrí mutación ni `tools/perf`.

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| V2-0011-03 | NO VERIFICADO | **Lo que sí funciona:**<br>• `test_v2_0011_03_…` pasa sin `xfail`.<br>• `projection.py:506-513` guarda `_committed`, la posición, las marcas y `_steps`, y los restaura en `except BaseException`.<br>• Mi `test_verif3_rollback_after_a_written_batch_writes_each_derived_once` pasa: con `PENDING_LIMIT=2`, un error después de una tanda ya escrita deja que el siguiente `catch_up` reconozca lo escrito sin repetirlo y escriba el resto. Las secuencias no se repiten, `_sequence == next_sequence`, no hay motivos ni anomalías y el estado es igual al replay.<br>• No restaurar `_sequence` es correcto: nunca se reusa una secuencia.<br>**Lo que falta:** `_retry_unwritten()` (`:506`) corre fuera del `try` y vacía `_unwritten` antes de resolver (`:704`). Un error ahí pierde los derivados pendientes en silencio (V3-0011-01), que es el mismo defecto del hallazgo original.<br>**Regresiones de la vuelta atrás:** V3-0011-02, -03 y -04. |
| V2-0011-04 | VERIFICADO | • `test_v2_0011_04_…` pasa sin `xfail`.<br>• En vivo, la tanda se escribe al llenarse (`:551-556`), y el test unitario del autor pasa.<br>• En el arranque, con `overflow` (`:552-561`), la primera pasada solo reconoce lo propio y la segunda escribe en tandas.<br>• Mi `test_verif3_restart_double_pass_matches_replay_and_is_idempotent` pasa. Usa 40 entradas con derivados escritos por un arranque anterior y 660 sin derivados. Comprueba:<br>  – `reduce` corre exactamente 2 × 700 veces;<br>  – no hay choques de ID ni de `(boot_id, sequence)`;<br>  – `_sequence == next_sequence`, `reasons == ()` y sin anomalías;<br>  – el estado es igual al replay y `steps` tiene 256 pasos;<br>  – un tercer arranque no escribe nada y da el mismo estado.<br>• Mi `test_verif3_crash_between_live_batches_restarts_without_duplicates` pasa: un `kill -9` simulado entre dos tandas en vivo deja, al reiniciar, cada derivado una vez y el estado del replay.<br>• **Costo:** la doble pasada reduce todo dos veces. En mi sonda el arranque con 2000 faltantes pasa de 11,2 s a 16,1 s (+43 %). §6.5 lo describe como diseño, así que no abro hallazgo. Sobre un millón de filas, el riesgo de arranque lento que ya está registrado aumenta. |
| V2-0011-05 | VERIFICADO | ADR-0017:27 ya no dice "escritos juntos por paso": describe las tandas, la vuelta atrás y la doble pasada. Queda la inexactitud de V3-0011-05. |
| V2-0011-01 / -02 | Sin cambios (para ian) | Siguen en `xfail(strict=True)`, con el mismo texto que en el original. |

## Problemas nuevos

### V3-0011-01: un error del store en el reintento de `unwritten` pierde los derivados pendientes en silencio

- **Severidad:** Media. Tiene el mismo impacto que V2-0011-03: el `incident.created` de un pánico no llega al journal hasta un reinicio, y nada lo informa.
- **Enfoque:** D (fallas de persistencia)
- **Veredicto:** CONFIRMADO, con inyección de fallo.
- **Ubicación:**
  - `apps/edge/src/guardian_edge/projection.py:506`: `self._retry_unwritten()` está antes del `try`.
  - `:704`: `pending, self._unwritten = self._unwritten, []` vacía la lista antes de `_resolve` (`event_json`) y de `_store_derived`.
- **Reproducción:** `test_v3_0011_01_error_while_retrying_unwritten_loses_them`.
  - Un pánico. Sus 2 derivados reciben `REFUSED`, así que `unwritten == 2`.
  - En el `catch_up` siguiente, la primera `event_json` del reintento lanza `StoreError`.
  - Después, con el store sano, dos `catch_up` más.
  - Con `--runxfail` falla en `AssertionError: el incident.created no está en el journal ni pendiente (unwritten=0, reasons=())`.
  - Falla igual con a6400bf. El defecto ya existía, pero la corrección de V2-0011-03 ("catch_up atómico ante errores") no lo cubre.
- **Impacto:**
  - El estado vivo está en `INCIDENT`, pero el journal no tiene `incident.created` ni `security.state_changed`.
  - `unwritten` vuelve a 0 y la proyección no agrega ningún motivo.
  - El cursor ya pasó ese paso, así que ningún `catch_up` lo recupera.
  - Coincide con el caso en que más falla el store: sin espacio y con errores de E/S.
- **Corrección propuesta:** meter el reintento dentro del `try`. Restaurar `_unwritten` (la lista original más lo que el reintento no escribió) en el `except`, o vaciar la lista solo después de escribir.

### V3-0011-02: una tanda `REFUSED` seguida de un error duplica `unwritten`; al liberarse espacio, el edge genera sus propias anomalías `event_id_reused`, quema 64 secuencias y queda en `FAULT`

- **Severidad:** Media.
  - `edge_sequence_exhausted` queda fijo en `FAULT`.
  - La tabla de anomalías se llena con anomalías del propio edge. `event_id_reused` tiene alcance `*` y un tope común (`ANOMALY_FULL_LIMIT`), así que estas ocupan lugar que quedaría para un ataque real.
  - Aparecen huecos de 64 secuencias por cada derivado duplicado.
- **Enfoque:** D / C
- **Veredicto:** CONFIRMADO, con dobles (`REFUSED` sin escribir y `StoreError`).
- **Ubicación:**
  - `projection.py:510-513`: la vuelta atrás no restaura `_unwritten`.
  - `:690`: `_store_derived` agrega a `_unwritten` en la tanda escrita a mitad del recorrido.
  - `:705-711`: `_retry_unwritten` resuelve todos los pendientes antes de escribir, así que las dos copias pasan como libres.
  - `:695`: un `CONFLICT` se trata como secuencia ocupada y se reintenta 64 veces.
- **Reproducción:** `test_v3_0011_02_refused_batch_then_error_duplicates_unwritten`.
  - `PENDING_LIMIT=2`. El store rechaza los derivados del edge.
  - Lote: pánico + puerta. La tanda del pánico va a `_unwritten` y la lectura siguiente, la de la puerta, falla, así que el `catch_up` vuelve atrás.
  - Un `catch_up` sin espacio vuelve a reducir el tramo y a armar los mismos derivados.
  - Un `catch_up` con espacio.
  - Con `--runxfail` falla en `AssertionError: 5 pendientes con 3 event_id distintos; anomalías propias=128, reasons=('edge_sequence_exhausted',)`.
  - Con a6400bf no se puede dar: allí no hay vuelta atrás ni tandas a mitad del recorrido.
- **Impacto:**
  - La primera copia se escribe.
  - La segunda tiene el mismo `event_id` y otra secuencia. El store la recibe como `event_id_reused` (`CONFLICT`), la proyección la cree una secuencia ocupada y la reintenta 64 veces. Resultado: 64 anomalías por derivado y `FAULT` permanente.
- **Corrección propuesta:**
  - Restaurar `_unwritten` en la vuelta atrás (ver V3-0011-01).
  - Deduplicar por `event_id` al agregar a `_unwritten`.
  - En `_store_derived`, tratar el `CONFLICT` por `event_id_reused` de un derivado propio (`_same_derived`) como ya escrito.

### V3-0011-03: un error que se repite en un paso deja la proyección clavada antes de él, con `health` en `HEALTHY`

- **Severidad:** Media. Mientras dure, ningún paso posterior se reduce en vivo: un pánico posterior no lleva el estado vivo a `INCIDENT`, ni sus derivados llegan al journal, y la salud no informa nada.
- **Enfoque:** D / A
- **Veredicto:** el mecanismo está CONFIRMADO con un doble. Que en la práctica se dé un error que se repita es PLAUSIBLE. Algunos casos:
  - una fila con huella mala que lee `event_json` (`JournalCorrupted`, `sqlite_store.py:1304-1305`) dentro de un tramo que se vuelve a reducir;
  - una excepción determinista del reducer o de `_derived_envelopes`;
  - un E/S que persiste.
- **Ubicación:** `projection.py:510-513`. Toda excepción devuelve el cursor al inicio del tramo. Ningún motivo de salud registra que el `catch_up` falló. `health` (`:487-491`) solo mira el estado, el store y `_reasons`.
- **Reproducción:** `test_v3_0011_03_repeating_error_freezes_projection_while_healthy`.
  - `event_json` falla siempre para los candidatos de ID de los derivados de una puerta. El resto del store responde.
  - Después llega un pánico y se hacen 3 `catch_up`.
  - Con `--runxfail` falla en `AssertionError: estado vivo NORMAL con un pánico en el journal y health HEALTHY (3 de 3 catch_up fallaron)`.
  - Con a6400bf pasa: el cursor avanzaba más allá de la puerta, así que el pánico se reducía.
- **Impacto:**
  - Antes, el error perdía los derivados de un tramo. Ahora congela la proyección por completo mientras se repita.
  - El futuro bucle de producción no existe todavía. Si traga la excepción, el operador ve `HEALTHY` y un estado viejo.
  - `next_deadline` también queda congelado.
- **Corrección propuesta:**
  - Registrar un motivo `FAULT` (por ejemplo `catch_up_failed`) en el `except` y borrarlo con el primer `catch_up` que termine bien.
  - Definir qué hace el bucle ante un error repetido. Una opción es reducir el paso sin escribir sus derivados, pasarlos a `_unwritten` y mantener el motivo `FAULT`.

### V3-0011-04: si el `catch_up` de `tick()` lanza, el reintento escribe otro `clock.tick` vacío por el mismo plazo

- **Severidad:** Baja. Cada reintento agrega al journal un tic P1 no compactable mientras el error siga. Contradice ADR-0017 decisión 2 ("el journal no crece con ticks vacíos"). Vivo = replay se mantiene.
- **Enfoque:** D / G
- **Veredicto:** CONFIRMADO, con inyección de fallo.
- **Ubicación:**
  - `projection.py:609-619`: el tic ya entró al journal y `_sequence` avanzó antes de `self.catch_up()`.
  - La vuelta atrás deja `_committed` sin el tic, así que `next_deadline()` sigue dando el mismo plazo vencido.
- **Reproducción:** `test_v3_0011_04_error_in_tick_catch_up_writes_another_tick`.
  - Un `tamper.detected` con su plazo.
  - `tick(due)`: la primera `event_json` del `catch_up` falla.
  - `tick(due + 1 s)` con el store sano.
  - Con `--runxfail` falla en `AssertionError: 2 clock.tick para el plazo 2026-01-01T00:10:00+00:00`.
  - Con a6400bf pasa.
- **Impacto:** el journal crece de forma lineal con los reintentos durante un error que persiste (ver V3-0011-03). Con el runner llamando a `tick` cada segundo, son miles de tics por hora.
- **Corrección propuesta:** antes de escribir otro, mirar si el último tic propio del journal (`_last_tick`) cubre el plazo y todavía no se redujo. En ese caso, solo hacer `catch_up`. Otra opción: comparar `due` con el `due_at` del último tic escrito.

### V3-0011-05: ADR-0017 decisión 3 dice "al final de cada `catch_up`", pero en vivo la tanda se escribe al llenarse

- **Severidad:** Baja (Info)
- **Enfoque:** H
- **Veredicto:** CONFIRMADO, por lectura.
- **Ubicación:** `docs/arquitectura/adr/0017-proyeccion-viva-del-reducer.md:27`: "escritos en tandas de hasta `PENDING_LIMIT` (256) al final de cada `catch_up`, cada tanda en una transacción."
  - Contradice a `projection.py:551-556`, que escribe la tanda en cuanto `len(pending) >= PENDING_LIMIT`, en medio del recorrido.
  - Contradice al plan §6.5: "se escriben en tandas de hasta `PENDING_LIMIT` (256) en cada `catch_up`".
  - El ADR también afirma que "el estado y el cursor vuelven atrás" sin la salvedad de `_unwritten` (V3-0011-01 y -02).
- **Corrección propuesta:** alinear la frase con §6.5 ("en cada `catch_up`, cada tanda al llenarse y la última al final") y mencionar qué no vuelve atrás.

## Lo que revisé sin encontrar problema

- **Choques de secuencia y de ID tras la vuelta atrás.** No restaurar `_sequence` es correcto. Los derivados de una tanda ya escrita se reconocen por su contenido (`_same_derived`): `occurred_at` es el reloj de reglas, que es determinista. El test de vuelta atrás da secuencias únicas, `_sequence == next_sequence` y ninguna anomalía.
- **`_reasons` arrastrados.** Los motivos que se agregan en `_resolve`, `_derived` y la primera pasada del arranque son deterministas: la segunda pasada los vuelve a agregar igual. El conjunto no se contamina en los casos que probé (`reasons == ()` en los tests de doble pasada y de vuelta atrás).
- **Doble pasada del arranque.** La primera recorre todo, porque el `continue` está después de `_derived` y de `_note_own_tick`. Por eso `_sequence` llega al máximo propio antes de escribir y V0011-01 no se reabre. El estado final es igual al replay, el segundo arranque es idempotente y la memoria del arranque queda acotada (pasa el test de V2-0011-04). Una excepción en la segunda pasada restaura `_initial` y el constructor lanza. `_restarting` queda en `False`, pero el objeto nunca se entrega.
- **Tandas en vivo y orden.** Los derivados de una tanda escrita a mitad del recorrido reciben posiciones mayores que `last`: `_bounded` no los lee en ese `catch_up` y el stream los salta. Un `process_inbox` a mitad del recorrido puede pasar filas ajenas al journal o fijar `reduce_after` de marcas que esperaban, siempre con valores ≥ `last`. Esas marcas quedan para el `catch_up` siguiente, en el mismo lugar que en el replay. Analicé el caso de una fila que va a cuarentena y fija `reduce_after = last`: la marca va antes de `last+1` en los dos casos.
- **`kill -9` entre tandas en vivo** (simulado con `SystemExit`): el reinicio escribe una vez lo que faltaba. El L4 real (`tests/faults/test_projection_kill9.py`) pasa dentro de la corrida de 466.
- **Excepción en el constructor:** se propaga y no deja ninguna proyección a medio construir.

## Lo que no pude revisar

- Mutación y `tools/perf` (por indicación). Medí el tiempo de arranque en una máquina cargada por la corrida completa: los números absolutos tienen ruido, pero la comparación entre versiones es en la misma condición.
- Errores reales del motor SQLite (`SQLITE_IOERR`, una fila con huella mala en disco): usé dobles. Que un error se repita en la práctica (V3-0011-03) es PLAUSIBLE, no lo demostré con el motor.
- El futuro bucle de producción del edge ante una excepción de `catch_up` o de `tick` (reintentar, reiniciar o seguir). No existe todavía, y de él depende cuánto duran V3-0011-03 y -04.
- La concurrencia real entre la ingesta y la proyección (el cableado no existe), más allá del análisis de las marcas.

Archivos:
- `/tmp/claude-0/verif-0011c/tests/adversarial/test_verif3_0011.py`, commit `132f725` en la rama `verif/0011c`, sin push.
- Sondas fuera del repo:
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/probe1.py`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/probe_time.py`
  - Salida de la corrida completa: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v3_base.txt`
