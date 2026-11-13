# Revisión adversarial ADV-0004, enfoques C, D y E (rama fix/sprint-02-adv58-r21, commit 882f049)

**Resumen.** El `flock` por inodo cumple su función: con el escritor vivo, ningún alias de la base abre un segundo escritor, tampoco desde otro directorio. Pero el texto del residual de R21 está mal y el riesgo de fondo sigue abierto. Un WAL viejo repuesto pierde ACK sin dejar rastro, con o sin enlace duro y sin necesidad de crash. Encontré además un bypass estático de INV-01 sobre el `fcntl` recién admitido, y la evidencia de P0 de ADV-0003-58 se borra con un solo `DELETE` sin que nadie lo detecte.

- 4 hallazgos con test rojo: 0 Críticos, 0 Altos, 4 Medios.
- 2 hallazgos Bajo/Info.
- No modifiqué código de producción.
- No cerré ni rechacé nada.

**Reemplazo del test de ADV-0003-58:** `tests/adversarial/test_adv_0004_cde.py::test_adv58_conflicting_panic_is_never_lost_silently`, con dos casos: `[receive]` y `[receive_many]`. Lo complementa `test_adv58_panic_reusing_an_event_id_is_never_lost_silently`. Ambos están en verde. El original `tests/adversarial/test_adv_0003_cde.py::test_adv58_reused_sequence_does_not_hide_a_panic` queda sin tocar y sigue en rojo, como se esperaba.

## Rama y comandos

Rama `adv/0004-cde`, creada desde `origin/fix/sprint-02-adv58-r21`. Commit a843933, con push hecho a `origin/adv/0004-cde`. Archivo nuevo: `tests/adversarial/test_adv_0004_cde.py`.

| Comando | Resultado real |
|---|---|
| `uv run pytest -q tests/unit/adapters/test_sqlite_store_r21_adv58.py tests/invariants` (antes de mis tests) | 131 passed |
| `uv run pytest -q tests/adversarial/test_adv_0004_cde.py` | 4 failed (ADV-0004-01 a 04, a propósito) y 5 passed (controles y reemplazo de adv58) |
| `uv run pytest -q tests/unit/adapters tests/invariants tests/adversarial` | 374 passed, 5 failed: los 4 de arriba más el `test_adv58_reused_sequence_does_not_hide_a_panic` original |
| `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` | All checks passed; 159 files already formatted; Success: no issues found |

No corrí cobertura completa, mutación, carga ni el fuzzing largo: no estaban en mi encargo de adversario y no tengo resultados que informar.

## Hallazgos

### ADV-0004-01. Media · D/E · CONFIRMADO. R21: alias en el mismo directorio con WAL viejo tras un cierre limpio pierde 5 ACK sin rastro

- **Ubicación:** `sqlite_store.py`, `_check_hard_links` (regla "dos nombres de la base tienen WAL con datos"). También ADR-0014 §2, R21 y T29.
- **Reproducción:** `uv run pytest tests/adversarial/test_adv_0004_cde.py::test_adv0004_01_same_dir_alias_with_stale_wal_after_clean_close_loses_acks` falla con `AssertionError: 5 ACK perdidos sin rastro: journal 40, next_sequence 40`.
  1. El escritor vivo acepta 40 eventos.
  2. Se copia el `-wal` fuera del directorio.
  3. El escritor acepta 5 más y cierra limpio: SQLite hace checkpoint y borra el WAL.
  4. Se crea `os.link(db, alias)` en el **mismo** directorio y se pone la copia como `alias.sqlite3-wal`.
  5. `open(alias)` abre sin error y `replay()` entrega 40 de 45 eventos, sin ningún error.
- **Por qué pasa:** la regla de "dos nombres" solo mira si hay otro WAL con datos. Tras el cierre limpio el WAL del nombre original ya no existe, y el `flock` no ayuda porque no hay otro escritor vivo.
- **Contradicción documental, citas textuales:**
  - ADR-0014 §2 dice: "si ninguno lo tiene, o si otro nombre de la misma base en el mismo directorio también tiene un WAL con datos (una copia), es `UnsafePath`. **Residual:** un enlace duro en otro directorio con una copia del WAL, abierto después de que el escritor murió, no se ve".
  - R21 queda como "Mitigado".
  - El caso reproducido es en el mismo directorio y sin ningún crash.
- **Impacto:** la pérdida de ACK que R21 dice cerrar sigue ocurriendo. Pasa `integrity_check`, la cadena y `_verify_last_sequences`.
- **Corrección propuesta:**
  - Corregir el texto del residual en ADR-0014 §2, R21 y T29.
  - No marcar R21 como "Mitigado" mientras exista la clase "WAL viejo" (ver ADV-0004-02).
  - Una mitigación real necesita ligar el WAL a la base. Por ejemplo: guardar en `journal_head` el conteo y el eslabón, y comparar al abrir con una huella persistida fuera del WAL. O, al cerrar limpio, dejar un marcador que invalide WAL posteriores. La decisión es de ian; el MAC del Sprint 7 también lo cubriría.

### ADV-0004-02. Media · D/E · CONFIRMADO. T29: copiar un WAL viejo sobre `<base>-wal` trunca la cola sin rastro, con cero SQL y sin enlace duro

- **Ubicación:** T29 en MODELO_AMENAZAS, ADR-0014 §5 y R21.
- **Reproducción:** `uv run pytest tests/adversarial/test_adv_0004_cde.py::test_adv0004_02_restored_stale_wal_truncates_the_tail_without_trace` falla con `cola truncada sin rastro: 40 de 45`. Script equivalente: `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/exp/e1b.py`, que da `abrio: journal 40 next 40`, `replay 40`.
- **Contradicción documental, citas textuales:**
  - T29 dice: "para borrar la cola sin dejar rastro le bastan tres sentencias SQL sin calcular ningún hash".
  - ADR-0014 §5 dice: "con esas tres sentencias SQL, sin calcular hashes, la cola desaparece sin rastro".
  - En realidad basta con `cp` de un WAL viejo.
- **Consecuencia para R21:** quien puede hacer el ataque de R21 (escribir dentro del directorio 0700) puede hacer este, que es más simple. Las reglas de enlaces duros no cierran la pérdida de ACK.
- **Impacto:** un atacante o un mal "restore" de archivos pierde eventos P0 confirmados sin ningún aviso. Hoy está subestimado en el modelo de amenazas.
- **Corrección propuesta:** documentarlo en T29 y en R21 como residual hasta el Sprint 7, o mitigarlo con la idea de ADV-0004-01.

### ADV-0004-03. Media · C/E · CONFIRMADO. INV-01 (a): `fcntl.flock.__self__` es el módulo `fcntl`; `.ioctl` desde el store no lo ve ningún chequeo estático

- **Ubicación:**
  - `tests/invariants/test_inv01_no_actuation.py`: `_fcntl_offenses` solo mira `Attribute` con `value` igual a `Name('fcntl')`.
  - `FORBIDDEN_ATTRS` no incluye `__self__`.
  - Afecta lo que afirman `pyproject.toml` (comentario de `ignore_imports`), ADR-0014 §9 y R18: "`fcntl` solo en el store y solo `flock` (test estático …)".
- **Reproducción:** `uv run pytest tests/adversarial/test_adv_0004_cde.py::test_adv0004_03_fcntl_static_guard_misses_module_via_dunder_self` falla con `fcntl.ioctl alcanzable desde el store sin que INV-01 (a) lo vea`.
  - El test agrega a la fuente real de `sqlite_store.py` la línea `return fcntl.flock.__self__.ioctl(handle, 0x5401)`.
  - No la detecta `_fcntl_offenses`, ni `_capability_offenses`, ni `FORBIDDEN_WORDS`.
- **Impacto:** se abre una vía estática a `ioctl`, el camino a un tty o un dispositivo, desde el único módulo que puede importar `fcntl`. La auditoría en ejecución sí reporta `fcntl.ioctl`, pero solo en el código que se ejecuta durante los escenarios.
- **Corrección propuesta:**
  - Agregar `__self__` (y `__objclass__`, `__module__` donde corresponda) a `FORBIDDEN_ATTRS`.
  - En `_fcntl_offenses`, rechazar cualquier atributo sobre `fcntl.flock`.
  - Es una clase general: `x.__self__` sobre cualquier builtin devuelve su módulo (`sqlite3.connect.__self__` es `_sqlite3`). Conviene un caso en `test_fcntl_check_catches` y en el test de capacidades.

### ADV-0004-04. Media · C/D · CONFIRMADO. ADV-0003-58: la única copia de un pánico en conflicto se borra con un `DELETE` y `p0_conflicts` responde `PriorityEvidence((), 0)`

- **Ubicación:**
  - `sqlite_store.py`: `p0_conflicts`, `_SQL_ANOMALY_EVIDENCE` y la tabla `anomalies`, que no tiene cadena, cabeza ni cuenta.
  - ADR-0014 §4: "No se pierde ni se sobrescribe nada".
  - Docstring de `p0_conflicts`: "un pánico real nunca se descarta en silencio".
- **Reproducción:** `uv run pytest tests/adversarial/test_adv_0004_cde.py::test_adv0004_04_deleting_p0_evidence_is_detected` falla con `assert PriorityEvidence(events=(), damaged=0) != PriorityEvidence(events=(), damaged=0)`.
  - Basta `DELETE FROM anomalies`.
  - El replay y el `integrity_check` pasan.
  - `damaged` queda en 0, así que el reducer no marcaría `DEGRADED`.
- **Comparación con el journal:** borrar del journal exige tres sentencias (N1/N4); aquí basta una. Por la misma falta de clave, reemplazar `raw` por un evento no P0 válido con su sha256 recalculado también pasa sin detección.
- **Impacto:** la evidencia que el contrato decidido pone en lugar del journal tiene menos protección que el journal, y T29 no la menciona.
- **Corrección propuesta:** encadenar `anomalies` con su propia cabeza, o al menos guardar en `journal_head` o en `devices` una cuenta de P0 en conflicto que el open o `p0_conflicts` verifique. Como mínimo, documentarlo en T29 como residual hasta el MAC del Sprint 7.

### ADV-0004-05. Baja · C · CONFIRMADO. El test del autor `test_hard_link_alias_with_a_live_writer_hits_the_inode_lock` no prueba lo que su nombre dice

- **Ubicación:** `tests/unit/adapters/test_sqlite_store_r21_adv58.py`.
- **Qué pasa:** el test acepta `(StoreLocked, UnsafePath)`, y quien lo frena es la regla de "dos nombres" (`UnsafePath`), no el `flock`. Lo demuestra `test_r21_author_live_alias_test_is_stopped_by_the_name_rule_not_the_flock`, en verde, que exige `UnsafePath` con el mensaje "dos nombres".
- **Cobertura real:** el `flock` con un alias sí funciona, como muestra mi control `test_r21_inode_lock_stops_a_live_alias_in_another_directory` (verde, `StoreLocked` "misma base"). Pero ningún test del autor lo cubre con otro nombre: solo con el mismo nombre y `.writer` borrado.
- **Corrección propuesta:** que el test del autor exija `StoreLocked` con un alias en otro directorio.

### ADV-0004-06. Info · C · PLAUSIBLE. `damaged` es global y el ROADMAP no lo menciona

- **Ubicación:** `PriorityEvidence.damaged` en `sqlite_store.py` y ROADMAP Sprint 3.
- **Qué pasa:**
  - La salud `DEGRADED` es "salud del dispositivo", pero `p0_conflicts` descarta la columna `anomalies.device_id` para las filas dañadas. Con más de un `device_id` en el store, el reducer no puede saber qué dispositivo degradar.
  - El ROADMAP dice "si hay alguna, marca la salud del dispositivo `DEGRADED` con esos eventos en la traza", sin mencionar `damaged`. El docstring, en cambio, dice que el reducer las trata como `DEGRADED`.
- **Corrección propuesta:** devolver `damaged` por `device_id` y alinear el texto del ROADMAP.

## Lo que intenté y no encontró problema

- **Pérdida de P0 en conflicto por la restricción `UNIQUE`:** la clave `(kind, event_id, raw_sha256)` incluye la huella, así que dos pánicos distintos con la misma secuencia o el mismo `event_id` se guardan los dos. Una re-entrega idéntica no se duplica. Lo cubre mi test de reemplazo.
- **Tope de anomalías sobre P0:** no se aplica, se guarda siempre (también lo prueba el autor).
- **Lote `receive_many` con un pánico en conflicto en medio de eventos aceptados:** el pánico aparece una vez, en orden, y sobrevive a reabrir con otro `boot_id`.
- **Pánico con secuencia libre:** se acepta y llega al journal, y no aparece como evidencia.
- **`priority_of` con un tipo desconocido en una anomalía dañada:** no es posible, porque `parse_event` valida el enum antes (el resultado es `damaged`, no `KeyError`).
- **Liberación del `flock`:** el candado se suelta en `close`, en la muerte simulada por `fault_hook`, al fallar `.writer` y al fallar `_open_main` (tests del autor revisados). El orden en `_release` es correcto: SQLite se cierra antes que el inodo.
- **Reexportación de `fcntl` desde otro módulo:** `sqlite_store.fcntl`, `from guardian_adapters.sqlite_store import fcntl` y `from fcntl import flock` los atrapan `FORBIDDEN_ATTRS` o `_fcntl_offenses`. La única vía que encontré es `__self__` (ADV-0004-03).
- **Auditoría en ejecución:** la rama `fcntl.flock` va antes del prefijo prohibido `fcntl.`, y `ioctl`, `fcntl.fcntl` y `lockf` siguen reportados. Los controles nuevos pasan.
- **Ruta hacia actuadores o cruce de tenant** en el diff: no hay. La evidencia degrada (dirección segura) y no produce `ALERT`.

## Lo que no pude revisar y por qué

- **`flock` en NFS o 9p:** en Linux sobre NFS se emula con candados POSIX, que sí interfieren con los de SQLite y se sueltan al cerrar cualquier descriptor. No tengo ese sistema de archivos aquí; el objetivo es la Pi con SSD local.
- **TOCTOU entre `_prepare` y `path.open("rb")`:** un reemplazo por symlink en esa ventana sería un riesgo previo a este PR, y exige escritura en el directorio 0700. No lo reproduje.
- **Si un `panic.pressed` en conflicto debe abrir el flujo de pánico:** el ROADMAP lo deja al especificador del Sprint 3 con ian. Si se decide que sí, un emisor que reutilice secuencias podría inyectar pánicos por esta vía. Hay que atacarlo cuando exista el reducer.
- **Sincronización a la nube:** la evidencia en `anomalies` no está en el journal ni en su cadena. Si la nube solo recibe el journal, el operador no ve el pánico en conflicto salvo por el evento de salud que emita el reducer (Sprint 3 o posterior).
- **Inundación de P0 en conflicto:** `p0_conflicts` hace `fetchall` sin tope. Está documentado como T31 y pendiente del PR B.
- **Cobertura, mutación y carga del cambio:** no las corrí, como dije arriba.
