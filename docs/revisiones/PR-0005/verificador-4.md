# Verificador 4 del PR #5: V3-03 y V3-04

Trabajé sobre el working tree sin commit de la rama `feat/sprint-02-retention-budget`. Lo comparé con `git diff` y probé los mutantes en una copia en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v4`. Esa copia tiene su propio `.venv` (`uv sync`), y comprobé que importa la copia y no el repo: `guardian_adapters.sqlite_store.__file__` apunta a `.../scratchpad/v4/packages/...`. No modifiqué nada del repo real.

**Veredictos:**
- **V3-03:** Verificado.
- **V3-04:** Corregido con un hallazgo nuevo (V4-01, baja).

## V3-03: CX-01 sin test de especificación

**Veredicto: Verificado.**

### 1. Las líneas anteriores del archivo no cambiaron

```
$ wc -l antes-v3-03.py.txt tests/spec/test_retention_store_spec.py
  612 docs/revisiones/PR-0005/test_retention_store_spec.antes-v3-03.py.txt
  815 tests/spec/test_retention_store_spec.py
$ head -n 612 tests/spec/test_retention_store_spec.py | diff - antes-v3-03.py.txt && echo PREFIJO_IDENTICO
PREFIJO_IDENTICO
```

- Las líneas 1 a 612 son idénticas a `antes-v3-03`. Todo lo nuevo está agregado en las líneas 613 a 815.
- `antes-v3-03` difiere de HEAD solo en los cambios de CX-02 del especificador anterior (`BY_CLASS_KEYS` con `"compaction"` y el `expected` con `"compaction": 0`). `antes-v3-03` es igual, salvo esos cambios, a `antes-cx02`, que el verificador 3 ya contrastó con HEAD.

### 2. Los tests fallan contra el defecto de CX-01

En la copia apliqué solo el cambio pedido en `_anomaly`, en el desborde con el espacio general lleno:

```
1081c1081
<             conn.execute(_SQL_COUNT_OVERFLOW, (kind, scope))
---
>             conn.execute(_SQL_COUNT_OVERFLOW, (kind, event.device_id))
```

```
E       At index 0 diff: ('event_id_reused', 'rogue-0000', 1) != ('event_id_reused', '*', 300)
E         Left contains 299 more items, first extra item: ('event_id_reused', 'rogue-0001', 1)
E         Differing items:
E         {'anomaly_overflow': 300} != {'anomaly_overflow': 30}
E       At index 0 diff: ('event_id_reused', 'rogue-a', 1) != ('event_id_reused', '*', 3)
FAILED tests/spec/test_retention_store_spec.py::test_cx01_event_id_reused_overflow_has_a_single_star_scope
FAILED tests/spec/test_retention_store_spec.py::test_cx01_rogue_deliveries_do_not_grow_the_database
FAILED tests/spec/test_retention_store_spec.py::test_cx01_star_scope_is_shared_by_every_reused_event_id
3 failed, 2 passed, 35 deselected in 1.86s
```

Sin el mutante pasan los cinco (`5 passed, 35 deselected`). Los dos que pasan con el mutante no buscan ese defecto:
- `..._is_conflict_and_counted` comprueba el estado y el total.
- `..._sequence_reused_keeps_its_device_scope` comprueba que el alcance de `sequence_reused` no cambió.

Probé tres mutantes más para comprobar que esos dos tests no son vacíos:

| Mutante | Resultado |
|---|---|
| B: `scope = _ANY_DEVICE` siempre | 1 failed: `test_cx01_sequence_reused_keeps_its_device_scope` |
| C: con el espacio lleno no se cuenta el desborde (`pass`) | 5 failed (los cinco) |
| D: `scope = event.device_id` siempre, también en el camino con tope | 3 failed (los mismos tres que con el mutante de CX-01) |

Restauré la copia y comprobé que quedó igual al repo con `diff -r packages tests`: `COPIA_IGUAL_AL_REPO`.

### 3. Cada test comprueba lo que dice

| Test | Lo que comprueba |
|---|---|
| `test_cx01_event_id_reused_with_rogue_devices_is_conflict_and_counted` | Comprueba lo que dice: las 300 entregas son `CONFLICT`, `anomaly_overflow()` sube de a 1 en cada entrega, `anomalies()` queda vacía y `used_bytes` no cambia. No distingue el alcance, y su docstring no dice que lo haga. |
| `test_cx01_event_id_reused_overflow_has_a_single_star_scope` | Comprueba lo que dice: queda una sola fila `("event_id_reused", "*", 300)` y ninguna fila `rogue-*`. |
| `test_cx01_rogue_deliveries_do_not_grow_the_database` | Comprueba lo que dice: las filas por tabla son iguales con 30 y con 300 entregas. Contar con `iterdump` es correcto; con el mutante la tabla `anomaly_overflow` pasa de 30 a 300 filas. La cota sobre `devices` (R-18) también la exige, y la implementación la cumple. |
| `test_cx01_star_scope_is_shared_by_every_reused_event_id` | Comprueba lo que dice: tres choques sobre dos `event_id` (uno con el mismo `device_id` del original y otro tipo de evento) quedan en una sola fila `"*"` con `dropped` igual a 3. |
| `test_cx01_sequence_reused_keeps_its_device_scope` | Comprueba lo que dice: hay filas por dispositivo, `(DEVICE, 2)` y `(sim-device-02, 1)`, y ninguna `"*"`. El mutante B lo mata. |

Dos de los tests no comprueban `degraded` explícitamente: `star_scope_is_shared` y `sequence_reused_keeps`. Igual pasan por el camino del espacio lleno, porque los dos exigen `anomalies() == []`. Si hubiera espacio, `door.opened` tiene tope y se guardaría como anomalía.

### 4. La ambigüedad sin test (desborde por el tope de 64 con espacio disponible)

**No es un hueco en la implementación actual.**
- En `sqlite_store.py`, líneas 1079 a 1090, la rama `capped` usa el mismo `scope`. Para `event_id_reused` ese `scope` es `_ANY_DEVICE`.
- El conteo es por `kind` (`_SQL_COUNT_ANOMALIES_KIND`), y el desborde se escribe en `(kind, "*")`.
- Eso ya estaba en HEAD, con `scope = _ANY_DEVICE` en la línea 1086 de HEAD (commit `2bc5f48`, N3 del PR #3).
- Lo cubre el test unitario `test_event_id_reuse_is_capped_whatever_device_the_sender_claims` (`tests/unit/adapters/test_sqlite_store_hardening.py:529`), que exige `[("event_id_reused", "*")]` con 5 `device_id` distintos y tope 2.

El otro camino sin tope (P0 que no es inundación) guarda la anomalía, cobra sus bytes en el bucket `anomalies` y, cuando ya no cabe, cae al desborde `"*"`. Lo acota el presupuesto.

Lo que sigue faltando es un test de **especificación** para ese camino. Es un tema de contrato que tiene que aclarar ian, como recomienda el especificador, y no un defecto.

## V3-04: la compactación nunca sube `used_bytes`

**Veredicto: Corregido con un hallazgo nuevo (V4-01).**

### 1. ¿El latido que arma el test es el mínimo?

**No.** El test usa un latido de 461 B: `heartbeat(0)` con `tenant_id`, `device_id` y `vehicle_id` de un carácter, `NORMAL`, `OFFLINE`, `MAIN`, `HEALTHY`, `config_version=0`, sin `correlation_id` ni `causation_id`.

Según `packages/contracts/schemas/guardian-event.v1.schema.json`, los enums de `payload_heartbeat` admiten valores más cortos:
- `security_state`: `ALERT` (5) es más corto que `NORMAL` (6).
- `connectivity_state`: `ONLINE` (6) es más corto que `OFFLINE` (7).
- `health_state`: `FAULT` (5) es más corto que `HEALTHY` (7).

La regla `allOf` del latido solo restringe `source` a `edge`. Con `schema_version` `"1.0"`, `occurred_at` sin fracción, `sequence`, `clock_uncertainty_ms` y `uptime_s` en 0, el resto ya está al mínimo.

Recorrí las 135 combinaciones de enums (`minhb.py` en el scratchpad):

```
latido del test: 461
minimo por enums: (457, 'ALERT', 'ONLINE', 'MAIN', 'FAULT')
```

La compactación toma todo `device.heartbeat` sin filtrar por estado (`_SQL_HEARTBEATS`), así que ese latido de 457 B también se compacta.

### 2. El primer test falla si `ROW_COST` sube lo suficiente

Probé cada valor con `__pycache__` borrado y `PYTHONDONTWRITEBYTECODE=1`. En un primer intento con 115, el `.pyc` del mutante de 116 quedó viejo: tenía el mismo tamaño y el mismo segundo de mtime. Lo descarté y repetí.

```
== ROW_COST=116
E       assert 461 > (4 * 116)
FAILED tests/unit/adapters/test_sqlite_store_retention.py::test_compaction_never_raises_used_bytes
1 failed, 1 passed
== ROW_COST=115
2 passed
== ROW_COST=114
2 passed
== ROW_COST=100
2 passed
```

**Sí falla, desde `ROW_COST=116`.** Pero con `ROW_COST=115` el test pasa y el invariante ya está roto para un latido válido. Sonda `probe_v4.py`, con un latido aislado seguido de un pánico:

```
ROW_COST=64 latido=461B (NORMAL,OFFLINE,HEALTHY) compactados=1 used 802->597 delta=-205
ROW_COST=64 latido=457B (ALERT,ONLINE,FAULT) compactados=1 used 798->597 delta=-201
ROW_COST=115 latido=461B (NORMAL,OFFLINE,HEALTHY) compactados=1 used 802->801 delta=-1
ROW_COST=115 latido=457B (ALERT,ONLINE,FAULT) compactados=1 used 798->801 delta=+3
```

### 3. El segundo test falla si se quita el cobro de las filas

| Mutante | Resultado |
|---|---|
| E: `add_usage(..., ROW_COST * rows)` → `pass` | `assert 381 == ((876 - 495) + (4 * 64))`, FAILED `test_compacting_one_isolated_heartbeat_frees_space` |
| F: sin cobro ni reembolso (todo el bloque `if rows…elif`) | el mismo fallo |
| G: se cobra una fila menos (`rows - 1`) | `assert 573 == ((876 - 495) + (4 * 64))`, FAILED |

**Sí falla:** la igualdad exacta mata los tres mutantes.

Este test usa el latido por defecto de 495 B, así que no protege el invariante frente a un `ROW_COST` alto (con 116 sigue pasando). Lo que protege es el cobro exacto de las 4 filas, y eso coincide con lo que dice.

## Hallazgos nuevos

| ID | Severidad | Hallazgo |
|---|---|---|
| V4-01 | Baja | `test_compaction_never_raises_used_bytes` no usa el latido mínimo real: 457 B frente a 461 B |

### V4-01 (Baja)

El test dice que arma el "latido mínimo: identificadores de un carácter", pero no minimiza los enums del payload. El latido válido más chico, con `ALERT`, `ONLINE`, `MAIN` y `FAULT`, mide 457 B.

Por eso el guard deja pasar `ROW_COST = 115`. Con ese valor, compactar un latido aislado de 457 B **sube** `used_bytes` en 3 B (lo muestra la sonda), justo el caso que el test dice impedir.

Con `ROW_COST = 64` hoy no hay ningún efecto: el margen es de unos 201 B por latido. Es una debilidad del guard, no del código.

Corrección sugerida, para el autor y no aplicada: armar el latido con los enums más cortos, o calcular el mínimo recorriendo los enums del schema, y exigir `smallest > 4 * ROW_COST` sobre ese valor.

Observación menor: el test es aritmético. La cota de "como mucho 3 filas por latido" que supone no la comprueba ninguna aserción de este test; solo la comprueban indirectamente `test_compaction_charges_the_rows_it_leaves` y el test de 4000 latidos.

## Comandos en el repo real y su salida

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; uv run pytest -q -p no:randomly tests/unit tests/spec --cov --cov-branch --cov-fail-under=100
packages/adapters/src/guardian_adapters/_retention.py       357      0     74      0  100.00%
packages/adapters/src/guardian_adapters/sqlite_store.py     740      0    212      0  100.00%
TOTAL                                                      2197      0    556      0  100.00%
Required test coverage of 100% reached. Total coverage: 100.00%
SKIPPED [1] tests/spec/test_retention_policy_spec.py:203: `total_bytes=None` es válido: sin presupuesto
2760 passed, 1 skipped in 152.98s (0:02:32)
exit=0
```

```
$ uv run ruff check . && uv run ruff format --check .
All checks passed!
193 files already formatted
exit=0
```

## Estado del working tree

Guardé `git status --short` al empezar y al terminar, y los comparé con `diff`: `STATUS_IGUAL`. `git diff --stat` sigue dando `9 files changed, 459 insertions(+), 19 deletions(-)`.

No hice commit ni cambié nada del repo. Los mutantes y las sondas quedaron solo en el scratchpad:
- `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v4`
- `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/minhb.py`
- `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/probe_v4.py`
