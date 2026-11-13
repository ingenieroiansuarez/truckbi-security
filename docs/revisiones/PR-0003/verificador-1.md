# Verificación independiente de las correcciones del PR #3 (commit 06db9f9)

**Resumen:** los 20 hallazgos marcados "Corregido" pasan su reproducción: los quedé como VERIFICADO. ADV-0003-58 sigue rojo por la razón del hallazgo, como se esperaba. Encontré **3 hallazgos nuevos (N1–N3)**. Ninguno es una regresión de las correcciones, pero muestran que tres arreglos (la cadena del journal, el enlace duro y el tope de anomalías) cierran la reproducción del adversario y no la causa de fondo. Cada uno se reproduce con un script corto. tests/spec no se tocó. No modifiqué código ni tests, no hice push y no marqué nada como Rechazado.

Worktree: `/home/claude/truckbi-security/.claude/worktrees/agent-a9d904a44482b7908`, HEAD separado en 06db9f9.

## Comandos ejecutados y resultados reales

| Comando | Resultado |
|---|---|
| `git fetch origin feat/sprint-02-journal-inbox-replay` y `git checkout --detach 06db9f9` | HEAD = 06db9f9 |
| `git diff --stat f1736fa..06db9f9 -- tests/spec` | vacío: las correcciones no tocan tests/spec. Desde main, solo lo toca bb8da3c (el especificador). |
| `git diff 9343d3f 06db9f9 -- tests/adversarial/test_adv_0003_ab.py` y `git diff 7a08bd3 06db9f9 -- tests/adversarial/test_adv_0003_cde.py` | vacíos: los dos archivos son copia literal de los commits de los adversarios |
| `diff` entre `git show 3997892:tests/adversarial/test_adv_0003_ab.py` y `docs/revisiones/PR-0003/adversario-1-A-B-tests-original.py.txt` | idénticos |
| `uv run pytest -rA tests/adversarial/test_adv_0003_ab.py tests/adversarial/test_adv_0003_cde.py` | **31 passed, 1 failed**. El que falla es `test_adv58_reused_sequence_does_not_hide_a_panic`. |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-fail-under=100` | 2047 passed; **100,00 %** (1453 líneas y 358 ramas, 0 sin cubrir); rc=0 |
| `uv run pytest --ignore=tests/unit --ignore=tests/spec` (integration, e2e, invariants, adversarial, security, faults, load y tools) | 264 passed, 1 failed (el mismo adv58); 170 s |
| `pytest "tests/load/test_journal_load.py::test_p2_burst[8-0.0]"` más `::test_full_queue_rejects_explicitly_and_loses_nothing`, 5 veces | 5/5: 2 passed |
| `uv run python tools/mutation.py run` sobre sqlite_store, ingest y runner, seguido de `check_mutation.py --only` con esos 3 archivos | rc=0. guardian_edge **97,22 %** (419/431); guardian_adapters **91,47 %** (611/668); umbral 80 % |
| `ruff check .`, `ruff format --check .`, `mypy` | ok, ok (154 archivos), ok |
| Scripts propios en el scratchpad, `exp/e1_tail.py` a `exp/e4_anom.py` | ver N1–N3 |

## Tabla por hallazgo

| Hallazgo | Estado | Evidencia |
|---|---|---|
| ADV-0003-01 (callback que lanza mata el escritor) | **VERIFICADO** | El test 01 pasa. `_notify` aísla cada callback y lo cuenta en `callback_errors`. `offer` ahora comprueba `is_alive()`. `stop()` drena la cola y cuenta en `abandoned` lo que no pudo persistir. |
| ADV-0003-02 / 02b (fila dañada del inbox bloquea todo) | **VERIFICADO** | 02 y 02b pasan. `_move_inbox` pasa la fila a `quarantine` con sus bytes y sigue con las demás. Pendiente: no hay estado `DEGRADED` y `quarantined()` no se usa fuera del store (ni el runner ni la CLI la consultan). |
| ADV-0003-03 (códigos extendidos) | **VERIFICADO** | 03 pasa con 779, 523, 517 y 261. `_translate` compara `& 0xFF`. |
| ADV-0003-04 (dos out_of_order seguidos) | **VERIFICADO** | 04 pasa. El orden de entrega queda [2, 1, 0], que cumple "cada uno justo después del siguiente". Está documentado en ESCENARIOS.md, en el código y en el test del autor. Ningún test de spec fija el orden anterior. |
| ADV-0003-05 (carrera offer/stop) | **VERIFICADO** | 05 pasa. `_closed`, el recheck después de encolar con `_withdraw`, y el drenaje final. |
| ADV-0003-06 (migraciones con hueco) | **VERIFICADO** | 06 pasa: `MigrationError` si lo aplicado no es exactamente 1..k. |
| ADV-0003-07 / 07b (T29 exagera el digest) | **VERIFICADO**, con N1 | 07 (edición con la huella recalculada) y 07b (borrado en medio) pasan gracias a la cadena `chain` y a `journal_head`. T29 y ADR-0014 §5 dicen ahora que la cadena no tiene clave (riesgo residual). Pero ver **N1**: el texto todavía exagera. |
| ADV-0003-08a / 08b (enlace duro) | **VERIFICADO** (las reproducciones), con N2 | 08a da `UnsafePath`. En 08b el alias se rechaza y la base original conserva `next_sequence == 40`. La causa de fondo (el candado va por nombre) sigue: ver **N2**. |
| ADV-0003-09 (G19 P2 inestable) | **VERIFICADO** | Ráfaga sin pausa (25b4cb9, posterior a dd4aaed) más el test determinista `test_full_queue_rejects_explicitly_and_loses_nothing`, que frena el escritor dentro del commit: 8 aceptados, 12 rechazos explícitos y 9 persistidos. 5/5 corridas verdes. Pendiente sin corregir (estaba en el impacto, no en la corrección propuesta): la aserción de recuperación en `run_p2` casi no puede fallar, y el margen de RSS de P1 sigue en 4,83 % contra 5 %. |
| ADV-0003-10 (G08 da 100 % con 0/0) | **VERIFICADO** | `Score` con total 0 se informa como "no aplica". Un archivo de `--only` sin mutantes y fuera de `EXEMPT` hace fallar la compuerta (tests nuevos en `tests/unit/test_check_mutation.py`). `retention.py` está en `EXEMPT` con su razón. |
| ADV-0003-51 (borrado o fila colada no detectados) | **VERIFICADO**, con N1 | Los dos tests adv51 pasan (cadena más cabeza). |
| ADV-0003-52 (fila dañada bloquea un P0) | **VERIFICADO** | adv52 pasa (cuarentena). Queda la misma salvedad de DEGRADED que en 02. |
| ADV-0003-53 (callback silencioso) | **VERIFICADO** | adv53 pasa. |
| ADV-0003-54 (chmod sobre un archivo ajeno; /proc y /sys) | **VERIFICADO** | Los dos adv54 pasan. La cabecera se verifica antes de `touch`/`chmod`. Se rechazan `/proc`, `/sys` y `/dev`. Un `OSError` se traduce a `UnsafePath`. Menor: un archivo ajeno **vacío** (0 bytes) se sigue tocando y pasando a 0600. |
| ADV-0003-55 (symlink en un ancestro; dir no 0700) | **VERIFICADO** | Los dos adv55 pasan. Se recorren todos los ancestros, se crea cada nivel con 0700, un directorio existente con permisos para grupo u otros da `UnsafePath` (en el store y en `_replay_dir` del runner), y se rechaza `..`. |
| ADV-0003-56 (la auditoría no ve lo que SQLite abre desde C) | **VERIFICADO** | adv56 pasa. El hook pone un autorizador observador en cada `sqlite3.connect`, y hay controles nuevos de `ATTACH` y `VACUUM INTO`. El test estático `test_inv01_sqlite_authorizer.py` exige `set_authorizer(_deny_attach)` dentro de `_connect`. R18 está actualizado. |
| ADV-0003-57 (códigos extendidos) | **VERIFICADO** | Los 4 parámetros de adv57 pasan. |
| ADV-0003-58 (primero-gana oculta un P0) | **ABIERTO, sigue rojo por la razón del hallazgo** | `AssertionError: un P0 genuino quedó fuera del journal por una secuencia repetida`. El receipt es `CONFLICT` y el journal tiene 3 `connectivity.gnss_lost` y ningún `panic.pressed`. |
| ADV-0003-59 (anomalies sin límite) | **VERIFICADO**, con N3 | adv59 pasa: tope de 64 por `(kind, device_id)` para lo que no es P0, y `anomaly_overflow`. Ver **N3**: el tope se esquiva. |
| ADV-0003-60 (rejected_full mezcla motivos) | **VERIFICADO** | adv60 pasa: existe un `rejected_stopped` aparte. |
| Contradicción ADR-0011 / ADR-0014 | **VERIFICADO** | ADR-0011 dice ahora "ADR-0014 lo precisa: solo si el contenido es el mismo", y ADR-0014 §4 lo cita de vuelta. |

## La corrección de los seis tests del adversario 1, ¿debilitó lo que pedía el hallazgo?

**No.** Cada cambio quitó una precondición que fijaba el defecto, o algo imposible de cumplir:

- **01:** antes exigía `error is not None`, es decir que el escritor muriera, y aislar el callback lo habría dejado rojo. Ahora pide un ACK del pánico, o un rechazo explicado en `error`. Es lo que pedía el hallazgo.
- **02:** quitó la precondición `isinstance(error, JournalCorrupted)`. Ahora es **más estricto**: 2 ACK y las secuencias {1, 2} en el journal.
- **02b:** quitó el `raises` de la primera pasada, que impedía la cuarentena. Ahora exige que el pánico esté en el journal y que la fila dañada no.
- **07:** pedía recuperar el contenido original, que es imposible. Ahora exige `JournalCorrupted` y se dividió en 07 (edición) y 07b (borrado) para que una detección no enmascare la otra.
- **08a:** acepta `UnsafePath` además de `StoreLocked`; los dos son rechazos tipados.
- **08b:** el rechazo vale, pero se agregó `next_sequence == 40` (más estricto).

Tests del autor cambiados en 06db9f9 (sin debilitamiento injustificado):

- **`tests/unit/adapters/test_sqlite_store.py`:**
  - el test de fila dañada pasa de "lanza" a "cuarentena", y verifica los bytes y el motivo: es lo que pedía el hallazgo;
  - el test de migración fallida tiene ahora un `match` más estricto;
  - `mkdir(mode=0o700)` es necesario por el nuevo chequeo de 0700.
- **`test_ingest.py` y `test_mutation_targets.py`:** `rejected_full` pasa a `rejected_stopped`, lo que pidió ADV-60. `_AliveThread` hace falta porque `offer` ahora comprueba `is_alive()`.
- **`test_runner.py`:** [2, 0, 1] pasa a [2, 1, 0] (ADV-04, documentado). Hay además un test nuevo para un directorio de datos con 0755.
- **`tests/security/test_journal_abuse.py`:** `..` pasa de "se acepta" a "se rechaza". Es más estricto y coincide con el nuevo ADR-0014 §7.
- **`tests/integration/test_journal_integration.py`:** quitó `process_inbox` con el esquema v1, porque el paso al journal usa tablas de la migración 3. Ese test ya no ejercita el relleno de la cadena (`_backfill_chain`) sobre filas existentes, pero lo cubre `test_sqlite_store_hardening.py::test_backfill_chains_rows_of_a_database_from_before_migration_3`, también con archivo real. Es una pérdida menor y justificada.
- **`pyproject.toml`:** agrega ignores de ruff (SIM105 y PT018) solo para `test_adv_0003_cde.py`, para no editar la copia literal. Es aceptable.

## Hallazgos nuevos

**N1 (Media, A/E). Borrar la cola del journal pasa sin detección con dos sentencias SQL, sin calcular ningún hash.**
- Repro: `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/exp/e1_tail.py`.
  - Se usa un journal con las secuencias 0 y 1, y se ejecuta `DELETE FROM journal WHERE position=(SELECT max(position) FROM journal)` seguido de `UPDATE journal_head SET rows=rows-1, chain=(SELECT chain FROM journal ORDER BY position DESC LIMIT 1)`.
  - Al reabrir, el replay devuelve `[(0, 'connectivity.gnss_lost')]` sin error y `next_sequence` sigue en 2 (nadie compara `devices` con el journal).
- Por qué importa: el eslabón anterior ya está guardado en la fila previa, así que truncar la cola no es "reescribir la cadena entera", que es lo que T29 y ADR-0014 §5 dan como residual. Sin embargo, el texto dice que "un borrado … rompe la cadena", y el último evento (por ejemplo un pánico) es justamente el blanco natural.
- Corrección sugerida: decir explícitamente en T29 y en el ADR que el borrado de la cola es residual, y/o comparar `devices.next_sequence` con lo que hay en journal, inbox, anomalies y quarantine. Eso tampoco tiene clave, pero obliga a editar más tablas.

**N2 (Media, A). El arreglo de ADV-08 se esquiva copiando el WAL; incluso permite dos escritores a la vez.**
- **Repro 1:** `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/exp/e2_walcopy.py`.
  - `crash_child` hace un kill -9 con 40 eventos (WAL de 1,47 MB). Después: enlace duro `alias.sqlite3` y `cp` (copia, no enlace) del `-wal` a `alias.sqlite3-wal`.
  - El alias abre, ve 40 y acepta un evento (`accepted`, journal 41).
  - Al reabrir por el nombre original: `next_sequence` 40, journal 40 y **el ACK del alias se perdió** (`False`).
- **Repro 2:** `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/exp/e3_live.py`.
  - Con el primer escritor **vivo**: enlace duro más copia del WAL.
  - `SqliteEventStore.open(alias)` abre ("SEGUNDO ESCRITOR ABIERTO") y `receive` devuelve `accepted`. Hay dos escritores sobre el mismo inodo.
- Causa: `_check_hard_links` acepta cualquier nombre con un WAL no vacío, y el candado sigue yendo por nombre. Hace falta una acción deliberada en el directorio 0700, como en el hallazgo original.
- Corrección sugerida: la que proponía ADV-08, es decir rechazar `st_nlink > 1` siempre, o tomar el candado por inodo (por ejemplo `flock` sobre el archivo de la base). Para ian: rechazar siempre convierte un enlace duro accidental (un backup con hardlinks) en un `UnsafePath` permanente al reabrir. Hoy eso ya pasa cuando el WAL quedó vacío.

**N3 (Baja, D). El tope de `anomalies` se esquiva variando `device_id` en `event_id_reused`.**
- Repro: `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/exp/e4_anom.py`.
  - Se acepta un evento y después se entregan 500 eventos con el mismo `event_id`, otro contenido y un `device_id` distinto cada vez.
  - Resultado: todos `CONFLICT`, **500 anomalías completas** y `anomaly_overflow` = 0.
- Causa: el conteo va por el `device_id` del evento entrante, que elige quien envía, y la `UNIQUE (kind, event_id, raw_sha256)` admite cada contenido distinto.
- Además, las anomalías P0 no tienen tope (es por diseño, ADR-0012). Una inundación de `panic.pressed` en conflicto sigue creciendo sin límite hasta el presupuesto del PR B.
- Corrección sugerida: para `event_id_reused`, contar por el `device_id` del evento original o solo por `kind`. Dejar la inundación de P0 en conflicto como riesgo explícito del PR B.

## Riesgos que quedan (no son hallazgos nuevos)

- La cuarentena no se ve fuera del store: no hay `DEGRADED`, y el runner y la CLI no la consultan. Un evento con ACK que va a cuarentena solo se ve en `store.quarantined()`.
- `_verify_chain` recorre todo el journal en cada `replay()`, también con `device_id`. El costo crece de forma lineal; no lo medí en la Pi.
- Con la regla nueva, rutas de despliegue que pasen por un symlink (por ejemplo `/var/run` → `/run`) o un directorio creado con 0755 dan `UnsafePath`. Es fallar cerrado, pero hay que tenerlo en cuenta al desplegar.

## Lo que no pude revisar

- **semgrep, pip-audit y osv:** no los corrí; los adversarios reportaron semgrep.dev y api.osv.dev bloqueados en este entorno.
- **P1 de 600 s, 1000 kills y `long-runs.yml`:** no los corrí por tiempo.
- **Mutación:** solo sobre los 3 archivos de producción que cambiaron las correcciones, no sobre el resto del PR. Tampoco revisé uno a uno los 57 sobrevivientes de adapters ni los 12 de edge.
- **Fsync real o corte de energía:** requiere banco.
- **ADV-58:** no lo verifiqué como cerrado, porque depende de una decisión de ian.
