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
        evidence = store.p0_conflicts()
    assert (evidence.events, evidence.damaged) == ((good,), 1)
    # Cambiar la huella guardada también cambia la cadena de anomalías de la marca de agua.
    assert evidence.rolled_back is (damage != "raw")


def test_evidence_on_a_closed_store_raises(db: Path) -> None:
    store = SqliteEventStore.open(db, boot_id=BOOT)
    store.close()
    with pytest.raises(StoreError, match="cerrado"):
        store.p0_conflicts()


# ---------- R21: candado por inodo ----------


def test_hard_link_alias_with_a_live_writer_hits_the_inode_lock(tmp_path: Path) -> None:
    # Alias en otro directorio, con un ``.writer`` y una copia del WAL: ninguna regla de
    # nombres lo frena; solo el candado por inodo (ADV-0004-05).
    db = tmp_path / "a" / "journal.sqlite3"
    other = tmp_path / "b"
    other.mkdir(mode=0o700)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        alias = other / "journal.sqlite3"
        os.link(db, alias)
        alias.with_name(alias.name + ".writer").touch(mode=0o600)
        shutil.copyfile(db.with_name(db.name + "-wal"), alias.with_name(alias.name + "-wal"))
        with pytest.raises(StoreLocked, match="misma base"):
            SqliteEventStore.open(alias, boot_id=OTHER_BOOT)


def test_same_directory_alias_with_a_live_writer_hits_the_inode_lock(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        alias = db.with_name("alias.sqlite3")
        os.link(db, alias)
        shutil.copyfile(db.with_name(db.name + "-wal"), alias.with_name(alias.name + "-wal"))
        with pytest.raises(StoreLocked, match="misma base"):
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
    alias.with_name(alias.name + ".writer").touch(mode=0o600)  # el alias ya abrió antes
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


# ---------- marca de agua del último cierre limpio (ADV-0004-01, 02 y 04) ----------


def _writer(db: Path) -> Path:
    return db.with_name(db.name + ".writer")


def _mark(db: Path) -> tuple[object, ...] | None:
    conn = sqlite3.connect(_writer(db))
    try:
        return conn.execute("SELECT rows, received, anomalies FROM high_water").fetchone()  # type: ignore[no-any-return]
    finally:
        conn.close()


def _forget(db: Path) -> None:
    conn = sqlite3.connect(_writer(db))
    try:
        conn.execute("DELETE FROM high_water")
        conn.commit()
    finally:
        conn.close()


def _rolled_back_store(db: Path) -> None:
    """Cierre limpio con 3 eventos y un pánico en conflicto; después se borra la evidencia."""
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(n) for n in range(3)])
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        store.process_inbox()
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM anomalies")
    conn.commit()
    conn.close()


def test_clean_close_saves_the_high_water_mark(db: Path) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()
    assert _mark(db) == (0, 0, 0)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        store.receive_many([make_event(0), make_event(1)])
        store.process_inbox()
        store.receive(make_event(2))  # queda en el inbox
        store.receive(make_event(0, eid=500))  # anomalía
    assert _mark(db) == (2, 3, 1)


def test_a_dead_store_keeps_the_previous_mark(db: Path) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()

    def hook(point: str) -> None:
        if point == "after_commit":
            raise RuntimeError(point)

    store = SqliteEventStore.open(db, boot_id=OTHER_BOOT, fault_hook=hook)
    with pytest.raises(RuntimeError):
        store.receive(make_event(0))
    assert _mark(db) == (0, 0, 0)
    with SqliteEventStore.open(db, boot_id=BOOT) as reopened:  # más que la marca: bien
        assert reopened.inbox_pending() == 1
        assert list(reopened.replay()) == []


def test_deleted_evidence_is_reported_and_replay_refuses(db: Path) -> None:
    _rolled_back_store(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        assert store.p0_conflicts() == PriorityEvidence((), 0, rolled_back=True)
        with pytest.raises(sqlite_store.JournalCorrupted, match="estado anterior"):
            list(store.replay())


def test_a_rolled_back_base_keeps_the_mark_that_proves_it(db: Path) -> None:
    _rolled_back_store(db)
    SqliteEventStore.open(db, boot_id=OTHER_BOOT).close()
    assert _mark(db) == (3, 3, 1)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        assert store.p0_conflicts().rolled_back


def test_an_old_copy_of_the_base_is_a_rollback(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.process_inbox()
    old = db.read_bytes()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        store.receive(make_event(1))
        store.process_inbox()
    db.write_bytes(old)
    with (
        SqliteEventStore.open(db, boot_id=BOOT) as store,
        pytest.raises(sqlite_store.JournalCorrupted, match="estado anterior"),
    ):
        list(store.replay())


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM inbox",
        "UPDATE journal SET chain = 'x' WHERE position = (SELECT max(position) FROM journal)",
    ],
)
def test_lost_inbox_rows_or_a_changed_marked_link_are_a_rollback(db: Path, sql: str) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.process_inbox()
        store.receive(make_event(1))
    conn = sqlite3.connect(db)
    conn.execute(sql)
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        assert store.p0_conflicts().rolled_back


def test_mark_with_rows_beyond_the_journal_is_a_rollback(db: Path) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()
    conn = sqlite3.connect(_writer(db))
    conn.execute("UPDATE high_water SET rows = 4, received = 0")
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        assert store.p0_conflicts().rolled_back


def test_unreadable_mark_closes_everything_and_raises(db: Path) -> None:
    db.parent.mkdir(mode=0o700)
    conn = sqlite3.connect(_writer(db))
    conn.execute("CREATE TABLE high_water (otra INTEGER)")
    conn.execute("INSERT INTO high_water VALUES (1)")
    conn.commit()
    conn.close()
    with pytest.raises(StoreError):
        SqliteEventStore.open(db, boot_id=BOOT)
    conn = sqlite3.connect(_writer(db))
    conn.execute("DROP TABLE high_water")
    conn.commit()
    conn.close()
    SqliteEventStore.open(db, boot_id=BOOT).close()  # nada quedó tomado


def test_a_failed_save_keeps_the_previous_mark(db: Path) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()
    store = SqliteEventStore.open(db, boot_id=OTHER_BOOT)
    store.receive(make_event(0))
    real = store._lock

    class _Broken:
        def execute(self, *_: object) -> None:
            raise sqlite3.OperationalError("disco")

        def close(self) -> None:
            assert real is not None
            real.close()

    store._lock = _Broken()  # type: ignore[assignment]
    store.close()
    assert _mark(db) == (0, 0, 0)


# ---------- alias nuevo (ADV-0004-01) ----------


def test_a_name_that_never_opened_the_store_is_an_alias(db: Path) -> None:
    _crashed_with_wal(db)
    alias = db.with_name("alias.sqlite3")
    os.link(db, alias)
    shutil.copyfile(db.with_name(db.name + "-wal"), alias.with_name(alias.name + "-wal"))
    db.with_name(db.name + "-wal").unlink()
    with pytest.raises(UnsafePath, match="otro nombre"):
        SqliteEventStore.open(alias, boot_id=OTHER_BOOT)
    assert not _writer(alias).exists()  # no se creó nada al lado


def test_writer_side_file_that_cannot_be_created_is_unsafe(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = sqlite_store._touch

    def refuse(path: Path) -> None:
        if path.name.endswith(".writer"):
            raise OSError("solo lectura")
        real(path)

    monkeypatch.setattr(sqlite_store, "_touch", refuse)
    with pytest.raises(UnsafePath, match="preparar"):
        SqliteEventStore.open(db, boot_id=BOOT)
    monkeypatch.undo()
    SqliteEventStore.open(db, boot_id=BOOT).close()


# ---------- verificador del PR #4: N-01 y N-02 ----------


def test_evidence_replaced_by_a_valid_non_p0_row_is_a_rollback(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        store.process_inbox()
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE anomalies SET raw = (SELECT raw FROM journal LIMIT 1), "
        "raw_sha256 = (SELECT raw_sha256 FROM journal LIMIT 1)"
    )
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        assert store.p0_conflicts() == PriorityEvidence((), 0, rolled_back=True)


def test_opening_leaves_a_mark_even_without_a_clean_close(db: Path) -> None:
    store = SqliteEventStore.open(db, boot_id=BOOT)
    store.receive(make_event(0))
    store.process_inbox()
    store.close()
    _forget(db)
    store = SqliteEventStore.open(db, boot_id=OTHER_BOOT)
    store.receive(make_event(1))
    store._release()  # como un kill -9: sin cierre limpio
    assert _mark(db) == (1, 1, 0)  # la que dejó la apertura, no la del cierre


@pytest.mark.parametrize("where", ["same_dir", "other_dir"])
def test_alias_with_an_empty_writer_file_is_unsafe(tmp_path: Path, where: str) -> None:
    db = tmp_path / "a" / "journal.sqlite3"
    keep = tmp_path / "wal.copy"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        shutil.copyfile(db.with_name(db.name + "-wal"), keep)
        store.receive(make_event(1))
    folder = db.parent if where == "same_dir" else tmp_path / "b"
    folder.mkdir(mode=0o700, exist_ok=True)
    alias = folder / "alias.sqlite3"
    os.link(db, alias)
    _writer(alias).touch(mode=0o600)
    shutil.copyfile(keep, alias.with_name(alias.name + "-wal"))
    with pytest.raises(UnsafePath, match="otro nombre"):
        SqliteEventStore.open(alias, boot_id=OTHER_BOOT)
    for leftover in (alias, _writer(alias), alias.with_name(alias.name + "-wal")):
        leftover.unlink()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:  # todo quedó liberado
        store.process_inbox()
        assert [e.sequence for e in store.replay()] == [0, 1]  # el WAL viejo no se aplicó
        assert not store.p0_conflicts().rolled_back


# ---------- verificador 2 del PR #4: M-01 y M-02 ----------


def test_conflict_after_the_opening_mark_and_a_crash_is_not_a_rollback(db: Path) -> None:
    # La marca de la apertura es una cota inferior: lo que llegó después y quedó sin
    # cierre limpio no es una vuelta atrás (M-02: comparar con la cadena entera daría
    # un falso ``rolled_back`` tras cada kill -9 con un conflicto nuevo).
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
    store = SqliteEventStore.open(db, boot_id=OTHER_BOOT)
    store.receive(_panic(0, 901))  # type: ignore[arg-type]
    store.receive(make_event(0, eid=500))
    store._release()  # como un kill -9
    with SqliteEventStore.open(db, boot_id=BOOT) as reopened:
        evidence = reopened.p0_conflicts()
        assert (len(evidence.events), evidence.damaged, evidence.rolled_back) == (2, 0, False)
        reopened.process_inbox()
        assert [e.sequence for e in reopened.replay()] == [0]


def test_mark_of_the_wrong_type_is_rejected_by_the_table(db: Path) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()
    conn = sqlite3.connect(_writer(db))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE high_water SET rows = 'x'")
    conn.close()


def test_unreadable_mark_value_is_journal_corrupted_and_releases_everything(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()

    def broken(*_: object) -> bool:
        raise ValueError("marca ilegible")

    monkeypatch.setattr(sqlite_store, "_rolled_back", broken)
    with pytest.raises(sqlite_store.JournalCorrupted, match="marca de agua"):
        SqliteEventStore.open(db, boot_id=OTHER_BOOT)
    monkeypatch.undo()
    SqliteEventStore.open(db, boot_id=OTHER_BOOT).close()  # nada quedó tomado


def test_other_errors_while_checking_the_mark_release_everything(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()

    def interrupted(*_: object) -> bool:
        raise KeyboardInterrupt

    monkeypatch.setattr(sqlite_store, "_rolled_back", interrupted)
    with pytest.raises(KeyboardInterrupt):
        SqliteEventStore.open(db, boot_id=OTHER_BOOT)
    monkeypatch.undo()
    SqliteEventStore.open(db, boot_id=OTHER_BOOT).close()
