# Verificación de PR-0011 (Sprint 3, PR B): verificador 8

- **Worktree:** `/tmp/claude-0/verif-0011h`, rama `verif/0011h`. No hice push.
- **Commit revisado:** `be1aec4`. No toqué código de producción ni los tests que ya había.
- **Mi commit:** `74d487c` test(adversarial): verificador 8 de las correcciones del PR-0011. Agrega un solo archivo, `tests/adversarial/test_verif8_0011.py`, de 468 líneas al hacer el commit. Después del commit no lo cambié.
- **Entorno:** antes de cada `uv` corrí `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`. El primer `uv run` creó `.venv` en el worktree, que no está versionado.
- **Comparación con el código anterior:** extraje `9e392ff` (`apps/edge/src` y `packages`) con `git archive` en `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v8/old_9e392ff`. Corrí los tests con `PYTHONPATH` apuntando ahí. Comprobé que se cargan los `projection.py` y `reducer.py` de esa carpeta.
- **Cómo inyecté los errores:**
  - corrupción en disco: `UPDATE <tabla> SET raw_sha256 = '0'*64` con la conexión del propio store;
  - kill -9: el `fault_hook` real del store en `after_commit`.

**Resumen:**
- V7-0011-01: **VERIFICADO**.
- Desborde de fechas de la revisión automática (PR #11, Codex): **VERIFICADO**.
- Los tests no se debilitaron.
- Hay tres problemas nuevos, todos CONFIRMADOS:
  - **V8-0011-03 (Media):** el gate de cobertura de CI falla en `be1aec4`. Da 99.98 % porque `projection.py:723` (el `continue` nuevo) queda sin cubrir. El test unitario que se agregó para V7-0011-01 no llega a esa rama.
  - **V8-0011-02 (Baja):** lo hace alcanzable `be1aec4`. Un derivado propio dañado en el inbox deja anomalías `sequence_reused` del edge contra sí mismo y P0 en conflicto falsos.
  - **V8-0011-01 (Baja):** no es una regresión. Queda aritmética de fechas sin saturar en `_recent_grants` y `_fits`: con el reloj de reglas antes de 0001-01-02 lanza `OverflowError`.

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial tests/unit/edge tests/unit/domain tests/spec/test_reducer_live_rules_spec.py tests/spec/test_projection_spec.py tests/spec/test_projection_hardening_spec.py`, con mi archivo incluido | `845 passed, 16 xfailed in 395.86s (0:06:35)`, rc=0.<br>• Los 16 xfail son los 13 de antes (ADV-0005-51; ADV-0010-05, -06, -08, -11 y -56; V2-0010-02 y -03; ADV-0011-53 y -58; V2-0011-01 y -02; V7-0011-02) más mis 3.<br>• Los dos tests de V7-0011-01 pasan sin `xfail`. |
| `uv run pytest -q -p no:cacheprovider tests/unit tests/spec --cov --cov-branch --cov-report=term-missing --cov-fail-under=100` (el gate de `ci.yml:63`) | **Falla**: `4020 passed, 1 skipped in 485.97s`, pero `ERROR: Coverage failure: total of 99.98 is less than fail-under=100.00`.<br>La única línea sin cubrir: `apps/edge/src/guardian_edge/projection.py 422 1 158 0 99.83% 723`. |
| `uv run pytest -q -p no:cacheprovider tests/unit/edge tests/spec/test_projection_spec.py tests/spec/test_projection_hardening_spec.py tests/spec/test_reducer_live_rules_spec.py --cov=guardian_edge --cov-branch` | `392 passed`. Falta la misma línea: `projection.py ... 99.83% 723`. |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif8_0011.py` | `26 passed, 3 xfailed` |
| `uv run pytest -q --no-cov -p no:cacheprovider --runxfail tests/adversarial/test_verif8_0011.py` | `3 failed, 26 passed`. Cada uno falla en la aserción del defecto:<br>• `Failed: reduce lanzó OverflowError(date value out of range) con el reloj en 0001-01-01`<br>• `AssertionError: anomalías del edge contra sí mismo: ['sequence_reused', 'sequence_reused']; P0 en conflicto del edge: ['incident.created', 'security.state_changed']`<br>• `AssertionError: event_json no lanzó JournalCorrupted en el candidato dañado (lanzó en []); filas en cuarentena al terminar: 1` |
| `--runxfail` sobre mi archivo, `test_verif7_0011.py`, `test_reducer.py::test_link_events_near_the_datetime_bounds_do_not_overflow` y `test_projection_hardening.py::test_a_damaged_inbox_row_on_a_later_candidate_counts_as_taken`, con el código de `9e392ff` | `12 failed, 26 passed`:<br>• Fallan los dos tests de V7-0011-01 (`JournalCorrupted`), el test de bordes del autor (`OverflowError`) y mis tests de los bordes (`OverflowError`) y de V7-0011-01 (`JournalCorrupted`).<br>• Los dos de V8-0011-02 también fallan, por `JournalCorrupted` en el constructor: con `9e392ff` ese camino lanzaba.<br>• **El test unitario nuevo del autor para V7-0011-01 pasa con el código viejo** (V8-0011-03). |
| Sonda `scratchpad/v8/probe_dates.py`: versión vieja de `_credible_link` contra la nueva | `equivalence ok 200100`:<br>• 100 combinaciones de bordes: ±1 µs alrededor de 0 y de la ventana W, más 2W, para el atraso y para el adelanto;<br>• 200 000 aleatorias. |
| Sonda `scratchpad/v8/probe_maint.py` | `OverflowError: date value out of range` en `reducer.py:808` (`horizon = run.t - _DAY`) |
| `uv run ruff format tests/adversarial/test_verif8_0011.py` | `1 file left unchanged` |
| `uv run ruff check tests/adversarial/test_verif8_0011.py` | `All checks passed!` |
| `MYPYPATH=tests uv run mypy tests/adversarial/test_verif8_0011.py` | `Success: no issues found in 1 source file` |

No corrí mutación ni `tools/perf`, por indicación.

## Integridad de los tests

| Comando | Resultado |
|---|---|
| `diff docs/revisiones/PR-0011/test_verif7_0011.original.py.txt tests/adversarial/test_verif7_0011.py` | Solo faltan los dos bloques `@pytest.mark.xfail(...)` de V7-0011-01, en las líneas 333–342 y 358–364 del original. No cambia nada más. El `xfail` de V7-0011-02 sigue. |
| `git show 9e392ff:tests/adversarial/test_verif7_0011.py \| diff - docs/revisiones/PR-0011/test_verif7_0011.original.py.txt` | rc=0: la copia original es fiel. |
| `git diff --stat 9e392ff..be1aec4 -- tests` | Cambian tres archivos:<br>• `test_verif7_0011.py`: −17, los dos marcadores;<br>• `tests/unit/domain/test_reducer.py`: +29, un test nuevo;<br>• `tests/unit/edge/test_projection_hardening.py`: +18, un test nuevo. |
| `git diff 9e392ff..be1aec4 -- tests/spec \| wc -l` | 0 |
| `git diff 9e392ff..be1aec4 -- tests/unit \| grep -c '^-[^-]'` | 0: no se borra ni se cambia ninguna línea de los tests unitarios. |

Ningún test se debilitó. El test unitario nuevo de V7-0011-01 no verifica la corrección: es V8-0011-03.

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| V7-0011-01 | VERIFICADO | **Código:** en `projection.py:718-723`, `_resolve` envuelve `event_json` en `try/except JournalCorrupted: continue`. Como el `continue` evita la asignación de `free` (`:731-732`), la fila dañada cuenta como ocupada y no como libre.<br><br>**Tests:**<br>• Los dos tests del verificador 7 pasan sin `xfail` y fallan con `9e392ff`.<br>• Mi `test_verif8_v7_01_damaged_squatter_on_candidate_0_live`: fila dañada en el candidato 0, en vivo. El derivado va al 1, la fila a cuarentena, `reasons == ("derived_id_taken",)` y vivo = replay.<br>• Mi `test_verif8_v7_01_damaged_squatter_on_candidate_0_with_derived_on_1_is_not_rewritten` responde a la pregunta del encargo. Con el derivado ya escrito en el candidato 1 y una fila dañada en el 0, una proyección nueva no escribe nada: misma `_sequence`, un solo `incident.created`.<br>• Mi `test_verif8_v7_01_damaged_journal_row_on_candidate_0_writes_nothing`: el `except` también toma filas dañadas del **journal**, no solo del inbox como dice el comentario. En el constructor, la lectura del journal llega a esa fila y lanza antes de escribir, porque los derivados del reinicio se escriben al final. No queda un segundo `incident.created`.<br><br>**Residuales:** V8-0011-02 y V8-0011-03. |
| Desborde de fechas, PR #11 (Codex) | VERIFICADO | **Código:** `reducer.py:601` pasa a `seen - at <= W or seen - clock <= W`. Es algebraicamente igual a `seen - W <= at or seen <= clock + W`: las diferencias de `datetime` y `timedelta` son exactas en µs, y todo es UTC (`require_utc`).<br><br>**Tests y sondas:**<br>• La sonda de equivalencia da el mismo resultado en 200 100 casos, también en los bordes exactos y con `at > seen` o `clock > seen`. `_credible_link` solo se llama con `at < seen` (`:606`).<br>• Mi test parametrizado `test_verif8_credible_link_matches_the_old_one_on_the_window_edges` cubre 18 bordes.<br>• Mi `test_verif8_credible_link_at_the_bounds_does_not_raise`: la versión vieja lanza en 0001-01-01 00:01 (`seen - W`) y con `clock` en 9999-12-31 23:59 (`clock + W`); la nueva no lanza.<br>• El test del autor falla con `9e392ff` y pasa con `be1aec4`.<br><br>**Cobertura:** la de `guardian_domain` sigue al 100 % en líneas y ramas en el gate. |

## Problemas nuevos

### V8-0011-01: queda aritmética de fechas sin saturar en el reducer, en el tope de mantenimiento

- **Severidad:** Baja.
  - Solo se alcanza con el reloj de reglas antes de 0001-01-02. El reloj es `max(state.clock, occurred_at)` (`reducer.py:885`, `_Run.t`), así que hace falta que el estado inicial también esté en el año 1.
  - El contrato acepta `occurred_at` del año 1 (`tests/spec/test_contracts_event_spec.py:200`) y `GuardianState.initial(at=...)` lo acepta.
  - El runner usa `EPOCH = 2026-01-01`.
- **Enfoque:** C (casos borde) y B.
- **Veredicto:** CONFIRMADO. No es una regresión de `be1aec4`, pero es la misma clase de defecto que esa corrección cerró en `_credible_link`.
- **Ubicación:** `packages/domain/src/guardian_domain/reducer.py`:
  - `:808`, `_recent_grants`: `horizon = run.t - _DAY`;
  - `:784`, `_fits`: `x - _DAY` y `t - _DAY`.
  - Las sumas sí están saturadas (`saturating_add`); las restas no.
- **Reproducción:** `test_v8_0011_01_maintenance_near_year_1_does_not_overflow`. Usa el estado inicial en 0001-01-01T00:00Z y un `maintenance.window_opened` a la 01:00. Con `--runxfail` falla en: `Failed: reduce lanzó OverflowError(date value out of range) con el reloj en 0001-01-01`.
- **Impacto:** `reduce` lanza y la reducción se detiene en ese evento. En vivo daría `catch_up_failed` (FAULT) mientras el evento esté en el orden de reducción.
- **Corrección propuesta:**
  - Un `saturating_sub` simétrico de `saturating_add` (con piso en `datetime.min` UTC) en `:784` y `:808`;
  - o comparar diferencias (`run.t - g.until < _DAY`), como en `_credible_link`.
  - Un test unitario con el reloj en el año 1.

### V8-0011-02: un derivado propio que quedó en el inbox y se dañó deja anomalías `sequence_reused` del edge contra sí mismo y P0 en conflicto falsos

- **Severidad:** Baja.
  - Necesita un kill -9 justo después del commit de `receive_many` en `_store_derived`, y además que esa fila se dañe.
  - El derivado no se duplica ni se pierde, y el estado no cambia: vivo = replay.
- **Enfoque:** D (fallas de persistencia) y F.
- **Veredicto:** CONFIRMADO.
  - Lo hace alcanzable `be1aec4`: con `9e392ff`, el constructor lanzaba `JournalCorrupted` en este escenario (comprobado).
  - Es la variante de V7-0011-02 para derivados en vez de tics.
- **Ubicación:**
  - `projection.py:718-723`: el `continue` salta la fila dañada sin conocer su secuencia.
  - `sqlite_store.py:1300-1311`: `inbox_of` la salta en silencio.
  - Entonces `_sequence` no pasa por ella. `_store_derived` (`:742-`) manda el derivado en el candidato 1 con secuencias 0 y 1 y recibe `CONFLICT` contra las filas dañadas que siguen en el inbox.
  - El store registra dos `sequence_reused` y guarda los dos derivados (`incident.created` y `security.state_changed`) en `p0_conflicts`.
  - `_again` lo resuelve de nuevo y, con el candidato 0 ya en cuarentena, lo escribe ahí con las secuencias 2 y 3.
- **Reproducción:**
  - `test_v8_0011_02_damaged_own_derived_in_inbox_leaves_a_self_anomaly`:
    - kill -9 en `after_commit` de `catch_up`;
    - se reabre y se dañan las filas del inbox;
    - se reabre con un tercer `boot_id` y se construye la proyección.
  - Con `--runxfail` falla en: `AssertionError: anomalías del edge contra sí mismo: ['sequence_reused', 'sequence_reused']; P0 en conflicto del edge: ['incident.created', 'security.state_changed']`.
  - Evidencia que pasa, `test_verif8_damaged_own_derived_in_inbox_is_written_once`:
    - un solo `incident.created`, en el candidato 0;
    - secuencias `[2, 3]`;
    - el ID del candidato 1 en `p0_conflicts`;
    - dos filas en cuarentena y el inbox vacío;
    - vivo = replay.
- **Impacto:**
  - Anomalías falsas de reúso de secuencia atribuidas al propio edge, que es la señal de clonación.
  - Dos "P0 en conflicto" del edge que no existieron, que el operador puede leer como un pánico o incidente perdido.
  - Un hueco de secuencia.
- **Corrección propuesta:**
  - La misma que V7-0011-02: que `inbox_of` (o una consulta nueva) devuelva la secuencia de las filas dañadas del `device_id`, que está en una columna fuera del JSON, para que el constructor la ocupe;
  - o llamar a `process_inbox()` antes de construir la proyección al arrancar.

### V8-0011-03: el test unitario de V7-0011-01 no ejercita la corrección y el gate de cobertura falla (99.98 %)

- **Severidad:** Media. Deja rojo un gate obligatorio de CI (`ci.yml:63`, `--cov-fail-under=100`) y viola la regla de 100 % de líneas de METODOLOGIA. No afecta la seguridad física.
- **Enfoque:** H (tests que no verifican nada).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `tests/unit/edge/test_projection_hardening.py`, `test_a_damaged_inbox_row_on_a_later_candidate_counts_as_taken`, agregado en `be1aec4`.
  - Su `_put(store, _tamper(eid=1))` llama a `process_inbox`, que aparta la fila dañada a cuarentena **antes** de `catch_up`. `event_json` nunca la lee y `projection.py:723` no se ejecuta.
  - Solo la cubren los tests adversariales (`test_verif7_0011.py`), que no entran en el gate de cobertura (`tests/unit tests/spec`).
- **Reproducción:**
  - El gate real da `Coverage failure: total of 99.98 ... projection.py ... 723`.
  - El test del autor pasa con el código de `9e392ff`.
  - `test_v8_0011_03_unit_test_of_v7_01_reaches_the_damaged_row` repite su escenario con un espía en `SqliteEventStore.event_json`. Con `--runxfail` falla en: `event_json no lanzó JournalCorrupted en el candidato dañado (lanzó en []); filas en cuarentena al terminar: 1`.
  - Control del espía, que pasa: `test_verif8_spy_sees_a_damaged_row_that_is_still_in_the_inbox`. Con `process_inbox(limit=1)` la fila sigue en el inbox y el espía sí ve el `JournalCorrupted`.
- **Impacto:**
  - El CI de la rama queda rojo por cobertura.
  - Si el `except` se quitara, ningún test de `tests/unit` o `tests/spec` lo detectaría, y la mutación en `projection.py` no lo mataría.
- **Corrección propuesta:**
  - Un test unitario nuevo en el que la fila dañada siga en el inbox al correr `catch_up`. Por ejemplo, `store.receive(cause)`, `store.receive(squatter)`, `process_inbox(limit=1)`, dañar la fila y llamar a `catch_up`, como en los tests del verificador 7.
  - No modificar el test existente: es del autor, y el especificador no tiene que intervenir.

## Lo que revisé sin encontrar problema

- **¿El `continue` en el candidato 0 de un derivado ya escrito hace que se escriba otra vez?**
  - Si el derivado está en un candidato k ≥ 1: no. Se reconoce en k (test de evidencia).
  - Si el propio derivado está dañado en el inbox: se escribe una vez y la copia dañada va a cuarentena. Nunca hay dos en el journal (V8-0011-02 queda solo por las anomalías).
  - Si el propio derivado está dañado en el journal: el constructor lanza antes de escribir (test de evidencia).
- **¿La comparación de diferencias cambia algún resultado?** No.
  - Es la misma expresión en aritmética exacta de µs.
  - Se comprobó en los bordes exactos (W−1 µs, W, W+1 µs) del atraso y del adelanto, con `clock > seen` y con `at > seen`, y en 200 000 casos aleatorios.
  - La estructura de ramas no cambia y la cobertura de dominio sigue al 100 %.
- **Otra aritmética de fechas en el reducer:**
  - `t - e.at`, `run.t - s.recovery_since` y `run.t - max(...)` son diferencias y no desbordan.
  - `_overlap`, `next_deadline`, `_identity_authenticated` y `_maintenance` (`hard`) usan `saturating_add`.
  - `_cap_grant` suma como mucho `until - t`.
  - Solo quedan las restas de V8-0011-01.
  - `projection.py` no usa `timedelta`.
- **Una fila dañada en todos los candidatos:** `free` queda en `None` y da `derived_id_exhausted` (FAULT). Es la dirección segura.

## Lo que no pude revisar

- Mutación y `tools/perf`, por indicación.
- **El camino en vivo con vaciado por `PENDING_LIMIT` a mitad de la lectura, con una fila del journal dañada después de abrir:** ahí `continue` podría escribir un derivado en el candidato 1 antes de que la lectura llegue a la fila dañada.
  - No lo reproduje: requiere un reintento de `catch_up` sobre un tramo con más de `PENDING_LIMIT` derivados y la corrupción entre los dos intentos.
  - Lo dejo como hipótesis, sin id.
- Errores reales del motor SQLite y del disco: simulé la corrupción con `UPDATE` sobre la conexión del store.
- El bucle de producción del edge, que todavía no existe. De él depende si el arranque llama a `process_inbox` antes de la proyección, lo que cerraría V7-0011-02 y V8-0011-02.

**Archivos:**
- `/tmp/claude-0/verif-0011h/tests/adversarial/test_verif8_0011.py`, commit `74d487c` en la rama `verif/0011h`, sin push.
- Sondas fuera del repo:
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v8/probe_dates.py`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v8/probe_maint.py`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v8/probe_derived.py`
- Salida de la corrida completa: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v8/full.txt`
- Código extraído: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v8/old_9e392ff`
