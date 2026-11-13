"""L1: casos que el mutation testing (G08) mostró sin verificar en ``guardian_adapters``."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from _support.events import BOOT, event_id, make_event
from guardian_adapters import sqlite_store
from guardian_adapters.simulated import (
    SIMULATION_IDENTITY,
    SimulatedPortInputs,
    SimulatedSensorSource,
)
from guardian_adapters.sqlite_store import (
    JournalCorrupted,
    ReceiptStatus,
    SqliteEventStore,
    StorageFull,
    StoreError,
    StoreLocked,
)
from guardian_contracts import ContractViolation
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator

T0 = datetime(2026, 1, 1, tzinfo=UTC)
CONFIG = {"config_version": 1, "sha256": "a" * 64, "signed_by": "key-sim"}


def _sqlite_error(code: int | None) -> sqlite3.Error:
    exc = sqlite3.OperationalError("simulado")
    if code is not None:
        exc.sqlite_errorcode = code  # type: ignore[attr-defined]
    return exc


@pytest.mark.parametrize(
    ("code", "kind", "message"),
    [
        (sqlite3.SQLITE_FULL, StorageFull, "sin espacio: la operación no quedó confirmada"),
        (sqlite3.SQLITE_BUSY, StoreLocked, "la base está tomada por otro escritor"),
        (sqlite3.SQLITE_LOCKED, StoreLocked, "la base está tomada por otro escritor"),
        (sqlite3.SQLITE_CORRUPT, JournalCorrupted, "la base está corrupta"),
        (sqlite3.SQLITE_NOTADB, JournalCorrupted, "la base está corrupta"),
        (sqlite3.SQLITE_IOERR, StoreError, "error de SQLite: OperationalError"),
        (None, StoreError, "error de SQLite: OperationalError"),
    ],
)
def test_translate_maps_codes_to_exact_errors(
    code: int | None, kind: type[StoreError], message: str
) -> None:
    error = sqlite_store._translate(_sqlite_error(code))
    assert type(error) is kind
    assert str(error) == message


def test_anomaly_records_the_boot_that_saw_it(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0, eid=7))
        assert store.receive(make_event(0, eid=8)).status is ReceiptStatus.CONFLICT
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT kind, event_id, boot_id FROM anomalies").fetchall()
    finally:
        conn.close()
    assert rows == [("sequence_reused", str(event_id(8)), str(BOOT))]


def _sources() -> tuple[SimulatedSensorSource, SimulatedPortInputs]:
    clock: VirtualClock[int] = VirtualClock(T0)
    sensors = SimulatedSensorSource(SIMULATION_IDENTITY, clock, DeterministicIdGenerator(1))
    return sensors, SimulatedPortInputs(sensors)


def test_port_inputs_pass_source_and_correlation() -> None:
    _, ports = _sources()
    link = UUID("00000000-0000-4000-8000-0000000000c1")
    event = ports.emit("config.applied", CONFIG, source="edge", correlation_id=link)
    assert event.source == "edge"
    assert event.correlation_id == link


@pytest.mark.parametrize(
    ("emit", "message"),
    [
        (
            lambda s, _p: s.emit("incident.created", {}),
            "un evento derivado no puede venir de una fuente de entrada",
        ),
        (lambda s, _p: s.emit("no.existe", {}), "tipo de evento desconocido"),
        (
            lambda _s, p: p.emit("connectivity.gnss_lost", {"link": "gnss"}),
            "este tipo no puede venir del puerto",
        ),
    ],
)
def test_stamp_errors_point_to_event_type(emit: object, message: str) -> None:
    sensors, ports = _sources()
    with pytest.raises(ContractViolation) as exc:
        emit(sensors, ports)  # type: ignore[operator]
    ((path, text),) = [(i.path, i.message) for i in exc.value.issues]
    assert path == "$.event_type"
    assert text.startswith(message)


def test_first_sequence_error_is_exact() -> None:
    clock: VirtualClock[int] = VirtualClock(T0)
    with pytest.raises(ValueError, match=r"^first_sequence debe ser un entero >= 0$"):
        SimulatedSensorSource(
            SIMULATION_IDENTITY, clock, DeterministicIdGenerator(1), first_sequence=-1
        )


def test_store_connection_zeroes_deleted_content(tmp_path: Path) -> None:
    with SqliteEventStore.open(tmp_path / "journal.sqlite3", boot_id=BOOT) as store:
        assert store._live().execute("PRAGMA secure_delete").fetchone() == (1,)
        assert store._live().execute("PRAGMA trusted_schema").fetchone() == (0,)
        assert store._live().execute("PRAGMA synchronous").fetchone() == (2,)  # FULL
