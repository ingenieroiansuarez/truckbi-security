# Verificador 11 (V9-01, V10-01, V10-02 y repaso)

Soy verificador independiente. No escribí la corrección, los tests del especificador ni los hallazgos. Revisé la rama `fix/sprint-02-v3-01-degraded` en el commit `90b81fb`, que va sobre `ffcf53d` (ronda 10). `origin/main` es `02407a0`. Comparé con `git diff origin/main` y `git diff ffcf53d`.

No modifiqué código de producción ni tests del repo. El `md5sum -c` de `_retention.py`, `sqlite_store.py`, el spec y el unitario dio `OK` en los cuatro al terminar. No toqué `mutants/`, no corrí mutmut y no hice commit. El único archivo que agregué al repo es este informe. Mis archivos están en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v11/`:

- `wt/`, `r10/` y `head/`: `git archive` de `90b81fb`, `ffcf53d` y `origin/main`. La ronda 8 es `v10/r8`.
- `run_against.sh`: corre pytest con un árbol en `PYTHONPATH`.
- `spec_diff.txt`: el diff del spec contra `ffcf53d`.
- `mutate11.py`, `mutate11.out` y `mutate11b.out`: mutación manual, sobre la copia `mut/`, que se borra al terminar.
- `diff_run11.py`, `diff_cmp11.py`, `run_all11.sh`, `diff_results11.txt` y `out/`: prueba diferencial.
- `repro/p0_steady.py`: reproducción de V11-01.
- `suite.txt`: la suite completa.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V9-01 (Media) | **VERIFICADO**. La reproducción del verificador 9 y el escenario del verificador 10 ahora dan `degraded=True`, y el reintento del pánico sale `REFUSED`. La regla de la reserva cumple el invariante "con `degraded=False` y el mismo presupuesto, todo rechazo borrado hacia arriba cabe" (demostración y prueba diferencial abajo) |
| V10-02 (Baja) | **VERIFICADO**. `RUNNER_LOCAL.md` de la rama es igual al de `main`, y el contenido sacado está, idéntico, en el PR #8 (`c3a171c`) |
| V10-01 (Baja, residual que decide ian) | **Texto VERIFICADO, neutralidad NO VERIFICADA**. El plan describe bien lo que hace el código. Pero sí hay un test que lo fija, en el sentido de aceptar el residual: `test_entry_erases_its_own_limit_by_size[flood_tamper-True]`. Ver V11-03 |
| V3-01 | **VERIFICADO** |
| V6-01 | **VERIFICADO** |
| V7-01 | **VERIFICADO** |
| V8-01 | **VERIFICADO** |
| V9-02 | **VERIFICADO** |
| V9-03 | **VERIFICADO** |
| V9-04 | **VERIFICADO** |
| V9-05 | **NO VERIFICADO** sobre el commit nuevo. `SPRINT-02.md:57` sigue describiendo la regla de la ronda 10. Ver V11-02 |
| `docs/revisiones/PR-0005.md` | **PENDIENTE DE CONSOLIDAR**. Las líneas 12, 22, 61 y 76 siguen con V3-01 "lo decide ian", y no nombran V6-01 a V11 |

| Nuevo | Severidad | Veredicto | Resumen |
|---|---|---|---|
| V11-01 | Baja | CONFIRMADO | Con una reserva más chica que un P0, por ejemplo la de fábrica (`p0_reserve_bytes=0`), ningún evento del general borra el rechazo del P0. `degraded` parpadea en régimen normal de latidos aunque un reintento del pánico entraría: 11 pasos de 400 con el commit y 0 con la ronda 10. Es una falsa alarma, en la dirección segura |
| V11-02 | Baja | CONFIRMADO | `SPRINT-02.md:57` dice "En un límite más alto, solo si el rechazo sigue cabiendo después de esa entrada", que es la regla de la ronda 10 que el commit reemplazó |
| V11-03 | Baja | CONFIRMADO | El residual V10-01 está fijado por un test, en contra de lo que dicen la consigna y el informe del especificador ("no escribí un test que fije ese residual"). Si ian lo rechaza, hay que cambiar `test_entry_erases_its_own_limit_by_size[flood_tamper-True]` |

## Comprobaciones comunes

### Suite, cobertura, lint y tipos

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS
$ uv run pytest -q --cov --cov-report=term-missing --ignore=tests/load -p no:cacheprovider
packages/adapters/src/guardian_adapters/_retention.py       382      0     82      0  100.00%
packages/adapters/src/guardian_adapters/sqlite_store.py     743      0    214      0  100.00%
TOTAL                                                      2225      0    566      0  100.00%
Required test coverage of 100.0% reached. Total coverage: 100.00%
3151 passed, 1 skipped, 1 xfailed in 506.34s (0:08:26)
exit=0
$ uv run ruff check packages tests          → All checks passed!
$ uv run ruff format --check packages tests → 91 files already formatted
$ uv run mypy                               → Success: no issues found in 20 source files
$ uv run lint-imports                       → Contracts: 4 kept, 0 broken.
```

### Carga

```
$ uptime → load average: 1.05, 2.09, 2.46
$ uv run pytest -q -p no:cacheprovider --no-cov tests/load
E  AssertionError: regresión §0: mediana 1173 ev/s, IC (1074.0, 1239.4) frente a la base 1375.0 ev/s, IC [1345.1, 1449.2]
FAILED tests/load/test_validation_smoke.py::test_validation_throughput_meets_threshold_and_regression_rule
1 failed, 13 passed in 102.71s
```

Es el mismo fallo que vio el verificador 10, que también fallaba en `origin/main` en esta máquina. El commit no toca `parse_event`, `tools/` ni `tests/load`. Además había una corrida de mutmut en paralelo. Los 13 tests restantes, incluidos los de retención, pasan. **El gate de carga no queda en verde**: lo tiene que volver a correr el runner de CI o ian.

### No se debilitó ningún test

**Antes de comparar.** `diff docs/revisiones/PR-0005/test_retention_saturation_spec.antes-v10.py.txt <(git show ffcf53d:tests/spec/...)` no da salida: la copia guardada es literal. `git diff origin/main -- tests/ | grep -c "^-[^-]"` → `0`.

**Spec (`git diff ffcf53d -- tests/spec`, en `spec_diff.txt`).** Las líneas quitadas son docstrings y comentarios, más una línea de código:

- **`test_a_p0_entry_never_erases_downward`:** `roomy = _policy(size(fill) + 2000)` pasa a `_policy(size(fill) + 2000, critical=1000)`, y se agrega `assert gap >= size(critical_event)`. Con la reserva crítica en 0, la regla nueva no deja que el `protected` que entra borre el `critical`. Cambia la precondición, pero las aserciones de resultado son las mismas (`general_probe` saturado y `p0_probe` con `degraded is p0_probe_degraded`). El caso de reserva 0 o 1 B corta lo cubre el test nuevo de borde. Juicio: **adaptado al contrato, no debilitado**.
- **`test_general_entry_erases_a_p0_refusal_only_if_it_still_fits`:** solo cambian el docstring y un comentario. Con 200 B ahora no se borra, sino que el cálculo no marca, y las aserciones siguen valiendo. Ya no distingue un borrado de un no-borrado, como reconoce el especificador. Esa distinción la hacen los dos tests nuevos, que matan N2, N5 y N6 (ver la mutación). Juicio: **no debilitado**.
- **Nuevos:** `test_external_tampers_fill_the_room_of_a_p0_refusal_that_still_fitted` (×2) y `test_upward_erase_needs_the_reserve_between_the_limits` (×6).

**Unitario (`git diff ffcf53d -- tests/unit`).** Cambia `test_admission_clears_refusals_it_proves_and_only_upward`:

- se quita la semilla `usage = 600` y el `UPDATE usage SET bytes = 601`, porque la regla ya no depende de `used`;
- el rechazo `protected` de 300 pasa a 200, para que la reserva de 200 alcance y el caso siga probando el borrado;
- el caso que retiene `[0, 300, 0]` se mantiene, ahora por reserva;
- se agrega un caso `[0, 0, 101]`: una reserva crítica de 100 no alcanza para 101.

Juicio: **adaptado y reforzado**. Es el único test que mata N3 (S-26) y N9 (ver la mutación).

### Tests nuevos contra la ronda 10, la ronda 9 y la ronda 8

```
$ run_against.sh <árbol> tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
== v11/wt (90b81fb)  158 passed in 33.00s
== v11/r10 (ffcf53d)
FAILED spec::test_external_tampers_fill_the_room_of_a_p0_refusal_that_still_fitted[no_reserve]   (:210 assert False is True)
FAILED spec::test_external_tampers_fill_the_room_of_a_p0_refusal_that_still_fitted[reserve_100]  (:210 assert False is True)
FAILED spec::test_upward_erase_needs_the_reserve_between_the_limits[general_to_critical-one_byte_short]   (:1021 assert False is (1 == 1))
FAILED spec::test_upward_erase_needs_the_reserve_between_the_limits[general_to_protected-one_byte_short]  (ídem)
FAILED spec::test_upward_erase_needs_the_reserve_between_the_limits[protected_to_critical-one_byte_short] (ídem)
FAILED unit::test_admission_clears_refusals_it_proves_and_only_upward   (:1224 assert [0, 0, 0] == [0, 300, 0])
6 failed, 152 passed
== v10/r9   10 failed, 148 passed  (lo de la ronda 10 + small_reserve ×2, entries_without_a_budget y los 2 unitarios)
== v10/r8   16 failed, 142 passed  (incluidos los 3 casos -exact del test de borde)
```

Las predicciones del especificador ("Lo que no quedó probado") se cumplen exactamente. Con la ronda 10 fallan los 2 casos de `fill_the_room` y los 3 `one_byte_short`, siempre en la aserción de `degraded`, que es la que distingue.

### Mutación manual (`mutate11.py`, spec y unitario de retención)

```
N1 reserva con < en vez de <=                         -> MATADO (4) upward_erase...[*-exact] ×3, admission_clears...
N2 regla de la ronda 10 (cabe después)                -> MATADO (6) fill_the_room ×2, one_byte_short ×3, admission_clears...
N3 escalón por escalón (S-26)                         -> MATADO (1) admission_clears... (solo el unitario)
N4 reserva medida con size en vez de stored           -> MATADO (4)
N5 hacia arriba sin condición (ronda 9)               -> MATADO (8)
N6 hacia arriba nunca (ronda 8)                       -> MATADO (6)
N7 límite propio con policy.limit(cls)                -> VIVO (equivalente: TELEMETRY y FLOOD tienen el límite del general)
N8 V10-01: FLOOD en su límite exige caber después     -> MATADO (1) test_entry_erases_its_own_limit_by_size[flood_tamper-True]
N9 reserva contra el límite siguiente, no el alto     -> MATADO (1) admission_clears... (solo el unitario)
N10 borra también sin presupuesto (V9-02)             -> MATADO (2) entries_without_a_budget..., admission_without_a_budget...
copia borrada
```

Mueren 9 de 10, y el vivo es equivalente. La primera versión de N8 no compilaba (`2 errors during collection`); la corregí y la volví a correr aparte (`mutate11b.out`). La regla nueva no usa `used`, así que el orden entre `add_usage` y `count_admitted` (M6 de la ronda 10) ya no importa.

### Prueba diferencial contra `main`, la ronda 8 y la ronda 10

`diff_run11.py` es el generador del verificador 10 con dos cambios:

- reservas iniciales en {0, 100, 300, 390, 800, 1500} y crítica en {0, 50, 390, 400, 1000};
- un nuevo tipo de reapertura, `reserves`, que cambia las dos reservas.

`diff_cmp11.py` exige lo siguiente:

- todo menos `degraded` es igual paso a paso en HEAD, la ronda 8, la ronda 10 y el commit (estado, `used_bytes`, `by_class`, `refused`, `aggregated`, `ranges_dropped`, inbox, journal y `replay()`);
- `degraded` del commit es igual al modelo de la ronda 11;
- `deg(HEAD) ⇒ deg(r10) ⇒ deg(commit) ⇒ deg(r8)`;
- el invariante V9-01: con `degraded=False` y el mismo presupuesto que en el borrado, todo rechazo borrado hacia arriba y no reemplazado cabe.

```
$ bash v11/run_all11.sh 60 20       (60 semillas de 400 pasos y 20 de 600: 36 000 pasos)
80 líneas, 0 sin "OK"
extra=1602 menos_r8=17 mas_r10=14 borrados=69 arriba_borrados=8 arriba_retenidos=40
r10_hubiera_borrado=20 none_retenidos=5545 propio_sin_lugar=28 inv_chequeos=2 inv_s22=0
reaperturas: same 245, none 220, bigger 246, smaller 228, reserves 472
recibos: accepted 5729, refused 21930, aggregated 970, conflict 741, duplicate 36
```

**No hay ninguna diferencia con `main` en lo que se guarda, se rechaza o se cobra**, y `degraded` coincide con el modelo en cada paso. El invariante solo se pudo chequear 2 veces, porque los borrados hacia arriba son raros (8). Por eso agrego la demostración:

- `budget()` marca si `used ≥ limit(general)`, así que `degraded=False` implica `used < limit(general) ≤ limit(propio)`.
- Si se borró hacia arriba, con ese presupuesto vale `limit(propio) + s ≤ limit(alto)`.
- Entonces `used + s < limit(alto)`: el rechazo borrado cabe.

Lo único que lo rompe es un cambio de presupuesto entre el borrado y la lectura, que es S-22 y el plan lo acepta.

## V9-01: VERIFICADO

```
$ PYTHONPATH=<árbol>:tests python -B -m pytest v9/test_v9_repro.py -k v9_01 -s
== v11/wt (90b81fb)
final used 6101 general 6365 total 6365 hueco P0 264 panic 381 degraded True rec (0, 0, 381)   reintento del pánico: refused
final used 6101 general 6365 total 6465 hueco P0 364 panic 381 degraded True rec (0, 0, 381)   reintento del pánico: refused
final used 6101 general 6365 total 6746 hueco P0 645 panic 381 degraded False rec (0, 0, 0)    reintento del pánico: accepted
latido: accepted rec (0, 0, 381)
3 failed, 1 passed   (fallan las aserciones que fijaban el defecto: "assert True is False" en :183 y "assert 381 == 0" en :201)
== v11/r10   1 failed, 10 passed (el fallo es V9-02, cerrado; las de V9-01 pasan: el defecto sigue en la ronda 10)
== v10/r8    degraded True rec (0, 0, 381)
```

Ahora el commit da lo mismo que la ronda 8 en los dos casos de reserva chica, y en el de reserva igual al pánico borra y el reintento entra. También quedan cerrados:

- el escenario del verificador 10 (`test_external_tampers_fill_the_room...` pasa con el commit y falla con la ronda 10);
- la variante de reapertura S-22 del verificador 10 (`v10/repro::test_s22_...`), que ahora da `degraded True` y falla en la aserción que fijaba el defecto (`751 < 1048 and True is False`).

## V10-02: VERIFICADO

```
$ diff <(git show origin/main:docs/mantenimiento/RUNNER_LOCAL.md) <(git show 90b81fb:docs/mantenimiento/RUNNER_LOCAL.md) → rama == main
$ diff <(git show ffcf53d:docs/mantenimiento/RUNNER_LOCAL.md) <(git show c3a171c:docs/mantenimiento/RUNNER_LOCAL.md) → PR8 == contenido sacado de ffcf53d
$ git branch -a --contains c3a171c → docs/sprint-02-runner-gh, remotes/origin/docs/sprint-02-runner-gh
$ gh api repos/<repo>/pulls/8/files → docs/mantenimiento/RUNNER_LOCAL.md   (PR #8 open, docs/sprint-02-runner-gh)
```

Queda un único detalle: el historial de la rama todavía tiene el cambio en `ffcf53d` y su reversión en `90b81fb`. El diff contra `main` está limpio. Si ian fusiona con squash, no queda rastro.

## V10-01: texto VERIFICADO, neutralidad de los tests NO VERIFICADA

- **Código.** `count_admitted` borra en el propio límite sin condición (`higher is limit_cls or ...`).
- **Reproducción del verificador 10 con el commit:**
  ```
  tras tamper: used 754 general 1100 used+latido>general True degraded False rec (0, 0, 0)
  reintento del latido: refused degraded después True
  ```
- **Texto.** Es exactamente lo que describe §5.5: "un `tamper.detected` externo de 499 B que borra el rechazo de un latido de 495 B. Entonces `degraded` queda en `False` hasta el próximo rechazo, que vuelve a marcar". `refused` sigue subiendo. El texto describe bien el código.
- **Tests.** No es cierto que ningún test lo fije. `test_entry_erases_its_own_limit_by_size[flood_tamper-True]` comprueba `after < general < after + size(stored)` y exige `degraded is False`. El mutante N8, que corrige V10-01 para entradas FLOOD, muere solo por ese caso. Ver V11-03.

## Repaso

- **V3-01: VERIFICADO.**
  - `v6/test_v6_repro.py -k v3_01` → `primer REFUSED (276, 19328, True) final 19328 724 True`.
  - Pasan `test_compaction_rows_that_starve_heartbeats_degrade` y `test_endless_heartbeats_end_refused_and_degraded_below_the_limit`, dentro de los 158.
- **V6-01: VERIFICADO.**
  - `v6/test_v6_repro.py` → `3 failed, 8 passed`. Los 3 fallos son los mismos que ya explicaron los verificadores 7 a 10: esperan la regla de la ronda 5.
  - `attack9.py`, con `budget()` en `degraded=False` y latido sin lugar: commit 5, ronda 10 5, ronda 8 5, `main` 8.
- **V7-01: VERIFICADO.** `v7/test_v7_repro.py -k "v7_01 or none_budget"` → `[(763, True)] ×5 … 2 passed`.
- **V8-01: VERIFICADO.**
  - `v8/steady.py` da 0 pasos en `True` de 400 con el commit, 0 con la ronda 10, 13 con la ronda 8 y 0 con `main`.
  - `v8/test_v8_repro.py` → `1 failed, 19 passed`. El fallo es el test que exigía el parpadeo de la ronda 8.
- **V9-02: VERIFICADO.**
  - La reproducción falla en la aserción que fijaba el defecto (`:239`).
  - Muere N10.
  - En la prueba diferencial hubo 220 reaperturas sin presupuesto y ningún desajuste.
- **V9-03: VERIFICADO.** `steady_heartbeats...` y `heartbeats_that_enter...never_flag` fallan con la ronda 8 y pasan con el commit.
- **V9-04: VERIFICADO.** El test nuevo de borde agrega cobertura del borde `≤` (N1).
- **V9-05: NO VERIFICADO** sobre el commit nuevo.
  - El docstring C2b del spec y el docstring de `count_admitted` están al día. ADR-0014 no describe la regla y sigue siendo correcto.
  - `SPRINT-02.md:57` quedó con la regla de la ronda 10 (V11-02).

### Fallos a mitad de transacción

`v9/test_v9_repro.py` con el commit pasa los casos de fallo a mitad de transacción:

- `crash_around_an_erasing_accept[before_commit|after_commit]`;
- `batch_rollback_keeps_the_record`;
- `duplicate_and_conflict_do_not_erase`;
- `s21` y `sawtooth`.

`count_admitted` sigue dentro de la transacción de `receive`.

## Ambigüedades S-25 y S-26

- **S-25:** el contrato evalúa con el presupuesto de la entrada. El código usa `self._policy` en el momento de entrar, y el test de borde lo fija así, porque guarda el rechazo con otro presupuesto. Es consistente con S-22.
- **S-26:** el plan ya dice "comparado directo con cada límite más alto". El código compara directo, y el unitario lo fija: N3 (escalón por escalón) muere solo por `test_admission_clears...`, en el caso de crítico 300 con una reserva de 300 y protegido 200. El spec no lo separa, como dice el especificador.

La frase del plan "Lo que entra al límite de abajo nunca ocupa esa reserva, así que el rechazo cabe aunque después se llene" no es literal. Eventos `protected`, o P0 más chicos del mismo límite, sí pueden ocupar la reserva general → critical. Pero para eso hacen falta `used ≥ limit(general)`, y entonces `degraded` ya es `True` por la regla vieja (ver la demostración). La marca no se pierde. Conviene precisar el texto, sin cambiar el código.

## Hallazgos nuevos

### V11-01: con una reserva más chica que un P0, su rechazo hace parpadear `degraded` en régimen normal

- **Severidad:** Baja. Es una falsa alarma, en la dirección segura, y dura hasta que entra un P0 de ese límite y de ese tamaño o mayor. Pero pasa con la política de fábrica (`p0_reserve_bytes=0`, `critical_reserve_bytes=0`).
- **Enfoque:** parpadeo en régimen normal (V8-01 aplicado a P0).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `_retention.py`, `count_admitted`: `own + stored <= _limit(policy, higher)`. Con una reserva de 0, nunca se cumple para un rechazo de más de 0 B.
  - SPRINT-02-PLAN §5.5, "Cuándo se borra": no figura en "Costo".
- **Reproducción:** `v11/repro/p0_steady.py <reserva>`. Latidos llenan el inbox, un `panic.pressed` sale `REFUSED` y se llama a `process_inbox`. Después vienen 400 latidos con `process_inbox`, todos `ACCEPTED`. Al final se reintenta el pánico.
  ```
  == v11/wt   reserva 0  primer pánico: refused rec (501, 0, 381)
              latidos aceptados 400 / 400 pasos con degraded True: 11 rec (0, 0, 381)
              reintento del pánico: accepted degraded después False
  == v11/r10  ... pasos con degraded True: 0  rec (0, 0, 0)   reintento accepted
  == v10/r8   ... pasos con degraded True: 14                 reintento accepted
  == head     ... pasos con degraded True: 0                  reintento accepted
  ```
  En esos 11 pasos, `used + 381 > total`, pero la admisión compactaría y el pánico entraría. Es el mismo error de V8-01: la marca no cuenta lo que libera la compactación de la admisión.
- **Corrección propuesta:** la decide ian, porque es el reverso de V9-01.
  1. Aceptarlo en §5.5 "Costo": "con una reserva más chica que un P0, su rechazo puede marcar en régimen normal hasta que entre un P0 de su límite de ese tamaño o mayor". Agregar un test que lo fije, y una nota para el reducer del Sprint 3: un `DEGRADED` intermitente con `refused` quieto.
  2. O recomendar en el plan una reserva crítica de al menos el P0 más grande. Con eso, el caso solo se da al cambiar el presupuesto.

  No propongo volver a la regla de la ronda 10, porque reabre V9-01.

### V11-02: `SPRINT-02.md` describe la regla de la ronda 10

- **Severidad:** Baja (documentación).
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `docs/sprints/SPRINT-02.md:57`: "En un límite más alto, solo si el rechazo sigue cabiendo después de esa entrada".
- **Reproducción:** `grep -n "sigue cabiendo" docs/sprints/SPRINT-02.md`. El commit cambió en esa línea solo "PR #8" por "PR #9".
- **Corrección propuesta:** "En un límite más alto, solo si la reserva entre los dos límites alcanza para el rechazo (`limit(propio) + tamaño ≤ limit(alto)`)". Nombrar también V10-01 y V11 como pendientes de ian.

### V11-03: el residual V10-01 está fijado por un test, en el sentido de aceptarlo

- **Severidad:** Baja (proceso: un test fija una decisión que todavía es de ian).
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `tests/spec/test_retention_saturation_spec.py`, `test_entry_erases_its_own_limit_by_size[flood_tamper-True]`, alrededor de las líneas 793-817: `assert after < general < after + size(stored)` y después `_assert_not_degraded`. Del otro lado está el informe `especificador-ronda-11.md`, que dice "No escribí un test que fije ese residual en ningún sentido".
- **Reproducción:** el mutante N8, que en su propio límite hace que un `ACCEPTED` de FLOOD borre solo si el rechazo cabe después, muere por ese único caso:
  ```
  N8 V10-01: FLOOD en su límite exige caber después -> MATADO (1) test_entry_erases_its_own_limit_by_size[flood_tamper-True]
  ```
- **Corrección propuesta:** marcar ese caso en el docstring y en el plan como "depende de la decisión de ian sobre V10-01". Si ian rechaza el residual, el caso pasa a exigir `degraded=True`. Que lo cambie el especificador, no el autor.

## `docs/revisiones/PR-0005.md`

**Pendiente de consolidar.** Sigue con V3-01 como "lo decide ian" (líneas 12, 22, 61 y 76) y no incluye V6-01 a V10-02 ni este informe. No lo toqué.

## Comandos ejecutados (resumen)

```
git log --oneline -5; git diff --stat origin/main; git diff --stat ffcf53d; git diff ffcf53d -- packages docs/sprints tests
md5sum de los 4 archivos al empezar y md5sum -c al terminar → OK
diff antes-v10.py.txt vs git show ffcf53d:spec → idénticos
run_against.sh wt|r10|r9|r8 → 158 passed | 6 failed | 10 failed | 16 failed
v9/test_v9_repro.py en wt, r10 y r8; v10/repro en wt; v6, v7 y v8 repro; v8/steady.py y v9/attack9.py en wt, r10, r8 y head
v11/repro/p0_steady.py 0|100|300|381 en wt, r10, r8 y head
mutate11.py (y N8 aparte) → 9/10 matados, N7 equivalente
run_all11.sh 60 20 → 80 OK, 0 desajustes
uv run pytest --cov → 3151 passed, 1 skipped, 1 xfailed, 100 %
ruff, ruff format, mypy y lint-imports → OK
tests/load → 1 failed (validation_throughput, el mismo de entorno que en origin/main según el verificador 10), 13 passed
git diff / git branch --contains / gh api pulls/8/files (V10-02)
```
