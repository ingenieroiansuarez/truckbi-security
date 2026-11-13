"""L1: endurecimiento del store tras la revisión adversarial del PR #3 (autor).

Cadena de hash del journal (ADV-0003-07/51), cuarentena del inbox (02/52), rutas (54, 55,
08), códigos extendidos (03/57), migraciones consecutivas (06) y tope de anomalías (59).
SQLite real en un directorio temporal.
"""

from __future__ import annotations

import sqlite3
import stat
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest

from _support.events import BOOT, make_event
from guardian_adapters import sqlite_store
from guardian_adapters.sqlite_store import (
    ANOMALY_FULL_LIMIT,
    MIGRATIONS,
    JournalCorrupted,
    MigrationError,
    Quarantined,
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
    StoreLocked,
    UnsafePath,
)
from guardian_contracts import serialize_event

OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b2")
PANIC = {"input_id": "panic-1", "mode": "silent"}
CHAIN_BROKEN = r"^la cadena del journal no coincide$"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    s = SqliteEventStore.open(db, boot_id=BOOT)
    yield s
    s.close()


def _filled(db: Path, count: int) -> None:
    """Base con ``count`` eventos en el journal y **sin marca de cierre limpio**, como tras
    un kill -9: así estos tests prueban la cadena y la última secuencia, que son la defensa
    cuando no hay marca. Con marca, la vuelta atrás se ve antes (ADV-0004, otro archivo)."""
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        s.receive_many([make_event(n) for n in range(count)])
        s.process_inbox()
    _forget_high_water(db)


def _forget_high_water(db: Path) -> None:
    conn = sqlite3.connect(db.with_name(db.name + ".writer"))
    try:
        conn.execute("DELETE FROM high_water")
        conn.commit()
    finally:
        conn.close()


def _raw(db: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute(sql, params).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def _replay(db: Path) -> list[int]:
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        return [e.sequence for e in s.replay()]


# ---------------------------------------------------------------- cadena del journal


def test_link_is_sha256_of_previous_and_digest() -> None:
    assert sqlite_store._link("a", "b") == sqlite_store._sha256(b"a:b")
    assert sqlite_store._GENESIS == "0" * 64


def test_each_row_carries_its_link_and_the_head_the_last(db: Path) -> None:
    _filled(db, 3)
    rows = _raw(db, "SELECT raw_sha256, chain FROM journal ORDER BY position")
    chain = sqlite_store._GENESIS
    for digest, stored in rows:
        chain = sqlite_store._link(chain, str(digest))
        assert stored == chain
    assert _raw(db, "SELECT rows, chain FROM journal_head") == [(3, chain)]
    assert _replay(db) == [0, 1, 2]


def test_head_accumulates_across_batches(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store.process_inbox()
    store.receive_many([make_event(1), make_event(2)])
    store.process_inbox()
    assert store._rows("SELECT rows FROM journal_head") == [(3,)]
    assert store.process_inbox() == 0  # sin filas no se toca la cabeza
    assert store._rows("SELECT rows FROM journal_head") == [(3,)]
    assert [e.sequence for e in store.replay()] == [0, 1, 2]


def test_empty_journal_has_no_head_and_replays_empty(store: SqliteEventStore) -> None:
    assert store._rows("SELECT count(*) FROM journal_head") == [(0,)]
    assert list(store.replay()) == []


def test_deleted_middle_row_breaks_the_chain(db: Path) -> None:
    _filled(db, 3)
    _raw(db, "DELETE FROM journal WHERE sequence = 1")
    with pytest.raises(JournalCorrupted, match=CHAIN_BROKEN):
        _replay(db)


def test_deleted_last_row_disagrees_with_the_head(db: Path) -> None:
    _filled(db, 3)
    _raw(db, "DELETE FROM journal WHERE sequence = 2")
    with pytest.raises(JournalCorrupted, match=CHAIN_BROKEN):
        _replay(db)


def test_head_with_the_right_chain_but_wrong_count_is_detected(db: Path) -> None:
    _filled(db, 2)
    _raw(db, "UPDATE journal_head SET rows = 5")
    with pytest.raises(JournalCorrupted, match=CHAIN_BROKEN):
        _replay(db)


def test_head_removed_is_detected(db: Path) -> None:
    _filled(db, 1)
    _raw(db, "DELETE FROM journal_head")
    with pytest.raises(JournalCorrupted, match=CHAIN_BROKEN):
        _replay(db)


def test_forged_row_with_valid_digest_is_detected(db: Path) -> None:
    _filled(db, 1)
    forged = make_event(5, eid=77, event_type="panic.pressed", payload=PANIC)
    raw = sqlite_store.serialize_event(forged)
    _raw(
        db,
        "INSERT INTO journal (event_id, device_id, device_epoch, sequence, event_type, "
        "priority, raw, raw_sha256) VALUES (?, ?, 0, 5, 'panic.pressed', 'P0', ?, ?)",
        (str(forged.event_id), forged.device_id, raw, sqlite_store._sha256(raw)),
    )
    with pytest.raises(JournalCorrupted, match=CHAIN_BROKEN):
        _replay(db)


def test_chain_is_verified_before_any_event_is_yielded(db: Path) -> None:
    _filled(db, 3)
    _raw(db, "DELETE FROM journal WHERE sequence = 2")
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        iterator = s.replay()
        with pytest.raises(JournalCorrupted):
            next(iterator)


def test_chain_is_verified_also_for_a_device_replay(db: Path) -> None:
    _filled(db, 2)
    _raw(db, "DELETE FROM journal WHERE sequence = 0")
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s, pytest.raises(JournalCorrupted):
        list(s.replay("sim-device-01"))


def test_chain_is_read_in_chunks(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite_store, "_READ_CHUNK", 2)
    _filled(db, 5)
    assert _replay(db) == [0, 1, 2, 3, 4]
    _forget_high_water(db)
    _raw(db, "DELETE FROM journal WHERE sequence = 4")
    with pytest.raises(JournalCorrupted, match=CHAIN_BROKEN):
        _replay(db)


def test_backfill_chains_rows_of_a_database_from_before_migration_3(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS[:2])
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        conn = s._live()
        # Lo que hacían ``receive`` y ``process_inbox`` antes de la cadena (versión 2 del
        # esquema); el ``receive`` de hoy usa tablas de la migración 4.
        for event in (make_event(0), make_event(1)):
            raw = serialize_event(event)
            conn.execute(
                "INSERT INTO journal (event_id, device_id, device_epoch, sequence, event_type, "
                "priority, raw, raw_sha256) VALUES (?, ?, 0, ?, 'connectivity.gnss_lost', "
                "'P1', ?, ?)",
                (
                    str(event.event_id),
                    event.device_id,
                    event.sequence,
                    raw,
                    sqlite_store._sha256(raw),
                ),
            )
        conn.execute(
            "INSERT INTO devices (device_id, device_epoch, next_sequence) VALUES (?, 0, 2)",
            (make_event(0).device_id,),
        )
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        assert [e.sequence for e in s.replay()] == [0, 1]
        s.receive(make_event(2))
        s.process_inbox()
        assert [e.sequence for e in s.replay()] == [0, 1, 2]
        assert s._rows("SELECT rows FROM journal_head") == [(3,)]


def test_backfill_of_an_empty_journal_writes_no_head(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        conn = s._live()
        conn.execute("DELETE FROM journal_head")
        sqlite_store._backfill_chain(conn)
        assert s._rows("SELECT count(*) FROM journal_head") == [(0,)]


def test_migration_3_runs_its_python_step_and_its_sha_is_of_the_sql() -> None:
    third = MIGRATIONS[2]
    assert third.after is sqlite_store._backfill_chain
    assert third.sha256 == sqlite_store._sha256(third.sql.encode("utf-8"))
    assert MIGRATIONS[0].after is None


# ---------------------------------------------------------------- cuarentena del inbox


def test_a_tampered_inbox_row_goes_to_quarantine_and_later_rows_move(
    store: SqliteEventStore,
) -> None:
    store.receive(make_event(0))
    store._live().execute("UPDATE inbox SET raw_sha256 = ?", ("0" * 64,))
    panic = make_event(1, eid=901, event_type="panic.pressed", payload=PANIC)
    store.receive(panic)
    assert store.process_inbox() == 1
    assert [e.event_type for e in store.replay()] == ["panic.pressed"]
    (item,) = store.quarantined()
    assert item == Quarantined("una fila no coincide con su huella", item.raw)
    assert item.raw == sqlite_store.serialize_event(make_event(0))
    row = store._rows("SELECT arrival, event_id, raw_sha256, boot_id FROM quarantine")
    assert row == [(1, str(make_event(0).event_id), "0" * 64, str(BOOT))]
    assert store.inbox_pending() == 0


def test_a_genuine_redelivery_after_quarantine_is_accepted(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store._live().execute("UPDATE inbox SET raw_sha256 = ?", ("0" * 64,))
    store.process_inbox()
    assert store.receive(make_event(0)).status is ReceiptStatus.ACCEPTED
    assert store.process_inbox() == 1
    assert [e.sequence for e in store.replay()] == [0]


def test_quarantine_is_empty_by_default(store: SqliteEventStore) -> None:
    assert store.quarantined() == []


def test_failed_inbox_move_rolls_back(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.receive(make_event(0))

    def broken(*_: object) -> int:
        store._live().execute("DELETE FROM inbox")
        raise ValueError("fallo a mitad de la transacción")

    monkeypatch.setattr(sqlite_store, "_move_inbox", broken)
    with pytest.raises(ValueError, match="mitad"):
        store.process_inbox()
    assert store.inbox_pending() == 1  # rollback


# ---------------------------------------------------------------- tope de anomalías


def test_non_p0_anomalies_are_kept_up_to_the_limit_then_counted(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    for n in range(ANOMALY_FULL_LIMIT + 3):
        receipt = store.receive(make_event(0, eid=5_000 + n))
        assert receipt.status is ReceiptStatus.CONFLICT
    assert len(store.anomalies()) == ANOMALY_FULL_LIMIT
    assert store.anomaly_overflow() == 3
    rows = store._rows("SELECT kind, device_id, dropped FROM anomaly_overflow")
    assert rows == [("sequence_reused", "sim-device-01", 3)]


def test_the_limit_is_per_device_and_per_kind(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sqlite_store, "ANOMALY_FULL_LIMIT", 1)
    store.receive_many([make_event(0), make_event(0, eid=600, device_id="sim-device-02")])
    store.receive(make_event(0, eid=700))
    store.receive(make_event(0, eid=701, device_id="sim-device-02"))
    other = make_event(0, source="teltonika")  # mismo event_id, otro contenido
    store.receive(other)
    kinds = sorted((a.kind, a.device_id) for a in store.anomalies())
    assert kinds == [
        ("event_id_reused", "sim-device-01"),
        ("sequence_reused", "sim-device-01"),
        ("sequence_reused", "sim-device-02"),
    ]
    assert store.anomaly_overflow() == 0
    store.receive(make_event(0, eid=702))
    assert store.anomaly_overflow() == 1


def test_p0_anomalies_are_always_kept_complete(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sqlite_store, "ANOMALY_FULL_LIMIT", 1)
    store.receive(make_event(0))
    for n in range(3):
        store.receive(make_event(0, eid=800 + n, event_type="panic.pressed", payload=PANIC))
    assert len(store.anomalies()) == 3
    assert store.anomaly_overflow() == 0


# ---------------------------------------------------------------- rutas


def test_pseudo_filesystems_are_unsafe(tmp_path: Path) -> None:
    for root in ("/proc", "/sys", "/dev"):
        with pytest.raises(UnsafePath, match="kernel"):
            SqliteEventStore.open(Path(root) / "x" / "j.sqlite3", boot_id=BOOT)


def test_root_itself_is_not_a_pseudo_filesystem_check_crash() -> None:
    with pytest.raises(UnsafePath, match="no nombra un archivo"):
        sqlite_store._check_paths(Path("/"))


def test_symlink_ancestor_anywhere_is_unsafe(tmp_path: Path) -> None:
    real = tmp_path / "real"
    (real / "a" / "b").mkdir(parents=True, mode=0o700)
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    with pytest.raises(UnsafePath, match="no es un directorio real"):
        SqliteEventStore.open(tmp_path / "link" / "a" / "b" / "j.sqlite3", boot_id=BOOT)


def test_file_as_ancestor_is_unsafe(tmp_path: Path) -> None:
    (tmp_path / "f").write_text("x")
    with pytest.raises(UnsafePath, match="no es un directorio real"):
        SqliteEventStore.open(tmp_path / "f" / "sub" / "j.sqlite3", boot_id=BOOT)


def test_missing_directories_are_all_created_0700(tmp_path: Path) -> None:
    db = tmp_path / "a" / "b" / "c" / "j.sqlite3"
    SqliteEventStore.open(db, boot_id=BOOT).close()
    for directory in (tmp_path / "a", tmp_path / "a" / "b", tmp_path / "a" / "b" / "c"):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700, directory


@pytest.mark.parametrize("mode", [0o750, 0o705, 0o777])
def test_existing_directory_open_to_group_or_others_is_unsafe(tmp_path: Path, mode: int) -> None:
    data = tmp_path / "data"
    data.mkdir()
    data.chmod(mode)
    with pytest.raises(UnsafePath, match="0700"):
        SqliteEventStore.open(data / "j.sqlite3", boot_id=BOOT)
    assert list(data.iterdir()) == []  # no se creó nada


def test_foreign_file_is_not_touched(tmp_path: Path) -> None:
    victim = tmp_path / "config.yaml"
    victim.write_text("clave: valor\n")
    victim.chmod(0o644)
    with pytest.raises(JournalCorrupted, match=r"^el archivo no es una base SQLite$"):
        SqliteEventStore.open(victim, boot_id=BOOT)
    assert stat.S_IMODE(victim.stat().st_mode) == 0o644
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config.yaml"]


def test_short_foreign_file_is_not_a_database(tmp_path: Path) -> None:
    short = tmp_path / "j.sqlite3"
    short.write_bytes(b"SQLite")  # prefijo de la cabecera, no la cabecera
    with pytest.raises(JournalCorrupted, match="no es una base SQLite"):
        SqliteEventStore.open(short, boot_id=BOOT)


def test_empty_existing_file_is_a_new_database(tmp_path: Path) -> None:
    empty = tmp_path / "j.sqlite3"
    empty.touch(mode=0o600)
    with SqliteEventStore.open(empty, boot_id=BOOT) as s:
        assert s.journal_count() == 0
    assert empty.read_bytes()[:16] == sqlite_store._SQLITE_HEADER


def test_os_error_while_preparing_is_unsafe_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(*_: object, **__: object) -> None:
        raise PermissionError("sin permiso")

    monkeypatch.setattr(Path, "touch", denied)
    with pytest.raises(UnsafePath, match=r"^no se pudo preparar la ruta de la base$"):
        SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT)


def test_hard_linked_side_file_is_unsafe(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    SqliteEventStore.open(db, boot_id=BOOT).close()
    (tmp_path / "other").hardlink_to(tmp_path / "j.sqlite3.writer")
    with pytest.raises(UnsafePath, match="archivo auxiliar de la base tiene otro nombre"):
        SqliteEventStore.open(db, boot_id=BOOT)


def test_hard_linked_database_without_wal_is_unsafe_under_every_name(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    SqliteEventStore.open(db, boot_id=BOOT).close()
    alias = tmp_path / "alias.sqlite3"
    alias.hardlink_to(db)
    for name in (db, alias):
        with pytest.raises(UnsafePath, match=r"^la base tiene otro nombre \(enlace duro\)$"):
            SqliteEventStore.open(name, boot_id=BOOT)


def test_hard_linked_database_with_an_empty_wal_is_unsafe(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    SqliteEventStore.open(db, boot_id=BOOT).close()
    (tmp_path / "alias.sqlite3").hardlink_to(db)
    (tmp_path / "j.sqlite3-wal").touch(mode=0o600)
    with pytest.raises(UnsafePath, match="enlace duro"):
        SqliteEventStore.open(db, boot_id=BOOT)


def test_hard_linked_database_opens_under_the_name_with_the_wal(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    SqliteEventStore.open(db, boot_id=BOOT).close()
    (tmp_path / "alias.sqlite3").hardlink_to(db)
    (tmp_path / "j.sqlite3-wal").write_bytes(b"x")  # basta que tenga datos para el chequeo
    sqlite_store._check_hard_links(db, known_name=True)
    with pytest.raises(UnsafePath):
        sqlite_store._check_hard_links(tmp_path / "alias.sqlite3", known_name=True)


def test_relative_path_is_made_absolute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    with SqliteEventStore.open(Path("j.sqlite3"), boot_id=BOOT) as s:
        assert s._path == tmp_path / "j.sqlite3"
        assert list(s.replay()) == []


# ---------------------------------------------------------------- códigos y migraciones


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (sqlite3.SQLITE_CORRUPT_INDEX, JournalCorrupted),
        (sqlite3.SQLITE_NOTADB, JournalCorrupted),
        (sqlite3.SQLITE_BUSY_SNAPSHOT, StoreLocked),
        (sqlite3.SQLITE_LOCKED_SHAREDCACHE, StoreLocked),
        (sqlite3.SQLITE_FULL, sqlite_store.StorageFull),
        (sqlite3.SQLITE_IOERR_SHORT_READ, StoreError),
    ],
)
def test_extended_codes_are_classified_by_their_low_byte(code: int, expected: type) -> None:
    exc = sqlite3.DatabaseError("x")
    exc.sqlite_errorcode = code  # type: ignore[attr-defined]
    assert type(sqlite_store._translate(exc)) is expected


def test_migration_gap_is_refused(db: Path) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()
    _raw(db, "DELETE FROM schema_migrations WHERE version = 1")
    with pytest.raises(MigrationError, match=r"^las migraciones aplicadas no son consecutivas"):
        SqliteEventStore.open(db, boot_id=OTHER_BOOT)


# ---------------------------------------------------------------- verificador del PR #3


def test_truncated_tail_with_adjusted_head_is_detected(db: Path) -> None:
    # N1: borrar la última fila y ajustar la cabeza no necesita calcular ningún hash.
    _filled(db, 2)
    _raw(db, "DELETE FROM journal WHERE position = (SELECT max(position) FROM journal)")
    _raw(
        db,
        "UPDATE journal_head SET rows = rows - 1, "
        "chain = (SELECT chain FROM journal ORDER BY position DESC LIMIT 1)",
    )
    with pytest.raises(JournalCorrupted, match=r"^falta el último evento aceptado de un"):
        _replay(db)


def test_whole_device_removed_from_journal_is_detected(db: Path) -> None:
    _filled(db, 1)
    _raw(db, "DELETE FROM journal")
    _raw(db, "DELETE FROM journal_head")
    with pytest.raises(JournalCorrupted, match="falta el último evento aceptado"):
        _replay(db)


def test_last_sequence_may_live_in_inbox_or_quarantine(store: SqliteEventStore) -> None:
    store.receive_many([make_event(0), make_event(1)])
    store.process_inbox(limit=1)  # la 1 sigue en el inbox
    assert [e.sequence for e in store.replay()] == [0]
    store._live().execute("UPDATE inbox SET raw_sha256 = ?", ("0" * 64,))
    store.process_inbox()  # la 1 va a cuarentena con su secuencia
    assert store._rows("SELECT device_id, device_epoch, sequence FROM quarantine") == [
        ("sim-device-01", 0, 1)
    ]
    assert [e.sequence for e in store.replay()] == [0]


def test_last_sequences_are_checked_per_device(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        s.receive_many([make_event(0), make_event(0, eid=50, device_id="sim-device-02")])
        s.process_inbox()
    assert _replay(db) == [0, 0]
    _raw(db, "UPDATE devices SET next_sequence = 3 WHERE device_id = 'sim-device-02'")
    with pytest.raises(JournalCorrupted, match="falta el último evento aceptado"):
        _replay(db)


def test_event_id_reuse_is_capped_whatever_device_the_sender_claims(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # N3: el tope de ``event_id_reused`` no se esquiva cambiando ``device_id``.
    monkeypatch.setattr(sqlite_store, "ANOMALY_FULL_LIMIT", 2)
    store.receive(make_event(0))
    for n in range(5):
        receipt = store.receive(make_event(0, eid=1, device_id=f"sim-device-{n + 10:02d}"))
        assert receipt.status is ReceiptStatus.CONFLICT
    assert len(store.anomalies()) == 2
    assert store.anomaly_overflow() == 3
    assert store._rows("SELECT kind, device_id FROM anomaly_overflow") == [("event_id_reused", "*")]
