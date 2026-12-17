"""Outbox transaccional del journal (migración 7, SPRINT-04-PLAN §4.2).

Cada fila que entra al journal deja su entrada ``pending`` en la misma transacción. El
cliente de sincronización lee los pendientes en orden de ``position`` y marca el ACK de la
nube (PROTOCOLO_EVENTOS §3). Sincronizar nunca borra el journal: el outbox solo guarda el
estado de envío de cada fila.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, NamedTuple, Protocol
from uuid import UUID, uuid5

__all__ = [
    "HOLD_CODES",
    "MIGRATION_SQL",
    "NS_CONFLICT_SYNC",
    "OUTBOX_SINCE",
    "OutboxItem",
    "OutboxState",
]

# Versión de la migración que crea el outbox: con migraciones recortadas (solo en tests)
# la tabla no existe y nada se escribe en ella.
OUTBOX_SINCE = 7

MIGRATION_SQL = """
        CREATE TABLE outbox (
            position INTEGER PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE,
            state TEXT NOT NULL
                CHECK (state IN ('pending', 'synced', 'held_invalid', 'held_version')),
            reason TEXT
        ) STRICT;
        CREATE INDEX outbox_by_state ON outbox (state, position);
        INSERT INTO outbox (position, event_id, state)
            SELECT position, event_id, 'pending' FROM journal ORDER BY position;
        CREATE TABLE outbox_marks (
            mark_id INTEGER PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE,
            state TEXT NOT NULL
                CHECK (state IN ('pending', 'synced', 'held_invalid', 'held_version')),
            reason TEXT
        ) STRICT;
        CREATE INDEX outbox_marks_by_state ON outbox_marks (state, mark_id);
        CREATE VIEW outbox_all AS
            SELECT event_id, state FROM outbox UNION ALL SELECT event_id, state FROM outbox_marks
        """

# ``event_id`` con que sale a la nube un P0 en conflicto que no puede salir con el suyo (ya lo
# usa otra fila: ``event_id_reused``), ``uuid5(NS_CONFLICT_SYNC, f"{event_id}:{mark_id}")``
# (ADV-0013-01/-54, decisión de ian del 2026-12-03, PROTOCOLO_EVENTOS §3.5).
NS_CONFLICT_SYNC = UUID("6f1d2c8a-3b47-5e90-8c2d-91a4e7b05f13")

# El patrón de ``schema_version`` del schema v1.
_VERSION = re.compile(r"1\.(0|[1-9][0-9]{0,2})")

# Código del ACK ``rejected`` de la nube → estado retenido (PROTOCOLO_EVENTOS §3.5).
HOLD_CODES = {"invalid": "held_invalid", "unsupported_version": "held_version"}
COMPACTED_UNSYNCED = "outbox_compacted_unsynced"
# Motivo con que la nube rechaza un derivado cuya fuente no tiene (PROTOCOLO_EVENTOS §3.5).
MISSING_SOURCE = "missing_source"
JOURNAL_CORRUPTED = "journal_corrupted"

_SQL_ENQUEUE_LAST = (
    "INSERT INTO outbox (position, event_id, state) "
    "SELECT position, event_id, 'pending' FROM journal WHERE position = last_insert_rowid()"
)
# Un derivado que cita una fuente retenida por versión espera ``pending`` sin salir: la nube
# no tiene esa fuente y lo rechazaría ``missing_source`` (ADV-0013-02). Una fila que no es
# JSON no se mira (``json_each`` fallaría): sale a ``outbox_batch``, que la retiene como
# ``journal_corrupted`` (V-0013-01).
_SQL_PENDING = (
    "SELECT o.position, o.event_id, j.raw, j.raw_sha256 FROM outbox AS o "
    "JOIN journal AS j ON j.position = o.position "
    "WHERE o.state = 'pending' "
    "AND CASE WHEN json_valid(CAST(j.raw AS TEXT)) THEN NOT EXISTS ("
    "SELECT 1 FROM json_each(CAST(j.raw AS TEXT), '$.payload.source_event_ids')"
    " AS r JOIN outbox_all AS h ON h.event_id = r.value WHERE h.state = 'held_version') "
    "ELSE 1 END "
    "AND CASE WHEN json_valid(CAST(j.raw AS TEXT)) THEN NOT EXISTS ("
    "SELECT 1 FROM json_each(CAST(j.raw AS TEXT), '$.payload.cause_event_ids')"
    " AS r JOIN outbox_all AS h ON h.event_id = r.value WHERE h.state = 'held_version') "
    "ELSE 1 END "
    "ORDER BY o.position LIMIT ?"
)
# Las filas del journal (``outbox``) y los P0 en conflicto (``outbox_marks``) cambian juntas.
_SQL_MARK_SYNCED = (
    "UPDATE outbox SET state = 'synced', reason = NULL "
    "WHERE event_id IN (SELECT value FROM json_each(?)) AND state = 'pending'",
    "UPDATE outbox_marks SET state = 'synced', reason = NULL "
    "WHERE event_id IN (SELECT value FROM json_each(?)) AND state = 'pending'",
)
_SQL_HOLD = (
    "UPDATE outbox SET state = ?, reason = ? WHERE event_id = ? AND state = 'pending'",
    "UPDATE outbox_marks SET state = ?, reason = ? WHERE event_id = ? AND state = 'pending'",
)
_SQL_ID_TAKEN = (
    "SELECT 1 FROM journal WHERE event_id = :id "
    "UNION ALL SELECT 1 FROM inbox WHERE event_id = :id "
    "UNION ALL SELECT 1 FROM outbox_marks WHERE event_id = :id"
)
_SQL_ENQUEUE_MARK = (
    "INSERT OR IGNORE INTO outbox_marks (mark_id, event_id, state) VALUES (?, ?, 'pending')"
)
_SQL_PENDING_MARKS = (
    "SELECT m.mark_id, m.event_id, a.after_position, a.event_id, a.raw, a.raw_sha256 "
    "FROM outbox_marks AS m JOIN anomalies AS a ON a.id = m.mark_id "
    "WHERE m.state = 'pending' ORDER BY m.mark_id LIMIT ?"
)
_SQL_MARK_SYNC_IDS = "SELECT mark_id, event_id FROM outbox_marks"
_SQL_HELD_VERSION_MARKS = (
    "SELECT m.mark_id, a.raw FROM outbox_marks AS m JOIN anomalies AS a ON a.id = m.mark_id "
    "WHERE m.state = 'held_version' ORDER BY m.mark_id"
)
_SQL_RELEASE_MARK = (
    "UPDATE outbox_marks SET state = 'pending', reason = NULL "
    "WHERE mark_id = ? AND state = 'held_version'"
)
_SQL_COUNTS_MARKS = "SELECT state, count(*) FROM outbox_marks GROUP BY state"
_SQL_OLDEST_MARK = (
    "SELECT min(a.after_position) FROM outbox_marks AS m JOIN anomalies AS a ON a.id = m.mark_id "
    "WHERE m.state = 'pending'"
)
_SQL_WAITS_FOR_VERSION = (
    "SELECT 1 FROM outbox AS o JOIN journal AS j ON j.position = o.position "
    "WHERE o.event_id = ? AND CASE WHEN json_valid(CAST(j.raw AS TEXT)) THEN ("
    "EXISTS (SELECT 1 FROM json_each(CAST(j.raw AS TEXT), '$.payload.source_event_ids')"
    " AS r JOIN outbox_all AS h ON h.event_id = r.value WHERE h.state = 'held_version') "
    "OR EXISTS (SELECT 1 FROM json_each(CAST(j.raw AS TEXT), '$.payload.cause_event_ids')"
    " AS r JOIN outbox_all AS h ON h.event_id = r.value WHERE h.state = 'held_version')) "
    "ELSE 0 END"
)
_SQL_HELD_VERSION = (
    "SELECT o.position, j.raw FROM outbox AS o JOIN journal AS j ON j.position = o.position "
    "WHERE o.state = 'held_version' ORDER BY o.position"
)
_SQL_RELEASE = (
    "UPDATE outbox SET state = 'pending', reason = NULL "
    "WHERE position = ? AND state = 'held_version'"
)
_SQL_COUNTS = "SELECT state, count(*) FROM outbox GROUP BY state"
_SQL_OLDEST = "SELECT min(position) FROM outbox WHERE state = 'pending'"
_SQL_DROP = "DELETE FROM outbox WHERE position = ? RETURNING state"
_SQL_TOTAL = "SELECT coalesce(max(value), 0) FROM totals WHERE name = ?"
_SQL_ADD_TOTAL = (
    "INSERT INTO totals (name, value) VALUES (?, 1) "
    "ON CONFLICT (name) DO UPDATE SET value = value + 1"
)


class Connection(Protocol):
    def execute(self, sql: str, parameters: Any = ..., /) -> Any: ...


class OutboxItem(NamedTuple):
    """Un evento pendiente de sincronizar: su ``position`` en el journal, su ``event_id`` y
    los bytes guardados, tal como se suben a la nube. Es una tupla para que el cliente la
    desarme sin leer el atributo ``raw`` (INV-01: ese nombre delata un búfer de archivo)."""

    position: int
    event_id: UUID
    raw: bytes


@dataclass(frozen=True, slots=True)
class OutboxState:
    """Conteo del outbox por estado, el ``position`` del pendiente más viejo (o ``None``) y
    cuántos latidos se compactaron sin sincronizar (SPRINT-04-PLAN §2)."""

    pending: int
    synced: int
    held_invalid: int
    held_version: int
    oldest_pending: int | None
    compacted_unsynced: int


def enqueue_last(conn: Connection) -> None:
    """La entrada ``pending`` de la fila del journal recién insertada (misma transacción)."""
    conn.execute(_SQL_ENQUEUE_LAST)


def pending_rows(conn: Connection, limit: int) -> list[tuple[int, str, bytes, str]]:
    """Los pendientes más viejos, con los bytes y la huella de su fila del journal. Un ``raw``
    que no es BLOB (cabecera del registro dañada) vuelve vacío: no pasa su huella y la fila
    queda retenida como cualquier otra dañada (V3-0013-03)."""
    return [
        (int(p), str(e), raw if isinstance(raw, bytes) else b"", str(digest))
        for p, e, raw, digest in conn.execute(_SQL_PENDING, (limit,)).fetchall()
    ]


def enqueue_mark(conn: Connection, mark_id: int, event_id: UUID, kind: str) -> UUID:
    """La entrada ``pending`` de un P0 en conflicto (misma transacción que su anomalía). Sale
    con su ``event_id`` si nadie más lo usa; si no (``event_id_reused``, o una fila del journal,
    del inbox o de otra marca ya lo tiene), con ``uuid5(NS_CONFLICT_SYNC, "{id}:{mark}")``.
    Devuelve el ``event_id`` con que sale."""
    sync_id = event_id
    if not own_id_is_free(conn, event_id, kind):
        sync_id = uuid5(NS_CONFLICT_SYNC, f"{event_id}:{mark_id}")
    conn.execute(_SQL_ENQUEUE_MARK, (mark_id, str(sync_id)))
    return sync_id


def own_id_is_free(conn: Connection, event_id: UUID, kind: str) -> bool:
    """¿El P0 en conflicto puede salir con su propio ``event_id``? No si reusa uno
    (``event_id_reused``) o si ya lo tiene una fila del journal, del inbox u otra marca."""
    return (
        kind == "sequence_reused"
        and conn.execute(_SQL_ID_TAKEN, {"id": str(event_id)}).fetchone() is None
    )


def pending_marks(conn: Connection, limit: int) -> list[tuple[int, str, int, str, bytes, str]]:
    """Los P0 en conflicto pendientes, en orden de detección: ``(mark_id, sync_id,
    after_position, event_id original, raw, huella)``."""
    return [
        (int(m), str(s), int(p), str(e), raw if isinstance(raw, bytes) else b"", str(d))
        for m, s, p, e, raw, d in conn.execute(_SQL_PENDING_MARKS, (limit,)).fetchall()
    ]


def mark_sync_ids(conn: Connection) -> dict[int, UUID]:
    """``mark_id`` → ``event_id`` con que ese P0 en conflicto sale a la nube."""
    return {int(m): UUID(str(e)) for m, e in conn.execute(_SQL_MARK_SYNC_IDS).fetchall()}


def mark_synced(conn: Connection, event_ids: Iterable[UUID]) -> None:
    ids = [str(e) for e in event_ids]
    if ids:
        for sql in _SQL_MARK_SYNCED:
            conn.execute(sql, (json.dumps(ids),))


def hold(conn: Connection, event_id: UUID, reason: str, code: str) -> None:
    if code == "invalid" and reason == MISSING_SOURCE and _waits_for_version(conn, event_id):
        # La fuente que la nube no encuentra está retenida por versión (en el mismo lote):
        # el derivado sigue ``pending`` y no sale hasta que ``release_version`` la suelte
        # (ADV-0013-02, PROTOCOLO_EVENTOS §3.5).
        return
    for sql in _SQL_HOLD:
        conn.execute(sql, (HOLD_CODES[code], reason, str(event_id)))


def _waits_for_version(conn: Connection, event_id: UUID) -> bool:
    return conn.execute(_SQL_WAITS_FOR_VERSION, (str(event_id),)).fetchone() is not None


def release_version(conn: Connection, max_minor: int) -> None:
    for position, raw in conn.execute(_SQL_HELD_VERSION).fetchall():
        if schema_minor(bytes(raw)) <= max_minor:
            conn.execute(_SQL_RELEASE, (int(position),))
    for mark_id, raw in conn.execute(_SQL_HELD_VERSION_MARKS).fetchall():
        if schema_minor(bytes(raw)) <= max_minor:
            conn.execute(_SQL_RELEASE_MARK, (int(mark_id),))


def schema_minor(raw: bytes) -> int:
    """La parte menor del ``schema_version`` guardado (``"1.N"`` → ``N``)."""
    return parse_minor(str(json.loads(raw)["schema_version"]))


def parse_minor(version: str) -> int:
    """``"1.N"`` → ``N``, con el patrón del schema (sin ceros a la izquierda ni más de tres
    cifras); se comparan como número (``1.10`` > ``1.9``). Otro texto es ``ValueError``."""
    if not isinstance(version, str):
        raise TypeError("la versión de schema debe ser texto")
    match = _VERSION.fullmatch(version)
    if match is None:
        raise ValueError("la versión de schema debe ser 1.N")
    return int(match.group(1))


def state(conn: Connection) -> OutboxState:
    counts: dict[str, int] = {}
    for sql in (_SQL_COUNTS, _SQL_COUNTS_MARKS):
        for s, n in conn.execute(sql).fetchall():
            counts[str(s)] = counts.get(str(s), 0) + int(n)
    oldest = min(
        (
            int(o)
            for o in (conn.execute(q).fetchone()[0] for q in (_SQL_OLDEST, _SQL_OLDEST_MARK))
            if o is not None
        ),
        default=None,
    )
    compacted = int(conn.execute(_SQL_TOTAL, (COMPACTED_UNSYNCED,)).fetchone()[0])
    return OutboxState(
        pending=counts.get("pending", 0),
        synced=counts.get("synced", 0),
        held_invalid=counts.get("held_invalid", 0),
        held_version=counts.get("held_version", 0),
        oldest_pending=oldest,
        compacted_unsynced=compacted,
    )


def drop(conn: Connection, position: int) -> None:
    """Quita la entrada de una fila que la compactación borra; un latido que no llegó a la
    nube se cuenta (SPRINT-04-PLAN §2)."""
    row = conn.execute(_SQL_DROP, (position,)).fetchone()
    if row is not None and str(row[0]) != "synced":
        conn.execute(_SQL_ADD_TOTAL, (COMPACTED_UNSYNCED,))


def hold_corrupted(conn: Connection, event_ids: Iterable[str]) -> int:
    """Retiene las entradas de filas del journal que no pasan su huella o su contrato.
    Devuelve cuántas cambió: un índice desfasado puede devolver una ya retenida (V4-0013-02)."""
    return sum(
        int(conn.execute(sql, ("held_invalid", JOURNAL_CORRUPTED, e)).rowcount)
        for e in event_ids
        for sql in _SQL_HOLD
    )
