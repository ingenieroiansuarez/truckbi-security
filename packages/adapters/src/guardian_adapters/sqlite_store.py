"""``EventStore`` sobre SQLite en modo WAL (ADR-0003, ADR-0011, ADR-0014).

Un evento está **confirmado** solo cuando su transacción hizo commit con
``synchronous=FULL``; ``receive`` devuelve el ``Receipt`` después del commit, así el ACK
a la fuente nunca precede a la durabilidad. El inbox deduplica por ``event_id``; una
secuencia repetida con otro ``event_id``, o un ``event_id`` repetido con otro contenido,
es una anomalía de integridad que se guarda con el evento completo (nunca se pierde,
nunca entra al journal). El replay sale ordenado por ``(device_id, device_epoch,
sequence)`` y cada fila se vuelve a validar contra el contrato.

Un solo escritor: el store toma un candado exclusivo de SQLite sobre un archivo hermano
``<base>.writer`` que el sistema operativo libera si el proceso muere. Este es el único
módulo del repo que importa ``sqlite3`` (import-linter, INV-01 a).
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Self
from uuid import UUID

from guardian_contracts import ContractViolation, GuardianEvent, parse_event, serialize_event
from guardian_domain.retention import priority_of

__all__ = [
    "LATEST_VERSION",
    "MIGRATIONS",
    "Anomaly",
    "JournalCorrupted",
    "Migration",
    "MigrationError",
    "Receipt",
    "ReceiptStatus",
    "SqliteEventStore",
    "StorageFull",
    "StoreError",
    "StoreLocked",
    "UnsafePath",
]

FaultHook = Callable[[str], None]

# Fase 1: la época del dispositivo es 0 hasta que llegue el aprovisionamiento (ADR-0011).
DEVICE_EPOCH = 0
_READ_CHUNK = 512
_DIR_MODE = 0o700
_FILE_MODE = 0o600
_SIDE_SUFFIXES = ("-wal", "-shm", ".writer", ".writer-journal")


# Sentencias SQL como constantes de módulo: así se leen juntas y el mutation testing (G08)
# no genera mutantes equivalentes (SQL no distingue mayúsculas). Su efecto lo verifican los
# tests de comportamiento del store.
_SQL_BEGIN_IMMEDIATE = "BEGIN IMMEDIATE"
_SQL_BEGIN_EXCLUSIVE = "BEGIN EXCLUSIVE"
_SQL_COMMIT = "COMMIT"
_SQL_ROLLBACK = "ROLLBACK"
_SQL_LOCKING_EXCLUSIVE = "PRAGMA locking_mode=EXCLUSIVE"
_SQL_CREATE_WRITER = "CREATE TABLE IF NOT EXISTS writer (id INTEGER PRIMARY KEY)"
_SQL_JOURNAL_WAL = "PRAGMA journal_mode=WAL"
_SQL_SYNCHRONOUS_FULL = "PRAGMA synchronous=FULL"
_SQL_TRUSTED_SCHEMA_OFF = "PRAGMA trusted_schema=OFF"
_SQL_SECURE_DELETE_ON = "PRAGMA secure_delete=ON"
_SQL_INTEGRITY_CHECK = "PRAGMA integrity_check"
_SQL_CREATE_MIGRATIONS = (
    "CREATE TABLE IF NOT EXISTS schema_migrations ("
    "version INTEGER PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL, "
    "boot_id TEXT NOT NULL) STRICT"
)
_SQL_APPLIED_MIGRATIONS = "SELECT version, sha256 FROM schema_migrations"
_SQL_RECORD_MIGRATION = (
    "INSERT INTO schema_migrations (version, name, sha256, boot_id) VALUES (?, ?, ?, ?)"
)
_SQL_INSERT_BOOT = "INSERT INTO boots (boot_id) VALUES (?)"
_SQL_SEEN_EVENT_ID = (
    "SELECT raw FROM inbox WHERE event_id = ? UNION ALL SELECT raw FROM journal WHERE event_id = ?"
)
_SQL_SEQUENCE_TAKEN = (
    "SELECT 1 FROM inbox WHERE device_id = ? AND device_epoch = ? AND sequence = ? "
    "UNION ALL SELECT 1 FROM journal "
    "WHERE device_id = ? AND device_epoch = ? AND sequence = ?"
)
_SQL_INSERT_INBOX = (
    "INSERT INTO inbox (event_id, device_id, device_epoch, sequence, raw, raw_sha256) "
    "VALUES (?, ?, ?, ?, ?, ?)"
)
_SQL_UPSERT_DEVICE = (
    "INSERT INTO devices (device_id, device_epoch, next_sequence) VALUES (?, ?, ?) "
    "ON CONFLICT (device_id, device_epoch) DO UPDATE SET "
    "next_sequence = max(next_sequence, excluded.next_sequence)"
)
_SQL_INSERT_ANOMALY = (
    "INSERT OR IGNORE INTO anomalies "
    "(kind, event_id, device_id, sequence, raw, raw_sha256, boot_id) "
    "VALUES (?, ?, ?, ?, ?, ?, ?)"
)
_SQL_COUNT_INBOX = "SELECT count(*) FROM inbox"
_SQL_COUNT_JOURNAL = "SELECT count(*) FROM journal"
_SQL_NEXT_SEQUENCE = (
    "SELECT coalesce(max(next_sequence), 0) FROM devices WHERE device_id = ? AND device_epoch = ?"
)
_SQL_SCHEMA_VERSION = "SELECT coalesce(max(version), 0) FROM schema_migrations"
_SQL_BOOTS = "SELECT boot_id FROM boots ORDER BY ordinal"
_SQL_ANOMALIES = "SELECT kind, event_id, device_id, sequence, raw FROM anomalies ORDER BY id"
_SQL_INBOX_BATCH = "SELECT arrival, raw, raw_sha256 FROM inbox ORDER BY arrival LIMIT ?"
_SQL_MOVE_TO_JOURNAL = (
    "INSERT INTO journal (event_id, device_id, device_epoch, sequence, event_type, "
    "priority, raw, raw_sha256) "
    "SELECT event_id, device_id, device_epoch, sequence, ?, ?, raw, raw_sha256 "
    "FROM inbox WHERE arrival = ?"
)
_SQL_DELETE_INBOX = "DELETE FROM inbox WHERE arrival = ?"
_SQL_REPLAY_ALL = (
    "SELECT event_id, device_id, sequence, raw, raw_sha256 FROM journal "
    "ORDER BY device_id, device_epoch, sequence"
)
_SQL_REPLAY_DEVICE = (
    "SELECT event_id, device_id, sequence, raw, raw_sha256 FROM journal "
    "WHERE device_id = ? ORDER BY device_id, device_epoch, sequence"
)


class StoreError(Exception):
    """Error del store. Ningún mensaje incluye valores de eventos (INV-07)."""


class UnsafePath(StoreError):  # noqa: N818 - nombre de la API publicada (SPRINT-02-PLAN §4.2)
    """La ruta de la base es un symlink, no es un archivo regular o su padre no es un
    directorio."""


class StoreLocked(StoreError):  # noqa: N818 - nombre de la API publicada (SPRINT-02-PLAN §4.2)
    """Ya hay otro escritor abierto sobre la misma base."""


class JournalCorrupted(StoreError):  # noqa: N818 - nombre de la API publicada (SPRINT-02-PLAN §4.2)
    """La base no pasa ``integrity_check`` o una fila no cumple el contrato."""


class StorageFull(StoreError):  # noqa: N818 - nombre de la API publicada (SPRINT-02-PLAN §4.2)
    """No hay espacio: nada de la llamada quedó confirmado."""


class MigrationError(StoreError):
    """La base es de una versión más nueva o una migración aplicada no coincide."""


@dataclass(frozen=True, slots=True)
class Migration:
    """Migración versionada. ``sql`` son sentencias separadas por ``;`` sin literales con
    ``;`` dentro (se aplican una a una dentro de una transacción)."""

    version: int
    name: str
    sql: str

    @property
    def sha256(self) -> str:
        """Huella de la migración: detecta una migración aplicada que cambió después."""
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        1,
        "inbox_journal_devices_boots",
        """
        CREATE TABLE devices (
            device_id TEXT NOT NULL,
            device_epoch INTEGER NOT NULL CHECK (device_epoch >= 0),
            next_sequence INTEGER NOT NULL CHECK (next_sequence >= 0),
            PRIMARY KEY (device_id, device_epoch)
        ) STRICT;
        CREATE TABLE inbox (
            arrival INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            device_id TEXT NOT NULL,
            device_epoch INTEGER NOT NULL,
            sequence INTEGER NOT NULL CHECK (sequence >= 0),
            raw BLOB NOT NULL,
            raw_sha256 TEXT NOT NULL,
            UNIQUE (device_id, device_epoch, sequence)
        ) STRICT;
        CREATE TABLE journal (
            position INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            device_id TEXT NOT NULL,
            device_epoch INTEGER NOT NULL,
            sequence INTEGER NOT NULL CHECK (sequence >= 0),
            event_type TEXT NOT NULL,
            priority TEXT NOT NULL CHECK (priority IN ('P0', 'P1', 'P2')),
            raw BLOB NOT NULL,
            raw_sha256 TEXT NOT NULL,
            UNIQUE (device_id, device_epoch, sequence)
        ) STRICT;
        CREATE TABLE boots (
            ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
            boot_id TEXT NOT NULL
        ) STRICT
        """,
    ),
    Migration(
        2,
        "integrity_anomalies",
        """
        CREATE TABLE anomalies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL CHECK (kind IN ('sequence_reused', 'event_id_reused')),
            event_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            raw BLOB NOT NULL,
            raw_sha256 TEXT NOT NULL,
            boot_id TEXT NOT NULL,
            UNIQUE (kind, event_id, raw_sha256)
        ) STRICT
        """,
    ),
)
LATEST_VERSION = MIGRATIONS[-1].version


class ReceiptStatus(StrEnum):
    """Resultado de recibir un evento."""

    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"
    CONFLICT = "conflict"


@dataclass(frozen=True, slots=True)
class Receipt:
    """ACK de un evento recibido; existe solo después del commit."""

    event_id: UUID
    status: ReceiptStatus


@dataclass(frozen=True, slots=True)
class Anomaly:
    """Anomalía de integridad (ADR-0011). ``raw`` conserva el evento recibido."""

    kind: str
    event_id: UUID
    device_id: str
    sequence: int
    raw: bytes


def _deny_attach(action: int, *_: object) -> int:
    # Un ``ATTACH`` abriría otro archivo cualquiera (por ejemplo un nodo ``/dev``).
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _connect(target: str, *, uri: bool = False) -> sqlite3.Connection:
    conn = sqlite3.connect(
        target, isolation_level=None, timeout=0, check_same_thread=False, uri=uri
    )
    conn.set_authorizer(_deny_attach)
    return conn


def _check_paths(path: Path) -> None:
    if path.name in ("", ".", ".."):
        raise UnsafePath("la ruta de la base no nombra un archivo")
    parent = path.parent
    if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
        raise UnsafePath("el directorio de la base no es un directorio real")
    for candidate in (path, *(path.with_name(path.name + s) for s in _SIDE_SUFFIXES)):
        if candidate.is_symlink():
            raise UnsafePath("la base o un archivo auxiliar es un symlink")
        if candidate.exists() and not candidate.is_file():
            raise UnsafePath("la base o un archivo auxiliar no es un archivo regular")


def _prepare(path: Path) -> None:
    _check_paths(path)
    path.parent.mkdir(mode=_DIR_MODE, parents=True, exist_ok=True)
    for candidate in (path, path.with_name(path.name + ".writer")):
        candidate.touch(mode=_FILE_MODE, exist_ok=True)
        candidate.chmod(_FILE_MODE)


def _restrict_side_files(path: Path) -> None:
    for suffix in _SIDE_SUFFIXES:
        side = path.with_name(path.name + suffix)
        if side.is_file() and not side.is_symlink():
            side.chmod(_FILE_MODE)


def _translate(exc: sqlite3.Error) -> StoreError:
    try:
        code = exc.sqlite_errorcode
    except AttributeError:  # error de la librería de Python, no del motor SQLite
        code = None
    if code == sqlite3.SQLITE_FULL:
        return StorageFull("sin espacio: la operación no quedó confirmada")
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return StoreLocked("la base está tomada por otro escritor")
    if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
        return JournalCorrupted("la base está corrupta")
    return StoreError(f"error de SQLite: {type(exc).__name__}")


def _take_writer_lock(path: Path) -> sqlite3.Connection:
    lock = _connect(str(path.with_name(path.name + ".writer")))
    try:
        lock.execute(_SQL_LOCKING_EXCLUSIVE)
        lock.execute(_SQL_BEGIN_EXCLUSIVE)
        lock.execute(_SQL_CREATE_WRITER)
        lock.execute(_SQL_COMMIT)  # en modo EXCLUSIVE el candado sigue tomado
    except sqlite3.Error as exc:
        lock.close()
        error = _translate(exc)
        raise (
            StoreLocked("ya hay otro escritor abierto") if isinstance(error, StoreLocked) else error
        ) from None
    return lock


class SqliteEventStore:
    """Journal e inbox durables con un solo escritor. Usar ``SqliteEventStore.open``."""

    __slots__ = ("_boot_id", "_conn", "_dead", "_fault_hook", "_lock", "_mutex", "_path")

    def __init__(
        self,
        path: Path,
        conn: sqlite3.Connection,
        lock: sqlite3.Connection,
        boot_id: UUID,
        fault_hook: FaultHook | None,
    ) -> None:
        self._path = path
        self._conn: sqlite3.Connection | None = conn
        self._lock: sqlite3.Connection | None = lock
        self._boot_id = boot_id
        self._fault_hook = fault_hook
        self._mutex = threading.Lock()
        self._dead = False

    # ---------- apertura ----------

    @classmethod
    def open(
        cls, path: Path, *, boot_id: UUID, fault_hook: FaultHook | None = None
    ) -> SqliteEventStore:
        """Abre (o crea) la base, aplica migraciones, verifica integridad y registra el
        arranque."""
        if not isinstance(boot_id, UUID):
            raise TypeError(f"boot_id debe ser UUID, no {type(boot_id).__name__}")
        path = Path(path)
        _prepare(path)
        lock = _take_writer_lock(path)
        try:
            conn = _open_main(path, boot_id)
        except BaseException:
            lock.close()
            raise
        return cls(path, conn, lock, boot_id, fault_hook)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Cierra la base y libera el escritor. Idempotente."""
        with self._mutex:
            self._release()

    def _release(self) -> None:
        for conn in (self._conn, self._lock):
            if conn is not None:
                conn.close()
        self._conn = None
        self._lock = None

    def _live(self) -> sqlite3.Connection:
        if self._conn is None:
            raise StoreError("el store está cerrado" if not self._dead else "el store murió")
        return self._conn

    # ---------- escritura ----------

    def receive(self, event: GuardianEvent) -> Receipt:
        """Recibe un evento en una transacción; devuelve el ACK después del commit."""
        return self.receive_many((event,))[0]

    def receive_many(self, events: Sequence[GuardianEvent]) -> list[Receipt]:
        """Recibe un lote en una sola transacción (todo o nada)."""
        prepared = [(e, serialize_event(e)) for e in events]
        with self._mutex:
            conn = self._live()
            return self._transaction(
                conn, lambda: [self._receive_one(conn, e, r) for e, r in prepared]
            )

    def process_inbox(self, limit: int | None = None) -> int:
        """Mueve eventos del inbox al journal en orden de llegada, en una transacción."""
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 0
        ):
            raise ValueError("limit debe ser un entero >= 0 o None")
        with self._mutex:
            conn = self._live()
            return self._transaction(conn, lambda: _move_inbox(conn, limit), hooked=False)

    def _transaction[T](
        self, conn: sqlite3.Connection, body: Callable[[], T], *, hooked: bool = True
    ) -> T:
        try:
            conn.execute(_SQL_BEGIN_IMMEDIATE)
            try:
                result = body()
                if hooked:
                    self._fire("before_commit")
                conn.execute(_SQL_COMMIT)
            except BaseException:
                if self._conn is not None and conn.in_transaction:
                    conn.execute(_SQL_ROLLBACK)
                raise
        except sqlite3.Error as exc:
            raise _translate(exc) from None
        if hooked:
            self._fire("after_commit")
        return result

    def _fire(self, point: str) -> None:
        if self._fault_hook is None:
            return
        try:
            self._fault_hook(point)
        except BaseException:
            # Como un proceso muerto: la transacción abierta se descarta al cerrar.
            self._dead = True
            self._release()
            raise

    def _receive_one(self, conn: sqlite3.Connection, event: GuardianEvent, raw: bytes) -> Receipt:
        event_id = str(event.event_id)
        seen = conn.execute(_SQL_SEEN_EVENT_ID, (event_id, event_id)).fetchone()
        if seen is not None:
            if bytes(seen[0]) == raw:
                return Receipt(event.event_id, ReceiptStatus.DUPLICATE)
            return self._anomaly(conn, "event_id_reused", event, raw)
        key = (event.device_id, DEVICE_EPOCH, event.sequence)
        taken = conn.execute(_SQL_SEQUENCE_TAKEN, key + key).fetchone()
        if taken is not None:
            return self._anomaly(conn, "sequence_reused", event, raw)
        conn.execute(_SQL_INSERT_INBOX, (event_id, *key, raw, _sha256(raw)))
        conn.execute(_SQL_UPSERT_DEVICE, (event.device_id, DEVICE_EPOCH, event.sequence + 1))
        return Receipt(event.event_id, ReceiptStatus.ACCEPTED)

    def _anomaly(
        self, conn: sqlite3.Connection, kind: str, event: GuardianEvent, raw: bytes
    ) -> Receipt:
        # Una re-entrega de la misma anomalía no la repite: la tabla no crece sin límite.
        conn.execute(
            _SQL_INSERT_ANOMALY,
            (
                kind,
                str(event.event_id),
                event.device_id,
                event.sequence,
                raw,
                _sha256(raw),
                str(self._boot_id),
            ),
        )
        return Receipt(event.event_id, ReceiptStatus.CONFLICT)

    # ---------- lectura ----------

    def inbox_pending(self) -> int:
        """Eventos confirmados que todavía no pasaron al journal."""
        return int(self._rows(_SQL_COUNT_INBOX)[0][0])

    def journal_count(self) -> int:
        """Eventos en el journal."""
        return int(self._rows(_SQL_COUNT_JOURNAL)[0][0])

    def next_sequence(self, device_id: str) -> int:
        """Mayor secuencia recibida del dispositivo más 1 (0 si no hay)."""
        rows = self._rows(_SQL_NEXT_SEQUENCE, (device_id, DEVICE_EPOCH))
        return int(rows[0][0])

    def schema_version(self) -> int:
        """Versión de la última migración aplicada."""
        return int(self._rows(_SQL_SCHEMA_VERSION)[0][0])

    def boots(self) -> list[UUID]:
        """``boot_id`` de cada apertura, en orden."""
        return [UUID(r[0]) for r in self._rows(_SQL_BOOTS)]

    def anomalies(self) -> list[Anomaly]:
        """Anomalías de integridad en orden de detección."""
        rows = self._rows(_SQL_ANOMALIES)
        return [Anomaly(r[0], UUID(r[1]), r[2], int(r[3]), bytes(r[4])) for r in rows]

    def replay(self, device_id: str | None = None) -> Iterator[GuardianEvent]:
        """Journal ordenado por ``(device_id, device_epoch, sequence)``, revalidado.

        Lee por una conexión de solo lectura propia (lectores concurrentes, ADR-0003)."""
        self._live()
        try:
            reader = _connect(self._path.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                yield from _read_journal(reader, device_id)
            finally:
                reader.close()
        except sqlite3.Error as exc:
            raise _translate(exc) from None

    def _rows(self, sql: str, params: tuple[object, ...] = ()) -> list[tuple[Any, ...]]:
        with self._mutex:
            conn = self._live()
            try:
                return conn.execute(sql, params).fetchall()
            except sqlite3.Error as exc:
                raise _translate(exc) from None


def _open_main(path: Path, boot_id: UUID) -> sqlite3.Connection:
    conn = _connect(str(path))
    try:
        _configure(conn)
        _restrict_side_files(path)
        _check_integrity(conn)
        _migrate(conn, boot_id)
        conn.execute(_SQL_INSERT_BOOT, (str(boot_id),))
    except BaseException as exc:
        conn.close()
        if isinstance(exc, sqlite3.Error):
            raise _translate(exc) from None
        raise
    return conn


def _configure(conn: sqlite3.Connection) -> None:
    mode = conn.execute(_SQL_JOURNAL_WAL).fetchone()[0]
    conn.execute(_SQL_SYNCHRONOUS_FULL)
    conn.execute(_SQL_TRUSTED_SCHEMA_OFF)
    # Lo borrado (filas del inbox ya pasadas al journal, y en el PR B lo que la retención
    # elimine) se sobrescribe con ceros: no queda en páginas libres, en ningún build de SQLite.
    conn.execute(_SQL_SECURE_DELETE_ON)
    if str(mode).lower() != "wal":
        raise StoreError("SQLite no aceptó el modo WAL")


def _check_integrity(conn: sqlite3.Connection) -> None:
    if conn.execute(_SQL_INTEGRITY_CHECK).fetchall() != [("ok",)]:
        raise JournalCorrupted("la base no pasa integrity_check")


def _migrate(conn: sqlite3.Connection, boot_id: UUID) -> None:
    conn.execute(_SQL_CREATE_MIGRATIONS)
    applied = {int(v): str(sha) for v, sha in conn.execute(_SQL_APPLIED_MIGRATIONS)}
    known = {m.version: m for m in MIGRATIONS}
    if any(v not in known for v in applied):
        raise MigrationError("la base tiene migraciones más nuevas que el código")
    if any(known[v].sha256 != sha for v, sha in applied.items()):
        raise MigrationError("una migración aplicada no coincide con la del código")
    for migration in MIGRATIONS:
        if migration.version not in applied:
            _apply(conn, migration, boot_id)


def _apply(conn: sqlite3.Connection, migration: Migration, boot_id: UUID) -> None:
    try:
        conn.execute(_SQL_BEGIN_IMMEDIATE)
        try:
            for statement in migration.sql.split(";"):
                conn.execute(statement)
            conn.execute(
                _SQL_RECORD_MIGRATION,
                (migration.version, migration.name, migration.sha256, str(boot_id)),
            )
            conn.execute(_SQL_COMMIT)
        except BaseException:
            conn.execute(_SQL_ROLLBACK)
            raise
    except sqlite3.Error as exc:
        error = _translate(exc)
        if type(error) is StoreError:
            raise MigrationError(f"falló la migración {migration.version}") from None
        raise error from None


def _move_inbox(conn: sqlite3.Connection, limit: int | None) -> int:
    rows = conn.execute(_SQL_INBOX_BATCH, (-1 if limit is None else limit,)).fetchall()
    for arrival, raw, digest in rows:
        event = _decode(bytes(raw), digest)
        conn.execute(
            _SQL_MOVE_TO_JOURNAL,
            (event.event_type, priority_of(event.event_type).value, arrival),
        )
        conn.execute(_SQL_DELETE_INBOX, (arrival,))
    return len(rows)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _decode(raw: bytes, digest: str) -> GuardianEvent:
    # La huella detecta un byte cambiado que deja JSON válido (integrity_check solo mira
    # la estructura de la base, no el contenido de las filas).
    if _sha256(raw) != digest:
        raise JournalCorrupted("una fila no coincide con su huella")
    try:
        return parse_event(raw)
    except ContractViolation:
        raise JournalCorrupted("una fila guardada no cumple el contrato") from None


def _read_journal(reader: sqlite3.Connection, device_id: str | None) -> Iterator[GuardianEvent]:
    if device_id is None:
        cursor = reader.execute(_SQL_REPLAY_ALL)
    else:
        cursor = reader.execute(_SQL_REPLAY_DEVICE, (device_id,))
    while rows := cursor.fetchmany(_READ_CHUNK):
        for event_id, row_device, sequence, raw, digest in rows:
            event = _decode(bytes(raw), digest)
            if (str(event.event_id), event.device_id, event.sequence) != (
                event_id,
                row_device,
                sequence,
            ):
                raise JournalCorrupted("una fila no coincide con su evento")
            yield event
