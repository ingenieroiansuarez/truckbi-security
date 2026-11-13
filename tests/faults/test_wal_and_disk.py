"""L4 (G11): WAL truncado, base corrupta y disco lleno con SQLite real en disco."""

from __future__ import annotations

import contextlib
import random
import signal
import sqlite3
import subprocess
import sys
from pathlib import Path
from uuid import UUID

import pytest

from _support.events import make_event
from guardian_adapters.sqlite_store import (
    JournalCorrupted,
    ReceiptStatus,
    SqliteEventStore,
    StorageFull,
)

CHILD = Path(__file__).resolve().parents[1] / "_support" / "crash_child.py"
BOOT = UUID(int=7, version=4)


def _write_and_die(db: Path, count: int) -> None:
    result = subprocess.run(
        [sys.executable, str(CHILD), str(db), str(count + 10), "1", "--suicide-after", str(count)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == -signal.SIGKILL, result.stderr[-2000:]
    assert result.stdout.count("ACK ") == count


@pytest.mark.parametrize("seed", range(8))
def test_truncated_wal_leaves_a_consistent_prefix(tmp_path: Path, seed: int) -> None:
    db = tmp_path / "journal.sqlite3"
    _write_and_die(db, 40)
    wal = db.with_name(db.name + "-wal")
    size = wal.stat().st_size
    assert size > 0, "el WAL quedó vacío: el escenario no prueba nada"
    cut = random.Random(seed).randrange(0, size)  # noqa: S311 - azar reproducible, no cripto
    with wal.open("r+b") as handle:
        handle.truncate(cut)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.process_inbox()
        sequences = [e.sequence for e in store.replay()]
        # Un WAL truncado puede perder las últimas transacciones confirmadas (falla de
        # medio, no de proceso: ADR-0003, F2-03), pero nunca deja huecos, duplicados ni
        # bytes a medias, y el store sigue aceptando eventos donde quedó.
        assert sequences == list(range(len(sequences)))
        nxt = store.next_sequence("sim-device-01")
        assert nxt >= len(sequences)
        assert store.receive(make_event(nxt)).status is ReceiptStatus.ACCEPTED


def test_wal_intact_after_kill_loses_nothing(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    _write_and_die(db, 25)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.process_inbox()
        assert [e.sequence for e in store.replay()] == list(range(25))


def test_corrupted_page_is_detected_at_open(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(s) for s in range(300)])
        store.process_inbox()
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    data = bytearray(db.read_bytes())
    page = 4096
    assert len(data) > 4 * page
    # Se pisa la cabecera de b-tree de la página 3: integrity_check lo ve al abrir.
    for i in range(2 * page, 2 * page + 12):
        data[i] = 0xA5
    db.write_bytes(bytes(data))
    with pytest.raises(JournalCorrupted):
        SqliteEventStore.open(db, boot_id=BOOT)


def test_flipped_byte_inside_an_event_is_detected_at_replay(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0, payload={"link": "gnss"}))
        store.process_inbox()
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    data = db.read_bytes()
    # El JSON sigue siendo válido y cumple el schema: solo la huella lo delata.
    marker = b'"tenant_id":"sim-tenant"'
    assert data.count(marker) == 1
    db.write_bytes(data.replace(marker, b'"tenant_id":"sim-tenanu"'))
    with SqliteEventStore.open(db, boot_id=UUID(int=9, version=4)) as store:
        replay = store.replay()
        with pytest.raises(JournalCorrupted):
            list(replay)


def test_disk_full_never_acks_and_recovers(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(s) for s in range(10)])
        conn = store._live()
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        conn.execute(f"PRAGMA max_page_count = {pages + 1}")
        acked = 10
        full = False
        for seq in range(10, 10_000):
            try:
                store.receive(make_event(seq))
            except StorageFull:
                full = True
                break
            acked += 1
        assert full, "nunca se llenó: el test no prueba nada"
        with contextlib.suppress(StorageFull):
            store.process_inbox()  # mover también necesita páginas; puede fallar
    with SqliteEventStore.open(db, boot_id=UUID(int=8, version=4)) as store:
        store.process_inbox()
        sequences = [e.sequence for e in store.replay()]
        assert sequences == list(range(acked)), "un evento con ACK se perdió o uno sin ACK entró"
        assert store.receive(make_event(acked)).status is ReceiptStatus.ACCEPTED
