"""L1 (autor): outbox del store (migración 7, SPRINT-04-PLAN §4.2), lo que los specs no tocan."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from _support.events import BOOT, make_event
from guardian_adapters import _outbox, sqlite_store
from guardian_adapters.sqlite_store import MIGRATIONS, JournalCorrupted, SqliteEventStore
from guardian_contracts import validate_event


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


def _deliver(store: SqliteEventStore, events: list[Any]) -> None:
    store.receive_many(events)
    while store.process_inbox():
        pass


def test_outbox_row_that_does_not_match_its_event_is_corruption(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _deliver(store, [make_event(0)])
        store._live().execute("UPDATE outbox SET event_id = ?", (str(UUID(int=7)),))
        with pytest.raises(JournalCorrupted):
            store.outbox_batch()


def test_hold_reason_must_be_text(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        event = make_event(0)
        _deliver(store, [event])
        with pytest.raises(TypeError):
            store.hold(event.event_id, 3, "invalid")  # type: ignore[arg-type]
        assert store.outbox_state().pending == 1


def test_without_migration_7_nothing_is_written_to_the_outbox(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con migraciones recortadas (solo en tests) no hay tabla: ni el journal ni la
    compactación la tocan."""
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", MIGRATIONS[:6])
    payload = {
        "uptime_s": 1,
        "security_state": "NORMAL",
        "connectivity_state": "OFFLINE",
        "power_state": "MAIN",
        "health_state": "HEALTHY",
        "config_version": 1,
        "outbox_backlog": 0,
    }
    beats = [
        make_event(s, event_type="device.heartbeat", payload=payload, source="edge")
        for s in range(0, 6, 2)
    ]
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _deliver(store, beats)
        assert store.schema_version() == 6
        assert len(list(store.journal_since())) == 3
        store.compact_heartbeats()
        tables = (
            store._live().execute("SELECT name FROM sqlite_master WHERE name = 'outbox'").fetchall()
        )
        assert tables == []


@pytest.mark.parametrize("value", ["2.0", "1.", "1.01", "1.1234", "1.x", "1.٣", ""])
def test_parse_minor_rejects_other_text(value: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
        _outbox.parse_minor(value)


def test_parse_minor_rejects_non_text() -> None:
    with pytest.raises(TypeError):
        _outbox.parse_minor(1.2)  # type: ignore[arg-type]


def test_parse_minor_compares_as_number() -> None:
    assert _outbox.parse_minor("1.10") == 10
    assert _outbox.parse_minor("1.0") == 0


def test_schema_minor_reads_the_stored_version() -> None:
    event = validate_event(
        {**make_event(0).model_dump(mode="json", exclude_none=True), "schema_version": "1.1"}
    )
    from guardian_contracts import serialize_event

    assert _outbox.schema_minor(serialize_event(event)) == 1


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "3"])
def test_outbox_batch_limits_must_be_positive_integers(db: Path, bad: object) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
            store.outbox_batch(limit=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
            store.outbox_batch(max_bytes=bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [str(UUID(int=1)), 1, None])
def test_event_ids_must_be_uuids(db: Path, bad: object) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        with pytest.raises(TypeError):
            store.mark_synced([bad])  # type: ignore[list-item]
        with pytest.raises(TypeError):
            store.hold(bad, "x", "invalid")  # type: ignore[arg-type]
