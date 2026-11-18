# Verificación del PR-0011 (Sprint 3, PR B): verificador 9

**Resumen:** los dos hallazgos que me tocaban están VERIFICADOS y ningún test se debilitó. Encontré un problema nuevo, V9-0011-01 (Baja): dos mutantes del `except JournalCorrupted` de `_resolve` pasan todos los tests de `tests/unit` y `tests/spec`.

- **Worktree:** `/tmp/claude-0/verif-0011i`, rama `verif/0011i`. No hice push.
- **Commit revisado:** `9083ded`. No toqué código de producción ni los tests que ya existían.
- **Mi commit:** **`d3e8f85`** test(adversarial): verificador 9 de las correcciones del PR-0011. Agrega un solo archivo nuevo, `tests/adversarial/test_verif9_0011.py`, de 340 líneas.
- **Entorno:** antes de cada `uv` corrí `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`. No corrí mutación ni `tools/perf`.
- **Comparación con código anterior:** extraje `be1aec4` y `9e392ff` (`apps/edge/src` y `packages`) con `git archive` en `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v9/old_<hash>`. Corrí con `PYTHONPATH` apuntando ahí y comprobé que se cargan esos `reducer.py` y `projection.py`.

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| V8-0011-01 | **VERIFICADO** | Detalle abajo. |
| V8-0011-03 | **VERIFICADO** | Detalle abajo. Queda el residual V9-0011-01. |

### V8-0011-01

**Ya no hay `OverflowError`:**
- `test_v8_0011_01_maintenance_near_year_1_does_not_overflow` pasa sin `xfail`.
- La sonda `probe_year1_old.py` (un `maintenance.window_opened` en 0001-01-01T00:00Z) da `OverflowError date value out of range` con `be1aec4` y `ok` con `9083ded`.

**Lejos del borde el resultado no cambia:**
- La sonda `probe_maint_eq.py` hashea el estado y las decisiones de cada paso. Usé 6 semillas, con 400 secuencias de mantenimiento cada una, en tres zonas:
  - 2026;
  - 0001-01-03 y 0001-01-02 más 1 µs, donde la versión vieja todavía no desborda;
  - 9999-12-29.
- Cada semilla agrega 4000 llamadas directas a `_fits` y `_cap_grant`. En total son unos 57 000 eventos.
- `be1aec4` y `9083ded` dan los mismos hashes en todas las semillas.

**Tests que lo fijan:**
- `test_verif9_cap_matches_be1aec4_away_from_the_floor`: 4 instantes × 1500 casos. Compara `_fits`, `_cap_grant` y `_recent_grants` con una copia literal de la versión de `be1aec4`, también en el borde exacto `START_OF_TIME + 3 días`.
- `test_verif9_maintenance_from_year_1_matches_the_shifted_timeline`: 8 semillas de 40 eventos. Desde 0001-01-01T00:00Z, las ventanas, las concesiones y las decisiones relativas a la base son iguales a las de la misma secuencia corrida en 2026. Saturar en el piso no pierde ningún periodo de 24 h.
- Por qué es así: un periodo que empezaría antes de `START_OF_TIME` está contenido en `[START, START+24h)`, y `START` entra en `starts` justo cuando `t - 24h` satura.

**No queda otra aritmética de fechas sin saturar:**
- En `guardian_domain`, las restas que quedan son diferencias entre instantes (`t - e.at`, `run.t - s.recovery_since`, `run.t - max(...)`, `seen - at`, `until - t`). No desbordan.
- `_cap_grant` suma como mucho `until - t`. El resto de las sumas usa `saturating_add`. `clock.advance` captura el `OverflowError`.
- `guardian_edge/projection.py` no usa `timedelta`.
- Una sonda con eventos variados desde el año 1 y desde el 9999, más `next_deadline`, no dio ningún `OverflowError`.

**Cobertura:** `reducer.py` y `state.py` quedan al 100 % de líneas y ramas en el gate.

### V8-0011-03

**El test unitario sí llega a la fila dañada.** Lo comprobé de tres formas:
- Con cobertura (`pytest tests/unit/edge/test_projection_hardening.py -k damaged_inbox_row_on_a_later --cov=guardian_edge.projection --cov-branch`), la línea 723 ya no aparece entre las no cubiertas.
- Con un espía, `test_verif9_unit_scenario_of_v7_01_reaches_the_damaged_row`: `event_json` lanza `JournalCorrupted` en el candidato 1 y el `except` lo toma.
- El test falla con el código de `9e392ff` y con un mutante en el que el `except` relanza (`raise`). Antes pasaba igual con el código viejo.

**El gate de CI pasa:** `uv run pytest -q -p no:cacheprovider tests/unit tests/spec --cov --cov-branch --cov-report=term-missing --cov-fail-under=100` da `4022 passed, 1 skipped in 479.11s`, `TOTAL 3646 0 980 0 100.00%`, `Required test coverage of 100% reached`, rc=0.

**Sobre `test_v8_0011_03_unit_test_of_v7_01_reaches_the_damaged_row` (sigue `xfail`): coincido con el autor, ningún código correcto puede hacerlo pasar.**
- Repite el escenario viejo: la fila dañada llega antes de `_put`, y el `process_inbox` de `_put` la aparta a cuarentena antes de `catch_up`, como debe.
- Para que `event_json` lanzara sobre ese ID, una fila en cuarentena tendría que seguir leyéndose como dañada. Eso contradice V6-0011-02: el ID queda libre tras la cuarentena.
- Su objetivo (que el test unitario llegue a la fila) ya lo cubren mi test con espía y el gate al 100 %.
- Recomiendo que ian lo declare inválido. Yo no lo marco.

## Integridad de los tests: no se debilitó ninguno

- `diff docs/revisiones/PR-0011/test_verif8_0011.original.py.txt tests/adversarial/test_verif8_0011.py`: solo falta el bloque `xfail` de V8-0011-01 (líneas 296–303 del original).
- `git show b2c4168:tests/adversarial/test_verif8_0011.py | diff - <original>`: sin diferencias; la copia original es fiel.
- `git diff --stat be1aec4..9083ded -- tests`: +504 y −2 líneas.
  - Las únicas dos líneas borradas son `live = LiveProjection(...)` y `_put(store, _tamper(eid=1))`, que se movieron arriba en el test unitario del autor. Las aserciones no cambian.
  - `tests/spec` no cambia (0 líneas).
  - `test_reducer.py` agrega dos tests. `test_maintenance_cap_near_year_1_does_not_overflow` falla con `be1aec4` y comprueba el recorte a 4 h (total de 12 h).
- `--runxfail` sobre `test_verif8_0011.py`: solo fallan V8-0011-02 y V8-0011-03 (`2 failed, 27 passed`).

## Hallazgo nuevo

### V9-0011-01 (Baja, enfoque H): los mutantes del `except JournalCorrupted` de `_resolve` sobreviven a todo `tests/unit` y `tests/spec`

- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `apps/edge/src/guardian_edge/projection.py:720-723`;
  - `tests/unit/edge/test_projection_hardening.py::test_a_damaged_inbox_row_on_a_later_candidate_counts_as_taken`.
- **Causa:**
  - El test corregido pone la fila dañada en el candidato **1**, con el 0 libre. Como `free` ya quedó en el candidato 0, ahí el `except` no decide nada.
  - La propiedad que dice su nombre ("cuenta como ocupada") solo se ve con la fila dañada en el candidato **0**.
  - Ningún test de `tests/unit` ni `tests/spec` arma ese caso. Solo lo hacen tests adversariales, que no entran en la selección de mutmut (`pyproject.toml`: `pytest_add_cli_args_test_selection = ["tests/unit", "tests/spec"]`).
- **Reproducción:**
  - Mutante `continue` → `break`, el que genera mutmut: `tests/unit tests/spec` completos dan `4022 passed, 1 skipped in 261.42s`. Sobrevive.
  - Mutantes `break` y `existing = None` (la fila dañada cuenta como libre) contra los cinco archivos de tests de la proyección: `191 passed` en los dos.
  - `test_v9_0011_01_unit_tests_kill_the_except_mutants[break|free]` está marcado `xfail(strict=True)`. Con `--runxfail` falla en `AssertionError: el mutante 'break' del except de _resolve sobrevive a los tests de la proyección: 191 passed`, y lo mismo con `'free'`.
  - Control del arnés, que pasa: `test_verif9_a_damaged_candidate_0_kills_the_except_mutants[...]`. El test del verificador 8 con la fila en el candidato 0 sí mata a los dos mutantes.
- **Impacto:**
  - Puede dejar un mutante vivo en G08 sobre `projection.py`.
  - Si alguien cambia el `continue`, ningún test de CI fuera de `tests/adversarial` detecta que una fila dañada pasa a contar como libre: el derivado iría a un ID que todavía está ocupado.
  - No afecta la seguridad física.
- **Corrección propuesta:** un test unitario nuevo con la fila dañada en el candidato 0 que siga en el inbox al resolver: `receive(cause)`, `receive(squatter con el ID del candidato 0)`, `process_inbox(limit=1)`, dañar la fila y `catch_up`. Debe afirmar que:
  - el derivado queda en el candidato 1;
  - `reasons == ("derived_id_taken",)`;
  - la fila va a cuarentena.

  Es el escenario de `test_verif8_v7_01_damaged_squatter_on_candidate_0_live`.

## Lo que intenté sin encontrar problema

- **Enfoque B:** `saturating_sub` solo se usa con `_DAY` positivo. Las comparaciones entre instantes con zona funcionan igual con el piso `START_OF_TIME` UTC. Ninguna concesión tiene `until == START`, porque `start < until`. `_recent_grants` da lo mismo.
- **Enfoque C:** los bordes exactos `START + 24h` y `START + 24h ± 1 µs` dan lo mismo que la resta normal. El instante `START + 3 días` es el borde justo de la versión vieja. El año 9999 no cambia.

## Lo que no pude revisar

- Mutación y `tools/perf`, por indicación.
- V7-0011-02 y V8-0011-02, a propósito.

## Comandos ejecutados y resultados reales

| Comando | Resultado |
|---|---|
| Gate de CI (arriba) | 100.00 %, rc=0 |
| `pytest --no-cov tests/adversarial/test_verif7_0011.py test_verif8_0011.py test_verif9_0011.py` | `51 passed, 5 xfailed in 37.31s` |
| `pytest --no-cov --runxfail tests/adversarial/test_verif9_0011.py` | `2 failed, 16 passed`: solo los dos de V9-0011-01 |
| `ruff format` | `1 file left unchanged` |
| `ruff check` | `All checks passed!` |
| `MYPYPATH=tests mypy tests/adversarial/test_verif9_0011.py` | `Success: no issues found in 1 source file` |

## Archivos

- `/tmp/claude-0/verif-0011i/tests/adversarial/test_verif9_0011.py`, en el commit `d3e8f85`.
- Salida del gate: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v9/gate.txt`
- Corrida de `tests/unit tests/spec` con el mutante `break`: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v9/mut_break.txt`
- Sondas:
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v9/probes/probe_maint_eq.py`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v9/probes/probe_year1_old.py`
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v9/probes/probe_year1_all.py`
