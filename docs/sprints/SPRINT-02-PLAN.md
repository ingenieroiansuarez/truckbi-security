# Plan del Sprint 2: journal SQLite, inbox y replay

- Estado: en ejecución.
- Zona crítica: journal, inbox y migraciones SQLite; escenarios; INV-01 (a) y los gates (METODOLOGIA §3.2). Dos adversarios independientes y tests de especificación previos.
- Fuente del alcance: [ROADMAP.md, Sprint 2](../roadmap/ROADMAP.md#sprint-2-journal-sqlite-inbox-y-replay-zona-crítica).

## 1. Alcance y división en dos PR

El sprint se entrega en dos PR para respetar "una rama, un objetivo" (METODOLOGIA §4.1):

**PR A (este plan, rama `feat/sprint-02-journal-inbox-replay`):**

1. `EventStore` sobre SQLite WAL con un solo escritor, `synchronous=FULL`, migraciones versionadas, `PRAGMA integrity_check` al abrir y permisos de archivo restringidos (ADR-0003).
2. Inbox durable con deduplicación por `event_id` y detección de anomalías de integridad (misma secuencia con otro `event_id`, mismo `event_id` con otro contenido) (ADR-0011).
3. Secuencia de dispositivo persistida en la misma transacción que el evento (ADR-0011).
4. Replay ordenado por `(device_id, device_epoch, sequence)`.
5. Tabla de prioridades de ADR-0012 en el dominio y test de que cada tipo de evento tiene prioridad.
6. Runner: los escenarios pasan por inbox y journal reales; fallas `duplicate`, `out_of_order`, `crash_before_commit` y `crash_after_commit` inyectadas; `clock_jump` sigue pendiente (Sprint 8).
7. Escenarios S11 y S12 con sus expectativas del Sprint 2 (nivel journal).
8. Harness L4: kill -9 en puntos aleatorios (100 iteraciones en CI), disco lleno, WAL truncado y base corrupta.
9. Carga P1 y P2 contra el pipeline adaptador → inbox → journal (humo en PR; P1 completo de 10 min por `workflow_dispatch` en GitHub, decisión de ian del 2026-11-13 sobre corridas largas).
10. Mutación G08 activada (mutmut) sobre los archivos cambiados.
11. Tests de abuso de persistencia: rutas, symlinks, tamaños, inyección SQL vía payload, permisos.

**PR B (después de fusionar A):** presupuesto de disco, sub-reservas P0, compactación de latidos, agregación sin pérdida de `identity.failed` y `tamper.detected` con su contrato de resumen (schema 1.1, ADR-0008) y los tests de inundación por motivo (ADR-0012, T25).

Fuera del sprint: reducer, proyecciones y outbox (Sprints 3 y 4).

## 2. Riesgos

- INV-01 (a) usa una lista positiva de módulos: el journal necesita `sqlite3` y la CLI un directorio temporal. Se amplía la lista con `sqlite3`, `tempfile`, `threading` y `queue`, y se limita con import-linter quién puede importar `sqlite3` (solo `guardian_adapters.sqlite_store`). El *audit hook* pasa a exigir que toda base SQLite abierta esté dentro del directorio de datos del run y que nunca se carguen extensiones. Es una ampliación de un gate: la revisa el adversario C.
- Un `ATTACH` escrito en SQL podría abrir otro archivo (por ejemplo un nodo `/dev`): el store instala un *authorizer* que lo niega y no carga extensiones.
- `synchronous=FULL` cuesta un `fsync` por commit; P2 (400 eventos/s) puede pedir commits por lote. El ACK sigue siendo posterior al commit.
- Tamaño: el PR A supera las 400 líneas de producción porque el journal y su harness de fallas son inseparables para la salida del sprint. Se pide la excepción en el PR.
- Las mediciones de carga no son vinculantes hasta que exista la máquina de referencia (U-11).

## 3. Incógnitas

Ninguna bloquea. U-11 (máquina de referencia) sigue abierta: P1 y P2 se miden en el CI con los umbrales ×2 de QUALITY_GATES §0 y se marcan `binding: false`.

## 4. API pública (contrato para el especificador)

Los tests de especificación (`tests/spec/`) se escriben contra esta API y la documentación del repo, sin mirar la implementación.

### 4.1 `guardian_domain.retention`

- `class Priority(StrEnum)`: `P0`, `P1`, `P2` (valores `"P0"`, `"P1"`, `"P2"`).
- `EVENT_PRIORITY: Mapping[str, Priority]`: exactamente un valor por cada `event_type` del enum del schema v1, igual a la tabla de ADR-0012.
- `priority_of(event_type: str) -> Priority`: tipo desconocido es `KeyError`.

### 4.2 `guardian_adapters.sqlite_store`

Errores (todos heredan de `StoreError(Exception)`):

- `UnsafePath`: la ruta de la base es un symlink, existe y no es un archivo regular, o su directorio no es un directorio.
- `StoreLocked`: ya hay otro escritor abierto sobre la misma base (en este u otro proceso).
- `JournalCorrupted`: `PRAGMA integrity_check` no devuelve `ok`, o una fila guardada no cumple el contrato al leerla.
- `StorageFull`: SQLite no pudo escribir por falta de espacio. Nada de esa llamada quedó confirmado.
- `MigrationError`: la base tiene una versión de migración mayor que la del código, o una migración aplicada no coincide con la del código (checksum).

Migraciones:

- `class Migration` (inmutable): `version: int` (desde 1, consecutivas), `name: str`, `sql: str`.
- `MIGRATIONS: tuple[Migration, ...]`, `LATEST_VERSION: int`.

`class Receipt` (inmutable): `event_id: UUID`, `status: ReceiptStatus`.
`class ReceiptStatus(StrEnum)`: `ACCEPTED = "accepted"`, `DUPLICATE = "duplicate"`, `CONFLICT = "conflict"`.

`class Anomaly` (inmutable): `kind: str` (`"sequence_reused"` o `"event_id_reused"`), `event_id: UUID`, `device_id: str`, `sequence: int`, `raw: bytes` (JSON canónico del evento recibido, que no se pierde).

`class SqliteEventStore`:

- `SqliteEventStore.open(path: Path, *, boot_id: UUID, fault_hook: Callable[[str], None] | None = None) -> SqliteEventStore`. Crea el directorio padre con modo `0o700` si no existe y la base con modo `0o600` (también `-wal` y `-shm`). Activa WAL y `synchronous=FULL`, aplica las migraciones pendientes en orden, corre `PRAGMA integrity_check` y registra el arranque (`boot_id`). Lanza `UnsafePath`, `StoreLocked`, `JournalCorrupted` o `MigrationError`.
- Es un context manager; `close()` libera el escritor. Abrir de nuevo tras `close()` funciona.
- `receive(event: GuardianEvent) -> Receipt`: en **una** transacción, con commit antes de devolver:
  - `event_id` nuevo y `(device_id, sequence)` libre: lo guarda en el inbox y avanza la secuencia persistida del dispositivo; `ACCEPTED`.
  - `event_id` ya visto (en inbox o journal) con el mismo JSON canónico: no cambia nada; `DUPLICATE`.
  - `event_id` ya visto con otro contenido, o `(device_id, sequence)` ya ocupado por otro `event_id`: no entra al inbox ni al journal; se guarda como `Anomaly` con su JSON; `CONFLICT`.
- `receive_many(events: Sequence[GuardianEvent]) -> list[Receipt]`: lo mismo para un lote en una sola transacción (todo o nada). Duplicados dentro del mismo lote cuentan como `DUPLICATE` desde el segundo.
- `process_inbox(limit: int | None = None) -> int`: mueve eventos del inbox al journal en orden de llegada, en una transacción por llamada; devuelve cuántos movió. Un evento nunca queda en ambos ni en ninguno.
- `inbox_pending() -> int`, `journal_count() -> int`.
- `replay(device_id: str | None = None) -> Iterator[GuardianEvent]`: eventos del journal (no del inbox) ordenados por `(device_id, device_epoch, sequence)`; en Fase 1 la época es 0. Cada fila se vuelve a validar con `parse_event`; si falla, `JournalCorrupted`.
- `next_sequence(device_id: str) -> int`: 0 si el dispositivo no tiene eventos; si no, la mayor secuencia recibida más 1 (también si llegaron desordenados). Sobrevive a cerrar y abrir.
- `anomalies() -> list[Anomaly]`, en orden de detección.
- `boots() -> list[UUID]`: `boot_id` de cada apertura, en orden.
- `schema_version() -> int`.
- `fault_hook`: costura de simulación. Si no es `None`, el store lo llama con `"before_commit"` justo antes del commit de cada transacción de `receive`/`receive_many` y con `"after_commit"` justo después. Si el hook lanza una excepción, la transacción en curso no se confirma (antes) o ya está confirmada (después), la excepción se propaga y el store queda inutilizable (como un proceso muerto): hay que abrir uno nuevo.
- Abuso: los valores del evento nunca se interpolan en SQL; un `ATTACH` o la carga de extensiones están negados.

### 4.3 `guardian_adapters.simulated` (cambio)

- `SimulatedSensorSource(identity, clock, ids, boot_id=None, first_sequence: int = 0)`: la secuencia empieza en `first_sequence` (entero ≥ 0, no `bool`; si no, `ValueError`).

### 4.4 `guardian_edge.ingest`

- `IngestPipeline(store: SqliteEventStore, *, capacity: int, batch_size: int)`: cola acotada entre el adaptador y el store, con un hilo escritor único.
  - `start()`, `stop()` (drena lo que ya se aceptó en la cola antes de terminar).
  - `offer(event, on_persisted: Callable[[Receipt], None] | None = None) -> bool`: `False` si la cola está llena (nunca descarta en silencio: el evento no se aceptó y la fuente lo conserva); `True` si quedó en cola. `on_persisted` se llama después del commit.
  - `rejected_full: int` (cuántas ofertas rechazó por cola llena), `persisted: int`.

### 4.5 `guardian_edge.runner` (cambio)

- `run_scenario(scenario, replays=3, start=EPOCH, data_dir: Path | None = None) -> RunReport`. Si `data_dir` es `None` usa un directorio temporal propio por replay. Cada replay usa una base nueva.
- Los eventos pasan por `SqliteEventStore.receive` y `process_inbox`. Fallas:
  - `duplicate`: el evento se entrega dos veces seguidas (el segundo es la misma entrega, mismo `event_id`).
  - `out_of_order`: el evento se entrega justo después del siguiente; si es el último, `ContractViolation` en `$.events[i].fault`.
  - `crash_before_commit`: el store "muere" antes del commit de ese evento; se abre otro store (nuevo `boot_id`) y la fuente, que no recibió ACK, lo vuelve a entregar.
  - `crash_after_commit`: el store muere después del commit y antes del ACK; se abre otro store y la fuente lo vuelve a entregar (queda `DUPLICATE`).
  - Tras un crash, la fuente sigue con un `boot_id` nuevo y con la secuencia `store.next_sequence(device_id)`.
  - `clock_jump`: no se inyecta; se informa como pendiente (Sprint 8).
- `RunReport` agrega: `journal: tuple[GuardianEvent, ...]` (replay del journal del primer recorrido), `journal_hashes: tuple[str, ...]`, `faults_applied: tuple[str, ...]` y `journal_checks: JournalChecks` con `lost: int` (eventos con ACK que no están en el journal), `duplicated: int` (eventos repetidos en el journal), `in_sequence_order: bool`, `integrity_ok: bool`. `deterministic` exige además hashes de journal iguales.
- CLI: `guardian scenario run` sale con 1 si `lost`, `duplicated`, `in_sequence_order` o `integrity_ok` fallan.
