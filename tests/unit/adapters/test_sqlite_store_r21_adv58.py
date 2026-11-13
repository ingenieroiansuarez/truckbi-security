"""L1: candado por inodo (R21) y evidencia de P0 en conflicto (ADV-0003-58), autor.

Decisión de ian (2026-11-13): la fuente sigue numerando (ADR-0011); un P0 que recibe
``CONFLICT`` no entra al journal pero sale completo por ``p0_conflicts`` para el reducer.
R21 se cierra con ``flock`` sobre el inodo de la base. SQLite real.
"""

from __future__ import annotations

import fcntl
import os
import shutil
import sqlite3
from pathlib import Path
from uuid import UUID

import pytest

from _support.events import BOOT, make_event
from guardian_adapters import sqlite_store
from guardian_adapters.sqlite_store import (
    ANOMALY_FULL_LIMIT,
    PriorityEvidence,
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
    StoreLocked,
    UnsafePath,
)

OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000c3")
PANIC = {"input_id": "panic-1", "mode": "silent"}


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


def _panic(sequence: int, eid: int) -> object:
    return make_event(sequence, eid=eid, event_type="panic.pressed", payload=PANIC)


# ---------- ADV-0003-58: evidencia de P0 en conflicto ----------


def test_store_without_conflicts_has_no_evidence(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        assert store.p0_conflicts() == PriorityEvidence((), 0)


def test_panic_with_a_taken_sequence_is_returned_as_evidence(db: Path) -> None:
    panic = _panic(0, 900)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        assert store.receive(panic).status is ReceiptStatus.CONFLICT  # type: ignore[arg-type]
        store.process_inbox()
        assert [e.event_type for e in store.replay()] == ["connectivity.gnss_lost"]
        assert store.p0_conflicts() == PriorityEvidence((panic,), 0)  # type: ignore[arg-type]


def test_panic_with_a_reused_event_id_is_evidence_too(db: Path) -> None:
    first = make_event(0, eid=7)
    panic = _panic(1, 7)  # mismo ``event_id``, otro contenido
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(first)
        assert store.receive(panic).status is ReceiptStatus.CONFLICT  # type: ignore[arg-type]
        assert store.p0_conflicts().events == (panic,)


def test_non_p0_conflicts_are_not_evidence(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(make_event(0, eid=500))
        assert len(store.anomalies()) == 1
        assert store.p0_conflicts() == PriorityEvidence((), 0)


def test_evidence_keeps_detection_order_and_survives_reopening(db: Path) -> None:
    panics = [_panic(0, 900 + n) for n in range(3)]
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        for panic in panics:
            store.receive(panic)  # type: ignore[arg-type]
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        assert store.p0_conflicts().events == tuple(panics)


def test_p0_evidence_is_never_capped(db: Path) -> None:
    count = ANOMALY_FULL_LIMIT + 10
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        for n in range(count):
            store.receive(_panic(0, 2_000 + n))  # type: ignore[arg-type]
        assert len(store.p0_conflicts().events) == count
        assert store.anomaly_overflow() == 0


@pytest.mark.parametrize("damage", ["raw", "digest", "contract"])
def test_damaged_anomaly_is_counted_and_does_not_hide_the_rest(db: Path, damage: str) -> None:
    good = _panic(0, 901)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        store.receive(good)  # type: ignore[arg-type]
    conn = sqlite3.connect(db)
    first = "(SELECT min(id) FROM anomalies)"
    if damage == "raw":
        conn.execute(f"UPDATE anomalies SET raw = X'00' WHERE id = {first}")  # noqa: S608
    elif damage == "digest":
        conn.execute(f"UPDATE anomalies SET raw_sha256 = 'x' WHERE id = {first}")  # noqa: S608
    else:
        raw = b'{"no": "es un evento"}'
        digest = sqlite_store._sha256(raw)
        conn.execute(
            f"UPDATE anomalies SET raw = ?, raw_sha256 = ? WHERE id = {first}",  # noqa: S608
            (raw, digest),
        )
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        assert store.p0_conflicts() == PriorityEvidence((good,), 1)  # type: ignore[arg-type]


def test_evidence_on_a_closed_store_raises(db: Path) -> None:
    store = SqliteEventStore.open(db, boot_id=BOOT)
    store.close()
    with pytest.raises(StoreError, match="cerrado"):
        store.p0_conflicts()


# ---------- R21: candado por inodo ----------


def test_hard_link_alias_with_a_live_writer_hits_the_inode_lock(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        alias = db.with_name("alias.sqlite3")
        os.link(db, alias)
        # Con WAL propio (copiado) el alias pasa la regla de enlaces; el inodo lo frena.
        shutil.copyfile(db.with_name(db.name + "-wal"), alias.with_name(alias.name + "-wal"))
        with pytest.raises((StoreLocked, UnsafePath)):
            SqliteEventStore.open(alias, boot_id=OTHER_BOOT)


def test_inode_lock_blocks_a_second_writer_by_any_name(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT):
        db.parent.joinpath("journal.sqlite3.writer").unlink()  # sin el candado por nombre
        with pytest.raises(StoreLocked, match="misma base"):
            SqliteEventStore.open(db, boot_id=OTHER_BOOT)


def test_inode_lock_is_released_on_close(db: Path) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()
    with db.open("rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)  # no lanza: nadie lo tiene


def test_inode_lock_is_released_when_the_store_dies(db: Path) -> None:
    def hook(point: str) -> None:
        raise RuntimeError(point)

    store = SqliteEventStore.open(db, boot_id=BOOT, fault_hook=hook)
    with pytest.raises(RuntimeError):
        store.receive(make_event(0))
    SqliteEventStore.open(db, boot_id=OTHER_BOOT).close()


def test_inode_lock_error_other_than_busy_is_a_store_error(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> None:
        raise OSError("ENOLCK")

    monkeypatch.setattr(sqlite_store.fcntl, "flock", broken)
    with pytest.raises(StoreError, match="candado de la base") as caught:
        SqliteEventStore.open(db, boot_id=BOOT)
    assert type(caught.value) is StoreError
    monkeypatch.undo()
    SqliteEventStore.open(db, boot_id=BOOT).close()  # el descriptor se cerró


def test_inode_lock_is_released_when_the_writer_lock_fails(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def busy(_: Path) -> object:
        raise StoreLocked("ya hay otro escritor abierto")

    monkeypatch.setattr(sqlite_store, "_take_writer_lock", busy)
    with pytest.raises(StoreLocked):
        SqliteEventStore.open(db, boot_id=BOOT)
    monkeypatch.undo()
    SqliteEventStore.open(db, boot_id=BOOT).close()


def test_inode_lock_is_released_when_opening_fails(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> object:
        raise StoreError("falla al abrir")

    monkeypatch.setattr(sqlite_store, "_open_main", broken)
    with pytest.raises(StoreError, match="falla al abrir"):
        SqliteEventStore.open(db, boot_id=BOOT)
    monkeypatch.undo()
    SqliteEventStore.open(db, boot_id=BOOT).close()


# ---------- R21: dos nombres con WAL ----------


def _crashed_with_wal(db: Path) -> Path:
    """Base con WAL con datos, como tras un kill -9 (el WAL se copia antes de cerrar)."""
    wal = db.with_name(db.name + "-wal")
    keep = db.with_name("wal.copy")
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        shutil.copyfile(wal, keep)
    shutil.copyfile(keep, wal)
    keep.unlink()
    return wal


def test_two_names_with_wal_are_rejected_by_either_name(db: Path) -> None:
    wal = _crashed_with_wal(db)
    alias = db.with_name("alias.sqlite3")
    os.link(db, alias)
    shutil.copyfile(wal, alias.with_name(alias.name + "-wal"))
    for name in (alias, db):
        with pytest.raises(UnsafePath, match="dos nombres"):
            SqliteEventStore.open(name, boot_id=OTHER_BOOT)


def test_other_names_without_wal_or_other_files_do_not_block(db: Path) -> None:
    _crashed_with_wal(db)
    os.link(db, db.with_name("alias.sqlite3"))  # sin WAL
    db.with_name("otra.sqlite3").write_bytes(b"")  # otro inodo
    db.with_name("otra.sqlite3-wal").write_bytes(b"x")
    db.with_name("vacio.sqlite3-wal").write_bytes(b"")
    db.with_name("sub").mkdir(mode=0o700)  # no es archivo
    db.with_name("enlace").symlink_to(db)  # un symlink no cuenta
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        assert store.journal_count() + store.inbox_pending() == 1


def test_other_name_with_an_empty_wal_does_not_block(db: Path) -> None:
    _crashed_with_wal(db)
    alias = db.with_name("alias.sqlite3")
    os.link(db, alias)
    alias.with_name(alias.name + "-wal").write_bytes(b"")
    SqliteEventStore.open(db, boot_id=OTHER_BOOT).close()
