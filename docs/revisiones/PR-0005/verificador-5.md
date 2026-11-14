# Verificador 5 del PR #6: CX-03 y V4-01

Verifiqué el working tree de `fix/sprint-02-cx01-cx02`. HEAD es `18b8279` y `origin/main` es `3c60f3a`. No escribí el código ni los tests que se revisan. No modifiqué nada del repo real. Hice las reproducciones con copias que saqué con `git archive` (de `origin/main` y de `HEAD`) y los mutantes en una copia del working tree, todo en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/`. No usé `git worktree`. Los worktrees que muestra `git worktree list` ya estaban antes y no son míos.

## Resumen

- **CX-03:** Corregido con un hallazgo nuevo (V5-01, baja).
- **V4-01:** Verificado. La corrección ya está commiteada en HEAD (`6c6d2fb`), no en el working tree: `git diff` no toca `test_compaction_never_raises_used_bytes`.

## CX-03: cobro inicial de las filas de compactación (migración 5)

**Veredicto: Corregido con un hallazgo nuevo (V5-01).**

### 1. El defecto existe sin la corrección (reproducido)

Usé el script `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/scripts/repro.py` y los módulos de cada árbol por `PYTHONPATH`. Primero creé una base con el código de `origin/main` y compacté las secuencias 0, 2, 4, 6 y 8:

```
compactados: 5
[main] migraciones: [(1, ...), (2, ...), (3, ...), (4, 'retention_budget_flood_compaction')]
[main] usage: [('telemetry', 0)]
[main] filas de compactación: 8  rangos: [(0, 0), (2, 2), (4, 4), (6, 6), (8, 8)]  journal: 0
```

Después copié la base y la abrí con el código de HEAD (`18b8279`, sin el working tree) en tres variantes.

**Variante `odds`: recibir 1, 3, 5, 7 y 9 y compactar.** No hay error, pero el cobro queda corto para siempre. `free_usage` es un `UPDATE` y, como no existe la fila `compaction`, no hace nada:
```
LATEST_VERSION: 4
compact tardíos: 5
final compaction: 0  filas*64: 320  used: 0
```

**Variante `ten_then_odds`: primero el 10 (crea la fila del bucket con 128 B), después los impares.** Viola el `CHECK` y deshace la compactación:
```
compact 10: 1
compact tardíos: EXCEPCIÓN StoreError error de SQLite: IntegrityError
final compaction: 128  filas*64: 640  used: 2603
[después] usage: [('compaction', 128), ('telemetry', 2475)]
[después] filas de compactación: 10  rangos: [(0, 0), (2, 2), (4, 4), (6, 6), (8, 8), (10, 10)]  journal: 5
```

**Variante `fits`, con `RetentionPolicy(1200)`: la admisión dispara la compactación.** La admisión falla:
```
receive 10: accepted used: 497
receive 1: accepted used: 992
receive 3: accepted used: 559
receive 5: accepted used: 1054
receive 7: accepted used: 495
receive 9: accepted used: 990
receive 11: EXCEPCIÓN StoreError: error de SQLite: IntegrityError
final compaction: 0  filas*64: 512  used: 990
```

### 2. Con la corrección (working tree)

Abrí copias de la misma base de `main` con el working tree. No hay errores y el bucket es exactamente filas × 64 en todas las variantes:

```
===== código=wt variante=odds
LATEST_VERSION: 5
budget compaction al abrir: 512 used: 512
compact tardíos: 5
final compaction: 320  filas*64: 320  used: 320
[después] filas de compactación: 5  rangos: [(0, 9)]  journal: 0
===== código=wt variante=ten_then_odds
budget compaction al abrir: 512 used: 512
compact 10: 1
compact tardíos: 5
final compaction: 384  filas*64: 384  used: 384
[después] filas de compactación: 6  rangos: [(0, 10)]  journal: 0
===== código=wt fits total=1200
budget compaction al abrir: 512 used: 512
receive 10: accepted used: 1009
receive 1: accepted used: 1135
...
receive 11: accepted used: 1137
final compaction: 640  filas*64: 640  used: 1137
```

Al abrir, 512 = 8 filas × 64. Con `total=2000` y `total=3000` tampoco hay errores y el bucket queda en 384 = 6 × 64. Después reabrí las bases resultantes y `replay()` termina sin `JournalCorrupted`:
```
wt-odds replay: 0 compaction: 320
wt-ten_then_odds replay: 0 compaction: 384
wt-fits1200 replay: 1 compaction: 640
```

**Una base nueva no queda con nada raro:**
```
vacía: {'critical': 0, ..., 'anomalies': 0, 'compaction': 0} [] [(1,), (2,), (3,), (4,), (5,)]
```
La tabla `usage` queda vacía y se aplican las migraciones 1 a 5. Si una base nueva compacta 0, 2, 4, 6 y 8, queda `('compaction', 512)` = 8 × 64.

**La huella de las migraciones 1 a 4 no cambió.** Es el sha256 del SQL de cada migración. Lo comparé con el valor guardado en la base creada con `main`:
```
main / head / working tree (idénticos en 1-4):
1 inbox_journal_devices_boots        54ddfb73e111adbc2769bedf1f00d767139720921d7b4e6cde902058b874f17d None
2 integrity_anomalies                8dc10e63999670a40acecd408d87ad61f5469e93e9341c7dcae1b7183d3e0f3d None
3 journal_chain_quarantine_overflow  255b7a9714b6e427a56f8911596fccefc5a01adbdd9a48cb80decb4eb074981d _backfill_chain
4 retention_budget_flood_compaction  dd931610df0be4f849c3589c4f533f53f8338bc554211984ff12fd675c422e53 _backfill_usage
working tree además:
5 compaction_usage_backfill          ff6aff58d7bf4b9b88fe4b67d397a4f98fb3efed5bc82842ccb232d096b0a4c6 None
base creada con main (schema_migrations): mismos cuatro sha256.
```
Además, `diff` del bloque `MIGRATIONS` entre `main` y el working tree solo muestra la migración 5 agregada.

**El 64 del SQL coincide con `_retention.ROW_COST`.** `ROW_COST = 64` en `_retention.py:67`. `test_migration_5_is_the_last_and_charges_rows_at_row_cost` exige `f"{ROW_COST} * rows" in fifth.sql`. El mutante 64 → 63 en el SQL lo detecta ese test.

**Los cambios de ADR-0014 §1 son correctos.** Las tablas de la migración 4 que lista ahora (`journal_gaps`, `compacted_ranges`, `flood_quota`, sin la columna `journal.compacted`) coinciden con la base creada por `main`:
```
tablas: [..., 'compacted_ranges', 'compactions', ..., 'flood_quota', ..., 'journal_gaps', ...]
journal: ['position', 'event_id', 'device_id', 'device_epoch', 'sequence', 'event_type', 'priority', 'raw', 'raw_sha256', 'chain']
```

### 3. Mutantes manuales de la migración 5 (en la copia, `tests/unit tests/spec`, `-x`)

```
== mutante: 64 -> 63
FAILED ...::test_migration_5_is_the_last_and_charges_rows_at_row_cost
== mutante: sin journal_gaps
FAILED ...::test_migration_5_charges_compaction_rows_of_an_older_database
== mutante: sin compactions
FAILED ...::test_migration_5_charges_compaction_rows_of_an_older_database
== mutante: rows > 0 -> rows >= 0
2763 passed, 1 skipped in 83.28s
== mutante: sin WHERE
2763 passed, 1 skipped in 82.23s
== mutante: migración 5 sin SQL (SELECT 1)
FAILED tests/unit/adapters/test_mutation_targets.py::test_anomaly_records_the_boot_that_saw_it
```

Los dos mutantes del `WHERE` sobreviven. Su único efecto es que una base sin compactar queda con la fila `('compaction', 0)`. `budget()` no cambia, así que en la práctica son equivalentes. Lo dejo como observación O-2.

### Hallazgo nuevo V5-01 (Baja): la migración 5 falla si el bucket `compaction` ya existe

Una base en la versión 4 creada con el código de la rama (CX-02 sin la migración 5, `6c6d2fb`/`18b8279`) ya tiene la fila `compaction`. El `INSERT` de la migración 5 choca con la `PRIMARY KEY` de `usage` y el store no abre:

```
===== base creada con HEAD (18b8279, CX-02 sin migración 5) y abierta con working tree
[main] usage: [('compaction', 512), ('telemetry', 0)]
LATEST_VERSION: 5
  ...
  File ".../sqlite_store.py", line 1395, in _apply
    raise MigrationError(f"falló la migración {migration.version}") from None
guardian_adapters.sqlite_store.MigrationError: falló la migración 5
[después] migraciones: [(1, ...), (2, ...), (3, ...), (4, ...)]
[después] usage: [('compaction', 512), ('telemetry', 0)]
```

- **Alcance:** solo afecta a bases creadas con código de la rama que nunca llegó a `main`, porque `main` no escribe el bucket `compaction` (`grep` sin resultados en `main`). No hay bases versionadas en el repo (`git ls-files` no muestra `.sqlite` ni `.db`).
- **Por qué es baja:** el fallo es atómico (la versión sigue en 4 y `usage` no cambia) y es seguro, porque la base no se abre en vez de quedar mal cobrada. El costo es la disponibilidad de una base de desarrollo.
- **Qué falta en los tests:** ninguno cubre este estado. El helper `_as_before_migration_5` borra la fila `compaction` antes de simular la base vieja.
- **Posible corrección, para el autor y no aplicada:** fijar el valor con `ON CONFLICT (bucket) DO UPDATE SET bytes = excluded.bytes`, o documentar que las bases de la rama no se migran. Lo decide ian.

### Observaciones (sin severidad)

- **O-1:** el guard `f"{ROW_COST} * rows" in fifth.sql` falla si en el futuro cambia `ROW_COST`. Es útil, pero invita a editar la migración 5, que ya estaría aplicada, y eso daría `MigrationError` en las bases existentes. Lo correcto en ese caso sería una migración nueva. Convendría que el test o el comentario del SQL lo dijeran.
- **O-2:** `test_migration_5_on_a_database_that_never_compacted` solo mira `by_class["compaction"] == 0`. No distingue entre que falte la fila y que la fila valga 0. Son los mutantes de `WHERE` que sobreviven.
- **O-3:** los tests unitarios simulan la base vieja con el código nuevo (borran la fila y la versión 5). Una base real de `main` no queda cubierta por ningún test. La reproducción de arriba sí usa una base real de `main` y coincide con lo que simulan los tests.

## V4-01: latido mínimo real en `test_compaction_never_raises_used_bytes`

**Veredicto: Verificado.**

### El latido del test es de verdad el mínimo válido

Revisé el schema: los `id` siguen `^[a-z0-9][a-z0-9-]{0,62}$` (mínimo 1 carácter), los UUID son fijos de 36 caracteres y `occurred_at` no tiene fracción. `schema_version` es `"1.0"`, el mínimo que admite su patrón. Los enteros admiten 0, `correlation_id` y `causation_id` son opcionales y van omitidos, y el payload no admite propiedades extra.

Recorrí las 135 combinaciones de los cuatro enums con `validate_event` y el tamaño canónico:
```
mínimo por enumeración: (457, ('ALERT', 'ONLINE', 'MAIN', 'FAULT'))
```
`min(enum, key=len)` del test elige justo esa combinación, sin empates en ningún enum, y el test fija `smallest == 457`.

### Falla con `ROW_COST = 115` (mutante en la copia)

```
== original
4 passed, 72 deselected in 0.53s
67:ROW_COST = 115
== mutante ROW_COST=115 (test V4-01)
tests/unit/adapters/test_sqlite_store_retention.py:940: AssertionError
FAILED tests/unit/adapters/test_sqlite_store_retention.py::test_compaction_never_raises_used_bytes
1 failed, 75 deselected in 0.54s
== mutante ROW_COST=114 (frontera)
1 passed, 75 deselected in 0.48s
67:ROW_COST = 64
```

La frontera es correcta: 4 × 114 = 456 < 457 pasa y 4 × 115 = 460 > 457 falla. La copia volvió a 64 después del mutante, y `cmp` confirma que `sqlite_store.py` de la copia es idéntico al del repo después de los mutantes de CX-03.

## Comandos en el repo real y su salida

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; uv run pytest -q -p no:randomly tests/unit tests/spec --cov --cov-branch --cov-fail-under=100
packages/adapters/src/guardian_adapters/_retention.py       357      0     74      0  100.00%
packages/adapters/src/guardian_adapters/sqlite_store.py     740      0    212      0  100.00%
...
TOTAL                                                      2197      0    556      0  100.00%
Required test coverage of 100% reached. Total coverage: 100.00%
SKIPPED [1] tests/spec/test_retention_policy_spec.py:203: `total_bytes=None` es válido: sin presupuesto
2763 passed, 1 skipped in 153.93s (0:02:33)
exit=0

$ uv run ruff check . && uv run ruff format --check .
All checks passed!
194 files already formatted
exit=0
```

No corrí mutmut. Los mutantes de este informe son manuales y van en la copia.

## Estado final del repo

```
$ git status --short | diff - status_before.txt && echo STATUS_IGUAL
STATUS_IGUAL
$ git diff | sha256sum
ee223d3b462ca12c0944d9b3d17673061270aab4a3f764da4b3814ba0f9cdfcf  -   (igual que al empezar)
```

El working tree sigue con los mismos cuatro archivos modificados (`0014-journal-sqlite.md`, `SPRINT-02-PLAN.md`, `sqlite_store.py`, `test_sqlite_store_retention.py`) y no hice commits. Las reproducciones con sus bases, el script y la copia del working tree con sus mutantes quedan en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v5`, `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/scripts` y `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/mut`.

## Tabla de hallazgos

| ID | Severidad | Estado | Resumen |
|---|---|---|---|
| CX-03 | (del revisor) | Corregido con un hallazgo nuevo | La migración 5 cobra filas × 64 en bases de `main`. Se eliminan el `IntegrityError` y el cobro corto. |
| V4-01 | Baja | Verificado | El latido es el mínimo real (457 B). El test falla con `ROW_COST = 115`. |
| V5-01 | Baja | Nuevo, abierto | La migración 5 da `MigrationError` en una base v4 de la rama que ya tiene el bucket `compaction`. |
