# PR #10: segundo verificador (sobre `af1842d`)

- Rama verificada: `feat/sprint-03-reducer-reglas`, commit `af1842d`. Diff revisado: `git diff 171ce13..af1842d`.
- Worktree propio: `/tmp/claude-0/verif-0010b`, rama local `verif/0010b` (sin push).
- Alcance: ADV-0010-60 (resto), V0010-02, V0010-03 y V0010-07, según `docs/revisiones/PR-0010.md` (tabla de verificación) y `docs/revisiones/PR-0010/verificador-1.md`.
- No escribí el código ni los hallazgos. No modifiqué código de producción ni tests existentes. No corrí mutación ni la suite completa, porque había una corrida pesada en la máquina.

**Resultado:**

| Hallazgo | Veredicto |
|---|---|
| V0010-02 | VERIFICADO |
| V0010-03 | VERIFICADO, pero la corrección introduce V2-0010-01 |
| V0010-07 | PARCIAL |
| ADV-0010-60 (resto) | NO VERIFICADO (parcial) |

Además encontré cinco problemas nuevos, V2-0010-01 a V2-0010-05. Tres tienen un test rojo con `xfail(strict=True)`.

## Commit nuevo en `verif/0010b` (sin push)

- `c9782a6` test(domain): rojos del segundo verificador del PR #10 (V2-0010-01 a -03)
- Agrega un solo archivo, `/tmp/claude-0/verif-0010b/tests/adversarial/test_verif2_0010.py`, con tres tests rojos marcados `xfail(strict=True)`.
- `ruff check`, `ruff format --check` y `mypy` pasan limpios sobre ese archivo.

## Comandos ejecutados y resultados reales

Antes de cada comando de uv: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run pytest -q -p no:cacheprovider tests/unit/domain tests/adversarial tests/invariants` | 469 passed, 7 xfailed (88 s) |
| `uv run pytest -q -p no:cacheprovider tests/load/test_reducer_load.py -s` | 7 passed (11,8 s). Ver las cifras abajo |
| `test_verif_0010.py` (V0010-02 y V0010-03) y `test_fault_cap_evicts…`, con el dominio de `171ce13` (`PYTHONPATH` a `git archive 171ce13 packages/domain/src`) | Los 3 fallan. Las reproducciones eran rojas con el código viejo |
| `diff docs/revisiones/PR-0010/test_verif_0010.original.py.txt tests/adversarial/test_verif_0010.py` | Solo se quitaron los dos `xfail`, el de V0010-02 y el de V0010-03. Ninguna aserción cambió |
| `uv run python scratchpad/v2/fuzz_fault.py`: 300 semillas × 400 eventos de puertas y movimiento, con 10, 33, 40 u 80 sensores | 0 inconsistencias. Comprueba que `set(fault_order) == claves de sensors`, que no hay repetidos, que hay como mucho 32 y que DEGRADED equivale a tener sensores en falla. El máximo fue de 32 sensores en falla |
| `uv run python scratchpad/v2/idf2.py`, con `af1842d` y con `171ce13` | Ver V2-0010-01 |
| `uv run python scratchpad/v2/distinct40.py` | Ver V2-0010-02 y V2-0010-03 |
| `uv run python scratchpad/v2/slow.py` (reducer artificialmente ×1 a ×5 más lento) | Ver V2-0010-04 |
| `uv run pytest tests/adversarial/test_verif2_0010.py -rxX` | 3 xfailed |
| El mismo, con `--runxfail` | 3 failed: `assert False` en el 01, `assert 20 == 32` en el 02 y `assert 0 > 0` en el 03 |
| El mismo, con `--runxfail` y el dominio de `171ce13` | El 01 pasa, así que lo introdujo la corrección de V0010-03. El 02 y el 03 fallan; el 03 ya existía antes |

Cifras de la corrida de `tests/load/test_reducer_load.py -s`:

- `rules`: p95 = 1,03e-4 s.
- `replay`: 22 653 ev/s.
- `distinct`: `doors_in_state` 20, `windows_in_state` 32, `sensors_in_state` 20, `evidence_in_state` 256.
- `throughput`: mediana de unos 25 000 ev/s, contra una base de 30 507.
- `rules-reps`: muestras de p95 entre 4,0e-5 y 7,6e-5 s (mediana 5,6e-5), contra una base de 1,07e-4.

Los scripts están en `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v2/`. Ahí también quedó la copia del dominio de `171ce13`, en `old/`.

## Veredicto por hallazgo

### V0010-02 (tope de sensores y orden de descarte): VERIFICADO

- `_set_sensor` lleva ahora `fault_order`. Mientras hay 32 o más, el `while` saca el primero de esa lista, es decir, el sensor que falló primero, y también su puerta de `doors_open`. Así R-040 ya no lo vuelve a declarar en cada evento.
- `test_v0010_02_…` está en verde y falla con `171ce13`. El unitario nuevo `test_fault_cap_evicts_the_oldest_and_its_open_door` también falla con `171ce13`.
- Sobre el test original solo se quitó el `xfail`; su aserción sigue igual.
- El fuzzer no encontró ninguna inconsistencia entre `fault_order`, `sensors` y la salud en 120 000 pasos.
- `state_hash` incluye `fault_order`, porque usa `asdict`. Los tests de invariantes y adversariales siguen en verde.
- Queda una observación, V2-0010-05: el descarte es silencioso, y ADR-0016 no dice que también se descarta la puerta.

### V0010-03 (R-007 e `identity_failures`): VERIFICADO, con un problema nuevo en la corrección

- R-007, al pasar a RECOVERY, deja `identity_failures=()`.
- `test_v0010_03_…` está en verde y falla con `171ce13`. Sobre ese test solo se quitó el `xfail`.
- Pero la corrección vacía **todos** los `identity.failed`, también los que quedaron bajo el umbral y nunca fueron evidencia de un incidente. Eso es V2-0010-01: hace menos sensible la detección justo después del cierre. Sigue atado a S3-03, que decide ian.

### V0010-07 (cobertura del perfil `distinct`): PARCIAL

- Ahora sí hay sensores en falla en el estado (`sensors_in_state` 20; antes, 0). Las 40 ventanas se reabren en ciclo y llenan el tope (`windows_in_state` 32).
- Pero con solo 20 identificadores de puerta:
  - el perfil **no llega al tope de sensores** (20 < 32), así que no ejercita el código de descarte que cambió V0010-02;
  - **dejó de llegar al tope de puertas**: con `171ce13`, cada puerta traía un identificador nuevo (`f"door-{n}"`) y `doors_in_state` era 32; ahora es 20.
- La aserción `doors_in_state <= 32` se cumple sin que el tope se ejercite nunca. El perfil "identificadores siempre nuevos" de ADV-0010-52 quedó más débil en la colección de puertas.
- Esto es V2-0010-02; el test rojo es `test_v2_0010_02_…`.

### ADV-0010-60 (resto: regla de regresión de la latencia de reglas): NO VERIFICADO (parcial)

Lo que sí quedó cerrado:

- Existen el perfil `rules-reps`, `regressed_latency()` con las dos condiciones de QUALITY_GATES §0 (peor es mayor) y su test de lógica, `test_latency_regression_rule_needs_both_conditions`.
- Existe el test contra la base, `test_rule_evaluation_regression_rule`, y está en verde.
- `run_rules(seconds)` usa tiempo virtual: 3000 eventos por repetición. El test agrega solo unos segundos al job `load`.

Lo que sigue abierto: la regla en la práctica **no detecta regresiones**. La línea base `perf/baselines/reducer-rules-p95.json` tiene mediana 1,07e-4 s e IC [7,8e-5; 1,24e-4], unas 2 veces el valor medido en reposo en esta misma máquina:

- mi corrida: mediana 5,0e-5 a 5,6e-5;
- el verificador 1: 5,0e-5.

Ralenticé el reducer a propósito (`slow.py`, que llama a `reduce` k veces por evento) y comparé contra la base comiteada:

| Costo | Mediana p95 | IC 95 % | `regressed_latency` |
|---|---|---|---|
| ×1 | 5,5e-5 | (5,3e-5; 5,9e-5) | False |
| ×2 | 1,03e-4 | (7,7e-5; 1,12e-4) | **False** |
| ×3 | 1,44e-4 | (1,13e-4; 1,87e-4) | **False** |
| ×4 | 1,92e-4 | (1,84e-4; 2,10e-4) | True |

Una regresión del 160 % (×3) pasa el gate; QUALITY_GATES §0 pide detectar más del 10 %. Esto es V2-0010-04.

## Problemas nuevos

### V2-0010-01 (Baja/Media, CONFIRMADO; lo introduce la corrección de V0010-03)

- **Qué pasa:** R-007 vacía `identity_failures` aunque los fallos estén bajo el umbral y no sean fuente de ningún incidente.
- **Secuencia** (`idf2.py`; en marcha y con conductor):
  1. tamper s1 y s2 → ALERT por R-004;
  2. dos `identity.failed` durante el ALERT (2 de 3: no son evidencia);
  3. cierre del operador → RECOVERY;
  4. un tercer `identity.failed` y un tamper de un sensor nuevo, s9.
- **Resultados:**

  | Código | Dónde caen los dos fallos | Resultado final |
  |---|---|---|
  | `af1842d` | antes del cierre | RECOVERY, 0 incidentes nuevos |
  | `af1842d` (control) | segundos después del cierre | ALERT, 1 incidente nuevo |
  | `171ce13` | cualquiera de los dos casos | ALERT |

- **Impacto:** después de un cierre, quien estaba probando el PIN necesita 3 tentativas nuevas en lugar de 1 para que vuelva a contar como evidencia. Es una alarma perdida en la dirección insegura, en una ventana corta y solo después de un cierre del operador.
- **Test:** `test_v2_0010_01_sub_threshold_identity_failures_are_not_consumed_by_the_close` (`xfail` estricto). Pasa con `171ce13`.
- **Corrección propuesta:** consumir solo los fallos que ya formaron evidencia `identity`, es decir, los que tienen `at` igual o anterior a la última evidencia `("identity",)`, no todos. Va con S3-03, que decide ian.

### V2-0010-02 (Baja, CONFIRMADO; en la corrección de V0010-07 y ADV-0010-60)

- **Qué pasa:** `_distinct_events` usa `door-{n % 20}`. Con eso, `distinct` no alcanza el tope de sensores ni el de puertas: 20 y 20, contra 32.
- **Antes:** el tope de puertas sí se alcanzaba (32, según la medición del verificador 1 sobre `171ce13`).
- **Impacto:**
  - el descarte nuevo de V0010-02 no tiene cobertura en carga;
  - la aserción de puertas quedó vacía.
- **Test:** `test_v2_0010_02_distinct_profile_reaches_the_door_and_sensor_caps` (`xfail` estricto; `assert 20 == 32`).
- **Corrección propuesta:** mezclar un conjunto fijo de más de 32 puertas que lleguen a STUCK con puertas de identificador siempre nuevo. Antes hay que tener en cuenta V2-0010-03, porque con más de 32 puertas en ciclo ninguna llega a STUCK.

### V2-0010-03 (Baja, CONFIRMADO; ya existía en `171ce13`, no lo introducen estas correcciones)

- **Qué pasa:** con más de 32 puertas abiertas, el tope de `doors_open` en `_door` (`others[-31:]`) saca la más vieja, que es justo la más cercana al umbral de R-040. Si vuelve a llegar un `door.opened` de esa puerta, entra con un `since` nuevo.
- **Medición** (`distinct40.py`, en marcha, 30 000 `door.opened` en ciclo a 50 ev/s):

  | Puertas | `SensorFaultDetected` | Sensores en falla |
  |---|---|---|
  | 20 | 20 | 20 |
  | 40 | 0 | 0 |
  | 200 | 0 | 0 |

- **Impacto:** solo en salud (R-040). 32 identificadores de puerta inventados alcanzan para que una puerta real pegada nunca se declare. Eso también hace inalcanzable por esta vía el descarte de sensores de V0010-02.
- **Test:** `test_v2_0010_03_more_open_doors_than_the_cap_still_detects_stuck` (`xfail` estricto). Falla también con `171ce13`.
- **Corrección propuesta:** que el tope de puertas no reinicie `since` de una puerta que se vuelve a abrir, o que descarte primero las que no están cerca del umbral. El diseño lo decide ian.

### V2-0010-04 (Media, CONFIRMADO; en la corrección de ADV-0010-60)

- **Qué pasa:** la línea base `reducer-rules-p95.json` está inflada unas 2 veces y tiene un IC ancho (±25 %). Probablemente se midió con la máquina cargada (`binding: false`, misma máquina).
- **Consecuencia:** la regla §0 contra esa base no detecta ni una regresión de ×3 (tabla de ADV-0010-60).
- **Además:**
  - el test corre en el job `load` del PR (`ci.yml`: `uv run pytest tests/load`) contra una base de otra máquina, sin el factor ×2 del runner alojado;
  - en un runner más lento puede dar falsos rojos, y en uno más rápido es todavía más ciego.
  - El throughput tiene el mismo esquema, pero eso ya lo revisó el verificador 1.
- **Reproducción:** `uv run python scratchpad/v2/slow.py`. Es una medición de tiempo, así que no la convertí en test `xfail` estricto: sería inestable.
- **Corrección propuesta:**
  - volver a medir la base en reposo, con varias corridas, y registrar la carga de la máquina;
  - o comparar contra una base medida en la misma corrida (A/B contra `main`) mientras no exista la máquina de referencia (U-11).
- **Documentación:** `perf/REFERENCIA.md` no menciona la base nueva ni el perfil `rules-reps`.

### V2-0010-05 (Info, documentación y observabilidad del descarte de V0010-02)

- **Qué pasa:** cuando el tope saca el sensor más viejo, este vuelve a OK y su puerta sale de `doors_open`, sin ninguna decisión que lo registre (ni `R-041` ni otra). Desde ese momento sus lecturas vuelven a contar, aunque siga pegado de verdad.
- **Dirección:** es la segura, porque puede dar una falsa alarma.
- **Lo que falta:**
  - ADR-0016 decisión 4 dice solo "se descarta el más viejo". No menciona que también se descarta la puerta abierta ni que el descarte no deja rastro;
  - el campo nuevo `fault_order`, que entra en `state_hash`, no aparece en ningún documento (METODOLOGIA §6).

## Lo que intenté sin encontrar problema

- Desincronizar `fault_order` y `sensors` (fuzzer de 300 semillas, cierres de puertas pegadas, re-falla de un sensor ya en falla, más de 32 sensores): no lo logré. `_set_sensor` es el único que escribe `sensors`, y `initial()` parte de `sensors=()`.
- Buscar un `KeyError` en `del others[oldest]`: no hay ruta, porque `fault_order` y `sensors` se escriben juntos.
- Buscar una reemisión infinita de R-040 después del descarte: no hay. El test de V0010-02 y el unitario lo cubren, y el fuzzer no la vio.
- Revisar los tests corregidos: no hay debilitamiento en los tests de V0010-02 y V0010-03. La regla de lógica de `regressed_latency` es correcta.

## Lo que no pude revisar

- Mutación y suite completa: no las corrí, por la otra corrida pesada en la máquina.
- El comportamiento del test de latencia en el runner alojado de GitHub: no tengo acceso.

## Tabla final

| Id | Veredicto | Evidencia principal |
|---|---|---|
| V0010-02 | VERIFICADO | test verde, rojo con `171ce13`; fuzzer sin inconsistencias |
| V0010-03 | VERIFICADO (con V2-0010-01) | test verde, rojo con `171ce13` |
| V0010-07 | PARCIAL | `distinct`: sensores 20 < 32 y puertas 20 (antes 32) |
| ADV-0010-60 (resto) | NO VERIFICADO (parcial) | la regla existe, pero una regresión de ×3 pasa contra la base |

| Nuevo | Sev. | Veredicto | Test |
|---|---|---|---|
| V2-0010-01 | Baja/Media | CONFIRMADO (lo introduce la corrección de V0010-03) | `test_v2_0010_01_…` (`xfail` estricto) |
| V2-0010-02 | Baja | CONFIRMADO | `test_v2_0010_02_…` (`xfail` estricto) |
| V2-0010-03 | Baja | CONFIRMADO (ya existía) | `test_v2_0010_03_…` (`xfail` estricto) |
| V2-0010-04 | Media | CONFIRMADO | `scratchpad/v2/slow.py` |
| V2-0010-05 | Info | CONFIRMADO (documentación) | — |
