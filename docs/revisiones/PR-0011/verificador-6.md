# Verificación de PR-0011 (Sprint 3, PR B): verificador 6

- **Worktree:** `/tmp/claude-0/verif-0011f`, rama `verif/0011f`. No hice push.
- **Commit revisado:** `bfb091c`. No toqué código de producción ni tests existentes.
- **Mi commit:** `b0ba570` test(adversarial): verificador 6 de las correcciones del PR-0011. Solo agrega `tests/adversarial/test_verif6_0011.py`, de 513 líneas.
- **Entorno:** antes de cada `uv` corrí `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- **Comparación con el código anterior:** extraje `06387f2` (`apps/edge/src` y `packages`) con `git archive` a `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v6/old_06387f2`. Corrí mis tests con `PYTHONPATH` apuntando ahí y comprobé que carga ese `projection.py` y ese `sqlite_store.py`.
- **Cómo inyecté los errores:**
  - kill -9 simulado con el `fault_hook` real del store en `after_commit`;
  - corrupción en disco simulada con un `UPDATE inbox SET raw_sha256 = …` hecho con la conexión del propio store;
  - en un test, un doble de `process_inbox` que daña la fila del ocupante antes de llamar al método real.

**Resumen:**
- V5-0011-01: **VERIFICADO**.
- V5-0011-02: **VERIFICADO** por el camino del hallazgo.
- Los tests no se debilitaron.
- Hay tres problemas nuevos, todos CONFIRMADOS:
  - **V6-0011-01 (Media):** es una regresión de `bfb091c`. Una sola fila dañada del `device_id` del edge en el inbox impide construir la proyección viva.
  - **V6-0011-02 (Media):** un derivado se vuelve a escribir al reiniciar cuando su ocupante del candidato 0 desaparece. Pasa de dos maneras:
    - el recibo agregado rota: solo se puede alcanzar desde que se corrigió V5-01;
    - el ocupante va a cuarentena: es la sospecha del verificador 5, ya existía antes.
  - **V6-0011-03 (Info):** un tic ajeno en el inbox que coincide con la fórmula fija `_tick_unreduced`, y `tick()` devuelve `True` sin escribir. Es una regresión de `bfb091c`, dentro del riesgo ya registrado del tic falsificado.

## Integridad de los tests

| Comando | Resultado |
|---|---|
| `diff docs/revisiones/PR-0011/test_verif5_0011.original.py.txt tests/adversarial/test_verif5_0011.py` | Solo faltan los dos bloques `@pytest.mark.xfail(...)`: V5-0011-01 (líneas 327–337 del original) y V5-0011-02 (376–384). No cambia ninguna otra línea. |
| `git show 06387f2:tests/adversarial/test_verif5_0011.py \| diff - docs/revisiones/PR-0011/test_verif5_0011.original.py.txt` | Idénticos (rc=0): la copia original es fiel. |
| `git diff --stat 06387f2..bfb091c -- tests` | Cambian tres archivos:<br>• `tests/adversarial/test_verif5_0011.py`: 20 líneas borradas, que son los dos marcadores.<br>• `tests/unit/adapters/test_sqlite_store_projection_api.py`: +11, un test nuevo.<br>• `tests/unit/edge/test_projection_hardening.py`: +69, cuatro tests nuevos.<br>`git diff 06387f2..bfb091c -- tests/unit \| grep -c '^-[^-]'` da 0: no se borra ni se cambia ninguna línea de los tests unitarios. |
| `git diff 06387f2..bfb091c -- tests/spec tests/faults tests/load \| wc -l` | 0: sin cambios. |
| `grep -n xfail tests/adversarial/test_verif{2,3,4,5}_0011.py` | V2-0011-01 (línea 221) y -02 (244) siguen con `xfail(strict=True)`. Los archivos de los verificadores 3, 4 y 5 no tienen marcadores, como se esperaba. |

**Observación (Info, no es un debilitamiento):** el test nuevo del autor `test_a_foreign_tick_left_in_the_inbox_is_not_taken_as_own` (`tests/unit/edge/test_projection_hardening.py`, al final) usa `make_event(..., **_QUIET)`, que es un `ignition.changed`, no un `clock.tick`.
- Solo prueba el filtro por `event_type` de `_note_own_tick`.
- No prueba un tic ajeno de verdad: ni uno con un `event_id` fuera de la fórmula, ni uno con un `event_id` que la cumple (eso es V6-0011-03).
- El nombre del test promete más de lo que verifica.

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial tests/unit/edge tests/unit/adapters tests/spec/test_projection_spec.py tests/spec/test_projection_hardening_spec.py tests/faults/test_projection_kill9.py`, con mi archivo incluido | `818 passed, 16 xfailed in 556.78s (0:09:16)`, rc=0.<br>• Los 16 xfail son los 12 de antes (ADV-0005-51, ADV-0010-05, -06, -08, -11 y -56, V2-0010-02 y -03, ADV-0011-53 y -58, V2-0011-01 y -02) más mis 4: V6-0011-01, V6-0011-02 en sus dos variantes y V6-0011-03.<br>• Los 2 tests de V5-0011-01 y -02 en `test_verif5_0011.py` pasan sin `xfail`. |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif6_0011.py` | `7 passed, 4 xfailed in 6.85s` |
| `uv run pytest -q --no-cov -p no:cacheprovider --runxfail tests/adversarial/test_verif6_0011.py` | `4 failed, 7 passed`. Cada uno falla en la aserción del defecto (ver abajo). |
| El mismo `--runxfail` con el código de `06387f2` (`PYTHONPATH=<old>/packages/{domain,adapters,contracts}/src:<old>/apps/edge/src`) | `9 failed, 2 passed`:<br>• **V6-0011-01 pasa** con el código viejo: es una regresión de `bfb091c`.<br>• **V6-0011-03 falla antes** con el código viejo (`_tick_unreduced` es `None`): el defecto no existía, también es una regresión.<br>• V6-0011-02 por rotación falla en la preparación: `(created,) = …` da `expected 1, got 0`, porque en `06387f2` el derivado nunca se escribía (V5-01). Esta variante solo se puede alcanzar con la corrección.<br>• V6-0011-02 por cuarentena falla con el mismo mensaje que en `bfb091c` (2 `incident.created`): ya existía.<br>• Mis 6 tests de evidencia fallan con el código viejo: distinguen `bfb091c` de `06387f2`. Algunos ejemplos: `assert None == datetime(…00:10…)` en `_tick_unreduced`, `assert 1 == (1 + 1)` en `_sequence`, `not enough values to unpack` en V5-01, y el `event_id` del tic con el candidato 0 en lugar del 1. |
| `uv run ruff format tests/adversarial/test_verif6_0011.py` | `1 file left unchanged`, tras corregir un nombre de variable |
| `uv run ruff check tests/adversarial/test_verif6_0011.py` | `All checks passed!` |
| `MYPYPATH=tests uv run mypy tests/adversarial/test_verif6_0011.py` | `Success: no issues found in 1 source file` |
| Sonda `scratchpad/v6/probe_forged.py`, fuera del repo | Un tic falsificado en el inbox con `occurred_at = T0`:<br>• `tick1 True`, y el plazo sigue vencido; el único tic es el falsificado;<br>• `tick2 True`, y recién ahí el plazo cambia; hay 2 tics. |

No corrí mutación ni `tools/perf`, por indicación.

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| V5-0011-01 | VERIFICADO | • `test_v5_0011_01_…` (verificador 5) pasa sin `xfail` con el store real (`flood_individual_limit=1`).<br>• En `projection.py:708`, `_resolve` salta un candidato con `event_json` `None` y `is_aggregated` verdadero. En `projection.py:672`, `_free_tick_id` exige `not has_event and not is_aggregated`.<br>• Mi `test_verif6_v5_01_aggregated_squatter_restart_does_not_rewrite` comprueba:<br>  – el `incident.created` queda en el candidato 1;<br>  – 0 anomalías del edge y `unwritten == 0`;<br>  – `reasons == ("derived_id_taken",)`, que antes no aparecía;<br>  – se gastan exactamente 2 secuencias (en `06387f2` fueron 129);<br>  – vivo = replay;<br>  – al reiniciar, mientras el recibo agregado sigue: las mismas filas, la misma `_sequence`, 0 anomalías y vivo = replay.<br>• Mi `test_verif6_v5_01_aggregated_tick_id_is_skipped_without_conflict` prueba la rama de tics con el store real, sin dobles de `is_aggregated`. El ocupante es un `tamper.detected` de otro vehículo, agregado en la ventana compartida. El tic va al candidato 1 con la misma secuencia y 0 anomalías.<br>• **Residual:** si el ocupante desaparece después (el recibo rota o el ocupante va a cuarentena), el derivado se escribe otra vez (V6-0011-02). |
| V5-0011-02 | VERIFICADO por el camino del hallazgo (kill -9 en `after_commit` del tic) | • `test_v5_0011_02_…` pasa.<br>• En `projection.py:459-461`, el constructor recorre `store.inbox_of(edge.device_id)`. Por cada tic propio (`_note_own_tick`, `:602-611`) fija `_sequence` y `_tick_unreduced = due_at`. Después, `tick()` (`:619-625`) llama a `process_inbox` y a `catch_up` sin escribir otro tic.<br>• Mi `test_verif6_v5_02_external_inbox_step_before_first_tick` cubre el caso en que la ingesta pasa el inbox al journal y hace `catch_up` antes del primer `tick()`: el plazo cambia, `tick()` da `False`, hay 1 solo tic, 0 anomalías y vivo = replay.<br>• Mi `test_verif6_v5_02_two_restarts_in_a_row` cubre dos reinicios seguidos sin `tick()` entre ellos: hay 1 solo tic y 0 anomalías.<br>• **Nuevos defectos por el camino de `inbox_of`:** V6-0011-01 y V6-0011-03. |

## Problemas nuevos

### V6-0011-01: una fila dañada del `device_id` del edge en el inbox impide construir la proyección viva

- **Severidad:** Media.
  - El reducer del edge no arranca: no hay estado vivo ni derivados de ningún P0 mientras la fila siga en el inbox.
  - Antes de `bfb091c` la misma base arrancaba bien, y `process_inbox` apartaba la fila a cuarentena.
- **Enfoque:** D (fallas de persistencia) y G.
- **Veredicto:** CONFIRMADO. Es una regresión de `bfb091c`: el mismo test pasa con `06387f2`.
- **Ubicación:**
  - `projection.py:459`: `for event in store.inbox_of(edge.device_id)` se llama en el constructor, sin proteger.
  - `sqlite_store.py:1296-1301`: `inbox_of` aplica `_decode` (huella y schema completo, `:1650-1658`) a **todas** las filas del inbox con ese `device_id`, no solo a los `clock.tick`, y lanza `JournalCorrupted` ante la primera que falle.
  - `_move_inbox` (`:1579-1602`), en cambio, aparta esa fila y sigue.
  - Las filas del edge que quedan en el inbox tras un corte son justo las que este método vino a leer: un tic, o una tanda de derivados confirmada antes de `process_inbox`. También cuentan las de cualquier fuente que declare el `device_id` del edge.
  - Una fila válida con el contrato viejo y no con el nuevo, tras una actualización del software, tendría el mismo efecto. Eso no lo probé.
- **Reproducción:** `test_v6_0011_01_a_corrupted_edge_row_in_the_inbox_stops_the_projection`.
  - `tick(due)` muere en `after_commit`.
  - Se reabre y se daña la huella del tic que quedó en el inbox.
  - Se reabre con otro `boot_id` y se construye `LiveProjection`.
  - Con `--runxfail` falla en: `Failed: la proyección no se pudo construir: JournalCorrupted(una fila no coincide con su huella)`.
  - Con `06387f2` el test pasa completo: la fila va a cuarentena, `tick(due)` da `True` y vivo = replay.
- **Impacto:**
  - El arranque falla en cada reinicio, porque ni `runner.reboot`/`project` (`runner.py:250-265`) ni el constructor pasan el inbox antes.
  - El edge queda sin proyección hasta que alguien llame a `process_inbox` desde afuera. Nada lo hace hoy.
- **Corrección propuesta:**
  - Que `inbox_of` filtre `clock.tick` en el SQL. Hay que agregar `event_type` al inbox o filtrar por el JSON.
  - Que no lance por una fila dañada: saltarla o devolverla como inválida, y dejar que `process_inbox` la aparte. Con un `try/except JournalCorrupted` por fila alcanza.
  - O, más simple: que el arranque llame a `process_inbox()` antes de la proyección, y entonces `inbox_of` no hace falta. Esta alternativa ya la proponía el verificador 5.
  - Un test que lo cubra: una fila dañada del edge en el inbox al construir.

### V6-0011-02: un derivado escrito con el candidato 1 se vuelve a escribir al reiniciar si el ocupante del candidato 0 desaparece

- **Severidad:** Media.
  - Quedan dos `incident.created` del mismo pánico en el journal (mismo `causation_id` y mismo `correlation_id`), y el segundo tiene una secuencia nueva.
  - Contradice SPRINT-03-PLAN §6.5 (línea 228): "Al reiniciar se escriben solo los que faltan".
  - Es un P0 duplicado hacia la nube y el operador.
  - El estado no se ve afectado.
- **Enfoque:** C (IDs, cruce de fuentes) y D.
- **Veredicto:** CONFIRMADO, en dos variantes:
  - **(a) El recibo agregado rota.** Se reproduce con el store real, sin dobles ni corrupción. Solo se puede alcanzar desde `bfb091c`: antes el derivado nunca se escribía (V5-0011-01).
  - **(b) El ocupante va a cuarentena.** Es la sospecha que dejó el verificador 5. Ya existía en `06387f2`.
- **Ubicación:**
  - `projection.py:699-722` (`_resolve`) recorre los candidatos desde la base y devuelve **el primero libre**. No mira si un candidato posterior ya es este mismo derivado.
  - Lo que hace que el candidato 0 parezca libre:
    - en (a), `is_aggregated` solo ve los últimos `AGGREGATED_RECEIPTS` (4096; `_retention.py:47`, poda en `:552`);
    - en (b), ni `event_json`, ni `is_aggregated`, ni `_SQL_SEEN_EVENT_ID` (`sqlite_store.py:163`) ven la cuarentena, así que el store acepta el `event_id`.
  - `_bases` (`:446`) vive solo en memoria y no ayuda tras el reinicio.
- **Reproducción:**
  - (a) `test_v6_0011_02_derived_rewritten_after_the_aggregated_receipt_rotates`:
    - el escenario de V5-01 deja el `incident.created` en el candidato 1;
    - la misma inundación sigue con 4096 `tamper.detected` agregados más, y `is_aggregated(candidato 0)` pasa a ser `False`;
    - se reinicia;
    - con `--runxfail` falla en: `AssertionError: 2 incident.created del mismo pánico: [('5d350342-…', 1), ('67d96091-…', 3)]; anomalías del edge=[]`.
  - (b) `test_v6_0011_02_derived_rewritten_after_its_squatter_goes_to_quarantine`:
    - el pánico va al journal;
    - un ocupante de otro vehículo con el ID del `incident.created` queda en el inbox;
    - `catch_up` resuelve el candidato 1;
    - el ocupante se daña antes del `process_inbox` de la tanda y va a cuarentena;
    - se reinicia;
    - falla en: `AssertionError: 2 incident.created del mismo pánico: [('5d350342-…', 0), ('67d96091-…', 2)]`.
- **Impacto:**
  - Basta una fuente del mismo vehículo que inunde `tamper.detected`, más de 4096 por encima del límite de la ventana. Es la misma capacidad que pedía V5-0011-01 (fórmula pública, ADV-0011-52).
  - Después basta un reinicio cualquiera.
  - No deja anomalía ni motivo de salud: en (a), `reasons` no incluye nada sobre el duplicado.
- **Corrección propuesta:**
  - Que `_resolve` busque primero en **todos** los candidatos (hasta `_ID_ATTEMPTS`) una fila que sea este mismo derivado (`_same_derived`), y solo si no hay ninguna devuelva el primero libre. Cuesta hasta 8 lecturas indexadas por cada derivado nuevo. Los ya escritos en el candidato 0 siguen saliendo en 1.
  - O que el store trate como "visto" un `event_id` en cuarentena o en un recibo podado, con una lápida del ID. Eso cambia el contrato del store.

### V6-0011-03: un `clock.tick` ajeno en el inbox con el `device_id` del edge y un `event_id` de la fórmula hace que `tick()` devuelva `True` sin escribir

- **Severidad:** Info. Está dentro del riesgo ya registrado ("un `clock.tick` falsificado con el `device_id` del edge"), ahora también por el inbox:
  - el efecto es acotado: el tic del edge para ese plazo llega una llamada de `tick()` más tarde;
  - `tick()` informa `True` en falso;
  - con la ingesta del edge (`edge=`), ese evento no entra.
- **Enfoque:** C y F.
- **Veredicto:** CONFIRMADO. Es una regresión de `bfb091c`: con `06387f2`, `_tick_unreduced` queda en `None` y el edge escribe su tic.
- **Ubicación:**
  - `projection.py:459-461`: un evento que `_note_own_tick` reconoce fija `_tick_unreduced` con el `due_at` que **declara**. `_note_own_tick` acepta cualquier `boot_id`.
  - `projection.py:619-625`: si ese `due_at` es el plazo actual, `tick()` no escribe y devuelve `True`, aunque el tic reducido (con `occurred_at` anterior) no cumpla el plazo.
  - Con varios tics "propios" en el inbox gana el último: uno falsificado posterior al tic real reemplaza su plazo.
- **Reproducción:** `test_v6_0011_03_forged_tick_in_the_inbox_delays_the_deadline`.
  - Un tic con `boot_id` inventado, `sequence` 7, `occurred_at = T0` y `due_at` = plazo actual, recibido directo en el store.
  - Con `--runxfail` falla en: `AssertionError: tick() devolvió True, el único clock.tick es el ajeno y el plazo 2026-01-01T00:10:00+00:00 sigue vencido`.
  - La sonda muestra que la segunda llamada sí escribe el tic.
- **Corrección propuesta:**
  - Fijar `_tick_unreduced` solo si el tic es de un `boot_id` que está en `store.boots()`.
  - O mejor, cerrar V6-0011-01 llamando a `process_inbox()` al arrancar, lo que vuelve innecesario `inbox_of`.
  - Como mínimo, que la rama `_tick_unreduced == due` vuelva a escribir un tic si, después del `catch_up`, `next_deadline()` sigue siendo `due`.

## Lo que revisé sin encontrar problema

- **¿Un derivado propio que quedó agregado deja de reconocerse al reiniciar?** No: el edge nunca produce eventos agregables.
  - Solo `identity.failed` y `tamper.detected` son de clase FLOOD (`retention.py:98-107`).
  - Los derivados son `security.state_changed`, `incident.created`/`updated` y `device.sensor_fault` (`projection.py:254-284`), más `clock.tick`.
  - Por eso `is_aggregated` solo puede marcar ocupantes ajenos. El problema real es el ocupante que desaparece (V6-0011-02).
- **Costo de `is_aggregated` por derivado:**
  - Solo se llama cuando `event_json` devolvió `None` (`:708`). En el reinicio, un derivado ya escrito en el candidato 0 no lo paga.
  - Es una consulta por `aggregated_receipts.event_id`, que es `UNIQUE` y por tanto está indexado.
  - En `_free_tick_id` es una consulta más por tic.
  - No veo un costo relevante.
- **Costo de `inbox_of`:**
  - Es una sola consulta (`test_verif6_inbox_of_cost_is_linear_in_edge_rows`: 300 filas, 1 llamada a `_rows`) que usa el índice `UNIQUE(device_id, device_epoch, sequence)`.
  - Decodifica con el schema todas las filas del edge, que es lineal. En la práctica el inbox del edge es una tanda (≤ `PENDING_LIMIT`) más un tic.
  - El riesgo real es el de V6-0011-01, no el tiempo.
- **Eventos inválidos en el inbox:** no pueden entrar válidos-por-huella e inválidos-por-schema por `receive`, que valida. Solo hay dos formas: corrupción (V6-0011-01) o un cambio de contrato.
- **`due_at` ilegible:** el schema exige `due_at` con formato `utc` (`guardian-event.v1.schema.json:1849-1858`) y `inbox_of` revalida. Además, `_instant` devuelve `None` en vez de lanzar (`:400-406`), así que no puede romper el constructor.
- **¿`_tick_unreduced` puede dejar un plazo sin su tic?**
  - Si otro camino pasa el inbox y reduce el tic antes del primer `tick()`, queda un `_tick_unreduced` viejo. El plazo ya cambió y el `tick()` siguiente da `False` (test de evidencia). El valor se sobrescribe en el siguiente tic normal.
  - Solo quedaría un plazo sin tic si `next_deadline()` volviera exactamente a ese instante: es una llamada de retraso, el mismo efecto que V6-0011-03.
  - Con el tic propio legítimo no encontré un plazo perdido.
- **Tic ajeno con `due_at` igual al plazo y `occurred_at` en el plazo** (`test_verif6_foreign_tick_in_inbox_with_formula_id_is_taken_as_own`):
  - se toma como propio, igual que ya pasaba en el journal;
  - se reduce, el plazo cambia y vivo = replay.
- **Varios tics propios en el inbox:** con el camino legítimo queda a lo sumo uno, porque `tick()` llama a `process_inbox` justo después de aceptarlo. Más de uno solo es posible con eventos falsificados (V6-0011-03).
- **La sospecha del verificador 5 (ocupante en el inbox que después va a cuarentena):** CONFIRMADA, es V6-0011-02 (b). Ya existía antes de `bfb091c`.

## Lo que no pude revisar

- Mutación y `tools/perf`, por indicación.
- Errores reales del motor SQLite y de disco: simulé la corrupción con `UPDATE` sobre la conexión del store.
- Una fila del inbox que es válida con un contrato viejo e inválida con el nuevo, tras una actualización del software. Por el código cae en V6-0011-01, pero no lo probé.
- El bucle de producción del edge, que todavía no existe. De él depende si el arranque llama a `process_inbox` antes de la proyección, lo que cerraría V6-0011-01 y V6-0011-03.

Archivos:
- `/tmp/claude-0/verif-0011f/tests/adversarial/test_verif6_0011.py`, commit `b0ba570` en la rama `verif/0011f`, sin push.
- Sonda fuera del repo: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v6/probe_forged.py`
- Salida de la corrida completa: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v6/full.txt`
- Código de `06387f2` extraído: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v6/old_06387f2`
