# Segunda verificación de ADV-0004-01, ADV-0004-04, N-01 y N-02 (rama fix/sprint-02-adv58-r21, commit 7da6461)

Soy verificador independiente: no escribí el código ni encontré los hallazgos. No modifiqué código de producción ni tests, no hice push y no marqué nada como Rechazado. Mis sondas están fuera del repo, en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/verif2/` (`test_v2.py` y `test_v3.py`). `git status` del worktree queda limpio en 7da6461.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| ADV-0004-01 | **VERIFICADO** |
| ADV-0004-04 | **VERIFICADO** |
| N-01 | **VERIFICADO** |
| N-02 | **VERIFICADO** |
| Ya verificados (ADV-0004-02, 03, 05, 06, ADV-0003-58, N2 del PR #3) | Siguen en verde, sin regresión |

Hay dos hallazgos nuevos, los dos de severidad Baja: **M-01** (robustez de la apertura) y **M-02** (hueco de test detectado por mutación). Además dejo tres observaciones documentales menores.

## Comandos y resultados reales

Antes de uv usé `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado real |
|---|---|
| `git fetch origin fix/sprint-02-adv58-r21 main`, `git checkout --detach 7da6461` | HEAD en 7da6461. Entre f259e87 y 7da6461 cambian 7 archivos: `sqlite_store.py`, `test_sqlite_store_r21_adv58.py`, ADR-0014, MODELO_AMENAZAS, REGISTRO_RIESGOS, `PR-0004.md` y `verificador-1.md`. |
| `uv run pytest -q tests/adversarial/test_adv_0004_cde.py tests/unit/adapters/test_sqlite_store_r21_adv58.py -v` | 46 passed |
| `git diff --quiet f259e87 7da6461 -- tests/adversarial docs/revisiones/PR-0004/adversario-C-D-E.md` | Sin cambios. `diff` contra `adversario-C-D-E-tests-original.py.txt` muestra solo la corrección ya verificada de ADV-0004-05. |
| Sondas del verificador 1 (`scratchpad/probe/test_probe.py`) en 7da6461 | 6 passed y 1 failed. El fallo es `p1`, y falla porque ahora `replay()` lanza `JournalCorrupted("la base volvió a un estado anterior a su última apertura o cierre")`: la sonda esperaba un replay sin error. Es decir, la manipulación se detecta. `p7` (same_dir y other_dir) imprime `P7 rechazado: la base tiene otro nombre (enlace duro)`. |
| Las mismas sondas `-k "p1 or p7"` sobre un `git archive f259e87` | 3 failed. Así confirmo que N-01 y N-02 eran reales antes del arreglo. |
| Mis sondas `test_v2.py` en 7da6461 | 17 passed |
| `test_v2.py` sobre f259e87 | 7 failed: los tres de N-01 y los cuatro de N-02 (`DID NOT RAISE UnsafePath`). |
| `uv run pytest -q -p no:cacheprovider --cov --cov-report=term` (suite completa) | 2379 passed y 1 failed. Cobertura TOTAL 100.00 %; `sqlite_store.py` tiene 576 líneas y 154 ramas, sin faltas. |
| El fallo de la suite completa | `tests/load/test_validation_smoke.py::test_validation_throughput_meets_threshold_and_regression_rule`, con mediana 798 ev/s frente a una base de 1375 ev/s de `parse_event`, bajo coverage. Este diff no toca `contracts`. Corrido aparte, `uv run pytest -q tests/load` da 12 passed. Es el mismo ruido que vio el verificador 1. |
| `uv run ruff check .` | All checks passed! |
| `uv run ruff format --check .` | 163 files already formatted |
| `uv run mypy` | Success: no issues found in 19 source files |
| `uv run lint-imports` | Contracts: 4 kept, 0 broken (INV-01 (a) KEPT, 1 ignored import) |
| Mutación como en CI, en una copia `git archive 7da6461`: `tools/check_mutation.py --globs …/sqlite_store.py`, luego `tools/mutation.py run`, luego `tools/check_mutation.py --only …/sqlite_store.py` | `guardian_adapters: 92.17 % (836/907, umbral 80 %)`, rc=0, 15 min 34 s. Supera el umbral. Los sobrevivientes en código nuevo se analizan en M-02. |
| Scripts N2 del PR #3 (`scratchpad/exp/e3_live.py`, `e2_walcopy.py` y `scratchpad/probe/e2_otherdir_writer.py`) | `alias rechazado: StoreLocked ya hay otro escritor abierto sobre la misma base`; `child rc -9 True … alias rechazado: UnsafePath la base tiene otro nombre (enlace duro)`. Lo mismo con el `.writer` creado con `touch` tras el crash: esa variante, que el verificador 1 había dejado como residual de R22, ahora también se rechaza. |

## Por hallazgo

### N-01. VERIFICADO

Reproduje los pasos del informe: un pánico en `CONFLICT`, cierre limpio, `UPDATE anomalies SET raw = (SELECT raw FROM journal LIMIT 1), raw_sha256 = (SELECT raw_sha256 FROM journal LIMIT 1)` y reapertura (`test_n01_literal`).

- **Resultado en 7da6461:** `p0_conflicts()` da `PriorityEvidence(events=(), damaged=0, rolled_back=True)`, `replay()` lanza `JournalCorrupted` y la detección sigue en la siguiente apertura. En f259e87 el mismo test falla, es decir, no detectaba.
- **Variantes que también detecta:**
  - sustituir solo 1 de 3 pánicos (`rolled_back=True`, quedan 2 eventos);
  - sustituir también `kind` y `event_id`.
- **Variante sin efecto sobre la evidencia:** cambiar solo las columnas que no tienen huella (`device_id`, `sequence`, `boot_id`) no oculta el pánico, porque la evidencia se lee de `raw`.
- **Residual:** una anomalía nacida **después** de la marca de la última apertura, seguida de un kill -9 y de una sustitución, no se detecta. `test_n01_after_kill9_post_open_anomaly` da `PriorityEvidence((), 0, False)`. Encaja en lo que dicen ADR-0014 §10 ("cota inferior") y T29 ("por debajo de la marca"). En f259e87 era peor, porque solo había marca al cierre. Ver la observación O-01.

### N-02. VERIFICADO

Reproduje los pasos: 40 eventos, copia del WAL, 5 eventos más y cierre limpio; después `os.link`, `touch alias.writer` vacío y el WAL viejo como `alias-wal`, en el mismo directorio y en otro (`test_n02_literal_touch`).

- **Resultado en 7da6461:** `UnsafePath("la base tiene otro nombre (enlace duro)")` en los dos casos, también al reintentar.
- **La base compartida no se tocó:** el WAL del alias queda sin aplicar. Al quitar el alias, el nombre original abre con `(45 eventos, rolled_back=False)`. En f259e87 el mismo test falla (`DID NOT RAISE`).
- **Variantes que se rechazan:**
  - un `.writer` con la tabla `high_water` creada pero vacía: `UnsafePath`;
  - un `.writer` del alias que es enlace duro al `.writer` original: `UnsafePath "un archivo auxiliar de la base tiene otro nombre"`;
  - un `.writer` que es symlink: `UnsafePath "…es un symlink"`.
- **Variante residual (R22):** el `.writer` copiado **con la marca vieja**, junto con el WAL. El alias abre y su replay da 40 de 45, sin rastro. Pero al volver a abrir por el nombre original, este da `JournalCorrupted(...)` con `rolled_back=True`, porque su marca es (45, 45). Es exactamente el residual documentado en R22 ("copie también el `.writer` con una marca vieja") y ADR-0014 §2. No lo cuento como hallazgo nuevo.

### ADV-0004-01. VERIFICADO

- `test_adv0004_01_*` pasa.
- La vía que lo dejaba NO VERIFICADO, N-02, está cerrada (arriba).
- La regla nueva, `_check_alias_mark`, se aplica antes de `_open_main`, como dice ADR-0014 §2.

### ADV-0004-04. VERIFICADO

- `test_adv0004_04_*` pasa: `DELETE FROM anomalies` da `JournalCorrupted` en `replay`.
- La sustitución que mencionaba el propio hallazgo, N-01, queda detectada por la cadena de huellas de `anomalies`.

## Lo ya verificado no se rompió

- **ADV-0004-02:** `test_adv0004_02_*` pasa. La detección se mantiene después de más tráfico: sonda `p5` del verificador 1, en verde.
- **ADV-0004-03:** `tests/invariants` está en verde dentro de la suite completa y `test_adv0004_03_*` pasa.
- **ADV-0004-05:** `test_hard_link_alias_with_a_live_writer_hits_the_inode_lock`, `test_same_directory_alias_*` y `test_r21_*` pasan.
- **ADV-0004-06:** sin cambios.
- **ADV-0003-58:** `test_adv58_*` (3 tests) pasan.
- **N2 del PR #3:** los scripts originales dan los mismos rechazos (tabla de comandos).

## Sin falsos positivos

- **Ciclos legítimos** (`test_legit_many_cycles_with_quarantine_and_overflow`): 8 aperturas y cierres con P0 en conflicto, 160 anomalías no P0 (100 en `anomaly_overflow`), una fila del inbox dañada que va a cuarentena y `process_inbox` alterno. Nunca aparece `rolled_back`. Al final quedan journal 39, cuarentena 1, P0 8 y `damaged` 0.
- **Sonda `p4` del verificador 1:** sigue en verde.
- **kill -9 real con `tests/_support/crash_child.py`** (`test_real_kill9_cycles`): 6 corridas, 5 de ellas con SIGKILL (`rc == -9`) y una limpia. Tras cada una se reabre: `rolled_back=False` y todos los ACK impresos están en el journal. Total: 328 ACK y 328 eventos en el journal.
- **kill -9 real con P0 en conflicto** (`test_real_kill9_with_p0_conflict_child`, hijo propio): 4 ciclos de 10 eventos, un pánico en `CONFLICT` y SIGKILL sin cierre. Al reabrir: `rolled_back=False`, `damaged=0`, los P0 acumulados (1, 2, 3, 4) y el journal en 10·i.
- **Coste:** con 1 000 anomalías, abrir y cerrar cuesta 7,5 ms de media; con 20 000, 91,3 ms. No es un problema.

## Tests del autor cambiados (f259e87 → 7da6461)

- **`test_damaged_anomaly_is_counted_and_does_not_hide_the_rest`: no se debilitó.**
  - Antes exigía `== PriorityEvidence((good,), 1)`, con `rolled_back=False` implícito.
  - Ahora exige lo mismo en `(events, damaged)` y además `rolled_back is (damage != "raw")`.
  - Es la consecuencia correcta: cambiar la huella guardada cambia la cadena. La aserción es igual de estricta, o más.
- **Los tres tests nuevos solo agregan exigencias:**
  - `test_evidence_replaced_by_a_valid_non_p0_row_is_a_rollback` (N-01) exige `PriorityEvidence((), 0, rolled_back=True)`;
  - `test_opening_leaves_a_mark_even_without_a_clean_close`;
  - `test_alias_with_an_empty_writer_file_is_unsafe[same_dir, other_dir]` (N-02) exige `UnsafePath` "otro nombre" y que el WAL viejo no se haya aplicado.
- **Ningún otro test cambió** desde f259e87: `tests/adversarial`, `test_sqlite_store_hardening.py` e invariantes están intactos.

## Documentación frente al código

- **ADR-0014 §2: coincide.** El alias necesita un `.writer` con marca; uno vacío o sin marca es `UnsafePath` y se rechaza antes de que SQLite abra la base (`_check_alias_mark` antes de `_open_main`). Lo comprobé: el WAL del alias queda sin aplicar. El residual R22 ("copie también el `.writer` con una marca vieja… o reponga un estado posterior a la última apertura") lo reproduje tal cual.
- **ADR-0014 §10: coincide.**
  - La marca se guarda al abrir (si no hubo vuelta atrás) y al cerrar limpio, con la cuenta y la cadena de `raw_sha256` en orden de `id`.
  - Al abrir se compara la cadena de las N primeras anomalías.
  - No se reemplaza la marca si `rolled_back`.
  - Tras un kill -9 queda la marca de la apertura (`test_opening_leaves_a_mark…` y mis kill -9).
- **T29: coincide.** Dice "por debajo de la marca de la última apertura o cierre limpio … `DELETE` o `UPDATE` … sí se detectan, y un alias con un `.writer` vacío se rechaza". La frase residual "o reponer un WAL viejo después de un crash" es ahora conservadora: un WAL anterior a la última apertura sí se detecta.
- **R22: coincide.**
- **R21: coincide en lo esencial,** pero conserva "la marca de agua del último cierre limpio" y no menciona la regla del `.writer` sin marca (O-02). Sigue "Mitigado, pendiente de verificación". Con esta verificación R21 queda respaldado; cambiar el estado lo decide ian.

## Hallazgos nuevos

### M-01. Baja. Un valor no entero en la marca de `<base>.writer` hace que `open` lance `ValueError` (no `StoreError`) y deja tomado el `flock` en el proceso

- **Reproducción:** `cd <repo>; PYTHONPATH=$PWD/tests uv run pytest -q -p no:cacheprovider -s --rootdir=. /tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/verif2/test_v3.py -k text_value`
- **Pasos:**
  1. Se abre y se cierra limpio.
  2. Se ejecuta `UPDATE high_water SET rows = 'x'` en el `.writer`. La tabla no es STRICT, así que acepta el texto.
  3. Se reabre.
- **Resultado:**
  - `marca con texto -> ValueError invalid literal for int() with base 10: 'x' | es StoreError: False`;
  - después, `reintento en el mismo proceso: StoreLocked ya hay otro escritor abierto sobre la misma base`.
- **Por qué pasa:** en `open`, el bloque de `_check_mark` solo captura `sqlite3.Error`. Un `ValueError` de `int(mark[...])` en `_rolled_back` sale sin cerrar `conn`, `lock` ni `inode_lock`. Los demás bloques de `open` usan `BaseException`.
- **Origen:** no lo introdujo 7da6461. Lo reproduje igual sobre f259e87 y viene de bffc92a, dentro de este mismo PR (en main no existe `high_water`).
- **Impacto:** el journal no abre por un valor del archivo auxiliar, con una excepción fuera de la jerarquía `StoreError`. Mientras no se libere la traza, un reintento en el mismo proceso da `StoreLocked`. Falla en dirección segura, porque no abre, pero el runner puede no esperar esa excepción.
- **Corrección posible** (la decide ian): capturar `BaseException` en ese bloque, cerrar los tres manejadores y traducir los errores de tipo a `JournalCorrupted`; o crear `high_water` como `STRICT`.

### M-02. Baja. Un mutante sobreviviente en `_rolled_back` produciría un falso `rolled_back` tras cada kill -9 con un conflicto nuevo, y ningún test del repo lo mata

- **El mutante:** `x__rolled_back__mutmut_37` cambia `_anomaly_chain(conn, anomalies[0]) != anomalies` por `_anomaly_chain(conn) != anomalies`, es decir, compara la cadena **completa** con la marca. Sobrevive (`uv run mutmut results` en la copia de mutación).
- **Reproducción manual:** en una copia `git archive 7da6461` (`scratchpad/verif2/m02`) apliqué ese cambio con `sed`.
  - `uv run pytest -q tests/unit/adapters tests/adversarial tests/faults tests/integration` da `308 passed`: el mutante no muere.
  - Mi sonda `test_real_kill9_with_p0_conflict_child` falla con `PriorityEvidence(events=(…), damaged=0, rolled_back=True)`: un pánico en conflicto recibido después de la apertura, más un kill -9 real, se marca como vuelta atrás.
- **Impacto:** el código actual es correcto. Pero el único límite que evita falsos positivos de "base manipulada", que tras un crash degradarían la salud de todos los dispositivos, no tiene test. Mutación y cobertura superan los umbrales igual (92,17 %, 100 %).
- **Corrección posible:** un test con una anomalía nueva después de la marca de apertura y `_release()` (como kill -9, o con `crash_child`) que exija `rolled_back=False`.

**Otros sobrevivientes en código nuevo, menores:**

| Mutante | Cambio | Valoración |
|---|---|---|
| `_check_mark__mutmut_5` | `return True` con esquema < 3 | Solo alcanzable con migraciones recortadas en tests |
| `_check_alias_mark__mutmut_7` | Mensaje envuelto en `XX…XX` | El `match="otro nombre"` sigue encontrando el texto |
| `open__mutmut_37` | `_translate(None)` en el error de `_check_mark` | La rama de error SQLite de la marca al abrir se ejecuta sin comprobar el tipo de error |
| `_save_high_water__mutmut_2` | `or` → `and` | Ya lo informó el verificador 1 |
| `open__mutmut_3` | Mensaje del `TypeError` | Cosmético |

## Observaciones menores

- **O-01. Residual de N-01 tras un crash.** T29 y R22 cubren por la marca de apertura un `UPDATE` o `DELETE` de una anomalía nacida después de esa marca y seguido de un kill -9 (residual reproducido arriba). Pero R22 lo formula como "reponer un estado", y conviene nombrarlo explícitamente.
- **O-02. Texto viejo "último cierre limpio".** Sigue en ADR-0014 §4 (`rolled_back`…), en R21, en `docs/sprints/SPRINT-02.md`, en los comentarios de `sqlite_store.py` (líneas 95 y 394) y en el docstring de `replay` (línea 846). El comportamiento ahora es "última apertura o cierre".
- **O-03. Esquema de `high_water` sin migración.** La columna `anomaly_chain` se agregó con `CREATE TABLE IF NOT EXISTS`: un `.writer` creado por f259e87 haría fallar `open` con `StoreError("error de SQLite: OperationalError")`. No afecta a main, que no tiene `high_water`, ni a ninguna instalación real. Solo a bases de desarrollo de esta rama.

## Riesgos que quedan

- **R22** (copiar o reescribir el `.writer`, o un estado posterior a la marca tras un crash) sigue abierto y documentado, hasta el MAC del Sprint 7.
- **M-01 y M-02**, hasta que ian decida.
- **La carga bajo coverage** conviene confirmarla como ruido en CI, donde corre por separado.
- **No verifiqué** `flock` sobre NFS ni sobre 9p.
