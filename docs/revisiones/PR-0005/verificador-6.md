# Verificador 6 (V3-01)

Verificador independiente. No escribí la corrección, ni los tests del especificador, ni el hallazgo V3-01. Revisé la rama `fix/sprint-02-v3-01-degraded` con sus cambios sin commit (`git diff`: `SPRINT-02-PLAN.md`, `_retention.py`, `sqlite_store.py`, `test_sqlite_store_retention.py`; archivos nuevos: `tests/spec/test_retention_saturation_spec.py`, `especificador-ronda-6.md`). Contrato: SPRINT-02-PLAN §5.5, punto `budget().degraded`, sub-puntos sobre "saturado" y aclaraciones S-01 a S-09.

No modifiqué código de producción ni tests del repo. No toqué `mutants/` ni corrí mutmut. Mis tests y scripts están en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/v6/`:

- `test_v6_repro.py`: reproducciones (11 tests).
- `mutate.py`: mutación manual sobre una copia del working tree (`v6/work/`).
- `diff_run.py`, `diff_run_big.py`, `diff_cmp.py`: prueba diferencial entre HEAD (`v6/head/`, de `git archive HEAD`) y el working tree.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V3-01 (Media), "Corregido" | **VERIFICADO**, con dos hallazgos nuevos sobre los límites del contrato y de los tests (V6-01 y V6-02) y uno de documentación (V6-03) |

| Nuevo | Severidad | Veredicto | Resumen |
|---|---|---|---|
| V6-01 | Media | CONFIRMADO | Un emisor externo de `identity.failed` deja `degraded` en `False` mientras todos los latidos siguen `REFUSED`, sin que el uso neto cambie: abre un rango (+64 B, quita la marca) y lo funde (-64 B). Cumple el contrato al pie de la letra; el problema está en el contrato |
| V6-02 | Baja | CONFIRMADO | Sobrevive el mutante `overhead > 0` → `overhead != 0`: ningún test cubre un `AGGREGATED` que funde rangos (`overhead < 0`) estando saturado |
| V6-03 | Baja | CONFIRMADO | ADR-0014 y SPRINT-02.md no reflejan la decisión ni el comportamiento nuevo de `degraded` |

## V3-01: VERIFICADO

### 1. La reproducción original ya no falla

Repetí el escenario de `probe2.py` del verificador 3: `RetentionPolicy(19800, heartbeat_window_s=60)` y 1000 latidos, uno por minuto, con `process_inbox()` después de cada uno (`test_v3_01_original_repro`). Las cifras coinciden con las de V3-01, pero ahora `degraded` es `True`:

```
primer REFUSED (276, 19328, True) final 19328 724 True
```

Es decir: primer `REFUSED` en el latido 276, con `used=19328 < 19800` y `degraded=True`; al final `refused=724` y `degraded=True`. El test también comprueba que `degraded` es `True` en **todos** los `REFUSED`, que un latido nuevo sigue `REFUSED` y que, al reabrir, `degraded` sigue en `True` y otro latido sale `REFUSED`. Antes del primer `REFUSED`, con `used < general`, `degraded` es siempre `False`.

### 2. Los tests nuevos fallan en HEAD y pasan con la corrección

En la rama:

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
101 passed in 16.98s
```

Contra una copia de HEAD (`git archive HEAD` en `v6/head/`, con los tests nuevos copiados encima y `PYTHONPATH` apuntando a los paquetes de HEAD; confirmé que se cargaba `v6/head/.../_retention.py` sin `mark_room`):

```
$ PYTHONPATH=$H/packages/... uv run --project /home/claude/truckbi-security pytest -q -p no:randomly \
    --rootdir=$H -c $H/pyproject.toml tests/spec/test_retention_saturation_spec.py v6/test_v6_repro.py
FAILED tests/spec/test_retention_saturation_spec.py::... (los 18 que espera el especificador)
FAILED ::test_v3_01_original_repro - assert False
FAILED ::test_crash_after_commit_of_refusal_keeps_mark - assert (1, False) ==...
FAILED ::test_crash_before_commit_of_clearing_accept_keeps_mark - assert (1, ...
FAILED ::test_batch_rolled_back_by_crash_is_all_or_nothing - assert (1, False...
FAILED ::test_reopen_with_bigger_budget_stays_degraded - AssertionError: asse...
FAILED ::test_external_aggregates_keep_degraded_false_while_heartbeats_are_refused
24 failed, 2 passed in 4.62s
```

(Esa corrida fue antes de que agregara mis tests S-02, S-04, S-06 y V6-02.) Pasan en HEAD solo `test_a_fresh_store_is_not_saturated_after_reopen` y `test_crash_before_commit_of_refusal_leaves_no_mark`, que esperan `False`.

Los tests unitarios del autor contra HEAD:

```
FAILED ...::test_refusal_marks_saturated_until_general_space_takes_an_event
FAILED ...::test_saturation_survives_a_reopen
FAILED ...::test_only_an_aggregate_that_charges_rows_clears_saturation
FAILED ...::test_refused_aggregate_marks_saturation
FAILED ...::test_compaction_rows_that_starve_heartbeats_degrade
5 failed, 77 passed in 15.76s
```

`test_accepted_p0_does_not_clear_saturation` pasa también en HEAD: tras el P0, `used = one + size(panic) ≥ general = one + 10`, así que el `True` lo explica la regla vieja y el test no prueba la regla del P0. No es un hueco de la compuerta, porque el test de especificación `test_accepted_p0_does_not_clear_degraded` sí la prueba con `used < general` y mata los mutantes M1, M7 y M8 (ver abajo). Queda como observación.

### 3. No se debilitó ningún test existente

```
$ git diff --stat -- tests/
 tests/unit/adapters/test_sqlite_store_retention.py | 86 ++++++++++++++++++++++
 1 file changed, 86 insertions(+)
$ git diff -- tests/unit/adapters/test_sqlite_store_retention.py | grep '^-'
--- a/tests/unit/adapters/test_sqlite_store_retention.py
```

Solo hay líneas agregadas. No se tocó ningún otro test, ni umbral, ni `skip` ni `xfail`.

### 4. Suite completa, cobertura, lint y tipos

```
$ uv run pytest -q --cov --cov-report=term-missing --ignore=tests/load -p no:cacheprovider
TOTAL                                                      2208      0    560      0  100.00%
Required test coverage of 100.0% reached. Total coverage: 100.00%
SKIPPED [1] tests/spec/test_retention_policy_spec.py:203: `total_bytes=None` es válido: sin presupuesto
XFAIL tests/adversarial/test_adv_0005_cde.py::test_adv0005_51_forged_compaction_hides_a_panic_without_trace - ADV-0005-51 / R23: riesgo aceptado por ian ...
3094 passed, 1 skipped, 1 xfailed in 336.01s (0:05:36)
exit=0
```

El `skip` y el `xfail` vienen de antes, de archivos que esta rama no toca. `_retention.py` y `sqlite_store.py` tienen 100 % de líneas y ramas.

Carga: la primera corrida completa (`pytest -x --cov`) falló en `tests/load/test_validation_smoke.py` (`mediana 656 ev/s < 50 % de la base`, base 1375). Ese test mide la validación de contratos, que esta rama no toca, y en ese momento corría mutmut en paralelo (load average ≈ 3 con 4 CPU). Lo repetí con la máquina más libre:

```
$ uptime   → load average: 0.44, 0.79, 0.99
$ uv run pytest -q -p no:cacheprovider tests/load
14 passed in 92.26s (0:01:32)
```

Lint y tipos:

```
$ uv run ruff check packages tests        → All checks passed!
$ uv run ruff format --check packages tests → 91 files already formatted
$ uv run mypy                              → Success: no issues found in 20 source files
```

### 5. La corrección no cambia qué se guarda ni qué se rechaza (C6): prueba diferencial

`diff_run.py` genera, con semilla fija, un flujo de 400 o 600 pasos: latidos, `ignition.changed`, `connectivity.gnss_lost`, `identity.failed`, `tamper.detected`, `panic.pressed` y `config.applied`, de dispositivos al azar, con huecos y reúso de secuencias, re-entregas, `process_inbox`, `compact_heartbeats`, saltos de reloj que cierran ventanas y reaperturas. Lo corrí con HEAD y con el working tree sobre la misma semilla. `diff_cmp.py` compara paso a paso todo menos `degraded`: estado del recibo, `used_bytes`, `by_class`, `refused`, `aggregated`, `ranges_dropped`, `inbox_pending`, `journal_count` y el `replay()` final. Además comprueba que `degraded_nuevo == degraded_HEAD or saturado`, con `saturado` calculado por un modelo del contrato: se pone con un `REFUSED`; se quita con un `ACCEPTED` de `flood`, `context` o `telemetry`, o con un `AGGREGATED` que subió el bucket `flood`.

```
60 semillas, presupuesto general 1500/3000/6000 B → 60 × "OK"
30 semillas, presupuesto general 8000/20000/40000 B → OK (ver nota)
pasos 42000 desajustes 0
```

Recibos ejercitados (suma de las dos tandas): `ACCEPTED` 2682, `REFUSED` 30147, `AGGREGATED` 1336, `CONFLICT` 294, `DUPLICATE` 30, más 1333 pasos en que la corrección puso `degraded=True` donde HEAD daba `False`. Nota: la semilla 123 dio un desajuste con la primera versión del modelo. Era un fallo del modelo, no de la implementación: una re-entrega de un evento antes `REFUSED` salió `AGGREGATED` con +64 B en `flood`, que el contrato cuenta como "entró al espacio general". Con el modelo corregido para re-entregas quedaron 0 desajustes en los 42 000 pasos. **No hubo ni una diferencia entre HEAD y la rama en lo que se guarda, se rechaza o se cobra.**

### 6. Persistencia: reabrir y fallar a mitad de transacción (C5)

La marca es la fila `saturated` de `totals`, y se escribe en la misma transacción que el recibo. Lo probé con `fault_hook` (`test_v6_repro.py`):

| Test | Escenario | Resultado |
|---|---|---|
| `test_crash_before_commit_of_refusal_leaves_no_mark` | El `REFUSED` muere antes del commit | Al reabrir: `refused=0`, `degraded=False`. La marca se deshace con el recibo |
| `test_crash_after_commit_of_refusal_keeps_mark` | Muere después del commit, sin ACK | Al reabrir: `refused=1`, `degraded=True` |
| `test_crash_before_commit_of_clearing_accept_keeps_mark` | Saturado; el `ACCEPTED` que limpiaría muere antes del commit | Al reabrir sigue saturado e `inbox_pending()==1`. Un `ACCEPTED` real lo limpia y sigue limpio al reabrir |
| `test_batch_rolled_back_by_crash_is_all_or_nothing` | Saturado; `receive_many([cabe, no_cabe])` muere antes del commit | Al reabrir: `refused=1`, `degraded=True`, igual que antes del lote |
| `test_reopen_with_bigger_budget_stays_degraded` | Saturado; se reabre con 10 MB | `used=367`, `degraded=True` (aclaración S-08) |

Todos pasan. La fila `saturated` no entra en `_SQL_RECEIVED` ni en la marca de agua, porque esta solo lee `totals.name='aggregated'`. Tampoco altera la detección de vuelta atrás. `totals.value` tiene `CHECK (value >= 0)` y la marca solo vale 0 o 1.

### 7. Cumplimiento del contrato y de S-01 a S-09

Rutas de código (`sqlite_store.py` y `_retention.py`):

- `count_refused` es el único lugar que pone la marca, y lo llaman los dos únicos `return ReceiptStatus.REFUSED` (`sqlite_store.py:1067` y `1076`). C2 se cumple: cualquier clase, y también un agregado cuyas filas no caben.
- `mark_room` solo se llama después de un `ACCEPTED` que no es P0 (`sqlite_store.py:1080-1083`) y después de un `AGGREGATED` con `overhead > 0` (`sqlite_store.py:1070-1072`). C3 y C4 se cumplen.
- `close_windows`, `_store_summary`, `_anomaly`, `compact`, `_move_inbox` y `open()` no tocan la marca. S-02, S-04, S-06 y S-08 se cumplen.

Tests propios que lo confirman (todos pasan):

| Aclaración | Test | Qué comprueba |
|---|---|---|
| S-01 | spec `test_aggregate_that_charges_new_rows_clears_degraded`; mío `test_v6_02_...` | Un `AGGREGATED` sin filas nuevas y uno que funde rangos no quitan la marca |
| S-02 | `test_s02_summary_from_window_close_does_not_clear` | El resumen entra (`flood 396 -> 959`, `used 1582 de 2851`), no quedan ventanas abiertas y `degraded` sigue en `True` |
| S-04 | `test_s04_s06_conflict_anomaly_and_compaction_do_not_clear`, `test_s02_...` | `CONFLICT`, `DUPLICATE`, `compact_heartbeats()` (con 0 y con 4 latidos compactados) y `process_inbox()` no la quitan |
| S-06 | `test_s04_s06_...`, `test_s06_anomaly_overflow_does_not_mark` | Una anomalía guardada (`anomalies == size(reuse)`) no la quita; un desborde en `anomaly_overflow` no la pone (`refused=0`, `degraded=False`) |
| S-08 | `test_reopen_with_bigger_budget_stays_degraded` | Reabrir con otro presupuesto no la quita |
| S-09 | `test_s04_s06_...` y spec `test_any_refused_by_space_marks_degraded[telemetry]` | Un `REFUSED` sin nada que compactar la pone |
| S-03, S-05, S-07 | spec `test_accepted_p0_does_not_clear_degraded`, `test_aggregate_whose_rows_do_not_fit_marks_degraded` | Se cumplen tal como están escritas. S-07: no hay otro `REFUSED` que el de espacio |

```
$ uv run pytest -q -p no:randomly -p no:cacheprovider --rootdir=. -c pyproject.toml v6/test_v6_repro.py
FAILED ::test_external_aggregates_keep_degraded_false_while_heartbeats_are_refused
1 failed, 10 passed
```

El único que falla es la reproducción de V6-01, y falla a propósito.

### 8. Mutación manual de las líneas nuevas

Corrí `mutate.py` sobre la copia `v6/work/`, nunca sobre el repo, con `tests/spec/test_retention_saturation_spec.py` y `tests/unit/adapters/test_sqlite_store_retention.py`:

```
M1 P0 tambien limpia -> MATADO   (test_accepted_p0_does_not_clear_degraded[critical])
M2 ACCEPTED no limpia -> MATADO  (test_the_last_one_decides_inside_a_batch)
M3 todo AGGREGATED limpia -> MATADO (test_aggregate_that_charges_new_rows_clears_degraded)
M4 AGGREGATED nunca limpia -> MATADO (idem)
M5 REFUSED no marca -> MATADO    (test_endless_heartbeats_...)
M6 budget ignora marca -> MATADO (idem)
M7 PROTECTED limpia -> MATADO    (test_accepted_p0_does_not_clear_degraded[protected])
M8 CRITICAL limpia -> MATADO     (test_accepted_p0_does_not_clear_degraded[critical])
M9 mark_room no hace nada -> MATADO (test_the_last_one_decides_inside_a_batch)
M10 marca no persiste (ON CONFLICT DO NOTHING) -> MATADO (test_endless_heartbeats_...)
M11 limpia con overhead<0 (overhead != 0) -> VIVO ['101 passed in 17.09s']
```

M11 es V6-02.

### Veredicto sobre V3-01

**VERIFICADO.** El escenario original ya no deja `degraded=False` con el store rechazando, ni en marcha ni después de reabrir. La corrección no cambia qué se guarda ni qué se rechaza: 42 000 pasos diferenciales contra HEAD sin ninguna diferencia. La marca es atómica con el recibo ante un fallo a mitad de transacción. La implementación cumple §5.5 y S-01 a S-09. No se debilitó ningún test, la cobertura sigue en 100 % y lint, tipos y carga pasan.

## Hallazgos nuevos

### V6-01: un emisor externo apaga `degraded` mientras los latidos siguen rechazados

- Severidad: Media
- Enfoque: A, E (T25)
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/sqlite_store.py:1070-1072` (`if overhead > 0: _retention.mark_room(conn)`); contrato: SPRINT-02-PLAN §5.5, sub-punto "Lo quita solo ... un `AGGREGATED` que cobró filas nuevas (`overhead > 0`)".
- Reproducción: `v6/test_v6_repro.py::test_external_aggregates_keep_degraded_false_while_heartbeats_are_refused`. Saturado por un latido `REFUSED`, con un hueco de 100 B, menor que un latido (495 B) y que un `identity.failed` (396 B). Un emisor de `identity.failed` alterna la secuencia `4+2k` (rango nuevo, +64 B, `overhead > 0`: quita la marca) y la `3+2k` (funde dos rangos, -64 B). Después de cada par, `used_bytes` vuelve exactamente a lo que era y un latido sigue `REFUSED`, pero `degraded` es `False`:

  ```
  tras cada par: [(763, False), (763, False), (763, False)] ... base 763
  E   AssertionError: [(763, False), (763, False), (763, False), (763, False), (763, False), (763, False), ...]
  1 failed
  ```

- Impacto: `identity.failed` y `tamper.detected` se disparan desde afuera (T25), y el `device_id` y la secuencia los elige quien envía. Con un par de eventos agregados por cada latido rechazado, que no ocupan espacio en neto, `degraded` pasa casi todo el tiempo en `False` mientras el store no registra ningún latido. Es exactamente el síntoma de V3-01: una pérdida de disponibilidad del registro sin señal de salud. Para el reducer del Sprint 3, que muestrea `degraded`, lo provoca un tercero. Va en la dirección segura: nada se descarta en silencio, `refused` sigue subiendo y la secuencia de ataque queda en los rangos. Por eso no es Alta. Sin atacante pasa algo parecido, de forma acotada: un evento chico que todavía cabe en el hueco (un `ACCEPTED` de contexto, o un agregado que paga 64 B) quita la marca aunque los latidos sigan sin caber. La marca vuelve en el siguiente `REFUSED`, así que `degraded` parpadea. Esto cumple el contrato tal como está escrito, así que la decisión es de ian.
- Corrección propuesta (cambia el contrato, la decide ian): que la marca diga "no cabe lo último que se rechazó" en vez de "pasó un `REFUSED`". Por ejemplo, guardar el tamaño del último `REFUSED` (`refused_need`) y que `degraded` sea `True` mientras `limit(CONTEXT) - used_bytes < refused_need`; un `ACCEPTED` no P0 de un tamaño igual o mayor la renueva. Así un agregado de 64 B no la apaga si un latido de 495 B sigue sin caber. Además cubre S-08 (reabrir con un presupuesto mayor la apaga sola) y la compactación manual. Lo mínimo sería que solo un `ACCEPTED` no P0 quite la marca, nunca un `AGGREGATED`. Pero eso no evita el parpadeo con eventos chicos legítimos.

### V6-02: sobrevive el mutante "un agregado que funde rangos quita la marca"

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/sqlite_store.py:1070` (`if overhead > 0:`); faltan tests en `tests/spec/test_retention_saturation_spec.py` y `tests/unit/adapters/test_sqlite_store_retention.py`.
- Reproducción: con `if overhead != 0:` en la copia `v6/work/` pasan los 101 tests de spec y unidad (`M11 ... -> VIVO ['101 passed in 17.09s']`). El contrato dice que lo quita "solo" un `AGGREGATED` con `overhead > 0`, y la aclaración S-01 dice "ni un `AGGREGATED` sin filas nuevas". Mi test `v6/test_v6_repro.py::test_v6_02_aggregate_that_merges_ranges_does_not_clear` (saturado; un agregado funde dos rangos, `flood` baja 64 B; `degraded` tiene que seguir en `True`) pasa con la corrección y mata el mutante:

  ```
  (corrección) 1 passed, 10 deselected in 0.53s
  (mutante M11) FAILED ::test_v6_02_aggregate_that_merges_ranges_does_not_clear - AssertionEr...  (línea 322: assert b.degraded is True)
  ```

- Impacto: una regresión que hiciera que liberar bytes quite la marca no la detectaría ningún test. mutmut también lo marcaría como superviviente, porque usa `tests/unit` y `tests/spec`.
- Corrección propuesta: agregar ese test, como test del autor o como test de especificación (quien corresponda según METODOLOGIA §3.1).

### V6-03: la documentación no refleja el `degraded` nuevo

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación y cita:
  - `docs/arquitectura/adr/0014-journal-sqlite.md:35`: "`degraded` se enciende si el espacio general está agotado o si un resumen no cupo." No menciona la saturación.
  - `docs/sprints/SPRINT-02.md:57`: "Decisión de ian pendiente: V3-01 (degradar cuando las filas de compactación llenan el espacio general)." Según SPRINT-02-PLAN §5.5, ian ya lo decidió el 2026-11-14.
  - `docs/revisiones/PR-0005.md:12, 22, 61, 76` sigue con V3-01 como "Abierto, decide ian". Eso lo actualiza el consolidado después de esta verificación, no es un defecto de la corrección; lo anoto para que no quede atrás.
- Impacto: el reducer del Sprint 3 se va a escribir leyendo ADR-0014, y ahí no aparece que `degraded` también significa "el último evento que pidió espacio quedó `REFUSED`" ni que solo cambia con el próximo evento que entra (S-08). Incumple METODOLOGIA §6.
- Corrección propuesta: en ADR-0014 §11, agregar la condición de saturación y enlazar SPRINT-02-PLAN §5.5; en SPRINT-02.md, mover V3-01 a decidido; actualizar `PR-0005.md` con este informe.

## Observaciones (dentro del contrato, para ian)

- **`degraded=True` sin que nada se rechace.** Pasa en tres casos, todos cubiertos por las aclaraciones:
  - al reabrir con un presupuesto mayor (S-08: `used=367` con 10 MB y `degraded=True`);
  - después de `compact_heartbeats()` aunque haya liberado mucho (S-04);
  - después de un único `REFUSED` de un evento más grande que todo el hueco con el store casi vacío, mientras no llegue un `ACCEPTED` no P0.

  Dura hasta el siguiente `ACCEPTED` de `flood`, `context` o `telemetry`. Si solo llega tráfico P0, no se quita nunca. La propuesta de V6-01 lo resolvería.
- **`degraded=False` con un P0 rechazado.** Un P0 que no cabe ni en su límite marca la saturación. Después, un `ACCEPTED` de contexto la quita, aunque otro P0 del mismo tamaño se seguiría rechazando. Con la regla vieja eso solo se ve si `used ≥ general`. Cumple C3, pero es otro caso del parpadeo de V6-01.
- **Bases que ya estaban saturadas antes de esta corrección.** No tienen la fila `saturated` (`total()` da 0), así que `degraded` queda en `False` hasta el próximo `REFUSED`, que en el escenario de V3-01 llega con el próximo latido. Es transitorio y no hay bases en producción.
- **`test_accepted_p0_does_not_clear_saturation` (unitario del autor)** pasa también en HEAD: el `True` lo explica `used ≥ general`. El spec equivalente sí prueba la regla.

## Comandos ejecutados (resumen)

```
git status; git branch --show-current; git diff --stat; git diff
uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py   → 101 passed
uv run pytest -q -x --cov --cov-report=term-missing   → 1 failed (load, con mutmut en paralelo), 275 passed, 1 xfailed
uv run pytest -q --cov --cov-report=term-missing --ignore=tests/load -p no:cacheprovider   → 3094 passed, 1 skipped, 1 xfailed; cobertura 100.00 %
uv run pytest -q -p no:cacheprovider tests/load   → 14 passed
uv run ruff check packages tests; uv run ruff format --check packages tests; uv run mypy   → todo limpio
git archive HEAD | tar -x -C v6/head; (spec + unidad + repro contra HEAD)   → 24 failed, 2 passed / 5 failed, 77 passed
uv run python v6/mutate.py   → 10 mutantes matados, 1 vivo (M11)
diff_run.py / diff_run_big.py / diff_cmp.py, 90 semillas   → 42000 pasos, 0 desajustes
uv run pytest ... v6/test_v6_repro.py   → 10 passed, 1 failed (V6-01, a propósito)
```

No hice commit ni push. No toqué `mutants/`.
