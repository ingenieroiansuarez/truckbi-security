# Verificación de PR-0011 (Sprint 3, PR B): verificador 5

- **Worktree:** `/tmp/claude-0/verif-0011e`, rama `verif/0011e`. No hice push.
- **Commit revisado:** `377a385`. No toqué código de producción ni tests existentes.
- **Mi commit:** `ba18a7d` test(adversarial): verificador 5 de las correcciones del PR-0011. Solo agrega `tests/adversarial/test_verif5_0011.py`, de 413 líneas.
- **Entorno:** antes de cada `uv` corrí `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- **Comparación con el código anterior:** extraje `f082d0b` (`apps/edge/src` y `packages`) con `git archive` a `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v5/old_f082d0b`. Corrí mis tests con `PYTHONPATH` apuntando ahí y comprobé que carga ese `projection.py`.
- **Cómo inyecté los errores del store:**
  - con dobles (`monkeypatch`): `process_inbox` y `last_position` lanzan `StoreError`, y `receive_many` devuelve `REFUSED` para los lotes del edge;
  - con el `fault_hook` real del store en `after_commit`, que es el kill -9 simulado.

**Resumen:**
- V4-0011-01, -02 y -03: **VERIFICADOS**, cada uno por el camino de su hallazgo.
- La variante de V4-0011-02 que el verificador 4 no reprodujo (un `event_id` ocupado por un evento `AGGREGATED`) **sigue abierta**: es **V5-0011-01**, y la confirmé.
- **V5-0011-02:** el residual de V4-0011-01 por el camino del reinicio también sigue abierto, y también lo confirmé.
- Ninguno de los dos es una regresión de `377a385`: los dos fallan igual con `f082d0b`.
- No encontré defectos nuevos introducidos por la corrección: el nuevo orden de `tick()`, `_again`, `_bases` y la propiedad `_unwritten` no mostraron problemas.
- Los tests no se debilitaron.

## Integridad de los tests

| Comando | Resultado |
|---|---|
| `diff docs/revisiones/PR-0011/test_verif4_0011.original.py.txt tests/adversarial/test_verif4_0011.py` | Solo faltan los tres bloques `@pytest.mark.xfail(...)`: V4-0011-01 (líneas 213–220 del original), -02 (254–261) y -03 (301–307). No cambia ninguna aserción ni ninguna otra línea. |
| `git show f082d0b:tests/adversarial/test_verif4_0011.py \| diff - docs/revisiones/PR-0011/test_verif4_0011.original.py.txt` | Idénticos (rc=0): la copia original es fiel. |
| `git diff --stat f082d0b..377a385 -- tests/spec tests/adversarial tests/unit tests/faults tests/load` | Cambian dos archivos:<br>• `tests/adversarial/test_verif4_0011.py`: 23 líneas borradas, que son los tres marcadores.<br>• `tests/unit/edge/test_projection_hardening.py`: 48 líneas agregadas, que son 2 tests nuevos del autor; no toca ninguno existente.<br>`tests/spec`, `tests/faults` y `tests/load` no cambian. |
| `grep -n xfail tests/adversarial/test_verif2_0011.py tests/adversarial/test_verif3_0011.py` | V2-0011-01 (línea 221) y -02 (244) siguen con `xfail(strict=True)`. `test_verif3_0011.py` no tiene ninguno, igual que en `f082d0b`. |
| `git diff --stat f082d0b..377a385` | En producción solo cambia `apps/edge/src/guardian_edge/projection.py` (+76/−? en total). El resto son documentos: `PR-0011.md`, `verificador-4.md` y la copia original. |

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial tests/unit/edge tests/spec/test_projection_spec.py tests/spec/test_projection_hardening_spec.py tests/faults/test_projection_kill9.py`, con mi archivo incluido | `491 passed, 14 xfailed in 520.45s (0:08:40)`, salida 0.<br>• Los 14 xfail son los 12 de antes (ADV-0005-51, ADV-0010-05, -06, -08, -11 y -56, V2-0010-02 y -03, ADV-0011-53 y -58, V2-0011-01 y -02) más mis dos nuevos: V5-0011-01 y -02.<br>• Los 5 tests de `test_verif4_0011.py` pasan sin `xfail`. |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif4_0011.py` | `5 passed in 5.40s` |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif5_0011.py` | `6 passed, 2 xfailed in 9.62s` |
| `uv run pytest -q --no-cov -p no:cacheprovider --runxfail tests/adversarial/test_verif5_0011.py` | `2 failed, 6 passed in 8.80s`. Cada test falla en la aserción del defecto (ver abajo). |
| El mismo `--runxfail` con el código de `f082d0b` (`PYTHONPATH=<old>/packages/{domain,adapters,contracts}/src:<old>/apps/edge/src`) | `7 failed, 1 passed`:<br>• Fallan las 5 pruebas de evidencia de V4-01/-02/-03, así que distinguen `377a385` de `f082d0b`. Ejemplos: `assert 1 == (1 + 1)` en `_sequence` tras el `process_inbox` fallido; `assert [] == [UUID('5d3503…')]` en el candidato 1 de V4-02; `9000000 <= 12000` en las comparaciones de `_pend`. Dos fallan solo porque `_bases` y `_pending_ids` no existían.<br>• V5-0011-01 y -02 fallan con los mismos mensajes que en `377a385`: los dos defectos ya existían. |
| `uv run ruff format tests/adversarial/test_verif5_0011.py` | `1 file left unchanged`, tras un primer formateo |
| `uv run ruff check tests/adversarial/test_verif5_0011.py` | `All checks passed!` |
| `MYPYPATH=tests uv run mypy tests/adversarial/test_verif5_0011.py` | `Success: no issues found in 1 source file` |
| Sonda `scratchpad/v5/probe_bases.py` (sobre `_bases`; corrida temporal dentro de `tests/adversarial` y luego sacada del repo) | • 200 pánicos con el candidato 0 de su `incident.created` ocupado por un evento ajeno: `_bases` = 0, `unwritten` = 0, 0 anomalías del edge.<br>• Un pendiente en el candidato 1 cuyos candidatos 1 a 7 se ocupan después: `_bases` queda con 1 entrada, `unwritten` = 0 y `reasons` = `('derived_id_exhausted', 'derived_id_taken')`. |

No corrí mutación ni `tools/perf`, por indicación.

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| V4-0011-01 | VERIFICADO por el camino del hallazgo (`process_inbox` lanza en `tick()` con el proceso vivo) | • `test_v4_0011_01_…` pasa sin `xfail`.<br>• En `projection.py:642-648`, apenas el store acepta el tic se fijan `_sequence = sequence + 1`, `_last_tick` y `_tick_unreduced = due`, antes de `process_inbox()` (`:649`).<br>• La rama `_tick_unreduced == due` (`:611-617`) ahora llama a `process_inbox()` antes del `catch_up`.<br>• Mi `test_verif5_v4_01_tick_with_failed_inbox_step_then_external_catch_up` agrega un `catch_up` externo entre el fallo y el reintento. Ese `catch_up` no pasa el tic al journal: el plazo sigue igual. Tras el reintento:<br>  – `tick()` devuelve `True`;<br>  – hay 1 solo `clock.tick` y 0 anomalías del edge;<br>  – `reasons == ()`, `_tick_unreduced` es `None` y el plazo cambió;<br>  – vivo = replay.<br>• Con un CONFLICT no se fija `_tick_unreduced` (`:646`), así que el reintento usa la secuencia siguiente, que es lo correcto.<br>• **Residual:** con un kill -9 después del commit del tic, el defecto sigue por el reinicio (V5-0011-02). |
| V4-0011-02 | VERIFICADO cuando el ocupante está en el journal o en el inbox. **NO VERIFICADO** en la variante `AGGREGATED` (V5-0011-01). | • `test_v4_0011_02_…` pasa.<br>• `_retry_unwritten` (`:760-767`) reenvía el candidato que da `_again`, no `e`.<br>• Ante un `CONFLICT`, `_store_derived` (`:733-736`) vuelve a resolver el ID con `_again` → `_resolve`, partiendo de la base (`_bases`, `:695`).<br>• Mi `test_verif5_v4_02_foreign_squatter_in_journal_is_skipped` usa un ocupante de otro vehículo, para que no se reduzca. Comprueba:<br>  – el `incident.created` del pánico se escribe una sola vez, con el candidato 1;<br>  – `unwritten == 0` y se gastan exactamente 2 secuencias;<br>  – 0 anomalías del edge, `reasons == ("derived_id_taken",)` y `_bases == {}`;<br>  – vivo = replay.<br>• Con el ID ocupado por un evento `AGGREGATED`, el bucle de 64 reintentos sigue (V5-0011-01). |
| V4-0011-03 | VERIFICADO | • `test_v4_0011_03_…` pasa.<br>• `_pend` (`:745-749`) usa `_pending_ids`.<br>• Mi `test_verif5_pend_is_linear` llama dos veces a `_store_derived` con 3000 pendientes rechazados: hay como mucho `4·N` comparaciones de UUID (en `f082d0b` fueron 9 000 000).<br>• Mi `test_verif5_pending_and_ids_stay_in_sync` comprueba que la lista y el conjunto coinciden en tres momentos: tras los rechazos, tras una vuelta atrás (lanza `last_position`) y tras el reintento que escribe (`_pending_ids == set()`, `reasons == ()`). |

## Problemas nuevos

### V5-0011-01: un derivado cuyo `event_id` ocupa un evento `AGGREGATED` nunca se escribe: 64 secuencias y 64 anomalías del edge por cada `catch_up`, y `FAULT`

- **Severidad:** Media, la misma que V4-0011-02, del que es la variante abierta. Para ian: es más fácil de provocar que V4-0011-02 porque no hace falta que el store rechace nada.
- **Enfoque:** C (cruce de fuentes / IDs) y D.
- **Veredicto:** CONFIRMADO con el store real (`RetentionPolicy(flood_individual_limit=1)`), sin dobles. Ya existía en `f082d0b`. La corrección de `377a385` no lo cubre.
- **Ubicación:**
  - `projection.py:691-712` (`_resolve`) da un candidato por libre si `self._store.event_json(candidate_id)` devuelve `None`. `event_json` (`sqlite_store.py:1295`, `_SQL_EVENT_BY_ID` en `:221`) solo lee el journal y el inbox.
  - `_receive_one` (`sqlite_store.py:1071-1078`) sí consulta `_retention.aggregated_receipt` y responde `event_id_reused`, que es un `CONFLICT`.
  - `_again` (`projection.py:751-758`) vuelve a resolver y obtiene **el mismo** candidato 0. `_store_derived` (`:717-743`) lo reintenta hasta `_SEQUENCE_ATTEMPTS`, lo deja en `_unwritten` con `edge_sequence_exhausted`, y el ciclo se repite en cada `catch_up`.
- **Reproducción:** `test_v5_0011_01_derived_id_taken_by_an_aggregated_event_is_never_written`.
  - `sim-tamper-01` envía un `tamper.detected`, que se guarda.
  - Después envía un segundo `tamper.detected` del mismo sensor con el `event_id` del `incident.created` de un pánico futuro (`uuid5(NS_DERIVED, f"{pánico}:0")`; la fórmula es pública, ADV-0011-52). Ese evento queda `AGGREGATED` y `event_json` no lo ve.
  - Llega el pánico y se hacen 2 `catch_up`.
  - Con `--runxfail` falla en: `AssertionError: incident.created escrito=0, unwritten=1, secuencias quemadas=129, anomalías del edge=128, reasons=('edge_sequence_exhausted',)`.
- **Impacto:**
  - El `incident.created` de un pánico no llega nunca al journal. El estado vivo sí abre el incidente.
  - Cada `catch_up` quema 64 secuencias del edge y crea 64 anomalías `event_id_reused`, con alcance `*`.
  - La salud queda en `FAULT` por `edge_sequence_exhausted`. En cambio no aparece `derived_id_taken`, así que nada señala que hay un ID ocupado.
  - Dura mientras el recibo siga entre los últimos `AGGREGATED_RECEIPTS` (4096).
  - Basta una fuente del mismo vehículo que inunde `tamper.detected`, con más de 20 por ventana con la política por defecto. `IngestPipeline(edge=...)` no la rechaza.
  - Los tics no tienen este problema sin tope: `_free_tick_id` (`has_event`) tampoco ve los agregados, pero ante un `CONFLICT` el tic pasa a la secuencia siguiente, que tiene otra base de ID. Cuesta una secuencia y una anomalía.
- **Corrección propuesta:**
  - Que `_resolve` (y `_free_tick_id`) vean lo mismo que `_SQL_SEEN_EVENT_ID` más `aggregated_receipt`: por ejemplo, `has_event(id) or is_aggregated(id)`, o una lectura del store tipo `event_id_seen(id)`.
  - Como defensa adicional, que `_again` no reenvíe un candidato idéntico al que acaba de dar `CONFLICT` por `event_id_reused`: que pase al siguiente candidato.

### V5-0011-02: un tic confirmado justo antes de un kill -9 se vuelve a escribir al reiniciar, con una anomalía `sequence_reused` del propio edge (residual de V4-0011-01)

- **Severidad:** Baja. Igual que V4-0011-01:
  - queda un tic de más en el journal para el mismo plazo;
  - queda una anomalía del edge contra sí mismo;
  - vivo = replay se mantiene.
- **Enfoque:** D (fallas de persistencia) y G.
- **Veredicto:** CONFIRMADO con el `fault_hook` real del store en `after_commit` (kill -9 simulado), sin dobles. Ya existía en `f082d0b`. Es el camino `receive` que el verificador 4 mencionaba entre paréntesis, y la tercera parte de su corrección propuesta (reconocer un tic propio en el inbox) no se hizo.
- **Ubicación:**
  - `projection.py:642` (`receive`) confirma el tic en el inbox y el proceso muere antes de `:645`.
  - Al arrancar, `_sequence` sale solo de las filas del journal (`_note_own_tick`, `:596-603`, vía `_bounded`) y de los derivados que reconoce `_resolve`. El tic que quedó en el inbox no cuenta.
  - El arranque no llama a `process_inbox` antes de la proyección. Ni `runner.reboot`/`project` (`runner.py:250-265`) ni el constructor lo hacen.
  - `_tick_unreduced` vive solo en memoria.
- **Reproducción:** `test_v5_0011_02_tick_committed_before_a_crash_is_written_again_on_restart`.
  - Un `tamper.detected` con su plazo.
  - `tick(due)` muere en `after_commit`.
  - Se reabre con otro `boot_id`: `inbox_pending() == 1`.
  - Proyección nueva y `tick(due + 1 s)`.
  - Con `--runxfail` falla en: `AssertionError: 2 clock.tick para el plazo 2026-01-01T00:10:00+00:00; anomalías del edge=['sequence_reused'], reasons=()`.
- **Impacto:**
  - Contradice ADR-0017 decisión 2: el journal no debería crecer con tics que no hacen falta.
  - Cada kill -9 en esa ventana deja una anomalía del edge contra sí mismo en la tabla de anomalías.
  - El estado no se ve afectado.
- **Corrección propuesta:**
  - Al construir la proyección, tomar en cuenta los eventos propios del inbox: llamar a `process_inbox()` antes del primer `catch_up`, o que `_note_own_tick` lea también el inbox.
  - O que `tick()` reconozca un `clock.tick` propio que ya está en el inbox con el mismo `due_at` y no escriba otro.

## Lo que revisé sin encontrar problema

- **El nuevo orden de `tick()`:**
  - Un `CONFLICT` avanza `_sequence` antes de `process_inbox`. Si `process_inbox` lanza, el reintento usa la secuencia siguiente y no fija `_tick_unreduced`, así que no da un `True` sin escribir.
  - Un `DUPLICATE` fija `_tick_unreduced`. `REFUSED` no fija nada.
  - En la rama `_tick_unreduced == due`, si `process_inbox` o `catch_up` vuelven a lanzar, el valor se mantiene y no se escribe otro tic.
  - Un `catch_up` externo entre el fallo y el reintento no rompe nada (mi test de V4-01).
  - `_last_tick` se fija antes de `process_inbox`. Para `tick_until` sigue siendo el tic de ese plazo.
- **`_bases` al reiniciar:** un derivado escrito con el candidato 1 se reconoce aunque `_bases` esté vacío. `_derived` pasa siempre el ID base y `_resolve` recorre la cadena desde ahí. `test_verif5_written_candidate_is_recognized_after_restart` lo confirma:
  - no escribe filas nuevas;
  - `unwritten == 0`, la misma `_sequence` y 0 anomalías;
  - `reasons == ("derived_id_taken",)`.
- **¿Crece `_bases` sin tope?** Las entradas solo se crean para un candidato > 0 libre, y se borran cuando el store lo acepta (`:737-738`).
  - Con 200 derivados con el candidato 0 ocupado, `_bases` queda en 0 (sonda).
  - Solo queda una entrada cuando un `CONFLICT` termina en `_again → None`: el derivado ya escrito, o los candidatos agotados. En la sonda, eso costó ocupar 7 IDs para dejar 1 entrada de unos 100 bytes.
  - Lo dejo como Info, no como hallazgo.
  - La vuelta atrás no restaura `_bases`. No hace falta: una entrada de más no cambia la cadena que recorre `_resolve`. Una que falta (borrada al aceptar dentro de un `catch_up` que después lanzó) hace que `_resolve` parta del propio candidato, que ya está escrito, y lo reconozca como propio.
- **La lista `_pending` y el conjunto `_pending_ids`:** solo se modifican en el setter de `_unwritten` (`:485-490`), que los rearma juntos, y en `_pend`.
  - `catch_up` toma una copia y la restaura con el setter.
  - `_retry_unwritten` reemplaza los dos con `[]`.
  - Ningún código de producción hace `self._unwritten.append(...)` (`grep`).
  - Sí es posible desincronizarlos desde afuera, porque el getter devuelve la lista mutable. Los tests usan el setter.
- **`_again` ante un `CONFLICT` solo por secuencia (`sequence_reused`):** el candidato 0 sigue libre, así que se reenvía con el mismo ID y la secuencia siguiente, sin dar `derived_id_taken` falso.
- **`_again` con candidatos agotados:** el derivado se descarta con `derived_id_exhausted` (`FAULT`). Es el riesgo ya registrado ("ocupar los 8 candidatos").

## Lo que no pude revisar

- Mutación y `tools/perf`, por indicación.
- Errores reales del motor SQLite: usé dobles y el `fault_hook`.
- **Un caso que no probé:** un ocupante que está en el inbox cuando se resuelve el ID y después se va a cuarentena (`_move_inbox` con `JournalCorrupted`). Liberaría el candidato 0 después de que el edge escribiera el candidato 1, y un reinicio podría escribir el derivado otra vez con el candidato 0. Requiere corrupción de una fila. Lo dejo como sospecha para un próximo verificador.
- El bucle de producción del edge, que todavía no existe. De él depende si el arranque llama a `process_inbox` antes de la proyección, lo que cerraría V5-0011-02.

Archivos:
- `/tmp/claude-0/verif-0011e/tests/adversarial/test_verif5_0011.py`, commit `ba18a7d` en la rama `verif/0011e`, sin push.
- Sonda fuera del repo: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v5/probe_bases.py`
- Salida de la corrida completa: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v5/full.txt`
