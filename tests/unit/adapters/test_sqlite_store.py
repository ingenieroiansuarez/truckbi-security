"""L1: ``SqliteEventStore`` (autor). SQLite real en un directorio temporal (METODOLOGIA §2)."""

from __future__ import annotations

import sqlite3
import stat
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest

from _support.events import BOOT, event_id, make_event
from guardian_adapters import sqlite_store
from guardian_adapters.sqlite_store import (
    LATEST_VERSION,
    MIGRATIONS,
    Anomaly,
    JournalCorrupted,
    Migration,
    MigrationError,
    Receipt,
    ReceiptStatus,
    SqliteEventStore,
    StorageFull,
    StoreError,
    StoreLocked,
    UnsafePath,
)

OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b1")


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    s = SqliteEventStore.open(db, boot_id=BOOT)
    yield s
    s.close()


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# ---------- apertura, rutas y permisos ----------


def test_open_creates_private_dir_and_files(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        s.receive(make_event(0))
        assert _mode(db.parent) == 0o700
        assert _mode(db) == 0o600
        for suffix in ("-wal", "-shm", ".writer"):
            side = db.with_name(db.name + suffix)
            assert side.exists(), suffix
            assert _mode(side) == 0o600, suffix


def test_open_tightens_existing_permissions(db: Path) -> None:
    db.parent.mkdir(mode=0o700)
    db.touch(mode=0o644)
    db.chmod(0o644)
    with SqliteEventStore.open(db, boot_id=BOOT):
        assert _mode(db) == 0o600


def test_wal_and_full_sync(store: SqliteEventStore, db: Path) -> None:
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()
    live = store._live()
    assert live.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL


def test_symlinked_database_is_unsafe(tmp_path: Path) -> None:
    real = tmp_path / "real.sqlite3"
    real.touch()
    link = tmp_path / "link.sqlite3"
    link.symlink_to(real)
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(link, boot_id=BOOT)


def test_symlinked_side_file_is_unsafe(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    (tmp_path / "elsewhere").touch()
    (tmp_path / "journal.sqlite3-wal").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(db, boot_id=BOOT)


def test_directory_as_database_is_unsafe(tmp_path: Path) -> None:
    (tmp_path / "journal.sqlite3").mkdir()
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(tmp_path / "journal.sqlite3", boot_id=BOOT)


@pytest.mark.parametrize("name", ["/", ".", ".."])
def test_path_without_a_file_name_is_unsafe(name: str) -> None:
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(Path(name), boot_id=BOOT)


def test_device_node_is_unsafe() -> None:
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(Path("/dev/null"), boot_id=BOOT)


def test_parent_that_is_a_file_is_unsafe(tmp_path: Path) -> None:
    (tmp_path / "file").touch()
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(tmp_path / "file" / "journal.sqlite3", boot_id=BOOT)


def test_symlinked_parent_is_unsafe(tmp_path: Path) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(tmp_path / "link" / "journal.sqlite3", boot_id=BOOT)


def test_garbage_file_is_corrupted(db: Path) -> None:
    db.parent.mkdir(mode=0o700)
    db.write_bytes(b"esto no es una base SQLite" * 200)
    with pytest.raises(JournalCorrupted):
        SqliteEventStore.open(db, boot_id=BOOT)
    # El escritor se liberó: un archivo sano en la misma ruta se puede abrir.
    db.unlink()
    with SqliteEventStore.open(db, boot_id=BOOT):
        pass


def test_failed_integrity_check_is_corrupted(
    store: SqliteEventStore, db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.close()
    real = sqlite_store._check_integrity

    def fake(conn: sqlite3.Connection) -> None:
        real(conn)
        raise JournalCorrupted("simulado")

    monkeypatch.setattr(sqlite_store, "_check_integrity", fake)
    with pytest.raises(JournalCorrupted):
        SqliteEventStore.open(db, boot_id=BOOT)


def test_integrity_rows_other_than_ok_are_corrupted() -> None:
    class Conn:
        def execute(self, _sql: str) -> Conn:
            return self

        def fetchall(self) -> list[tuple[str]]:
            return [("*** in database main ***",)]

    with pytest.raises(JournalCorrupted):
        sqlite_store._check_integrity(Conn())  # type: ignore[arg-type]


def test_wal_refused_is_a_store_error() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(StoreError, match="WAL"):
            sqlite_store._configure(conn)
    finally:
        conn.close()


# ---------- un solo escritor ----------


def test_second_writer_is_locked_until_close(store: SqliteEventStore, db: Path) -> None:
    with pytest.raises(StoreLocked):
        SqliteEventStore.open(db, boot_id=OTHER_BOOT)
    store.close()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as again:
        assert again.boots() == [BOOT, OTHER_BOOT]


def test_writer_lock_failure_that_is_not_busy_propagates(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = sqlite_store._connect

    def broken(target: str, *, uri: bool = False) -> sqlite3.Connection:
        conn = real(target, uri=uri)
        if target.endswith(".writer"):
            conn.close()  # cualquier uso posterior es ProgrammingError, no BUSY
        return conn

    monkeypatch.setattr(sqlite_store, "_connect", broken)
    with pytest.raises(StoreError) as info:
        SqliteEventStore.open(db, boot_id=BOOT)
    assert not isinstance(info.value, StoreLocked)


def test_close_is_idempotent_and_blocks_use(store: SqliteEventStore) -> None:
    store.close()
    store.close()
    with pytest.raises(StoreError, match="cerrado"):
        store.journal_count()
    with pytest.raises(StoreError, match="cerrado"):
        store.receive(make_event(0))


# ---------- recepción y deduplicación ----------


def test_receive_accepts_and_counts(store: SqliteEventStore) -> None:
    receipt = store.receive(make_event(0))
    assert receipt == Receipt(event_id(1), ReceiptStatus.ACCEPTED)
    assert store.inbox_pending() == 1
    assert store.journal_count() == 0
    assert store.next_sequence("sim-device-01") == 1


def test_identical_redelivery_is_duplicate_in_inbox_and_journal(store: SqliteEventStore) -> None:
    event = make_event(0)
    store.receive(event)
    assert store.receive(event).status is ReceiptStatus.DUPLICATE
    store.process_inbox()
    assert store.receive(event).status is ReceiptStatus.DUPLICATE
    assert store.journal_count() == 1
    assert store.inbox_pending() == 0
    assert store.anomalies() == []


def test_same_event_id_with_other_content_is_conflict(store: SqliteEventStore) -> None:
    store.receive(make_event(0, eid=7))
    other = make_event(5, eid=7)
    receipt = store.receive(other)
    assert receipt.status is ReceiptStatus.CONFLICT
    (anomaly,) = store.anomalies()
    assert anomaly.kind == "event_id_reused"
    assert anomaly.event_id == event_id(7)
    assert anomaly.sequence == 5
    assert anomaly.device_id == "sim-device-01"
    assert anomaly.raw == sqlite_store.serialize_event(other)
    assert store.next_sequence("sim-device-01") == 1


def test_same_sequence_with_other_event_id_is_conflict_in_inbox_and_journal(
    store: SqliteEventStore,
) -> None:
    store.receive(make_event(0, eid=1))
    assert store.receive(make_event(0, eid=2)).status is ReceiptStatus.CONFLICT
    store.process_inbox()
    assert store.receive(make_event(0, eid=3)).status is ReceiptStatus.CONFLICT
    assert [a.kind for a in store.anomalies()] == ["sequence_reused", "sequence_reused"]
    assert [a.event_id for a in store.anomalies()] == [event_id(2), event_id(3)]
    assert store.journal_count() == 1


def test_redelivered_conflict_is_recorded_once(store: SqliteEventStore) -> None:
    store.receive(make_event(0, eid=1))
    conflict = make_event(0, eid=2)
    store.receive(conflict)
    store.receive(conflict)
    assert len(store.anomalies()) == 1


def test_same_sequence_on_other_device_is_independent(store: SqliteEventStore) -> None:
    store.receive(make_event(0, eid=1))
    assert store.receive(make_event(0, eid=2, device_id="sim-device-02")).status is (
        ReceiptStatus.ACCEPTED
    )
    assert store.next_sequence("sim-device-02") == 1
    assert store.next_sequence("nunca-visto") == 0


def test_receive_many_is_one_transaction(store: SqliteEventStore) -> None:
    a, b = make_event(0), make_event(1)
    receipts = store.receive_many([a, b, a])
    assert [r.status for r in receipts] == [
        ReceiptStatus.ACCEPTED,
        ReceiptStatus.ACCEPTED,
        ReceiptStatus.DUPLICATE,
    ]
    assert store.inbox_pending() == 2


def test_receive_many_is_all_or_nothing(store: SqliteEventStore) -> None:
    def fail(point: str) -> None:
        if point == "before_commit":
            raise RuntimeError("muere")

    store._fault_hook = fail
    with pytest.raises(RuntimeError):
        store.receive_many([make_event(0), make_event(1)])
    db = store._path
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as again:
        assert again.inbox_pending() == 0
        assert again.next_sequence("sim-device-01") == 0


def test_out_of_order_arrivals_keep_the_highest_next_sequence(store: SqliteEventStore) -> None:
    store.receive(make_event(5))
    store.receive(make_event(2))
    assert store.next_sequence("sim-device-01") == 6


def test_empty_batch_is_a_noop(store: SqliteEventStore) -> None:
    assert store.receive_many([]) == []


# ---------- inbox → journal y replay ----------


def test_process_inbox_moves_in_arrival_order_with_limit(store: SqliteEventStore) -> None:
    for seq in (3, 1, 2):
        store.receive(make_event(seq))
    assert store.process_inbox(limit=2) == 2
    assert store.inbox_pending() == 1
    assert store.process_inbox(limit=0) == 0
    assert store.process_inbox() == 1
    assert store.process_inbox() == 0
    assert [e.sequence for e in store.replay()] == [1, 2, 3]


@pytest.mark.parametrize("limit", [-1, True, 1.5, "2"])
def test_process_inbox_rejects_bad_limit(store: SqliteEventStore, limit: object) -> None:
    with pytest.raises(ValueError, match="limit"):
        store.process_inbox(limit)  # type: ignore[arg-type]


def test_journal_rows_carry_priority(store: SqliteEventStore) -> None:
    store.receive(make_event(0, event_type="panic.pressed", payload=_panic()))
    store.receive(make_event(1))
    store.process_inbox()
    rows = store._rows("SELECT event_type, priority FROM journal ORDER BY sequence")
    assert rows == [("panic.pressed", "P0"), ("connectivity.gnss_lost", "P1")]


def _panic() -> dict[str, object]:
    return {"input_id": "panic-1", "mode": "silent"}


def test_replay_orders_by_device_then_sequence_and_filters(store: SqliteEventStore) -> None:
    store.receive(make_event(1, eid=11, device_id="b-device"))
    store.receive(make_event(1, eid=21, device_id="a-device"))
    store.receive(make_event(0, eid=10, device_id="b-device"))
    store.process_inbox()
    assert [(e.device_id, e.sequence) for e in store.replay()] == [
        ("a-device", 1),
        ("b-device", 0),
        ("b-device", 1),
    ]
    assert [e.sequence for e in store.replay("b-device")] == [0, 1]
    assert list(store.replay("nadie")) == []


def test_replay_excludes_inbox(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    assert list(store.replay()) == []


def test_replay_reads_in_chunks(store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite_store, "_READ_CHUNK", 2)
    store.receive_many([make_event(s) for s in range(5)])
    store.process_inbox()
    assert [e.sequence for e in store.replay()] == [0, 1, 2, 3, 4]


def test_replay_revalidates_rows(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store.process_inbox()
    raw = b'{"no": "valido"}'
    digest = sqlite_store._sha256(raw)
    store._live().execute("UPDATE journal SET raw = ?, raw_sha256 = ?", (raw, digest))
    with pytest.raises(JournalCorrupted, match="contrato"):
        list(store.replay())


def test_replay_detects_a_row_that_does_not_match_its_digest(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store.process_inbox()
    store._live().execute("UPDATE journal SET raw_sha256 = ?", ("0" * 64,))
    with pytest.raises(JournalCorrupted, match="huella"):
        list(store.replay())


def test_replay_detects_row_and_event_mismatch(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store.process_inbox()
    # El ``event_id`` de la columna ya no es el del evento guardado. (Cambiar la columna
    # ``sequence`` lo detecta antes la verificación de la última secuencia aceptada.)
    store._live().execute("UPDATE journal SET event_id = ?", (str(event_id(99)),))
    with pytest.raises(JournalCorrupted, match=r"^una fila no coincide con su evento$"):
        list(store.replay())


def test_replay_detects_a_changed_sequence_in_a_middle_row(store: SqliteEventStore) -> None:
    # Verificador 2 (N5): una fila que no es la cola llega al chequeo fila contra evento.
    store.receive_many([make_event(0), make_event(5)])
    store.process_inbox()
    store._live().execute("UPDATE journal SET sequence = 3 WHERE sequence = 0")
    with pytest.raises(JournalCorrupted, match=r"^una fila no coincide con su evento$"):
        list(store.replay())


def test_replay_detects_a_changed_sequence_column(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store.process_inbox()
    store._live().execute("UPDATE journal SET sequence = 9")
    with pytest.raises(JournalCorrupted, match=r"^falta el último evento aceptado"):
        list(store.replay())


def test_process_inbox_quarantines_a_corrupted_inbox_row(store: SqliteEventStore) -> None:
    # ADV-0003-02/52: la fila dañada se aparta con sus bytes y lo de detrás sigue.
    store.receive_many([make_event(0), make_event(1)])
    store._live().execute("UPDATE inbox SET raw = ? WHERE sequence = 0", (b"[]",))
    assert store.process_inbox() == 1
    assert store.inbox_pending() == 0
    assert [e.sequence for e in store.replay()] == [1]
    assert store.quarantined() == [
        sqlite_store.Quarantined("una fila no coincide con su huella", b"[]")
    ]


def test_process_inbox_quarantines_a_row_that_breaks_the_contract(
    store: SqliteEventStore,
) -> None:
    store.receive(make_event(0))
    raw = b'{"no": "valido"}'
    store._live().execute(
        "UPDATE inbox SET raw = ?, raw_sha256 = ?", (raw, sqlite_store._sha256(raw))
    )
    assert store.process_inbox() == 0
    assert store.journal_count() == 0
    assert store.quarantined() == [
        sqlite_store.Quarantined("una fila guardada no cumple el contrato", raw)
    ]


def test_replay_translates_sqlite_errors(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> object:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(sqlite_store, "_read_journal", broken)
    with pytest.raises(StoreError):
        list(store.replay())


def test_reads_translate_sqlite_errors(store: SqliteEventStore) -> None:
    with pytest.raises(StoreError):
        store._rows("SELECT * FROM tabla_que_no_existe")


def test_replay_of_closed_store_fails(store: SqliteEventStore) -> None:
    store.close()
    with pytest.raises(StoreError):
        list(store.replay())


def test_state_survives_reopen(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        s.receive_many([make_event(0), make_event(1)])
        s.process_inbox(limit=1)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        assert s.next_sequence("sim-device-01") == 2
        assert s.inbox_pending() == 1
        assert s.journal_count() == 1
        assert s.boots() == [BOOT, OTHER_BOOT]
        assert s.schema_version() == LATEST_VERSION


# ---------- costura de fallas ----------


def test_crash_before_commit_confirms_nothing_and_kills_the_store(db: Path) -> None:
    def crash(point: str) -> None:
        if point == "before_commit":
            raise RuntimeError(point)

    store = SqliteEventStore.open(db, boot_id=BOOT, fault_hook=crash)
    with pytest.raises(RuntimeError, match="before_commit"):
        store.receive(make_event(0))
    with pytest.raises(StoreError, match="murió"):
        store.receive(make_event(0))
    store.close()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as again:
        assert again.inbox_pending() == 0


def test_crash_after_commit_keeps_the_event(db: Path) -> None:
    points: list[str] = []

    def crash(point: str) -> None:
        points.append(point)
        if point == "after_commit":
            raise RuntimeError(point)

    store = SqliteEventStore.open(db, boot_id=BOOT, fault_hook=crash)
    with pytest.raises(RuntimeError, match="after_commit"):
        store.receive(make_event(0))
    assert points == ["before_commit", "after_commit"]
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as again:
        assert again.inbox_pending() == 1
        assert again.receive(make_event(0)).status is ReceiptStatus.DUPLICATE


def test_process_inbox_does_not_call_the_hook(db: Path) -> None:
    points: list[str] = []
    with SqliteEventStore.open(db, boot_id=BOOT, fault_hook=points.append) as s:
        s.receive(make_event(0))
        s.process_inbox()
    assert points == ["before_commit", "after_commit"]


# ---------- disco lleno ----------


def test_storage_full_confirms_nothing_and_the_store_recovers(store: SqliteEventStore) -> None:
    conn = store._live()
    store.receive(make_event(0))
    pages = conn.execute("PRAGMA page_count").fetchone()[0]
    conn.execute(f"PRAGMA max_page_count = {pages}")
    big = [
        make_event(s, event_type="motion.changed", payload={"moving": True, "speed_kph": s / 10})
        for s in range(1, 400)
    ]
    with pytest.raises(StorageFull):
        store.receive_many(big)
    assert store.inbox_pending() == 1
    conn.execute("PRAGMA max_page_count = 1073741823")
    assert len(store.receive_many(big)) == len(big)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (sqlite3.SQLITE_FULL, StorageFull),
        (sqlite3.SQLITE_BUSY, StoreLocked),
        (sqlite3.SQLITE_LOCKED, StoreLocked),
        (sqlite3.SQLITE_CORRUPT, JournalCorrupted),
        (sqlite3.SQLITE_NOTADB, JournalCorrupted),
        (sqlite3.SQLITE_IOERR, StoreError),
    ],
)
def test_translate_maps_error_codes(code: int, expected: type[StoreError]) -> None:
    exc = sqlite3.OperationalError("x")
    exc.sqlite_errorcode = code  # type: ignore[misc]
    assert type(sqlite_store._translate(exc)) is expected


def test_translate_non_database_error_is_generic() -> None:
    assert type(sqlite_store._translate(sqlite3.InterfaceError("x"))) is StoreError


def test_rollback_is_skipped_when_sqlite_already_rolled_back(
    store: SqliteEventStore,
) -> None:
    def body() -> None:
        store._live().execute("ROLLBACK")
        raise sqlite3.OperationalError("tras rollback")

    with pytest.raises(StoreError):
        store._transaction(store._live(), body)
    assert store.receive(make_event(0)).status is ReceiptStatus.ACCEPTED


# ---------- ATTACH y extensiones ----------


def test_attach_is_denied(store: SqliteEventStore, tmp_path: Path) -> None:
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        store._live().execute("ATTACH DATABASE ? AS x", (str(tmp_path / "x.db"),))
    assert not (tmp_path / "x.db").exists()


def test_detach_is_denied(store: SqliteEventStore) -> None:
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        store._live().execute("DETACH DATABASE main")


def test_sql_in_payload_is_data(store: SqliteEventStore) -> None:
    payload = {
        "window_id": "00000000-0000-4000-8000-000000000004",
        "reason": "expired",
    }
    # Los campos libres son pocos; el ``sensor_id`` de una puerta es un ``id`` con patrón.
    # Lo que importa: el valor nunca se interpola en SQL.
    event = make_event(0, event_type="maintenance.window_closed", payload=payload, source="edge")
    store.receive(event)
    store.process_inbox()
    assert list(store.replay()) == [event]
    assert store._rows("SELECT count(*) FROM sqlite_master WHERE type = 'table'")[0][0] >= 5


# ---------- migraciones ----------


def test_migrations_are_consecutive_from_one() -> None:
    assert [m.version for m in MIGRATIONS] == list(range(1, len(MIGRATIONS) + 1))
    assert MIGRATIONS[-1].version == LATEST_VERSION
    assert len({m.name for m in MIGRATIONS}) == len(MIGRATIONS)


def test_migration_sha_is_of_its_sql() -> None:
    m = Migration(9, "x", "SELECT 1")
    assert m.sha256 == "e004ebd5b5532a4b85984a62f8ad48a81aa3460c1ca07701f386135d72cdecf5"


def test_migration_n_to_n_plus_one(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS[:1])
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        assert s.schema_version() == 1
        with pytest.raises(StoreError):
            s.anomalies()  # la tabla todavía no existe
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        assert s.schema_version() == LATEST_VERSION
        assert s.anomalies() == []


def test_newer_database_is_refused(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    newer = (*MIGRATIONS, Migration(LATEST_VERSION + 1, "futura", "CREATE TABLE futura (x INT)"))
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", newer)
    SqliteEventStore.open(db, boot_id=BOOT).close()
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS)
    with pytest.raises(MigrationError, match="nuevas"):
        SqliteEventStore.open(db, boot_id=OTHER_BOOT)


def test_changed_migration_is_refused(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    SqliteEventStore.open(db, boot_id=BOOT).close()
    changed = (Migration(1, MIGRATIONS[0].name, MIGRATIONS[0].sql + " "), *MIGRATIONS[1:])
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", changed)
    with pytest.raises(MigrationError, match="no coincide"):
        SqliteEventStore.open(db, boot_id=OTHER_BOOT)


def test_failed_migration_rolls_back(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = LATEST_VERSION + 1
    broken = (*MIGRATIONS, Migration(bad, "rota", "CREATE TABLE ok3 (x INT); SELEC mal"))
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", broken)
    with pytest.raises(MigrationError, match=f"^falló la migración {bad}$"):
        SqliteEventStore.open(db, boot_id=BOOT)
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        assert s.schema_version() == LATEST_VERSION
        assert s._rows("SELECT count(*) FROM sqlite_master WHERE name = 'ok3'")[0][0] == 0


def test_migration_storage_full_is_not_a_migration_error(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = sqlite_store._apply

    def full(conn: sqlite3.Connection, migration: Migration, boot_id: UUID) -> None:
        conn.execute("PRAGMA max_page_count = 2")
        real(conn, migration, boot_id)

    monkeypatch.setattr(sqlite_store, "_apply", full)
    with pytest.raises(StorageFull):
        SqliteEventStore.open(db, boot_id=BOOT)


def test_anomaly_and_receipt_are_immutable() -> None:
    receipt = Receipt(event_id(1), ReceiptStatus.ACCEPTED)
    anomaly = Anomaly("sequence_reused", event_id(1), "d", 0, b"{}")
    with pytest.raises(AttributeError):
        receipt.status = ReceiptStatus.CONFLICT  # type: ignore[misc]
    with pytest.raises(AttributeError):
        anomaly.raw = b""  # type: ignore[misc]
    assert ReceiptStatus("duplicate") is ReceiptStatus.DUPLICATE
