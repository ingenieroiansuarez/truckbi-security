"""Store SQLite propio de la nube mock (SPRINT-04-PLAN §4.5).

No comparte código de escritura con el journal del edge. Guarda los eventos aceptados en su
forma canónica, por tenant; las anomalías de ingest (``event_id_reused``,
``sequence_reused``); y los nonces ya usados por dispositivo hasta que vencen (ADR-0018).
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Self, TypeVar
from uuid import UUID

from guardian_contracts import GuardianEvent, parse_event, serialize_event

__all__ = ["Anomaly", "CloudStore"]

_T = TypeVar("_T")

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS events ("
    " position INTEGER PRIMARY KEY,"
    " tenant_id TEXT NOT NULL,"
    " event_id TEXT NOT NULL,"
    " vehicle_id TEXT NOT NULL,"
    " device_id TEXT NOT NULL,"
    " boot_id TEXT NOT NULL,"
    " sequence INTEGER NOT NULL,"
    " event_type TEXT NOT NULL,"
    " canonical BLOB NOT NULL,"
    " UNIQUE (tenant_id, event_id)) STRICT",
    "CREATE INDEX IF NOT EXISTS events_by_sequence"
    " ON events (tenant_id, device_id, boot_id, sequence)",
    "CREATE TABLE IF NOT EXISTS anomalies ("
    " id INTEGER PRIMARY KEY,"
    " kind TEXT NOT NULL,"
    " tenant_id TEXT NOT NULL,"
    " device_id TEXT NOT NULL,"
    " event_id TEXT NOT NULL) STRICT",
    "CREATE TABLE IF NOT EXISTS incidents ("
    " tenant_id TEXT NOT NULL,"
    " incident_id TEXT NOT NULL,"
    " vehicle_id TEXT NOT NULL,"
    " kind TEXT NOT NULL,"
    " severity TEXT NOT NULL,"
    " security_state TEXT NOT NULL,"
    " PRIMARY KEY (tenant_id, vehicle_id, incident_id)) STRICT",
    "CREATE TABLE IF NOT EXISTS nonces ("
    " device_id TEXT NOT NULL,"
    " nonce TEXT NOT NULL,"
    " expires_at TEXT NOT NULL,"
    " PRIMARY KEY (device_id, nonce)) STRICT",
    # Monitor de latidos (SPRINT-04-PLAN §7.2): cuándo aceptó la nube el último latido de cada
    # dispositivo y qué dijo el de mayor secuencia. ``accepted_at`` es nulo en los latidos que
    # una base del PR A ya tenía: no guardó esa hora (S4B-04).
    "CREATE TABLE IF NOT EXISTS heartbeats ("
    " tenant_id TEXT NOT NULL,"
    " device_id TEXT NOT NULL,"
    " accepted_at TEXT,"
    " sequence INTEGER NOT NULL,"
    " canonical BLOB NOT NULL,"
    " PRIMARY KEY (tenant_id, device_id)) STRICT",
)

# Los latidos que la base ya tenía antes de esta tabla (ADV-0016-07). Con ``max()``, SQLite toma
# las demás columnas de la fila del máximo. Donde ya hay fila, no hace nada.
_BACKFILL = (
    "INSERT OR IGNORE INTO heartbeats (tenant_id, device_id, accepted_at, sequence, canonical)"
    " SELECT tenant_id, device_id, NULL, max(sequence), canonical FROM events"
    " WHERE event_type = 'device.heartbeat' GROUP BY tenant_id, device_id"
)


@dataclass(frozen=True, slots=True)
class Anomaly:
    kind: str
    event_id: UUID
    device_id: str


@dataclass(frozen=True, slots=True)
class Stored:
    """Lo que el ingest necesita saber de un evento ya guardado."""

    canonical: bytes
    event_type: str
    vehicle_id: str


@dataclass(frozen=True, slots=True)
class IncidentView:
    """Lo último que la nube aceptó de un incidente (V3-0013-01)."""

    vehicle_id: str
    kind: str
    severity: str
    security_state: str


@dataclass(frozen=True, slots=True)
class VehicleView:
    """Lo que la nube sabe de un vehículo, leído de una sola vez (SPRINT-04-PLAN §7.2)."""

    last_heartbeat_at: datetime | None
    reported: GuardianEvent | None
    incidents: tuple[tuple[str, IncidentView], ...]


class CloudStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._lock = threading.Lock()

    @classmethod
    def open(cls, path: Path) -> Self:
        conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        for statement in _SCHEMA:
            conn.execute(statement)
        conn.execute(_BACKFILL)
        return cls(conn)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ---------------------------------------------------------------- lectura

    def events(self) -> list[GuardianEvent]:
        """Los eventos aceptados, en orden de aceptación."""
        rows = self._locked(
            lambda c: c.execute("SELECT canonical FROM events ORDER BY position").fetchall()
        )
        return [parse_event(bytes(raw)) for (raw,) in rows]

    def anomalies(self) -> list[Anomaly]:
        rows = self._locked(
            lambda c: c.execute(
                "SELECT kind, event_id, device_id FROM anomalies ORDER BY id"
            ).fetchall()
        )
        return [Anomaly(str(k), UUID(str(e)), str(d)) for k, e, d in rows]

    def vehicle_view(self, tenant_id: str, vehicle_id: str, device_id: str) -> VehicleView:
        """Solo lectura: el último latido del dispositivo y los incidentes del vehículo, en
        orden de llegada."""

        def body(conn: sqlite3.Connection) -> VehicleView:
            beat = conn.execute(
                "SELECT accepted_at, canonical FROM heartbeats"
                " WHERE tenant_id = ? AND device_id = ?",
                (tenant_id, device_id),
            ).fetchone()
            rows = conn.execute(
                "SELECT incident_id, vehicle_id, kind, severity, security_state FROM incidents"
                " WHERE tenant_id = ? AND vehicle_id = ? ORDER BY rowid",
                (tenant_id, vehicle_id),
            ).fetchall()
            return VehicleView(
                None if beat is None or beat[0] is None else datetime.fromisoformat(beat[0]),
                None if beat is None else parse_event(bytes(beat[1])),
                tuple((str(r[0]), IncidentView(*(str(v) for v in r[1:]))) for r in rows),
            )

        return self._locked(body)

    # ---------------------------------------------------------------- nonces

    def spend_nonce(self, device_id: str, nonce: str, now: datetime, expires: datetime) -> bool:
        """Gasta el nonce del dispositivo. ``False`` si ya estaba usado y no venció."""

        def body(conn: sqlite3.Connection) -> bool:
            conn.execute("DELETE FROM nonces WHERE expires_at < ?", (_ts(now),))
            cursor = conn.execute(
                "INSERT OR IGNORE INTO nonces (device_id, nonce, expires_at) VALUES (?, ?, ?)",
                (device_id, nonce, _ts(expires)),
            )
            return bool(cursor.rowcount == 1)

        return self._transaction(body)

    # ---------------------------------------------------------------- ingest

    @contextmanager
    def batch(self, tenant_id: str) -> Iterator[Batch]:
        """Una transacción para un lote del tenant."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield Batch(self._conn, tenant_id)
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    # ---------------------------------------------------------------- interno

    def _locked(self, body: Callable[[sqlite3.Connection], _T]) -> _T:
        with self._lock:
            return body(self._conn)

    def _transaction(self, body: Callable[[sqlite3.Connection], _T]) -> _T:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                result = body(self._conn)
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")
            return result


class Batch:
    """Lecturas y escrituras de un lote, siempre dentro del tenant de la credencial."""

    def __init__(self, conn: sqlite3.Connection, tenant_id: str) -> None:
        self._conn = conn
        self._tenant = tenant_id

    def find(self, event_id: UUID) -> Stored | None:
        row = self._conn.execute(
            "SELECT canonical, event_type, vehicle_id FROM events"
            " WHERE tenant_id = ? AND event_id = ?",
            (self._tenant, str(event_id)),
        ).fetchone()
        return None if row is None else Stored(bytes(row[0]), str(row[1]), str(row[2]))

    def sequence_taken(self, event: GuardianEvent) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM events WHERE tenant_id = ? AND device_id = ? AND boot_id = ?"
            " AND sequence = ? LIMIT 1",
            (self._tenant, event.device_id, str(event.boot_id), event.sequence),
        ).fetchone()
        return row is not None

    def add(self, event: GuardianEvent) -> None:
        self._conn.execute(
            "INSERT INTO events (tenant_id, event_id, vehicle_id, device_id, boot_id, sequence,"
            " event_type, canonical) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                self._tenant,
                str(event.event_id),
                event.vehicle_id,
                event.device_id,
                str(event.boot_id),
                event.sequence,
                event.event_type,
                serialize_event(event),
            ),
        )

    def heartbeat(self, event: GuardianEvent, now: datetime) -> None:
        """La nube aceptó un latido en ``now``. Uno viejo que llega tarde renueva la hora,
        pero no pisa lo que dijo el de mayor secuencia."""
        self._conn.execute(
            "INSERT INTO heartbeats (tenant_id, device_id, accepted_at, sequence, canonical)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT (tenant_id, device_id) DO UPDATE SET"
            " accepted_at = excluded.accepted_at,"
            " canonical = iif(excluded.sequence > sequence, excluded.canonical, canonical),"
            " sequence = max(excluded.sequence, sequence)",
            (
                self._tenant,
                event.device_id,
                now.isoformat(),
                event.sequence,
                serialize_event(event),
            ),
        )

    def incident(self, vehicle_id: str, incident_id: str) -> IncidentView | None:
        """La vista del incidente, por vehículo: otro vehículo no puede ocupar su id
        (V4-0013-01)."""
        row = self._conn.execute(
            "SELECT vehicle_id, kind, severity, security_state FROM incidents"
            " WHERE tenant_id = ? AND vehicle_id = ? AND incident_id = ?",
            (self._tenant, vehicle_id, incident_id),
        ).fetchone()
        return None if row is None else IncidentView(*(str(v) for v in row))

    def put_incident(self, incident_id: str, view: IncidentView) -> None:
        self._conn.execute(
            "INSERT INTO incidents (tenant_id, incident_id, vehicle_id, kind, severity,"
            " security_state) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (tenant_id, vehicle_id, incident_id)"
            " DO UPDATE SET security_state = excluded.security_state",
            (
                self._tenant,
                incident_id,
                view.vehicle_id,
                view.kind,
                view.severity,
                view.security_state,
            ),
        )

    def anomaly(self, kind: str, event: GuardianEvent) -> None:
        self._conn.execute(
            "INSERT INTO anomalies (kind, tenant_id, device_id, event_id) VALUES (?, ?, ?, ?)",
            (kind, self._tenant, event.device_id, str(event.event_id)),
        )


def _ts(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S")
