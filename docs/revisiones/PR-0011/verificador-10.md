# Verificación del PR-0011 (Sprint 3, PR B): verificador 10

**Resumen:** V9-0011-01 está **VERIFICADO**. Ningún test se debilitó y el gate de CI pasa al 100 %. Encontré un problema nuevo, V10-0011-01, de severidad **Info**.

- **Worktree:** `/tmp/claude-0/verif-0011j`, rama `verif/0011j`, creada desde `a252512`. No hice push.
- **Lo que no toqué:** código de producción y tests existentes. Los mutantes los apliqué a mano y los revertí; `git status` quedó limpio antes del commit.
- **Mi commit:** **`fbbbf95`** `test(adversarial): verificador 10 de las correcciones del PR-0011`. Agrega un solo archivo nuevo: `/tmp/claude-0/verif-0011j/tests/adversarial/test_verif10_0011.py`.
- **Entorno:** antes de cada `uv` corrí `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`. No corrí mutmut ni `tools/perf`.

## V9-0011-01: VERIFICADO

### Mutantes del `except JournalCorrupted` de `_resolve` (`projection.py:720-723`)

Apliqué cada mutante a mano y corrí los 5 archivos de tests de la proyección de `tests/unit` y `tests/spec` (`test_projection.py`, `test_projection_hardening.py`, `test_mutation_targets.py`, `test_projection_spec.py` y `test_projection_hardening_spec.py`), con `-x`.

| Mutante | Resultado | Test que lo mata |
|---|---|---|
| `continue` → `break` (el que genera mutmut) | muerto, `1 failed, 97 passed` | `test_a_damaged_inbox_row_on_candidate_0_counts_as_taken` |
| `existing = None` (la fila dañada cuenta como libre) | muerto | el mismo |
| `if free is None: free = (attempt, candidate); continue` | muerto | el mismo |
| `if attempt == 0: existing = None else: continue` | muerto | el mismo |
| `pass` (sin `continue`; `UnboundLocalError` en el candidato 0) | muerto | el mismo |
| `return None` | muerto | `..._on_a_later_candidate_...` |
| `raise` | muerto | `..._on_a_later_candidate_...` |
| `add('derived_id_exhausted'); return None` | muerto | `..._on_a_later_candidate_...` |
| `existing = {}` | **sobrevive**, `192 passed` | es **equivalente**: `_same_derived({}, …)` es falso y `{}` no es `None`, así que el candidato cuenta como ocupado igual que con `continue`. No es un defecto de los tests. |

### El test nuevo afirma lo correcto y no depende de algo accidental

- **Un espía confirma que el test llega al `except`** (`test_verif10_unit_test_of_v9_01_raises_on_candidate_0`):
  - `event_json` lanza `JournalCorrupted` exactamente en el candidato 0 y solo ahí: `raised == [base]`.
  - Sin la fila dañada, un ocupante sano daría el mismo resultado (candidato 1 y `derived_id_taken`). Por eso hacía falta comprobar que el camino es el `except`.
  - Lo que lo distingue en el test del autor es la última aserción: hay exactamente una fila en cuarentena, la del `base`.
  - El `UPDATE` que daña la fila afecta 1 fila (`rowcount == 1`).
  - La cuarentena ya ocurre dentro de `catch_up`, en el `process_inbox` de `_store_derived`. El `store.process_inbox()` final del test es redundante, pero no hace daño.
- **El orden no es accidental** (`test_verif10_the_tamper_is_the_only_row_reduced_before_the_damage`):
  - `process_inbox(limit=1)` mueve la causa porque `_SQL_INBOX_BATCH` es `ORDER BY arrival`;
  - el ocupante sigue en el inbox.
- **El test del autor, solo, mata los cuatro mutantes de la tabla** (`test_verif10_the_new_unit_test_alone_kills_the_except_mutants[break|free|free_direct|pass]`):
  - corre ese único test contra una copia mutada del código, comprobando que se carga la copia;
  - en los cuatro casos da `1 failed`.
- **Control del mutante equivalente:** `test_verif10_the_equivalent_mutant_survives[empty_dict]` da `1 passed`.

### Enfoque D: reinicio sin duplicados

- **Reinicio tras el escenario del test** (`test_verif10_restart_after_v9_01_recognizes_the_derived_on_candidate_1`): al reabrir, el derivado se reconoce en el candidato 1, no se reescribe en el 0 (ya libre) y `reasons == ("derived_id_taken",)`.
- **Proceso que muere en `_store_derived`** (`test_verif10_own_derived_damaged_in_the_inbox_is_written_once`):
  - el proceso muere entre `receive_many` y `process_inbox`, y la fila del propio derivado queda dañada en el inbox, en el candidato 0;
  - al reiniciar, el derivado queda escrito una sola vez y con el mismo `(event_type, payload)` que una corrida de referencia sin falla;
  - la fila dañada va a cuarentena y no aparece `derived_id_exhausted`.

## Integridad de los tests: ningún test debilitado

- **Copia original del verificador 9:** `diff docs/revisiones/PR-0011/test_verif9_0011.original.py.txt tests/adversarial/test_verif9_0011.py` muestra que solo falta el bloque `xfail` de V9-0011-01 (líneas 312–320 del original).
- **La copia es fiel:** `git show d3e8f85:…` y `git show 1457c12:…` del archivo, comparados con la copia original, no tienen diferencias.
- **Tests de V9-0011-01 sin `xfail`:** `pytest --runxfail tests/adversarial/test_verif9_0011.py` da `18 passed`. Los dos tests de V9-0011-01 ahora pasan.
- **`git diff 9083ded..a252512 -- tests`:**
  - +352 líneas y 0 borradas en `tests/unit` y `tests/spec`;
  - lo único nuevo en `tests/unit` es el test de 21 líneas en `test_projection_hardening.py`;
  - `tests/spec` no cambia.
- **Producción:** `git diff --stat 9083ded..a252512 -- apps packages` está vacío; no cambia código de producción.

## Gate de CI: pasa

`uv run pytest -q -p no:cacheprovider tests/unit tests/spec --cov --cov-branch --cov-report=term-missing --cov-fail-under=100` dio:

- `4023 passed, 1 skipped in 493.68s`, uno más que con `9083ded`;
- `TOTAL 3646 0 980 0 100.00%`;
- `Required test coverage of 100% reached`, rc=0.

Salida completa: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v10/gate.txt`

## Hallazgo nuevo

### V10-0011-01 (Info, enfoques D y H): una entrada de `_bases` queda sin borrar

- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `apps/edge/src/guardian_edge/projection.py`: `_resolve` (`self._bases[...] = base`), `_store_derived` (`self._bases.pop(event.event_id, None)`) y `_again`;
  - `docs/revisiones/PR-0011/verificador-5.md:120`.
- **Reproducción:** `test_v10_0011_01_no_stale_base_after_the_own_damaged_derived`, marcado `xfail(strict=True)`. Con `--runxfail` falla en `assert {UUID('5d350342…'): UUID('67d96091…')} == {}`. La sonda es `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v10/probe_own.py`.
- **Qué pasa, paso a paso** (es el escenario del enfoque D, el del derivado propio dañado):
  1. Al reiniciar, `_resolve` cuenta como ocupado el candidato 0 dañado. Elige el 1, agrega `derived_id_taken` y guarda `_bases[c1] = base`.
  2. `receive_many` da `CONFLICT`: la secuencia 0 del edge la ocupa la fila dañada.
  3. `process_inbox` aparta esa fila, y `_again` vuelve a resolver y elige el candidato 0, ahora libre.
  4. El store acepta el derivado en el candidato 0 y se hace `pop` de ese ID, no de `c1`.
- **Resultado:**
  - queda `_bases = {c1: base}`;
  - la salud queda en `DEGRADED`, por `derived_id_taken`, aunque el derivado terminó en el candidato 0;
  - el verificador 5 había escrito que las entradas se borran cuando el store acepta el candidato; este caso lo contradice.
- **Impacto:**
  - una entrada de más por cada caso, sin crecimiento sin tope; `_resolve` nunca consulta `_bases` con `c1`, así que no cambia ninguna decisión;
  - el `DEGRADED` va en la dirección segura;
  - no afecta la seguridad física ni hay derivado perdido o duplicado.
- **Corrección propuesta:**
  - en `_store_derived`, cuando `_again` devuelve un `event_id` distinto, hacer `self._bases.pop(event.event_id, None)` del viejo;
  - o bien, que el `pop` del aceptado también borre las entradas que apuntan a la misma base.

## Lo que intenté sin encontrar problema

- **Enfoque C, todos los candidatos ocupados por filas dañadas:** da `derived_id_exhausted` (`FAULT`), la dirección segura. El verificador 8 ya lo había registrado; no lo cuento como hallazgo nuevo.
- **Enfoque D:** el derivado propio dañado tras un kill y el reinicio tras el escenario dan un solo derivado, con el contenido correcto.
- **Enfoque H:**
  - `PR-0011.md` describe bien la corrección de V9-0011-01 ("mata a los dos mutantes (comprobado a mano)" es cierto);
  - `verificador-9.md` cita el commit `d3e8f85`, que en la rama es `1457c12` (un cherry-pick con contenido idéntico). Es una nota menor, no un hallazgo.

## Comandos ejecutados y resultados reales

| Comando | Resultado |
|---|---|
| `pytest --no-cov tests/unit/edge/test_projection_hardening.py -k damaged_inbox_row` | `2 passed` |
| Script de mutantes `scratchpad/v10/mut.py` (9 mutantes, 5 archivos de la proyección) | 8 muertos; `empty_dict` sobrevive (`192 passed`) y es equivalente |
| Gate de CI (arriba) | `4023 passed, 1 skipped`, 100.00 %, rc=0 |
| `pytest --no-cov tests/adversarial/test_verif7_0011.py test_verif8_0011.py test_verif9_0011.py test_verif10_0011.py` | `62 passed, 4 xfailed in 30.59s` |
| `pytest --no-cov --runxfail tests/adversarial/test_verif9_0011.py` | `18 passed` |
| `pytest --no-cov tests/adversarial/test_verif10_0011.py` | `9 passed, 1 xfailed` |
| Lo mismo con `--runxfail` | solo falla V10-0011-01, en su aserción |
| `ruff format` | `1 file left unchanged` |
| `ruff check` | `All checks passed!` |
| `MYPYPATH=tests mypy tests/adversarial/test_verif10_0011.py` | `Success: no issues found in 1 source file` |

## Lo que no revisé

- Mutmut y `tools/perf`, por indicación.
- V7-0011-02 y V8-0011-02, a propósito.

**Hash de mi commit:** `fbbbf95`
