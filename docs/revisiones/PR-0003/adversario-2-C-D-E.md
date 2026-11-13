# Revisión adversarial PR #3: enfoques C, D y E (ADV-0003-51 a 60)

- **Worktree:** `/home/claude/truckbi-security/.claude/worktrees/agent-afb8704c1b909ab40`
- **Rama:** `adv/3-cde`, creada desde `feat/sprint-02-journal-inbox-replay` (`dd4aaed`).
- **Base del diff:** `main` = `origin/main` = `3c0d437`. Usé `git diff 3c0d437...HEAD` desde el principio, así que la nota del coordinador no cambia nada.
- **Commit:** `7a08bd3 test(adversarial): reproducciones ADV-0003-51 a 60 (enfoques C, D y E)`. No hice push.
- **Tests rojos:** `tests/adversarial/test_adv_0003_cde.py`. Son 17 tests: 16 fallan hoy y 1 es un control que pasa.
- **Código de producción:** no lo modifiqué.

## Comandos ejecutados y resultados reales

| Comando | Resultado |
|---|---|
| `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; uv sync -q` | OK |
| `uv run pytest -q -x -p no:cacheprovider` (suite completa de la rama, sin mis tests) | `2207 passed in 198.51s` |
| `uv run pytest -p no:cacheprovider tests/adversarial/test_adv_0003_cde.py -q` | `16 failed, 1 passed in 2.21s`. Cada fallo es por la razón descrita en su hallazgo (lo verifiqué con `--tb=line`). |
| `uv run ruff check tests/adversarial/test_adv_0003_cde.py` (después de `--fix` y `format`) | Quedan 2 avisos de estilo (SIM105 y PT018) en tests que de todos modos están rojos. |
| Experimentos en scratchpad: `e1.py` (VACUUM INTO / ATTACH), `e2.py` (symlink, permisos, hard link, fila envenenada, callback, códigos extendidos), `e3.py` (ENOSPC real en un tmpfs de 300 KB), `e4.py` (/proc) | Resultados citados en cada hallazgo. El tmpfs ya está desmontado. |

## Hallazgos

### ADV-0003-51: el digest por fila no detecta un borrado ni una fila colada (T29 dice lo contrario)
- **Severidad:** Media · **Enfoque:** E y D · **Veredicto:** CONFIRMADO
- **Ubicación:** `packages/adapters/src/guardian_adapters/sqlite_store.py` (`_decode`, `_read_journal`). La afirmación está en la fila T29 de `docs/seguridad/MODELO_AMENAZAS.md`.
- **Reproducción:** `uv run pytest tests/adversarial/test_adv_0003_cde.py -k adv51`.
  - Un `DELETE FROM journal WHERE event_type='panic.pressed'` pasa sin error: el replay devuelve los otros eventos y ninguna anomalía (`DID NOT RAISE JournalCorrupted`).
  - Una fila `panic.pressed` insertada con su `sha256` recalculado sale en el replay como si fuera genuina.
- **Contradicción:** T29 trata la "Manipulación del journal en disco (fila editada, …) para borrar o colar un evento" y su mitigación dice "Digest sha256 por fila verificado en `process_inbox` y replay". Un sha256 sin clave guardado junto a la fila solo detecta daño accidental. Además, nada compara `devices.next_sequence` con las secuencias del journal, así que un hueco no se nota.
- **Impacto:** quien tenga acceso al archivo puede borrar un pánico sin dejar rastro o colar uno falso.
- **Corrección propuesta:** dos opciones:
  - corregir T29 diciendo que el digest cubre solo daño accidental, y dejar borrado y colado como riesgo abierto hasta el Sprint 7;
  - o agregar al menos una cadena de hash (`prev_digest`) por dispositivo y la detección de huecos de secuencia contra `devices`. Un HMAC con clave del dispositivo llegaría cuando haya gestión de claves.

### ADV-0003-52: una fila dañada en el inbox bloquea para siempre todo lo que viene detrás, P0 incluido
- **Severidad:** Alta · **Enfoque:** D y C · **Veredicto:** CONFIRMADO
- **Ubicación:** `_move_inbox` y `process_inbox` en `sqlite_store.py`; `_write_loop` en `apps/edge/src/guardian_edge/ingest.py`.
- **Reproducción:** `-k adv52`. Se confirma el evento 0, se cambia su `raw_sha256` (falla del medio) y luego se recibe un `panic.pressed`. Las tres llamadas a `process_inbox()` lanzan `JournalCorrupted` y el journal queda `[]` (`assert 'panic.pressed' in []`).
- **Causa:** `process_inbox` mueve en una sola transacción y la deshace entera ante la primera fila mala. No existe cuarentena.
- **Impacto en `IngestPipeline`:** el primer intento fija `error` y el hilo escritor termina. Desde ese momento todo `offer` devuelve `False`, de modo que el edge deja de llevar eventos al journal, pánicos incluidos, hasta que alguien intervenga.
- **Contradicción:** choca con ADR-0012, "Nunca descarta P0 en silencio", y con el espíritu de S12. No es silencioso, pero sí es una pérdida total de servicio provocada por un solo byte.
- **Corrección propuesta:** mover la fila dañada a una tabla de cuarentena (por ejemplo `anomalies` con un `kind` nuevo, conservando los bytes), seguir con las demás filas, y marcar la salud como `DEGRADED`. Agregar un test L4 con este caso.

### ADV-0003-53: si `on_persisted` lanza, el escritor muere en silencio y `offer` sigue aceptando
- **Severidad:** Media · **Enfoque:** D · **Veredicto:** CONFIRMADO
- **Ubicación:** `ingest.py`, líneas 131 a 135. La llamada al callback está fuera del `try`.
- **Reproducción:** `-k adv53`. Resultado: `offer -> True`, `error=None`, el hilo no está vivo y no llega ningún ACK. En el experimento `e2.py` la salida fue `offer after cb error -> True error= None persisted= 1 ack= [] alive= False`.
- **Impacto:**
  - Los eventos aceptados por la cola nunca se persisten ni se rechazan.
  - Los demás eventos del mismo lote, que ya tienen commit, no reciben su ACK.
  - Contradice "nunca descarta en silencio" (ADR-0014 §3 y SPRINT-02-PLAN §4.4).
- **Corrección propuesta:** aislar cada callback (capturar la excepción, registrarla y seguir), o fijar `_error` y hacer que `offer` compruebe `is_alive()`.

### ADV-0003-54: `open` cambia permisos y crea archivos sobre la ruta antes de validarla; `/proc` y `/sys` pasan como "archivo regular"
- **Severidad:** Media · **Enfoque:** E y C · **Veredicto:** CONFIRMADO
- **Ubicación:** `_prepare` y `_check_paths` en `sqlite_store.py`.
- **Reproducción:** `-k adv54`.
  - **Archivo ajeno:** un archivo de texto con modo 0644 queda en 0600 (`assert 384 == 420`) y aparece `config.yaml.writer` a su lado, aunque `open` falla después con `JournalCorrupted` (NOTADB). Como root, apuntar el store a `/etc/passwd` le cambiaría los permisos.
  - **Pseudoarchivos:** `/proc/<pid>/comm` pasa `_check_paths` porque es S_ISREG. Lo que sale es un `PermissionError` crudo, que no es `StoreError`, así que el runner (`except StoreError`) no lo captura. Un archivo de atributo en `/sys` (por ejemplo de GPIO) es S_ISREG del mismo modo, y como root `chmod` sí lo aplicaría. No lo ejecuté sobre `/sys` para no tocar el sistema.
- **Corrección propuesta:**
  - abrir con `O_NOFOLLOW` y comprobar `st_dev`/`st_ino` y el sistema de archivos;
  - si el archivo existe, validar la cabecera "SQLite format 3\0" (o que tenga tamaño 0) antes de cualquier `touch`/`chmod`;
  - rechazar `/proc`, `/sys` y `/dev`;
  - traducir `OSError` a `UnsafePath`/`StoreError`.

### ADV-0003-55: solo se revisa el padre inmediato (un symlink más arriba pasa) y el directorio existente no se fuerza a 0700
- **Severidad:** Baja · **Enfoque:** E · **Veredicto:** CONFIRMADO
- **Ubicación:** `_check_paths` y `_prepare`. También `_replay_dir` en `runner.py` (`root.mkdir(mode=0o700, exist_ok=True)`).
- **Reproducción:** `-k adv55`.
  - `tmp/link -> real` y la ruta `link/sub/j.sqlite3`: el store se abre y escribe en `real/sub` (`DID NOT RAISE UnsafePath`).
  - Un directorio existente con 0777 queda en 0777 (`assert 511 == 448`).
  - Con `parents=True`, los directorios intermedios se crean 0755, porque `mode` solo se aplica al último.
- **Contradicción:** ADR-0014 §7 dice "Directorio 0700; […] se rechazan rutas con enlaces simbólicos", y T29 dice "archivos 0600 en directorio 0700".
- **Corrección propuesta:** recorrer todos los componentes de la ruta (o comparar `resolve()` con la ruta absoluta) y hacer `chmod` del directorio de datos, o rechazarlo si tiene permisos para grupo u otros.

### ADV-0003-56: la auditoría en tiempo de ejecución de INV-01 no ve archivos que SQLite abre desde C
- **Severidad:** Media · **Enfoque:** C (ampliación del gate) · **Veredicto:** CONFIRMADO
- **Ubicación:** `tests/invariants/test_inv01_runtime_audit.py` (hook). La afirmación está en R18 de `docs/seguridad/REGISTRO_RIESGOS.md`.
- **Reproducción:** `-k adv56`. El control abre una conexión dentro de `guardian-run-*` (el hook la acepta), hace `ATTACH '/tmp/adv56-<pid>.db'` y escribe ahí una tabla. El archivo se crea fuera del run y `seen == []`.
- **Contradicción:**
  - El docstring del audit dice "cualquier otra ruta, incluido un nodo `/dev`, se reporta".
  - R18 dice que la auditoría "confina escrituras y `sqlite3.connect` a `guardian-run-*`".
  - En realidad, `ATTACH` y `VACUUM INTO` (que el autorizador también niega; lo comprobé en `e1.py`: "authorization denied") solo los frena el autorizador del código de producción. Si una regresión lo quita, ningún test de INV-01 se pone rojo. Solo queda `test_attach_through_the_store_connection_is_denied` en L6.
- **Corrección propuesta:**
  - En el hook, instalar el autorizador o comprobarlo en cada `sqlite3.connect`, por ejemplo envolviendo la conexión y verificando que `set_authorizer` se llamó.
  - O agregar a INV-01 un test estático que exija `set_authorizer(_deny_attach)` en `_connect`, más un control del audit con `ATTACH`.
  - Corregir el texto de R18.

### ADV-0003-57: `_translate` compara códigos extendidos con los primarios
- **Severidad:** Baja · **Enfoque:** D · **Veredicto:** CONFIRMADO (el mapeo), PLAUSIBLE (que ocurra en campo)
- **Ubicación:** `_translate` en `sqlite_store.py`, líneas 298 a 309.
- **Reproducción:** `-k adv57`.
  - Python expone el código extendido: una UNIQUE real da `2067 SQLITE_CONSTRAINT_UNIQUE`.
  - `SQLITE_CORRUPT_INDEX` (779) y `SQLITE_CORRUPT_SEQUENCE` (523) salen como `StoreError` genérico, no como `JournalCorrupted`.
  - `SQLITE_BUSY_RECOVERY` (261) y `SQLITE_BUSY_SNAPSHOT` (517) salen como `StoreError` genérico, no como `StoreLocked`.
- **Impacto:** se clasifica mal una corrupción detectada a mitad de una corrida (por ejemplo `DELETE FROM inbox` con un índice dañado). Los consumidores que distingan `JournalCorrupted` no reaccionan.
- **Corrección propuesta:** comparar `code & 0xFF`.

### ADV-0003-58: primero-gana en `sequence_reused`, con lo que un `panic.pressed` genuino queda fuera del journal
- **Severidad:** Media · **Enfoque:** C y D · **Veredicto:** PLAUSIBLE
- **Ubicación:** `_receive_one` en `sqlite_store.py`; `SimulatedSensorSource(first_sequence=0)` por defecto en `simulated.py`.
- **Reproducción:** `-k adv58`. Con un journal que tiene las secuencias 0 a 2, una fuente nueva creada con los valores por defecto emite `panic.pressed` con secuencia 0. Recibe `CONFLICT` y el journal no lo contiene.
- **Impacto:**
  - T30 cubre "reemplazar un evento confirmado", pero no la ocupación previa de una secuencia. Un adaptador que reinicie su contador, o una fuente defectuosa que se adelante, hace que todo P0 posterior vaya a `anomalies` y nunca al journal que leerá el reducer.
  - La fuente recibe un `Receipt` (CONFLICT) y descarta el evento.
  - El runner lo hace bien (`resume_source` usa `next_sequence`), pero el valor por defecto de la API es justo el camino inseguro.
- **Corrección propuesta:**
  - que la secuencia la asigne el store y no la fuente;
  - o hacer `first_sequence` obligatorio;
  - y decidir en un ADR si un P0 en conflicto se emite como evidencia, o al menos marca `DEGRADED`.

### ADV-0003-59: `anomalies` crece sin límite con `event_id` nuevos y queda fuera de ADR-0012
- **Severidad:** Baja · **Enfoque:** D y E · **Veredicto:** CONFIRMADO
- **Reproducción:** `-k adv59`. 500 entregas con `event_id` nuevo y la secuencia 0 dejan 500 filas completas (`assert 500 <= 100`).
- **Hueco en los tests existentes:** `test_repeated_conflicts_do_not_grow_without_bound` solo prueba la re-entrega del mismo evento.
- **Impacto:** `anomalies` no tiene prioridad en ADR-0012. Una inundación (T31) llena el disco por esta tabla.
- **Corrección propuesta:** incluirla en el presupuesto del PR B con agregación por `(device, kind, ventana)`.

### ADV-0003-60: `rejected_full` cuenta también las ofertas a un pipeline detenido o caído
- **Severidad:** Baja · **Enfoque:** D · **Veredicto:** CONFIRMADO
- **Reproducción:** `-k adv60`. Un `offer` sin `start()` deja `rejected_full == 1`.
- **Contradicción:** SPRINT-02-PLAN §4.4 lo define como "cuántas ofertas rechazó por cola llena".
- **Impacto:** la métrica de T31 mezcla "inundación" con "escritor muerto" (ver 52 y 53).
- **Corrección propuesta:** un contador aparte, `rejected_stopped`.

### Contradicción documental sin test (Baja, CONFIRMADO)
- ADR-0011 dice: "Un evento con un `event_id` ya visto se descarta sin efecto (idempotencia)".
- ADR-0014 §4 dice: "un `event_id` repetido con otro contenido (`event_id_reused`) es `CONFLICT`: el evento completo se guarda en `anomalies`".
- Hay que actualizar ADR-0011 o citar que ADR-0014 lo precisa.

## Lo que intenté y no encontró problema
- **`VACUUM INTO` y `ATTACH` por la conexión del store:** el autorizador los niega ("authorization denied" / "not authorized").
- **Hard link de la base** (dos nombres, dos `.writer`): SQLite rechaza el segundo `open` con `disk I/O error`. Falla cerrado, aunque como `StoreError` genérico y no como `StoreLocked`.
- **Disco lleno real (ENOSPC en tmpfs, no `max_page_count`):** da `StorageFull`, sin ACK de lo no confirmado, y al reabrir no se perdió nada (`lost 0`). Aparte: el WAL ocupa unos 250 KB con 6 eventos (alrededor de 24 KB por commit antes del checkpoint), un dato a tener en cuenta para dimensionar ADR-0012.
- **Desbordamiento de `sequence + 1`:** el schema limita a 2^53−1, así que no hay overflow en SQLite.
- **Inyección SQL:** todo va parametrizado; ya lo cubren los L6 existentes.
- **Rutas hacia actuadores:** no hay identificadores de actuación nuevos. `threading`, `queue`, `contextlib` y `enum` no abren capacidades. `sqlite3` y `tempfile` están restringidos por módulo. La excepción `SqliteEventStore.open` no se puede tomar prestada (los tests existentes lo cubren).
- **Flujo de crash del runner:** revisé `crash_before_commit`, `crash_after_commit`, `out_of_order` combinado con crash y `resume_source`. No encontré pérdida ni duplicado.
- **Workflows:** los inputs de `long-runs.yml` pasan por `env` (sin inyección de script), las acciones están fijadas por SHA, `persist-credentials: false` y `permissions: contents: read`. Detalle menor: en `ci.yml`, `--diff-filter=AM` excluye de la mutación del PR los archivos renombrados y modificados.
- **Umbrales de G08:** coinciden con QUALITY_GATES (90 % en domain, 80 % en el resto); no hay `# pragma: no mutate` en el código fuente.
- **Harness kill -9:** comprueba ACK ⊆ journal, sin duplicados, sin huecos y con bytes exactos. Hay un vacío: el kill nunca cae durante `open`/migración, porque la espera empieza después de `READY`.

## Lo que no pude revisar y por qué
- **Corte de energía real o `fsync` mentiroso del SSD:** necesita banco (F2-03).
- **Que `SQLITE_CORRUPT_INDEX` aparezca de verdad en tiempo de ejecución:** no logré fabricar un índice dañado en el tiempo disponible, así que el test usa una excepción construida a mano.
- **`chmod` sobre `/sys` como root:** no lo ejecuté para no modificar el sistema anfitrión.
- **Carga P1/P2 y `tools/perf/journal_load.py`, y la mutación completa:** quedan fuera de C, D y E. No corrí `long-runs`.
- **semgrep y pip-audit:** semgrep.dev y api.osv.dev están bloqueados en este entorno.
- **Invariante de pérdida de señal y ALERT (§9):** todavía no hay reducer, así que no aplica a este PR.
