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


# ---------------------------------------------------------------- ADV-0013-02 y 03


def _derived(sequence: int, eid: int, cause: UUID, *, incident: bool) -> Any:
    payload: dict[str, Any]
    if incident:
        event_type = "incident.created"
        payload = {
            "incident_id": "00000000-0000-4000-8000-00000000ccc1",
            "kind": "unauthorized_entry",
            "severity": "high",
            "status": "open",
            "security_state": "ALERT",
            "rule_id": "R-002",
            "rule_version": 1,
            "source_event_ids": [str(cause)],
        }
    else:
        event_type = "security.state_changed"
        payload = {
            "dimension": "security",
            "from_state": "NORMAL",
            "to_state": "ALERT",
            "rule_id": "R-002",
            "rule_version": 1,
            "cause_event_ids": [str(cause)],
        }
    return validate_event(
        {
            "schema_version": "1.0",
            "event_id": f"00000000-0000-4000-8000-{eid:012x}",
            "tenant_id": "sim-tenant",
            "device_id": "sim-edge-01",
            "vehicle_id": "sim-vehicle-01",
            "boot_id": str(BOOT),
            "sequence": sequence,
            "occurred_at": "2026-01-01T00:00:01Z",
            "clock_uncertainty_ms": 0,
            "event_type": event_type,
            "source": "edge",
            "causation_id": str(cause),
            "payload": payload,
        }
    )


@pytest.mark.parametrize("incident", [True, False])
def test_derived_of_a_held_version_source_waits_pending_until_release(
    db: Path, incident: bool
) -> None:
    door = make_event(0, eid=0xD1, event_type="ignition.changed", payload={"ignition_on": True})
    derived = _derived(0, 0x1C1, door.event_id, incident=incident)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _deliver(store, [door, derived])
        store.hold(door.event_id, "schema_version", "unsupported_version")
        # La nube rechaza el derivado en el mismo lote: sigue pending, no held_invalid.
        store.hold(derived.event_id, "missing_source", "invalid")
        state = store.outbox_state()
        assert (state.pending, state.held_version, state.held_invalid) == (1, 1, 0)
        assert store.outbox_batch() == []  # no sale mientras su fuente espera
        store.release_version("1.0")
        assert [i.event_id for i in store.outbox_batch()] == [door.event_id, derived.event_id]


def test_missing_source_without_a_held_source_is_held_invalid(db: Path) -> None:
    door = make_event(0, eid=0xD1, event_type="ignition.changed", payload={"ignition_on": True})
    derived = _derived(0, 0x1C1, door.event_id, incident=True)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _deliver(store, [door, derived])
        store.hold(derived.event_id, "missing_source", "invalid")
        store.hold(UUID(int=99), "missing_source", "invalid")  # no está: no hace nada
        assert store.outbox_state().held_invalid == 1


def test_a_corrupt_row_is_held_and_the_next_call_sends_the_rest(db: Path) -> None:
    events = [make_event(n) for n in range(3)]
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _deliver(store, events)
        store._live().execute(
            "UPDATE journal SET raw_sha256 = ? WHERE event_id = ?",
            ("0" * 64, str(events[0].event_id)),
        )
        with pytest.raises(JournalCorrupted):
            store.outbox_batch()
        assert store.outbox_state().held_invalid == 1
        reason = store._live().execute("SELECT reason FROM outbox WHERE state = 'held_invalid'")
        assert reason.fetchone()[0] == "journal_corrupted"
        assert [i.event_id for i in store.outbox_batch()] == [e.event_id for e in events[1:]]


def test_a_raw_that_is_not_a_blob_reads_as_empty_and_is_held(db: Path) -> None:
    class _Rows:
        def fetchall(self) -> list[tuple[int, str, object, str]]:
            return [(1, "e", "texto", "d")]

    class _Conn:
        def execute(self, sql: str, parameters: Any = ()) -> _Rows:
            del sql, parameters
            return _Rows()

    assert _outbox.pending_rows(_Conn(), 1) == [(1, "e", b"", "d")]


def test_a_damaged_row_that_was_already_held_is_plain_corruption(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si retener no cambió nada (índice desfasado), no es ``JournalRowsHeld`` (V4-0013-02)."""
    events = [make_event(n) for n in range(2)]
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _deliver(store, events)
        store._live().execute(
            "UPDATE journal SET raw_sha256 = ? WHERE event_id = ?",
            ("0" * 64, str(events[0].event_id)),
        )
        monkeypatch.setattr(_outbox, "hold_corrupted", lambda conn, ids: 0)
        with pytest.raises(JournalCorrupted) as caught:
            store.outbox_batch()
        assert not isinstance(caught.value, sqlite_store.JournalRowsHeld)


# ---------------------------------------------------------------------------
# P0 en conflicto (ADV-0013-01/-54)
# ---------------------------------------------------------------------------

PANIC = {"input_id": "panic-1", "mode": "silent"}


def _conflicting_panic(store: SqliteEventStore) -> Any:
    """Un pánico que reusa la secuencia 0 de una fila ya aceptada."""
    _deliver(store, [make_event(0, eid=1)])
    panic = make_event(0, eid=2, event_type="panic.pressed", payload=PANIC)
    store.receive(panic)
    return panic


def test_a_damaged_conflict_mark_is_held_and_never_sent(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        panic = _conflicting_panic(store)
        store._live().execute("UPDATE anomalies SET raw_sha256 = ?", ("0" * 64,))
        with pytest.raises(JournalCorrupted):
            store.outbox_batch()
        state = store._live().execute("SELECT event_id, state, reason FROM outbox_marks")
        assert state.fetchall() == [(str(panic.event_id), "held_invalid", "journal_corrupted")]
        assert [i.event_id for i in store.outbox_batch()] == [make_event(0, eid=1).event_id]


def test_a_conflict_mark_held_by_version_is_released_only_up_to_the_announced_minor(
    db: Path,
) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        panic = _conflicting_panic(store)
        store.hold(panic.event_id, "schema", "unsupported_version")
        assert store.outbox_state().held_version == 1
        # La versión se lee de los bytes guardados de la anomalía.
        raw = store._live().execute("SELECT raw FROM anomalies").fetchone()[0]
        newer = bytes(raw).replace(b'"schema_version":"1.0"', b'"schema_version":"1.5"')
        store._live().execute("UPDATE anomalies SET raw = ?", (newer,))
        store.release_version("1.4")
        assert store.outbox_state().held_version == 1
        store.release_version("1.5")
        assert store.outbox_state().held_version == 0
        assert store.outbox_state().pending >= 1


def test_migration_7_backfills_readable_p0_conflicts_only(db: Path) -> None:
    import sqlite3

    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _deliver(store, [make_event(0, eid=1), make_event(1, eid=3)])
        store.receive(make_event(0, eid=2, event_type="panic.pressed", payload=PANIC))
        store.receive(
            make_event(1, eid=4, event_type="panic.pressed", payload={**PANIC, "input_id": "b"})
        )
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE anomalies SET raw_sha256 = ? WHERE event_id = ?",
        ("0" * 64, str(make_event(1, eid=4).event_id)),
    )
    conn.execute("DROP TABLE outbox")
    conn.execute("DROP VIEW outbox_all")
    conn.execute("DROP TABLE outbox_marks")
    conn.execute("DELETE FROM schema_migrations WHERE version >= 7")
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        marks = store._live().execute("SELECT event_id, state FROM outbox_marks").fetchall()
    assert marks == [(str(make_event(0, eid=2).event_id), "pending")]


def test_an_event_with_the_id_of_a_conflict_mark_is_event_id_reused(db: Path) -> None:
    """V6-0013-02: otro evento con el ``event_id`` con que ya sale un P0 en conflicto no
    entra al journal (chocaría en la nube y trabaría el outbox)."""
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        panic = _conflicting_panic(store)
        other = make_event(5, eid=2, event_type="ignition.changed", payload={"ignition_on": True})
        assert store.receive(other).status is sqlite_store.ReceiptStatus.CONFLICT
        assert [a.kind for a in store.anomalies()] == ["sequence_reused", "event_id_reused"]
        assert [i.event_id for i in store.outbox_batch()].count(panic.event_id) == 1


def test_a_derived_event_in_conflict_is_not_a_conflict_mark(db: Path) -> None:
    """V6-0013-01: el edge reescribe sus derivados con otra secuencia; no salen como marca."""
    payload = {
        "dimension": "security",
        "from_state": "NORMAL",
        "to_state": "ALERT",
        "rule_id": "R-001",
        "rule_version": 1,
        "cause_event_ids": [str(make_event(0, eid=1).event_id)],
    }
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _deliver(store, [make_event(0, eid=1)])
        derived = make_event(
            0, eid=9, event_type="security.state_changed", payload=payload, source="edge"
        )
        assert store.receive(derived).status is sqlite_store.ReceiptStatus.CONFLICT
        assert store._live().execute("SELECT count(*) FROM outbox_marks").fetchone()[0] == 0


def test_present_counts_the_id_of_a_conflict_mark_as_taken(db: Path) -> None:
    """V7-0013-01: el edge no debe elegir para un derivado el ``event_id`` de una marca."""
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        panic = _conflicting_panic(store)
        free = make_event(7, eid=7).event_id
        assert store.present([panic.event_id, free]) == {panic.event_id}


def test_occupied_separates_rows_from_conflict_marks(db: Path) -> None:
    """V7-0013-01: la proyección necesita saber cuál está ocupado solo por una marca."""
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        panic = _conflicting_panic(store)
        row = make_event(0, eid=1).event_id
        assert store.present([row]) == {row}
        assert store.occupied([panic.event_id, row]) == ({row}, {panic.event_id})
