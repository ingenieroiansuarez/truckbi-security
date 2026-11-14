# Verificador 8 (V7-01, V7-02, V7-03, V6-01 y V3-01)

Soy verificador independiente. No escribí la corrección, ni los tests del especificador, ni los hallazgos. Revisé la rama `fix/sprint-02-v3-01-degraded` con sus cambios sin commit:

- `git diff`: `docs/arquitectura/adr/0014-journal-sqlite.md`, `docs/mantenimiento/RUNNER_LOCAL.md`, `docs/sprints/SPRINT-02-PLAN.md`, `docs/sprints/SPRINT-02.md`, `packages/adapters/src/guardian_adapters/_retention.py`, `packages/adapters/src/guardian_adapters/sqlite_store.py` y `tests/unit/adapters/test_sqlite_store_retention.py`.
- Archivos nuevos: `tests/spec/test_retention_saturation_spec.py`, los informes `especificador-ronda-6/7/8.md` y `verificador-6/7.md`, y las copias `test_retention_saturation_spec.antes-v6-01.py.txt` y `.antes-v7-01.py.txt`.
- `RUNNER_LOCAL.md` (guardia de `main`, `gh`) no tiene que ver con esta corrección. No lo revisé.

El contrato es SPRINT-02-PLAN §5.5, punto `budget().degraded`, sub-punto "saturado" (líneas 269 a 280).

Antes y después de trabajar comprobé con `md5sum` que el código de producción y los tests no cambiaron. No modifiqué código de producción ni tests del repo, no toqué `mutants/` y no corrí mutmut. Mis archivos están en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v8/`:

- `always/`: copia del working tree con la regla de la ronda 7 reconstruida.
- `work/`: copia para la mutación manual. Archivos `mutate8.py` y `mutate8.out`.
- `test_v8_repro.py` (20 casos) y `steady.py`.
- `diff_cmp8.py`, `run_all8.sh`, `diff_results8.txt` y `out/`: prueba diferencial contra HEAD.

HEAD (`02407a0`) es igual a `origin/main`. Comparé contra HEAD, igual que el verificador 7. La copia `v7/head/` coincide con `git show HEAD:` en `_retention.py`, `sqlite_store.py` y `retention.py` (md5).

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V7-01 (Media) | **VERIFICADO** |
| V7-02 (Baja) | **VERIFICADO** |
| V7-03 (Baja) | **VERIFICADO** en los tres puntos que nombra. La corrección de V7-01 deja tres frases nuevas desactualizadas (V8-03) |
| V6-01 (Media) | **VERIFICADO** |
| V3-01 (Media) | **VERIFICADO** |
| `docs/revisiones/PR-0005.md` | **PENDIENTE**: todavía no se consolidó. Las líneas 12, 22, 61 y 76 siguen con V3-01 "Abierto, decide ian" y no nombran V6-01, V7-01 a V7-03 ni V8 |

| Nuevo | Severidad | Veredicto | Resumen |
|---|---|---|---|
| V8-01 | Baja | CONFIRMADO | La saturación no tiene en cuenta lo que liberaría la compactación. `degraded` da `True` aunque un reintento del evento rechazado entraría. Después de un solo rechazo, la marca parpadea durante toda la vida de la base mientras todo entra: 13 de 400 pasos, contra 0 en HEAD |
| V8-02 | Baja | CONFIRMADO | La cláusula "o si el guardado ya cabe" no se alcanza desde el store (S-15). Lo guardado es el máximo de todos los rechazos y nunca baja. El único test que la mata parte de un estado que el store no produce |
| V8-03 | Baja | CONFIRMADO | ADR-0014, el docstring de `BudgetState` y un comentario de `budget()` siguen diciendo "el último `REFUSED`" |

## Comprobaciones comunes

### Suite, cobertura, lint, tipos y carga

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS
$ uv run pytest -q -p no:randomly -p no:cacheprovider --no-cov tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
126 passed in 16.72s

$ uv run pytest -q --cov --cov-report=term-missing --ignore=tests/load -p no:cacheprovider
packages/adapters/src/guardian_adapters/_retention.py       372      0     76      0  100.00%
packages/adapters/src/guardian_adapters/sqlite_store.py     740      0    212      0  100.00%
TOTAL                                                      2212      0    558      0  100.00%
Required test coverage of 100.0% reached. Total coverage: 100.00%
SKIPPED [1] tests/spec/test_retention_policy_spec.py:203: `total_bytes=None` es válido: sin presupuesto
XFAIL tests/adversarial/test_adv_0005_cde.py::test_adv0005_51_forged_compaction_hides_a_panic_without_trace - ADV-0005-51 / R23 ...
3119 passed, 1 skipped, 1 xfailed in 374.38s (0:06:14)
exit=0

$ uptime → load average: 0.67, 1.78, 1.78
$ uv run pytest -q -p no:cacheprovider --no-cov tests/load
14 passed in 92.58s (0:01:32)

$ uv run ruff check packages tests          → All checks passed!
$ uv run ruff format --check packages tests → 91 files already formatted
$ uv run mypy                               → Success: no issues found in 20 source files
$ uv run lint-imports                       → Contracts: 4 kept, 0 broken.
```

El `skip` y el `xfail` ya estaban antes, en archivos que esta rama no toca.

### No se debilitó ningún test

**Contra HEAD:** `git diff HEAD --stat -- tests/` da `test_sqlite_store_retention.py | 157 +++`, y `git diff HEAD -- tests/ | grep -c "^-[^-]"` da `0`. No se borró ninguna línea de tests con commit.

**Spec contra su versión anterior.** Corrí `diff test_retention_saturation_spec.antes-v7-01.py.txt tests/spec/test_retention_saturation_spec.py`. Primero confirmé que la copia `.antes-v7-01` es idéntica al spec de `v7/work/`, el que corrió el verificador 7: `diff` no da diferencias.

| Antes | Ahora | Juicio |
|---|---|---|
| `test_the_newest_refusal_replaces_the_previous_one[big_last]` | `test_the_biggest_refusal_that_does_not_fit_is_kept[big_last]` | `used_bytes < general` y `degraded is True` pasan a `_assert_saturated`, que comprueba eso y además que no haya ventanas con agregados. Se agrega que el grande vuelve a salir `REFUSED`. **Más estricto** |
| `...[small_last]` | `...[small_last]` | `degraded is False` pasa a saturado. **Lo cambia el contrato** (V7-01). `used_bytes < general` se mantiene dentro de `_assert_saturated` |
| `test_refusal_bigger_than_the_whole_class_stays_until_replaced` | `..._whole_limit_marks_while_the_budget_is_short` | Las aperturas 1 a 3 no cambian. En la 4, `False` pasa a saturado (la puerta no reemplaza al latido), y se mantiene `used + door == general`. **Lo cambia el contrato** (C2). Se agrega la apertura 5, que exige `False` cuando el presupuesto alcanza justo (C7). Solo se borró un comentario |
| Docstring del módulo | Cambiado | C2, C3, C3b, C5 y C7 coinciden con §5.5 |
| Los otros 30 casos | Sin cambios | `diff` no muestra otras líneas cambiadas |

Los tests nuevos son 8 casos: `a_bigger_refusal_replaces...`, `a_kept_refusal_marks_again...`, `own_small_refusal...`, `a_p0_refusal_does_not_overwrite...` ×2, `protected_and_critical...` ×2 y `without_a_budget...`. En total, 41 casos.

**Tests unitarios contra la ronda 7** (`v7/work/tests/unit/...`, que el verificador 7 dejó intacto):

- `test_saturation_uses_the_limit_of_the_refused_class`:
  - Antes compartía una conexión entre las cinco clases y probaba `used = first_over − 2 → False` y `first_over − 1 → True`, con `size = 1` y `first_over = limit + 1`.
  - Ahora usa una conexión por clase y prueba `limit − 1 → False` y `limit → True`. Son los mismos bordes.
  - `refused == len(cases)` pasa a `refused == 1` por conexión, que es equivalente.
  - `_saturated(..., 0) is False` y el caso sin presupuesto se mantienen, ahora dentro del bucle, así que se comprueban cinco veces.
  - Juicio: **equivalente**. El cambio era necesario, porque ahora hay un rechazo guardado por límite.
- Se agregan `test_small_refusal_does_not_hide_a_bigger_one_that_still_does_not_fit` y `test_external_refusal_between_open_and_merge_keeps_saturation`. El resto es idéntico.

No encontré ninguna aserción que siga valiendo y se haya debilitado.

### Los tests nuevos fallan con la regla de la ronda 7 ("cada `REFUSED` reemplaza siempre al guardado")

El especificador no pudo correr esta prueba. Reconstruí la regla de dos maneras:

1. **`v8/always/`**: copia del working tree actual con un solo cambio en `count_refused`. Así queda aislada la regla de reemplazo:
   ```
   -    if size > stored or not _short(policy, limit_cls, used(conn), stored):
   +    if True:  # V8: regla de la ronda 7, cada REFUSED reemplaza siempre
   ```
2. **`v7/work/`**: la implementación literal de la ronda 7, con un solo registro (tamaño y clase) y reemplazo siempre. Comprobé con `diff _retention.bak work/.../_retention.py` que no quedó ningún mutante.

```
$ PYTHONPATH=v8/always/packages/... python -B -m pytest -q -p no:randomly --no-cov tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
FAILED tests/spec/test_retention_saturation_spec.py::test_the_biggest_refusal_that_does_not_fit_is_kept[small_last]
FAILED tests/spec/test_retention_saturation_spec.py::test_own_small_refusal_does_not_cover_the_heartbeat_refusal
FAILED tests/spec/test_retention_saturation_spec.py::test_refusal_bigger_than_the_whole_limit_marks_while_the_budget_is_short
FAILED tests/unit/adapters/test_sqlite_store_retention.py::test_small_refusal_does_not_hide_a_bigger_one_that_still_does_not_fit
FAILED tests/unit/adapters/test_sqlite_store_retention.py::test_external_refusal_between_open_and_merge_keeps_saturation
5 failed, 121 passed in 17.03s

$ PYTHONPATH=v7/work/packages/... (la ronda 7 literal)
FAILED ...spec...::test_the_biggest_refusal_that_does_not_fit_is_kept[small_last]
FAILED ...spec...::test_own_small_refusal_does_not_cover_the_heartbeat_refusal
FAILED ...spec...::test_a_p0_refusal_does_not_overwrite_the_general_one[p0_first]
FAILED ...spec...::test_a_p0_refusal_does_not_overwrite_the_general_one[general_first]
FAILED ...spec...::test_protected_and_critical_refusals_are_kept_apart[critical_first]
FAILED ...spec...::test_protected_and_critical_refusals_are_kept_apart[protected_first]
FAILED ...spec...::test_refusal_bigger_than_the_whole_limit_marks_while_the_budget_is_short
FAILED ...unit...::test_saturation_uses_the_limit_of_the_refused_class
FAILED ...unit...::test_small_refusal_does_not_hide_a_bigger_one_that_still_does_not_fit
FAILED ...unit...::test_external_refusal_between_open_and_merge_keeps_saturation
10 failed, 116 passed in 17.76s
```

El test de V7-01 del spec falla por la razón correcta. Con `always/`, en la línea 578, justo después de fundir los rangos, da `degraded=False` con `refused=2, aggregated=3`:

```
tests/spec/test_retention_saturation_spec.py:578:
E       AssertionError: assert False is True
E        +  where False = BudgetState(... 'context': 384, ... 'compaction': 0}), refused=2, aggregated=3, degraded=False, ...).degraded
```

`small_last` falla en la línea 392 con `degraded=False`. Queda demostrado lo que el especificador solo pudo deducir: sus tests de V7-01 detectan la regla vieja, y lo mismo pasa con la separación por límite.

### La corrección no cambia qué se guarda ni qué se rechaza: prueba diferencial contra HEAD

Reusé el generador del verificador 7 (`v7/diff_run7.py`) sin cambios. Mezcla latidos, ignición, GNSS, `identity.failed`, `tamper.detected`, pánico y configuración, con huecos y reúso de secuencias, re-entregas, `process_inbox`, `compact_heartbeats`, saltos de reloj y reaperturas. Escribí un comparador nuevo, `diff_cmp8.py`. Exige que todo menos `degraded` coincida paso a paso con HEAD: estado, `used_bytes`, `by_class`, `refused`, `aggregated`, `ranges_dropped`, inbox, journal y `replay()`. Para `degraded` exige `degraded_nuevo == degraded_HEAD or saturado`. `saturado` sale del modelo de la ronda 8:

- hay un rechazo guardado por límite;
- un `REFUSED` lo reemplaza si es más grande o si el guardado ya cabe;
- un agregado guarda 64 B en el espacio general;
- está saturado si algún rechazo guardado sigue sin caber.

```
$ bash v8/run_all8.sh   (60 semillas con general 1500/3000/6000 B y 400 pasos; 30 con 8000/20000/40000 B y 600 pasos)
90 líneas "OK"; desajustes: 0
pasos 42000; nuevo=True/HEAD=False 1834; HEAD=True/nuevo=False 0
recibos: accepted 2719, refused 30105, aggregated 1333, conflict 283, duplicate 33, re-entregas 1645
```

**No hubo ni una diferencia con HEAD en lo que se guarda, se rechaza o se cobra.** La corrección nunca apaga un `degraded` que HEAD encendía, y coincide con el modelo del contrato en los dos sentidos en los 42 000 pasos.

### Mutación manual de las líneas nuevas

Usé `v8/mutate8.py` sobre la copia `v8/work/`, nunca sobre el repo, con los tests del spec y los unitarios de retención:

```
M1 _short sin size>0                  -> MATADO (unit test_saturation_uses_the_limit_of_the_refused_class)
M2 _short > a >=                      -> MATADO (spec test_a_bigger_refusal_replaces_a_kept_one_that_already_fits)
M3 _short limit None satura           -> MATADO (spec: ERROR)
M4 size >= stored                     -> VIVO (equivalente: con tamaños iguales escribe el mismo valor; S-17)
M5 sin 'o si el guardado ya cabe'     -> MATADO (unit test_small_refusal_does_not_hide_...; ver V8-02)
M6 solo 'si el guardado ya cabe'      -> MATADO (spec ..._is_kept[big_last])
M7 reemplaza siempre (ronda 7)        -> MATADO (spec ..._is_kept[small_last])
M8 nunca reemplaza                    -> MATADO (spec test_endless_heartbeats_...)
M9 used(conn) -> 0 en el reemplazo    -> MATADO (spec ..._is_kept[small_last])
M10 TELEMETRY con su propio límite    -> MATADO
M11 FLOOD a PROTECTED                 -> MATADO
M12 PROTECTED comparte CRITICAL       -> MATADO
M13 CRITICAL comparte PROTECTED       -> MATADO
M14 _LIMITS sin CRITICAL              -> MATADO
M15 _LIMITS sin PROTECTED             -> MATADO
M16 _LIMITS sin CONTEXT               -> MATADO
M17 any -> all                        -> MATADO
M18 budget ignora saturado            -> MATADO
M19 SET conserva el primero           -> MATADO
M20 SET acumula                       -> MATADO
M21 guarda size+1                     -> MATADO
M22 guarda size-1                     -> MATADO
M23 agregado mide JSON                -> MATADO
M24 evento siempre general            -> MATADO
M25 refused no suma                   -> MATADO
M26 nombre por clase, no por límite   -> MATADO
```

Resultado: 25 de 26 matados. M4 es equivalente. M5 solo lo mata un test unitario que llama a `count_refused` en un estado que el store nunca produce (V8-02). Desde la API del store, M5 también es equivalente.

## V7-01: VERIFICADO

```
$ uv run pytest ... v7/test_v7_repro.py -k "v7_01 or none_budget" -s
tras cada ciclo: [(763, True), (763, True), (763, True), (763, True), (763, True)] base 763 general 863
2 passed
```

La reproducción original del verificador 7 pasa sin cambios: después de cada ciclo, `used_bytes` vuelve a la base y `degraded` sigue en `True`. La cubren el spec `test_own_small_refusal_does_not_cover_the_heartbeat_refusal` y el unitario `test_external_refusal_between_open_and_merge_keeps_saturation`, que fallan con la regla de la ronda 7.

También intenté romper la corrección con variantes de V7-01 (`v8/test_v8_repro.py::test_external_emitter_cannot_shrink_the_kept_refusal`):

- abrir 99 rangos;
- 20 rechazos propios desde dispositivos nuevos;
- fundir los rangos uno a uno, con un rechazo propio en cada paso;
- llamar a `budget()` después de cada evento.

En ningún paso hubo `degraded=False` con `used + latido > general` (`bad []`).

Cuál es el motivo de fondo: el emisor externo solo produce `REFUSED` de 64 B. Las filas de un agregado, y un `identity.failed` o un `tamper.detected` que no cabe uno a uno, se van a la agregación y nunca salen `REFUSED` por su JSON. Como lo guardado es el máximo (V8-02), un rechazo de 64 B nunca reemplaza al de un latido.

## V7-02: VERIFICADO

La corrección quitó el registro de clase. Ahora hay una fila por límite, `refused_bytes_{context,protected,critical}`, y la clase sale del código (`_LIMIT_OF[cls]`, con `cls` de `retention_class_of`), nunca de la base. Ya no existe la búsqueda `_RANK_CLASS[rank]` que lanzaba el `KeyError`. `v8/test_v8_repro.py` lo comprueba:

```
ronda 7 corrupta -> True 1          (filas last_refused_class=4 y last_refused_bytes=999999: se ignoran)
valor 0 -> False refused True (2, 495, 0, 0)
valor 1 -> False refused True (2, 495, 1, 1)
valor 2147483648 -> True refused True (...)
valor 4611686018427387904 -> True refused True (...)
valor 9223372036854775807 -> True refused True (...)
'abc' -> cannot store TEXT value in INTEGER column totals.value
-1    -> CHECK constraint failed: value >= 0
1.5   -> cannot store REAL value in INTEGER column totals.value
NULL  -> NOT NULL constraint failed: totals.value
x'00' -> cannot store BLOB value in INTEGER column totals.value
```

- `totals` es `STRICT` y tiene `CHECK (value >= 0)`, así que una base corrupta solo puede guardar enteros de 0 a 2^63−1. Con cualquiera de esos valores, `budget()` funciona sin excepción.
- Un valor enorme deja `degraded=True` para siempre, en la dirección segura.
- Con `0` la marca se apaga hasta el próximo `REFUSED`, que la vuelve a encender. Lo puede hacer quien escribe la base, y eso es R23, aceptado.
- Las filas desconocidas (`refused_bytes_flood`, `refused_bytes_x`) se ignoran.

V7-02 proponía también un test. Para el `KeyError` ya no hace falta, porque desapareció el camino que lo producía. No hay ningún test en el repo para un valor enorme o 0 en `refused_bytes_*`. Lo dejo como sugerencia, no como hallazgo.

## V7-03: VERIFICADO (sus tres puntos)

- **"o la expiración":** quitada. `grep -rn -i "expira" docs packages tests/spec` solo la encuentra en informes y en copias `.antes-*`.
- **Docstring de `total()`:** ahora dice "los contadores monótonos (`aggregated`, `refused`) o el tamaño de un rechazo guardado". Es correcto.
- **C7:** el plan (línea 280) y el docstring del spec dicen igual "mientras el presupuesto no alcance para ese evento". Lo cubre la apertura 5 de `test_refusal_bigger_than_the_whole_limit_...`.
- **"Un emisor externo no puede apagarla"** (SPRINT-02.md:57 y PLAN:273/275): ahora es cierto (ver V7-01).

Lo que queda desactualizado lo trae la corrección nueva y va como V8-03.

## V6-01: VERIFICADO

```
$ uv run pytest ... v6/test_v6_repro.py -s
tras cada par: [(763, True), (763, True), (763, True)] ... base 763
FAILED ::test_crash_before_commit_of_clearing_accept_keeps_mark
FAILED ::test_reopen_with_bigger_budget_stays_degraded
FAILED ::test_s02_summary_from_window_close_does_not_clear
3 failed, 8 passed in 3.51s
```

La reproducción de V6-01 (`test_external_aggregates_keep_degraded_false_while_heartbeats_are_refused`) pasa. Las tres que fallan son las mismas que el verificador 7 explicó: esperan la regla de la ronda 5, que el contrato invirtió (un `ACCEPTED` ya no limpia, y subir el presupuesto o compactar sí). Con V7-01 cerrado, el impacto que V7 dejó abierto también queda cerrado: el mismo emisor externo ya no apaga la marca con un evento más por ciclo.

## V3-01: VERIFICADO

```
$ uv run pytest ... v6/test_v6_repro.py -k original -s
primer REFUSED (276, 19328, True) final 19328 724 True
```

Son los datos de V3-01: `RetentionPolicy(19800, heartbeat_window_s=60)` y 1000 latidos. El primer `REFUSED` llega en el latido 276, con `used=19328 < 19800`, y ya da `degraded=True`. Sigue en `True` en todos los `REFUSED` y al reabrir. Pasan el test del autor `test_compaction_rows_that_starve_heartbeats_degrade` y el del especificador `test_endless_heartbeats_end_refused_and_degraded_below_the_limit`. Los dos mueren con M18.

**Fallos a mitad de transacción** (`v8/test_v8_repro.py`, todos pasan):

| Test | Escenario | Resultado |
|---|---|---|
| `test_crash_before_commit_keeps_the_previous_record` | Saturado por un latido (495 B). Un `REFUSED` más grande muere en `before_commit` | `totals` queda en `(refused=1, context=495, 0, 0)` y `degraded=True` al reabrir |
| `test_crash_after_commit_keeps_the_new_record` | El mismo `REFUSED` muere en `after_commit` | El registro queda en `(2, 535, 0, 0)`. Con presupuesto justo para 535 da `False`, y con 1 B menos da `True` |
| `test_batch_rolled_back_restores_the_previous_record` | `receive_many([ignición, grande, ignición])` muere antes del commit | Se deshace todo: el registro anterior, `refused=1` y `degraded=True` |
| `test_batch_refused_p0_and_general_keep_both` | En un lote, un latido, un pánico y una ignición salen `REFUSED` | `(3, 495, 0, 381)`: el general y el crítico quedan por separado |

**Reaperturas y presupuesto `None`** (`test_none_budget_then_back`): saturado al abrir con `None`, da `degraded=False`, y entran 30 eventos grandes sin tocar el registro, que sigue en `(1, 495, 0, 0)`. Al volver al presupuesto chico, `True`. Cumple C5 y S-16.

## Hallazgos nuevos

### V8-01: la saturación no tiene en cuenta lo que liberaría la compactación

- **Severidad:** Baja. Va en la dirección segura: es un `DEGRADED` falso y pasajero. Nada se pierde ni se rechaza de más.
- **Enfoque:** A (contrato) y carga sostenida.
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `packages/adapters/src/guardian_adapters/_retention.py:357-360` (`_short`) y `:377-383` (`_saturated`): comparan `used_bytes + tamaño > limit`.
  - `fits()` (`:336-343`) compacta antes de rechazar.
  - Contrato: SPRINT-02-PLAN §5.5 sub-punto "saturado": "Si el espacio vuelve a llenarse, un rechazo guardado que ya cabía vuelve a marcar `degraded` ... **Dice la verdad: un evento de ese tamaño se rechazaría.**"
- **Reproducción 1:** `v8/test_v8_repro.py::test_kept_refusal_marks_while_a_retry_would_be_accepted`.
  - 12 latidos llenan el espacio desde el inbox, y por eso todavía no se pueden compactar.
  - Un GNSS sale `REFUSED`, y después `process_inbox()`.
  - `budget()` da `degraded=True` con `used=6355 < 6365`. Un reintento del mismo tamaño sale **ACCEPTED**, porque `fits()` compacta:
  ```
  antes (6355, 6365, True) ... reintento accepted después (5174, False)
  ```
- **Reproducción 2:** `v8/steady.py` y `test_steady_state_after_one_refusal_flaps_while_everything_is_accepted`.
  - Un solo latido rechazado con un presupuesto chico.
  - Después, la base se reabre con un presupuesto de 30 latidos y llegan 400 latidos seguidos, con `process_inbox`. Entran todos.
  ```
  == v7/head (HEAD)
  primer latido: refused False
  aceptados 400 / 400 degraded True: 0
  == working tree
  primer latido: refused True
  aceptados 400 / 400 degraded True: 13
  ```
- **Impacto:**
  - En régimen normal el journal hace un diente de sierra: se llena de latidos y la compactación lo vacía.
  - Lo guardado es el máximo de todos los rechazos y nunca se borra (V8-02). Por eso, después de **un solo** `REFUSED` en la vida de la base, `degraded` se enciende al final de cada diente de sierra, aunque todo entra.
  - El reducer del Sprint 3 va a leer esto como `DEGRADED` y va a parpadear. Eso gasta la credibilidad de la señal, que es justo lo que V3-01 quería arreglar.
  - La frase "dice la verdad" del plan es falsa en este caso.
- **Corrección propuesta** (cambia el contrato, la decide ian):
  - (a) Evaluar `_saturated` con lo que la compactación dejaría libre: `used − (JSON de los latidos compactables del journal) + 64 B por las filas que crearía`, o una cota segura de eso.
  - (b) Si se prefiere no tocar el código, documentarlo como costo: "se rechazaría sin compactar; puede marcar de forma pasajera". El reducer del Sprint 3 tendría que pedir persistencia, por ejemplo `degraded` en dos `budget()` seguidos separados por un `fits()`, antes de escalar.
  - No recomiendo borrar el rechazo guardado cuando entra un evento igual de grande: un emisor externo guarda uno a uno `identity.failed` de cualquier tamaño hasta N por ventana y reabriría V6-01.
  - Con cualquiera de las dos opciones, falta un test del régimen de diente de sierra.

### V8-02: "o si el guardado ya cabe" no se alcanza desde el store, y lo guardado nunca baja (S-15)

- **Severidad:** Baja.
- **Enfoque:** H (contrato y tests) y mutación.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `_retention.py:373` (`if size > stored or not _short(policy, limit_cls, used(conn), stored)`), SPRINT-02-PLAN:273 y `tests/unit/adapters/test_sqlite_store_retention.py::test_small_refusal_does_not_hide_a_bigger_one_that_still_does_not_fit` (últimas cuatro líneas).
- **Razonamiento:**
  - `count_refused` solo se llama después de que `fits()` devolvió `False`, en la misma transacción, con la misma política y el mismo `used` (ya compactado).
  - Además, `_LIMIT_OF[cls]` da el mismo límite que usó `fits()`: el general para `FLOOD`, `CONTEXT` y `TELEMETRY`.
  - Entonces vale `used + size > limit`. Si el guardado cabe, `used + stored ≤ limit`, y de ahí sale `size > stored`.
  - La cláusula nunca cambia el resultado: lo guardado es `max(guardado, size)`, el máximo de todos los rechazos de ese límite, y **nunca baja**. Solo lo cambia subir o bajar el presupuesto al reabrir, que cambia la evaluación pero no el valor.
- **Reproducción:**
  - `v8/test_v8_repro.py::test_s15_kept_size_is_the_maximum_ever_refused`: 20 000 casos al azar con `used + size > limit`. En todos, la condición completa es igual a `size > stored`.
  - Mutación: M5 (quitar la cláusula) muere solo por la segunda mitad del test unitario. Esa mitad pone `usage=400` y llama a `count_refused(FLOOD, 64)` con `400 + 64 ≤ 1000`, un "REFUSED" que el store nunca produce. Después exige `refused_bytes_context == 64`, un estado que el store no alcanza. Con los tests del spec solos, M5 vive.
- **Impacto:**
  - El texto del plan y ese test hacen creer que un rechazo chico puede reemplazar al guardado, y en el store nunca pasa.
  - Quien mantenga el código o escriba la especificación del reducer va a razonar con una regla que no existe. Por ejemplo, va a creer que la marca se "renueva" con el rechazo más reciente.
  - Es la causa de que V8-01 dure toda la vida de la base.
  - No afecta a la seguridad.
- **Corrección propuesta:**
  - Simplificar a `if size > stored:` (o `max`).
  - Reescribir el sub-punto del plan como "se guarda el rechazo más grande de cada límite; nunca baja; la marca se apaga cuando ese tamaño cabe".
  - Cambiar la segunda mitad del test unitario por un estado alcanzable, o marcarla como prueba de una rama defensiva.
  - Si ian quiso decir otra cosa, por ejemplo comparar con el `used` del momento en que se guardó, o borrar lo guardado cuando cabe, hay que precisarlo. Esa decisión también resuelve V8-01.

### V8-03: tres frases dicen "el último `REFUSED`"

- **Severidad:** Baja.
- **Enfoque:** H.
- **Veredicto:** CONFIRMADO.
- **Ubicación y cita:**
  - `docs/arquitectura/adr/0014-journal-sqlite.md:35`: "si el store está saturado, es decir, si el último `REFUSED` por espacio seguiría sin caber (V3-01 y V6-01 ...)". No nombra V7-01.
  - `_retention.py:249-250`, docstring de `BudgetState`: "el store está saturado (el último ``REFUSED`` por espacio seguiría sin caber, V3-01)".
  - `_retention.py:403-404`, comentario en `budget()`: "lo dice el último rechazo, no solo ``used_bytes``".
- **Corrección propuesta:** cambiar "el último `REFUSED`" por "el `REFUSED` más grande guardado de su límite" (o el texto que resulte de V8-02) y agregar V7-01 a la referencia del ADR.

## Ambigüedades del especificador

| Ambigüedad | Qué comprobé | Resultado |
|---|---|---|
| S-05 (ventana con agregados sin resumen intentado) | El spec de V7-01 con la regla `always/` | Con `aggregated=3` en una ventana abierta, la regla vieja da `degraded=False` (línea 578). Una ventana con agregados no degrada por sí sola, y el `True` de los tests con `open_aggregates=True` lo explica solo la saturación. M18 (ignorar la saturación) también los mata |
| S-07 (solo `REFUSED` por espacio) | `grep "ReceiptStatus.REFUSED\|count_refused"` | Solo hay dos `return ReceiptStatus.REFUSED` (`sqlite_store.py:1066` y `:1072`), los dos después de que `fits()` devolvió `False`, y los dos llaman a `count_refused`. Un resumen que no cupo no es un recibo: marca `blocked`. Un desborde de anomalía es `CONFLICT`. No hay otra causa |
| S-15 ("o si el guardado ya cabe") | Demostración, 20 000 casos al azar y M5 | Redundante desde el store. Ver V8-02 |
| S-16 (lo guardado con presupuesto `None`) | `test_none_budget_then_back` | Se conserva: con `None`, `fits()` nunca rechaza y `count_refused` no se llama. Al volver, marca. Coincide con el test del especificador |
| S-17 (tamaños iguales) | M4 | Es equivalente: escribir el mismo valor no se observa. No hace falta test |
| S-18 (agregado con un rechazo general guardado) | Spec de V7-01, unitario, `test_external_emitter_cannot_shrink_the_kept_refusal` y la prueba diferencial | Las filas de 64 B nunca reemplazan a un rechazo más grande. Con la regla del máximo no hace falta tratar `flood` aparte |

## Otros intentos que no rompieron nada

- **`degraded=False` con el store rechazando un evento que se reintenta:**
  - Lo guardado es mayor o igual que cualquier rechazo de su límite (V8-02). Si un reintento de tamaño `s` se rechaza, después de compactar vale `used + s > limit`, así que `used + guardado > limit`. Por eso, en el `budget()` siguiente, `degraded` es `True`.
  - La prueba diferencial lo confirma en 30 105 `REFUSED` y 1645 re-entregas, sin un solo desajuste.
  - Lo contrario sí puede pasar, `True` sin rechazo (V8-01).
- **Diferencia con `main`:** cero en lo que se guarda, se rechaza o se cobra (42 000 pasos). `_SQL_RECEIVED` solo lee `name='aggregated'`, así que las filas nuevas de `totals` no tocan la marca de agua.
- **Base que viene de `main`:** una base con `refused > 0` y sin filas `refused_bytes_*` no se marca saturada hasta el siguiente `REFUSED`. Ese rechazo la marca enseguida. Es aceptable y no lo cuento como hallazgo.
- **Carga:** `count_refused` agrega dos lecturas por rechazo y `budget()` tres. `tests/load` pasa: 14 en 92,58 s, con load average de 0,67.

## Comandos ejecutados (resumen)

```
git status; git diff --stat; git diff -- packages docs; git diff HEAD -- tests/; git rev-parse HEAD origin/main
md5sum de _retention.py, sqlite_store.py, el spec y el unitario (antes y después: iguales)
diff test_retention_saturation_spec.antes-v7-01.py.txt tests/spec/test_retention_saturation_spec.py
diff v7/work/tests/spec/... test_retention_saturation_spec.antes-v7-01.py.txt → idénticos
diff v7/work/tests/unit/adapters/test_sqlite_store_retention.py tests/unit/adapters/test_sqlite_store_retention.py
uv run pytest spec + unit → 126 passed
(spec + unit contra v8/always, la regla "reemplaza siempre") → 5 failed, 121 passed
(spec + unit contra v7/work, la ronda 7 literal) → 10 failed, 116 passed
uv run pytest v7/test_v7_repro.py -k "v7_01 or none_budget" → 2 passed
uv run pytest v6/test_v6_repro.py → 8 passed, 3 failed (lo que invierte el contrato, ya explicado por V7)
uv run pytest v8/test_v8_repro.py → 20 passed
python v8/steady.py con HEAD y con el working tree → 0 y 13 pasos en True de 400
python v8/mutate8.py → 26 mutantes: 25 matados, 1 equivalente (M4)
bash v8/run_all8.sh (90 semillas, 42 000 pasos) → 0 desajustes
uv run pytest -q --cov --ignore=tests/load → 3119 passed, 1 skipped, 1 xfailed; cobertura 100.00 %
uv run pytest -q tests/load → 14 passed
ruff check, ruff format --check, mypy, lint-imports → limpios
```

No hice commit ni push. No toqué `mutants/` ni corrí mutmut. Los hallazgos V8-01 a V8-03 los tiene que confirmar un verificador distinto. Si alguno se rechaza, eso lo decide ian.
