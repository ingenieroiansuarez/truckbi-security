"""L1 (autor): API del store para la proyección viva (ADR-0017, SPRINT-03-PLAN §6.4).

``journal_since`` (orden de commit), ``p0_conflict_marks`` (migración 6) y ``has_event``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from _support.events import BOOT, event_id, make_event
from guardian_adapters import sqlite_store
from guardian_adapters.sqlite_store import (
    MIGRATIONS,
    ConflictMark,
    JournalCorrupted,
    JournalEntry,
    ReceiptStatus,
    SqliteEventStore,
)

PANIC = {"input_id": "panic-1", "mode": "silent"}


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


def _panic(sequence: int, eid: int, device_id: str = "sim-device-01") -> object:
    return make_event(
        sequence, eid=eid, event_type="panic.pressed", payload=PANIC, device_id=device_id
    )


# ---------- journal_since ----------


def test_journal_since_follows_commit_order_not_device_order(db: Path) -> None:
    # Un dispositivo "b" que llega primero queda antes en el orden de commit, aunque
    # ``replay`` lo ordene después de "a".
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0, eid=10, device_id="sim-device-b"))
        store.receive(make_event(0, eid=20, device_id="sim-device-a"))
        store.process_inbox()
        entries = list(store.journal_since())
        assert [e.event.device_id for e in entries] == ["sim-device-b", "sim-device-a"]
        assert [e.position for e in entries] == [1, 2]
        assert [e.device_id for e in store.replay()] == ["sim-device-a", "sim-device-b"]


def test_journal_since_skips_up_to_the_given_position(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(n) for n in range(4)])
        store.process_inbox()
        assert [e.position for e in store.journal_since(2)] == [3, 4]
        assert list(store.journal_since(4)) == []


def test_journal_since_does_not_see_the_inbox(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        assert list(store.journal_since()) == []
        store.process_inbox()
        assert list(store.journal_since()) == [JournalEntry(1, make_event(0))]


def test_journal_since_reads_in_chunks(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite_store, "_READ_CHUNK", 2)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(n) for n in range(5)])
        store.process_inbox()
        assert [e.event.sequence for e in store.journal_since()] == [0, 1, 2, 3, 4]


def test_journal_since_rejects_a_row_whose_digest_changed(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.process_inbox()
        store._live().execute("UPDATE journal SET raw_sha256 = 'x' WHERE position = 1")
        with pytest.raises(JournalCorrupted, match="huella"):
            list(store.journal_since())


def test_journal_since_rejects_a_row_that_does_not_match_its_event(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.process_inbox()
        store._live().execute("UPDATE journal SET sequence = 9 WHERE position = 1")
        with pytest.raises(JournalCorrupted, match="no coincide con su evento"):
            list(store.journal_since())


@pytest.mark.parametrize(
    ("column", "value"),
    [("event_id", str(event_id(99))), ("device_id", "otro"), ("sequence", 9)],
)
def test_journal_since_checks_each_identity_column(db: Path, column: str, value: object) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.process_inbox()
        conn = store._live()
        conn.execute(f"UPDATE journal SET {column} = ? WHERE position = 1", (value,))  # noqa: S608
        with pytest.raises(JournalCorrupted):
            list(store.journal_since())


# ---------- p0_conflict_marks y migración 6 ----------


def test_conflict_mark_records_the_last_journal_position(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(0), make_event(1)])
        store.process_inbox()
        panic = _panic(0, 900)
        assert store.receive(panic).status is ReceiptStatus.CONFLICT  # type: ignore[arg-type]
        marks = store.p0_conflict_marks()
        assert marks == (ConflictMark(2, panic, marks[0].mark_id, 2),)  # type: ignore[arg-type]
        assert marks[0].mark_id == 1


def test_conflict_mark_before_any_row_is_after_position_zero(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))  # en el inbox: el journal sigue vacío
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        assert [m.after_position for m in store.p0_conflict_marks()] == [0]


def test_conflict_marks_keep_detection_order_and_skip_non_p0(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.process_inbox()
        store.receive(make_event(0, eid=500))  # no P0 en conflicto: no es marca
        store.receive(_panic(0, 901))  # type: ignore[arg-type]
        store.receive(make_event(1))
        store.process_inbox()
        store.receive(_panic(1, 902))  # type: ignore[arg-type]
        marks = store.p0_conflict_marks()
        assert [(m.after_position, m.event.event_id) for m in marks] == [
            (1, event_id(901)),
            (2, event_id(902)),
        ]
        assert [m.mark_id for m in marks] == [2, 3]


def test_damaged_anomaly_is_not_a_mark_but_still_counts_as_damage(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        store.receive(_panic(0, 901))  # type: ignore[arg-type]
        store._live().execute("UPDATE anomalies SET raw_sha256 = 'x' WHERE id = 1")
        assert [m.event.event_id for m in store.p0_conflict_marks()] == [event_id(901)]
        assert store.p0_conflicts().damaged == 1


def test_migration_6_adds_after_position_with_the_last_row(db: Path) -> None:
    sixth = MIGRATIONS[5]
    assert (sixth.version, sixth.name, sixth.after) == (6, "anomaly_after_position", None)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        store.receive_many([make_event(1), make_event(2)])
        store.process_inbox()
    # La base como la dejaba la versión 5: sin la columna ni el outbox de la 7.
    conn = sqlite3.connect(db)
    conn.execute("DROP INDEX anomalies_after_arrival")
    for column in ("after_position", "after_arrival", "reduce_after"):
        conn.execute(f"ALTER TABLE anomalies DROP COLUMN {column}")
    conn.execute("DROP TABLE outbox")
    conn.execute("DROP VIEW outbox_all")
    conn.execute("DROP TABLE outbox_marks")
    conn.execute("DELETE FROM schema_migrations WHERE version >= 6")
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        assert store.schema_version() == 7
        assert [m.after_position for m in store.p0_conflict_marks()] == [3]


def test_migration_6_on_an_empty_journal_backfills_zero(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
    conn = sqlite3.connect(db)
    conn.execute("DROP INDEX anomalies_after_arrival")
    for column in ("after_position", "after_arrival", "reduce_after"):
        conn.execute(f"ALTER TABLE anomalies DROP COLUMN {column}")
    conn.execute("DROP TABLE outbox")
    conn.execute("DROP VIEW outbox_all")
    conn.execute("DROP TABLE outbox_marks")
    conn.execute("DELETE FROM schema_migrations WHERE version >= 6")
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        assert [m.after_position for m in store.p0_conflict_marks()] == [0]


def test_after_position_cannot_be_negative(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        with pytest.raises(sqlite3.IntegrityError):
            store._live().execute("UPDATE anomalies SET after_position = -1")


# ---------- has_event ----------


def test_has_event_sees_inbox_and_journal(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        assert not store.has_event(event_id(1))
        store.receive(make_event(0))
        assert store.has_event(event_id(1))  # en el inbox
        store.process_inbox()
        assert store.has_event(event_id(1))  # en el journal
        assert not store.has_event(event_id(2))


def test_has_event_does_not_count_a_conflict(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        assert not store.has_event(event_id(900))


def test_after_position_does_not_go_back_when_the_last_row_is_deleted(db: Path) -> None:
    # Se usa la última posición asignada, no la última fila que queda (una compactación de
    # latidos puede borrar la última fila): las marcas quedan en orden de detección.
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(0), make_event(1)])
        store.process_inbox()
        store._live().execute("DELETE FROM journal WHERE position = 2")
        store.receive(_panic(0, 900))  # type: ignore[arg-type]
        assert [m.after_position for m in store.p0_conflict_marks()] == [2]


def test_inbox_of_lists_a_device_events_still_in_the_inbox(db: Path) -> None:
    # V5-0011-02: lo de un dispositivo que quedó en el inbox, en orden de llegada.
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        assert store.inbox_of("sim-device-01") == []
        store.receive_many([make_event(0), make_event(1), make_event(2, device_id="other-01")])
        assert [e.event_id for e in store.inbox_of("sim-device-01")] == [event_id(1), event_id(2)]
        assert [e.event_id for e in store.inbox_of("other-01")] == [event_id(3)]
        store.process_inbox()
        assert store.inbox_of("sim-device-01") == []


def test_present_lists_the_confirmed_ids_in_one_read(db: Path) -> None:
    # V6-0011-02: qué candidatos están, en el journal o en el inbox.
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        assert store.present([]) == set()
        store.receive(make_event(0))
        store.process_inbox()
        store.receive(make_event(1))
        ids = [event_id(1), event_id(2), event_id(3)]
        assert store.present(ids) == {event_id(1), event_id(2)}


def test_inbox_of_skips_a_damaged_row(db: Path) -> None:
    # V6-0011-01: una fila dañada no se devuelve ni lanza; process_inbox la aparta.
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(0), make_event(1)])
        store._live().execute(
            "UPDATE inbox SET raw_sha256 = ? WHERE event_id = ?", ("0" * 64, str(event_id(1)))
        )
        assert [e.event_id for e in store.inbox_of("sim-device-01")] == [event_id(2)]
