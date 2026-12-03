"""L1: presupuesto, sub-reservas P0, agregación y compactación del store (ADR-0012), autor.

SQLite real. El reloj del store es un reloj de prueba que solo avanza cuando el test lo
pide: las ventanas de agregación dependen de él y no de ``occurred_at``.
"""

from __future__ import annotations

import json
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
from guardian_contracts import GuardianEvent, serialize_event, validate_event
from guardian_domain.retention import RetentionClass, RetentionPolicy

S = ReceiptStatus
SCHEMA_PATH = (
    Path(__file__).resolve().parents[3] / "packages/contracts/schemas/guardian-event.v1.schema.json"
)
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


def test_migration_4_runs_its_python_step() -> None:
    fourth = MIGRATIONS[3]
    assert (fourth.version, fourth.after) == (4, sqlite_store._backfill_usage)
    assert sqlite_store._MARK_SINCE == 4


def test_migration_5_charges_rows_at_row_cost() -> None:
    fifth = MIGRATIONS[4]
    assert (fifth.version, fifth.after) == (5, None)
    assert f"{_retention.ROW_COST} * rows" in fifth.sql


def _as_before_migration_5(db: Path) -> None:
    # Una base que compactó con la versión del PR #5: las filas de la compactación están
    # y su bucket no (CX-03).
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM usage WHERE bucket = 'compaction'")
    # Las migraciones 6 (ADR-0017) y 7 (outbox) son posteriores: se deshacen también.
    conn.execute("DROP TABLE outbox")
    conn.execute("DROP VIEW outbox_all")
    conn.execute("DROP TABLE outbox_marks")
    conn.execute("DROP INDEX anomalies_after_arrival")
    for column in ("after_position", "after_arrival", "reduce_after"):
        conn.execute(f"ALTER TABLE anomalies DROP COLUMN {column}")
    conn.execute("DELETE FROM schema_migrations WHERE version >= 5")
    conn.commit()
    conn.close()


def test_migration_5_charges_compaction_rows_of_an_older_database(db: Path, clock: Clock) -> None:
    # CX-03 (revisión externa del PR #6): sin el cobro inicial, fundir rangos que se
    # compactaron antes devolvía bytes nunca cobrados y el ``CHECK (bytes >= 0)`` deshacía
    # la compactación.
    with _open(db, clock) as store:
        store.receive_many([heartbeat(s) for s in range(0, 10, 2)])
        store.process_inbox()
        store.compact_heartbeats()
    _as_before_migration_5(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, clock=clock) as store:
        rows = _compaction_rows(store)
        assert store.budget().by_class["compaction"] == rows * _retention.ROW_COST
        store.receive(heartbeat(10))
        store.process_inbox()
        store.compact_heartbeats()
        store.receive_many([heartbeat(s) for s in range(1, 10, 2)])
        store.process_inbox()
        assert store.compact_heartbeats() == 5
        assert store.budget().by_class["compaction"] == (
            _compaction_rows(store) * _retention.ROW_COST
        )
        ranges = store._live().execute("SELECT low, high FROM compacted_ranges").fetchall()
    assert ranges == [(0, 10)]


def test_migration_5_on_a_database_that_never_compacted(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive(make_event(0))
    _as_before_migration_5(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, clock=clock) as store:
        assert store.budget().by_class["compaction"] == 0


# ---------------------------------------------------------------- agregación


def test_first_n_are_stored_then_aggregated(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        statuses = [store.receive(failed(i)).status for i in range(5)]
        assert statuses == [S.ACCEPTED] * 3 + [S.AGGREGATED] * 2
        assert store.next_sequence("sim-device-01") == 5
        assert store.open_flood_windows() == [
            FloodWindow(
                "identity.failed", "bad_pin", T0, 3, 2, (), ("sim-tenant", "sim-vehicle-01")
            )
        ]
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


def test_old_redelivery_of_the_highest_aggregate_is_not_added(
    db: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ADV-0005-11 (M14): el ``high`` de su rango también es "agregado viejo".
    monkeypatch.setattr(_retention, "AGGREGATED_RECEIPTS", 1)
    with _open(db, clock, RetentionPolicy(flood_individual_limit=1)) as store:
        store.receive(failed(0))
        for seq in range(5, 10):
            assert store.receive(failed(seq)).status is S.AGGREGATED
        store.receive(failed(20))  # poda el recibo de 9
        assert store.receive(failed(9)).status is S.CONFLICT
        assert store.open_flood_windows()[0].aggregated == 6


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
        "compaction": 0,
    }


def test_reused_event_id_with_general_full_shares_one_overflow_row(db: Path, clock: Clock) -> None:
    # Revisión externa (CX-01): con el espacio general lleno, un ``event_id`` reusado con un
    # ``device_id`` distinto en cada entrega no debe crear una fila de desborde por dispositivo.
    first = make_event(0)
    with _open(db, clock, RetentionPolicy(size(first))) as store:
        assert store.receive(first).status is S.ACCEPTED
        for i in range(5):
            reused = make_event(0, eid=1, device_id=f"sim-device-{i + 10:02d}")
            assert store.receive(reused).status is S.CONFLICT
        rows = _sql(store, "SELECT kind, device_id, dropped FROM anomaly_overflow")
        assert store.anomaly_overflow() == 5
    assert rows == [("event_id_reused", "*", 5)]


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


def test_quota_survives_a_restart_inside_the_window(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        assert {store.receive(failed(s)).status for s in range(3)} == {S.ACCEPTED}
    clock.advance(10)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, policy=N3, clock=clock) as store:
        assert store.receive(failed(3)).status is S.AGGREGATED  # la cuota sigue llena
    clock.advance(600)
    with SqliteEventStore.open(db, boot_id=BOOT, policy=N3, clock=clock) as store:
        assert store.receive(failed(4)).status is S.ACCEPTED  # la ventana vieja venció


def test_expired_quota_is_dropped(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        assert {store.receive(failed(s)).status for s in range(3)} == {S.ACCEPTED}
    clock.advance(700)  # la cuota guardada al cerrar ya venció
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, policy=N3, clock=clock) as store:
        assert store.receive(failed(3)).status is S.ACCEPTED
        assert _sql(store, "SELECT count(*) FROM flood_quota") == [(0,)]


def test_quota_that_expires_after_the_reopen_is_not_resumed(db: Path, clock: Clock) -> None:
    with _open(db, clock, N3) as store:
        assert {store.receive(failed(s)).status for s in range(3)} == {S.ACCEPTED}
    clock.advance(10)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, policy=N3, clock=clock) as store:
        clock.advance(700)  # la cuota seguía vigente al abrir y vence antes del evento
        assert store.receive(failed(3)).status is S.ACCEPTED
        assert _sql(store, "SELECT count(*) FROM flood_quota") == [(0,)]


def _tamper_on(seq: int, sensor: str) -> Any:
    payload = {"sensor_id": sensor, "kind": "enclosure_open"}
    return make_event(seq, event_type="tamper.detected", payload=payload)


def test_tamper_on_a_new_sensor_is_stored_and_sensors_are_capped(db: Path, clock: Clock) -> None:
    policy = RetentionPolicy(flood_individual_limit=1)
    cap = _retention.SENSOR_CAP
    with _open(db, clock, policy) as store:
        # Un evento por sensor nuevo entra uno a uno, hasta ``SENSOR_CAP`` sensores.
        for seq in range(cap):
            assert store.receive(_tamper_on(seq, f"s{seq:02d}")).status is S.ACCEPTED
        assert store.receive(_tamper_on(cap, "s00")).status is S.AGGREGATED  # ya guardado
        seq = cap + 1
        for i in range(cap, 2 * cap):  # sensores nuevos con la ventana llena de sensores
            assert store.receive(_tamper_on(seq, f"s{i:02d}")).status is S.AGGREGATED
            seq += 1
        assert store.receive(_tamper_on(seq, "s99")).status is S.AGGREGATED  # fuera del tope
        assert store.receive(_tamper_on(seq + 1, "s40")).status is S.AGGREGATED  # repetido
        (window,) = store.open_flood_windows()
        assert len(window.sensor_ids) == cap
        clock.advance(601)
        (summary,) = _summaries(store)
    aggregate = summary.payload["aggregate"]
    assert aggregate["count"] == cap + 3
    assert tuple(aggregate["sensor_ids"]) == (
        "s00",
        *(f"s{i:02d}" for i in range(cap, 2 * cap - 1)),
    )
    assert aggregate["other_sensor_events"] == 2


def test_range_cap_drops_the_oldest_range(db: Path, clock: Clock) -> None:
    policy = RetentionPolicy(flood_individual_limit=1)
    cap = _retention.RANGE_CAP
    with _open(db, clock, policy) as store:
        assert store.receive(failed(0)).status is S.ACCEPTED
        for i in range(cap + 1):  # secuencias salteadas: un rango por agregado
            assert store.receive(failed(2 * i + 2, eid=1000 + i)).status is S.AGGREGATED
        rows = _sql(store, "SELECT low, high FROM aggregated_ranges ORDER BY low")
        assert len(rows) == cap
        assert rows[0] == (4, 4)  # el más viejo, {2}, se descartó
        assert _sql(store, "SELECT value FROM totals WHERE name = 'ranges_dropped'") == [(1,)]
        # Ningún hueco quedó tapado: un pánico atrasado entra, y la agregación sigue.
        assert store.receive(panic(3, eid=5000)).status is S.ACCEPTED
        assert store.receive(failed(2 * cap + 6, eid=5001)).status is S.AGGREGATED


def test_summary_skips_an_occupied_event_id(db: Path, clock: Clock) -> None:
    from uuid import uuid5

    first = failed(1, eid=7001)
    taken = uuid5(_retention._SUMMARY_NAMESPACE, f"{BOOT}:{first.event_id}:0")
    with _open(db, clock, RetentionPolicy(flood_individual_limit=1)) as store:
        occupant = make_event(100).model_copy(update={"event_id": taken})
        assert store.receive(occupant).status is S.ACCEPTED
        assert store.receive(failed(0)).status is S.ACCEPTED
        assert store.receive(first).status is S.AGGREGATED
        clock.advance(601)
        (summary,) = _summaries(store)
    assert summary.event_id == uuid5(_retention._SUMMARY_NAMESPACE, f"{BOOT}:{first.event_id}:1")


def test_summary_from_a_source_is_counted_as_forged(db: Path, clock: Clock) -> None:
    aggregate = {
        "count": 5,
        "first_occurred_at": "2026-01-01T00:00:00Z",
        "last_occurred_at": "2026-01-01T00:00:00Z",
        "window_started_at": "2026-01-01T00:00:00Z",
        "window_s": 600,
    }
    payload = {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1, "aggregate": aggregate}
    raw = json.loads(serialize_event(failed(0)))
    raw.update(schema_version="1.1", payload=payload)
    forged = validate_event(raw)
    with _open(db, clock) as store:
        assert store.receive(forged).status is S.CONFLICT
        assert _sql(store, "SELECT kind, dropped FROM anomaly_overflow") == [("forged_summary", 1)]
        assert store.next_sequence("sim-device-01") == 0
        store.process_inbox()
        assert list(store.replay()) == []


def test_forged_summaries_of_many_devices_share_one_counter(db: Path, clock: Clock) -> None:
    # Verificador del PR #5, N-01: el ``device_id`` lo elige quien envía (ADV-0005-13).
    payload = {
        "method": "nfc_pin",
        "reason": "bad_pin",
        "attempt_count": 1,
        "aggregate": {
            "count": 5,
            "first_occurred_at": "2026-01-01T00:00:00Z",
            "last_occurred_at": "2026-01-01T00:00:00Z",
            "window_started_at": "2026-01-01T00:00:00Z",
            "window_s": 600,
        },
    }
    with _open(db, clock) as store:
        for i in range(3):
            raw = json.loads(serialize_event(failed(0, eid=600 + i)))
            raw.update(schema_version="1.1", payload=payload, device_id=f"sim-device-{i:02d}")
            assert store.receive(validate_event(raw)).status is S.CONFLICT
        rows = _sql(store, "SELECT kind, device_id, dropped FROM anomaly_overflow")
    assert rows == [("forged_summary", "*", 3)]


def test_aggregate_that_creates_rows_without_space_is_refused(db: Path, clock: Clock) -> None:
    fill = make_event(0)
    policy = RetentionPolicy(size(fill), flood_individual_limit=1)
    with _open(db, clock, policy) as store:
        assert store.receive(fill).status is S.ACCEPTED  # general lleno
        stranger = failed(0, eid=900).model_copy(update={"device_id": "sim-device-99"})
        assert store.receive(stranger).status is S.REFUSED  # fila nueva de ``devices``
        assert store.receive(failed(1)).status is S.AGGREGATED  # primer rango: gratis
        assert store.receive(failed(2)).status is S.AGGREGATED  # lo extiende
        assert store.receive(failed(4)).status is S.REFUSED  # un segundo rango no cabe
        state = store.budget()
        assert (state.refused, state.aggregated, state.by_class["flood"]) == (2, 2, 0)
        assert store.next_sequence("sim-device-99") == 0


def test_range_that_joins_two_frees_its_row(db: Path, clock: Clock) -> None:
    policy = RetentionPolicy(10_000, flood_individual_limit=1)
    with _open(db, clock, policy) as store:
        store.receive(failed(0))
        for seq in (2, 4):
            assert store.receive(failed(seq)).status is S.AGGREGATED
        assert store.budget().by_class["flood"] == size(failed(0)) + _retention.ROW_COST
        assert store.receive(failed(3)).status is S.AGGREGATED  # une {2} y {4}
        assert store.budget().by_class["flood"] == size(failed(0))
        assert _sql(store, "SELECT low, high FROM aggregated_ranges") == [(2, 4)]


def test_inbox_row_already_in_the_journal_is_quarantined(db: Path, clock: Clock) -> None:
    event = make_event(0)
    with _open(db, clock) as store:
        store.receive(event)
        store.process_inbox()
        raw = serialize_event(event)
        store._live().execute(
            "INSERT INTO inbox (event_id, device_id, device_epoch, sequence, raw, raw_sha256) "
            "VALUES (?, ?, 0, 0, ?, ?)",
            (str(event.event_id), event.device_id, raw, sqlite_store._sha256(raw)),
        )
        store.process_inbox()
        assert [q.reason for q in store.quarantined()] == ["el evento ya está en el journal"]
        assert store.inbox_pending() == 0


def test_summary_is_charged_to_the_flood_bucket(db: Path, clock: Clock) -> None:
    # ADV-0005-11 (M18) y ADV-0005-01: el resumen nunca ocupa las sub-reservas.
    policy = RetentionPolicy(100_000, 10_000, 1_000, flood_individual_limit=1)
    with _open(db, clock, policy) as store:
        store.receive(failed(0))
        store.receive(failed(1))
        clock.advance(601)
        (summary,) = _summaries(store)
        by_class = store.budget().by_class
    assert by_class["protected"] == by_class["critical"] == 0
    assert by_class["flood"] == size(failed(0)) + size(summary)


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


def test_heartbeats_out_of_order_keep_min_and_max(db: Path, clock: Clock) -> None:
    # ADV-0005-11 (M06): latidos que llegan desordenados (S11).
    with _open(db, clock) as store:
        store.receive_many([heartbeat(5, at=50), heartbeat(3, at=30), heartbeat(4, at=40)])
        store.process_inbox()
        store.compact_heartbeats()
        (summary,) = store.heartbeat_summaries()
    assert (summary.first_sequence, summary.last_sequence) == (3, 5)
    assert (summary.first_occurred_at, summary.last_occurred_at) == (
        T0 + timedelta(seconds=30),
        T0 + timedelta(seconds=50),
    )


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
    # La fila se borró: otra entrega de un latido con esa secuencia ya está en su resumen
    # (``DUPLICATE``); otro tipo con esa secuencia la está reusando (anomalía).
    with _open(db, clock) as store:
        store.receive(heartbeat(0))
        store.process_inbox()
        store.compact_heartbeats()
        assert store.receive(heartbeat(0)).status is S.DUPLICATE
        assert store.receive(heartbeat(0, health="FAULT")).status is S.DUPLICATE
        assert store.receive(panic(0)).status is S.CONFLICT
        assert [a.kind for a in store.anomalies()] == ["sequence_reused"]
        assert store.receive(heartbeat(1)).status is S.ACCEPTED


def test_compaction_deletes_rows_and_keeps_one_gap_per_run(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), heartbeat(1), panic(2), heartbeat(3)])
        store.process_inbox()
        assert store.compact_heartbeats() == 3
        store.receive_many([heartbeat(4), heartbeat(5)])
        store.process_inbox()
        assert store.compact_heartbeats() == 2
        conn = store._live()
        assert conn.execute("SELECT count(*) FROM journal").fetchone()[0] == 1
        gaps = conn.execute(
            "SELECT first_position, last_position, heartbeats FROM journal_gaps "
            "ORDER BY first_position"
        ).fetchall()
        assert gaps == [(1, 2, 2), (4, 6, 3)]  # el segundo tramo se extendió
        ranges = conn.execute("SELECT low, high FROM compacted_ranges ORDER BY low").fetchall()
        assert ranges == [(0, 1), (3, 5)]
        assert [e.sequence for e in store.replay()] == [2]
        assert store.next_sequence("sim-device-01") == 6
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, clock=clock) as store:
        assert store.p0_conflicts().rolled_back is False
        assert [e.sequence for e in store.replay()] == [2]


def _compaction_rows(store: SqliteEventStore) -> int:
    return int(store._live().execute(_retention._SQL_COMPACTION_ROWS).fetchone()[0])


def test_compaction_charges_the_rows_it_leaves(db: Path, clock: Clock) -> None:
    # CX-02: un resumen, un tramo, un rango y el registro: cuatro filas a ``ROW_COST``.
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), heartbeat(1)])
        store.process_inbox()
        assert store.compact_heartbeats() == 2
        state = store.budget()
        assert _compaction_rows(store) == 4
    assert state.by_class["compaction"] == 4 * _retention.ROW_COST
    assert state.by_class["telemetry"] == 0
    assert state.used_bytes == 4 * _retention.ROW_COST


def test_compaction_refunds_ranges_it_merges(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), heartbeat(2), heartbeat(4)])
        store.process_inbox()
        store.compact_heartbeats()
        before = _compaction_rows(store)  # resumen, tramo, tres rangos y un registro
        store.receive_many([heartbeat(1), heartbeat(3)])
        store.process_inbox()
        store.compact_heartbeats()
        after = _compaction_rows(store)  # los rangos se funden en uno; un registro más
        state = store.budget()
    assert (before, after) == (6, 5)
    assert state.by_class["compaction"] == after * _retention.ROW_COST


def test_endless_heartbeats_stay_inside_the_budget(db: Path, clock: Clock) -> None:
    # CX-02: con un presupuesto chico y latidos sin fin, la compactación se repite; lo que
    # deja cuenta, así que la base no crece fuera del presupuesto: al final se rechaza.
    total = 40 * size(heartbeat(0))
    policy = RetentionPolicy(total, heartbeat_window_s=60)
    statuses = []
    with _open(db, clock, policy) as store:
        for seq in range(4000):
            statuses.append(store.receive(_at(heartbeat(seq), 60 * seq)).status)
            store.process_inbox()
        state = store.budget()
        rows = _compaction_rows(store)
    assert state.used_bytes <= total
    assert rows * _retention.ROW_COST <= total
    assert S.REFUSED in statuses


def test_compaction_never_raises_used_bytes() -> None:
    # V3-04: una llamada deja como mucho tres filas por latido (resumen, tramo y rango) más
    # su registro. Mientras eso cueste menos que el latido más chico posible, compactar
    # siempre baja ``used_bytes`` y la compactación disparada por ``fits()`` nunca invade
    # las reservas P0. Latido mínimo (V4-01): identificadores de un carácter y, en cada
    # estado, el valor más corto del enum del schema.
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))["$defs"]
    shortest = {f: min(schema[f]["enum"], key=len) for f in _retention._STATE_FIELDS}
    payload = {"uptime_s": 0, "config_version": 0, "outbox_backlog": 0, **shortest}
    raw = json.loads(serialize_event(heartbeat(0)))
    raw.update(tenant_id="t", device_id="d", vehicle_id="v", payload=payload)
    smallest = size(validate_event(raw))
    assert smallest == 457  # si el schema cambia, se revisa el margen
    assert smallest > 4 * _retention.ROW_COST


def test_compacting_one_isolated_heartbeat_frees_space(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), panic(1)])
        store.process_inbox()
        before = store.budget().used_bytes
        assert store.compact_heartbeats() == 1
        after = store.budget().used_bytes
    assert after == before - size(heartbeat(0)) + 4 * _retention.ROW_COST
    assert after < before


def test_compacted_ranges_merge_both_sides(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), heartbeat(2)])
        store.process_inbox()
        store.compact_heartbeats()
        store.receive(heartbeat(1))
        store.process_inbox()
        store.compact_heartbeats()
        ranges = store._live().execute("SELECT low, high FROM compacted_ranges").fetchall()
        assert ranges == [(0, 2)]
        assert store.receive(heartbeat(3)).status is S.ACCEPTED


@pytest.mark.parametrize(
    "tamper_sql",
    [
        # Resúmenes que no cuentan lo borrado.
        "UPDATE heartbeat_summaries SET count = count + 1",
        "UPDATE compactions SET heartbeats = heartbeats + 1",
        # Un tramo que tapa una fila que sigue en el journal.
        "UPDATE journal_gaps SET last_position = last_position + 1",
    ],
)
def test_gaps_must_match_summaries_and_cover_no_row(
    db: Path, clock: Clock, tamper_sql: str
) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), panic(1), make_event(2)])
        store.process_inbox()
        store.compact_heartbeats()
        store._live().execute(tamper_sql)
        with pytest.raises(JournalCorrupted, match="compactados"):
            list(store.replay())


def test_gap_counting_more_rows_breaks_the_chain(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), panic(1), make_event(2)])
        store.process_inbox()
        store.compact_heartbeats()
        store._live().execute("UPDATE journal_gaps SET heartbeats = heartbeats + 1")
        with pytest.raises(JournalCorrupted, match="cadena"):
            list(store.replay())


def test_deleting_a_row_next_to_a_gap_breaks_the_chain(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), panic(1), make_event(2)])
        store.process_inbox()
        store.compact_heartbeats()
        store._live().execute("DELETE FROM journal WHERE sequence = 1")
        with pytest.raises(JournalCorrupted, match="cadena"):
            list(store.replay())


def test_gap_at_the_end_closes_the_chain(db: Path, clock: Clock) -> None:
    with _open(db, clock) as store:
        store.receive_many([make_event(0), heartbeat(1), heartbeat(2)])
        store.process_inbox()
        store.compact_heartbeats()
        assert [e.sequence for e in store.replay()] == [0]
        store._live().execute("UPDATE journal_gaps SET chain = 'x'")
        with pytest.raises(JournalCorrupted, match="cadena"):
            list(store.replay())


@pytest.mark.parametrize(
    ("ordinal", "index"),
    [(1, 0), (2, 1), (3, 2), (4, "inside"), (5, 4), (6, 5), (7, None)],
)
def test_chain_at_counts_compacted_rows(
    db: Path, clock: Clock, ordinal: int, index: int | str | None
) -> None:
    # Posiciones: 1 evento, 2 latido (tramo de 1), 3 evento, 4 y 5 latidos (tramo de 2),
    # 6 evento. El ordinal 4 es un latido en medio de su tramo: su eslabón ya no está.
    with _open(db, clock) as store:
        store.receive_many(
            [make_event(0), heartbeat(1), make_event(2), heartbeat(3), heartbeat(4), make_event(5)]
        )
        store.process_inbox()
        conn = store._live()
        chains = [str(c) for (c,) in conn.execute("SELECT chain FROM journal ORDER BY position")]
        assert store.compact_heartbeats() == 3
        result = sqlite_store._chain_at(conn, ordinal)
    if index == "inside":
        assert result is sqlite_store._INSIDE_GAP
    elif index is None:
        assert result is None
    else:
        assert result == chains[int(index)]


def test_mark_inside_a_gap_is_not_a_rollback(db: Path, clock: Clock) -> None:
    # La marca quedó en un latido que una compactación posterior borró en medio de su tramo
    # (corte antes del cierre limpio): la base es más nueva que la marca, no una copia vieja.
    writer = db.with_name(db.name + ".writer")
    with _open(db, clock) as store:
        store.receive_many([heartbeat(0), heartbeat(1)])
        store.process_inbox()
    with sqlite3.connect(writer) as lock:
        old_mark = lock.execute(
            "SELECT id, rows, chain, received, anomalies, anomaly_chain FROM high_water"
        ).fetchone()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, clock=clock) as store:
        store.receive(heartbeat(2))
        store.process_inbox()
        assert store.compact_heartbeats() == 3
    with sqlite3.connect(writer) as lock:
        lock.execute("DELETE FROM high_water")
        lock.execute(
            "INSERT INTO high_water (id, rows, chain, received, anomalies, anomaly_chain) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            old_mark,
        )
    third = UUID("00000000-0000-4000-8000-0000000000c5")
    with SqliteEventStore.open(db, boot_id=third, clock=clock) as store:
        assert store.p0_conflicts().rolled_back is False
        assert list(store.replay()) == []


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


# ---------- saturación (V3-01) ----------


def _big(seq: int) -> GuardianEvent:
    return make_event(seq, device_id="sim-device-" + "x" * 40)


def test_saturation_lasts_while_the_refused_size_does_not_fit(db: Path, clock: Clock) -> None:
    one = size(make_event(0))
    big = size(_big(1))
    assert big > one + 10
    with _open(db, clock, RetentionPolicy(2 * one + 10)) as store:
        assert store.receive(make_event(0)).status is S.ACCEPTED
        assert store.budget().degraded is False
        assert store.receive(_big(1)).status is S.REFUSED
        saturated = store.budget()
        # Un evento que entra no apaga la marca: el grande sigue sin caber (V6-01).
        assert store.receive(make_event(1)).status is S.ACCEPTED
        still = store.budget()
    assert saturated.used_bytes == one < 2 * one + 10
    assert saturated.degraded is True
    assert (still.used_bytes, still.degraded) == (2 * one, True)
    # Con más presupuesto el grande cabría: la marca se apaga sola al reabrir.
    with _open(db, clock, RetentionPolicy(2 * one + big)) as store:
        assert store.budget().degraded is False
    with _open(db, clock, RetentionPolicy(2 * one + big - 1)) as store:
        assert store.budget().degraded is True


def test_saturation_survives_a_reopen(db: Path, clock: Clock) -> None:
    one = size(make_event(0))
    policy = RetentionPolicy(2 * one + 10)
    with _open(db, clock, policy) as store:
        store.receive(make_event(0))
        assert store.receive(_big(1)).status is S.REFUSED
    with _open(db, clock, policy) as store:
        assert store.budget().degraded is True


def test_accepted_p0_does_not_clear_saturation(db: Path, clock: Clock) -> None:
    one = size(make_event(0))
    policy = _budget(one + 10, 0, size(panic(0)))
    with _open(db, clock, policy) as store:
        assert store.receive(make_event(0)).status is S.ACCEPTED
        assert store.receive(_big(1)).status is S.REFUSED
        assert store.receive(panic(1)).status is S.ACCEPTED
        state = store.budget()
    assert state.used_bytes == one + size(panic(1))
    assert state.degraded is True


def test_aggregates_that_open_and_merge_ranges_keep_saturation(db: Path, clock: Clock) -> None:
    # V6-01: abrir un rango (+64 B) y fundirlo (-64 B) no libera espacio; ``degraded`` no
    # debe apagarse mientras el evento rechazado siga sin caber.
    one = size(make_event(0))
    general = one + size(failed(1)) + _retention.ROW_COST + 5
    with _open(db, clock, RetentionPolicy(general, flood_individual_limit=1)) as store:
        assert store.receive(make_event(0)).status is S.ACCEPTED
        assert store.receive(failed(1)).status is S.ACCEPTED  # el uno a uno de la ventana
        assert store.receive(_big(2)).status is S.REFUSED
        states = []
        for seq in (2, 4, 3):  # extiende, abre un rango nuevo, lo funde
            assert store.receive(failed(seq)).status is S.AGGREGATED
            states.append(store.budget())
    assert [s.by_class["flood"] - size(failed(1)) for s in states] == [0, 64, 0]
    assert [s.degraded for s in states] == [True, True, True]


def _totals_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE totals (name TEXT PRIMARY KEY, value INTEGER NOT NULL) STRICT")
    conn.execute("CREATE TABLE usage (bucket TEXT PRIMARY KEY, bytes INTEGER NOT NULL) STRICT")
    return conn


def test_saturation_uses_the_limit_of_the_refused_class() -> None:
    policy = RetentionPolicy(1000, 300, 100)  # general 700, protegido 900, crítico 1000
    cases = [
        (RetentionClass.CONTEXT, 700),
        (RetentionClass.TELEMETRY, 700),
        (RetentionClass.FLOOD, 700),
        (RetentionClass.PROTECTED, 900),
        (RetentionClass.CRITICAL, 1000),
    ]
    for cls, limit in cases:
        conn = _totals_conn()
        assert _retention._saturated(conn, policy, 0) is False  # sin rechazo guardado
        _retention.count_refused(conn, cls, 1)
        assert _retention._saturated(conn, policy, limit - 1) is False, cls
        assert _retention._saturated(conn, policy, limit) is True, cls
        assert _retention._saturated(conn, RetentionPolicy(), 10**9) is False  # sin límite
        assert _retention.total(conn, "refused") == 1


def test_small_refusal_does_not_hide_a_bigger_one() -> None:
    # V7-01: un rechazo chico (un rango de 64 B de un emisor externo) no reemplaza al de un
    # latido; uno más grande sí.
    conn = _totals_conn()
    _retention.count_refused(conn, RetentionClass.CONTEXT, 495)
    _retention.count_refused(conn, RetentionClass.FLOOD, 64)
    assert _retention.total(conn, "refused_bytes_context") == 495
    _retention.count_refused(conn, RetentionClass.TELEMETRY, 500)
    assert _retention.total(conn, "refused_bytes_context") == 500
    assert _retention.total(conn, "refused_bytes_protected") == 0
    assert _retention.total(conn, "refused") == 3


def _stored(conn: sqlite3.Connection) -> list[int]:
    return [
        _retention.total(conn, f"refused_bytes_{c}") for c in ("context", "protected", "critical")
    ]


def test_admission_clears_refusals_it_proves_and_only_upward() -> None:
    # V8-01: lo que entra prueba lugar para su tamaño en su límite. Hacia arriba solo
    # borra si la reserva entre los dos límites alcanza para el rechazo (V9-01): el espacio
    # de abajo no la puede ocupar. Nunca hacia abajo.
    policy = RetentionPolicy(1000, 300, 100)  # general 700, protegido 900, crítico 1000
    conn = _totals_conn()
    for cls in (RetentionClass.CONTEXT, RetentionClass.PROTECTED, RetentionClass.CRITICAL):
        _retention.count_refused(conn, cls, 300)
    _retention.count_admitted(conn, policy, RetentionClass.CRITICAL, 1000)
    assert _stored(conn) == [300, 300, 0]  # un P0 no prueba lugar en los límites bajos
    _retention.count_admitted(conn, policy, RetentionClass.FLOOD, 299)
    assert _stored(conn) == [300, 300, 0]  # más chico que lo guardado: no borra
    _retention.count_admitted(conn, policy, RetentionClass.PROTECTED, 300)
    assert _stored(conn) == [300, 0, 0]  # su límite: borra
    _retention.count_refused(conn, RetentionClass.PROTECTED, 200)
    _retention.count_refused(conn, RetentionClass.CRITICAL, 300)
    _retention.count_admitted(conn, policy, RetentionClass.TELEMETRY, 300)
    # Reservas sobre el general: protegido 200 (alcanza para 200), crítico 300 (para 300).
    assert _stored(conn) == [0, 0, 0]
    for cls in (RetentionClass.CONTEXT, RetentionClass.PROTECTED, RetentionClass.CRITICAL):
        _retention.count_refused(conn, cls, 300)
    _retention.count_admitted(conn, policy, RetentionClass.CONTEXT, 300)
    assert _stored(conn) == [0, 300, 0]  # V9-01: 200 B de reserva no alcanzan para 300
    _retention.count_refused(conn, RetentionClass.CRITICAL, 101)
    _retention.count_admitted(conn, policy, RetentionClass.PROTECTED, 300)
    assert _stored(conn) == [0, 0, 101]  # 100 B de reserva crítica no alcanzan para 101


def test_admission_without_a_budget_erases_nothing() -> None:
    # V9-02: sin presupuesto, entrar no prueba lugar en el presupuesto al que se vuelva.
    conn = _totals_conn()
    _retention.count_refused(conn, RetentionClass.CONTEXT, 495)
    _retention.count_admitted(conn, RetentionPolicy(), RetentionClass.CONTEXT, 600)
    assert _stored(conn) == [495, 0, 0]


def test_heartbeats_that_enter_after_a_refusal_never_flag(db: Path, clock: Clock) -> None:
    # V8-01 y V9-03: un latido rechazado queda guardado; después, con un presupuesto donde
    # la compactación de la admisión deja entrar todos los latidos aunque el hueco sea
    # menor que uno, ``degraded`` no se enciende nunca.
    reserve = 1000
    fill = make_event(0)
    with _open(db, clock, RetentionPolicy(size(fill) + 100 + reserve, reserve)) as store:
        store.receive(fill)
        assert store.receive(heartbeat(5)).status is S.REFUSED
        assert store.budget().degraded is True
    hb = size(heartbeat(0))
    general = 30 * hb
    seen = []
    with _open(
        db, clock, RetentionPolicy(general + reserve, reserve, heartbeat_window_s=3600)
    ) as store:
        for k in range(400):
            clock.at = T0 + timedelta(seconds=k)
            status = store.receive(_at(heartbeat(1000 + k), k)).status
            store.process_inbox()
            state = store.budget()
            seen.append((status, state.degraded, state.used_bytes + hb > general))
    assert {status for status, _, _ in seen} == {S.ACCEPTED}
    assert not any(flag for _, flag, _ in seen)
    assert any(tight for _, _, tight in seen)  # hubo pasos con hueco menor que un latido


def test_external_refusal_between_open_and_merge_keeps_saturation(db: Path, clock: Clock) -> None:
    # V7-01 en el store: abrir un rango, un rechazo propio de 64 B y fundir no apagan la
    # marca del evento grande rechazado.
    one = size(make_event(0))
    general = one + size(failed(1)) + _retention.ROW_COST + 5
    with _open(db, clock, RetentionPolicy(general, flood_individual_limit=1)) as store:
        assert store.receive(make_event(0)).status is S.ACCEPTED
        assert store.receive(failed(1)).status is S.ACCEPTED
        assert store.receive(_big(2)).status is S.REFUSED
        assert store.receive(failed(3)).status is S.AGGREGATED  # primer rango: gratis
        assert store.receive(failed(5)).status is S.AGGREGATED  # abre otro: +64 B
        assert store.receive(failed(7)).status is S.REFUSED  # un tercero no cabe: 64 B
        assert store.receive(failed(4)).status is S.AGGREGATED  # funde 3 y 5: -64 B
        state = store.budget()
    assert state.by_class["flood"] == size(failed(1))
    assert state.degraded is True


def test_refused_aggregate_marks_saturation(db: Path, clock: Clock) -> None:
    fill = make_event(0)
    with _open(db, clock, RetentionPolicy(size(fill) + 5, flood_individual_limit=1)) as store:
        assert store.receive(fill).status is S.ACCEPTED
        assert store.budget().degraded is False
        stranger = failed(0, eid=900).model_copy(update={"device_id": "sim-device-99"})
        assert store.receive(stranger).status is S.REFUSED  # fila nueva de ``devices``
        assert store.budget().degraded is True


def test_compaction_rows_that_starve_heartbeats_degrade(db: Path, clock: Clock) -> None:
    # V3-01: las filas de compactación dejan un hueco menor que un latido sin llegar al
    # límite; el primer latido rechazado tiene que marcar ``degraded``.
    total = 40 * size(heartbeat(0))
    with _open(db, clock, RetentionPolicy(total, heartbeat_window_s=60)) as store:
        for seq in range(4000):
            status = store.receive(_at(heartbeat(seq), 60 * seq)).status
            store.process_inbox()
            if status is S.REFUSED:
                break
        state = store.budget()
    assert status is S.REFUSED
    assert state.used_bytes < total
    assert state.degraded is True
