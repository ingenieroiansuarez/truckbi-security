"""L2: fuente simulada → pipeline → inbox → journal en SQLite real en disco; reinicio y
migración de versión N a N+1 sobre un archivo real (ROADMAP Sprint 2, integración)."""

from __future__ import annotations

import stat
import subprocess
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest

from guardian_adapters import sqlite_store
from guardian_adapters.simulated import SIMULATION_IDENTITY, SimulatedSensorSource
from guardian_adapters.sqlite_store import MIGRATIONS, ReceiptStatus, SqliteEventStore
from guardian_contracts import GuardianEvent, serialize_event
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_edge.ingest import IngestPipeline


def _source(ids: DeterministicIdGenerator, first_sequence: int = 0) -> SimulatedSensorSource:
    clock: VirtualClock[int] = VirtualClock(datetime(2026, 1, 1, tzinfo=UTC))
    return SimulatedSensorSource(SIMULATION_IDENTITY, clock, ids, first_sequence=first_sequence)


def test_source_pipeline_journal_and_restart_continue_the_sequence(tmp_path: Path) -> None:
    db = tmp_path / "edge" / "journal.sqlite3"
    ids = DeterministicIdGenerator(5)
    source = _source(ids)
    with SqliteEventStore.open(db, boot_id=source.boot_id) as store:
        pipeline = IngestPipeline(store, capacity=16, batch_size=4)
        pipeline.start()
        sent = [source.emit("door.opened", {"door": "cargo", "sensor_id": "door-cargo-1"})]
        sent += [source.emit("connectivity.gnss_lost", {"link": "gnss"}) for _ in range(9)]
        for event in sent:
            assert pipeline.offer(event)
        pipeline.stop()
        assert pipeline.persisted == 10
    # Reinicio: la fuente nueva sigue la secuencia persistida con otro ``boot_id``.
    with SqliteEventStore.open(db, boot_id=ids.next_uuid()) as store:
        resumed = _source(ids, first_sequence=store.next_sequence(SIMULATION_IDENTITY.device_id))
        later = resumed.emit("door.closed", {"door": "cargo", "sensor_id": "door-cargo-1"})
        assert later.sequence == 10
        assert store.receive(later).status is ReceiptStatus.ACCEPTED
        store.process_inbox()
        journal = list(store.replay())
    assert journal == [*sent, later]
    assert journal[-1].boot_id != journal[0].boot_id


def _receive_as_v1(store: SqliteEventStore, event: GuardianEvent) -> None:
    raw = serialize_event(event)
    conn = store._live()
    conn.execute(
        "INSERT INTO inbox (event_id, device_id, device_epoch, sequence, raw, raw_sha256) "
        "VALUES (?, ?, 0, ?, ?, ?)",
        (str(event.event_id), event.device_id, event.sequence, raw, sha256(raw).hexdigest()),
    )
    conn.execute(
        "INSERT INTO devices (device_id, device_epoch, next_sequence) VALUES (?, 0, ?)",
        (event.device_id, event.sequence + 1),
    )


def test_migration_from_n_to_n_plus_one_on_a_real_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "journal.sqlite3"
    ids = DeterministicIdGenerator(6)
    source = _source(ids)
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS[:1])
    with SqliteEventStore.open(db, boot_id=source.boot_id) as store:
        # Con la versión 1 solo existen inbox, journal, devices y boots: el evento queda
        # en el inbox (mover al journal usa tablas de la migración 3). Se escribe como lo
        # hacía ``receive`` con esa versión: el ``receive`` de hoy usa tablas de la 4.
        _receive_as_v1(store, source.emit("connectivity.gnss_lost", {"link": "gnss"}))
        assert store.schema_version() == 1
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS)
    with SqliteEventStore.open(db, boot_id=ids.next_uuid()) as store:
        assert store.schema_version() == len(MIGRATIONS)
        assert store.process_inbox() == 1
        assert [e.sequence for e in store.replay()] == [0]
        assert store.anomalies() == []


def test_second_process_cannot_take_the_writer(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    ids = DeterministicIdGenerator(7)
    code = (
        "import sys; from pathlib import Path; from uuid import UUID\n"
        "from guardian_adapters.sqlite_store import SqliteEventStore, StoreLocked\n"
        "try:\n"
        "    SqliteEventStore.open(Path(sys.argv[1]), boot_id=UUID(int=3, version=4))\n"
        "except StoreLocked:\n"
        "    sys.exit(7)\n"
    )
    with SqliteEventStore.open(db, boot_id=ids.next_uuid()):
        result = subprocess.run([sys.executable, "-c", code, str(db)], check=False)
        assert result.returncode == 7
    result = subprocess.run([sys.executable, "-c", code, str(db)], check=False)
    assert result.returncode == 0


def test_files_are_private_even_with_a_permissive_umask(tmp_path: Path) -> None:
    db = tmp_path / "data" / "journal.sqlite3"
    code = (
        "import os, sys; from pathlib import Path; from uuid import UUID\n"
        "os.umask(0)\n"
        "from guardian_adapters.sqlite_store import SqliteEventStore\n"
        "from guardian_contracts import validate_event\n"
        "s = SqliteEventStore.open(Path(sys.argv[1]), boot_id=UUID(int=4, version=4))\n"
        "s.close()\n"
    )
    subprocess.run([sys.executable, "-c", code, str(db)], check=True)
    for path in (db, db.with_name(db.name + ".writer")):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path
    assert stat.S_IMODE(db.parent.stat().st_mode) == 0o700
