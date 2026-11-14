# Verificador 10 (V9-01 a V9-05, V8-01, V7-01, V6-01 y V3-01)

Soy verificador independiente: no escribí la corrección, los tests del especificador ni los hallazgos. Revisé la rama `fix/sprint-02-v3-01-degraded`. A mitad de la revisión se reinició el contenedor, y después el cambio quedó en el commit `ffcf53d`, con el mismo contenido que antes estaba sin commit. Comparé con `git diff origin/main` (`origin/main` = `02407a0`). La prueba diferencial y la mutación que se cortaron las volví a correr enteras después del reinicio.

No modifiqué código de producción ni tests del repo: el `md5sum` de `_retention.py`, `sqlite_store.py`, el spec y el unitario dio lo mismo al empezar y al terminar (`md5-igual`). No toqué `mutants/` y no corrí mutmut. No hice commit. Mis archivos están en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v10/`:

- `head/`: `git archive` de `origin/main`.
- `r8/`: la regla de la ronda 8, donde nada borra (copia de `v9/r8`, con `diff -r` limpio).
- `r9/`: la implementación de la ronda 9, que borra hacia arriba sin condición y también sin presupuesto (copia de `v9/work`). Comprobé con `diff` que solo se diferencia del commit en las dos condiciones nuevas y en la firma.
- `wt/`: copia del commit.
- `mut/`, `mutate10.py`, `mutate10.out` y `mutate10b.out`: mutación manual.
- `diff_run10.py`, `diff_cmp10.py`, `run_all10.sh`, `diff_results10.txt` y `out/`: prueba diferencial.
- `repro/test_v10_repro.py`: reproducciones nuevas.
- `run_against.sh` y `spec_diff.txt`.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V9-01 (Media) | **NO VERIFICADO**. Se cerró la variante en la que un mismo evento borra el rechazo y ocupa su lugar. Pero la reproducción del verificador 9 (`test_v9_01_external_tamper_erases_p0_refusal_and_takes_its_room`) da exactamente lo mismo con el commit que con la ronda 9: `degraded=False`, `rec (0, 0, 0)` y el reintento del pánico sale `REFUSED`, con reservas de 0 y 100 B. El contrato nuevo acepta ese residual ("Si después el espacio se llena, el próximo rechazo vuelve a guardarse"), pero no consta que ian lo haya decidido. Ver el detalle |
| V9-02 (Baja) | **VERIFICADO** |
| V9-03 (Baja) | **VERIFICADO** |
| V9-04 (Baja) | **VERIFICADO** |
| V9-05 (Baja) | **VERIFICADO** |
| V8-01 | **VERIFICADO** |
| V7-01 | **VERIFICADO** |
| V6-01 | **VERIFICADO** |
| V3-01 | **VERIFICADO** |
| `docs/revisiones/PR-0005.md` | **PENDIENTE**: no está consolidado. Las líneas 12, 22, 61 y 76 siguen con V3-01 "Abierto, decide ian", y no nombran V6-01 a V10 |

| Nuevo | Severidad | Veredicto | Resumen |
|---|---|---|---|
| V10-01 | Baja | CONFIRMADO | S-23. §5.5 dice que, en su propio límite, "la admisión siguiente compacta igual y deja entrar otro evento de ese tamaño". Eso es falso cuando el evento que borra no es un latido: un `tamper.detected` externo de 499 B borra el rechazo de un latido (495 B) y ocupa el lugar. Queda `degraded=False` y el latido siguiente sale `REFUSED`. Dura hasta el próximo latido |
| V10-02 | Baja | CONFIRMADO | El commit `ffcf53d` incluye un cambio a `docs/mantenimiento/RUNNER_LOCAL.md` (la guardia de `main` y `gh`) que no tiene que ver con V3-01. Va contra METODOLOGIA §4.1 ("Una rama, un objetivo") |

Hay además una observación de entorno: **la carga no pasa.** `test_validation_throughput_meets_threshold_and_regression_rule` falla también en `origin/main` con la misma máquina. Ver la sección de carga.

## Comprobaciones comunes

### Suite, cobertura, lint y tipos

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS
$ uv run pytest -q --cov --cov-report=term-missing --ignore=tests/load -p no:cacheprovider
packages/adapters/src/guardian_adapters/_retention.py       382      0     84      0  100.00%
packages/adapters/src/guardian_adapters/sqlite_store.py     743      0    214      0  100.00%
TOTAL                                                      2225      0    568      0  100.00%
Required test coverage of 100.0% reached. Total coverage: 100.00%
3143 passed, 1 skipped, 1 xfailed in 501.46s (0:08:21)
exit=0

$ uv run ruff check packages tests          → All checks passed!
$ uv run ruff format --check packages tests → 91 files already formatted
$ uv run mypy                               → Success: no issues found in 20 source files
$ uv run lint-imports                       → Contracts: 4 kept, 0 broken.
```

### Carga

```
$ uptime → load average: 0.78, 1.26, 1.17
$ uv run pytest -q -p no:cacheprovider --no-cov tests/load
1 failed, 13 passed in 104.32s
(repetido) 1 failed, 13 passed in 104.04s
FAILED tests/load/test_validation_smoke.py::test_validation_throughput_meets_threshold_and_regression_rule
E  AssertionError: regresión §0: mediana 1199 ev/s, IC (1146.4, 1241.6) frente a la base 1375.0 ev/s, IC [1345.1, 1449.2]
```

Para saber si el fallo viene de la rama, corrí el mismo test, intercalado, contra `origin/main` y contra el commit:

```
$ git diff origin/main --stat -- packages/contracts tools tests/load   → (vacío)
== head  load 0.60  regresión §0: mediana 1094 ev/s ...  1 failed, 3 passed
== wt    load 0.66  regresión §0: mediana 1093 ev/s ...  1 failed, 3 passed
== head  load 0.72  regresión §0: mediana 1204 ev/s ...  1 failed, 3 passed
```

`main` falla igual. La rama no toca `parse_event`, `tools/` ni `tests/load`. El fallo es de la máquina después del reinicio, no de la corrección. Los 13 tests de carga restantes, incluidos los de retención, pasan. De todas formas **el gate de carga no queda en verde**. Lo tiene que volver a correr ian o el runner de CI, porque yo no puedo dar por buena una corrida que falla.

### No se debilitó ningún test

**Spec contra `test_retention_saturation_spec.antes-v9-01.py.txt`** (`spec_diff.txt`): hay 16 líneas quitadas y 220 agregadas. Las quitadas son estas:

- docstring del módulo: título, C2b (incluida la frase falsa "solo logra que entren filas de 64 B") y la referencia a las rondas;
- la firma `heartbeat_payload()`, que pasa a `heartbeat_payload(uptime_s: int = 3600)`. El valor por defecto es el mismo, así que los llamadores no cambian;
- el docstring y un comentario de `test_sawtooth_of_heartbeats_flags_only_while_refusing`.

No se quitó ni se cambió ninguna aserción ni ningún paso. El diente de sierra mantiene `degraded is (used >= general)` tras un `ACCEPTED` y `degraded is True` tras un `REFUSED`. Se agregan 10 casos: `steady_heartbeats_after_one_refusal_never_flag`, `entry_erases_its_own_limit_by_size` ×3, `aggregated_tamper_erases_by_its_rows_not_its_json`, `general_entry_erases_a_p0_refusal_only_if_it_still_fits` ×4 y `entries_without_a_budget_erase_nothing`.

**Unitario contra la copia del verificador 9** (`v9/tcopy/...`):

- `test_admission_clears_refusals_it_proves_and_only_upward`:
  - recibe la política;
  - agrega un `count_refused(CRITICAL, 300)` antes de la entrada del general, lo que hace la aserción `[0, 0, 0]` más exigente;
  - agrega un caso nuevo, `[0, 300, 0]`, en el que el P0 protegido no cabe tras la entrada.

  Juicio: se reforzó.
- Se agrega `test_admission_without_a_budget_erases_nothing` (V9-02).
- `test_heartbeat_that_enters_after_a_refusal_clears_degraded` se **reemplazó** por `test_heartbeats_that_enter_after_a_refusal_never_flag`, que es lo que pidió V9-03. El viejo exigía `(ACCEPTED, True) not in seen` y `(REFUSED, True) in seen`. El nuevo exige que no haya ningún `True` en 400 latidos aceptados, con pasos en los que el hueco es menor que un latido. Lo de "un `REFUSED` marca" lo siguen exigiendo `test_compaction_rows_that_starve_heartbeats_degrade` (unitario) y el diente de sierra del spec. Comprobé que pasan: `5 passed` con `-k "starve or endless or own_small_refusal or sawtooth"`. Juicio: **no es un debilitamiento**. El informe del especificador no menciona este cambio del unitario porque el unitario es del autor.
- `git diff origin/main -- tests/ | grep -c "^-[^-]"` → `0`.

### Tests nuevos contra la ronda 9, la ronda 8 y los mutantes (lo que el especificador no pudo correr)

```
$ v10/run_against.sh <árbol> tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
== wt  150 passed in 21.17s
== r9
FAILED spec::test_general_entry_erases_a_p0_refusal_only_if_it_still_fits[own_heartbeat-small_reserve]   (assert False is True, :203 vía :885)
FAILED spec::test_general_entry_erases_a_p0_refusal_only_if_it_still_fits[external_tamper-small_reserve] (assert False is True)
FAILED spec::test_entries_without_a_budget_erase_nothing                                              (assert False is True, :912)
FAILED unit::test_admission_clears_refusals_it_proves_and_only_upward      (TypeError: firma de count_admitted)
FAILED unit::test_admission_without_a_budget_erases_nothing                (TypeError: firma)
5 failed, 145 passed
== r8
FAILED spec:: ... (los 7 de la ronda 9) + test_steady_heartbeats_after_one_refusal_never_flag (assert True is False, :758)
        + test_entry_erases_its_own_limit_by_size[equal-True] y [flood_tamper-True]
FAILED unit:: admission_clears..., admission_without_a_budget..., test_heartbeats_that_enter_after_a_refusal_never_flag (assert not True)
13 failed, 137 passed
```

Las predicciones del especificador se cumplen: `small_reserve` y `entries_without_a_budget` fallan con la ronda 9, y `steady_heartbeats` falla con la ronda 8, siempre en la aserción de `degraded`. Con la ronda 9, los dos unitarios fallan por la firma y no por la semántica. La semántica la cubren los mutantes R9a y R9b de abajo, que sí usan la firma nueva.

### Mutación manual (`mutate10.py`, sobre `v10/mut/`, spec y unitario de retención)

```
A7 agregado mide JSON en vez de filas            -> MATADO (1) test_aggregated_tamper_erases_by_its_rows_not_its_json
A10 ACCEPTED de flood no borra (S-21)            -> MATADO (1) test_entry_erases_its_own_limit_by_size[flood_tamper-True]
A11 ACCEPTED borra con size+1                    -> MATADO (1) test_entry_erases_its_own_limit_by_size[one_byte_smaller-False]
A12 ACCEPTED borra con size-1                    -> MATADO (4)
A9 ACCEPTED no borra                             -> MATADO (10)
A6 agregado no borra                             -> MATADO (1)
R9a hacia arriba sin condición (ronda 9, V9-01)  -> MATADO (3) ...only_if_it_still_fits[*-small_reserve], admission_clears...
R9b sin presupuesto borra (ronda 9, V9-02)       -> MATADO (2) test_entries_without_a_budget_erase_nothing, admission_without_a_budget...
M1 hacia arriba con el used de antes de entrar   -> MATADO (3)
M2 hacia arriba con el límite propio             -> MATADO (1) test_admission_clears_refusals_it_proves_and_only_upward
M3 también el propio con condición (S-23)        -> MATADO (6)
M4 hacia arriba nunca                            -> MATADO (3)
M5 propuesta del verificador 9 (diferencia de límites) -> MATADO (2) p0_entry_never_erases_downward[protected_entry], admission_clears...
M6 count_admitted antes de add_usage             -> MATADO (2) ...only_if_it_still_fits[*-small_reserve]
M7 _short: >= en vez de >                        -> MATADO (10)
M8 _short: sin size > 0                          -> MATADO (1)
A1, A3, A4, A5, A13, A17                         -> MATADOS
A16 refused >= en vez de >                       -> VIVO (equivalente, S-17)
copia restaurada
```

Mueren 22 de 23. A16 es equivalente, como ya se había visto. El contenedor se reinició durante R9b y dejó la copia mutada. Comprobé el estado con `diff -r`, rehíce la copia desde el repo y relancé desde R9b (`mutate10b.out`).

### Prueba diferencial contra `main` (qué se guarda y qué se rechaza)

`diff_run10.py` es el generador agresivo del verificador 9 más dos cambios:

- al reabrir, el presupuesto se elige al azar: el mismo, `None`, uno 1500 B mayor o uno 700 B menor;
- hay más reaperturas.

`diff_cmp10.py` exige lo siguiente:

- todo menos `degraded` es igual, paso a paso, en HEAD, la ronda 8, la ronda 9 y el commit (estado, `used_bytes`, `by_class`, `refused`, `aggregated`, `ranges_dropped`, inbox, journal y `replay()`);
- `degraded` del commit es igual al modelo de §5.5 de la ronda 10;
- `deg(HEAD) ⇒ deg(r9) ⇒ deg(commit) ⇒ deg(r8)`.

```
$ bash v10/run_all10.sh 60 20   (60 semillas de 400 pasos y 20 de 600)
80 líneas, 0 sin "OK"
extra(commit True, HEAD False)=1752  menos_que_r8=35  mas_que_r9=10  borrados=78
arriba_retenidos=15  none_retenidos=6655  propio_sin_lugar=26
recibos: accepted 6531, refused 21005, aggregated 1075, conflict 802, duplicate 35
reaperturas: same 548, none 269, bigger 299, smaller 274
```

En 36 000 pasos **no hay ninguna diferencia con `main` en lo que se guarda, se rechaza o se cobra**, y `degraded` coincide con el modelo en cada paso. Lo que cuenta cada contador:

- `arriba_retenidos=15`: veces que la condición de V9-01 retuvo un rechazo.
- `none_retenidos`: entradas sin presupuesto que no borraron. Es un conteo por evento, no por rechazo.
- `propio_sin_lugar=26`: borrados en el propio límite que dejan el rechazo sin caber. Es S-23 (V10-01).

## V9-01: NO VERIFICADO

Lo que sí quedó cerrado es el mecanismo de "un mismo evento". `count_admitted` evalúa hacia arriba con `used` después de la entrada (`_retention.py`, `if higher is limit_cls or not _short(policy, higher, after, stored)`). Lo exigen los 4 casos nuevos del spec, que fallan con la ronda 9, y lo matan R9a, M1 y M6. S-24 (un `protected` que entra con un `critical` guardado) también se comporta según el contrato (`repro/test_v10_repro.py::test_s24_...`):

```
crit_res=0   cfg accepted used 714 crit_lim 1094 panic 381 cabe_despues False rec (0, 0, 381) degraded True   reintento refused
crit_res=300 cfg accepted used 714 crit_lim 1378 panic 381 cabe_despues True  rec (0, 0, 0)   degraded False  reintento accepted
(ronda 9, crit_res=0: rec (0, 0, 0) degraded False, reintento refused)
```

Lo que **no** quedó cerrado es la reproducción adjunta al hallazgo:

```
$ PYTHONPATH=<árbol>:tests python -B -m pytest v9/test_v9_repro.py -k v9_01 -s
== v10/wt (commit)
final used 6101 general 6365 total 6365 hueco P0 264 panic 381 degraded False rec (0, 0, 0)   reintento del pánico: refused
final used 6101 general 6365 total 6465 hueco P0 364 panic 381 degraded False rec (0, 0, 0)   reintento del pánico: refused
latido: accepted rec (0, 0, 0)
== v10/r9 (ronda 9)   idéntico, línea por línea
== v10/r8             degraded True rec (0, 0, 381) en los dos
== v9/fix (propuesta del verificador 9, diferencia de límites)   degraded True rec (0, 0, 381) en los dos
```

El primer `tamper.detected` entra cuando la compactación de 12 latidos dejó mucho lugar. En ese momento el pánico cabe también después de la entrada, así que borrarlo es legítimo según la regla nueva. Los `tamper.detected` que vienen después, de sensores nuevos, llenan el espacio general hasta dejar menos de 381 B. El pánico ya no cabe, `used < general` y no queda nada guardado, así que `degraded=False` hasta que el pánico se reintente.

El razonamiento de V9-01 ya cubría este caso: "Mientras tanto, el emisor externo puede llenar el espacio general con `tamper.detected` uno a uno". Las dos correcciones que proponía también: la diferencia de límites, o documentarlo en "Costo" y que el reducer lea `refused`. El plan eligió una tercera regla, que cierra solo la variante de un evento. Para el resto, el texto dice "Si después el espacio se llena, el próximo rechazo vuelve a guardarse". "Costo" no lo menciona, y no consta una decisión de ian.

El mismo residual aparece al reabrir (S-22, `test_s22_...`): se borra con un presupuesto grande, se llena el espacio y se reabre con el chico. El resultado es `used 751 lim 1048 panic 381 degraded False reintento refused`. La ronda 8 da `True`.

Para cerrarlo hace falta una de estas dos cosas, y la decide ian:

1. Adoptar la regla del verificador 9: hacia arriba, borrar solo si `limit(alto) − limit(propio) ≥ guardado`. Así el lugar del P0 queda reservado aunque después el general se llene. M5 muestra que hoy rompería `p0_entry_never_erases_downward[protected_entry]` y el unitario `admission_clears...`, que habría que adaptar al contrato.
2. Aceptar el residual de forma explícita en §5.5 "Costo": con una reserva más chica que un P0, la marca de un P0 rechazado se puede apagar hasta su reintento. Agregar un test que lo fije (la reproducción del verificador 9 sirve) y la nota para el reducer del Sprint 3.

## V9-02: VERIFICADO

`count_admitted` vuelve sin hacer nada si `policy.limit(limit_cls) is None`. La reproducción del verificador 9 ahora falla en la aserción que fijaba el defecto, lo que confirma que quedó cerrado:

```
rec tras un ACCEPTED sin presupuesto: (1, 495, 0, 0)
al volver: used 623 general 667 used+latido>general True degraded True reintento refused
FAILED v9/test_v9_repro.py::test_v9_02_none_budget_entries_erase_the_kept_refusal   (exigía degraded False)
```

Además, `v8/test_v8_repro.py::test_none_budget_then_back` ahora pasa: el v8 da `1 failed, 19 passed`, y el único fallo es el de V8-01, explicado abajo. Lo fijan `test_entries_without_a_budget_erase_nothing` (spec) y `test_admission_without_a_budget_erases_nothing` (unitario). R9b muere. La prueba diferencial incluye 269 reaperturas sin presupuesto, sin desajustes.

## V9-03: VERIFICADO

- `test_steady_heartbeats_after_one_refusal_never_flag` falla con la ronda 8 (`assert True is False`, línea 758) y exige `crowded >= 1`.
- `test_heartbeats_that_enter_after_a_refusal_never_flag` falla con la ronda 8 (`assert not True`) y exige pasos con un hueco menor que un latido.
- Se corrigieron el docstring y el comentario del diente de sierra, sin tocar sus aserciones.

## V9-04: VERIFICADO

A7, A10 y A11 mueren, cada uno con el test nuevo que le corresponde (ver la mutación).

## V9-05: VERIFICADO

- El docstring C2b del spec ya no dice "solo logra que entren filas de 64 B". Dice "un evento suyo `ACCEPTED` (por ejemplo un `tamper.detected` de hasta 499 B, S-20) solo entra si había lugar".
- `SPRINT-02.md:57` dice "se borra cuando entra un evento de tamaño mayor o igual. En un límite más alto, solo si el rechazo sigue cabiendo después de esa entrada".
- ADR-0014 nombra V9-01.

Lo que quede de V9-01 va a obligar a retocar estos textos.

## V8-01: VERIFICADO

```
$ v8/steady.py   head: 0 pasos en True de 400 | r8: 13 | r9: 0 | commit: 0
$ v8/test_v8_repro.py (commit) → 1 failed, 19 passed
  FAILED ::test_steady_state_after_one_refusal_flaps_while_everything_is_accepted   (exigía el parpadeo de la ronda 8)
```

El parpadeo en régimen normal sigue en 0. Lo fijan dos tests de régimen nuevos que distinguen la ronda 8 (ver V9-03).

## V7-01: VERIFICADO

```
$ v7/test_v7_repro.py -k "v7_01 or none_budget" -s
tras cada ciclo: [(763, True), (763, True), (763, True), (763, True), (763, True)] base 763 general 863
2 passed
```

Un rechazo chico ajeno no tapa el de un latido. A17 muere.

## V6-01: VERIFICADO

```
$ v6/test_v6_repro.py -s → 3 failed, 8 passed
  FAILED test_crash_before_commit_of_clearing_accept_keeps_mark, test_reopen_with_bigger_budget_stays_degraded,
         test_s02_summary_from_window_close_does_not_clear
```

Son los mismos 3 que explicaron los verificadores 7, 8 y 9: esperan la regla de la ronda 5, que el contrato invirtió. Las reproducciones de V6-01 (los agregados externos y los rangos que se funden) pasan. En el ataque sostenido (`v9/attack9.py`), el commit da lo mismo que la ronda 8:

```
head 8 | r8 5 | r9 5 | commit 5   budget() con degraded=False y latido sin lugar (todos anteriores al primer rechazo)
```

## V3-01: VERIFICADO

```
$ v6/test_v6_repro.py -k "v3_01" -s
primer REFUSED (276, 19328, True) final 19328 724 True
1 passed
```

Pasan `test_compaction_rows_that_starve_heartbeats_degrade` y `test_endless_heartbeats_end_refused_and_degraded_below_the_limit`.

## Hallazgos nuevos

### V10-01: S-23, un `ACCEPTED` del general que no es un latido borra el rechazo de un latido y ocupa su lugar

- **Severidad:** Baja. Es pasajero, dura hasta el próximo latido, y el plan lo acepta como costo. Pero la justificación escrita es falsa.
- **Enfoque:** A (contrato), emisor externo (T25).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - SPRINT-02-PLAN §5.5, "Cuándo se borra", primer sub-punto: "En su propio límite el borrado no depende de cuánto lugar deja la entrada (S-23): la admisión siguiente compacta igual y deja entrar otro evento de ese tamaño (V8-01)";
  - `_retention.py`, `count_admitted` (`if higher is limit_cls or ...`).
- **Reproducción:** `v10/repro/test_v10_repro.py::test_s23_external_tamper_erases_heartbeat_refusal_and_retry_is_refused`. Dos latidos llenan el inbox, un tercero (495 B) sale `REFUSED` y se llama a `process_inbox`. Un `tamper.detected` externo de 499 B entra porque la admisión compacta. Después se reintenta un latido:
  ```
  commit/r9: tras tamper: used 754 general 1100 used+latido>general True degraded False rec (0, 0, 0)
             reintento del latido: refused degraded después True
  r8:        ... degraded True rec (495, 0, 0)
  ```
  En la prueba diferencial pasó 26 veces (`propio_sin_lugar`). El spec lo fija como contrato en `test_entry_erases_its_own_limit_by_size[flood_tamper]`, donde exige `degraded=False` con `after < general < after + size(stored)`.
- **Razonamiento:** "La admisión siguiente compacta igual" solo vale si el que entró es un latido que después se compacta. Si entra un `tamper.detected` o un `identity.failed`, que no se compactan, la admisión siguiente no tiene nada nuevo que compactar.
- **Corrección propuesta:** tiene dos opciones, y como cambia el contrato la decide ian.
  1. Corregir el texto: "un evento que no se compacta puede ocupar el lugar; la marca vuelve con el próximo rechazo".
  2. Aplicar en el propio límite la misma condición de "cabe después", pero solo para entradas que no son latidos. El mutante M3, que aplica la condición a todas las entradas, rompe V8-01, así que no sirve.

### V10-02: un cambio ajeno a la corrección viaja en el mismo commit

- **Severidad:** Baja (proceso).
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `ffcf53d`, en `docs/mantenimiento/RUNNER_LOCAL.md` (+2 −1): la guardia de `main` (docs-ci) necesita `gh`.
- **Reproducción:** `git diff origin/main --stat` lo lista junto con los archivos de V3-01.
- **Corrección propuesta:** sacarlo a su propia rama o PR (METODOLOGIA §4.1), o justificarlo en la descripción del PR.

## Ambigüedades del especificador

| Ambigüedad | Qué comprobé | Resultado |
|---|---|---|
| S-05 | Prueba diferencial y `aggregated_tamper...` (`open_aggregates=True`) | Sin cambios. Las ventanas con agregados no degradan, y `degraded` coincide con el modelo en los 36 000 pasos |
| S-07 | `grep` en `_admit` | Siguen siendo dos `REFUSED`, los dos después de `fits()` y de `count_refused`, y dos `count_admitted` |
| S-16 | V9-02 | Sin presupuesto se conserva lo guardado: ahora es contrato y está probado |
| S-17 | A16 | Sigue siendo equivalente. En `count_admitted`, el borde "igual borra" lo fijan A1 y A11 |
| S-22 | `test_s22_...` | Se comporta como dice el plan: lo borrado no vuelve al reabrir con un presupuesto chico (`degraded False`, reintento `refused`). Es el mismo residual de V9-01 |
| S-23 | `test_s23_...` | Ver V10-01 |
| S-24 | `test_s24_...` | Según el contrato: con una reserva crítica de 0 se retiene, y con 300 B se borra y el reintento entra. Ningún test del repo lo fija para `protected → critical`. M2 lo mata solo el unitario. Conviene agregar el caso al spec |

## Otros intentos que no rompieron nada

- **Emisor externo contra los latidos:** no apaga la marca de forma sostenida (`attack9.py`: 5, igual que la ronda 8).
- **Parpadeo en régimen normal:** 0 pasos en `True` de 400 (`steady.py`).
- **Fallos a mitad de transacción:** pasan `v9/test_v9_repro.py` `crash_around_an_erasing_accept[before_commit|after_commit]`, `batch_rollback_keeps_the_record` y `duplicate_and_conflict_do_not_erase` (`1 failed, 10 passed`, y el fallo es V9-02, que quedó cerrado). `count_admitted` corre en la transacción de `receive`, después de `add_usage`. Si se invierte ese orden (M6), la evaluación hacia arriba queda mal, y los tests lo detectan.
- **Diferencias con `main`:** ninguna en lo que se guarda, se rechaza o se cobra (36 000 pasos, con presupuestos que cambian al reabrir).

## Comandos ejecutados (resumen)

```
git log --oneline -3; git diff origin/main --stat; git diff (antes del commit) -- packages docs/sprints
md5sum de los 4 archivos al empezar y al terminar → iguales
diff ...antes-v9-01.py.txt tests/spec/... → 16 líneas quitadas (docstrings, comentario y firma con el mismo default)
diff v9/tcopy/tests/unit/... tests/unit/... → refuerzo y reemplazo pedido por V9-03
run_against.sh wt|r9|r8 (spec + unitario) → 150 passed | 5 failed | 13 failed
mutate10.py (y la continuación desde R9b) → 22/23 matados, A16 equivalente
run_all10.sh 60 20 → 80 OK, 0 desajustes
v9/test_v9_repro.py -k v9_01 en wt, r9, r8 y v9/fix → wt = r9 (residual de V9-01)
v6, v7, v8 y v9 repro; v8/steady.py; v9/attack9.py en head, r8, r9 y wt
v10/repro/test_v10_repro.py en wt, r9 y r8 → 4 passed | 1 failed (S-24 crit_small) | 4 passed
uv run pytest --cov → 3143 passed, 1 skipped, 1 xfailed, 100 %
ruff, ruff format, mypy y lint-imports → OK
tests/load → 1 failed (validation_throughput; también falla en origin/main), 13 passed
```
