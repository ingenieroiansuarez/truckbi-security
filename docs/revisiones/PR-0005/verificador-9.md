# Verificador 9 (V8-01, V8-02, V8-03, V7-01, V6-01 y V3-01)

Soy verificador independiente. No escribí la corrección, ni los tests del especificador, ni los hallazgos. Revisé la rama `fix/sprint-02-v3-01-degraded` con sus cambios sin commit (`git status`, `git diff`). HEAD (`02407a0`) es igual a `origin/main`.

- Producción: `_retention.py` (`count_refused` sin la cláusula "o si el guardado ya cabe", `count_admitted` nuevo) y `sqlite_store.py` (dos llamadas a `count_admitted` en `_admit`).
- Tests: `tests/spec/test_retention_saturation_spec.py` (52 casos) y `tests/unit/adapters/test_sqlite_store_retention.py`.
- Contrato: SPRINT-02-PLAN §5.5, punto `budget().degraded`, sub-punto "saturado" (bloques Qué se guarda, Cuándo se borra, Cuándo se calcula, P0, Persistencia, Alcance y Costo).
- `RUNNER_LOCAL.md` no tiene que ver con esta corrección. No lo revisé.

No modifiqué código de producción ni tests del repo: `md5sum` de `_retention.py`, `sqlite_store.py`, el spec y el unitario dio lo mismo antes y después. No toqué `mutants/` y no corrí mutmut. Mis archivos están en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v9/`:

- `r8/`: copia del working tree con la regla de la ronda 8 reconstruida (`count_admitted` no borra nada).
- `test_v9_repro.py` (11 casos), `attack9.py`, `dbg9.py`, `sizes9.py`.
- `diff_cmp9.py`, `diff_run9.py`, `run_all9.sh`, `run_all9b.sh`, `diff_results9.txt`, `diff_results9b.txt`, `out/` y `out9/`: prueba diferencial contra HEAD y contra la ronda 8.
- `work/`, `mutate9.py` y `mutate9.out`: mutación manual.
- `fix/` y `fix_propuesta.diff`: la corrección que propongo para V9-01 y V9-02, probada solo en la copia.
- `tcopy/`: copia de `tests/` con dos sondas (`spec/test_v9_sawtooth_probe.py` y `unit/adapters/test_v9_unit_probe.py`).

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V8-01 (Baja) | **VERIFICADO** |
| V8-02 (Baja) | **VERIFICADO** |
| V8-03 (Baja) | **VERIFICADO** |
| V7-01 (Media) | **VERIFICADO** |
| V6-01 (Media) | **VERIFICADO** |
| V3-01 (Media) | **VERIFICADO** |
| `docs/revisiones/PR-0005.md` | **PENDIENTE**: todavía no se consolidó. Las líneas 12, 22, 61 y 76 siguen con V3-01 "Abierto, decide ian" y no nombran V6-01, V7-01 a V7-03, V8-01 a V8-03 ni V9 |

| Nuevo | Severidad | Veredicto | Resumen |
|---|---|---|---|
| V9-01 | Media | CONFIRMADO | S-20. Un `ACCEPTED` del espacio general (un `tamper.detected` externo o un latido propio) borra el rechazo guardado de un P0 "hacia arriba", y el mismo evento ocupa el lugar que el P0 necesitaba. Si la reserva es más chica que el P0, `degraded=False` mientras el reintento del pánico sigue saliendo `REFUSED`. Con la regla de la ronda 8, `True` |
| V9-02 | Baja | CONFIRMADO | Con `total_bytes=None`, un `ACCEPTED` borra lo guardado, aunque sin presupuesto entrar no prueba nada. Al volver al presupuesto chico, `degraded=False` con `used < general < used + latido`, hasta el próximo rechazo |
| V9-03 | Baja | CONFIRMADO | Los dos tests de "régimen" de V8-01 (`test_sawtooth_of_heartbeats_flags_only_while_refusing` del spec y `test_heartbeat_that_enters_after_a_refusal_clears_degraded` del unitario) pasan con la regla de la ronda 8. Después del primer `REFUSED` ya no entra ningún latido, así que nunca se prueba que un latido borre un rechazo |
| V9-04 | Baja | CONFIRMADO | Mutantes vivos en las líneas nuevas: el agregado que mide el JSON en vez de las filas (A7), un `ACCEPTED` de `flood` que no borra (A10, S-21) y el borde `size + 1` (A11) |
| V9-05 | Baja | CONFIRMADO | El docstring del spec (C2b) dice "un emisor externo solo logra que entren filas de 64 B", y el plan ya lo corrigió (S-20). SPRINT-02.md dice "de ese tamaño", y lo correcto es "de ese tamaño o más" |

## Comprobaciones comunes

### Suite, cobertura, lint, tipos y carga

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS
$ uv run pytest -q -p no:randomly -p no:cacheprovider --no-cov tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
139 passed in 19.14s

$ uv run pytest -q --cov --cov-report=term-missing --ignore=tests/load -p no:cacheprovider
packages/adapters/src/guardian_adapters/_retention.py       377      0     80      0  100.00%
packages/adapters/src/guardian_adapters/sqlite_store.py     743      0    214      0  100.00%
TOTAL                                                      2220      0    564      0  100.00%
Required test coverage of 100.0% reached. Total coverage: 100.00%
3132 passed, 1 skipped, 1 xfailed in 329.02s (0:05:29)
exit=0

$ uptime → load average: 2.01, 2.01, 1.88
$ uv run pytest -q -p no:cacheprovider --no-cov tests/load
14 passed in 91.81s (0:01:31)

$ uv run ruff check packages tests          → All checks passed!
$ uv run ruff format --check packages tests → 91 files already formatted
$ uv run mypy                               → Success: no issues found in 20 source files
$ uv run lint-imports                       → Contracts: 4 kept, 0 broken.
```

El `skip` y el `xfail` ya estaban antes, en archivos que esta rama no toca.

### No se debilitó ningún test

**Contra HEAD:** `git diff HEAD -- tests/ | grep -c "^-[^-]"` da `0`. No se borró ninguna línea de tests que tenga commit.

**Spec contra su versión anterior.** Primero confirmé que `test_retention_saturation_spec.antes-v8-01.py.txt` es idéntica al spec de `v8/work/`, el que corrió el verificador 8 (`diff -q`: sin diferencias). Después corrí `diff ...antes-v8-01.py.txt tests/spec/test_retention_saturation_spec.py`:

- Hay 302 líneas agregadas. Todas las líneas quitadas (`^<`) son de docstrings: el del módulo (C2, C3, C3b, C4 y C7) y los de `test_a_bigger_refusal_replaces_a_kept_one_that_already_fits`, `test_a_kept_refusal_marks_again_when_the_space_fills` y `test_refusal_bigger_than_the_whole_limit_...`. No se quitó ni se cambió ninguna aserción ni ningún paso.
- En `test_refusal_bigger_than_the_whole_limit_marks_while_the_budget_is_short`, las aperturas 1 a 5 no cambian. Se agrega lo siguiente:
  - dentro de la apertura 5, entra un latido del mismo tamaño;
  - en una apertura 6 se reabre con el presupuesto `used + 10` y se exige `False`.
  
  Lo pide el contrato nuevo (C7, "o hasta que entre uno de ese tamaño", y C2b). Ver V9-02, porque es el mismo mecanismo.
- Los docstrings nuevos de C2, C3 y C3b coinciden con §5.5, salvo lo que señala V9-05.
- Se agregan 11 casos: `accepted_event_erases...` ×3, `aggregate_with_new_rows...` ×2, `general_entry_erases_upward` ×2, `p0_entry_never_erases_downward` ×2, `first_heartbeat_that_enters...` y `sawtooth...`.

**Unitario contra la ronda 8** (`v8/work/tests/unit/...`):

- `count_refused` pierde el parámetro `policy` en tres llamadas. Es el cambio de firma de V8-02.
- `test_small_refusal_does_not_hide_a_bigger_one_that_still_does_not_fit` pasa a `test_small_refusal_does_not_hide_a_bigger_one`. Se quitan las últimas cuatro líneas, las que el verificador 8 mostró que parten de un estado que el store no produce (V8-02). `refused == 4` pasa a `== 3` porque hay una llamada menos. Las aserciones que siguen valiendo, "el chico no tapa" y "el grande reemplaza", se mantienen. Juicio: **lo pide V8-02, no es un debilitamiento**.
- Se agregan `test_admission_clears_refusals_it_proves_and_only_upward` y `test_heartbeat_that_enters_after_a_refusal_clears_degraded`. El segundo no detecta la regla vieja (V9-03).

No encontré ninguna aserción que siga valiendo y se haya debilitado.

### Los tests nuevos fallan con la regla de la ronda 8 (sin `count_admitted`)

Lo reconstruí de dos maneras:

1. **`v9/r8/`**: copia del working tree con un solo cambio. Así queda aislado el borrado:
   ```
   $ diff packages/.../_retention.py v9/r8/packages/.../_retention.py
   376a377
   >     return  # V9: regla de la ronda 8, nada borra un rechazo guardado
   ```
2. **`v8/work/`**: la implementación literal de la ronda 8, con la cláusula "o si el guardado ya cabe" y sin `count_admitted`. Con `diff` comprobé que es la ronda 8 limpia.

```
$ PYTHONPATH=v9/r8/packages/... python -B -m pytest -q -p no:randomly --no-cov tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
FAILED tests/spec/...::test_accepted_event_erases_a_kept_refusal_of_its_size_or_less[equal]
FAILED tests/spec/...::test_accepted_event_erases_a_kept_refusal_of_its_size_or_less[bigger]
FAILED tests/spec/...::test_aggregate_with_new_rows_erases_only_a_kept_refusal_of_those_rows_or_less[rows-True]
FAILED tests/spec/...::test_a_general_entry_erases_upward[general_bigger]
FAILED tests/spec/...::test_a_p0_entry_never_erases_downward[protected_entry]
FAILED tests/spec/...::test_first_heartbeat_that_enters_after_a_refusal_clears_it
FAILED tests/spec/...::test_refusal_bigger_than_the_whole_limit_marks_while_the_budget_is_short
FAILED tests/unit/adapters/...::test_admission_clears_refusals_it_proves_and_only_upward
8 failed, 131 passed in 19.74s

$ PYTHONPATH=v8/work/packages/... (la ronda 8 literal, solo el spec)
(los mismos 7 del spec)
7 failed, 45 passed in 3.64s
```

Son exactamente los siete que el especificador predijo sin poder correrlos (`especificador-ronda-9.md`, "Lo que no quedó probado"). Además falla el unitario nuevo. **No fallan** `test_sawtooth_of_heartbeats_flags_only_while_refusing` ni `test_heartbeat_that_enters_after_a_refusal_clears_degraded`, que dicen probar V8-01 en régimen (ver V9-03).

### La corrección no cambia qué se guarda ni qué se rechaza: prueba diferencial contra HEAD y contra la ronda 8

Escribí un comparador nuevo, `diff_cmp9.py`. Corre el mismo flujo sembrado con HEAD (`v7/head`), con la ronda 8 (`v9/r8`) y con el working tree, y exige lo siguiente:

- Todo menos `degraded` es igual en los tres, paso a paso: estado, `used_bytes`, `by_class`, `refused`, `aggregated`, `ranges_dropped`, inbox, journal y `replay()`.
- `degraded` del working tree es igual al modelo del contrato de la ronda 9: un rechazo guardado por límite, que un `REFUSED` reemplaza solo si es más grande; un `ACCEPTED` (su JSON) o un `AGGREGATED` con filas (`dflood`) borra los guardados de su límite y de los más altos que no pasan de su tamaño; HEAD o saturado.
- `degraded(HEAD) ⇒ degraded(nuevo) ⇒ degraded(ronda 8)`.

Usé dos generadores:

- el del verificador 7 sin cambios (`v7/diff_run7.py`);
- una variante más agresiva (`diff_run9.py`): reservas de 0, 100, 300 y 800 B, `tamper.detected` con `device_id` y `sensor_id` largos (hasta 498 B), más pánicos y más `process_inbox`.

```
$ bash v9/run_all9.sh   (60 semillas de 400 pasos y 30 de 600 pasos; generador del verificador 7)
90 líneas "OK"; desajustes: 0
extra(nuevo=True, HEAD=False) 1777; ronda8=True y nuevo=False 57; borrados 76; P0 borrado sin lugar 15
recibos: accepted 2720, refused 31238, aggregated 1337, duplicate 518, conflict 305

$ bash v9/run_all9b.sh  (40 semillas de 400 pasos y 10 de 600 pasos; generador agresivo)
50 líneas "OK"; desajustes: 0
extra 1214; ronda8=True y nuevo=False 20; borrados 49; P0 borrado sin lugar 16
recibos: accepted 1003, refused 16832, aggregated 465, duplicate 222, conflict 356
```

En 64 000 pasos, **no hubo ni una diferencia con HEAD ni con la ronda 8 en lo que se guarda, se rechaza o se cobra.** `degraded` coincide con el modelo en cada paso. La corrección nunca apaga un `degraded` que HEAD encendía, y nunca enciende uno que la ronda 8 no encendía.

"P0 borrado sin lugar" cuenta las veces que se borró un rechazo de `protected` o `critical` "hacia arriba" y, justo después del evento que lo borró, ese P0 seguía sin caber. Pasó 31 veces en flujos al azar. Es V9-01.

### Mutación manual de las líneas nuevas

Usé `v9/mutate9.py` sobre la copia `v9/work/`, nunca sobre el repo, con el spec y los unitarios de retención:

```
A1 <= a < (igual no borra)                         -> MATADO [equal]
A2 sin 0 <                                         -> VIVO (equivalente: poner 0 donde hay 0)
A3 solo su límite (no hacia arriba)                -> MATADO general_entry_erases_upward[general_bigger]
A4 todos los límites (también hacia abajo)         -> MATADO p0_entry_never_erases_downward[protected_entry]
A5 índice +1 (salta su límite)                     -> MATADO [equal]
A6 agregado no borra                               -> MATADO aggregate_with_new_rows...[rows-True]
A7 agregado mide JSON en vez de filas              -> VIVO   (V9-04)
A8 sin guarda overhead > 0                         -> VIVO (equivalente: tamaño 0 no borra nada)
A9 ACCEPTED no borra                               -> MATADO [equal]
A10 ACCEPTED de flood no borra (S-21)              -> VIVO   (V9-04)
A11 ACCEPTED borra con size+1                      -> VIVO   (V9-04)
A12 ACCEPTED borra con size-1                      -> MATADO [equal]
A13 borra sin mirar el tamaño                      -> MATADO a_kept_refusal_marks_again_when_the_space_fills
A14 sin presupuesto no borra (propuesta V9-02)     -> VIVO (ningún test fija qué pasa sin presupuesto)
A15 hacia arriba solo su límite (variante de A3)   -> MATADO general_entry_erases_upward[general_bigger]
A16 refused: >= en vez de >                        -> VIVO (equivalente, S-17)
A17 refused: siempre reemplaza (ronda 7)           -> MATADO biggest_refusal..._is_kept[small_last]
copia restaurada
```

Resultado: 10 de 17 matados. A2, A8 y A16 son equivalentes y A14 es la corrección que propongo. A7, A10 y A11 son huecos de los tests (V9-04).

## V8-01: VERIFICADO

```
$ PYTHONPATH=<árbol> python -B v8/steady.py v8
== v7/head (HEAD)       primer latido: refused False   aceptados 400 / 400 degraded True: 0
== v9/r8 (ronda 8)      primer latido: refused True    aceptados 400 / 400 degraded True: 13
== working tree         primer latido: refused True    aceptados 400 / 400 degraded True: 0

$ PYTHONPATH=...:tests python -B -m pytest v8/test_v8_repro.py -s   (working tree)
antes (6355, 6365, True) luego [('accepted', False, False), ...] reintento accepted después (5174, False)
aceptados 400 de 400 degraded True en 0 pasos
FAILED ::test_none_budget_then_back
FAILED ::test_steady_state_after_one_refusal_flaps_while_everything_is_accepted
2 failed, 18 passed

$ (lo mismo con v9/r8) → 20 passed, 13 pasos en True
```

- La reproducción 2 del verificador 8 (el régimen de diente de sierra después de un solo rechazo) baja de 13 pasos en `True` a 0, igual que HEAD. `test_steady_state_...` falla porque exigía que hubiera parpadeo: su falla es la prueba de que V8-01 quedó cerrado.
- `test_none_budget_then_back` falla porque, sin presupuesto, un `ACCEPTED` borra lo guardado. Va como V9-02.
- Lo cubren el spec `test_first_heartbeat_that_enters_after_a_refusal_clears_it`, que falla con la ronda 8 en la aserción de `degraded`, y los casos `[equal]` y `[bigger]`. Los tests de régimen no lo cubren (V9-03).

## V8-02: VERIFICADO

- `count_refused` queda en `if size > total(conn, name):`. La cláusula "o si el guardado ya cabe" desapareció del código (`_retention.py:363-370`), del plan (sub-punto "Qué se guarda") y del docstring del spec (C2).
- Se quitó la mitad del test unitario que partía de un estado inalcanzable. Lo que quedó sigue valiendo.
- A16 (`>=`) es equivalente, como ya se había visto para S-17. A17 (reemplazar siempre) muere con `[small_last]`.

## V8-03: VERIFICADO

- `grep -rn "último" _retention.py adr/0014 SPRINT-02.md | grep -i refus` no encuentra nada.
- El docstring de `BudgetState` dice "un ``REFUSED`` por espacio guardado seguiría sin caber". El comentario de `budget()` dice "lo dicen los rechazos guardados".
- ADR-0014:35 dice "si un `REFUSED` por espacio guardado seguiría sin caber (V3-01 ...; V6-01, V7-01 y V8-01 ...)", así que ahora nombra V7-01.
- SPRINT-02.md:57 tiene una imprecisión nueva, que va en V9-05.

## V7-01: VERIFICADO

```
$ PYTHONPATH=tests python -B -m pytest v7/test_v7_repro.py -k "v7_01 or none_budget" -s
tras cada ciclo: [(763, True), (763, True), (763, True), (763, True), (763, True)] base 763 general 863
2 passed
```

El borrado nuevo no reabre V7-01. Un `REFUSED` de 64 B no reemplaza al rechazo guardado, y un agregado que cobra filas de 64 B no borra el rechazo de un latido (64 < 497). Lo exigen el spec `test_own_small_refusal_does_not_cover_the_heartbeat_refusal` y el caso `[heartbeat]` de `aggregate_with_new_rows...`.

## V6-01: VERIFICADO

```
$ PYTHONPATH=tests python -B -m pytest v6/test_v6_repro.py -s
primer REFUSED (276, 19328, True) final 19328 724 True
tras cada par: [(763, True), (763, True), (763, True)] ... base 763
FAILED ::test_crash_before_commit_of_clearing_accept_keeps_mark
FAILED ::test_reopen_with_bigger_budget_stays_degraded
FAILED ::test_s02_summary_from_window_close_does_not_clear
3 failed, 8 passed
```

Son los mismos 3 que los verificadores 7 y 8 explicaron: esperan la regla de la ronda 5, que el contrato invirtió. La reproducción de V6-01 pasa.

**Ataque sostenido** (`attack9.py`). Uso el escenario de V3-01 (`RetentionPolicy(19800, heartbeat_window_s=60)` y 1000 latidos). Antes de cada latido, un emisor externo manda un `tamper.detected` de 498 B de un sensor nuevo, y cuento los `budget()` con `degraded=False` mientras un latido no cabría:

```
== HEAD      tamper aceptados 31 latidos aceptados 30 rechazados 970 → degraded=False sin lugar: 8
== ronda 8   tamper aceptados 31 latidos aceptados 30 rechazados 970 → 5
== working   tamper aceptados 31 latidos aceptados 30 rechazados 970 → 5
```

Los 5 casos son anteriores al primer rechazo: todavía no hay nada guardado, y la ronda 8 da lo mismo. El emisor externo **no** logra apagar la marca de los latidos de forma sostenida. Para que un evento suyo de 499 B entre, tiene que haber 499 B libres. Esos bytes los libera solo la compactación de latidos que entraron. En cuanto los ocupa, el latido siguiente sale `REFUSED` y la marca vuelve. Para los P0 no pasa lo mismo: ver V9-01.

## V3-01: VERIFICADO

`test_v3_01_original_repro` da `primer REFUSED (276, 19328, True) final 19328 724 True`: `degraded=True` con `used=19328 < 19800` desde el primer `REFUSED`, y sigue así al reabrir. Pasan el test del autor `test_compaction_rows_that_starve_heartbeats_degrade` y el del especificador `test_endless_heartbeats_end_refused_and_degraded_below_the_limit`.

**Fallos a mitad de transacción** (`test_v9_repro.py`, todos pasan en el working tree):

| Test | Escenario | Resultado |
|---|---|---|
| `test_crash_around_an_erasing_accept[before_commit]` | Saturado por un latido (495 B). Un latido del mismo tamaño que lo borraría muere en `before_commit` | `totals` queda en `(1, 495, 0, 0)` y el rechazo guardado sigue |
| `test_crash_around_an_erasing_accept[after_commit]` | El mismo `ACCEPTED` muere en `after_commit` | Queda `(1, 0, 0, 0)`: el borrado se confirmó con el evento |
| `test_batch_rollback_keeps_the_record` | `receive_many` con dos latidos que borrarían el rechazo muere antes del commit | Se deshace todo y queda `(1, 495, 0, 0)` |
| `test_duplicate_and_conflict_do_not_erase` | Un `DUPLICATE` y un `CONFLICT` (`sequence_reused`) de un evento de 497 B | No borran nada: `(495, 0, 0)` antes y después |

`count_admitted` corre dentro de la transacción de `receive`, igual que el `INSERT` y `add_usage`.

## Hallazgos nuevos

### V9-01: un `ACCEPTED` del espacio general borra el rechazo de un P0 y ocupa el lugar que el P0 necesitaba (S-20)

- **Severidad:** Media. Un pánico que no se guardó queda sin marca de salud mientras el store lo sigue rechazando. HEAD también da `False` en este caso, pero lo que V3-01 quería arreglar era justamente que la marca dijera la verdad, y la ronda 8 lo marcaba bien.
- **Enfoque:** A (contrato), emisor externo (T25).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `packages/adapters/src/guardian_adapters/_retention.py:373-383` (`count_admitted`, el bucle `for higher in _LIMITS[_LIMITS.index(limit_cls) :]`);
  - `sqlite_store.py:1077`;
  - SPRINT-02-PLAN §5.5, "Cuándo se borra": "Se borra el de su límite y los de los límites más altos (`protected` y `critical` tienen más lugar que el general)" y "en ese momento también habría cabido un evento de ese tamaño o menor, de su límite o de uno más alto".
- **Razonamiento:**
  - Que un evento de tamaño `s` entre con el límite general prueba que antes de entrar valía `used + s ≤ general`. Si el rechazo guardado `p ≤ s`, un P0 de tamaño `p` también cabía **antes** de que entrara el evento.
  - Pero después de entrar vale `used' = used + s`. El P0 cabe solo si `used' + p ≤ limit(P0)`, y eso está garantizado solo si `limit(P0) − general ≥ p`, es decir, si la reserva es al menos tan grande como el P0.
  - En el mismo límite pasa lo mismo, pero ahí el próximo latido rechazado vuelve a guardar el rechazo en un minuto: es el costo que el plan acepta.
  - Un P0 rechazado vuelve a marcar solo cuando se **reintenta**. Mientras tanto, el emisor externo puede llenar el espacio general con `tamper.detected` uno a uno (32 sensores nuevos por ventana, más N de `identity.failed`), que no se compactan.
- **Reproducción:** `v9/test_v9_repro.py::test_v9_01_external_tamper_erases_p0_refusal_and_takes_its_room`. 12 latidos en el inbox llenan el espacio, un `panic.pressed` (381 B) sale `REFUSED` y se llama a `process_inbox()`. Después, el emisor manda `tamper.detected` de un `device_id` y sensores propios. El primero (498 B) compacta, entra y borra el rechazo del pánico. Los siguientes llenan el espacio general. Al final se reintenta el pánico:
  ```
  working tree
  reserve 0   final used 6101 general 6365 total 6365 hueco P0 264 panic 381 degraded False rec (0, 0, 0)
              reintento del pánico: refused degraded después True
  reserve 100 final used 6101 general 6365 total 6465 hueco P0 364 panic 381 degraded False rec (0, 0, 0)
              reintento del pánico: refused degraded después True
  reserve 381 final used 6101 ... hueco P0 645 ... reintento del pánico: accepted
  ronda 8 (v9/r8)
  reserve 0   ... degraded True rec (0, 0, 381)   reintento del pánico: refused
  reserve 100 ... degraded True rec (0, 0, 381)   reintento del pánico: refused
  ```
  Con una reserva igual o mayor que el P0 (381 B), el borrado no miente y el reintento entra. Con reservas de 0 y 100 B, el store dice `degraded=False` mientras el pánico no cabe, y la ronda 8 decía `True`.
- **Sin emisor externo:** `test_v9_01_own_heartbeat_also_erases_p0_refusal`. El primer latido propio que entra después de compactar (497 B ≥ 381 B) también borra el rechazo del pánico: `rec (0, 0, 0)`, y en la ronda 8 `(0, 0, 381)`.
- **En flujos al azar:** pasó 31 veces en la prueba diferencial ("P0 borrado sin lugar").
- **Impacto:**
  - Solo con reservas P0 o críticas más chicas que un evento P0 (unos 380 a 560 B). El contrato las permite: `0 ≤ critical ≤ p0 ≤ total`, y ninguna configuración de producción fija un mínimo, porque `RetentionPolicy()` trae las reservas en 0.
  - Con reservas realistas (KB) no pasa.
  - Lo que se pierde es la señal, no el evento: el pánico ya se había rechazado, y el emisor de borde lo reintenta.
- **Corrección propuesta** (cambia el contrato, la decide ian):
  - Borrar "hacia arriba" un rechazo guardado `r` solo si `limit(alto) − limit(propio) ≥ r`, es decir, si la diferencia de límites deja lugar al P0 después de que entró el evento. En su propio límite el borrado queda como está.
  - La probé en `v9/fix/` (`fix_propuesta.diff`):
    - mis reproducciones vuelven a `degraded=True`;
    - de los tests del repo fallan solo `test_a_p0_entry_never_erases_downward[protected_entry]`, que exige borrar `critical` desde `protected` con `critical_reserve=0`, y `test_admission_clears_refusals_it_proves_and_only_upward`, que llama a `count_admitted` sin política;
    - el resto pasa.
  - Alternativa: documentar en "Costo" que, con una reserva más chica que un P0, la marca de un P0 rechazado se puede apagar hasta su reintento. El reducer del Sprint 3 también tendría que leer `refused` y no solo `degraded`.
  - Con cualquiera de las dos, falta un test con una reserva más chica que el P0.

### V9-02: sin presupuesto, un `ACCEPTED` borra lo guardado

- **Severidad:** Baja. Es pasajero: el próximo rechazo vuelve a guardarlo.
- **Enfoque:** A (contrato), reaperturas.
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `sqlite_store.py:1077`: `count_admitted` se llama aunque `policy.total_bytes is None`;
  - §5.5 "Persistencia": "Sin presupuesto (`total_bytes=None`) nunca está saturado";
  - S-16 del especificador: "al abrir sin presupuesto, el rechazo guardado se conserva".
- **Reproducción:** `v9/test_v9_repro.py::test_v9_02_none_budget_entries_erase_the_kept_refusal`.
  - Un latido sale `REFUSED` con un hueco de 300 B.
  - Se reabre con `RetentionPolicy()`. Entra un latido de otro dispositivo, que borra lo guardado, y se compacta.
  - Se reabre con el presupuesto original.
  ```
  working tree: compactados sin presupuesto: 1
                rec tras un ACCEPTED sin presupuesto: (1, 0, 0, 0)
                al volver: used 623 general 667 used+latido>general True degraded False reintento refused
  ronda 8:      rec (1, 495, 0, 0) ... degraded True reintento refused
  ```
  La misma raíz hace fallar `v8/test_v8_repro.py::test_none_budget_then_back`.
- **Razonamiento:**
  - "Que entre prueba que hubo lugar" vale con la política de ese momento. Sin presupuesto, entrar no prueba nada.
  - Con un presupuesto mayor, prueba lugar bajo ese presupuesto, no bajo uno más chico que venga después. La apertura 6 del test C7 del spec exige justamente ese caso: borrar con un presupuesto que alcanza, reabrir con `used + 10` y obtener `False`. Así que el caso del presupuesto mayor es contrato.
  - El caso sin presupuesto no lo dice el contrato. Ningún test lo fija: A14 vive.
- **Corrección propuesta:** no llamar a `count_admitted` cuando `policy.limit(cls) is None` (A14; está en `fix_propuesta.diff` y no rompe ningún test). Además, documentar en "Persistencia" que un borrado vale con el presupuesto de ese momento, y que al reabrir con uno más chico la marca vuelve con el primer rechazo.

### V9-03: los tests de "régimen" de V8-01 no detectan la regla de la ronda 8

- **Severidad:** Baja. V8-01 sí está cubierto por otros tests (ver V8-01).
- **Enfoque:** H (tests).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `tests/spec/test_retention_saturation_spec.py:685-710` (`test_sawtooth_of_heartbeats_flags_only_while_refusing`): su docstring dice "el siguiente latido que entra siempre borra el rechazo", y el comentario dice "hubo rechazos que el latido siguiente borró";
  - `tests/unit/adapters/test_sqlite_store_retention.py`, `test_heartbeat_that_enters_after_a_refusal_clears_degraded`.
- **Reproducción:** los dos pasan con `v9/r8`. Las sondas `tcopy/.../test_v9_sawtooth_probe.py` y `test_v9_unit_probe.py`, con los mismos parámetros y la regla de la ronda 8, dan:
  ```
  spec:     ACCEPTED con used+latido>general: 35 ... ultimo [(101, 2931, 0, False)]
            REFUSED: 198 primero [102] ultimo [299]
  unitario: primer REFUSED 276  ACCEPTED después: 0  ACCEPTED con used+latido>total: 24  REFUSED: 124
  ```
  En los dos, después del primer `REFUSED` no entra ni un latido más: es la inanición de V3-01. Los pasos `ACCEPTED` que distinguirían la ronda 8 (`used + latido > general`) son todos anteriores al primer rechazo, cuando todavía no hay nada guardado. El escenario del verificador 8 que sí distingue (`v8/steady.py`, ventana de 3600 s y presupuesto de 30 latidos después de un rechazo) no está en el repo.
- **Corrección propuesta:** cambiar los parámetros para que haya `ACCEPTED` después de un `REFUSED` (por ejemplo, el de `steady.py`). Exigir además que exista al menos un `ACCEPTED` posterior a un rechazo con `used + latido > general` y `degraded is False`. Así el test falla con la ronda 8.

### V9-04: mutantes vivos en las líneas nuevas

- **Severidad:** Baja.
- **Enfoque:** mutación.
- **Veredicto:** CONFIRMADO (`v9/mutate9.out`).
- **Mutantes vivos y qué falta para matarlos:**
  - **A7**: `count_admitted(conn, cls, len(raw))` en el camino `AGGREGATED`, en vez de `overhead`. Ningún test agrega un evento cuyo JSON sea mayor o igual que el rechazo guardado. Con ese mutante, un emisor externo borraría el rechazo de un latido con un agregado que paga solo 64 B, y se reabriría V6-01. Falta un caso `[heartbeat]` con un `tamper.detected` agregado de unos 498 B.
  - **A10**: un `ACCEPTED` de `flood` no borra (S-21). No hay un test propio.
  - **A11**: borra con `size + 1`. Falta el borde "entra un evento 1 B más chico que el guardado y no borra".
- **Corrección propuesta:** agregar esos tres casos al spec.

### V9-05: dos textos desactualizados

- **Severidad:** Baja.
- **Enfoque:** H.
- **Veredicto:** CONFIRMADO.
- **Ubicación y cita:**
  - Docstring del spec, C2b: "Un emisor externo solo logra que entren filas de 64 B, que no borran el rechazo de un latido". El plan ya dice que un `tamper.detected` externo de hasta 499 B sí entra (S-20), y la reproducción de V9-01 lo confirma.
  - `docs/sprints/SPRINT-02.md:57`: "se borra cuando entra un evento de ese tamaño". El contrato dice "de tamaño mayor o igual al guardado". Además, desde este hallazgo, un agregado sí puede borrar, por el tamaño de sus filas.
- **Corrección propuesta:** alinear los dos textos con §5.5, y con lo que resulte de V9-01.

## Ambigüedades del especificador

| Ambigüedad | Qué comprobé | Resultado |
|---|---|---|
| S-05 (ventana con agregados sin resumen intentado) | Spec con `v9/r8` y la prueba diferencial | No cambia con esta ronda. Los tests de agregados se apoyan en que esas ventanas no degradan, y `degraded` coincide con el modelo en los 64 000 pasos |
| S-07 (solo `REFUSED` por espacio) | `grep "ReceiptStatus.REFUSED\|count_refused\|count_admitted"` | Hay dos `return ReceiptStatus.REFUSED` (`sqlite_store.py:1066` y `:1074`), los dos después de `fits()` y de `count_refused`. Hay dos `count_admitted` (`:1069` y `:1077`), los dos en `_admit` |
| S-16 (presupuesto `None`) | `test_v9_02...` y `v8::test_none_budget_then_back` | Lo guardado se conserva solo si no entra nada. Si entra un evento del tamaño guardado o más, se borra. Ver V9-02 |
| S-17 (tamaños iguales) | A16 | En `count_refused` sigue siendo equivalente. En `count_admitted`, el borde "igual borra" está fijado por `[equal]` (A1 muere) |
| S-19 (resúmenes y anomalías no borran) | `grep` y `test_duplicate_and_conflict_do_not_erase` | No hay otra llamada a `count_admitted`: un resumen de ventana y una anomalía no pasan por ella. Un `DUPLICATE` y un `CONFLICT` no borran |
| S-20 (`tamper.detected` externo de 499 B) | `sizes9.py`, `test_v9_01_...` y `test_s21_flood_accepted_erases_general` | Medí 498 B con `device_id` y `sensor_id` de 63 caracteres y secuencia baja. Borra el rechazo de un latido (495 B): es pasajero y no se sostiene (`attack9.py`). Borra también el de un P0: ver V9-01 |
| S-21 (`ACCEPTED` de `flood`) | `test_s21_flood_accepted_erases_general` y A10 | Borra: `rec (1, 0, 0, 0)`, y en la ronda 8 `(1, 495, 0, 0)`. Ningún test del repo lo fija (V9-04) |

## Otros intentos que no rompieron nada

- **Parpadeo en régimen normal:** con `v8/steady.py`, 0 pasos en `True` de 400, igual que HEAD. Un `degraded` en `True` después de un `ACCEPTED` solo aparece cuando `used ≥ general`, la regla de HEAD.
- **Emisor externo contra los latidos:** no puede apagar la marca de forma sostenida (`attack9.py`). Cada borrado necesita lugar real, y el próximo latido rechazado vuelve a guardarse.
- **Diferencia con `main`:** cero en lo que se guarda, se rechaza o se cobra (64 000 pasos).
- **Carga:** `count_admitted` agrega como mucho tres lecturas por evento admitido, y una escritura cuando borra. `tests/load` pasa: 14 en 91,81 s, con load average de 2,01.

## Comandos ejecutados (resumen)

```
git status; git diff --stat; git diff -- packages docs; git diff HEAD -- tests/ | grep -c "^-[^-]" → 0; git rev-parse HEAD origin/main
md5sum de _retention.py, sqlite_store.py, el spec y el unitario (antes y después: iguales)
diff -q ...antes-v8-01.py.txt v8/work/tests/spec/... → idénticos
diff ...antes-v8-01.py.txt tests/spec/test_retention_saturation_spec.py → solo se quitan líneas de docstrings
diff v8/work/tests/unit/... tests/unit/... → cambios de V8-02 y dos tests nuevos
uv run pytest spec + unit → 139 passed
(spec + unit contra v9/r8) → 8 failed, 131 passed
(spec contra v8/work, la ronda 8 literal) → 7 failed, 45 passed
python v8/steady.py con HEAD, ronda 8 y working tree → 0, 13 y 0 pasos en True
pytest v8/test_v8_repro.py → working tree: 2 failed (V8-01 cerrado y V9-02), 18 passed; ronda 8: 20 passed
pytest v7/test_v7_repro.py -k "v7_01 or none_budget" → 2 passed
pytest v6/test_v6_repro.py → 8 passed, 3 failed (lo que invierte el contrato, ya explicado)
pytest v9/test_v9_repro.py → working tree: 11 passed; ronda 8: 11 passed (cada caso afirma la conducta de su regla)
python v9/attack9.py con HEAD, ronda 8 y working tree → 8, 5 y 5
sondas tcopy (sawtooth y unitario) con v9/r8 → ningún ACCEPTED después del primer REFUSED
python v9/mutate9.py → 17 mutantes: 10 matados, 3 equivalentes, 1 es la corrección propuesta, 3 vivos (V9-04)
bash v9/run_all9.sh (90 semillas) y run_all9b.sh (50 semillas) → 0 desajustes en 64 000 pasos
uv run pytest -q --cov --ignore=tests/load → 3132 passed, 1 skipped, 1 xfailed; cobertura 100.00 %
uv run pytest -q tests/load → 14 passed
ruff check, ruff format --check, mypy, lint-imports → limpios
```

No hice commit ni push. No toqué `mutants/` ni corrí mutmut. `docs/revisiones/PR-0005.md` sigue **pendiente de consolidar**. Los hallazgos V9-01 a V9-05 los tiene que confirmar un verificador distinto. Si alguno se rechaza, eso lo decide ian.
