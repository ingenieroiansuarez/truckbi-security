"""Especificación de los errores, permisos, `fault_hook` y abuso del `SqliteEventStore`.

Fuente: SPRINT-02-PLAN §4.2 (errores `UnsafePath`, `StoreLocked`, `JournalCorrupted`,
`StorageFull`, `MigrationError`; modos `0o700`/`0o600`; `fault_hook`; abuso), ADR-0003
(WAL, un solo escritor, `integrity_check` al abrir, commit antes del ACK) y ROADMAP
Sprint 2 (seguridad: rutas, inyección SQL vía payload, permisos).

Varios casos necesitan provocar fallas que la API no expone; se hacen desde fuera, como
lo haría el entorno: otra conexión `sqlite3` o bytes editados con el store cerrado
(base corrupta, fila alterada), otro proceso (escritor concurrente) y `PRAGMA
max_page_count` sobre la conexión del store (disco lleno; ver la ambigüedad registrada
en el informe del especificador).

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_adapters import sqlite_store
from guardian_contracts import serialize_event

pytestmark = pytest.mark.spec

# Se importa el módulo (no sus nombres) para que el orden de imports no dependa de que exista.
LATEST_VERSION = sqlite_store.LATEST_VERSION
MIGRATIONS = sqlite_store.MIGRATIONS
JournalCorrupted = sqlite_store.JournalCorrupted
Migration = sqlite_store.Migration
MigrationError = sqlite_store.MigrationError
ReceiptStatus = sqlite_store.ReceiptStatus
SqliteEventStore = sqlite_store.SqliteEventStore
StorageFull = sqlite_store.StorageFull
StoreError = sqlite_store.StoreError
StoreLocked = sqlite_store.StoreLocked
UnsafePath = sqlite_store.UnsafePath

ACCEPTED = ReceiptStatus.ACCEPTED
DUPLICATE = ReceiptStatus.DUPLICATE


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


def _open(db: Path, spec: SimpleNamespace, n: int, **kwargs: Any) -> SqliteEventStore:
    return SqliteEventStore.open(db, boot_id=spec.boot_uuid(n), **kwargs)


def _seed(db: Path, spec: SimpleNamespace, count: int, *, process: bool = True) -> None:
    with _open(db, spec, 1) as store:
        store.receive_many([spec.journal_event(n) for n in range(count)])
        if process:
            store.process_inbox()


def _checkpoint(db: Path) -> None:
    """Pasa el WAL a la base principal con el store cerrado (otra conexión, como un operador)."""
    raw = sqlite3.connect(db)
    try:
        raw.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    finally:
        raw.close()


def _assert_corrupted(db: Path, spec: SimpleNamespace, n: int) -> None:
    """`JournalCorrupted` al abrir (integrity_check) o, a más tardar, al hacer replay."""
    with pytest.raises(JournalCorrupted), _open(db, spec, n) as store:
        list(store.replay())


# ---------------------------------------------------------------------------
# Jerarquía de errores
# ---------------------------------------------------------------------------


def test_every_store_error_inherits_from_store_error() -> None:
    assert issubclass(StoreError, Exception)
    for error in (UnsafePath, StoreLocked, JournalCorrupted, StorageFull, MigrationError):
        assert issubclass(error, StoreError)
        assert error is not StoreError


# ---------------------------------------------------------------------------
# UnsafePath
# ---------------------------------------------------------------------------


def test_symlink_to_regular_file_is_unsafe(tmp_path: Path, spec: SimpleNamespace) -> None:
    target = tmp_path / "real.db"
    _seed(target, spec, 1)
    before = target.read_bytes()
    link = tmp_path / "link.db"
    link.symlink_to(target)
    with pytest.raises(UnsafePath):
        _open(link, spec, 2)
    assert target.read_bytes() == before
    assert link.is_symlink()


def test_dangling_symlink_is_unsafe_and_target_not_created(
    tmp_path: Path, spec: SimpleNamespace
) -> None:
    target = tmp_path / "elsewhere" / "victim.db"
    target.parent.mkdir()
    link = tmp_path / "journal.db"
    link.symlink_to(target)
    with pytest.raises(UnsafePath):
        _open(link, spec, 1)
    assert not target.exists()
    assert sorted(p.name for p in target.parent.iterdir()) == []


def test_path_that_is_a_directory_is_unsafe(tmp_path: Path, spec: SimpleNamespace) -> None:
    folder = tmp_path / "journal.db"
    folder.mkdir()
    with pytest.raises(UnsafePath):
        _open(folder, spec, 1)


def test_path_that_is_a_fifo_is_unsafe(tmp_path: Path, spec: SimpleNamespace) -> None:
    fifo = tmp_path / "journal.db"
    os.mkfifo(fifo)
    with pytest.raises(UnsafePath):
        _open(fifo, spec, 1)
    assert stat.S_ISFIFO(fifo.lstat().st_mode)


def test_parent_that_is_not_a_directory_is_unsafe(tmp_path: Path, spec: SimpleNamespace) -> None:
    parent = tmp_path / "not-a-dir"
    parent.write_bytes(b"x")
    with pytest.raises(UnsafePath):
        _open(parent / "journal.db", spec, 1)
    assert parent.read_bytes() == b"x"


# ---------------------------------------------------------------------------
# StoreLocked: un solo escritor (ADR-0003)
# ---------------------------------------------------------------------------


def test_second_writer_in_same_process_is_locked(db: Path, spec: SimpleNamespace) -> None:
    with _open(db, spec, 1) as first:
        with pytest.raises(StoreLocked):
            _open(db, spec, 2)
        # El primero sigue funcionando.
        assert first.receive(spec.journal_event(0)).status == ACCEPTED
    with _open(db, spec, 3) as again:
        assert again.inbox_pending() == 1
        # El intento bloqueado no quedó registrado como arranque.
        assert again.boots() == [spec.boot_uuid(1), spec.boot_uuid(3)]


_CHILD_OPEN = """
import sys
from pathlib import Path
from uuid import UUID
from guardian_adapters.sqlite_store import SqliteEventStore, StoreLocked
try:
    store = SqliteEventStore.open(Path(sys.argv[1]), boot_id=UUID(sys.argv[2]))
except StoreLocked:
    print("locked")
else:
    store.close()
    print("opened")
"""


def _open_in_child(db: Path, spec: SimpleNamespace, n: int) -> str:
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD_OPEN, str(db), str(spec.boot_uuid(n))],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def test_second_writer_in_other_process_is_locked(db: Path, spec: SimpleNamespace) -> None:
    with _open(db, spec, 1) as store:
        store.receive(spec.journal_event(0))
        assert _open_in_child(db, spec, 2) == "locked"
        assert store.receive(spec.journal_event(1)).status == ACCEPTED
    assert _open_in_child(db, spec, 3) == "opened"


# ---------------------------------------------------------------------------
# JournalCorrupted
# ---------------------------------------------------------------------------


def test_file_that_is_not_a_database_is_corrupted(db: Path, spec: SimpleNamespace) -> None:
    db.parent.mkdir(mode=0o700)
    db.write_bytes(b"esto no es una base sqlite " * 200)
    _assert_corrupted(db, spec, 1)
    # No se "repara" en silencio empezando una base vacía.
    _assert_corrupted(db, spec, 2)


def test_damaged_pages_fail_integrity_check(db: Path, spec: SimpleNamespace) -> None:
    _seed(db, spec, 200)
    _checkpoint(db)
    data = bytearray(db.read_bytes())
    page_size = int.from_bytes(data[16:18], "big")
    page_size = 65536 if page_size == 1 else page_size
    assert len(data) > 2 * page_size, "la base sembrada debe tener varias páginas"
    data[page_size:] = b"\xa5" * (len(data) - page_size)
    db.write_bytes(bytes(data))
    _assert_corrupted(db, spec, 2)
    _assert_corrupted(db, spec, 3)


def test_stored_row_that_breaks_the_contract_is_corrupted_on_read(
    db: Path, spec: SimpleNamespace
) -> None:
    """Una fila alterada (mismo largo, página sana) falla al revalidarla con `parse_event`."""
    event = spec.journal_event(0, payload={"ignition_on": True})
    with _open(db, spec, 1) as store:
        store.receive(event)
        store.process_inbox()
    _checkpoint(db)
    original = b'"ignition_on":true'
    assert original in serialize_event(event)
    data = db.read_bytes()
    assert data.count(original) >= 1, "el journal debe guardar el JSON canónico del evento"
    db.write_bytes(data.replace(original, b'"ignition_on":"no"'))
    _assert_corrupted(db, spec, 2)


# ---------------------------------------------------------------------------
# StorageFull: nada de la llamada queda confirmado
# ---------------------------------------------------------------------------


def _limit_pages(monkeypatch: pytest.MonkeyPatch, margin: int) -> list[int]:
    """Toda conexión `sqlite3` nueva queda con `max_page_count` = páginas actuales + margen."""
    real_connect = sqlite3.connect
    seen: list[int] = []

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        conn = real_connect(*args, **kwargs)
        pages = int(conn.execute("PRAGMA page_count").fetchone()[0])
        conn.execute(f"PRAGMA max_page_count = {pages + margin:d}").fetchall()
        seen.append(pages)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect)
    return seen


def test_storage_full_on_receive_confirms_nothing(
    db: Path, spec: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(db, spec, 1, process=False)
    accepted = 0
    failing = None
    with monkeypatch.context() as patch:
        seen = _limit_pages(patch, margin=8)
        store = _open(db, spec, 2)
        assert seen, "el store debe abrir su base con sqlite3.connect"
        for n in range(1, 5000):
            event = spec.journal_event(n)
            try:
                receipt = store.receive(event)
            except StorageFull:
                failing = event
                break
            assert receipt.status == ACCEPTED
            accepted += 1
        store.close()
    assert failing is not None, "la base limitada debía llenarse"
    with _open(db, spec, 3) as store:
        assert store.inbox_pending() == 1 + accepted
        assert store.next_sequence("sim-device-01") == failing.sequence
        assert store.receive(failing).status == ACCEPTED


def test_storage_full_on_receive_many_is_all_or_nothing(
    db: Path, spec: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(db, spec, 1, process=False)
    accepted = 0
    failed_batch: list[Any] = []
    with monkeypatch.context() as patch:
        _limit_pages(patch, margin=6)
        store = _open(db, spec, 2)
        start = 1
        for _ in range(500):
            batch = [spec.journal_event(n) for n in range(start, start + 25)]
            try:
                receipts = store.receive_many(batch)
            except StorageFull:
                failed_batch = batch
                break
            assert [r.status for r in receipts] == [ACCEPTED] * len(batch)
            accepted += len(batch)
            start += len(batch)
        store.close()
    assert failed_batch, "la base limitada debía llenarse"
    with _open(db, spec, 3) as store:
        assert store.inbox_pending() == 1 + accepted
        assert store.next_sequence("sim-device-01") == failed_batch[0].sequence
        assert store.process_inbox() == 1 + accepted
        ids = {e.event_id for e in store.replay()}
        assert not ids & {e.event_id for e in failed_batch}


# ---------------------------------------------------------------------------
# MigrationError
# ---------------------------------------------------------------------------


def test_database_newer_than_code_is_migration_error(
    db: Path, spec: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    future = Migration(
        version=LATEST_VERSION + 1,
        name="spec_future",
        sql="CREATE TABLE spec_future (x INTEGER);",
    )
    with monkeypatch.context() as patch:
        patch.setattr(sqlite_store, "MIGRATIONS", (*MIGRATIONS, future))
        patch.setattr(sqlite_store, "LATEST_VERSION", LATEST_VERSION + 1)
        with _open(db, spec, 1) as store:
            assert store.schema_version() == LATEST_VERSION + 1
            store.receive(spec.journal_event(0))
    with pytest.raises(MigrationError):
        _open(db, spec, 2)


def test_applied_migration_with_other_checksum_is_migration_error(
    db: Path, spec: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(db, spec, 1)
    last = MIGRATIONS[-1]
    altered = Migration(
        version=last.version,
        name=last.name,
        sql=last.sql + "\nCREATE TABLE spec_tampered (x INTEGER);\n",
    )
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", (*MIGRATIONS[:-1], altered))
    with pytest.raises(MigrationError):
        _open(db, spec, 2)


# ---------------------------------------------------------------------------
# Permisos y modo WAL
# ---------------------------------------------------------------------------


@pytest.fixture
def open_umask() -> Iterator[None]:
    """umask 0: los modos tienen que salir del store, no del entorno."""
    old = os.umask(0)
    try:
        yield
    finally:
        os.umask(old)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


@pytest.mark.usefixtures("open_umask")
def test_new_parent_dir_is_0700_and_files_are_0600(db: Path, spec: SimpleNamespace) -> None:
    assert not db.parent.exists()
    with _open(db, spec, 1) as store:
        store.receive_many([spec.journal_event(n) for n in range(3)])
        assert _mode(db.parent) == 0o700
        assert _mode(db) == 0o600
        wal = db.with_name(db.name + "-wal")
        assert wal.exists(), "en modo WAL, con escrituras y el store abierto, existe el -wal"
        siblings = [p for p in db.parent.iterdir() if p.name.startswith(db.name)]
        for path in siblings:
            assert _mode(path) == 0o600, path.name
    for path in db.parent.iterdir():
        if path.name.startswith(db.name):
            assert _mode(path) == 0o600, path.name


def test_database_is_left_in_wal_mode(db: Path, spec: SimpleNamespace) -> None:
    _seed(db, spec, 1)
    raw = sqlite3.connect(db)
    try:
        mode = raw.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        raw.close()
    assert str(mode).lower() == "wal"


# ---------------------------------------------------------------------------
# fault_hook: costura de simulación antes y después del commit
# ---------------------------------------------------------------------------


class SimulatedCrash(Exception):  # noqa: N818 (nombre del dominio de la simulación)
    pass


class Hook:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.raise_at: str | None = None

    def __call__(self, stage: str) -> None:
        self.calls.append(stage)
        if stage == self.raise_at:
            raise SimulatedCrash(stage)


def _hooked(db: Path, spec: SimpleNamespace, n: int) -> tuple[SqliteEventStore, Hook]:
    hook = Hook()
    store = _open(db, spec, n, fault_hook=hook)
    hook.calls.clear()
    return store, hook


def test_hook_called_before_and_after_commit_of_each_receive(
    db: Path, spec: SimpleNamespace
) -> None:
    store, hook = _hooked(db, spec, 1)
    with store:
        store.receive(spec.journal_event(0))
        assert hook.calls == ["before_commit", "after_commit"]
        hook.calls.clear()
        store.receive_many([spec.journal_event(n) for n in (1, 2, 3)])
        assert hook.calls == ["before_commit", "after_commit"]


def test_hook_none_is_allowed(db: Path, spec: SimpleNamespace) -> None:
    with _open(db, spec, 1, fault_hook=None) as store:
        assert store.receive(spec.journal_event(0)).status == ACCEPTED


def test_crash_before_commit_confirms_nothing_and_kills_the_store(
    db: Path, spec: SimpleNamespace
) -> None:
    store, hook = _hooked(db, spec, 1)
    store.receive(spec.journal_event(0))
    hook.raise_at = "before_commit"
    with pytest.raises(SimulatedCrash):
        store.receive(spec.journal_event(1))
    with pytest.raises(StoreError):
        store.receive(spec.journal_event(2))
    # Como un proceso muerto: el escritor quedó libre y hay que abrir otro store.
    with _open(db, spec, 2) as fresh:
        assert fresh.inbox_pending() == 1
        assert fresh.next_sequence("sim-device-01") == 1
        assert fresh.receive(spec.journal_event(1)).status == ACCEPTED
        assert fresh.boots() == [spec.boot_uuid(1), spec.boot_uuid(2)]


def test_crash_after_commit_keeps_the_event(db: Path, spec: SimpleNamespace) -> None:
    store, hook = _hooked(db, spec, 1)
    hook.raise_at = "after_commit"
    with pytest.raises(SimulatedCrash):
        store.receive(spec.journal_event(0))
    with pytest.raises(StoreError):
        store.receive(spec.journal_event(1))
    with _open(db, spec, 2) as fresh:
        assert fresh.inbox_pending() == 1
        assert fresh.next_sequence("sim-device-01") == 1
        # La fuente no recibió ACK y lo vuelve a entregar: ya estaba.
        assert fresh.receive(spec.journal_event(0)).status == DUPLICATE
        assert fresh.inbox_pending() == 1


def test_crash_before_commit_of_a_batch_confirms_none_of_it(
    db: Path, spec: SimpleNamespace
) -> None:
    store, hook = _hooked(db, spec, 1)
    hook.raise_at = "before_commit"
    batch = [spec.journal_event(n) for n in range(4)]
    with pytest.raises(SimulatedCrash):
        store.receive_many(batch)
    with _open(db, spec, 2) as fresh:
        assert fresh.inbox_pending() == 0
        assert fresh.next_sequence("sim-device-01") == 0
        assert [r.status for r in fresh.receive_many(batch)] == [ACCEPTED] * 4


def test_crash_after_commit_of_a_batch_keeps_all_of_it(db: Path, spec: SimpleNamespace) -> None:
    store, hook = _hooked(db, spec, 1)
    hook.raise_at = "after_commit"
    batch = [spec.journal_event(n) for n in range(4)]
    with pytest.raises(SimulatedCrash):
        store.receive_many(batch)
    with _open(db, spec, 2) as fresh:
        assert fresh.inbox_pending() == 4
        assert [r.status for r in fresh.receive_many(batch)] == [DUPLICATE] * 4


def test_crash_after_commit_then_process_inbox_has_no_duplicates(
    db: Path, spec: SimpleNamespace
) -> None:
    store, hook = _hooked(db, spec, 1)
    store.receive(spec.journal_event(0))
    hook.raise_at = "after_commit"
    with pytest.raises(SimulatedCrash):
        store.receive(spec.journal_event(1))
    with _open(db, spec, 2) as fresh:
        fresh.receive(spec.journal_event(1))
        fresh.receive(spec.journal_event(2))
        assert fresh.process_inbox() == 3
        assert [e.sequence for e in fresh.replay()] == [0, 1, 2]


# ---------------------------------------------------------------------------
# Abuso: los valores nunca se interpolan en SQL; rutas raras
# ---------------------------------------------------------------------------


def test_sql_like_values_are_stored_literally(db: Path, spec: SimpleNamespace) -> None:
    """El schema solo deja `[a-z0-9-]` en los id: `--` es comentario SQL si se interpolara."""
    tricky = "x--drop-table-journal--"
    events = [
        spec.journal_event(
            0,
            device_id=tricky,
            event_type="door.opened",
            payload={"door": "driver", "sensor_id": "door--1-or-1-1--"},
        ),
        spec.journal_event(1, device_id="a--", vehicle_id="v--", tenant_id="t--"),
    ]
    with _open(db, spec, 1) as store:
        assert [r.status for r in store.receive_many(events)] == [ACCEPTED, ACCEPTED]
        store.process_inbox()
        assert store.next_sequence(tricky) == 1
        assert store.next_sequence("a--") == 2
    with _open(db, spec, 2) as store:
        got = sorted(serialize_event(e) for e in store.replay())
        assert got == sorted(serialize_event(e) for e in events)
        assert [e.device_id for e in store.replay(tricky)] == [tricky]
        assert store.next_sequence("' OR 1=1 --") == 0
        assert list(store.replay("' OR '1'='1")) == []


@pytest.mark.parametrize(
    "dirname",
    ['it\'s a "dir"', "q?mode=ro&cache=shared#frag", "pct %41%00x", "file:dir", "sp ace"],
)
def test_odd_directory_names_are_paths_not_uris(
    tmp_path: Path, spec: SimpleNamespace, dirname: str
) -> None:
    db = tmp_path / dirname / "journal.db"
    with _open(db, spec, 1) as store:
        store.receive(spec.journal_event(0))
    assert db.is_file()
    assert sorted(p.name for p in tmp_path.iterdir()) == [dirname]
    with _open(db, spec, 2) as store:
        assert store.inbox_pending() == 1


def test_open_rejects_wrong_argument_types(db: Path, spec: SimpleNamespace) -> None:
    call: Callable[..., Any] = SqliteEventStore.open
    with pytest.raises(TypeError):
        call(db, spec.boot_uuid(1))  # boot_id es solo por nombre
