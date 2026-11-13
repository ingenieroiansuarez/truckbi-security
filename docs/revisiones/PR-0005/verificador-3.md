# Verificador 3 del PR #5: CX-01 y CX-02

**Alcance.** Rama `feat/sprint-02-retention-budget`, HEAD `45af578`. El cambio que verifiqué está en el working tree, sin commit. No escribí el código ni los tests y no modifiqué nada del repo.

Para reproducir usé una copia de HEAD sacada con `git archive HEAD`. La puse en el scratchpad, en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/head`, y la importé con `PYTHONPATH`. Comprobé que el módulo cargado era el de la copia. Los mutantes salen de una copia del working tree en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/mut`. Al terminar, `git status --short` da lo mismo que al empezar: 8 archivos modificados y 3 sin seguimiento. No hay stash.

## Veredictos

| Hallazgo | Veredicto |
|---|---|
| CX-01 | **Verificado** |
| CX-02 | **Corregido con un hallazgo nuevo** (V3-01, Media) |

### CX-01: Verificado

**Reproducción propia.** El script es `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/repro.py`. Usa `RetentionPolicy(size(first))`: se acepta `first` y después llegan 2000 entregas con el mismo `event_id` y un `device_id` distinto en cada una.

```
HEAD:          CX-01: estados={'CONFLICT'} filas_overflow=2000 device_ids=2000 dropped=2000 anomaly_overflow()=2000 used_antes=367 used_despues=367
WORKING TREE:  CX-01: estados={'CONFLICT'} filas_overflow=1 device_ids=1 dropped=2000 anomaly_overflow()=2000 used_antes=367 used_despues=367
```

- **En HEAD el defecto existía.** Se crean 2000 filas, una por `device_id`, y ninguna se cobra.
- **En el working tree ya no existe.** Queda una sola fila `("event_id_reused", "*")` y el contador total `anomaly_overflow()` sigue en 2000.

**¿El alcance `"*"` esconde algo?** No.
- La API pública `anomaly_overflow()` siempre devolvió solo la suma (`_SQL_OVERFLOW`), así que ningún consumidor leía el desglose por dispositivo.
- El `device_id` de un `event_id_reused` lo elige quien envía, y el camino con tope ya usaba `"*"` desde PR #3/N3.
- `p0_conflicts()` lee la tabla `anomalies`, no `anomaly_overflow`. Por eso no se pierde evidencia que antes se viera.
- `sequence_reused` conserva el alcance por `device_id`, y está acotado porque exige un `(device_id, sequence)` ya aceptado.

**Test del autor.** `test_reused_event_id_with_general_full_shares_one_overflow_row` falla contra HEAD: obtiene `('event_id_reused', 'sim-device-10', 1)…` cuando espera `[('event_id_reused', '*', 5)]`. Pasa con la corrección. Probé además un mutante que vuelve a usar `(kind, event.device_id)` solo en el desborde con el espacio lleno. Ese mutante lo mata únicamente este test unitario: ningún test de `tests/spec` ni de `tests/adversarial` cubre CX-01 (ver V3-03).

### CX-02: Corregido con un hallazgo nuevo

**Reproducción propia.** Mismo script, con `RetentionPolicy(40*size(hb))` (19800 B), ventana de 60 s y un latido por ventana.

```
HEAD:
CX-02 seq=999:  estados={'ACCEPTED': 1000} filas_compactacion=1002 (x64=64128) used_bytes=12475 limite_total=19800 ... 'telemetry': 12475 ... max_used=19461
CX-02 seq=2999: estados={'ACCEPTED': 3000} filas_compactacion=3042 (x64=194688) used_bytes=18036 ...
CX-02 seq=5999: estados={'ACCEPTED': 6000} filas_compactacion=6122 (x64=391808) used_bytes=16533 ...
WORKING TREE:
CX-02 seq=999:  estados={'ACCEPTED': 276, 'REFUSED': 724} filas_compactacion=302 (x64=19328) used_bytes=19328 ... 'compaction': 19328} max_used=19750
CX-02 seq=2999: estados={'ACCEPTED': 276, 'REFUSED': 2724} filas_compactacion=302 (x64=19328) used_bytes=19328 ...
CX-02 seq=5999: estados={'ACCEPTED': 276, 'REFUSED': 5724} filas_compactacion=302 (x64=19328) used_bytes=19328 ...
```

- **En HEAD el defecto existía.** Las filas crecen sin límite (6122, que cuestan unos 392 KB) mientras `used_bytes` se queda por debajo del límite.
- **En el working tree ya no existe.** Las filas se detienen en 302, igual a `used_bytes / 64`, y `used_bytes` nunca pasa el límite.

**¿La compactación puede subir `used_bytes` sobre el general o meterse en las reservas P0?** No, con los tamaños actuales.
- El latido válido más chico que encontré mide 461 B (con identificadores de un carácter).
- Como mucho, una compactación agrega 3 filas por latido (resumen, tramo y rango), que suman 192 B, más 64 B por el registro de la llamada.
- El saldo de cada llamada con k ≥ 1 latidos es entonces 64 + 192k − 461k < 0: la compactación siempre baja `used_bytes`.

Lo comprobé con dos sondas (`probe.py` en el scratchpad):
- **Peor disposición posible:** 50 latidos, cada uno de otro dispositivo, en otra ventana, con secuencia aislada y separado por una fila que no es latido. Dio `used 42735 -> 27809 (delta -14926); filas nuevas 151 (=3.02 por latido)`.
- **Con reservas** `RetentionPolicy(60*one, 10*one, 5*one)` y 3000 latidos: `limite_general=24750 max_used_durante=24715`. Después de saturar, tres pánicos quedaron `ACCEPTED` y un evento de contexto `REFUSED`. Las reservas P0 siguen intactas.

Esta garantía depende de que 3·`ROW_COST` + `ROW_COST` sea menor que el tamaño mínimo de un latido. Ningún test ni aserción lo comprueba (ver V3-04).

**Rangos que se funden y reembolso.**
- Hice 30 ensayos de 4 rondas cada uno: 3 dispositivos, secuencias desordenadas, pánicos intercalados, reapertura y `replay()` en cada ronda. Resultado: `descuadres=0 llamadas_con_saldo_negativo=35`. El bucket `compaction` es siempre igual a filas × 64, también cuando la rama de reembolso (`rows < 0`) se ejecuta.
- Un mutante sin la rama `elif rows < 0` lo mata solo `test_compaction_refunds_ranges_it_merges` (unitario del autor).
- El test de especificación `range_merges` no llega a esa rama, porque su llamada tiene saldo neto +3. Lo que comprueba es el neto, y eso es correcto.

**Tests del autor contra HEAD.** Para que fallaran por el comportamiento y no por un `AttributeError`, agregué a la copia de HEAD solo la constante auxiliar `_SQL_COMPACTION_ROWS`, sin el cobro. Resultado: `5 failed, 66 passed`.
- `test_compaction_charges_the_rows_it_leaves` falla con `KeyError: 'compaction'`.
- `test_compaction_refunds_ranges_it_merges` falla con `KeyError: 'compaction'`.
- `test_endless_heartbeats_stay_inside_the_budget` falla con `assert (4082 * 64) <= 19800`.
- También fallan `test_reused_event_id_with_general_full_shares_one_overflow_row` (CX-01) y `test_general_space_full_refuses_context_and_keeps_reserves`, este último por falta de la clave `compaction`.

Con la corrección, todos pasan.

## Hallazgos nuevos

| ID | Severidad | Hallazgo |
|---|---|---|
| V3-01 | Media | Saturación permanente: el store rechaza latidos para siempre sin marcar `degraded` |
| V3-02 | Baja | 64 B por fila subestiman el disco real de `heartbeat_summaries` (unas 2,7 veces) |
| V3-03 | Baja | CX-01 cambia el contrato (§5.5) pero no tiene test de especificación |
| V3-04 | Baja | Que la compactación nunca suba `used_bytes` es un invariante implícito, sin test |

### V3-01 (Media): saturación permanente sin `degraded`

Nada borra nunca las filas de `heartbeat_summaries`, `journal_gaps`, `compacted_ranges` ni `compactions`: no hay ningún `DELETE` sobre esas tablas. Con la corrección esas filas se cobran, así que con un flujo de latidos sostenido terminan ocupando el espacio general para siempre. Desde ese momento todos los latidos son `REFUSED`, también después de reiniciar. En HEAD esto no pasaba, porque la compactación siempre liberaba espacio.

El problema es que `budget().degraded` sigue en `False`: su definición es `used_bytes ≥ limit(CONTEXT)`, y lo usado queda justo por debajo, con un hueco menor que un latido. Lo comprobé con `probe2.py` en el scratchpad:

```
tras 1000 latidos: used=19328 limite=19800 degraded=False refused=724
latido nuevo: REFUSED contexto: ACCEPTED
tras reabrir: used=19690 degraded=False; latido: REFUSED
```

Va en la dirección segura (nada se descarta en silencio y `refused` sube), pero la disponibilidad deja de registrarse sin que `degraded` lo diga. §5.5 no define retención para las filas de compactación ni un `degraded` que avise de este estado. Lo tiene que decidir ian. Con un presupuesto realista (GB) tarda mucho en llegar, pero llega.

### V3-02 (Baja): 64 B por fila subestiman el disco real

Con `dbstat` sobre la base saturada de la sonda 3, cada fila de `heartbeat_summaries` ocupa unos 170 B de payload (69632 B de páginas para 352 filas), contra los 64 B que se cobran. Las filas de `journal_gaps` (74 B), `compacted_ranges` (20 B) y `compactions` (44 B) sí quedan cerca del cobro.

El crecimiento ahora tiene cota, pero el disco real que ocupan los resúmenes puede llegar a unas 2,7 veces lo cobrado. Cabe en el margen `main_per_logical < 4` del test de carga, pero el ADR-0012 dice que "el disco no crece con los latidos", y ahora crece por ventana, con cota.

### V3-03 (Baja): CX-01 sin test de especificación

El cambio de contrato de CX-01 (§5.5, línea 263) solo lo cubre el test unitario del autor. El especificador agregó tests para CX-02 pero no para CX-01. Según METODOLOGIA §3.1, la aceptación de una zona crítica la escribe un agente distinto del autor.

### V3-04 (Baja): invariante implícito sin test

Que la compactación nunca suba `used_bytes` depende de que 4 × `ROW_COST` sea menor que el latido mínimo. Si mañana sube `ROW_COST` o se achica el latido, la compactación disparada desde `fits()` en el camino P0 podría subir `used_bytes`. Ninguna aserción lo comprueba.

## Tests ajustados por el especificador (punto 3)

Primero comprobé que las versiones `.antes-cx02.py.txt` son las de HEAD: `git show HEAD:… | diff` da `IDENTICO` para los dos archivos.

**`test_retention_compaction_spec.py`**
- `test_compaction_is_logged_with_freed_bytes` cambió `used == before − freed` por `used == before − freed + 11·64`. También agrega `by_class["compaction"] == 11·64` exacto, `before.by_class["compaction"] == 0` y que la suma de `by_class` sea igual a `used_bytes`. Conté las 11 filas sobre el journal descrito (2 resúmenes, 4 tramos, 4 rangos y 1 registro) y están bien.
- `test_event_that_does_not_fit_triggers_compaction_first` cambió `used == size(door)` por `size(door) + 4·64` y agrega el bucket exacto.
- `test_refused_when_compaction_is_not_enough` cambió `used − size(beat)` por `used − size(beat) + 4·64` y agrega el bucket exacto.
- Agrega dos tests nuevos, con aserciones exactas o cotas que valen en cada iteración.

**`test_retention_store_spec.py`**
- `BY_CLASS_KEYS` y el `expected` agregan `"compaction"` (con valor 0 mientras no se compacta). La igualdad sigue exigiendo el diccionario completo.

**Conclusión: ninguna aserción se debilitó.** Todas siguen siendo igualdades exactas. Lo único que cambia es el término de las filas cobradas, que es lo que exige el contrato nuevo, y se agregaron aserciones.

**Nota sobre el test de carga.** Este cambio lo hizo el autor, no el especificador. En `tests/load/test_retention_load.py`, `after == 0` pasó a `after == by_class["compaction"]` y `after < logical // 100`. La primera igualdad sigue exigiendo que no quede telemetría. Lo que se aflojó es el valor absoluto, de 0 a menos del 1 %, y eso lo impone el contrato nuevo.

## Comandos (punto 5) y su salida real

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; uv run pytest -q -p no:randomly tests/unit tests/spec tests/adversarial tests/security tests/invariants tests/load
...
E           AssertionError: el pánico desapareció sin rastro; replay = ['door.opened', 'door.opened']
E            +  where False = PriorityEvidence(events=(), damaged=0, rolled_back=False).rolled_back
tests/adversarial/test_adv_0005_cde.py:293: AssertionError
SKIPPED [1] tests/spec/test_retention_policy_spec.py:203: `total_bytes=None` es válido: sin presupuesto
FAILED tests/adversarial/test_adv_0005_cde.py::test_adv0005_51_forged_compaction_hides_a_panic_without_trace
1 failed, 3035 passed, 1 skipped in 232.28s (0:03:52)
```

El único rojo es el esperado, ADV-0005-51, abierto y a decisión de ian.

```
$ uv run pytest -q -p no:randomly tests/unit tests/spec --cov --cov-branch --cov-fail-under=100
packages/adapters/src/guardian_adapters/_retention.py       357      0     74      0  100.00%
packages/adapters/src/guardian_adapters/sqlite_store.py     740      0    212      0  100.00%
TOTAL                                                      2197      0    556      0  100.00%
Required test coverage of 100% reached. Total coverage: 100.00%
2753 passed, 1 skipped in 146.62s (0:02:26)
```

No corrí mutation testing con la herramienta del proyecto. Solo probé a mano los dos mutantes descritos arriba, y los dos los mata un test.

Los scripts de reproducción están en el scratchpad:
- `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/repro.py`
- `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/probe.py`
- `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/probe2.py`
- `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/minhb.py`
