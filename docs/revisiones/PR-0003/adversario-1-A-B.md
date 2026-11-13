# Revisión adversarial PR #3: enfoques A (Corrección) y B (Calidad de los tests)

- **Worktree:** `/home/claude/truckbi-security/.claude/worktrees/agent-a3ad01e080c12c083`
- **Rama:** `adv/3-ab`, creada desde `feat/sprint-02-journal-inbox-replay` en `dd4aaed`. No hice push.
- **Commits:** `ea1a787`, `455f124`, `3997892` (HEAD).
- **Tests rojos:** `/home/claude/truckbi-security/.claude/worktrees/agent-a3ad01e080c12c083/tests/adversarial/test_adv_0003_ab.py` (13 fallan; 1 pasa a propósito porque solo prueba una precondición).
- **Diff revisado:** `3c0d437...HEAD`. Es igual a `origin/main...HEAD` y al `main` actualizado que avisó el coordinador. Tiene 64 archivos.
- No modifiqué código de producción.

## Comandos ejecutados y resultados reales

| Comando | Resultado |
|---|---|
| `uv sync` | ok |
| `uv run pytest -q -x -p no:cacheprovider` (1.ª corrida, suite completa) | **1 failed, 177 passed**: `tests/load/test_journal_load.py::test_p2_burst[8]`, "la cola chica nunca se llenó" (`rejected_full: 0`). |
| `uv run pytest -q -p no:cacheprovider` (2.ª corrida, suite completa) | 2207 passed en 198,77 s. |
| `uv run pytest "tests/load/test_journal_load.py::test_p2_burst[8]" -s` ×6 (con mutmut corriendo a la vez) | 6/6 passed (`rejected_full` entre 126 y 311). |
| `uv run python tools/mutation.py run 'guardian_adapters.sqlite_store.*' 'guardian_edge.ingest.*' 'guardian_edge.runner.*' 'guardian_domain.retention.*' 'guardian_adapters.simulated.*' 'guardian_edge.cli.*'` | exit 0, 1989 mutantes. |
| `uv run python tools/check_mutation.py --only <los 6 archivos>` | rc=0. `guardian_edge` 97,97 % (676/690), `guardian_adapters` 90,03 % (533/592), `guardian_domain` 100,00 % **(0/0)**. |
| `uv run pytest tests/adversarial/test_adv_0003_ab.py` | **13 failed, 1 passed**. |
| `uv run pytest tests/adversarial/test_adv_0002_*.py` | 44 passed (sin regresión). |
| Scripts de prueba en el scratchpad: ENOSPC real sobre un tmpfs de 256 KiB, índice corrupto en caliente, enlace duro con escritor vivo y tras kill -9 | Resultados citados en cada hallazgo. |

---

### ADV-0003-01: un `on_persisted` que lanza una excepción mata el escritor en silencio
- Severidad: Alta
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/ingest.py:119-135` (`_write_loop`) y `:88-93` (`offer`).
- Reproducción: `test_adv_0003_01_callback_exception_kills_writer_silently`. El callback lanza `RuntimeError` y el hilo muere. Después, `pipeline.error is None` y `offer(panic)` devuelve `True`, pero nunca llega el ACK. Falla en `assert pipeline.error is not None`.
- Impacto: el `try/except` solo envuelve `receive_many`/`process_inbox`. Una excepción en un callback mata el hilo sin dejar nada en `_error`, y `offer` solo mira `_thread is None or _error`, no `is_alive()`. Desde ese momento:
  - todas las ofertas (un `panic.pressed` incluido) devuelven `True` hasta que la cola se llena y nunca se persisten;
  - los demás eventos del lote ya confirmado se quedan sin callback;
  - cuando la cola se llena, los rechazos se cuentan como `rejected_full`, que es un motivo equivocado.

  Esto contradice SPRINT-02-PLAN §4.4 ("nunca descarta en silencio") y el docstring de `error`. Un callback de ACK que falla (por ejemplo, un enlace hacia la fuente caído) es un caso realista.

  El mismo patrón lo consagra un test del autor: en `test_stop_does_not_hang_when_writer_died_with_full_queue` (`tests/unit/edge/test_ingest.py`), el evento 1 se acepta (`offer` → `True`), el escritor muere y `stop()` lo abandona sin avisar. Eso contradice "`stop()` drena lo que ya se aceptó en la cola" (PLAN §4.4).
- Corrección propuesta:
  - aislar cada callback (capturar, contar y seguir);
  - poner `_error` en un `finally` del hilo;
  - que `offer` compruebe `is_alive()`;
  - devolver o avisar los ítems no drenados al detenerse.

### ADV-0003-02: una sola fila dañada del inbox bloquea para siempre la ingesta, incluido el pánico
- Severidad: Alta
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/sqlite_store.py:595-604` (`_move_inbox`) y `ingest.py:125-130`.
- Reproducción:
  - `test_adv_0003_02_one_corrupt_inbox_row_blocks_every_later_event`: se cambia un byte de la fila 1 del inbox, como en la falla de medio que contempla ADR-0014 §5, y se ofrece un `panic.pressed`. Su commit entra al inbox, pero `process_inbox` lanza `JournalCorrupted`, el pipeline queda con `error` y nunca hay ACK. La siguiente `offer` devuelve `False`.
  - `test_adv_0003_02b_store_process_inbox_is_stuck_forever`: después de reabrir, `process_inbox` sigue fallando siempre y el pánico no llega nunca al journal.
- Impacto: `process_inbox` mueve en orden de llegada dentro de una sola transacción y aborta todo con la primera fila mala. No hay cuarentena, ni estado `DEGRADED`, ni manera de avanzar. Una corrupción local de una fila ajena detiene el paso al journal de todo evento posterior, P0 incluidos, también tras reiniciar. Desde el Sprint 3 el reducer lee el journal: el pánico estaría durable en el inbox, pero no tendría efecto.
- Corrección propuesta: mover la fila corrupta a cuarentena (por ejemplo, a `anomalies`, con un tipo nuevo), seguir con las demás y reportar la salud. Hace falta un test L4 de esto.

### ADV-0003-03: `_translate` compara códigos extendidos de SQLite con códigos primarios
- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `sqlite_store.py:298-309`.
- Reproducción:
  - `test_adv_0003_03_sqlite_errorcode_is_extended` (pasa): demuestra que `sqlite_errorcode` es el código extendido (2067 = `SQLITE_CONSTRAINT_UNIQUE`).
  - `test_adv_0003_03_extended_codes_are_translated[779|523|517|261]` (rojos): `SQLITE_CORRUPT_INDEX`, `SQLITE_CORRUPT_SEQUENCE`, `SQLITE_BUSY_SNAPSHOT` y `SQLITE_BUSY_RECOVERY` se traducen como el `StoreError` genérico.
  - Caso real que observé: abrir un alias por enlace duro da `522 SQLITE_IOERR_SHORT_READ`, que se traduce como `StoreError: error de SQLite: OperationalError`.
- Impacto: corrupciones y bloqueos reales salen como un error genérico, no como `JournalCorrupted` o `StoreLocked`. Quien decida por tipo (recuperación, salud, la CLI) se equivoca, y se rompe el contrato de errores de PLAN §4.2.
- Corrección propuesta: comparar `code & 0xFF` y mapear las familias IOERR que correspondan.

### ADV-0003-04: dos `out_of_order` seguidos no siguen la semántica del plan
- Severidad: Baja
- Enfoque: A/B
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/runner.py:367-387`; `tests/unit/edge/test_runner.py:229-232`, que consagra `[2, 0, 1]`.
- Reproducción: `test_adv_0003_04_consecutive_out_of_order_follows_the_plan`. Con la falla en los eventos 0 y 1 se entrega `[2, 0, 1]`.
- Impacto: PLAN §4.5 dice "el evento se entrega justo después del siguiente". Para el evento 0 eso exige que llegue justo después del 1, pero llega antes. La semántica real ("se retienen hasta el próximo evento sin falla y salen en el orden original") no está documentada, y ni ESCENARIOS.md ni el schema la definen.
- Corrección propuesta: documentar la semántica, o cambiarla y ajustar el test del autor.

### ADV-0003-05: carrera entre `offer` y `stop` que descarta un evento aceptado
- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO (con intercalado forzado)
- Ubicación: `ingest.py:74-100`.
- Reproducción: `test_adv_0003_05_offer_racing_stop_is_silently_dropped`. Se ejecuta `stop()` completo entre el chequeo de `_thread` y el `put_nowait`. `offer` devuelve `True` y el evento no queda ni en el inbox ni en el journal, ni tiene ACK.
- Impacto: un evento queda aceptado detrás del `_STOP`, nadie lo procesa y no se avisa a la fuente. Es un descarte silencioso. La ventana en producción es estrecha, pero existe con fuentes concurrentes.
- Corrección propuesta: un candado o bandera de cierre compartida por `offer` y `stop`, y un drenaje final que rechace explícitamente lo que quede.

### ADV-0003-06: una base con migraciones no consecutivas se acepta
- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `sqlite_store.py:561-571` (`_migrate`).
- Reproducción: `test_adv_0003_06_migration_gap_is_rejected`. Una base que tiene aplicada la 2 pero no la 1 abre sin error y aplica la 1 *después* de la 2 (`DID NOT RAISE MigrationError`).
- Impacto: el orden de las migraciones no se garantiza (PLAN §4.2 dice "desde 1, consecutivas"). Una base parcial o manipulada queda en un esquema no probado.
- Corrección propuesta: exigir que lo aplicado sea un prefijo `1..k`.

### ADV-0003-07: el modelo de amenazas (T29) exagera lo que protege el digest sha256 por fila
- Severidad: Media
- Enfoque: A (contradicción entre documento y comportamiento)
- Veredicto: CONFIRMADO
- Ubicación: `docs/seguridad/MODELO_AMENAZAS.md` T29; ADR-0014 §5; `sqlite_store.py:611-619`.
- Reproducción: `test_adv_0003_07_unkeyed_digest_does_not_detect_deliberate_edit`. Se edita `tenant_id` de la fila con secuencia 1, se recalcula su sha256 y se borra la fila con secuencia 2. Al reabrir, `integrity_check` da ok y el replay devuelve `tenant_id='sim-tenanu'` y las secuencias `[0, 1]`, sin error.
- Las dos frases que chocan:
  - T29: "Manipulación del journal en disco (fila editada…) para borrar o colar un evento", con mitigación "Digest sha256 por fila verificado en `process_inbox` y replay".
  - El digest no tiene clave, así que solo detecta la corrupción accidental. El borrado no se detecta de ningún modo (no hay cadena ni se verifican huecos de secuencia).
- Impacto: el modelo de amenazas da por mitigada una manipulación deliberada (incluido el cambio de tenant) que no lo está.
- Corrección propuesta: corregir T29 y R19 para decir "corrupción accidental". Para la manipulación, usar un MAC o una cadena de hashes con clave en el elemento seguro (Sprint 7 o Fase 2) y detectar huecos de secuencia en el replay.

### ADV-0003-08: el escritor único y el WAL dependen del nombre, no del archivo; un alias pierde un ACK
- Severidad: Media
- Enfoque: A (persistencia)
- Veredicto: CONFIRMADO
- Ubicación: `sqlite_store.py:283-325` (`<base>.writer`); ADR-0014 §2.
- Reproducción:
  - `test_adv_0003_08a…`: con el escritor vivo, abrir un enlace duro da `StoreError` genérico (`SQLITE_IOERR_SHORT_READ`), no `StoreLocked`. Contradice ADR-0014 §2: "Un segundo escritor recibe `StoreLocked`".
  - `test_adv_0003_08b…`: `crash_child` confirma 40 eventos y muere con kill -9, con el WAL sin checkpoint (1,37 MB). El alias abre sin error y ve `next_sequence=0` con journal e inbox vacíos. Acepta un evento (`ACCEPTED`). Al reabrir por el nombre original ese evento ya no está, aunque tuvo ACK, y `integrity_check` sigue en `ok`.
- Impacto: un evento con ACK se pierde en silencio, y una fuente que retoma desde `next_sequence=0` reutilizaría secuencias. Hace falta un enlace duro en un directorio 0700 (un error de operación o un atacante local), por eso no lo califico como Crítica.
- Corrección propuesta:
  - rechazar una base con `st_nlink > 1` (y sus archivos laterales);
  - o tomar el candado por inodo y comprobar el `-wal` del nombre canónico.

### ADV-0003-09: G19 P2 con `capacity=8` depende de la velocidad de la máquina (test inestable)
- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO (falló 1 de 8 corridas)
- Ubicación: `tests/load/test_journal_load.py:74-75`; `tools/perf/journal_load.py` `run_p2`.
- Reproducción: falló en la 1.ª corrida completa con `{"rejected_full": 0, "capacity": 8, "p95_s": 0.0134, …}` y `AssertionError: la cola chica nunca se llenó`. En las otras 7 corridas pasó.
- Impacto:
  - la fuente ofrece a ritmo fijo (400/s) y el escritor por lotes de 64 suele alcanzarla, así que la cola se llena o no según la carga de la máquina. En una máquina de referencia rápida (U-11) podría fallar siempre;
  - con `capacity=1000` nunca hay rechazos (la línea base dice 0), así que la condición "cola acotada sin desborde silencioso" de P2 solo la ejercita la variante inestable;
  - la "recuperación" cuenta como recuperado cualquier p95 de 10 eventos por debajo de 4 s, aunque durante la ráfaga el p95 ya estaba por debajo (118 ms en la línea base): en la práctica no puede fallar;
  - el RSS de P1 en la línea base es +4,83 % contra un umbral del 5 %.
- Corrección propuesta: llenar la cola de forma determinista (escritor frenado con un `Event`, como en los tests unitarios) para probar "sin desborde silencioso". Medir P2 sin pausas, ofreciendo tan rápido como sea posible.

### ADV-0003-10: G08 da 100 % a un paquete con 0 mutantes
- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `tools/check_mutation.py` (`Score.percent`, `total == 0` → 100).
- Reproducción: `check_mutation.py --only …retention.py…` imprime `guardian_domain: 100.00 % (0/0, umbral 90 %)` y rc=0.
- Impacto: `retention.py` es una tabla a nivel de módulo, que mutmut 3 no muta. G08 pasa sin haber medido nada en `domain`. La tabla sí la cubren los tests de especificación, pero la compuerta informa una cifra que no midió.
- Corrección propuesta: informar `0/0` como "no aplica" (no como 100 %), o fallar cuando un archivo de `--only` no tiene mutantes y no está declarado como exento.

---

## Lo que intenté y no encontró problema

- **Disco lleno real (ENOSPC en un tmpfs de 256 KiB), no solo `max_page_count`.** SQLite devuelve 13 `SQLITE_FULL`, que se traduce bien a `StorageFull`. Hubo 4 ACK; al reabrir quedaron journal 1 e inbox 3: sin pérdida, y la base reabre aunque el disco siga lleno. El test del repo solo cubre fallas al insertar, no en el COMMIT, pero el comportamiento real con ENOSPC fue correcto.
- **Crash antes y después del commit en el runner.** Revisé el rollback al cerrar con la transacción abierta, la re-entrega (`DUPLICATE` con el evento en el inbox) y `resume_source` con `next_sequence`. Combiné `out_of_order` retenido con un crash del evento siguiente: no aparecen huecos ni conflictos.
- **Deduplicación dentro de un lote, `limit=0`/`None`, y validación de `bool`/negativos** en `process_inbox`, `first_sequence` y `capacity`.
- **Orden del replay:** el `ORDER BY` BINARY coincide con el orden de Python en UTF-8.
- **`_checks`:** el autor prueba `lost`, `duplicated`, el desorden, la integridad y los conflictos con datos falsos. No son tautologías.
- **Índice corrupto en caliente** (con `writable_schema`): el puntero a otro índice da 11 `SQLITE_CORRUPT`, que se traduce a `JournalCorrupted`.
- **Hardlink con escritor vivo:** SQLite impide la segunda escritura; la falla es solo el tipo de error (ADV-08a).
- **Sobrevivientes de mutmut (59 en adapters, 14 en edge).** Los revisé uno a uno:
  - casi todos son mensajes de error o equivalentes: `touch` sin modo seguido de `chmod`, `continue`/`break` inalcanzable, `strict=` de `zip` con longitudes iguales, `-1`/`-2` en `LIMIT`;
  - `_restrict_side_files` invertido es equivalente en la práctica, porque SQLite crea `-wal`/`-shm` con el modo de la base;
  - quedan sin matar `_migrate(conn, None)` (el `boot_id` de `schema_migrations` no se verifica en ningún test), `timeout=0` (no se prueba que `StoreLocked` sea inmediato) y `SimulatedPortInputs.emit` con `source=None` (el `source` de los eventos de puerto no se verifica). Los tres son Baja; no los abrí como hallazgos.
- **Workflow de CI:** el pathspec `'packages/*/src/*.py'` de git sí cruza `/`, y la selección de globs en `check_mutation --globs` es correcta.

## Lo que no pude revisar y por qué

- **El harness kill -9 bajo `IngestPipeline` y el runner.** `test_kill9` solo ejercita `receive_many` directo. Tampoco medí cuántos kills caen dentro de una transacción. No me alcanzó el tiempo para instrumentarlo.
- **Seguridad de rutas** (TOCTOU, ancestros symlink, modo de los padres intermedios con `parents=True`), **la ampliación de INV-01 y el audit hook.** Son del enfoque C/E y quedan para el otro adversario.
- **semgrep y pip-audit:** semgrep.dev y api.osv.dev están bloqueados en este entorno.
- **P1 de 600 s y 1000 kills (`long-runs.yml`):** no los corrí por tiempo.
- **PR B** (presupuesto, sub-reservas, T25): está fuera del alcance de este PR por el plan.
