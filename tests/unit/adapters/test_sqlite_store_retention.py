"""L1: presupuesto, sub-reservas P0, agregación y compactación del store (ADR-0012), autor.

SQLite real. El reloj del store es un reloj de prueba que solo avanza cuando el test lo
pide: las ventanas de agregación dependen de él y no de ``occurred_at``.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from _support.events import BOOT, make_event
from guardian_adapters import _retention, sqlite_store
from guardian_adapters.sqlite_store import (
    ANOMALY_FULL_LIMIT,
    MIGRATIONS,
    Compaction,
    FloodWindow,
    JournalCorrupted,
    ReceiptStatus,
    SqliteEventStore,
)
from guardian_contracts import GuardianEvent, serialize_event
from guardian_domain.retention import RetentionClass, RetentionPolicy

S = ReceiptStatus
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000c4")
T0 = datetime(2026, 1, 1, tzinfo=UTC)


class Clock:
    def __init__(self, at: datetime = T0) -> None:
        self.at = at

    def now(self) -> datetime:
        return self.at

    def advance(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def clock() -> Clock:
    return Clock()


def _at(event: GuardianEvent, seconds: int) -> GuardianEvent:
    stamp = (T0 + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return event.model_copy(update={"occurred_at": stamp})


def failed(seq: int, reason: str = "bad_pin", *, eid: int | None = None, at: int = 0) -> Any:
    payload = {"method": "nfc_pin", "reason": reason, "attempt_count": 1}
    event = make_event(seq, eid=eid, event_type="identity.failed", payload=payload, source="edge")
    return _at(event, at)


def tamper(seq: int, kind: str = "enclosure_open", *, eid: int | None = None) -> Any:
    payload = {"sensor_id": "sim-tamper-1", "kind": kind}
    return make_event(seq, eid=eid, event_type="tamper.detected", payload=payload)


def panic(seq: int, *, eid: int | None = None) -> Any:
    payload = {"input_id": "panic-1", "mode": "silent"}
    return make_event(seq, eid=eid, event_type="panic.pressed", payload=payload)


def config(seq: int) -> Any:
    payload = {"config_version": 1, "sha256": "a" * 64, "signed_by": "key-sim-1"}
    return make_event(seq, event_type="config.applied", payload=payload, source="edge")


def heartbeat(seq: int, *, at: int = 0, health: str = "HEALTHY", eid: int | None = None) -> Any:
    payload = {
        "uptime_s": seq,
        "security_state": "NORMAL",
        "connectivity_state": "OFFLINE",
        "power_state": "MAIN",
        "health_state": health,
        "config_version": 1,
        "outbox_backlog": 0,
    }
    event = make_event(seq, eid=eid, event_type="device.heartbeat", payload=payload, source="edge")
    return _at(event, at)


def size(event: GuardianEvent) -> int:
    return len(serialize_event(event))


def _open(db: Path, clock: Clock, policy: RetentionPolicy | None = None, **kw: Any) -> Any:
    return SqliteEventStore.open(db, boot_id=BOOT, policy=policy, clock=clock, **kw)


def _sql(store: SqliteEventStore, sql: str, params: tuple[object, ...] = ()) -> list[Any]:
    return store._live().execute(sql, params).fetchall()


def _summaries(store: SqliteEventStore) -> list[GuardianEvent]:
    store.process_inbox()
    return [e for e in store.replay() if "aggregate" in e.payload]


N3 = RetentionPolicy(flood_individual_limit=3)


# ---------------------------------------------------------------- apertura


def test_policy_must_be_a_policy(db: Path, clock: Clock) -> None:
    with pytest.raises(TypeError, match="policy debe ser RetentionPolicy"):
        _open(db, clock, policy={"total_bytes": 1})  # type: ignore[arg-type]


def test_default_clock_is_the_system_utc_clock(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(failed(0))
        (window,) = store.open_flood_windows()
    assert abs(window.started_at - datetime.now(UTC)) < timedelta(minutes=5)
    assert sqlite_store._SystemClock().now().tzinfo is UTC


def test_open_failure_while_closing_windows_releases_the_writer(
    db: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: object, **__: object) -> int:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(_retention, "close_windows", boom)
    with pytest.raises(sqlite_store.StoreError):
        _open(db, clock)
    monkeypatch.undo()
    _open(db, clock).close()  # el escritor quedó libre


def test_migration_4_backfills_usage_of_an_older_database(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([make_event(0), make_event(1), panic(2)])
        store.process_inbox()
        store.receive(make_event(3))  # queda en el inbox
        store.receive(make_event(0, eid=900))  # anomalía
        conn = store._live()
        conn.execute("UPDATE inbox SET raw = X'7b7d'")  # ilegible: va a ``anomalies``
        conn.execute("DELETE FROM usage")
        sqlite_store._backfill_usage(conn)
        by_class = store.budget().by_class
    assert by_class["context"] == 2 * size(make_event(0))
    assert by_class["critical"] == size(panic(2))
    assert by_class["anomalies"] == size(make_event(0, eid=900)) + 2


def test_migration_4_backfill_classifies_a_readable_inbox_row(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive(panic(0))
        conn = store._live()
        conn.execute("DELETE FROM usage")
        sqlite_store._backfill_usage(conn)
        assert store.budget().by_class["critical"] == size(panic(0))


def test_migration_4_is_the_last_and_runs_its_python_step() -> None:
    fourth = MIGRATIONS[3]
    assert (fourth.version, fourth.after) == (4, sqlite_store._backfill_usage)
    assert sqlite_store._MARK_SINCE == 4


# ---------------------------------------------------------------- agregación


def test_first_n_are_stored_then_aggregated(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        statuses = [store.receive(failed(i)).status for i in range(5)]
        assert statuses == [S.ACCEPTED] * 3 + [S.AGGREGATED] * 2
        assert store.next_sequence("sim-device-01") == 5
        assert store.open_flood_windows() == [FloodWindow("identity.failed", "bad_pin", T0, 3, 2)]
        assert store.inbox_pending() == 3
        assert store.budget().aggregated == 2


def test_each_reason_has_its_own_window(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(4):
            store.receive(failed(i, "bad_pin"))
        assert store.receive(failed(4, "locked_out")).status is S.ACCEPTED
        assert store.receive(tamper(5)).status is S.ACCEPTED
        reasons = [(w.event_type, w.reason, w.aggregated) for w in store.open_flood_windows()]
    assert reasons == [
        ("identity.failed", "bad_pin", 1),
        ("identity.failed", "locked_out", 0),
        ("tamper.detected", "enclosure_open", 0),
    ]


def test_summary_when_the_window_expires(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(3):
            store.receive(failed(i, at=i))
        first = failed(3, at=50)
        store.receive(first)
        store.receive(failed(4, at=20))  # llega después pero ocurrió antes
        store.receive(failed(5, at=40))
        clock.advance(599)
        store.receive(make_event(6))
        assert store.open_flood_windows()[0].aggregated == 3  # todavía abierta
        clock.advance(1)
        store.receive(make_event(7))
        assert store.open_flood_windows() == []
        (summary,) = _summaries(store)
    assert summary.schema_version == "1.1"
    assert summary.event_id != first.event_id
    assert (summary.device_id, summary.sequence, summary.boot_id) == (
        first.device_id,
        3,
        first.boot_id,
    )
    assert dict(summary.payload["aggregate"]) == {
        "count": 3,
        "first_occurred_at": "2026-01-01T00:00:20Z",
        "last_occurred_at": "2026-01-01T00:00:50Z",
        "window_started_at": "2026-01-01T00:00:00Z",
        "window_s": 600,
    }
    assert {k: v for k, v in summary.payload.items() if k != "aggregate"} == dict(first.payload)


def test_summary_event_id_is_deterministic(db: Path, tmp_path: Path, clock: Clock) -> None:
    ids = []
    for name in ("a", "b"):
        with _open(tmp_path / name / "j.sqlite3", Clock(), N3) as store:
            for i in range(4):
                store.receive(failed(i))
        with _open(tmp_path / name / "j.sqlite3", Clock(), N3) as store:
            ids.append([e.event_id for e in _summaries(store)])
    assert ids[0] == ids[1]
    assert len(ids[0]) == 1


def test_window_without_overflow_closes_without_summary(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        store.receive(failed(0))
        clock.advance(600)
        store.process_inbox()
        assert store.open_flood_windows() == []
        assert _summaries(store) == []


def test_new_window_counts_again_from_zero(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(4):
            store.receive(failed(i))
        clock.advance(600)
        statuses = [store.receive(failed(i)).status for i in range(4, 8)]
        assert statuses == [S.ACCEPTED] * 3 + [S.AGGREGATED]
        assert len(_summaries(store)) == 1


def test_clock_going_back_closes_the_window(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(4):
            store.receive(failed(i))
        clock.advance(-1)
        store.receive(make_event(4))
        assert store.open_flood_windows() == []
        assert len(_summaries(store)) == 1


def test_open_closes_every_window_with_the_full_count(db: Path, clock: Clock) -> None:
    store = _open(db, clock, N3)
    for i in range(50):
        store.receive(failed(i))
    # kill -9: sin ``close``; el SO soltaría los candados.
    store._dead = True
    store._release()
    with _open(db, clock, N3) as reopened:
        (summary,) = _summaries(reopened)
        assert summary.payload["aggregate"]["count"] == 47
        assert reopened.open_flood_windows() == []


def test_redelivered_aggregate_is_duplicate(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(4):
            store.receive(failed(i))
        assert store.receive(failed(3)).status is S.DUPLICATE
        clock.advance(600)
        store.receive(make_event(4))  # cierra: el resumen ocupa la secuencia 3
        assert store.receive(failed(3)).status is S.DUPLICATE
        (summary,) = _summaries(store)
        assert summary.payload["aggregate"]["count"] == 1
        assert store.anomalies() == []


def test_aggregate_with_reused_event_id_is_conflict(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(4):
            store.receive(failed(i))
        other = failed(9, "locked_out", eid=4)  # ``event_id`` del agregado
        assert store.receive(other).status is S.CONFLICT
        assert [a.kind for a in store.anomalies()] == ["event_id_reused"]


def test_sequence_of_a_recent_aggregate_is_conflict(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(4):
            store.receive(failed(i))
        assert store.receive(panic(3, eid=800)).status is S.CONFLICT
        assert store.p0_conflicts().events[0].event_type == "panic.pressed"


def test_old_aggregated_sequence_is_counted_not_added(
    db: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_retention, "AGGREGATED_RECEIPTS", 2)
    with _open(db, clock, N3) as store:
        for i in range(8):
            store.receive(failed(i))
        assert len(_sql(store, "SELECT 1 FROM aggregated_receipts")) == 2
        assert store.receive(failed(3)).status is S.CONFLICT  # ya no hay recibo
        assert store.anomaly_overflow() == 1
        assert store.anomalies() == []
        assert store.receive(panic(4, eid=801)).status is S.CONFLICT  # un P0 sí se guarda
        assert [a.kind for a in store.anomalies()] == ["sequence_reused"]
        assert store.open_flood_windows()[0].aggregated == 5


def test_ranges_merge_and_cover_gaps(db: Path, clock: Clock) -> None:
    with _open(db, clock, RetentionPolicy(flood_individual_limit=1)) as store:
        store.receive(failed(0))
        for seq in (5, 3, 4, 7, 6):
            store.receive(failed(seq))
        ranges = _sql(store, "SELECT low, high FROM aggregated_ranges ORDER BY low")
        assert ranges == [(3, 7)]
        assert store.receive(make_event(2)).status is S.ACCEPTED  # hueco libre
        assert store.receive(make_event(5, eid=700)).status is S.CONFLICT


def test_range_lookup_beyond_the_highest_is_free(db: Path, clock: Clock) -> None:
    with _open(db, clock, RetentionPolicy(flood_individual_limit=1)) as store:
        store.receive(failed(0))
        store.receive(failed(1))
        assert _retention.aggregated_slot(store._live(), ("sim-device-01", 0, 9)) is None


def test_flood_anomalies_have_the_non_p0_cap(db: Path, clock: Clock) -> None:
    with _open(db, clock, RetentionPolicy(flood_individual_limit=1)) as store:
        store.receive(failed(0))
        for i in range(ANOMALY_FULL_LIMIT + 3):
            store.receive(failed(0, "locked_out", eid=1000 + i))
        assert len(store.anomalies()) == ANOMALY_FULL_LIMIT
        assert store.anomaly_overflow() == 3


def test_last_sequence_check_counts_aggregates(db: Path, clock: Clock) -> None:
    with _open(db, clock, RetentionPolicy(flood_individual_limit=1)) as store:
        store.receive(failed(0))
        store.receive(failed(1))  # el último aceptado es un agregado
        store.process_inbox()
        assert [e.sequence for e in store.replay()] == [0]


def test_aggregates_count_in_the_high_water_mark(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(5):
            store.receive(failed(i))
        received = sqlite_store._high_water(store._live())[2]
    assert received == 3 + 2


def test_unreadable_first_aggregate_keeps_the_window_open(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        for i in range(4):
            store.receive(failed(i))
        store._live().execute("UPDATE flood_windows SET first_raw = X'7b7d'")
        clock.advance(600)
        store.receive(make_event(4))
        assert store.open_flood_windows()[0].aggregated == 1
        assert store.budget().degraded is True


def test_summary_that_does_not_fit_keeps_counting(db: Path, clock: Clock) -> None:
    small = size(failed(0))
    # El general alcanza para un evento de inundación; lo protegido, no para el resumen.
    policy = RetentionPolicy(small + 100, 100, 100, flood_individual_limit=1)
    with _open(db, clock, policy) as store:
        assert store.receive(failed(0)).status is S.ACCEPTED
        assert store.receive(failed(1)).status is S.AGGREGATED
        clock.advance(600)
        assert store.receive(failed(2)).status is S.AGGREGATED  # misma ventana, sigue
        (window,) = store.open_flood_windows()
        assert window.aggregated == 2
        assert store.budget().degraded is True


# ---------------------------------------------------------------- presupuesto


def _budget(general: int, protected_extra: int, critical: int) -> RetentionPolicy:
    total = general + protected_extra + critical
    return RetentionPolicy(total, protected_extra + critical, critical, flood_individual_limit=5)


def test_general_space_full_refuses_context_and_keeps_reserves(db: Path, clock: Clock) -> None:
    one = size(make_event(0))
    policy = _budget(2 * one, size(config(0)), size(panic(0)))
    with _open(db, clock, policy) as store:
        assert store.receive(make_event(0)).status is S.ACCEPTED
        assert store.receive(make_event(1)).status is S.ACCEPTED
        assert store.receive(make_event(2)).status is S.REFUSED
        assert store.next_sequence("sim-device-01") == 2  # un REFUSED no avanza
        assert store.receive(failed(2)).status is S.AGGREGATED  # no entra a las reservas
        assert store.receive(config(3)).status is S.ACCEPTED  # sub-reserva protegida
        assert store.receive(config(4)).status is S.REFUSED  # no toca la exclusiva
        assert store.receive(panic(5)).status is S.ACCEPTED  # sub-reserva exclusiva
        assert store.receive(panic(6)).status is S.REFUSED  # disco lógico lleno
        state = store.budget()
    assert state.refused == 3
    assert state.aggregated == 1
    assert state.degraded is True
    assert state.used_bytes == 2 * one + size(config(3)) + size(panic(5))
    assert dict(state.by_class) == {
        "critical": size(panic(5)),
        "protected": size(config(3)),
        "flood": 0,
        "context": 2 * one,
        "telemetry": 0,
        "anomalies": 0,
    }


def test_budget_without_limit_is_never_degraded(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive(make_event(0))
        state = store.budget()
    assert (state.degraded, state.refused, state.policy) == (False, 0, RetentionPolicy())


def test_anomalies_only_use_general_space(db: Path, clock: Clock) -> None:
    one = size(panic(0))
    policy = RetentionPolicy(3 * one + 10, one + 10, one + 10)
    with _open(db, clock, policy) as store:
        assert store.receive(panic(0)).status is S.ACCEPTED
        assert store.receive(panic(0, eid=900)).status is S.CONFLICT  # cabe en general
        assert store.receive(panic(0, eid=901)).status is S.CONFLICT  # ya no: se cuenta
        assert len(store.anomalies()) == 1
        assert store.anomaly_overflow() == 1
        assert store.budget().by_class["anomalies"] == one


def test_repeated_anomaly_does_not_count_twice(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive(make_event(0))
        store.receive(make_event(0, eid=900))
        store.receive(make_event(0, eid=900))
        assert store.budget().by_class["anomalies"] == size(make_event(0, eid=900))


def test_flood_individual_needs_general_space(db: Path, clock: Clock) -> None:
    policy = RetentionPolicy(size(failed(0)) - 1, flood_individual_limit=20)
    with _open(db, clock, policy) as store:
        assert store.receive(failed(0)).status is S.AGGREGATED


# ---------------------------------------------------------------- compactación


def test_heartbeats_are_compacted_when_space_is_needed(db: Path, clock: Clock) -> None:
    beats = [
        heartbeat(seq, at=at, health=health)
        for seq, at, health in ((0, 0, "HEALTHY"), (1, 30, "DEGRADED"), (2, 61, "HEALTHY"))
    ]
    beat = sum(size(b) for b in beats)
    policy = RetentionPolicy(beat, heartbeat_window_s=60)
    with _open(db, clock, policy) as store:
        for b in beats:
            assert store.receive(b).status is S.ACCEPTED
        store.process_inbox()
        assert store.receive(make_event(3)).status is S.ACCEPTED  # tras compactar
        store.process_inbox()
        assert [e.sequence for e in store.replay()] == [3]
        assert store.journal_count() == 1
        summaries = store.heartbeat_summaries()
        assert [
            (s.window_start, s.count, s.first_sequence, s.last_sequence) for s in summaries
        ] == [
            (T0, 2, 0, 1),
            (T0 + timedelta(seconds=60), 1, 2, 2),
        ]
        first = summaries[0]
        assert (first.first_occurred_at, first.last_occurred_at) == (
            T0,
            T0 + timedelta(seconds=30),
        )
        assert dict(first.states) == {
            "connectivity_state": ("OFFLINE",),
            "health_state": ("DEGRADED", "HEALTHY"),
            "power_state": ("MAIN",),
            "security_state": ("NORMAL",),
        }
        assert store.compactions() == [Compaction(BOOT, 3, beat)]
        assert store.budget().by_class["telemetry"] == 0
        assert store.next_sequence("sim-device-01") == 4
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, policy=policy, clock=clock) as store:
        assert store.p0_conflicts().rolled_back is False  # la marca sigue valiendo
        assert [e.sequence for e in store.replay()] == [3]


def test_compaction_merges_into_an_existing_window(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive(heartbeat(0, at=10))
        store.process_inbox()
        assert store.compact_heartbeats() == 1
        store.receive(heartbeat(1, at=5))
        store.process_inbox()
        assert store.compact_heartbeats() == 1
        assert store.compact_heartbeats() == 0
        (summary,) = store.heartbeat_summaries()
        assert (summary.count, summary.first_occurred_at) == (2, T0 + timedelta(seconds=5))
        assert len(store.compactions()) == 2


def test_heartbeats_in_the_inbox_are_not_compacted(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive(heartbeat(0))
        assert store.compact_heartbeats() == 0
        assert store.compactions() == []


def test_unreadable_heartbeat_is_left_for_the_replay(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), heartbeat(1)])
        store.process_inbox()
        store._live().execute("UPDATE journal SET raw_sha256 = 'x' WHERE sequence = 0")
        assert store.compact_heartbeats() == 1
        store._live().execute("UPDATE journal SET raw = X'7b7d' WHERE sequence = 0")
        store._live().execute(
            "UPDATE journal SET raw_sha256 = ? WHERE sequence = 0",
            (sqlite_store._sha256(b"{}"),),
        )
        assert store.compact_heartbeats() == 0


def test_compacted_heartbeat_redelivered_is_duplicate(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive(heartbeat(0))
        store.process_inbox()
        store.compact_heartbeats()
        assert store.receive(heartbeat(0)).status is S.DUPLICATE
        assert store.receive(heartbeat(0, health="FAULT")).status is S.CONFLICT


def test_tombstone_of_a_panic_is_detected(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), panic(1), make_event(2)])
        store.process_inbox()
        store.compact_heartbeats()
        store._live().execute("UPDATE journal SET raw = X'', compacted = 1 WHERE sequence = 1")
        store._live().execute("UPDATE heartbeat_summaries SET count = 2")
        with pytest.raises(JournalCorrupted, match="compactada"):
            list(store.replay())


def test_tombstone_count_must_match_the_summaries(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), heartbeat(1), make_event(2)])
        store.process_inbox()
        store.compact_heartbeats()
        store._live().execute("UPDATE heartbeat_summaries SET count = 1")
        with pytest.raises(JournalCorrupted, match="compactada"):
            list(store.replay())


def test_heartbeat_disguised_as_another_priority_is_detected(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), make_event(1)])
        store.process_inbox()
        store.compact_heartbeats()
        store._live().execute("UPDATE journal SET priority = 'P0' WHERE sequence = 0")
        with pytest.raises(JournalCorrupted, match="compactada"):
            list(store.replay())


def test_readers_translate_sqlite_errors(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store._live().execute("DROP TABLE compactions")
        store._live().execute("DROP TABLE flood_windows")
        with pytest.raises(sqlite_store.StoreError):
            store.compactions()
        with pytest.raises(sqlite_store.StoreError):
            store.budget()


def test_budget_classes_are_the_retention_classes_and_anomalies() -> None:
    assert _retention.bucket_of(RetentionClass.FLOOD) == "flood"
    assert _retention.ANOMALIES_BUCKET == "anomalies"
