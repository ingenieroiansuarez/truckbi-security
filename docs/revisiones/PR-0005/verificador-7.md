# Verificador 7 (V6-01, V6-02, V6-03 y V3-01)

Verificador independiente. No escribí la corrección, ni los tests del especificador, ni los hallazgos V3-01 y V6-01 a V6-03. Revisé la rama `fix/sprint-02-v3-01-degraded` con sus cambios sin commit:

- `git diff`: `docs/arquitectura/adr/0014-journal-sqlite.md`, `docs/sprints/SPRINT-02-PLAN.md`, `docs/sprints/SPRINT-02.md`, `packages/adapters/src/guardian_adapters/_retention.py`, `packages/adapters/src/guardian_adapters/sqlite_store.py` y `tests/unit/adapters/test_sqlite_store_retention.py`.
- Archivos nuevos: `tests/spec/test_retention_saturation_spec.py`, `especificador-ronda-6.md`, `especificador-ronda-7.md`, `test_retention_saturation_spec.antes-v6-01.py.txt` y `verificador-6.md`.

El contrato es SPRINT-02-PLAN §5.5, punto `budget().degraded`, sub-punto "saturado" (líneas 269 a 278).

Mientras trabajaba apareció modificado `docs/mantenimiento/RUNNER_LOCAL.md` (2 líneas agregadas y 1 borrada). No lo toqué y no es parte de esta corrección. Comprobé con `md5sum` que el código de producción y el spec no cambiaron durante la verificación.

No modifiqué código de producción ni tests del repo. No toqué `mutants/` ni corrí mutmut. Mis archivos están en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v7/`:

- `test_v7_repro.py`: reproducciones (8 tests).
- `mutate7.py` y `mutate7.out`: mutación manual sobre una copia del working tree (`v7/work/`).
- `diff_run7.py`, `diff_cmp7.py`, `run_all.sh` y `diff_results.txt`: prueba diferencial entre HEAD (`v7/head/`, sacado con `git archive HEAD`) y el working tree.

HEAD (`02407a0`) es igual a `origin/main`. La rama `main` local (`bcc713e`) está 28 commits atrás y es ancestro de HEAD. Por eso comparé contra HEAD.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V3-01 (Media) | **VERIFICADO**: el escenario original queda cerrado |
| V6-01 (Media) | **NO VERIFICADO**: la reproducción original queda cerrada, pero el mismo emisor externo sigue apagando `degraded` con un evento más por ciclo (V7-01) |
| V6-02 (Baja) | **VERIFICADO** |
| V6-03 (Baja) | ADR-0014: **VERIFICADO**. SPRINT-02.md: **VERIFICADO**, aunque promete algo que V7-01 desmiente. PR-0005.md: **PENDIENTE**, se consolida al final |

| Nuevo | Severidad | Veredicto | Resumen |
|---|---|---|---|
| V7-01 | Media | CONFIRMADO | El emisor de `identity.failed` reemplaza el rechazo del latido por un `REFUSED` propio de 64 B y después funde dos rangos (−64 B). Lo usado vuelve a la base, los latidos siguen `REFUSED` y `degraded` queda en `False` |
| V7-02 | Baja | CONFIRMADO | Con un valor de `totals.last_refused_class` fuera de 0 a 3, `budget()` lanza un `KeyError` sin traducir |
| V7-03 | Baja | CONFIRMADO | La documentación nombra una "expiración" que no existe, el docstring de `total()` está desactualizado y C7 tiene una redacción distinta en el plan y en el spec |

## Comprobaciones comunes

### Suite completa, cobertura, lint, tipos y carga

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS
$ uv run pytest -q -p no:randomly -p no:cacheprovider tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
116 passed in 17.46s

$ uv run pytest -q --cov --cov-report=term-missing --ignore=tests/load -p no:cacheprovider
packages/adapters/src/guardian_adapters/_retention.py       371      0     76      0  100.00%
packages/adapters/src/guardian_adapters/sqlite_store.py     740      0    212      0  100.00%
TOTAL                                                      2211      0    558      0  100.00%
Required test coverage of 100.0% reached. Total coverage: 100.00%
SKIPPED [1] tests/spec/test_retention_policy_spec.py:203: `total_bytes=None` es válido: sin presupuesto
XFAIL tests/adversarial/test_adv_0005_cde.py::test_adv0005_51_forged_compaction_hides_a_panic_without_trace - ADV-0005-51 / R23 ...
3109 passed, 1 skipped, 1 xfailed in 327.57s (0:05:27)
exit=0

$ uptime → load average: 0.92, 1.00, 1.11
$ uv run pytest -q -p no:cacheprovider --no-cov tests/load
14 passed in 92.30s (0:01:32)

$ uv run ruff check packages tests        → All checks passed!
$ uv run ruff format --check packages tests → 91 files already formatted
$ uv run mypy                              → Success: no issues found in 20 source files
$ uv run lint-imports                      → Contracts: 4 kept, 0 broken.
```

El `skip` y el `xfail` ya estaban antes, en archivos que esta rama no toca.

### No se debilitó ningún test

`git diff -- tests/` solo muestra líneas agregadas en `test_sqlite_store_retention.py` (114 inserciones, 0 borradas). Los tests unitarios de la ronda 6 nunca tuvieron commit. Contra HEAD no se borró ni se cambió ninguna aserción.

Comparé el spec con su versión anterior (`diff test_retention_saturation_spec.antes-v6-01.py.txt tests/spec/test_retention_saturation_spec.py`). Pasó de 13 funciones a 21, y de 19 casos a 33. Las 13 funciones anteriores quedan así:

| Antes | Ahora | Juicio |
|---|---|---|
| `endless_heartbeats`, `refused_after_the_journal_was_compacted`, `accepted_p0_does_not_clear`, `duplicate_and_process_inbox`, `a_fresh_store`, `saturation_does_not_change...` | Sin cambio de aserciones | Igual |
| `any_refused_by_space_marks_degraded` | Agrega `compactions() == []` | Más estricto |
| `aggregate_whose_rows_do_not_fit` | `used < general` y `degraded is True` pasan a `_assert_saturated(open_aggregates=True)`, que comprueba exactamente eso | Equivalente |
| `the_last_one_decides_inside_a_batch` | `no_order_inside_a_batch_clears_it`: `[grande, chico]` pasa de `False` a saturado y se agrega `used_bytes` exacto | Lo cambia el contrato (C3). "El último decide" sigue cubierto por `the_newest_refusal_replaces_the_previous_one` |
| `accepted_into_the_general_space_clears` | `..._does_not_clear_it`: el `False` final pasa a saturado; se mantienen `used_bytes` exacto y la comprobación de clase | Lo cambia el contrato (C3) |
| `aggregate_that_charges_new_rows_clears` | La mitad "sin filas nuevas" pasa a `aggregate_without_new_rows_does_not_clear_it`, ahora con `used_bytes == size(fill)` exacto. La mitad "+64 B limpia" pasa al ciclo de V6-01 | Más estricto y lo cambia el contrato |
| `saturation_survives_reopen` | En la tercera y la cuarta apertura, `False` pasa a saturado y se agrega `used_bytes` exacto | Lo cambia el contrato (C3) |
| `saturated_store_accepts_what_fits_like_any_other` | Tras la ignición que entra, `False` pasa a saturado y se agrega `used_bytes` | Lo cambia el contrato (C3) |

`_assert_saturated(open_aggregates=True)` solo relaja la condición "ninguna ventana tiene agregados". Comprobé que esa relajación no hace pasar los tests por la regla vieja (una ventana `blocked`). Con el mutante "`budget()` ignora la saturación", fallan 32 de los 33 casos del spec, entre ellos todos los que usan `open_aggregates=True`. El único que pasa es el de control:

```
$ (mutante N10 en v7/work) pytest tests/spec/test_retention_saturation_spec.py
32 failed, 1 passed in 2.39s
```

Las únicas aserciones que cambiaron son las que el contrato nuevo invierte. No encontré ninguna aserción que siga valiendo y se haya debilitado.

### Los tests nuevos detectan la implementación de la ronda 6

`v6/work/` guarda la implementación anterior, con `mark_room`. Corrí los tests actuales contra ella:

```
$ PYTHONPATH=v6/work/packages/... .venv/bin/python -m pytest -q --no-cov tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
FAILED ...::test_aggregates_that_open_and_merge_ranges_do_not_clear_it
FAILED ...::test_aggregates_that_open_and_merge_ranges_keep_saturation
... (18 en total)
18 failed, 98 passed in 17.23s
```

Esto cubre lo que el especificador no pudo comprobar: sus tests de V6-01 fallan con la regla vieja.

### La corrección no cambia qué se guarda ni qué se rechaza: prueba diferencial contra HEAD

Para `diff_run7.py` tomé el generador del verificador 6 y le agregué el tamaño y la clase de cada evento y los límites de cada clase. El flujo mezcla latidos, ignición, GNSS, `identity.failed`, `tamper.detected`, pánico y configuración, con huecos y reúso de secuencias, re-entregas, `process_inbox`, `compact_heartbeats`, saltos de reloj y reaperturas. Lo corrí con HEAD y con el working tree sobre la misma semilla. `diff_cmp7.py` compara paso a paso todo menos `degraded`: estado, `used_bytes`, `by_class`, `refused`, `aggregated`, `ranges_dropped`, inbox, journal y el `replay()` final. Para `degraded` exige la igualdad exacta `degraded_nuevo == degraded_HEAD or saturado`. `saturado` sale de un modelo del contrato nuevo: el último `REFUSED` guarda `(tamaño JSON, clase)`, o `(64, general)` si es de `flood`, y la marca vale `used + tamaño > limit(clase)`.

```
$ bash run_all.sh   (60 semillas con general 1500/3000/6000 B y 400 pasos; 30 con 8000/20000/40000 B y 600 pasos)
90 líneas "OK"; desajustes: 0
pasos 42000; con degraded nuevo=True y HEAD=False: 1819
recibos: accepted 2719, refused 30105, aggregated 1333, conflict 283, duplicate 33 (más 1645 re-entregas)
```

**No hubo ni una diferencia con HEAD en lo que se guarda, se rechaza o se cobra.** Además, `degraded` coincide con el modelo del contrato en los dos sentidos en los 42 000 pasos.

### Mutación manual de las líneas nuevas

`mutate7.py` corre sobre la copia `v7/work/`, nunca sobre el repo. Usa `tests/spec/test_retention_saturation_spec.py` y `tests/unit/adapters/test_sqlite_store_retention.py`:

```
N1 > a >=                         -> MATADO (test_compaction_that_makes_room_clears_it[room_left])
N2 sin rechazo = saturado         -> MATADO (test_endless_heartbeats_...)
N3 limit None satura              -> MATADO (test_saturation_uses_the_limit_of_the_refused_class)
N4 no guarda tamaño               -> MATADO (test_endless_heartbeats_...)
N5 no guarda clase                -> MATADO (test_p0_refusal_is_evaluated_with_its_class_limit[critical])
N6 clase por defecto PROTECTED    -> MATADO (test_endless_heartbeats_...)
N7 PROTECTED con límite CRITICAL  -> MATADO (test_small_general_event_after_a_p0_refusal_does_not_clear_it[protected])
N8 agregado mide JSON             -> MATADO (test_refused_aggregate_is_measured_by_its_rows_in_flood)
N9 evento siempre clase general   -> MATADO (test_p0_refusal_is_evaluated_with_its_class_limit[critical])
N10 budget ignora saturado        -> MATADO (test_endless_heartbeats_...)
N11 guarda solo el primero        -> MATADO (test_the_newest_refusal_replaces_the_previous_one[small_last])
N12 acumula                       -> MATADO (test_endless_heartbeats_...)
N13 guarda el máximo              -> MATADO (test_the_newest_refusal_replaces_the_previous_one[small_last])
N14 tamaño +1                     -> MATADO (test_compaction_that_makes_room_clears_it[room_left])
N15 tamaño -1                     -> MATADO (test_refused_after_the_journal_was_compacted_marks_degraded)
N16 CRITICAL con límite PROTECTED -> MATADO (test_saturation_uses_the_limit_of_the_refused_class)
```

16 de 16 matados. N13 ("guardar el máximo") se parece a la corrección que propongo para V7-01. Que lo mate un test confirma que hoy el contrato exige reemplazar el rechazo anterior, y por eso V7-01 necesita una decisión de ian.

### Reproducciones del verificador 6 con la corrección nueva

```
$ uv run pytest -q -p no:randomly -p no:cacheprovider --rootdir=. -c pyproject.toml v6/test_v6_repro.py
FAILED ::test_crash_before_commit_of_clearing_accept_keeps_mark   (línea 165: espera False tras un ACCEPTED chico)
FAILED ::test_reopen_with_bigger_budget_stays_degraded            (espera True con 10 MB: "reabierto con 10 MB: 367 False")
FAILED ::test_s02_summary_from_window_close_does_not_clear        (espera True tras compactar 4 latidos)
3 failed, 8 passed in 4.00s
```

Los tres fallan porque el contrato nuevo invierte lo que esperaban: un `ACCEPTED` ya no limpia la marca, y subir el presupuesto o compactar sí la limpian. No son defectos. Pasan `test_v3_01_original_repro`, `test_external_aggregates_keep_degraded_false_while_heartbeats_are_refused` (V6-01), `test_v6_02_...` y las de fallo a mitad de transacción.

## V3-01: VERIFICADO

```
$ uv run pytest ... v6/test_v6_repro.py -k original -s
primer REFUSED (276, 19328, True) final 19328 724 True
```

Los datos son los mismos de V3-01: `RetentionPolicy(19800, heartbeat_window_s=60)` y 1000 latidos. El primer `REFUSED` llega en el latido 276, con `used=19328 < 19800`, y ya da `degraded=True`. El test comprueba que `degraded` vale `True` en **todos** los `REFUSED` y que sigue en `True` al reabrir, cuando otro latido vuelve a salir `REFUSED`. Antes del primer rechazo vale siempre `False`. El test del autor `test_compaction_rows_that_starve_heartbeats_degrade` y el del especificador `test_endless_heartbeats_end_refused_and_degraded_below_the_limit` pasan. Los dos fallan con el mutante N10.

Fallos a mitad de transacción y reaperturas (`v7/test_v7_repro.py`, que pasan):

| Test | Escenario | Resultado |
|---|---|---|
| `test_crash_before_commit_keeps_the_previous_record` | Saturado por un latido. Un `REFUSED` nuevo muere antes del commit | `totals` sigue con `(refused=1, bytes=size(latido), clase=1)` y `degraded=True` al reabrir |
| `test_crash_after_commit_keeps_the_new_record` | Un `REFUSED` de pánico muere después del commit | El registro es `(2, size(pánico), 3)`. Al reabrir con un límite crítico que alcanza, `degraded=False` |
| `test_batch_rolled_back_restores_the_previous_record` | `receive_many([ignición, ignición, grande])` muere antes del commit | Se deshace todo: el registro anterior, `refused=1`, `degraded=True` y nada nuevo en el inbox (S-13) |

Sin presión de un atacante (V7-01), el escenario de V3-01 deja de dar `degraded=False` con el store rechazando, en marcha y después de reabrir.

## V6-01: NO VERIFICADO

La reproducción original pasa: `test_external_aggregates_keep_degraded_false_while_heartbeats_are_refused` da `tras cada par: [(763, True), (763, True), (763, True)] ... base 763`. El ciclo de abrir y fundir rangos ya no apaga la marca. También la cubren el spec `test_aggregates_that_open_and_merge_ranges_do_not_clear_it` y el unitario `test_aggregates_that_open_and_merge_ranges_keep_saturation`, que fallan con la implementación de la ronda 6.

El impacto de V6-01 sigue abierto, eso sí. El mismo emisor externo, con el mismo control sobre `device_id` y secuencia (T25), apaga `degraded` mientras los latidos siguen `REFUSED` y sin liberar espacio en neto. Solo necesita un evento más por ciclo (V7-01). SPRINT-02-PLAN §5.5 y SPRINT-02.md prometen justo que "un emisor externo no puede apagarlo alternando agregados que abren y funden rangos sin liberar espacio", y esa promesa no se cumple. Por eso no lo doy por cerrado.

## V6-02: VERIFICADO

El mutante original (`overhead > 0` → `overhead != 0` en la llamada a `mark_room`) ya no existe, porque `mark_room` se quitó. Ahora el caso "un agregado que funde rangos estando saturado no apaga la marca" lo cubren el spec `test_aggregates_that_open_and_merge_ranges_do_not_clear_it`, que comprueba `flood` y `used_bytes` exactos en cada +64/−64, y el unitario `test_aggregates_that_open_and_merge_ranges_keep_saturation` (`[0, 64, 0]` y `[True, True, True]`). Mi `test_v6_02_aggregate_that_merges_ranges_does_not_clear` también pasa. Los dos tests nuevos fallan con la implementación de la ronda 6, y los 16 mutantes de la lógica nueva mueren.

## V6-03

- **ADR-0014, línea 35: VERIFICADO.** Dice: "`degraded` se enciende si el espacio general está agotado, si un resumen no cupo o si el store está saturado, es decir, si el último `REFUSED` por espacio seguiría sin caber (V3-01 y V6-01, decisión de ian del 2026-11-14; SPRINT-02-PLAN §5.5)." Coincide con el código.
- **SPRINT-02.md, línea 57: VERIFICADO.** V3-01 pasa a decidido y se nombra V6-01. Pero la frase "un emisor externo no la puede apagar" es falsa por V7-01, así que hay que corregirla junto con V7-01.
- **`docs/revisiones/PR-0005.md`: PENDIENTE.** Las líneas 12, 22, 61 y 76 siguen con V3-01 "lo decide ian". Se consolida al final con este informe.

## Hallazgos nuevos

### V7-01: el emisor externo reemplaza el rechazo del latido y apaga `degraded`

- **Severidad:** Media (el mismo impacto que V6-01).
- **Enfoque:** A y E (T25).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `packages/adapters/src/guardian_adapters/_retention.py:352-357` (`count_refused` reemplaza siempre `last_refused_bytes` y `last_refused_class`).
  - `packages/adapters/src/guardian_adapters/sqlite_store.py:1062-1066` (el `REFUSED` de un agregado registra 64 B en `flood`).
  - Contrato: SPRINT-02-PLAN §5.5, sub-punto "El rechazo nuevo reemplaza al anterior" frente a la frase "un emisor externo no puede apagarlo ... sin liberar espacio".
- **Reproducción:** `v7/test_v7_repro.py::test_v7_01_external_emitter_replaces_the_refusal_and_clears_degraded`.
  - Estado inicial: store saturado por un latido (495 B), con un hueco de 100 B.
  - En cada ciclo, el emisor de `identity.failed` (dispositivo `sim-device-66`, conocido):
    1. Abre un rango con la secuencia `4+2k`: +64 B, y el hueco baja a 36 B.
    2. Intenta abrir otro con `6+2k`: sus 64 B no caben, así que sale `REFUSED`, y ese rechazo de 64 B en `flood` reemplaza al del latido.
    3. Funde dos rangos con `3+2k`: −64 B, y el hueco vuelve a 100 B ≥ 64.
  - Después de cada ciclo, `used_bytes` es exactamente la base y un latido sigue `REFUSED`, pero `degraded` es `False`:

  ```
  tras cada ciclo: [(763, False), (763, False), (763, False), (763, False), (763, False)] base 763 general 863
  E       AssertionError: [(763, False), (763, False), (763, False), (763, False), (763, False)]
  1 failed
  ```

  `test_s05_windows_with_aggregates_do_not_explain_the_true` muestra el mismo estado con una sola ventana abierta (`aggregated=[3]`): `degraded=False`, y el latido siguiente sale `REFUSED`. Las ventanas con agregados no sostienen la marca (S-05).
- **Impacto:**
  - Basta con 3 eventos agregados por cada latido rechazado, que no ocupan nada en neto, para que `degraded` pase casi todo el tiempo en `False` mientras no se registra ningún latido. Es el síntoma de V3-01, provocado desde afuera.
  - El hueco inicial no importa: el atacante lo achica por debajo de 64 B con agregados de dispositivos nuevos (64 B cada uno, ADV-0005-53).
  - Va en la dirección segura: nada se descarta en silencio, `refused` sigue subiendo y la secuencia queda en los rangos. Por eso no es Alta.
  - El contrato se contradice. El sub-punto "reemplaza" (y el test `test_the_newest_refusal_replaces_the_previous_one[small_last]`) permite exactamente esto, y la frase de V6-01 lo prohíbe. La decisión es de ian.
- **Corrección propuesta (cambia el contrato):**
  - Un `REFUSED` nuevo reemplaza al guardado solo si el guardado ya cabe hoy, o si el nuevo es más difícil de satisfacer, es decir, si `used + tamaño − limit(clase)` es mayor.
  - Otra forma: guardar, por clase, el mayor tamaño rechazado que todavía no cabe, y descartarlo solo cuando quepa.
  - Con cualquiera de las dos, un rechazo chico provocado desde afuera ya no tapa el del latido. Cuesta extender C7: un rechazo enorme queda hasta que el espacio alcance, también en la dirección segura.
  - Hay que cambiar `test_the_newest_refusal_replaces_the_previous_one[small_last]` y agregar esta reproducción como test.
  - Si se prefiere no cambiar el reemplazo, otra opción es que un `REFUSED` de `flood` (las filas de un agregado, que vienen de afuera) nunca reemplace el rechazo de un evento de otra clase.

### V7-02: una clase guardada fuera de rango rompe `budget()` con `KeyError`

- **Severidad:** Baja.
- **Enfoque:** C y D (integridad de la base, ADV-0005-51 y R23).
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `packages/adapters/src/guardian_adapters/_retention.py:366` (`policy.limit(_RANK_CLASS[rank])`).
- **Reproducción:** `v7/test_v7_repro.py::test_v7_02_unknown_refused_class_breaks_budget`. Saturo el store, cambio a 4 la fila `totals.last_refused_class` (`UPDATE totals SET value = 4 ...`), lo reabro y llamo a `budget()`:

  ```
  budget() lanzó builtins KeyError 4
  packages/adapters/src/guardian_adapters/_retention.py:366: KeyError
  ```

- **Impacto:**
  - `SqliteEventStore.budget()` solo traduce `sqlite3.Error`, así que el `KeyError` llega crudo a quien lea la salud: el reducer del Sprint 3.
  - Quien puede escribir la base ya está en el modelo de amenazas (R23). Con un valor inválido, la señal de salud se cae con una excepción inesperada en vez de dar `degraded=True` o un error del store.
  - El `CHECK (value >= 0)` de `totals` no acota el rango.
- **Corrección propuesta:** que un rango desconocido en `_saturated` se trate como saturado, en la dirección segura, o que lance el error traducido del store (`JournalCorrupted` o equivalente). Además, un test.

### V7-03: documentación inexacta en la corrección nueva

- **Severidad:** Baja.
- **Enfoque:** H.
- **Veredicto:** CONFIRMADO.
- **Ubicación y cita:**
  - SPRINT-02-PLAN.md:274: "Se apaga cuando el espacio deja lugar ...: al subir el presupuesto, o al liberar con la compactación o la expiración." No existe ningún mecanismo de expiración: `grep -rn -i "expira"` en `docs` y `packages` solo encuentra esa línea. Es S-10 del especificador. Hay que quitar "o la expiración" o definir qué expira.
  - `_retention.py`, docstring de `total()`: "Contador monótono `aggregated` o `refused`." Ahora también lee `last_refused_bytes` y `last_refused_class`, que no son monótonos (el comentario de las líneas 58 y 59 lo dice).
  - C7 tiene una redacción distinta en el plan y en el spec. El plan (línea 278) dice "mientras el presupuesto no alcance para ese evento, o hasta que otro `REFUSED` lo reemplace". El docstring del spec dice solo "hasta que otro `REFUSED` lo reemplace". Los tests siguen al plan (S-14), así que solo hay que alinear el docstring.
  - SPRINT-02.md:57 y SPRINT-02-PLAN.md:274 afirman que un emisor externo no puede apagar la marca. Ver V7-01.
- **Corrección propuesta:** ajustar esas tres frases y el docstring.

## Ambigüedades abiertas del especificador

| Ambigüedad | Qué comprobé | Resultado |
|---|---|---|
| S-05 (ventana con agregados sin resumen intentado) | `test_s05_...` y el mutante N10 | Una ventana abierta con agregados no degrada: solo `blocked` degrada. La relajación `open_aggregates=True` del spec no tapa ningún fallo (32 de 33 fallan con N10). En V7-01 la marca se apaga aunque haya agregados abiertos |
| S-06 (desborde de anomalía) | `v6/test_s06_anomaly_overflow_does_not_mark` sigue pasando | El desborde es `CONFLICT` y no toca el registro: `refused=0` y `degraded=False`. Cumple |
| S-07 (solo `REFUSED` por espacio) | `grep "ReceiptStatus.REFUSED" sqlite_store.py` | Solo hay dos `return ReceiptStatus.REFUSED` (líneas 1066 y 1072), los dos por espacio y los dos llaman a `count_refused`. No hay otra causa |
| S-10 (expiración) | grep | No existe. Ver V7-03 |
| S-11 (agregado con más de una fila) | Código de `aggregation_overhead` y `_new_ranges`, y `test_s11_...` | Un dispositivo nuevo no tiene rangos, así que cobra solo la fila de `devices` (64 B). Uno conocido cobra +64, 0 o −64. El tamaño de un agregado rechazado siempre es 64 B: el registro queda `(1, 64, 1)`. El caso de 128 B no puede pasar |
| S-12 (`total_bytes=None`) | `test_none_budget_never_saturates_and_keeps_the_record` | `fits` nunca rechaza y `_saturated` da `False`. Al reabrir con `None` (o con `RetentionPolicy()`), `degraded=False` y los eventos entran. Al volver al presupuesto chico, el registro sigue y vuelve a dar `True` |
| S-13 (lote que falla) | `test_batch_rolled_back_restores_the_previous_record` y los dos tests de fallo | El registro va en la transacción del recibo: un fallo antes del commit lo deja como estaba |
| S-14 (C7 frente a C3 y C5) | Spec `test_bigger_budget_on_reopen_...[room_left]` y `test_refusal_bigger_than_the_whole_class_...`; unitario `test_saturation_lasts_while_the_refused_size_does_not_fit` | El código sigue la lectura del plan aclarado: con más presupuesto, se evalúa con el límite nuevo. Solo queda el desfase del docstring (V7-03) |

## Otros intentos que no rompieron nada

- **`degraded=False` mientras el store rechaza, sin atacante:** justo después de cualquier `REFUSED`, la marca es `True`. `fits()` ya compactó, y `budget()` usa el mismo `used`. Puede apagarse cuando un rechazo más chico reemplaza a uno más grande y luego se libera espacio, pero eso lo permite el contrato (`test_the_newest_refusal_replaces_the_previous_one[small_last]`). Sin atacante se corrige solo con el siguiente rechazo.
- **Clases:** `CONTEXT`, `TELEMETRY` y `FLOOD` comparten el rango 1 y `limit(...)` les da el mismo valor (`total − p0_reserve`). Pánico usa el límite crítico y configuración el protegido (N5, N7, N9 y N16 matados).
- **Marca de agua y vuelta atrás:** las filas nuevas de `totals` no entran en `_SQL_RECEIVED`, que solo lee `name='aggregated'` (`sqlite_store.py:139`).

## Comandos ejecutados (resumen)

```
git status; git diff --stat; git diff; git rev-parse HEAD main origin/main; git merge-base --is-ancestor main HEAD
diff test_retention_saturation_spec.antes-v6-01.py.txt tests/spec/test_retention_saturation_spec.py
uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py → 116 passed
uv run pytest ... v6/test_v6_repro.py → 8 passed, 3 failed (lo que invierte el contrato nuevo)
uv run pytest ... v7/test_v7_repro.py → 6 passed, 2 failed (V7-01 y V7-02, a propósito)
(spec + unidad contra v6/work, la ronda 6) → 18 failed, 98 passed
python mutate7.py → 16 mutantes, 16 matados
bash run_all.sh (90 semillas, 42000 pasos) → 0 desajustes
uv run pytest -q --cov --ignore=tests/load → 3109 passed, 1 skipped, 1 xfailed; cobertura 100.00 %
uv run pytest -q tests/load → 14 passed
ruff check, ruff format --check, mypy, lint-imports → limpios
```

No hice commit ni push. No toqué `mutants/` ni corrí mutmut.
