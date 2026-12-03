"""``EventStore`` sobre SQLite en modo WAL (ADR-0003, ADR-0011, ADR-0014).

Un evento está **confirmado** solo cuando su transacción hizo commit con
``synchronous=FULL``; ``receive`` devuelve el ``Receipt`` después del commit, así el ACK
a la fuente nunca precede a la durabilidad. El inbox deduplica por ``event_id``; una
secuencia repetida con otro ``event_id``, o un ``event_id`` repetido con otro contenido,
es una anomalía de integridad que se guarda con el evento completo (nunca se pierde,
nunca entra al journal). El replay sale ordenado por ``(device_id, device_epoch,
sequence)`` y cada fila se vuelve a validar contra el contrato.

Cada fila del journal lleva un eslabón de una cadena de hash en orden de llegada, y la
cabeza de la cadena se guarda aparte: un borrado o una fila colada rompen la cadena y el
replay falla con ``JournalCorrupted``. La cadena no tiene clave: detecta daño y
manipulación ingenua, no a quien reescriba la cadena entera (eso llega con las claves del
dispositivo, ADR-0014 §6). Una fila del inbox que no coincide con su huella o no cumple
el contrato va a ``quarantine`` con sus bytes, y las demás siguen al journal: una fila
dañada no bloquea lo que viene detrás.

Un solo escritor: el store toma un candado exclusivo de SQLite sobre un archivo hermano
``<base>.writer`` y un ``flock`` sobre el inodo de la base (cualquier nombre de la misma
base, incluido un enlace duro, choca con él; R21). El sistema operativo libera los dos si
el proceso muere. Este es el único módulo del repo que importa ``sqlite3`` y ``fcntl``
(import-linter, INV-01 a).

Un evento P0 que recibe ``CONFLICT`` no entra al journal (la fuente numera, ADR-0011),
pero no se pierde: ``p0_conflicts`` lo devuelve completo y revalidado para que el reducer
lo use como evidencia y marque ``DEGRADED`` (ADV-0003-58, decisión de ian).
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, BinaryIO, Self
from uuid import UUID

from guardian_adapters import _outbox, _retention
from guardian_adapters._outbox import OutboxItem, OutboxState
from guardian_adapters._retention import (
    AGGREGATED_RECEIPTS,
    ANOMALIES_BUCKET,
    DEVICE_EPOCH,
    BudgetState,
    Compaction,
    FloodWindow,
    HeartbeatSummary,
)
from guardian_contracts import (
    DERIVED_EVENT_TYPES,
    ContractViolation,
    GuardianEvent,
    parse_event,
    serialize_event,
)
from guardian_domain.clock import Clock
from guardian_domain.retention import (
    FLOOD_REASON_FIELD,
    Priority,
    RetentionClass,
    RetentionPolicy,
    priority_of,
    retention_class_of,
)

__all__ = [
    "AGGREGATED_RECEIPTS",
    "LATEST_VERSION",
    "MIGRATIONS",
    "Anomaly",
    "BudgetState",
    "Compaction",
    "ConflictMark",
    "FloodWindow",
    "HeartbeatSummary",
    "JournalCorrupted",
    "JournalEntry",
    "JournalRowsHeld",
    "Migration",
    "MigrationError",
    "OutboxItem",
    "OutboxState",
    "PriorityEvidence",
    "Quarantined",
    "Receipt",
    "ReceiptStatus",
    "SqliteEventStore",
    "StorageFull",
    "StoreError",
    "StoreLocked",
    "UnsafePath",
]

FaultHook = Callable[[str], None]

_READ_CHUNK = 512
_DIR_MODE = 0o700
_FILE_MODE = 0o600
_SIDE_SUFFIXES = ("-wal", "-shm", ".writer", ".writer-journal")
_SQLITE_HEADER = b"SQLite format 3\x00"
# Sistemas de archivos del kernel: un archivo ahí es S_ISREG pero no es un archivo de datos.
_PSEUDO_ROOTS = frozenset({"proc", "sys", "dev"})
_GENESIS = "0" * 64
# Anomalías de eventos que no son P0: después de este número de filas completas por
# ``(kind, device_id)`` solo se cuentan (una inundación no llena el disco por aquí). Las
# de eventos P0 se guardan siempre completas (ADR-0012: un P0 nunca se descarta en silencio).
ANOMALY_FULL_LIMIT = 64
_ANY_DEVICE = "*"
# La marca usa ``journal_head`` y ``quarantine`` (migración 3) y el total de agregados
# (migración 4).
_MARK_SINCE = 4
_ROLLED_BACK = "la base volvió a un estado anterior a su última apertura o cierre"


# Sentencias SQL como constantes de módulo: así se leen juntas y el mutation testing (G08)
# no genera mutantes equivalentes (SQL no distingue mayúsculas). Su efecto lo verifican los
# tests de comportamiento del store.
_SQL_BEGIN_IMMEDIATE = "BEGIN IMMEDIATE"
_SQL_BEGIN_EXCLUSIVE = "BEGIN EXCLUSIVE"
_SQL_COMMIT = "COMMIT"
_SQL_ROLLBACK = "ROLLBACK"
_SQL_LOCKING_EXCLUSIVE = "PRAGMA locking_mode=EXCLUSIVE"
_SQL_CREATE_WRITER = "CREATE TABLE IF NOT EXISTS writer (id INTEGER PRIMARY KEY)"
# Marca de agua de la última apertura o cierre limpio, fuera de la base y de su WAL
# (ADV-0004-01/02/04). STRICT: un valor de otro tipo no entra (verificador 2, M-01).
_SQL_CREATE_HIGH_WATER = (
    "CREATE TABLE IF NOT EXISTS high_water (id INTEGER PRIMARY KEY CHECK (id = 1), "
    "rows INTEGER NOT NULL, chain TEXT NOT NULL, received INTEGER NOT NULL, "
    "anomalies INTEGER NOT NULL, anomaly_chain TEXT NOT NULL) STRICT"
)
_SQL_HIGH_WATER = (
    "SELECT rows, chain, received, anomalies, anomaly_chain FROM high_water WHERE id = 1"
)
_SQL_SET_HIGH_WATER = (
    "INSERT OR REPLACE INTO high_water (id, rows, chain, received, anomalies, anomaly_chain) "
    "VALUES (1, ?, ?, ?, ?, ?)"
)
# LIMIT -1 en SQLite es "sin límite".
_SQL_ANOMALY_DIGESTS = "SELECT raw_sha256 FROM anomalies ORDER BY id LIMIT ?"
# Un ``AGGREGATED`` es un ACK: el total de agregados entra en lo recibido, así un WAL viejo
# que lo pierde es una vuelta atrás.
_SQL_RECEIVED = (
    "SELECT (SELECT count(*) FROM journal) + (SELECT count(*) FROM inbox) "
    "+ (SELECT count(*) FROM quarantine) "
    "+ (SELECT coalesce(max(value), 0) FROM totals WHERE name = 'aggregated') "
    "+ (SELECT coalesce(sum(heartbeats), 0) FROM journal_gaps)"
)
_SQL_ROWS_BEFORE = "SELECT count(*) FROM journal WHERE position < ?"
_SQL_CHAIN_AT = "SELECT chain FROM journal ORDER BY position LIMIT 1 OFFSET ?"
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
# Por huella, no por bytes: un latido compactado ya no tiene bytes pero sigue siendo él.
_SQL_SEEN_EVENT_ID = (
    "SELECT raw_sha256 FROM inbox WHERE event_id = :id "
    "UNION ALL SELECT raw_sha256 FROM journal WHERE event_id = :id"
)
# Con outbox (migración 7), también el ``event_id`` con que ya sale un P0 en conflicto cuando
# llega con otros bytes: chocaría en la nube y trabaría el outbox (V6-0013-02).
_SQL_SEEN_EVENT_ID_OR_MARK = (
    "SELECT raw_sha256 FROM inbox WHERE event_id = :id "
    "UNION ALL SELECT raw_sha256 FROM journal WHERE event_id = :id "
    "UNION ALL SELECT a.raw_sha256 FROM outbox_marks AS m "
    "JOIN anomalies AS a ON a.id = m.mark_id WHERE m.event_id = :id AND a.raw_sha256 != :digest"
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
_SQL_COUNT_ANOMALIES = "SELECT count(*) FROM anomalies WHERE kind = ? AND device_id = ?"
_SQL_COUNT_ANOMALIES_KIND = "SELECT count(*) FROM anomalies WHERE kind = ?"
_SQL_COUNT_OVERFLOW = (
    "INSERT INTO anomaly_overflow (kind, device_id, dropped) VALUES (?, ?, 1) "
    "ON CONFLICT (kind, device_id) DO UPDATE SET dropped = dropped + 1"
)
_SQL_OVERFLOW = "SELECT coalesce(sum(dropped), 0) FROM anomaly_overflow"
_SQL_LAST_POSITION = "SELECT coalesce(max(seq), 0) FROM sqlite_sequence WHERE name = 'journal'"
# ``after_arrival``: la última llegada todavía en el inbox al registrar la anomalía (o
# ``NULL``). Mientras esa fila no pase al journal la marca no tiene lugar (``reduce_after``
# es ``NULL``): un P0 en conflicto se reduce después de lo que llegó antes que él, aunque
# esté en el mismo lote (ADV-0011-01).
_SQL_INSERT_ANOMALY = (
    "INSERT OR IGNORE INTO anomalies "
    "(kind, event_id, device_id, sequence, raw, raw_sha256, boot_id, after_position, "
    "after_arrival, reduce_after) "
    "SELECT ?, ?, ?, ?, ?, ?, ?, last, pending, CASE WHEN pending IS NULL THEN last END "
    "FROM (SELECT (SELECT coalesce(max(seq), 0) FROM sqlite_sequence WHERE name = 'journal') "
    "AS last, (SELECT max(arrival) FROM inbox) AS pending)"
)
_SQL_PLACE_MARKS = (
    "UPDATE anomalies SET reduce_after = "
    "(SELECT coalesce(max(seq), 0) FROM sqlite_sequence WHERE name = 'journal') "
    "WHERE after_arrival = ? AND reduce_after IS NULL"
)
_SQL_COUNT_INBOX = "SELECT count(*) FROM inbox"
_SQL_COUNT_JOURNAL = "SELECT count(*) FROM journal"
_FORGED_SUMMARY = "forged_summary"
HEARTBEAT = "device.heartbeat"
_SQL_NEXT_SEQUENCE = (
    "SELECT coalesce(max(next_sequence), 0) FROM devices WHERE device_id = ? AND device_epoch = ?"
)
_SQL_SCHEMA_VERSION = "SELECT coalesce(max(version), 0) FROM schema_migrations"
_SQL_BOOTS = "SELECT boot_id FROM boots ORDER BY ordinal"
_SQL_ANOMALIES = "SELECT kind, event_id, device_id, sequence, raw FROM anomalies ORDER BY id"
_SQL_CONFLICT_MARKS = (
    "SELECT id, after_position, reduce_after, raw, raw_sha256 FROM anomalies "
    "WHERE id > ? ORDER BY id"
)
_SQL_ANOMALY_ID = "SELECT id FROM anomalies WHERE kind = ? AND event_id = ? AND raw_sha256 = ?"
_SQL_ALL_MARKS = "SELECT id, kind, event_id, raw, raw_sha256 FROM anomalies ORDER BY id"
_SQL_MARK_PLACES = "SELECT id, reduce_after FROM anomalies WHERE id <= ? ORDER BY id"
_SQL_EVENT_BY_ID = (
    "SELECT raw, raw_sha256 FROM journal WHERE event_id = ? "
    "UNION ALL SELECT raw, raw_sha256 FROM inbox WHERE event_id = ?"
)
_SQL_INBOX_OF_DEVICE = "SELECT raw, raw_sha256 FROM inbox WHERE device_id = ? ORDER BY arrival"
_SQL_PRESENT_IDS = (
    "SELECT event_id, 0 FROM journal WHERE event_id IN (SELECT value FROM json_each(:ids)) "
    "UNION SELECT event_id, 0 FROM inbox WHERE event_id IN (SELECT value FROM json_each(:ids))"
)
# Con outbox (migración 7), también el ``event_id`` con que sale una marca (marcado con 1):
# un derivado del edge que lo use chocaría con ella y no se escribiría nunca (V7-0013-01).
_SQL_PRESENT_IDS_OR_MARK = (
    "SELECT event_id, 0 FROM journal WHERE event_id IN (SELECT value FROM json_each(:ids)) "
    "UNION SELECT event_id, 0 FROM inbox WHERE event_id IN (SELECT value FROM json_each(:ids)) "
    "UNION SELECT event_id, 1 FROM outbox_marks "
    "WHERE event_id IN (SELECT value FROM json_each(:ids))"
)
_SQL_HAS_EVENT = (
    "SELECT 1 FROM journal WHERE event_id = ? UNION ALL SELECT 1 FROM inbox WHERE event_id = ?"
)
_SQL_JOURNAL_SINCE = (
    "SELECT position, event_id, device_id, sequence, raw, raw_sha256 FROM journal "
    "WHERE position > ? ORDER BY position LIMIT ?"
)
_SQL_INBOX_BATCH = "SELECT arrival, raw, raw_sha256 FROM inbox ORDER BY arrival LIMIT ?"
_SQL_MOVE_TO_JOURNAL = (
    "INSERT INTO journal (event_id, device_id, device_epoch, sequence, event_type, "
    "priority, raw, raw_sha256, chain) "
    "SELECT event_id, device_id, device_epoch, sequence, ?, ?, raw, raw_sha256, ? "
    "FROM inbox WHERE arrival = ?"
)
_SQL_MOVE_TO_QUARANTINE = (
    "INSERT INTO quarantine (arrival, event_id, device_id, device_epoch, sequence, raw, "
    "raw_sha256, reason, boot_id) SELECT arrival, event_id, device_id, device_epoch, "
    "sequence, raw, raw_sha256, ?, ? FROM inbox WHERE arrival = ?"
)
_SQL_QUARANTINE = "SELECT reason, raw FROM quarantine ORDER BY id"
_SQL_HEAD = "SELECT rows, chain FROM journal_head WHERE id = 1"
_SQL_SET_HEAD = (
    "INSERT INTO journal_head (id, rows, chain) VALUES (1, ?, ?) "
    "ON CONFLICT (id) DO UPDATE SET rows = excluded.rows, chain = excluded.chain"
)
_SQL_CHAIN = "SELECT position, raw_sha256, chain FROM journal ORDER BY position"
_SQL_SET_CHAIN = "UPDATE journal SET chain = ? WHERE position = ?"
# Por dispositivo: la secuencia más alta que el store aceptó y todavía guarda (journal,
# inbox o cuarentena) frente a ``next_sequence``.
_SQL_LAST_KEPT = (
    "SELECT d.device_id, d.next_sequence, (SELECT max(sequence) FROM ("
    "SELECT sequence FROM journal WHERE device_id = d.device_id "
    "AND device_epoch = d.device_epoch "
    "UNION ALL SELECT sequence FROM inbox WHERE device_id = d.device_id "
    "AND device_epoch = d.device_epoch "
    "UNION ALL SELECT sequence FROM quarantine WHERE device_id = d.device_id "
    "AND device_epoch = d.device_epoch "
    "UNION ALL SELECT high FROM aggregated_ranges WHERE device_id = d.device_id "
    "AND device_epoch = d.device_epoch "
    "UNION ALL SELECT high FROM compacted_ranges WHERE device_id = d.device_id "
    "AND device_epoch = d.device_epoch)) FROM devices AS d"
)
_SQL_ROW_AT = "SELECT raw, raw_sha256 FROM journal WHERE position = ?"
_SQL_DELETE_INBOX = "DELETE FROM inbox WHERE arrival = ?"
_SQL_REPLAY_ALL = (
    "SELECT event_id, device_id, sequence, raw, raw_sha256 FROM journal "
    "ORDER BY device_id, device_epoch, sequence"
)
_SQL_REPLAY_DEVICE = (
    "SELECT event_id, device_id, sequence, raw, raw_sha256 FROM journal "
    "WHERE device_id = ? ORDER BY device_id, device_epoch, sequence"
)
# Tramos de latidos compactados (ADR-0012): la cadena del journal salta cada tramo, y los
# resúmenes y las compactaciones tienen que contar exactamente los latidos borrados.
_SQL_GAPS = "SELECT first_position, last_position, heartbeats, chain FROM journal_gaps"
_SQL_GAP_HEARTBEATS = "SELECT coalesce(sum(heartbeats), 0) FROM journal_gaps"
_SQL_COMPACTED_HEARTBEATS = "SELECT coalesce(sum(heartbeats), 0) FROM compactions"
_SQL_ROWS_IN_GAPS = (
    "SELECT count(*) FROM journal AS j JOIN journal_gaps AS g "
    "ON j.position BETWEEN g.first_position AND g.last_position"
)
_SQL_IN_JOURNAL = (
    "SELECT 1 FROM journal WHERE event_id = (SELECT event_id FROM inbox WHERE arrival = ?) "
    "OR (device_id, device_epoch, sequence) = "
    "(SELECT device_id, device_epoch, sequence FROM inbox WHERE arrival = ?)"
)
_SQL_SUMMARIZED = "SELECT coalesce(sum(count), 0) FROM heartbeat_summaries"
_SQL_USAGE_BACKFILL = (
    "SELECT 'journal', event_type, length(raw) FROM journal "
    "UNION ALL SELECT 'inbox', raw, length(raw) FROM inbox "
    "UNION ALL SELECT 'other', NULL, length(raw) FROM quarantine "
    "UNION ALL SELECT 'other', NULL, length(raw) FROM anomalies"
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


class JournalRowsHeld(JournalCorrupted):
    """``outbox_batch`` encontró filas dañadas y ya las retuvo como ``journal_corrupted``: el
    resto sale en la llamada siguiente (ADV-0013-03). Un ``JournalCorrupted`` que no es este
    (una página dañada, por ejemplo) no retuvo nada (V3-0013-02)."""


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
    # Paso en Python dentro de la misma transacción (lo que SQL no puede calcular, como
    # un sha256). No entra en la huella: la huella es del SQL.
    after: Callable[[sqlite3.Connection], None] | None = None

    @property
    def sha256(self) -> str:
        """Huella de la migración: detecta una migración aplicada que cambió después."""
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def _backfill_chain(conn: sqlite3.Connection) -> None:
    # Una base anterior a la migración 3 ya tiene filas en el journal: se encadenan en su
    # orden de llegada, con la huella que ya tenían.
    chain, count = _GENESIS, 0
    for position, digest, _ in conn.execute(_SQL_CHAIN).fetchall():
        chain = _link(chain, str(digest))
        conn.execute(_SQL_SET_CHAIN, (chain, position))
        count += 1
    if count:
        conn.execute(_SQL_SET_HEAD, (count, chain))


def _backfill_marks(conn: sqlite3.Connection) -> None:
    # Una base anterior a la migración 7 puede tener P0 en conflicto: también salen a la nube
    # (ADV-0013-01/-54). Una anomalía ilegible no es un P0 que se sepa: no entra.
    for mark_id, kind, event_id, raw, digest in conn.execute(_SQL_ALL_MARKS).fetchall():
        try:
            event = _decode(bytes(raw), str(digest))
        except JournalCorrupted:
            continue
        # Solo los que salen con su propio ``event_id``: uno que necesitaría otro ya se redujo
        # citando el suyo, y cambiarlo abriría un segundo incidente (V6-0013-03). Esos quedan
        # solo en el edge, como antes de la migración.
        if (
            str(event.event_id) == str(event_id)
            and _syncs_as_mark(event)
            and _outbox.own_id_is_free(conn, event.event_id, str(kind))
        ):
            _outbox.enqueue_mark(conn, int(mark_id), event.event_id, str(kind))


def _backfill_usage(conn: sqlite3.Connection) -> None:
    # Una base anterior a la migración 4 ya ocupa espacio: se cuenta por clase. Lo que no
    # se puede clasificar (cuarentena, anomalías, una fila ilegible) va a ``anomalies``.
    for table, kind, size in conn.execute(_SQL_USAGE_BACKFILL).fetchall():
        bucket = ANOMALIES_BUCKET
        if table == "journal":
            bucket = retention_class_of(str(kind)).value
        elif table == "inbox":
            bucket = _bucket_of_raw(bytes(kind))
        _retention.add_usage(conn, bucket, int(size))


def _bucket_of_raw(raw: bytes) -> str:
    try:
        return retention_class_of(parse_event(raw).event_type).value
    except ContractViolation:
        return ANOMALIES_BUCKET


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
    Migration(
        3,
        "journal_chain_quarantine_overflow",
        """
        ALTER TABLE journal ADD COLUMN chain TEXT;
        CREATE TABLE journal_head (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            rows INTEGER NOT NULL CHECK (rows >= 0),
            chain TEXT NOT NULL
        ) STRICT;
        CREATE TABLE quarantine (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            arrival INTEGER NOT NULL,
            event_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            device_epoch INTEGER NOT NULL,
            sequence INTEGER NOT NULL,
            raw BLOB NOT NULL,
            raw_sha256 TEXT NOT NULL,
            reason TEXT NOT NULL,
            boot_id TEXT NOT NULL
        ) STRICT;
        CREATE TABLE anomaly_overflow (
            kind TEXT NOT NULL,
            device_id TEXT NOT NULL,
            dropped INTEGER NOT NULL CHECK (dropped >= 1),
            PRIMARY KEY (kind, device_id)
        ) STRICT;
        CREATE INDEX anomalies_by_device ON anomalies (kind, device_id)
        """,
        after=_backfill_chain,
    ),
    Migration(
        4,
        "retention_budget_flood_compaction",
        """
        CREATE INDEX journal_heartbeats ON journal (position)
            WHERE event_type = 'device.heartbeat';
        CREATE TABLE journal_gaps (
            first_position INTEGER PRIMARY KEY,
            last_position INTEGER NOT NULL,
            heartbeats INTEGER NOT NULL CHECK (heartbeats >= 1),
            chain TEXT NOT NULL,
            CHECK (last_position >= first_position)
        ) STRICT;
        CREATE TABLE compacted_ranges (
            device_id TEXT NOT NULL,
            device_epoch INTEGER NOT NULL,
            low INTEGER NOT NULL,
            high INTEGER NOT NULL CHECK (high >= low),
            PRIMARY KEY (device_id, device_epoch, low)
        ) STRICT;
        CREATE TABLE usage (
            bucket TEXT PRIMARY KEY,
            bytes INTEGER NOT NULL CHECK (bytes >= 0)
        ) STRICT;
        CREATE TABLE totals (
            name TEXT PRIMARY KEY,
            value INTEGER NOT NULL CHECK (value >= 0)
        ) STRICT;
        CREATE TABLE flood_windows (
            event_type TEXT NOT NULL,
            reason TEXT NOT NULL,
            started_us INTEGER NOT NULL,
            window_s INTEGER NOT NULL CHECK (window_s >= 1),
            stored INTEGER NOT NULL CHECK (stored >= 0),
            aggregated INTEGER NOT NULL CHECK (aggregated >= 0),
            first_raw BLOB,
            first_occurred_us INTEGER,
            last_occurred_us INTEGER,
            sensors TEXT NOT NULL DEFAULT '[]',
            other_sensor_events INTEGER NOT NULL DEFAULT 0 CHECK (other_sensor_events >= 0),
            blocked INTEGER NOT NULL DEFAULT 0 CHECK (blocked IN (0, 1)),
            stored_sensors TEXT NOT NULL DEFAULT '[]',
            PRIMARY KEY (event_type, reason)
        ) STRICT;
        CREATE TABLE flood_quota (
            event_type TEXT NOT NULL,
            reason TEXT NOT NULL,
            started_us INTEGER NOT NULL,
            window_s INTEGER NOT NULL CHECK (window_s >= 1),
            stored INTEGER NOT NULL CHECK (stored >= 0),
            stored_sensors TEXT NOT NULL DEFAULT '[]',
            PRIMARY KEY (event_type, reason)
        ) STRICT;
        CREATE TABLE aggregated_receipts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            device_id TEXT NOT NULL,
            device_epoch INTEGER NOT NULL,
            sequence INTEGER NOT NULL,
            raw_sha256 TEXT NOT NULL,
            UNIQUE (device_id, device_epoch, sequence)
        ) STRICT;
        CREATE TABLE aggregated_ranges (
            device_id TEXT NOT NULL,
            device_epoch INTEGER NOT NULL,
            low INTEGER NOT NULL,
            high INTEGER NOT NULL CHECK (high >= low),
            PRIMARY KEY (device_id, device_epoch, low)
        ) STRICT;
        CREATE INDEX aggregated_ranges_high ON aggregated_ranges (device_id, device_epoch, high);
        CREATE TABLE heartbeat_summaries (
            device_id TEXT NOT NULL,
            device_epoch INTEGER NOT NULL,
            window_start_us INTEGER NOT NULL,
            count INTEGER NOT NULL CHECK (count >= 1),
            first_sequence INTEGER NOT NULL,
            last_sequence INTEGER NOT NULL,
            first_occurred_us INTEGER NOT NULL,
            last_occurred_us INTEGER NOT NULL,
            states TEXT NOT NULL,
            PRIMARY KEY (device_id, device_epoch, window_start_us)
        ) STRICT;
        CREATE TABLE compactions (
            id INTEGER PRIMARY KEY CHECK (id >= 1),
            boot_id TEXT NOT NULL,
            heartbeats INTEGER NOT NULL CHECK (heartbeats >= 1),
            freed_bytes INTEGER NOT NULL CHECK (freed_bytes >= 0)
        ) STRICT
        """,
        after=_backfill_usage,
    ),
    Migration(
        5,
        "compaction_usage_backfill",
        # Una base que compactó antes de CX-02 tiene esas filas sin cobrar: se cobran a
        # ``ROW_COST`` (64 B) antes de que un rango fundido devuelva lo suyo (CX-03).
        """
        INSERT INTO usage (bucket, bytes)
        SELECT 'compaction', 64 * rows FROM (
            SELECT (SELECT count(*) FROM heartbeat_summaries)
                + (SELECT count(*) FROM journal_gaps)
                + (SELECT count(*) FROM compacted_ranges)
                + (SELECT count(*) FROM compactions) AS rows
        ) WHERE rows > 0
        """,
    ),
    Migration(
        6,
        "anomaly_after_position",
        # Cada anomalía guarda la última posición asignada del journal al registrarse (la de
        # ``sqlite_sequence``: no baja aunque una compactación borre la última fila). La
        # proyección viva y el replay aplican un P0 en conflicto justo después de esa fila
        # (ADR-0017). Una anomalía anterior a la migración va después de la última.
        """
        ALTER TABLE anomalies ADD COLUMN after_position INTEGER CHECK (after_position >= 0);
        ALTER TABLE anomalies ADD COLUMN after_arrival INTEGER;
        ALTER TABLE anomalies ADD COLUMN reduce_after INTEGER CHECK (reduce_after >= 0);
        UPDATE anomalies SET after_position =
            (SELECT coalesce(max(seq), 0) FROM sqlite_sequence WHERE name = 'journal');
        UPDATE anomalies SET reduce_after = after_position;
        CREATE INDEX anomalies_after_arrival ON anomalies (after_arrival)
            WHERE reduce_after IS NULL
        """,
    ),
    # Una entrada de outbox por fila del journal, escrita en la misma transacción que la
    # fila (SPRINT-04-PLAN §4.2). Lo que ya estaba en el journal queda ``pending``, y también
    # los P0 en conflicto que ya estaban en ``anomalies`` (ADV-0013-01/-54).
    Migration(7, "outbox", _outbox.MIGRATION_SQL, after=_backfill_marks),
)
LATEST_VERSION = MIGRATIONS[-1].version
# Lote de sincronización por defecto (PROTOCOLO_EVENTOS §4: hasta 500 eventos).
OUTBOX_BATCH_LIMIT = 500
OUTBOX_BATCH_BYTES = 1_048_576


class ReceiptStatus(StrEnum):
    """Resultado de recibir un evento."""

    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"
    CONFLICT = "conflict"
    # Confirmado y contado en su ventana, sin guardarse uno a uno (ADR-0012, T25): es ACK.
    AGGREGATED = "aggregated"
    # No confirmado: no hay espacio para su clase. La fuente lo conserva y reintenta.
    REFUSED = "refused"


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


@dataclass(frozen=True, slots=True)
class PriorityEvidence:
    """Eventos P0 que recibieron ``CONFLICT``, en orden de detección, revalidados contra el
    contrato. ``damaged`` cuenta las anomalías cuyos bytes ya no coinciden con su huella o
    con el contrato: no se sabe si eran P0, así que el reducer las trata como evidencia de
    daño (``DEGRADED``), igual que la cuarentena."""

    events: tuple[GuardianEvent, ...]
    damaged: int
    # La base volvió a un estado anterior a su última apertura o cierre: pudo perderse
    # evidencia (ADV-0004-04). El reducer lo trata como ``damaged``.
    rolled_back: bool = False


@dataclass(frozen=True, slots=True)
class JournalEntry:
    """Fila del journal con su posición de commit (ADR-0017): el orden de reducción."""

    position: int
    event: GuardianEvent


@dataclass(frozen=True, slots=True)
class ConflictMark:
    """Evento P0 que recibió ``CONFLICT``, con el lugar donde entra en el orden de reducción:
    justo después de la fila ``after_position`` del journal (ADR-0017). ``mark_id`` es su
    orden de detección (el ``id`` de la anomalía)."""

    after_position: int
    event: GuardianEvent
    mark_id: int = 0
    # Posición tras la que se reduce: ``after_position`` si el inbox estaba vacío al
    # registrarla; si no, la de la última fila que llegó antes que ella, cuando pase al
    # journal. ``None`` mientras esa fila siga en el inbox (ADV-0011-01).
    reduce_after: int | None = None
    # ``event_id`` con que el P0 sale a la nube (``None``: el suyo). Es otro cuando el suyo ya
    # lo usa otra fila (``event_id_reused``): el reducer lo cita con este, así el incidente y
    # sus fuentes llegan a la nube (ADV-0013-01/-54, PROTOCOLO_EVENTOS §3.5).
    sync_id: UUID | None = None

    @property
    def cited_id(self) -> UUID:
        """El ``event_id`` con que el reducer y la nube citan este P0."""
        return self.event.event_id if self.sync_id is None else self.sync_id


@dataclass(frozen=True, slots=True)
class Quarantined:
    """Fila del inbox que no se pudo pasar al journal. ``raw`` conserva sus bytes."""

    reason: str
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
    if path.name in ("", ".", "..") or ".." in path.parts:
        raise UnsafePath("la ruta de la base no nombra un archivo")
    if len(path.parts) > 1 and path.parts[1] in _PSEUDO_ROOTS:
        raise UnsafePath("la ruta de la base está en un sistema de archivos del kernel")
    # Ningún componente de la ruta puede ser un symlink (ADR-0014 §7), no solo el padre.
    for ancestor in path.parents:
        if ancestor.is_symlink() or (ancestor.exists() and not ancestor.is_dir()):
            raise UnsafePath("el directorio de la base no es un directorio real")
    for candidate in (path, *(path.with_name(path.name + s) for s in _SIDE_SUFFIXES)):
        if candidate.is_symlink():
            raise UnsafePath("la base o un archivo auxiliar es un symlink")
        if candidate.exists() and not candidate.is_file():
            raise UnsafePath("la base o un archivo auxiliar no es un archivo regular")
        if candidate != path and candidate.exists() and candidate.stat().st_nlink > 1:
            raise UnsafePath("un archivo auxiliar de la base tiene otro nombre (enlace duro)")


def _check_hard_links(path: Path, *, known_name: bool) -> None:
    # El escritor único y el WAL van por nombre: un enlace duro es un segundo nombre de la
    # misma base, con otro candado y sin su WAL (ADV-0003-08). Una base con más de un
    # nombre solo se abre por el que tiene el WAL con datos (el de la última escritura,
    # por ejemplo tras un kill -9); sin WAL no hay forma de saber cuál es: se rechaza.
    if not path.exists() or path.stat().st_nlink == 1:
        return
    # Un nombre que nunca abrió el store (sin ``.writer``) y comparte la base con otro es
    # un alias nuevo: no tiene marca de agua (ADV-0004-01).
    if not known_name:
        raise UnsafePath("la base tiene otro nombre (enlace duro)")
    wal = path.with_name(path.name + "-wal")
    if not wal.exists() or wal.stat().st_size == 0:
        raise UnsafePath("la base tiene otro nombre (enlace duro)")
    # Si otro nombre de la misma base en el mismo directorio también tiene un WAL con datos
    # (una copia), no hay forma de saber cuál es el bueno: abrir cualquiera de los dos y
    # después el otro reescribe páginas con el WAL viejo y pierde ACK (R21, N2).
    inode = path.stat()
    for other in path.parent.iterdir():
        if other.name == path.name or other.is_symlink() or not other.is_file():
            continue
        same = other.stat()
        if (same.st_ino, same.st_dev) != (inode.st_ino, inode.st_dev):
            continue
        other_wal = other.with_name(other.name + "-wal")
        if other_wal.is_file() and other_wal.stat().st_size > 0:
            raise UnsafePath("dos nombres de la base tienen WAL con datos")


def _check_header(path: Path) -> None:
    # Antes de tocar permisos: un archivo ajeno (configuración, ``/etc/...``) no se
    # modifica ni se le crea un ``.writer`` al lado. Una base nueva tiene tamaño 0.
    if not path.exists():
        return
    with path.open("rb") as handle:
        header = handle.read(len(_SQLITE_HEADER))
    if header and header != _SQLITE_HEADER:
        raise JournalCorrupted("el archivo no es una base SQLite")


def _make_dirs(directory: Path) -> None:
    # ``mkdir(parents=True)`` solo aplica ``mode`` al último: se crea uno por uno.
    for missing in [d for d in (*reversed(directory.parents), directory) if not d.exists()]:
        missing.mkdir(mode=_DIR_MODE, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        raise UnsafePath("el directorio de la base da acceso a grupo u otros (debe ser 0700)")


def _prepare(path: Path) -> None:
    path = path.absolute()
    _check_paths(path)
    try:
        _check_header(path)
        _make_dirs(path.parent)
        _touch(path)
    except OSError:
        raise UnsafePath("no se pudo preparar la ruta de la base") from None


def _touch(path: Path) -> None:
    path.touch(mode=_FILE_MODE, exist_ok=True)
    path.chmod(_FILE_MODE)


def _prepare_writer(path: Path) -> None:
    try:
        _touch(path.with_name(path.name + ".writer"))
    except OSError:
        raise UnsafePath("no se pudo preparar la ruta de la base") from None


def _restrict_side_files(path: Path) -> None:
    for suffix in _SIDE_SUFFIXES:
        side = path.with_name(path.name + suffix)
        if side.is_file() and not side.is_symlink():
            side.chmod(_FILE_MODE)


def _translate(exc: sqlite3.Error) -> StoreError:
    try:
        # ``sqlite_errorcode`` es el código extendido (``SQLITE_CORRUPT_INDEX`` = 779); el
        # byte bajo es el código primario.
        code = exc.sqlite_errorcode & 0xFF
    except AttributeError:  # error de la librería de Python, no del motor SQLite
        code = None
    if code == sqlite3.SQLITE_FULL:
        return StorageFull("sin espacio: la operación no quedó confirmada")
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return StoreLocked("la base está tomada por otro escritor")
    if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
        return JournalCorrupted("la base está corrupta")
    return StoreError(f"error de SQLite: {type(exc).__name__}")


def _take_inode_lock(path: Path) -> BinaryIO:
    # El candado de ``.writer`` va por nombre; este va por inodo: un enlace duro es la misma
    # base y choca aquí (R21). ``flock`` no se suelta al cerrar otro descriptor del mismo
    # archivo (a diferencia de los candados POSIX que usa SQLite) y no interfiere con ellos.
    handle = path.open("rb")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise StoreLocked("ya hay otro escritor abierto sobre la misma base") from None
    except OSError:
        handle.close()
        raise StoreError("no se pudo tomar el candado de la base") from None
    return handle


def _take_writer_lock(path: Path) -> sqlite3.Connection:
    lock = _connect(str(path.with_name(path.name + ".writer")))
    try:
        lock.execute(_SQL_LOCKING_EXCLUSIVE)
        lock.execute(_SQL_BEGIN_EXCLUSIVE)
        lock.execute(_SQL_CREATE_WRITER)
        lock.execute(_SQL_CREATE_HIGH_WATER)
        lock.execute(_SQL_COMMIT)  # en modo EXCLUSIVE el candado sigue tomado
    except sqlite3.Error as exc:
        lock.close()
        error = _translate(exc)
        raise (
            StoreLocked("ya hay otro escritor abierto") if isinstance(error, StoreLocked) else error
        ) from None
    return lock


class _SystemClock:
    """Hora UTC del sistema: la del edge real. El runner y los tests pasan su reloj."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class SqliteEventStore:
    """Journal e inbox durables con un solo escritor. Usar ``SqliteEventStore.open``."""

    __slots__ = (
        "_boot_id",
        "_clock",
        "_conn",
        "_dead",
        "_fault_hook",
        "_inode_lock",
        "_known",
        "_known_lock",
        "_lock",
        "_marks",
        "_marks_damaged",
        "_marks_lock",
        "_marks_seen",
        "_mutex",
        "_path",
        "_policy",
        "_present_sql",
        "_rolled_back",
        "_seen_sql",
    )

    def __init__(
        self,
        path: Path,
        conn: sqlite3.Connection,
        locks: tuple[sqlite3.Connection, BinaryIO],
        boot_id: UUID,
        fault_hook: FaultHook | None,
    ) -> None:
        lock, inode_lock = locks
        # Eventos que este proceso validó al recibirlos, por su huella: la lectura del journal
        # no los vuelve a validar contra el schema si sus bytes tienen esa huella (la proyección
        # relee lo que acaba de escribir, ADV-0011-55). Acotado y vaciado al leer.
        self._known: dict[str, GuardianEvent] = {}
        self._known_lock = threading.Lock()
        self._seen_sql = _SQL_SEEN_EVENT_ID
        self._present_sql = _SQL_PRESENT_IDS
        self._path = path
        self._conn: sqlite3.Connection | None = conn
        self._lock: sqlite3.Connection | None = lock
        self._inode_lock: BinaryIO | None = inode_lock
        self._boot_id = boot_id
        self._fault_hook = fault_hook
        self._mutex = threading.Lock()
        # Caché de ``p0_conflict_marks`` (las anomalías no cambian una vez registradas).
        self._marks_lock = threading.Lock()
        self._marks: dict[int, ConflictMark] = {}
        self._marks_seen = 0
        self._marks_damaged = 0
        self._dead = False
        self._rolled_back = False
        self._policy = RetentionPolicy()
        self._clock: Clock = _SystemClock()

    # ---------- apertura ----------

    @classmethod
    def open(
        cls,
        path: Path,
        *,
        boot_id: UUID,
        fault_hook: FaultHook | None = None,
        policy: RetentionPolicy | None = None,
        clock: Clock | None = None,
    ) -> SqliteEventStore:
        """Abre (o crea) la base, aplica migraciones, verifica integridad, registra el
        arranque y cierra las ventanas de agregación que quedaron abiertas (ADR-0012)."""
        if not isinstance(boot_id, UUID):
            raise TypeError(f"boot_id debe ser UUID, no {type(boot_id).__name__}")
        if policy is not None and not isinstance(policy, RetentionPolicy):
            raise TypeError(f"policy debe ser RetentionPolicy, no {type(policy).__name__}")
        path = Path(path).absolute()
        # Antes de crear nada: un nombre sin ``.writer`` nunca abrió el store.
        known_name = bool(path.name) and path.with_name(path.name + ".writer").exists()
        _prepare(path)
        # El candado por inodo va antes de las reglas de enlaces duros: con el escritor
        # vivo, cualquier otro nombre es ``StoreLocked`` (R21).
        inode_lock = _take_inode_lock(path)
        try:
            _check_hard_links(path, known_name=known_name)
            _prepare_writer(path)
            lock = _take_writer_lock(path)
        except BaseException:
            inode_lock.close()
            raise
        try:
            # Antes de que SQLite abra la base: abrirla por un alias aplicaría su WAL (y
            # al cerrar lo pasaría a la base compartida) aunque después se rechace.
            _check_alias_mark(path, lock)
        except BaseException:
            lock.close()
            inode_lock.close()
            raise
        try:
            conn = _open_main(path, boot_id)
        except BaseException:
            lock.close()
            inode_lock.close()
            raise
        try:
            rolled_back = _check_mark(conn, lock)
        except BaseException as exc:
            for handle in (conn, lock, inode_lock):
                handle.close()
            if isinstance(exc, sqlite3.Error):
                raise _translate(exc) from None
            if isinstance(exc, (TypeError, ValueError)):
                # Una marca que no se puede leer (M-01): mejor no abrir que abrir a ciegas.
                raise JournalCorrupted("la marca de agua de la base no se puede leer") from None
            raise
        store = cls(path, conn, (lock, inode_lock), boot_id, fault_hook)
        store._rolled_back = rolled_back
        store._seen_sql, store._present_sql = _id_queries(conn)
        store._policy = policy if policy is not None else RetentionPolicy()
        if clock is not None:
            store._clock = clock
        try:
            # Al arrancar, toda ventana abierta se cierra: un kill -9 a mitad de una ventana
            # desbordada no pierde su conteo (ADR-0012).
            with store._mutex:
                store._transaction(
                    conn, lambda: store._close_windows(conn, every=True), hooked=False
                )
        except BaseException:
            store._release()
            raise
        return store

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Cierra la base y libera el escritor. Idempotente."""
        with self._mutex:
            self._save_high_water()
            self._release()

    def _save_high_water(self) -> None:
        # Al abrir y en un cierre limpio (un store muerto no llega aquí). Si no se puede
        # guardar, queda la marca anterior, que sigue siendo una cota inferior válida.
        if self._conn is None or self._lock is None or self._rolled_back:
            return  # una base que volvió atrás conserva la marca que lo prueba
        try:
            _save_mark(self._conn, self._lock)
        except sqlite3.Error:
            return

    def _release(self) -> None:
        for conn in (self._conn, self._lock):
            if conn is not None:
                conn.close()
        self._conn = None
        self._lock = None
        # Al final: el inodo queda tomado hasta que SQLite soltó la base.
        if self._inode_lock is not None:
            self._inode_lock.close()
        self._inode_lock = None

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

            def body() -> list[Receipt]:
                self._close_windows(conn)
                return [self._receive_one(conn, e, r) for e, r in prepared]

            receipts = self._transaction(conn, body)
        self._remember(
            (e, r)
            for (e, r), receipt in zip(prepared, receipts, strict=True)
            if receipt.status is ReceiptStatus.ACCEPTED
        )
        return receipts

    def _remember(self, accepted: Iterable[tuple[GuardianEvent, bytes]]) -> None:
        with self._known_lock:
            for event, raw in accepted:
                self._known[_sha256(raw)] = event
                if len(self._known) > _READ_CHUNK:
                    del self._known[next(iter(self._known))]

    def _decode_known(self, raw: bytes, digest: str) -> GuardianEvent:
        if _sha256(raw) == digest:
            with self._known_lock:
                known = self._known.pop(digest, None)
            if known is not None:
                return known
        return _decode(raw, digest)

    def process_inbox(self, limit: int | None = None) -> int:
        """Mueve eventos del inbox al journal en orden de llegada, en una transacción."""
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 0
        ):
            raise ValueError("limit debe ser un entero >= 0 o None")
        with self._mutex:
            conn = self._live()

            def body() -> int:
                self._close_windows(conn)
                return _move_inbox(conn, limit, self._boot_id)

            return self._transaction(conn, body, hooked=False)

    def compact_heartbeats(self) -> int:
        """Compacta los latidos del journal en resúmenes por ventana; devuelve cuántos."""
        with self._mutex:
            conn = self._live()
            return self._transaction(
                conn, lambda: _retention.compact(conn, self._policy, self._boot_id), hooked=False
            )

    def _close_windows(self, conn: sqlite3.Connection, *, every: bool = False) -> int:
        if int(conn.execute(_SQL_SCHEMA_VERSION).fetchone()[0]) < _MARK_SINCE:
            return 0  # solo con migraciones recortadas en tests: faltan las tablas
        return _retention.close_windows(
            conn, self._policy, self._clock.now(), self._boot_id, every=every
        )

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
        event_id, digest = str(event.event_id), _sha256(raw)
        seen = conn.execute(self._seen_sql, {"id": event_id, "digest": digest}).fetchone()
        if seen is None:
            seen = _retention.aggregated_receipt(conn, event_id)
        if seen is not None:
            if (seen if isinstance(seen, str) else str(seen[0])) == digest:
                return Receipt(event.event_id, ReceiptStatus.DUPLICATE)
            return self._anomaly(conn, "event_id_reused", event, raw)
        if "aggregate" in event.payload:
            # Un resumen solo lo produce el store al cerrar una ventana: uno que llega de
            # una fuente es falso (ADV-0005-57). Se cuenta, no se guarda.
            # Con alcance ``*``: el ``device_id`` lo elige quien envía (ADV-0005-13).
            conn.execute(_SQL_COUNT_OVERFLOW, (_FORGED_SUMMARY, _ANY_DEVICE))
            return Receipt(event.event_id, ReceiptStatus.CONFLICT)
        key = (event.device_id, DEVICE_EPOCH, event.sequence)
        taken = self._sequence_taken(conn, event, raw, key)
        if taken is not None:
            return taken
        status = self._admit(conn, event, raw, digest, key)
        if status is not ReceiptStatus.REFUSED:
            conn.execute(_SQL_UPSERT_DEVICE, (event.device_id, DEVICE_EPOCH, event.sequence + 1))
        return Receipt(event.event_id, status)

    def _sequence_taken(
        self,
        conn: sqlite3.Connection,
        event: GuardianEvent,
        raw: bytes,
        key: tuple[str, int, int],
    ) -> Receipt | None:
        """Recibo si la secuencia ya es de otro evento (guardado, agregado o compactado)."""
        slot = _retention.aggregated_slot(conn, key)
        if slot == "old" and event.event_type in FLOOD_REASON_FIELD:
            # Re-entrega muy tardía de un agregado, o una secuencia reusada: no se puede
            # distinguir. Se cuenta, nunca se suma otra vez al resumen.
            conn.execute(_SQL_COUNT_OVERFLOW, ("sequence_reused", event.device_id))
            return Receipt(event.event_id, ReceiptStatus.CONFLICT)
        if _retention.compacted_slot(conn, key):
            # La secuencia es de un latido compactado: otra entrega del latido es
            # ``DUPLICATE`` (ya está en su resumen); otro tipo la está reusando.
            if event.event_type == HEARTBEAT:
                return Receipt(event.event_id, ReceiptStatus.DUPLICATE)
            return self._anomaly(conn, "sequence_reused", event, raw)
        if slot is not None or conn.execute(_SQL_SEQUENCE_TAKEN, key + key).fetchone():
            return self._anomaly(conn, "sequence_reused", event, raw)
        return None

    def _admit(
        self,
        conn: sqlite3.Connection,
        event: GuardianEvent,
        raw: bytes,
        digest: str,
        key: tuple[str, int, int],
    ) -> ReceiptStatus:
        cls = retention_class_of(event.event_type)
        if cls is RetentionClass.FLOOD:
            reason = _retention.reason_of(event)
            stored = _retention.window_for(
                conn, self._policy, event.event_type, reason, self._clock.now()
            )
            # El primer ``tamper.detected`` de un sensor que la ventana no guardó entra uno a
            # uno aunque N ya se llenó: una cámara de carga tapada no se esconde detrás de
            # una inundación de la de cabina (ADV-0005-55). Hasta ``SENSOR_CAP`` por ventana.
            fresh = _retention.fresh_sensor(conn, event, reason)
            full = stored >= self._policy.flood_individual_limit and not fresh
            if full or not self._fits(cls, raw):
                # Un agregado paga del espacio general las filas que crea (``devices`` de un
                # dispositivo nuevo y un rango nuevo); sin espacio es ``REFUSED``
                # (ADV-0005-53 y ADV-0005-07).
                overhead = _retention.aggregation_overhead(conn, key)
                if overhead > 0 and not _retention.fits(
                    conn, self._policy, cls, overhead, self._boot_id
                ):
                    _retention.count_refused(conn, cls, overhead)
                    return ReceiptStatus.REFUSED
                _retention.count_aggregated(conn, event, raw, (key, digest), overhead)
                if overhead > 0:
                    _retention.count_admitted(conn, self._policy, cls, overhead)
                return ReceiptStatus.AGGREGATED
            _retention.count_stored(conn, event, reason)
        elif not self._fits(cls, raw):
            _retention.count_refused(conn, cls, len(raw))
            return ReceiptStatus.REFUSED
        conn.execute(_SQL_INSERT_INBOX, (str(event.event_id), *key, raw, digest))
        _retention.add_usage(conn, cls.value, len(raw))
        _retention.count_admitted(conn, self._policy, cls, len(raw))
        return ReceiptStatus.ACCEPTED

    def _fits(self, cls: RetentionClass, raw: bytes) -> bool:
        conn = self._live()
        return _retention.fits(conn, self._policy, cls, len(raw), self._boot_id)

    def _anomaly(
        self, conn: sqlite3.Connection, kind: str, event: GuardianEvent, raw: bytes
    ) -> Receipt:
        # Las anomalías solo usan el espacio general; ``identity.failed`` y ``tamper.detected``
        # tienen el mismo tope que lo que no es P0 (se disparan desde afuera, T25).
        capped = (
            priority_of(event.event_type) is not Priority.P0
            or event.event_type in FLOOD_REASON_FIELD
        )
        # ``sequence_reused`` solo ocurre con un ``(device_id, sequence)`` ya aceptado; en
        # ``event_id_reused`` el ``device_id`` lo elige quien envía y no acota nada, así que
        # el alcance es ``*`` (verificador del PR #3, N3), también para el desborde con el
        # espacio general lleno (revisión externa del PR #5, CX-01).
        scope = event.device_id if kind == "sequence_reused" else _ANY_DEVICE
        if not self._fits(RetentionClass.CONTEXT, raw):
            conn.execute(_SQL_COUNT_OVERFLOW, (kind, scope))
            return Receipt(event.event_id, ReceiptStatus.CONFLICT)
        if capped:
            if kind == "sequence_reused":
                full = conn.execute(_SQL_COUNT_ANOMALIES, (kind, scope)).fetchone()[0]
            else:
                full = conn.execute(_SQL_COUNT_ANOMALIES_KIND, (kind,)).fetchone()[0]
            if full >= ANOMALY_FULL_LIMIT:
                conn.execute(_SQL_COUNT_OVERFLOW, (kind, scope))
                return Receipt(event.event_id, ReceiptStatus.CONFLICT)
        # Una re-entrega de la misma anomalía no la repite: la tabla no crece sin límite.
        digest = _sha256(raw)
        cursor = conn.execute(
            _SQL_INSERT_ANOMALY,
            (
                kind,
                str(event.event_id),
                event.device_id,
                event.sequence,
                raw,
                digest,
                str(self._boot_id),
            ),
        )
        if cursor.rowcount:
            _retention.add_usage(conn, ANOMALIES_BUCKET, len(raw))
            if _syncs_as_mark(event) and _has_outbox(conn):
                # El P0 en conflicto también sale a la nube (ADV-0013-01/-54). Un derivado no:
                # el edge lo reescribe con otra secuencia y sale por el journal (V6-0013-01).
                mark_id = conn.execute(_SQL_ANOMALY_ID, (kind, str(event.event_id), digest))
                _outbox.enqueue_mark(conn, int(mark_id.fetchone()[0]), event.event_id, kind)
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

    def anomaly_overflow(self) -> int:
        """Anomalías de eventos no P0 que solo se contaron (más de ``ANOMALY_FULL_LIMIT``)."""
        return int(self._rows(_SQL_OVERFLOW)[0][0])

    def p0_conflicts(self) -> PriorityEvidence:
        """Eventos P0 que quedaron fuera del journal por un ``CONFLICT`` (secuencia o
        ``event_id`` ya usados), completos y revalidados. Es la evidencia que el reducer
        lee para marcar ``DEGRADED`` (ADV-0003-58): un pánico real nunca se descarta en
        silencio, aunque llegue con una secuencia ocupada."""
        marks = self.p0_conflict_marks()
        with self._marks_lock:
            damaged = self._marks_damaged
        return PriorityEvidence(tuple(m.event for m in marks), damaged, self._rolled_back)

    def p0_conflict_marks(self) -> tuple[ConflictMark, ...]:
        """Los mismos P0 de ``p0_conflicts`` con su lugar en el orden de reducción, en orden
        de detección. Una anomalía dañada no tiene evento que reducir: la cuenta
        ``p0_conflicts().damaged``.

        Las anomalías no cambian una vez registradas (solo ``reduce_after``, de ``NULL`` a
        su lugar): se decodifican una vez por apertura y después solo se leen las nuevas
        (ADV-0011-55)."""
        with self._marks_lock:
            seen = self._marks_seen
            rows = self._rows(_SQL_CONFLICT_MARKS, (seen,))
            sync_ids = self._read(_mark_sync_ids) if rows else {}
            for mark_id, after, place, raw, digest in rows:
                seen = int(mark_id)
                try:
                    event = _decode(bytes(raw), str(digest))
                except JournalCorrupted:
                    self._marks_damaged += 1
                    continue
                if priority_of(event.event_type) is Priority.P0:
                    sync_id = sync_ids.get(seen)
                    self._marks[seen] = ConflictMark(
                        int(after),
                        event,
                        seen,
                        None if place is None else int(place),
                        None if sync_id == event.event_id else sync_id,
                    )
            self._marks_seen = seen
            if any(m.reduce_after is None for m in self._marks.values()):
                for mark_id, place in self._rows(_SQL_MARK_PLACES, (seen,)):
                    mark = self._marks.get(int(mark_id))
                    if mark is not None and mark.reduce_after is None and place is not None:
                        self._marks[mark.mark_id] = replace(mark, reduce_after=int(place))
            return tuple(self._marks.values())

    def last_position(self) -> int:
        """La última ``position`` asignada del journal (no baja con la compactación)."""
        return int(self._rows(_SQL_LAST_POSITION)[0][0])

    @property
    def rolled_back(self) -> bool:
        """¿La base volvió a un estado anterior a su última apertura o cierre?"""
        return self._rolled_back

    def event(self, event_id: UUID) -> GuardianEvent | None:
        """El evento confirmado (journal o inbox) con ese ``event_id``, revalidado, o
        ``None``."""
        if not isinstance(event_id, UUID):
            raise TypeError(f"event_id debe ser UUID, no {type(event_id).__name__}")
        rows = self._rows(_SQL_EVENT_BY_ID, (str(event_id), str(event_id)))
        return _decode(bytes(rows[0][0]), str(rows[0][1])) if rows else None

    def inbox_of(self, device_id: str) -> list[GuardianEvent]:
        """Los eventos de ``device_id`` confirmados en el inbox y todavía no pasados al
        journal, revalidados: el edge reconoce al arrancar lo suyo que quedó ahí antes de
        un corte (V5-0011-02). Una fila dañada no se devuelve ni lanza: ``process_inbox`` la
        aparta a cuarentena, como siempre (V6-0011-01)."""
        events: list[GuardianEvent] = []
        for raw, digest in self._rows(_SQL_INBOX_OF_DEVICE, (device_id,)):
            try:
                events.append(_decode(bytes(raw), str(digest)))
            except JournalCorrupted:
                continue
        return events

    def event_json(self, event_id: UUID) -> dict[str, Any] | None:
        """Como ``event``, pero el JSON guardado sin validar el schema (sí la huella): para
        comparar una fila con lo esperado sin el costo de la validación completa."""
        if not isinstance(event_id, UUID):
            raise TypeError(f"event_id debe ser UUID, no {type(event_id).__name__}")
        rows = self._rows(_SQL_EVENT_BY_ID, (str(event_id), str(event_id)))
        if not rows:
            return None
        raw, digest = bytes(rows[0][0]), str(rows[0][1])
        if _sha256(raw) != digest:
            raise JournalCorrupted("una fila no coincide con su huella")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise JournalCorrupted("una fila guardada no cumple el contrato")
        return value

    def journal_since(self, position: int = 0) -> Iterator[JournalEntry]:
        """Filas del journal con ``position`` mayor que la dada, en orden de commit,
        revalidadas como ``replay`` (huella, contrato y coincidencia con su evento). La
        cadena completa se verifica al abrir y en ``replay``, no en cada lectura: la
        proyección viva lee aquí después de cada lote. Si la base volvió a un estado anterior
        a su última apertura o cierre, ``JournalCorrupted`` (como ``replay``)."""
        self._live()
        if self._rolled_back:
            raise JournalCorrupted(_ROLLED_BACK)
        return self.journal_rows(position)

    def journal_rows(self, position: int = 0) -> Iterator[JournalEntry]:
        """``journal_since`` también con la base vuelta atrás: la proyección viva sigue
        reduciendo lo que hay y la salud lo informa como ``FAULT`` (ADV-0011-02)."""
        self._live()
        while rows := self._rows(_SQL_JOURNAL_SINCE, (position, _READ_CHUNK)):
            for row_position, event_id, row_device, sequence, raw, digest in rows:
                event = self._decode_known(bytes(raw), str(digest))
                if (str(event.event_id), event.device_id, event.sequence) != (
                    event_id,
                    row_device,
                    sequence,
                ):
                    raise JournalCorrupted("una fila no coincide con su evento")
                position = int(row_position)
                yield JournalEntry(position, event)

    def has_event(self, event_id: UUID) -> bool:
        """¿El evento ya está confirmado (journal o inbox)?"""
        if not isinstance(event_id, UUID):
            raise TypeError(f"event_id debe ser UUID, no {type(event_id).__name__}")
        return bool(self._rows(_SQL_HAS_EVENT, (str(event_id), str(event_id))))

    def present(self, event_ids: list[UUID]) -> set[UUID]:
        """Cuáles de esos ``event_id`` están ocupados (journal, inbox o, con outbox, el ID
        con que sale una marca), en una sola lectura: el edge mira todos los candidatos de
        un derivado (V6-0011-02, V7-0013-01)."""
        rows, marks = self.occupied(event_ids)
        return rows | marks

    def occupied(self, event_ids: list[UUID]) -> tuple[set[UUID], set[UUID]]:
        """Como ``present``, separados: los que tienen fila (journal o inbox) y los que son
        solo el ID con que sale una marca del outbox (V7-0013-01)."""
        ids = json.dumps([str(e) for e in event_ids])
        found = self._rows(self._present_sql, {"ids": ids})
        rows = {UUID(str(row[0])) for row in found if not row[1]}
        return rows, {UUID(str(row[0])) for row in found if row[1]} - rows

    def is_aggregated(self, event_id: UUID) -> bool:
        """¿Ese evento se confirmó como ``AGGREGATED``? (entre los últimos
        ``AGGREGATED_RECEIPTS``). Sirve a quien recibe un ``DUPLICATE`` de una re-entrega."""
        return bool(self._read(lambda c: _retention.aggregated_receipt(c, str(event_id))))

    def budget(self) -> BudgetState:
        """Uso del presupuesto y señal de salud (``degraded``) para el reducer."""
        with self._mutex:
            conn = self._live()
            try:
                return _retention.budget(conn, self._policy)
            except sqlite3.Error as exc:
                raise _translate(exc) from None

    def open_flood_windows(self) -> list[FloodWindow]:
        """Ventanas de agregación abiertas."""
        return self._read(_retention.open_windows)

    def heartbeat_summaries(self) -> list[HeartbeatSummary]:
        """Resúmenes de latidos compactados, por ``(device_id, window_start)``."""
        return self._read(_retention.heartbeat_summaries)

    def compactions(self) -> list[Compaction]:
        """Compactaciones registradas, en orden."""
        return self._read(_retention.compactions)

    # ---------- outbox (SPRINT-04-PLAN §4.2) ----------

    def outbox_batch(
        self, limit: int = OUTBOX_BATCH_LIMIT, max_bytes: int = OUTBOX_BATCH_BYTES
    ) -> list[OutboxItem]:
        """Los pendientes más viejos, en orden de ``position`` (sin los derivados que esperan a
        una fuente ``held_version``, ADV-0013-02): a lo sumo ``limit`` y, en
        bytes guardados, a lo sumo ``max_bytes``, salvo un evento que solo no cabe, que sale
        solo en su lote. Los bytes se revalidan con su huella y su contrato: una fila dañada
        nunca sale a la nube; queda ``held_invalid`` con motivo ``journal_corrupted`` (para
        revisión humana, sin tapar a las que siguen en la próxima llamada) y la llamada es
        ``JournalCorrupted`` (ADV-0013-03). Fuera de eso solo lee."""
        _positive("limit", limit)
        _positive("max_bytes", max_bytes)
        items: list[OutboxItem] = []
        total = 0
        decoded: list[tuple[int, GuardianEvent, bytes]] = []
        damaged: list[str] = []
        # Primero los P0 en conflicto: salen antes que los derivados que los citan, y con el
        # ``event_id`` que les tocó si el suyo ya estaba usado (ADV-0013-01/-54).
        marks = self._read(lambda c: _outbox.pending_marks(c, limit) if _has_outbox(c) else [])
        for _mark_id, sync_id, after, event_id, stored, digest in marks:
            try:
                event = _decode_row(stored, digest, event_id)
            except JournalCorrupted:
                damaged.append(sync_id)
                continue
            if str(event.event_id) == sync_id:
                decoded.append((after, event, stored))
            else:
                event = event.model_copy(update={"event_id": UUID(sync_id)})
                decoded.append((after, event, serialize_event(event)))
        rows = self._read(lambda c: _outbox.pending_rows(c, limit - len(marks)))
        for position, event_id, raw, digest in rows:
            try:
                decoded.append((position, _decode_row(raw, digest, event_id), raw))
            except JournalCorrupted:
                damaged.append(event_id)
        if damaged:
            # Todas las filas dañadas de la ventana quedan retenidas de una vez: varias filas
            # seguidas (una página de SQLite) no cuestan un intento cada una (V2-0013-01).
            held: list[int] = []
            self._write(lambda c: held.append(_outbox.hold_corrupted(c, damaged)))
            if held[0]:
                raise JournalRowsHeld("una fila no coincide con su huella o su contrato")
            # Nada cambió (un índice desfasado devuelve una fila ya retenida): no es el caso
            # de "ya quedó retenida", así que el cliente espera con backoff (V4-0013-02).
            raise JournalCorrupted("una fila dañada ya estaba retenida")
        for position, event, raw in decoded:
            if items and total + len(raw) > max_bytes:
                break
            items.append(OutboxItem(position, event.event_id, raw))
            total += len(raw)
            if total >= max_bytes:
                break
        return items

    def mark_synced(self, event_ids: Iterable[UUID]) -> None:
        """La nube confirmó esos eventos (``accepted`` o ``duplicate``). Un ``event_id`` que no
        está o ya está sincronizado no hace nada."""
        ids = [_uuid(e) for e in event_ids]
        self._write(lambda c: _outbox.mark_synced(c, ids))

    def hold(self, event_id: UUID, reason: str, code: str) -> None:
        """Retiene un pendiente que la nube rechazó: ``invalid`` (nunca se reintenta; queda
        para revisión humana) o ``unsupported_version`` (vuelve con ``release_version``). Un
        ``invalid``/``missing_source`` cuya fuente está ``held_version`` sigue ``pending`` y
        no sale hasta que se suelte la fuente (ADV-0013-02)."""
        _uuid(event_id)
        if not isinstance(reason, str):
            raise TypeError("reason debe ser texto")
        if code not in _outbox.HOLD_CODES:
            raise ValueError("code debe ser invalid o unsupported_version")
        self._write(lambda c: _outbox.hold(c, event_id, reason, code))

    def release_version(self, max_schema_version: str) -> None:
        """Vuelve a ``pending`` lo retenido por versión con ``schema_version`` ≤ la que anuncia
        la nube (se comparan como número: ``1.10`` > ``1.9``)."""
        minor = _outbox.parse_minor(max_schema_version)
        self._write(lambda c: _outbox.release_version(c, minor))

    def outbox_state(self) -> OutboxState:
        """Conteo del outbox por estado, el pendiente más viejo y los latidos compactados sin
        sincronizar."""
        return self._read(_outbox.state)

    def _write(self, body: Callable[[sqlite3.Connection], None]) -> None:
        with self._mutex:
            conn = self._live()
            self._transaction(conn, lambda: body(conn), hooked=False)

    def _read[T](self, reader: Callable[[sqlite3.Connection], T]) -> T:
        with self._mutex:
            conn = self._live()
            try:
                return reader(conn)
            except sqlite3.Error as exc:
                raise _translate(exc) from None

    def quarantined(self) -> list[Quarantined]:
        """Filas del inbox apartadas por no coincidir con su huella o con el contrato."""
        return [Quarantined(str(r[0]), bytes(r[1])) for r in self._rows(_SQL_QUARANTINE)]

    def replay(self, device_id: str | None = None) -> Iterator[GuardianEvent]:
        """Journal ordenado por ``(device_id, device_epoch, sequence)``, revalidado. Si la
        base volvió a un estado anterior a su última apertura o cierre, ``JournalCorrupted``.

        Lee por una conexión de solo lectura propia (lectores concurrentes, ADR-0003)."""
        self._live()
        if self._rolled_back:
            raise JournalCorrupted(_ROLLED_BACK)
        try:
            reader = _connect(self._path.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                yield from _read_journal(reader, device_id)
            finally:
                reader.close()
        except sqlite3.Error as exc:
            raise _translate(exc) from None

    def _rows(
        self, sql: str, params: tuple[object, ...] | dict[str, object] = ()
    ) -> list[tuple[Any, ...]]:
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


def _anomaly_chain(conn: sqlite3.Connection, limit: int = -1) -> tuple[int, str]:
    # Cadena sobre las huellas de ``anomalies`` en orden de detección: un ``DELETE`` o un
    # ``UPDATE`` que cambie una fila (por ejemplo, un pánico sustituido por un evento P2
    # con su huella válida) la cambia (ADV-0004-04, verificador del PR #4 N-01).
    count, chain = 0, _GENESIS
    for (digest,) in conn.execute(_SQL_ANOMALY_DIGESTS, (limit,)):
        chain = _link(chain, str(digest))
        count += 1
    return count, chain


def _high_water(conn: sqlite3.Connection) -> tuple[int, str, int, int, str]:
    head = conn.execute(_SQL_HEAD).fetchone()
    rows, chain = (int(head[0]), str(head[1])) if head is not None else (0, _GENESIS)
    received = int(conn.execute(_SQL_RECEIVED).fetchone()[0])
    return (rows, chain, received, *_anomaly_chain(conn))


def _save_mark(conn: sqlite3.Connection, lock: sqlite3.Connection) -> None:
    mark = _high_water(conn)
    lock.execute(_SQL_BEGIN_EXCLUSIVE)
    lock.execute(_SQL_SET_HIGH_WATER, mark)
    lock.execute(_SQL_COMMIT)


def _check_alias_mark(path: Path, lock: sqlite3.Connection) -> None:
    # Un nombre con enlaces duros solo abre si su ``.writer`` tiene marca: cada apertura
    # la deja, así que un ``.writer`` vacío o nuevo junto a un alias no es de un nombre
    # que haya abierto el store (verificador del PR #4, N-02).
    if path.stat().st_nlink > 1 and lock.execute(_SQL_HIGH_WATER).fetchone() is None:
        raise UnsafePath("la base tiene otro nombre (enlace duro)")


def _check_mark(conn: sqlite3.Connection, lock: sqlite3.Connection) -> bool:
    # Devuelve si la base volvió atrás; si no, guarda la marca de esta apertura.
    if int(conn.execute(_SQL_SCHEMA_VERSION).fetchone()[0]) < _MARK_SINCE:
        return False  # solo con migraciones recortadas en tests: faltan las tablas
    if _rolled_back(conn, lock):
        return True
    _save_mark(conn, lock)
    return False


def _rolled_back(conn: sqlite3.Connection, lock: sqlite3.Connection) -> bool:
    # Del journal solo se borran latidos compactados, que siguen contando en sus tramos
    # (``journal_gaps``, ADV-0005-09); del inbox+journal+cuarentena y de ``anomalies`` no se
    # borra nada más: lo que había en la última
    # apertura o cierre limpio tiene que seguir, con el mismo eslabón en la misma fila y las
    # mismas anomalías. Un WAL viejo repuesto, una copia vieja de la base o un ``DELETE`` o
    # ``UPDATE`` de evidencia lo bajan (ADV-0004-01, 02 y 04; N-01). Quien reescriba
    # también ``<base>.writer`` lo esquiva: es la manipulación deliberada que cierra el MAC
    # del Sprint 7 (T29, R22).
    mark = lock.execute(_SQL_HIGH_WATER).fetchone()
    if mark is None:
        return False
    rows, chain, received = int(mark[0]), str(mark[1]), int(mark[2])
    anomalies = (int(mark[3]), str(mark[4]))
    now_rows, _, now_received, _, _ = _high_water(conn)
    at = _chain_at(conn, rows) if rows else _GENESIS
    return (
        now_rows < rows
        or now_received < received
        or _anomaly_chain(conn, anomalies[0]) != anomalies
        or (at is not _INSIDE_GAP and at != chain)
    )


_INSIDE_GAP = "inside-gap"


def _chain_at(conn: sqlite3.Connection, ordinal: int) -> str | None:
    """Eslabón de la ``ordinal``-ésima fila que entró al journal, contando las que la
    compactación borró. ``None`` si esa fila no existe; ``_INSIDE_GAP`` si la fila es un
    latido compactado en medio de su tramo: el eslabón ya no está, y la base tiene una
    compactación posterior a la marca, así que no es una copia vieja (ADV-0005-09)."""
    gaps = sorted(
        (int(first), int(beats), str(after))
        for first, _last, beats, after in conn.execute(_SQL_GAPS).fetchall()
    )
    beats_before = 0
    for first, beats, after in gaps:
        rows_before = int(conn.execute(_SQL_ROWS_BEFORE, (first,)).fetchone()[0])
        if rows_before + beats_before >= ordinal:
            break
        beats_before += beats
        if rows_before + beats_before == ordinal:
            return after
        if rows_before + beats_before > ordinal:
            return _INSIDE_GAP
    row = conn.execute(_SQL_CHAIN_AT, (ordinal - beats_before - 1,)).fetchone()
    return None if row is None else str(row[0])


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
    if sorted(applied) != list(range(1, len(applied) + 1)):
        raise MigrationError("las migraciones aplicadas no son consecutivas desde 1")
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
            if migration.after is not None:
                migration.after(conn)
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


def _move_inbox(conn: sqlite3.Connection, limit: int | None, boot_id: UUID) -> int:
    rows = conn.execute(_SQL_INBOX_BATCH, (-1 if limit is None else limit,)).fetchall()
    head = conn.execute(_SQL_HEAD).fetchone()
    count, chain = (int(head[0]), str(head[1])) if head is not None else (0, _GENESIS)
    moved = 0
    outbox = _has_outbox(conn)
    for arrival, raw, digest in rows:
        try:
            event = _decode(bytes(raw), digest)
            _check_not_in_journal(conn, arrival)
        except JournalCorrupted as exc:
            # La fila dañada se aparta con sus bytes; las que vienen detrás siguen.
            conn.execute(_SQL_MOVE_TO_QUARANTINE, (str(exc), str(boot_id), arrival))
        else:
            chain = _link(chain, digest)
            conn.execute(
                _SQL_MOVE_TO_JOURNAL,
                (event.event_type, priority_of(event.event_type).value, chain, arrival),
            )
            if outbox:
                _outbox.enqueue_last(conn)
            moved += 1
        conn.execute(_SQL_DELETE_INBOX, (arrival,))
        conn.execute(_SQL_PLACE_MARKS, (arrival,))
    if moved:
        conn.execute(_SQL_SET_HEAD, (count + moved, chain))
    return moved


def _check_not_in_journal(conn: sqlite3.Connection, arrival: int) -> None:
    # Nunca debería pasar (el inbox deduplica contra el journal), pero si pasa no traba el
    # inbox entero: la fila se aparta (ADV-0005-50).
    if conn.execute(_SQL_IN_JOURNAL, (arrival, arrival)).fetchone() is not None:
        raise JournalCorrupted("el evento ya está en el journal")


def _positive(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} debe ser un entero >= 1")


def _uuid(value: object) -> UUID:
    if not isinstance(value, UUID):
        raise TypeError(f"event_id debe ser UUID, no {type(value).__name__}")
    return value


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _link(previous: str, digest: str) -> str:
    return _sha256(f"{previous}:{digest}".encode("ascii"))


def _verify_chain(reader: sqlite3.Connection) -> None:
    head = reader.execute(_SQL_HEAD).fetchone()
    expected = (int(head[0]), str(head[1])) if head is not None else (0, _GENESIS)
    count, chain = 0, _GENESIS
    # Los tramos compactados (pocos: uno por cada fila que no es latido) en orden; la
    # cadena retoma donde terminó cada tramo (ADV-0005-09).
    gaps = sorted(
        (int(first), int(last), int(beats), str(after))
        for first, last, beats, after in reader.execute(_SQL_GAPS).fetchall()
    )
    cursor = reader.execute(_SQL_CHAIN)
    while rows := cursor.fetchmany(_READ_CHUNK):
        for position, digest, stored in rows:
            while gaps and gaps[0][0] < position:
                _first, _last, beats, chain = gaps.pop(0)
                count += beats
            chain = _link(chain, digest)
            if stored != chain:
                # Primero se diagnostica la fila (huella o contrato); si está bien, lo que
                # falta o sobra es una fila: borrado o fila colada.
                raw, row_digest = reader.execute(_SQL_ROW_AT, (position,)).fetchone()
                _decode(bytes(raw), row_digest)
                raise JournalCorrupted("la cadena del journal no coincide")
            count += 1
    for _first, _last, beats, after in gaps:
        count, chain = count + beats, after
    if (count, chain) != expected:
        raise JournalCorrupted("la cadena del journal no coincide")


def _syncs_as_mark(event: GuardianEvent) -> bool:
    return priority_of(event.event_type) is Priority.P0 and event.event_type not in (
        DERIVED_EVENT_TYPES
    )


def _id_queries(conn: sqlite3.Connection) -> tuple[str, str]:
    """Las lecturas de ``event_id`` ocupados: con outbox, también los de las marcas."""
    if _has_outbox(conn):
        return _SQL_SEEN_EVENT_ID_OR_MARK, _SQL_PRESENT_IDS_OR_MARK
    return _SQL_SEEN_EVENT_ID, _SQL_PRESENT_IDS


def _has_outbox(conn: sqlite3.Connection) -> bool:
    return int(conn.execute(_SQL_SCHEMA_VERSION).fetchone()[0]) >= _outbox.OUTBOX_SINCE


def _mark_sync_ids(conn: sqlite3.Connection) -> dict[int, UUID]:
    return _outbox.mark_sync_ids(conn) if _has_outbox(conn) else {}


def _decode_row(raw: bytes, digest: str, event_id: str) -> GuardianEvent:
    event = _decode(raw, digest)
    if str(event.event_id) != event_id:
        raise JournalCorrupted("una fila no coincide con su evento")
    return event


def _decode(raw: bytes, digest: str) -> GuardianEvent:
    # La huella detecta un byte cambiado que deja JSON válido (integrity_check solo mira
    # la estructura de la base, no el contenido de las filas).
    if _sha256(raw) != digest:
        raise JournalCorrupted("una fila no coincide con su huella")
    try:
        return parse_event(raw)
    except ContractViolation:
        raise JournalCorrupted("una fila guardada no cumple el contrato") from None


def _verify_last_sequences(reader: sqlite3.Connection) -> None:
    # La cadena no ve que falte la cola si también se ajustó la cabeza (dos sentencias SQL,
    # sin calcular hashes): el último evento aceptado de cada dispositivo tiene que seguir
    # en algún lado (verificador del PR #3, N1).
    for _device, next_sequence, last in reader.execute(_SQL_LAST_KEPT):
        if last is None or int(last) + 1 != int(next_sequence):
            raise JournalCorrupted("falta el último evento aceptado de un dispositivo")


def _verify_gaps(reader: sqlite3.Connection) -> None:
    # Un tramo compactado no puede tapar filas que siguen en el journal, y lo que borró
    # tiene que ser exactamente lo que cuentan los resúmenes de latidos y las compactaciones.
    # Límite (ADR-0014 §11, R23, ADV-0005-51): la cadena no tiene clave y lo borrado no se
    # puede recalcular, así que quien escribe la base puede borrar cualquier fila, meterla en
    # un tramo y ajustar las cuentas sin calcular hashes. Esa garantía llega con la firma
    # del journal (MAC del Sprint 7); lo decide ian.
    gaps = int(reader.execute(_SQL_GAP_HEARTBEATS).fetchone()[0])
    summarized = int(reader.execute(_SQL_SUMMARIZED).fetchone()[0])
    logged = int(reader.execute(_SQL_COMPACTED_HEARTBEATS).fetchone()[0])
    covered = int(reader.execute(_SQL_ROWS_IN_GAPS).fetchone()[0])
    if covered or not gaps == summarized == logged:
        raise JournalCorrupted("los latidos compactados no coinciden con sus resúmenes")


def _read_journal(reader: sqlite3.Connection, device_id: str | None) -> Iterator[GuardianEvent]:
    _verify_chain(reader)
    _verify_last_sequences(reader)
    _verify_gaps(reader)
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
