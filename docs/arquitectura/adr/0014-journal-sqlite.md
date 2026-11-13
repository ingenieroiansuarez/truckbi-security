# ADR-0014: Diseño del journal local en SQLite (inbox, journal, anomalías y replay)

- Estado: Propuesto (PR #3, Sprint 2; lo acepta ian al fusionar)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0003](../../revisiones/PR-0003.md)

## Contexto

ADR-0003 fija SQLite WAL, `synchronous=FULL`, un solo escritor y ACK después del commit; ADR-0011 fija la identidad y el orden de los eventos; ADR-0012 fija prioridades de retención. El Sprint 2 materializa todo eso en código y necesita decidir cómo se garantiza el escritor único, qué pasa con los eventos que llegan repetidos o en conflicto, cómo se detecta la corrupción silenciosa y cómo se prueban los cortes a mitad de una escritura.

## Decisión

1. **Esquema y migraciones.** Tablas `devices`, `inbox`, `journal`, `boots` (migración 1), `anomalies` (migración 2) y la cadena del journal, `journal_head`, `quarantine` y `anomaly_overflow` (migración 3). Las migraciones aplicadas tienen que ser consecutivas desde 1. Cada migración tiene versión, nombre y SQL con hash sha256; al abrir se compara el hash de las migraciones ya aplicadas y una diferencia es `MigrationError` (nunca se reescribe una migración aplicada).
2. **Escritor único.** El store toma un candado `locking_mode=EXCLUSIVE` sobre un archivo SQLite hermano `<base>.writer`. El sistema operativo lo libera si el proceso muere (kill -9), así no quedan candados huérfanos. Un segundo escritor recibe `StoreLocked`. El candado va por nombre, así que una base con un enlace duro (otro nombre, otro candado, sin su WAL) se abre solo por el nombre que tiene el WAL con datos; si ninguno lo tiene, es `UnsafePath`. **Residual (R21):** quien, dentro del directorio 0700, cree un enlace duro y además copie el WAL puede abrir un segundo escritor. Cerrarlo de verdad exige un candado por inodo (`fcntl.flock`), que amplía la lista de INV-01: lo decide ian. Los lectores (replay) abren la base en modo solo lectura.
3. **Confirmación.** `receive`/`receive_many` escriben en una sola transacción y devuelven el `Receipt` después del commit. `IngestPipeline` (cola acotada, un hilo escritor) llama al callback de la fuente solo después de ese commit; si la cola está llena, `offer` devuelve `False` y la fuente conserva el evento (nunca se descarta en silencio). Un callback que lanza no detiene al escritor (se cuenta en `callback_errors`). `rejected_full` cuenta solo la cola llena; `rejected_stopped`, las ofertas a un pipeline detenido o caído. `stop()` cierra la entrada y persiste lo que quedó en cola.
4. **Duplicados y conflictos.** El inbox deduplica por `event_id`: el mismo evento repetido es `DUPLICATE` y no se vuelve a escribir. Una secuencia ya usada con otro `event_id` (`sequence_reused`) o un `event_id` repetido con otro contenido (`event_id_reused`) es `CONFLICT`: el evento completo se guarda en `anomalies` y nunca entra al journal. No se pierde ni se sobrescribe nada; el runner cuenta los conflictos en `JournalChecks`. Esto precisa ADR-0011 ("un `event_id` ya visto se descarta sin efecto"): solo se descarta si el contenido es el mismo. Las anomalías de eventos que no son P0 se guardan completas hasta 64 por `(kind, device_id)`; las siguientes solo se cuentan en `anomaly_overflow` (el presupuesto de ADR-0012 las integra en el PR B). Las de eventos P0 se guardan siempre completas. El tope de `event_id_reused` es por `kind` (el `device_id` lo elige quien envía); el de `sequence_reused`, por dispositivo. Una inundación de P0 en conflicto crece hasta el presupuesto del PR B (T31).
5. **Digests por fila.** Cada fila de inbox y journal guarda el sha256 del evento serializado. `process_inbox` y `replay` lo verifican antes de revalidar el evento con el contrato (`parse_event`). Un byte cambiado que `PRAGMA integrity_check` no ve se detecta igual y es `JournalCorrupted`. Una fila del inbox que no pasa esa verificación va a `quarantine` con sus bytes y el resto sigue al journal: una fila dañada no bloquea lo que viene detrás. Cada fila del journal guarda además un eslabón `chain = sha256(anterior:digest)` en orden de llegada, y `journal_head` guarda la cuenta y el último eslabón; el replay verifica la cadena entera antes de entregar un solo evento, así que un borrado o una fila colada son `JournalCorrupted`. También verifica, por dispositivo, que la secuencia más alta que guarda (journal, inbox o cuarentena) sea `next_sequence − 1`: borrar la cola y ajustar la cabeza tampoco pasa. La cadena no tiene clave: protege contra daño y manipulación ingenua, no contra quien reescriba la cadena entera (MAC con clave del dispositivo en el Sprint 7).
6. **Replay.** Ordenado por `(device_id, device_epoch, sequence)` (época 0 en Fase 1), por bloques, cada fila revalidada.
7. **Rutas y permisos.** Directorio 0700 (los que faltan se crean así uno por uno; uno existente con permisos para grupo u otros es `UnsafePath`), archivos 0600; se rechazan rutas con `..`, con cualquier componente symlink, dentro de `/proc`, `/sys` o `/dev`, y archivos laterales (`-wal`, `-shm`, `.writer`) que no son archivos regulares o tienen enlaces duros. Un archivo existente que no tiene la cabecera de SQLite es `JournalCorrupted` antes de tocar sus permisos o crear nada al lado; un `OSError` al preparar la ruta es `UnsafePath`. Los códigos de error de SQLite se clasifican por su byte bajo (los extendidos, como `SQLITE_CORRUPT_INDEX`, caen en su familia). Un autorizador de SQLite niega `ATTACH`/`DETACH`; `trusted_schema=OFF`. `secure_delete=ON`: lo borrado (filas del inbox ya pasadas al journal) se sobrescribe con ceros en todo build de SQLite; el valor por defecto cambia entre builds (en el CI venía apagado y quedaba una copia en páginas libres).
8. **Punto de inyección de fallas.** El store acepta un `fault_hook` opcional que se llama en `before_commit` y `after_commit`. Solo lo usan el runner de escenarios (S12) y los tests; en producción es `None`.
9. **INV-01 (a).** `sqlite3` solo se importa en `guardian_adapters.sqlite_store` y `tempfile` solo en `guardian_edge.runner`; la lista positiva de módulos y la auditoría en tiempo de ejecución restringen escrituras de archivos al directorio de la corrida (`guardian-run-*`).

## Alternativas consideradas

- **Candado con `fcntl`/`flock`:** obliga a importar un módulo de bajo nivel más amplio en la lista positiva de INV-01; el candado de SQLite da la misma garantía con lo ya permitido.
- **Rechazar los conflictos sin guardarlos:** pierde evidencia de un sensor defectuoso o manipulado.
- **Confiar solo en `integrity_check`:** no detecta un byte cambiado dentro de un blob válido (se comprobó con un test de falla).

## Consecuencias

- `synchronous=FULL` cuesta latencia; en el runner alojado P1 da p95 bajo el umbral (ver `perf/baselines/`, no vinculante hasta U-11).
- Un WAL truncado por falla del medio puede perder transacciones ya confirmadas: es falla del medio, no del software, y se valida en banco (F2-03).
- Presupuesto de disco, sub-reservas y compactación de latidos (ADR-0012) quedan para el PR B del Sprint 2.

## Cómo se verifica

Tests L1 del store, ingest y runner; L2 `tests/integration/test_journal_integration.py`; G11 `tests/faults` (100 kill -9 por PR, 1 000 en `long-runs.yml`; WAL truncado, página corrupta, byte cambiado, disco lleno); escenarios S11 y S12; L6 `tests/security/test_journal_abuse.py`; G19 `tests/load/test_journal_load.py`.
