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

## 5. PR B: presupuesto de disco y retención (rama `feat/sprint-02-retention-budget`)

Fuente: [ADR-0012](../arquitectura/adr/0012-presupuesto-disco-y-retencion.md), T25 de [MODELO_AMENAZAS](../seguridad/MODELO_AMENAZAS.md), [ADR-0008](../arquitectura/adr/0008-versionado-eventos.md) y ADR-0014 §10 (marca de agua).

### 5.1 Alcance

1. Clases de retención y política de presupuesto en el dominio (puras, con límites duros).
2. Presupuesto en el store, con dos sub-reservas P0 anidadas. `identity.failed`, `tamper.detected`, P1, P2 y las anomalías solo usan el espacio general.
3. Agregación sin pérdida de `identity.failed` y `tamper.detected` en la entrada. Contador en la misma transacción y un evento de resumen (schema 1.1) al cerrar la ventana o al arrancar.
4. Compactación de latidos (P2) en resúmenes por ventana, con registro. La cadena de hash y la marca de agua siguen valiendo.
5. Tests de disco lleno, de inundación por cada motivo y cada `kind`, y L4 de kill -9 a mitad de una ventana desbordada.

Fuera del PR:

- Clips: no hay clips hasta el Sprint 6, así que "deja de grabar clips" queda para ese sprint.
- Lectura de `budget()` por el reducer: Sprint 3.
- Anuncio de la versión 1.1 a la nube (ADR-0008): Sprint 4.
- Dimensionar el porcentaje del SSD: no hay hardware (U-11), y el presupuesto se configura en bytes.

### 5.2 Riesgos

- **~~Una fila compactada sigue en el journal como lápida.~~** Reemplazado en §5.5: la lápida no liberaba disco (ADV-0005-09), así que la fila del latido se borra y queda un tramo en `journal_gaps`. La marca de agua cuenta los latidos de los tramos. El residual (sin clave, un tramo forjado borra cualquier fila, ADV-0005-51) queda para el MAC del Sprint 7 (R22, R23) y lo decide ian.
- **La clave de agregación es `(event_type, motivo)` para todos los dispositivos.** Si fuera por dispositivo, un `device_id` inventado abriría ventanas sin límite. El resumen lleva la identidad del primer evento agregado. Que haya varios dispositivos solo pasa si la fuente está comprometida, y eso lo acota la autenticación del canal (Sprint 7).
- **Re-entregas de eventos agregados.** Los últimos 4096 recibos agregados se guardan para deduplicar. Una re-entrega más vieja que eso recibe `CONFLICT` y se cuenta en el desborde de anomalías. Nunca infla el conteo ni se pierde en silencio.
- **El presupuesto es lógico:** bytes de JSON canónico de lo guardado. La relación entre bytes lógicos y bytes en disco se mide en el test de carga y se documenta. El disco lleno real sigue siendo `StorageFull`.
- **La ventana usa el reloj del store, no `occurred_at`.** Así quien emite no puede abrir ventanas eligiendo timestamps. Un salto del reloj hacia atrás cierra la ventana y abre otra (`clock_jump` es del Sprint 8).
- **Tamaño:** se esperan más de 400 líneas de producción. Si pasa, se pide la excepción en el PR, como en el PR A.

### 5.3 Incógnitas

Ninguna bloquea. El tamaño del SSD y la tasa real dependen de U-11 y del BOM.

### 5.4 API pública (contrato para el especificador)

#### `guardian_domain.retention` (adiciones)

- `class RetentionClass(StrEnum)`:
  - `CRITICAL = "critical"`: `panic.pressed`, `incident.created`, `incident.updated`, `incident.action`.
  - `PROTECTED = "protected"`: el resto de los P0, salvo los dos de abajo.
  - `FLOOD = "flood"`: `identity.failed`, `tamper.detected`.
  - `CONTEXT = "context"`: todos los P1.
  - `TELEMETRY = "telemetry"`: todos los P2.
- `RETENTION_CLASS: Mapping[str, RetentionClass]` tiene exactamente un valor por cada `event_type` del schema. `retention_class_of(event_type)` da `KeyError` si el tipo es desconocido.
- `FLOOD_REASON_FIELD: Mapping[str, str] = {"identity.failed": "reason", "tamper.detected": "kind"}`.
- `FLOOD_LIMIT_BOUNDS = (1, 1000)` y `WINDOW_BOUNDS_S = (60, 86400)` son los límites duros.
- `@dataclass(frozen=True) class RetentionPolicy`:
  - Campos:
    - `total_bytes: int | None = None`: `None` significa sin presupuesto.
    - `p0_reserve_bytes: int = 0`.
    - `critical_reserve_bytes: int = 0`.
    - `flood_individual_limit: int = 20`: es N.
    - `flood_window_s: int = 600`.
    - `heartbeat_window_s: int = 3600`.
  - Validación:
    - `TypeError` si un campo no es `int` (un `bool` no vale).
    - `ValueError` si `total_bytes` no es `None` ni ≥ 1, o si no se cumple `0 ≤ critical_reserve_bytes ≤ p0_reserve_bytes ≤ total_bytes`. Con `total_bytes=None`, las dos reservas tienen que ser 0.
    - `ValueError` si N o una ventana caen fuera de su límite duro.
  - `limit(cls: RetentionClass) -> int | None` devuelve `None` sin presupuesto. Si no:
    - `CRITICAL`: `total_bytes`.
    - `PROTECTED`: `total_bytes - critical_reserve_bytes`.
    - El resto: `total_bytes - p0_reserve_bytes`, que es el espacio general.

#### Contrato del resumen (schema 1.1, ADR-0008)

- `payload_identity_failed` y `payload_tamper` admiten el campo opcional `aggregate`. Es un objeto cerrado y sus cinco campos son obligatorios:
  - `count`: entero de 1 a 1 000 000 000.
  - `first_occurred_at`: `utc`.
  - `last_occurred_at`: `utc`.
  - `window_started_at`: `utc`.
  - `window_s`: entero de 60 a 86 400.
- Un evento con `payload.aggregate` y `schema_version` igual a `"1.0"` no es válido. Un evento 1.0 sin `aggregate` sigue siendo válido.
- El store garantiza `first_occurred_at ≤ last_occurred_at`, aunque el schema no pueda expresarlo.
- Ejemplos nuevos:
  - Uno válido por cada tipo con `aggregate`.
  - Un inválido con `aggregate` en 1.0.
  - Un inválido con `count: 0`, cada uno con su `.expect`.

#### `guardian_adapters.sqlite_store` (cambios)

- **Apertura:** `SqliteEventStore.open(path, *, boot_id, fault_hook=None, policy: RetentionPolicy | None = None, clock: Clock | None = None)`.
  - `policy=None` equivale a `RetentionPolicy()`.
  - `clock=None` usa la hora UTC del sistema. El runner pasa su reloj virtual.
- **`ReceiptStatus` agrega dos estados:**
  - `AGGREGATED = "aggregated"`: confirmado. Es un ACK, contado en su ventana y no guardado uno a uno.
  - `REFUSED = "refused"`: no confirmado por falta de espacio en la clase del evento. No cambia nada salvo el contador `refused`, y la fuente lo conserva y lo reintenta.
- **Agregación**, para `identity.failed` y `tamper.detected`:
  - La clave es `(event_type, payload[FLOOD_REASON_FIELD[event_type]])`.
  - La ventana de una clave empieza a la hora del reloj del store en que llega su primer evento. Un evento pertenece a la ventana abierta si `ahora < inicio + flood_window_s` y `ahora ≥ inicio`.
  - En cada evento de esos tipos, después de la deduplicación y los conflictos:
    - Si la ventana guardó menos de N uno a uno y el evento cabe en el espacio general, va `ACCEPTED` y se guarda.
    - Si no, va `AGGREGATED`: el contador de la ventana sube en la misma transacción y `next_sequence` avanza igual.
  - Deduplicación de agregados, sobre los últimos `AGGREGATED_RECEIPTS = 4096`:
    - Mismo `event_id` con el mismo JSON: `DUPLICATE`.
    - Mismo `event_id` con otro contenido: `CONFLICT` (`event_id_reused`).
    - `(device_id, sequence)` de un agregado: `CONFLICT` (`sequence_reused`).
    - Una secuencia agregada más vieja que esos recibos: `CONFLICT`, contada en `anomaly_overflow()`.
  - Las anomalías de estos dos tipos tienen el mismo tope (`ANOMALY_FULL_LIMIT`) que las de eventos no P0.
- **Cierre de ventana:**
  - Cada transacción de `receive`, `receive_many` y `process_inbox` cierra las ventanas vencidas según `clock.now()`. `open()` cierra todas las abiertas.
  - Una ventana con al menos un agregado deja **un** evento de resumen en el inbox, que llega al journal con `process_inbox`. El resumen es el primer evento agregado de la ventana con estos cambios:
    - `event_id` nuevo y determinista.
    - `schema_version` `"1.1"`.
    - `payload.aggregate` con `count` igual al número exacto de recibos `AGGREGATED` de la ventana. `first_occurred_at` y `last_occurred_at` son el mínimo y el máximo de `occurred_at` de los agregados, y van además `window_started_at` y `window_s`.
  - El resumen conserva `device_id`, `sequence` (la del primer agregado), `boot_id`, `source` y el resto del sobre.
  - El resumen entra con el límite `PROTECTED`. Si no cabe, la ventana sigue abierta y sigue contando: no se pierde nada, y `budget().degraded` es `True`.
- **Presupuesto:**
  - Lo usado son los bytes de JSON canónico de lo guardado: inbox, journal sin compactar, cuarentena y anomalías.
  - Un evento de clase `c` y tamaño `s` entra si `usado + s ≤ policy.limit(c)`. Si no entra, primero se compactan los latidos y se vuelve a comprobar.
  - Si sigue sin entrar:
    - `FLOOD` va `AGGREGATED`.
    - Una anomalía se cuenta en `anomaly_overflow()`, con el límite del espacio general.
    - Cualquier otro evento va `REFUSED`.
- **Compactación:**
  - `compact_heartbeats() -> int` compacta todos los `device.heartbeat` del journal, no los del inbox, y devuelve cuántos.
  - Cada latido entra en un `HeartbeatSummary` con estos campos:
    - `device_id`.
    - `window_start`: `occurred_at` truncado a `heartbeat_window_s` desde la época Unix.
    - `count`, `first_sequence` y `last_sequence`.
    - `first_occurred_at` y `last_occurred_at`.
    - `states`: un `Mapping[str, tuple[str, ...]]` con los valores distintos y ordenados de `security_state`, `connectivity_state`, `power_state` y `health_state`.
  - Un latido compactado sale de `replay()` y de `journal_count()`. `next_sequence`, la cadena y la marca de agua no cambian.
  - Cada llamada que compacta algo deja un registro: `compactions() -> list[Compaction(boot_id: UUID, heartbeats: int, freed_bytes: int)]`.
  - `heartbeat_summaries()` los devuelve ordenados por `(device_id, window_start)`.
- **Lectura:**
  - `budget() -> BudgetState` con estos campos:
    - `policy`.
    - `used_bytes`.
    - `by_class: Mapping[str, int]`, con los valores de `RetentionClass` más `"anomalies"` (y `"compaction"`, §5.5).
    - `refused`: total de `REFUSED`.
    - `aggregated`: total de `AGGREGATED`.
    - `degraded`: `True` si el espacio general está agotado (`used_bytes ≥ limit(CONTEXT)`) o si hay un resumen que no cupo.
  - `open_flood_windows() -> list[FloodWindow(event_type, reason, started_at: datetime, stored: int, aggregated: int)]`.
- **Integridad:** (reemplazado en §5.5: tramos en lugar de lápidas) un tramo que tapa una fila viva, o resúmenes cuyos conteos no suman los latidos de los tramos, hacen que `replay()` dé `JournalCorrupted`. El total de agregados entra en `received` de la marca de agua, así que un WAL viejo repuesto que pierde un `AGGREGATED` es una vuelta atrás.

#### `guardian_edge.runner` (cambio)

- Pasa su reloj virtual al store.
- `JournalChecks.lost` cuenta los ACK `ACCEPTED`. Un `AGGREGATED` se cuenta en el resumen, no en el journal uno a uno.

### 5.5 Cambios de contrato por la revisión adversarial del PR #5

Estos cambios reemplazan lo que §5.4 dice en contrario. Vienen de los hallazgos de `docs/revisiones/PR-0005/` y el especificador los usa para actualizar sus tests.

- **Resumen de inundación:**
  - Entra con el límite del espacio general (como lo que no es P0) y se cobra en el bucket `flood`, nunca en las sub-reservas (ADV-0005-01 y ADV-0005-52, T25). Si no cabe, la ventana se marca `blocked`, sigue contando y `budget().degraded` es `True`.
  - `event_id` determinista: `uuid5(NS, f"{primer boot_id del store}:{event_id del primer agregado}:{k}")` con el primer `k ≥ 0` que no esté ocupado en inbox, journal ni recibos de agregados. El bucle siempre termina; una colisión nunca hace fallar `receive`, `process_inbox` ni `open` (ADV-0005-02, 50 y 59).
  - En `tamper.detected`, `payload.aggregate` agrega dos campos obligatorios: `sensor_ids` (de 1 a 32 `sensor_id` distintos de los agregados, ordenados) y `other_sensor_events` (agregados de sensores fuera de esos 32). En `identity.failed` el objeto sigue con los cinco campos de §5.4 (ADV-0005-55 y ADV-0005-10).
- **Admisión de inundaciones:**
  - El primer `tamper.detected` de un `sensor_id` que la ventana no guardó uno a uno entra `ACCEPTED` aunque N ya se haya llenado, hasta 32 sensores guardados por ventana, si cabe en el espacio general (ADV-0005-55).
  - Con el espacio general lleno, una anomalía `event_id_reused` se cuenta en `anomaly_overflow` con alcance `"*"`, no por `device_id`: el `device_id` lo elige quien envía (revisión externa del PR #5, CX-01).
  - Un `payload.aggregate` que llega de una fuente es `CONFLICT`: no se guarda, se cuenta en `anomaly_overflow()` con `kind="forged_summary"` y alcance `"*"` (el `device_id` lo elige quien envía), y no avanza `next_sequence` (ADV-0005-57, 04 y 13).
  - Un agregado cobra en el bucket `flood` las filas que crea: 64 B por la fila de `devices` de un dispositivo nuevo y 64 B por cada rango de secuencias más allá del primero del dispositivo; un rango que une otros dos libera los suyos. Si eso no cabe en el espacio general, el evento es `REFUSED` (ADV-0005-53 y ADV-0005-07).
  - Hay como mucho 256 rangos de secuencias agregadas por dispositivo. Al pasarse, se descarta el rango más viejo (con su `low` más bajo) y se suma 1 a `budget().ranges_dropped` (campo nuevo de `BudgetState`, 0 por defecto); el rango descartado no libera bytes, porque el que se abre ocupa su lugar; el agregado sigue siendo `AGGREGATED`. Nunca se funden rangos: un hueco puede ser un evento que todavía no llegó, como un pánico atrasado o un `REFUSED` que se reintenta (ADV-0005-14). Tampoco se rechaza: un tope lleno apagaría la agregación del dispositivo para siempre (ADV-0005-15). El costo: una re-entrega muy tardía de un agregado de ese rango, ya sin recibo, se vuelve a contar; infla el conteo, nunca esconde un evento.
- **Ventanas y arranque:** al arrancar, una ventana vigente se cierra con su resumen y deja su cuota (inicio y guardados uno a uno): la ventana nueva de la misma clave la retoma, así reiniciar no regala otros N (ADV-0005-52).
- **`budget().degraded`:** `True` si el espacio general está agotado o si una ventana tiene un resumen que se intentó y no cupo. Una ventana vencida que todavía nadie cerró no degrada (ADV-0005-03).
  - También es `True` mientras el store esté **saturado** (V3-01, decisión de ian del 2026-11-14). Esto pasa cuando un `REFUSED` por espacio guardado seguiría sin caber hoy: `used_bytes + tamaño > limit(clase)`. Sin esto, las filas de compactación podían llenar el espacio general dejando un hueco menor que un latido: todos los latidos quedaban `REFUSED` y `degraded` seguía en `False`, porque `used_bytes` no llegaba al límite.
    - **Qué se guarda.** Un rechazo por límite: espacio general (`flood`, `context`, `telemetry`), `protected` y `critical`. Para cada límite se guarda el tamaño del rechazo más grande que todavía no se borró.
      - Para un evento, el tamaño es el de su JSON canónico.
      - Para un agregado cuyas filas no caben, el tamaño son esas filas (64 B cada una) y el límite es el del espacio general.
      - Un `REFUSED` nuevo reemplaza al guardado solo si es más grande. Así, un emisor externo no puede tapar el rechazo de un latido con un rechazo chico suyo (V7-01, verificador 7).
      - Cuenta aunque no haya habido nada que compactar.
    - **Cuándo se borra un rechazo guardado.** Cuando entra un evento de tamaño mayor o igual al guardado: un `ACCEPTED` de su JSON, o un `AGGREGATED` que cobra filas nuevas, por el tamaño de esas filas. Que entre prueba que hubo lugar para ese tamaño, después de la compactación que hace la admisión, y se borra el rechazo guardado de su límite. En un límite más alto se borra solo si la reserva entre los dos límites alcanza para el rechazo guardado (`limit(propio) + tamaño ≤ limit(alto)`, comparado directo con cada límite más alto y con el presupuesto vigente cuando entra el evento; S-25 y S-26). Mientras `degraded` está en `False`, lo usado no pasa del límite general, así que el rechazo cabe aunque después se llene (V9-01, verificadores 9 a 11). Un evento `protected` sí puede ocupar la reserva crítica, pero solo con `used ≥ límite general`, y entonces `degraded` ya es `True`. Los de límites más bajos no se borran nunca: un P0 que entra no prueba que el espacio general tenga lugar. Sin presupuesto (`total_bytes=None`) entrar no borra nada, porque no prueba lugar en el presupuesto al que se vuelva (V9-02).
      - En su propio límite el borrado no depende de cuánto lugar deja la entrada (S-23). Para latidos, la admisión siguiente compacta igual y deja entrar otro del mismo tamaño (V8-01). Si lo que entra no es un latido, puede ocupar el lugar que el rechazado necesitaba: por ejemplo, un `tamper.detected` externo de 499 B que borra el rechazo de un latido de 495 B. Entonces `degraded` queda en `False` hasta el próximo rechazo, que vuelve a marcar (V10-01, verificador 10). Es un residual pasajero: el emisor no lo puede sostener sin que haya lugar de verdad, y `refused` sigue subiendo. Queda para que ian lo acepte o lo rechace. El caso `flood_tamper` de `test_entry_erases_its_own_limit_by_size` lo fija como aceptado: si ian lo rechaza, el especificador lo cambia (V11-03). Hacia arriba se evalúa con el presupuesto vigente en ese momento, y lo borrado no vuelve aunque después se reabra con uno más chico; el próximo rechazo lo vuelve a guardar (S-22).
      - Sin esto, la marca no contaba lo que la compactación de la admisión libera: un latido del mismo tamaño entraba y `degraded` seguía en `True` (V8-01, verificador 8).
      - Un emisor externo no puede borrar un rechazo sin que haya lugar de verdad. Un agregado suyo cobra filas de 64 B, que no borran el rechazo de un latido. Un evento suyo `ACCEPTED`, como un `tamper.detected` de hasta 499 B (S-20, especificador ronda 9), solo entra si había lugar para su tamaño, y en ese momento también habría cabido un evento de ese tamaño o menor de su límite. Un rechazo de P0 solo lo borra si la reserva P0 alcanza para ese P0. Si después el espacio se llena, el próximo rechazo vuelve a guardarse. Alternar agregados que abren y funden rangos no libera espacio (V6-01, verificador 6).
      - Los resúmenes de inundación y las anomalías que se guardan no borran nada (S-19): no pasan por la admisión de `receive`.
    - **Cuándo se calcula.** En cada `budget()`, a partir del espacio. Un rechazo guardado deja de marcar sin que nada lo borre cuando el espacio le deja lugar: al subir el presupuesto o al compactar. Si el espacio vuelve a llenarse antes de que se borre, vuelve a marcar.
    - **P0.** Un rechazo de P0 se evalúa con el límite de su clase. Si la reserva P0 es más chica que el P0 rechazado, por ejemplo con la política de fábrica, que tiene reservas 0, ningún evento del general lo borra. `degraded` puede quedar en `True` de más, en ráfagas, aunque el reintento del P0 entraría gracias a la compactación. Es una falsa alarma en la dirección segura (V11-01, verificador 11). Queda para que ian lo acepte o pida otra regla. La alternativa recomendada es configurar la reserva crítica en al menos el P0 más grande.
    - **Persistencia.** Se guarda en la base y vale igual después de reabrir. Al reabrir con otro presupuesto se evalúa con el límite nuevo. Sin presupuesto (`total_bytes=None`) nunca está saturado.
    - **Alcance.** Solo cambia `degraded`. No cambia qué se guarda ni qué se rechaza.
    - **Costo.** Un `REFUSED` de un evento más grande que todo el espacio de su límite deja `degraded` en `True` mientras el presupuesto no alcance para ese evento, o hasta que entre uno de ese tamaño. Va en la dirección segura (aclarado tras S-14 del especificador, ronda 7).
- **Compactación** (decidido por ian el 2026-11-14: borrar filas con tramos hasta la firma del Sprint 7): la fila del latido se borra del journal. Por cada tramo de posiciones borradas queda una fila en `journal_gaps` con la cadena al final del tramo, y por dispositivo un rango de secuencias compactadas. La cadena del journal, `journal_head` y la marca de agua siguen valiendo; las dos tablas crecen con los tramos, no con los latidos (ADV-0005-09).
  - Las filas que deja la compactación cuentan en el presupuesto (revisión externa del PR #5, CX-02): 64 B por cada fila nueva de `heartbeat_summaries`, `journal_gaps`, `compacted_ranges` y `compactions`, en un bucket nuevo `"compaction"` de `budget().by_class` (0 por defecto). Un rango que se funde con otros devuelve sus 64 B. `Compaction.freed_bytes` sigue siendo la suma del JSON canónico de los latidos borrados; `used_bytes` baja `freed_bytes` y sube lo que cuestan las filas nuevas. Sin esto, un flujo de latidos sin fin con un presupuesto chico hacía crecer la base sin límite mientras `used_bytes` volvía a cero. La migración 5 cobra las filas de una base que ya compactó con la versión anterior, antes de que un rango fundido devuelva bytes que nunca se cobraron (CX-03, revisión externa del PR #6).
  - Otra entrega de un latido con una secuencia compactada es `DUPLICATE`, aunque el contenido cambie. Un evento de otro tipo con esa secuencia es `CONFLICT` (`sequence_reused`).
  - `replay()` da `JournalCorrupted` si un tramo tapa una fila que sigue en el journal, si la cadena no cierra con los tramos, o si los latidos de los tramos no suman lo mismo que `heartbeat_summaries()` y `compactions()`.
  - Límite (ADV-0005-51, aceptado como riesgo por ian el 2026-11-14 hasta el MAC del Sprint 7): la cadena no tiene clave y lo borrado no se puede recalcular, así que quien puede escribir la base puede borrar **cualquier** fila, meterla en un tramo copiando su eslabón y ajustar las cuentas, sin calcular hashes. Esa garantía llega con la firma del journal (MAC del Sprint 7, R23).
- **`guardian_edge.ingest`:** `persisted` no cuenta los `REFUSED`; el contador nuevo `refused` sí (ADV-0005-08).
- **`guardian_edge.runner`:**
  - Una re-entrega `DUPLICATE` de un evento agregado (`store.is_aggregated(event_id)`) sigue contando como agregada (ADV-0005-58).
  - `JournalChecks.lost` suma, además, `max(0, |AGGREGATED| - Σ payload.aggregate.count)` del journal (ADV-0005-54 y ADV-0005-05).
  - Al reabrir para el replay, el runner corre `process_inbox()` antes de leer: los resúmenes que el arranque deja en el inbox llegan al journal, como en el edge.
