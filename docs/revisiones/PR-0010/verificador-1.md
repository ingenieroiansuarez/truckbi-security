# Verificación independiente de PR-0010 (hallazgos "Corregido")

- Verificador: subagente nuevo. No escribí el código ni encontré los hallazgos.
- Worktree: `/tmp/claude-0/verif-0010`, rama `verif/0010`, base `171ce13`. Diff revisado: `git diff e80f332..171ce13`.
- Fecha: 2026-11-17

**Resultado:** de los 18 hallazgos, 17 quedan VERIFICADOS y ADV-0010-60 queda NO VERIFICADO (corrección parcial). Además encontré 7 problemas nuevos, V0010-01 a V0010-07; tres son en las propias correcciones.

## Commits nuevos en `verif/0010` (sin push)

- `eb6bee8` test(domain): tests del verificador del PR #10 (CDX-0010-01 y V0010-02)
- `250a83f` test(domain): rojos del verificador del PR #10 (V0010-03 y V0010-04)

Los dos agregan un solo archivo, `/tmp/claude-0/verif-0010/tests/adversarial/test_verif_0010.py`:
- un test verde para CDX-0010-01;
- tres tests rojos marcados `xfail(strict=True)`: V0010-02, V0010-03 y V0010-04.

## Comandos ejecutados y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q -p no:cacheprovider --ignore=tests/load` (suite completa sin carga) | 3890 passed, 1 skipped, 6 xfailed (7:19) |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-fail-under=100` (comando de CI) | 3528 passed, 1 skipped; código de salida 0, cobertura 100 % de líneas y ramas |
| `pytest tests/load/test_reducer_load.py -s` | 5 passed. `rules` p95 = 5,0e-5 s; `replay` 30 820 ev/s; `distinct` con 32 puertas, 32 ventanas y **0 sensores**; `throughput` mediana de unos 35 500 ev/s contra una base de 30 507 |
| `ruff check`, `ruff format --check`, `mypy`, `lint-imports` | Todo limpio; 4 contratos de import respetados |
| Tests adversariales actuales con el dominio y el edge de `e80f332` (vía `PYTHONPATH` a una copia en el scratchpad) | Todos los tests de los hallazgos corregidos fallan con el código viejo. ADV-0010-10 pasa porque es un test de documento. Las reproducciones son válidas |
| `pytest tests/adversarial tests/invariants` (con mis tests) | 252 passed, 9 xfailed |
| `test_adv_0010_52_per_event_cost…` repetido 6 veces | 1 rojo en la primera corrida, luego 4 verdes y 1 rojo en 5 repeticiones (ver V0010-01) |

- **Mutación:** no la corrí, porque había otra corrida pesada en la máquina.
- **Semgrep y osv:** no los corrí (no tengo red).

## Integridad de los tests adversariales

Comparé `diff` contra los originales en `docs/revisiones/PR-0010/*.original.py.txt`:
- **`test_adv_0010_ab.py`:** solo se quitaron 8 marcas `xfail`, las de -01, -02 (×2), -03, -04, -07, -09 y -10. Siguen `xfail` -05, -06, -08 y -11, que son los que quedan para decisión. Ninguna aserción cambió.
- **`test_adv_0010_cegf.py`:** solo se agregaron `import pytest` y el `xfail(strict=True)` de -56, que sigue abierto. Ninguna aserción cambió.
- **Ningún archivo de `tests/spec/` cambió** en el diff.

El autor también cambió tests propios. Ninguno quedó debilitado:
- **`test_inv02_signal_loss_never_changes_security_or_evidence`:** antes congelaba el tiempo y ahora avanza `delta`. Es más fuerte.
- **`test_evidence_in_alert_without_incident_of_its_kind`:** antes exigía "ninguna decisión"; ahora exige el `IncidentUpdated` con la fuente. Lo pide ADV-54 y es más estricto.
- **`test_r040_not_before_threshold_or_parked`:** el caso "estacionado" ahora parte de `parked=True` (antes el contexto no tenía efecto) y se agregó la aserción del caso en marcha. Conserva lo que probaba.

## Veredicto por hallazgo

- **ADV-0010-51 (Alta): VERIFICADO.**
  - Los dos tests de -51 están en verde y estaban rojos con `e80f332` (`OverflowError`).
  - No queda otra suma de fechas sin saturar: busqué todos los `timedelta` del dominio y del runner.
  - Lo que queda es R25 (ver V0010-06).
- **ADV-0010-01 (Media): VERIFICADO.**
  - `test_adv01_…` está en verde y estaba rojo antes.
  - R-007 a RECOVERY deja `evidence=()`.
  - Hay una variante que sigue reabriendo: V0010-03. S3-03 queda para ian.
- **ADV-0010-02 (Media): VERIFICADO.**
  - Los dos tests de -02 están en verde y estaban rojos antes.
  - `initial` fija `moving_since = at` si `parked=False`.
- **ADV-0010-03 / -55 (Media): VERIFICADO.**
  - Los dos tests están en verde y estaban rojos antes.
  - Hay una clave por cada `sensor_id` del agregado, sin repetidos, y se rechaza un `sensor_ids` que no sea una lista de textos (test unitario del autor).
- **ADV-0010-04 (Baja): VERIFICADO.**
  - `test_adv04_…` está en verde y estaba rojo antes.
  - Se filtran los sensores STUCK. El unitario `test_tamper_from_stuck_sensor_is_not_evidence` también lo cubre.
- **ADV-0010-06 (Baja): VERIFICADO (la corrección), y el test rojo sigue `xfail`.**
  - `run_scenario` ahora pasa `_security_values(initial, steps)` con todas las `StateChanged` de seguridad.
  - `test_security_values_include_intermediate_states` prueba la secuencia R-009 seguida de R-001 en el mismo paso, que deja NORMAL entre los valores vistos.
  - El autor dice que el test rojo no puede pasar con ninguna corrección, y es cierto: el test arma `seen` él mismo con el cálculo viejo y lo pasa a `_expectations`, que solo recibe `seen`.
  - Invalidar ese test es decisión de ian.
  - No comprobé este caso con un escenario E2E.
- **ADV-0010-07 / -54 (Media): VERIFICADO.**
  - `test_adv07_…` y `test_adv_0010_54_…` están en verde y estaban rojos antes.
  - Observación para ian: la evidencia de otra clase se suma al último incidente abierto. El plan (§4.4) dice "o abre uno de otra clase". Los dos tests aceptan cualquiera de las dos lecturas.
- **ADV-0010-09 / -52 (Media): VERIFICADO, con dos reservas.**
  - El estado queda acotado: 32 puertas, 32 ventanas y 32 sensores en falla. Los tests de tope pasan.
  - Medí el costo por evento con el mismo instante de sonda: 0,0007 s cada 20 sondas con 100 sensores y lo mismo con 8000. No crece con los identificadores.
  - Reserva 1: el test de costo es inestable (V0010-01).
  - Reserva 2: la corrección introdujo V0010-02.
- **ADV-0010-10 / -58 (Baja): VERIFICADO.**
  - Leí la decisión 4 de ADR-0016: los últimos 64 cerrados dan `incident_not_open` y uno más viejo da `unknown_incident`. Es lo que hace el código con `CLOSED_LIMIT` y lo que dice el plan §4.4.
  - Pero la frase nueva "se descarta el más viejo" es falsa para los sensores (V0010-02).
- **ADV-0010-53 (Media): VERIFICADO tal como está planteado.**
  - El test está en verde y estaba rojo antes.
  - Reabrir el mismo `window_id` usa `min(nuevo, existente)`.
  - Se puede rodear con el tope (V0010-04). Encadenar ventanas distintas sigue con ian.
- **ADV-0010-57 (Media): VERIFICADO.**
  - Los dos tests de -57 están en verde y estaban rojos antes.
  - Los `connectivity.*` no mueven el reloj ni aplican vencimientos.
  - El invariante INV-02 quedó más fuerte, porque ahora avanza el tiempo.
  - La suite de spec sigue en verde.
- **ADV-0010-59 (Media): VERIFICADO.**
  - El test está en verde. Estaba rojo con el `guardian_edge` viejo y el dominio nuevo, lo que confirma que la corrección está en el edge.
  - Observación: V0010-05.
- **ADV-0010-60 (Media): NO VERIFICADO (parcial).**
  - Se agregó la regla §0 (mediana de 5 repeticiones e IC 95 %) para el throughput del replay, y `regressed()` la implementa bien: exige las dos condiciones y tiene su test.
  - Siguen abiertas tres partes del hallazgo:
    1. `test_rule_evaluation_p95…` sigue comparando contra 2 × 500 ms sin leer `perf/baselines/reducer-rules.json`. El margen de unas 9000 veces que señaló el adversario sigue igual.
    2. El perfil `distinct` no ejercita los sensores en falla (`sensors_in_state: 0`, porque corre estacionado).
    3. El perfil `distinct` tampoco reabre ventanas, que es lo que pedía la corrección propuesta.
  - Es justo la colección donde está V0010-02.
- **CDX-0010-01 (Media): VERIFICADO.**
  - No había test que lo cubriera: ninguno de los existentes combina R-004 actualizando un incidente con evidencia vigente que no estaba entre sus fuentes.
  - Escribí `test_cdx_0010_01_r004_update_adds_all_current_evidence`. La secuencia es: tamper s1 y s2, que abren por R-004; una puerta desatendida, que abre por R-002 otro incidente; y un tercer tamper, que dispara R-004 sobre el incidente `tamper`.
  - El test exige que las fuentes sean {1, 2, 3, 4}. Falla con `e80f332` (falta la puerta, 3) y pasa con `171ce13`.

## Problemas nuevos

- **V0010-01 (Baja, test).** `test_adv_0010_52_per_event_cost_does_not_grow_with_distinct_sensors` es inestable: rojo en 1 de cada 5 o 6 corridas, con cocientes medidos de unas 16 a 20 veces contra el umbral de 20.
  - La causa no es el tamaño del estado: la sonda grande llega en t = 8000 s y dispara R-040 sobre las 32 puertas, mientras que la chica, en t = 10 s, no dispara nada. Con el mismo instante, el costo es igual.
  - No se puede cambiar la aserción; queda para ian.
- **V0010-02 (Media, en la corrección de -09/-52).** `_set_sensor` ordena `sensors` por `sensor_id` y recorta con `others[-31:]`. Descarta el de **menor nombre**, no el más viejo como dice ADR-0016.
  - Con más de 32 puertas pegadas, una puerta que sigue en `doors_open` sale de `sensors`, y R-040 la vuelve a declarar pegada en **cada** evento. Se emite `SensorFaultDetected` sin fin: lo medí con 3 por evento en cada paso.
  - Una puerta descartada vuelve a OK, así que sus lecturas cuentan otra vez durante ese evento.
  - Test: `test_v0010_02_…` (`xfail` estricto).
- **V0010-03 (Baja o Media, variante de ADV-0010-01).** R-007 consume `evidence` pero no `identity_failures`. La secuencia es: 3 `identity.failed` y un tamper s1 llevan a ALERT; el operador cierra y se pasa a RECOVERY; luego llegan un solo `identity.failed` nuevo (1 de 3) y una relectura de s1. R-004 abre otro incidente y la seguridad vuelve a ALERT.
  - Test: `test_v0010_03_…` (`xfail` estricto).
  - Va con S3-03, para ian.
- **V0010-04 (Baja, rodeo de -53).** Si 32 ventanas más sacan `wid` del estado y se cierran, reabrir `wid` a las 11 h le da 12 h más. A las 20 h de su primera apertura, una puerta desatendida deja la seguridad en NORMAL.
  - Test: `test_v0010_04_…` (`xfail` estricto).
  - Se relaciona con la decisión pendiente de ian sobre encadenar ventanas.
- **V0010-05 (Info).** `reduce_journal` toma como dueño la identidad del **primer** evento, no la del vehículo configurado. Si el primer evento del journal es ajeno, se ignoran los propios.
- **V0010-06 (Info, documentación de R25).** Con el reloj envenenado (por ejemplo, en el año 9999), toda ventana de mantenimiento o sesión del conductor que se abra después ya no vence. Eso suprime R-002 y R-005 de forma permanente: lo medí con una puerta, que quedó en NORMAL, y con un corte de energía, que quedó en SUSPICIOUS, contra ALERT en el control sin envenenar. El pánico sigue funcionando.
  - No lo causa `saturating_add`: es propio de R25.
  - R25 solo describe vencimientos "antes de tiempo". Conviene agregar este efecto.
- **V0010-07 (Info, ADV-60).** El perfil `distinct` no cubre la colección de sensores ni las ventanas reabiertas (ver el veredicto de -60).

## Tabla final

| Id | Veredicto | Evidencia principal |
|---|---|---|
| ADV-0010-51 | VERIFICADO | 2 tests en verde; rojos con `e80f332` (`OverflowError`) |
| ADV-0010-01 | VERIFICADO | test en verde y rojo antes; variante abierta en V0010-03 |
| ADV-0010-02 | VERIFICADO | 2 tests en verde y rojos antes |
| ADV-0010-03 / -55 | VERIFICADO | 2 tests en verde y rojos antes |
| ADV-0010-04 | VERIFICADO | test en verde y rojo antes; unitario del autor |
| ADV-0010-06 | VERIFICADO (corrección); test rojo sigue `xfail` y su invalidación es de ian | unitario de `_security_values`; el test rojo no se puede satisfacer, como dice el autor |
| ADV-0010-07 / -54 | VERIFICADO | 2 tests en verde y rojos antes |
| ADV-0010-09 / -52 | VERIFICADO con reservas | topes en verde; costo igual con el mismo instante; V0010-01 y V0010-02 |
| ADV-0010-10 / -58 | VERIFICADO | ADR-0016 decisión 4 coincide con código y plan (salvo V0010-02) |
| ADV-0010-53 | VERIFICADO | test en verde y rojo antes; rodeo en V0010-04 |
| ADV-0010-57 | VERIFICADO | 2 tests en verde y rojos antes; INV-02 más fuerte |
| ADV-0010-59 | VERIFICADO | test en verde; rojo con el edge viejo |
| ADV-0010-60 | NO VERIFICADO (parcial) | `rules` p95 sigue sin regla §0 ni base; `distinct` sin sensores ni ventanas reabiertas |
| CDX-0010-01 | VERIFICADO | test nuevo `test_cdx_0010_01_…`: rojo con `e80f332`, verde con `171ce13` |

| Nuevo | Sev. | Estado | Test |
|---|---|---|---|
| V0010-01 | Baja | Abierto (decide ian: test inestable) | — |
| V0010-02 | Media | Abierto | `test_v0010_02_…` (`xfail` estricto) |
| V0010-03 | Baja/Media | Abierto (con S3-03) | `test_v0010_03_…` (`xfail` estricto) |
| V0010-04 | Baja | Abierto (con encadenar ventanas) | `test_v0010_04_…` (`xfail` estricto) |
| V0010-05 | Info | Abierto | — |
| V0010-06 | Info | Abierto (documentación de R25) | script en el scratchpad |
| V0010-07 | Info | Abierto (parte de -60) | — |

Los scripts de medición están en `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/`:
- `probe52.py` y `probe52b.py`: costo por evento de V0010-01.
- `evict.py`: descarte de sensores de V0010-02.
- `idf.py`: reapertura en RECOVERY de V0010-03.
- `win.py`: rodeo de la ventana de V0010-04.
- `far.py`: reloj envenenado de V0010-06.

Ahí también quedó una copia del código de `e80f332` en `old/`, que usé para las corridas contra el código viejo.
