"""L1 (autor): ``guardian_edge.projection`` (ADR-0017, SPRINT-03-PLAN §6.5 y §6.6).

SQLite real en un directorio temporal (METODOLOGIA §2).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support.events import BOOT, event_id, make_event
from guardian_adapters.sqlite_store import ReceiptStatus, SqliteEventStore
from guardian_contracts import GuardianEvent, serialize_event, validate_event
from guardian_contracts._json import to_plain_json
from guardian_domain.clock import VirtualClock
from guardian_domain.reducer import (
    ActionRejected,
    IncidentOpened,
    IncidentUpdated,
    InputEvent,
    SensorFaultDetected,
    StateChanged,
    Step,
    fold,
)
from guardian_domain.retention import RetentionPolicy
from guardian_domain.state import (
    ConnectivityState,
    Context,
    Dimension,
    GuardianState,
    HealthState,
    Incident,
    IncidentStatus,
    PowerState,
    SecurityState,
    state_hash,
)
from guardian_edge import projection
from guardian_edge.projection import (
    EDGE_SCHEMA_VERSION,
    NS_DERIVED,
    EdgeIdentity,
    LiveProjection,
    derived_events,
    flood_evidence,
    format_utc,
    reduction_stream,
    store_health,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", "sim-edge-01", BOOT)
PANIC = {"input_id": "panic-1", "mode": "silent"}


def _tamper(sensor: str = "s1", kind: str = "enclosure_open") -> dict[str, Any]:
    return {"sensor_id": sensor, "kind": kind}


def _initial(*, parked: bool = True) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=parked, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _at(event: GuardianEvent, seconds: float) -> GuardianEvent:
    stamp = format_utc(T0 + timedelta(seconds=seconds))
    return event.model_copy(update={"occurred_at": stamp})


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        yield s


def _put(store: SqliteEventStore, *events: GuardianEvent) -> None:
    store.receive_many(list(events))
    store.process_inbox()


def _plain(payload: object) -> object:
    return to_plain_json(payload)


def _types(store: SqliteEventStore) -> list[str]:
    return [e.event.event_type for e in store.journal_since()]


# ---------- format_utc ----------


def test_format_utc_uses_z_and_keeps_microseconds() -> None:
    assert format_utc(T0) == "2026-01-01T00:00:00Z"
    assert format_utc(T0 + timedelta(microseconds=5)) == "2026-01-01T00:00:00.000005Z"


# ---------- reduction_stream ----------


def test_stream_follows_commit_order(store: SqliteEventStore) -> None:
    _put(store, make_event(1, eid=2))
    _put(store, make_event(0, eid=1))
    assert [e.sequence for e in reduction_stream(store)] == [1, 0]


def test_stream_puts_a_conflict_mark_right_after_its_row(store: SqliteEventStore) -> None:
    _put(store, make_event(0))
    panic = make_event(0, eid=900, event_type="panic.pressed", payload=PANIC)
    assert store.receive(panic).status is ReceiptStatus.CONFLICT
    _put(store, make_event(1))
    stream = list(reduction_stream(store))
    assert [(e.event_id, e.conflict) for e in stream] == [
        (event_id(1), False),
        (event_id(900), True),
        (event_id(2), False),
    ]


def test_stream_puts_a_mark_after_the_rows_that_arrived_before_it(
    store: SqliteEventStore,
) -> None:
    store.receive(make_event(0))  # en el inbox
    store.receive(make_event(0, eid=900, event_type="panic.pressed", payload=PANIC))
    # Mientras la fila que llegó antes siga en el inbox la marca no tiene lugar (ADV-0011-01).
    assert store.p0_conflict_marks()[0].reduce_after is None
    assert list(reduction_stream(store)) == []
    store.process_inbox()
    assert store.p0_conflict_marks()[0].reduce_after == 1
    assert [e.event_id for e in reduction_stream(store)] == [event_id(1), event_id(900)]


def test_a_quarantined_row_still_places_the_mark(store: SqliteEventStore) -> None:
    _put(store, make_event(0))
    store.receive(make_event(1))
    store.receive(make_event(1, eid=900, event_type="panic.pressed", payload=PANIC))
    store._live().execute("UPDATE inbox SET raw_sha256 = 'bad'")
    store.process_inbox()
    assert store.quarantined()
    assert [e.event_id for e in reduction_stream(store)] == [event_id(1), event_id(900)]


def test_stream_puts_leftover_marks_at_the_end(store: SqliteEventStore) -> None:
    # La fila tras la que iba la marca ya no está (la borró, por ejemplo, una compactación).
    _put(store, make_event(0), make_event(1))
    store.receive(make_event(0, eid=900, event_type="panic.pressed", payload=PANIC))
    store._live().execute("DELETE FROM journal WHERE position = 2")
    assert [e.event_id for e in reduction_stream(store)] == [event_id(1), event_id(900)]


def test_stream_skips_derived_events(store: SqliteEventStore) -> None:
    _put(store, make_event(0, event_type="tamper.detected", payload=_tamper()))
    LiveProjection(store, initial=_initial(), edge=EDGE)
    assert "security.state_changed" in _types(store)
    assert [e.event_type for e in reduction_stream(store)] == ["tamper.detected"]


def test_stream_skips_a_foreign_vehicle(store: SqliteEventStore) -> None:
    mine = make_event(0)
    foreign = make_event(1).model_copy(update={"vehicle_id": "sim-vehicle-99"})
    _put(store, mine, foreign)
    assert [e.event_id for e in reduction_stream(store, EDGE.vehicle)] == [mine.event_id]


def test_stream_without_owner_takes_the_first_input(store: SqliteEventStore) -> None:
    foreign = make_event(0).model_copy(update={"vehicle_id": "sim-vehicle-99"})
    _put(store, foreign, make_event(1))
    assert [e.event_id for e in reduction_stream(store)] == [foreign.event_id]


def test_stream_without_owner_and_without_rows_takes_the_first_mark(
    store: SqliteEventStore,
) -> None:
    # Solo un derivado en el journal (no es entrada) y un pánico en conflicto con él.
    derived = validate_event(
        {
            **json.loads(serialize_event(make_event(0))),
            "event_type": "security.state_changed",
            "source": "edge",
            "schema_version": "1.2",
            "payload": {
                "dimension": "security",
                "from_state": "NORMAL",
                "to_state": "SUSPICIOUS",
                "rule_id": "R-003",
                "rule_version": 1,
                "cause_event_ids": [str(event_id(5))],
            },
        }
    )
    _put(store, derived)
    store.receive(make_event(0, eid=900, event_type="panic.pressed", payload=PANIC))
    assert [e.event_id for e in reduction_stream(store)] == [event_id(900)]


def test_stream_of_an_empty_store_is_empty(store: SqliteEventStore) -> None:
    assert list(reduction_stream(store)) == []


def test_stream_skips_a_foreign_conflict_mark(store: SqliteEventStore) -> None:
    _put(store, make_event(0))
    panic = make_event(0, eid=900, event_type="panic.pressed", payload=PANIC)
    store.receive(panic.model_copy(update={"vehicle_id": "sim-vehicle-99"}))
    _put(store, make_event(1))
    store.receive(
        make_event(1, eid=901, event_type="panic.pressed", payload=PANIC).model_copy(
            update={"vehicle_id": "sim-vehicle-99"}
        )
    )
    assert [e.event_id for e in reduction_stream(store, EDGE.vehicle)] == [
        event_id(1),
        event_id(2),
    ]


def _flooded(db: Path, clock: VirtualClock[int], sensors: int) -> SqliteEventStore:
    policy = RetentionPolicy(flood_individual_limit=1)
    store = SqliteEventStore.open(db, boot_id=BOOT, clock=clock, policy=policy)
    for n in range(sensors):
        event = make_event(n, event_type="tamper.detected", payload=_tamper(f"s{n}"))
        store.receive(event)
    store.process_inbox()
    return store


def test_flood_evidence_is_one_event_per_sensor_with_a_stable_id(db: Path) -> None:
    clock: VirtualClock[int] = VirtualClock(T0)
    # Los primeros ``SENSOR_CAP`` sensores distintos entran uno a uno; los siguientes se
    # agregan en la ventana con su ``sensor_id``.
    with _flooded(db, clock, 34) as store:
        evidence = flood_evidence(store)
        assert [e.payload["sensor_id"] for e in evidence] == ["s32", "s33"]
        assert all(e.event_type == "tamper.detected" and e.source == "edge" for e in evidence)
        assert all(e.occurred_at == T0 and not e.conflict for e in evidence)
        assert evidence == flood_evidence(store)
        assert len({e.event_id for e in evidence}) == 2
        # La evidencia viva va al final del orden.
        assert list(reduction_stream(store))[-2:] == list(evidence)


def test_flood_evidence_ignores_identity_windows(db: Path) -> None:
    clock: VirtualClock[int] = VirtualClock(T0)
    policy = RetentionPolicy(flood_individual_limit=1)
    failed = {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1}
    with SqliteEventStore.open(db, boot_id=BOOT, clock=clock, policy=policy) as store:
        for n in range(3):
            store.receive(
                make_event(n, event_type="identity.failed", payload=failed, source="edge")
            )
        assert store.open_flood_windows()
        assert flood_evidence(store) == ()


# ---------- store_health ----------


def test_store_health_is_healthy_by_default(store: SqliteEventStore) -> None:
    assert store_health(store) == (HealthState.HEALTHY, ())


def test_store_health_degrades_on_quarantine(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store._live().execute("UPDATE inbox SET raw_sha256 = 'x'")
    store.process_inbox()
    assert store.quarantined()
    assert store_health(store) == (HealthState.DEGRADED, ("quarantine",))


def test_store_health_degrades_on_damaged_p0_evidence(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store.receive(make_event(0, eid=900, event_type="panic.pressed", payload=PANIC))
    store._live().execute("UPDATE anomalies SET raw_sha256 = 'x'")
    assert store_health(store) == (HealthState.DEGRADED, ("p0_damaged",))


def test_store_health_degrades_on_budget(db: Path) -> None:
    policy = RetentionPolicy(total_bytes=600)
    with SqliteEventStore.open(db, boot_id=BOOT, policy=policy) as store:
        n = 0
        while not store.budget().degraded:
            store.receive(make_event(n))
            n += 1
        assert store_health(store) == (HealthState.DEGRADED, ("budget",))


def test_store_health_is_fault_when_rolled_back(store: SqliteEventStore) -> None:
    store._rolled_back = True
    assert store_health(store) == (HealthState.FAULT, ("rolled_back",))


def test_store_health_lists_every_reason(store: SqliteEventStore) -> None:
    store.receive(make_event(0))
    store.receive(make_event(0, eid=900, event_type="panic.pressed", payload=PANIC))
    store._live().execute("UPDATE anomalies SET raw_sha256 = 'x'")
    store._live().execute("UPDATE inbox SET raw_sha256 = 'x'")
    store.process_inbox()
    store._rolled_back = True
    assert store_health(store) == (
        HealthState.FAULT,
        ("quarantine", "p0_damaged", "rolled_back"),
    )


# ---------- derived_events ----------

CAUSE = InputEvent(event_id(7), "panic.pressed", 0, T0, "simulation", PANIC)
INCIDENT = Incident(
    incident_id=UUID("00000000-0000-5000-8000-0000000000ab"),
    kind="panic",
    severity="critical",
    status=IncidentStatus("open"),
    security_state=SecurityState.INCIDENT,
    source_event_ids=(event_id(7), event_id(7), event_id(8)),
    rule_id="R-001",
)


def _step(*decisions: object) -> Step:
    return Step(_initial(), tuple(decisions))  # type: ignore[arg-type]


def test_derived_state_changed() -> None:
    change = StateChanged(Dimension.health, "HEALTHY", "DEGRADED", "R-042", 1, (event_id(7),))
    (event,) = derived_events(CAUSE, _step(change), EDGE, 5)
    assert event.event_type == "security.state_changed"
    assert _plain(event.payload) == {
        "dimension": "health",
        "from_state": "HEALTHY",
        "to_state": "DEGRADED",
        "rule_id": "R-042",
        "rule_version": 1,
        "cause_event_ids": [str(event_id(7))],
    }
    assert event.event_id == uuid5(NS_DERIVED, f"{event_id(7)}:0")
    assert event.causation_id == event_id(7)
    assert event.correlation_id is None
    assert (event.sequence, event.device_id, event.source) == (5, "sim-edge-01", "edge")
    assert (event.schema_version, event.clock_uncertainty_ms) == (EDGE_SCHEMA_VERSION, 0)
    assert (event.tenant_id, event.vehicle_id, event.boot_id) == (
        "sim-tenant",
        "sim-vehicle-01",
        BOOT,
    )
    assert event.occurred_at == "2026-01-01T00:00:00Z"


def test_derived_incident_opened_dedupes_sources() -> None:
    opened = IncidentOpened(INCIDENT, "R-001", 1, (event_id(7),))
    (event,) = derived_events(CAUSE, _step(opened), EDGE, 0)
    assert event.event_type == "incident.created"
    assert event.correlation_id == INCIDENT.incident_id
    assert _plain(event.payload) == {
        "incident_id": str(INCIDENT.incident_id),
        "kind": "panic",
        "severity": "critical",
        "status": "open",
        "security_state": "INCIDENT",
        "source_event_ids": [str(event_id(7)), str(event_id(8))],
        "rule_id": "R-001",
        "rule_version": 1,
    }


def test_derived_incident_updated_by_rule_and_by_action() -> None:
    by_rule = IncidentUpdated(INCIDENT, None, "R-004", 1, (event_id(7),))
    by_action = IncidentUpdated(INCIDENT, event_id(9), "R-010", 1, (event_id(9),))
    rule, action = derived_events(CAUSE, _step(by_rule, by_action), EDGE, 0)
    assert rule.event_type == action.event_type == "incident.updated"
    assert (rule.payload["rule_id"], rule.payload["rule_version"]) == ("R-004", 1)
    assert "action_event_id" not in rule.payload
    assert action.payload["action_event_id"] == str(event_id(9))
    assert "rule_id" not in action.payload
    assert "rule_version" not in action.payload
    assert (rule.sequence, action.sequence) == (0, 1)
    assert action.event_id == uuid5(NS_DERIVED, f"{event_id(7)}:1")


def test_derived_sensor_fault_and_rejection_has_no_event() -> None:
    fault = SensorFaultDetected("door-1", "stuck", "R-040", 1, (event_id(7),))
    rejected = ActionRejected(event_id(9), "not_operator", "R-010", 1, (event_id(9),))
    (event,) = derived_events(CAUSE, _step(rejected, fault), EDGE, 3)
    assert event.event_type == "device.sensor_fault"
    assert _plain(event.payload) == {"sensor_id": "door-1", "fault": "stuck"}
    # El índice es el de la decisión en el paso (el rechazo ocupa el 0).
    assert event.event_id == uuid5(NS_DERIVED, f"{event_id(7)}:1")
    assert event.sequence == 3


def test_derived_ids_are_capped_at_the_schema_limit() -> None:
    causes = tuple(uuid5(NS_DERIVED, str(n)) for n in range(300))
    change = StateChanged(Dimension.health, "HEALTHY", "DEGRADED", "R-042", 1, causes)
    (event,) = derived_events(CAUSE, _step(change), EDGE, 0)
    assert len(event.payload["cause_event_ids"]) == 256  # type: ignore[arg-type]


# ---------- LiveProjection ----------


def test_projection_writes_each_step_derived_once(store: SqliteEventStore) -> None:
    _put(store, make_event(0, event_type="tamper.detected", payload=_tamper()))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert live.state.security is SecurityState.SUSPICIOUS
    assert _types(store) == ["tamper.detected", "security.state_changed"]
    assert len(live.steps) == 1
    assert live.catch_up() == 0
    # Un reinicio reduce todo de nuevo y no repite derivados.
    again = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert state_hash(again.state) == state_hash(live.state)
    assert _types(store) == ["tamper.detected", "security.state_changed"]


def test_projection_reduces_new_rows_and_marks(store: SqliteEventStore) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert live.catch_up() == 0
    _put(store, make_event(0))
    store.receive(make_event(0, eid=900, event_type="panic.pressed", payload=PANIC))
    assert live.catch_up() == 2
    assert live.state.security is SecurityState.INCIDENT
    assert live.state.health is HealthState.DEGRADED
    assert live.catch_up() == 0
    final, _ = fold(_initial(), reduction_stream(store, EDGE.vehicle))
    assert state_hash(final) == state_hash(live.state)


def test_projection_skips_foreign_rows_but_advances(store: SqliteEventStore) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, make_event(0).model_copy(update={"vehicle_id": "sim-vehicle-99"}))
    assert live.catch_up() == 0
    _put(store, make_event(1))
    assert live.catch_up() == 1


def test_projection_writes_a_step_missing_after_a_crash(store: SqliteEventStore) -> None:
    # ``kill -9`` entre el commit del evento y el de sus derivados: el reinicio los escribe.
    _put(store, make_event(0, event_type="tamper.detected", payload=_tamper()))
    assert _types(store) == ["tamper.detected"]
    LiveProjection(store, initial=_initial(), edge=EDGE)
    assert _types(store) == ["tamper.detected", "security.state_changed"]


def test_projection_health_is_the_worst(store: SqliteEventStore) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert live.health is HealthState.HEALTHY
    store._rolled_back = True
    assert live.health is HealthState.FAULT


def test_projection_overlay_is_provisional(db: Path) -> None:
    clock: VirtualClock[int] = VirtualClock(T0)
    with _flooded(db, clock, 34) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        # s0..s31 entraron al journal (ALERT); s32 y s33 están en la ventana y suman
        # evidencia al incidente solo en el estado vivo.
        assert live.committed_state.security is SecurityState.ALERT
        assert len(live.provisional_steps) == 2
        assert state_hash(live.state) != state_hash(live.committed_state)
        written = _types(store)
        live.state  # noqa: B018 - leer el estado vivo no escribe nada
        assert _types(store) == written
        final, _ = fold(_initial(), reduction_stream(store, EDGE.vehicle))
        assert state_hash(final) == state_hash(live.state)
        # Al cerrarse la ventana su resumen entra al journal y lo confirmado lo incluye.
        clock.advance(timedelta(seconds=601))
        store.process_inbox()
        live.catch_up()
        assert live.provisional_steps == ()
        assert len(_types(store)) > len(written)
        final, _ = fold(_initial(), reduction_stream(store, EDGE.vehicle))
        assert state_hash(final) == state_hash(live.state)


# ---------- tick ----------


def test_tick_only_when_the_deadline_is_due(store: SqliteEventStore) -> None:
    _put(store, _at(make_event(0, event_type="tamper.detected", payload=_tamper()), 0))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    due = live.next_deadline()
    assert due == T0 + timedelta(seconds=600)
    assert not live.tick(due - timedelta(microseconds=1))
    assert live.last_tick is None
    assert live.tick(due)
    assert live.state.security is SecurityState.NORMAL
    tick = live.last_tick
    assert tick is not None
    assert (tick.event_type, tick.source, tick.device_id) == ("clock.tick", "edge", "sim-edge-01")
    assert dict(tick.payload) == {"due_at": format_utc(due)}
    assert tick.occurred_at == format_utc(due)
    assert tick.schema_version == "1.2"
    assert live.next_deadline() is None
    assert not live.tick(due + timedelta(hours=1))
    # El tic está en el journal y el replay lo reduce igual.
    assert "clock.tick" in _types(store)
    final, _ = fold(_initial(), reduction_stream(store, EDGE.vehicle))
    assert state_hash(final) == state_hash(live.state)


def test_tick_without_deadline_writes_nothing(store: SqliteEventStore) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert not live.tick(T0 + timedelta(days=1))
    assert store.journal_count() == 0


def test_derived_and_tick_sequences_are_the_edge_own(store: SqliteEventStore) -> None:
    _put(store, _at(make_event(0, event_type="tamper.detected", payload=_tamper()), 0))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    live.tick(T0 + timedelta(seconds=600))
    edge_rows = [
        e.event.sequence for e in store.journal_since() if e.event.device_id == "sim-edge-01"
    ]
    assert edge_rows == [0, 1, 2]
    assert store.next_sequence("sim-device-01") == 1


# ---------- derivados sin espacio ----------


def test_refused_derived_are_retried(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _put(store, make_event(0, event_type="tamper.detected", payload=_tamper()))
        real = store.receive_many
        refuse = {"on": True}

        def flaky(events: list[GuardianEvent]) -> list[Any]:
            receipts = real(events) if not refuse["on"] else None
            if receipts is not None:
                return receipts
            from guardian_adapters.sqlite_store import Receipt

            return [Receipt(e.event_id, ReceiptStatus.REFUSED) for e in events]

        monkeypatch.setattr(SqliteEventStore, "receive_many", lambda _self, ev: flaky(ev))
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        assert live.unwritten == 1
        assert _types(store) == ["tamper.detected"]
        refuse["on"] = False
        live.catch_up()
        assert live.unwritten == 0
        assert _types(store) == ["tamper.detected", "security.state_changed"]


def test_partly_written_step_writes_only_the_missing(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Un paso con varios derivados del que solo se escribió el primero: el reinicio escribe
    # los que faltan, renumerados para que la secuencia del edge no tenga huecos.
    _put(store, make_event(0, event_type="panic.pressed", payload=PANIC))
    with monkeypatch.context() as patch:
        patch.setattr(LiveProjection, "_store_derived", _send_first_only)
        LiveProjection(store, initial=_initial(), edge=EDGE)
    assert store.journal_count() == 2
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    edge = [e.event for e in store.journal_since() if e.event.device_id == "sim-edge-01"]
    expected = derived_events(
        InputEvent(event_id(1), "panic.pressed", 0, T0, "simulation", PANIC),
        live.steps[0],
        EDGE,
        0,
    )
    assert len(expected) >= 2
    assert [e.event_id for e in edge] == [e.event_id for e in expected]
    assert [e.sequence for e in edge] == list(range(len(edge)))


def _send_first_only(self: LiveProjection, events: list[GuardianEvent]) -> None:
    self._store.receive(events[0])
    self._store.process_inbox()


def test_projection_rejects_nothing_for_an_unknown_decision() -> None:
    assert projection._payload(object(), SecurityState.NORMAL) is None  # type: ignore[arg-type]


def test_validate_event_accepts_every_derived_shape() -> None:
    # El sobre derivado pasa el schema completo (lo valida ``derived_events``).
    change = StateChanged(Dimension.security, "INCIDENT", "RECOVERY", "R-010", 1, (event_id(7),))
    (event,) = derived_events(CAUSE, _step(change), EDGE, 0)
    assert validate_event(event.model_dump(mode="json", exclude_none=True)) == event


def test_unwritten_derived_already_in_the_store_is_not_resent(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from guardian_adapters.sqlite_store import Receipt

    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _put(store, make_event(0, event_type="tamper.detected", payload=_tamper()))
        real = SqliteEventStore.receive_many
        refused: list[GuardianEvent] = []

        def refuse(_self: SqliteEventStore, events: list[GuardianEvent]) -> list[Receipt]:
            refused.extend(events)
            return [Receipt(e.event_id, ReceiptStatus.REFUSED) for e in events]

        monkeypatch.setattr(SqliteEventStore, "receive_many", refuse)
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        assert live.unwritten == 1
        monkeypatch.setattr(SqliteEventStore, "receive_many", real)
        # Otro arranque ya lo escribió: el reintento no lo vuelve a mandar.
        _put(store, *refused)
        rows = store.journal_count()
        live.catch_up()
        assert (live.unwritten, store.journal_count()) == (0, rows)


def test_a_closed_update_never_reports_an_unresolved_level() -> None:
    closed = replace(INCIDENT, status=IncidentStatus("closed"))
    update = IncidentUpdated(closed, event_id(9), "R-010", 1, (event_id(9),))
    to_normal = StateChanged(Dimension.security, "ALERT", "NORMAL", "R-010", 1, (event_id(9),))
    # Con una transición posterior a un nivel resuelto, ese nivel.
    first, _ = derived_events(CAUSE, _step(update, to_normal), EDGE, 0)
    assert first.payload["security_state"] == "NORMAL"
    # Sin transición, y con el vehículo en INCIDENT después del paso: RECOVERY.
    step = Step(replace(_initial(), security=SecurityState.INCIDENT), (update,))
    (only,) = derived_events(CAUSE, step, EDGE, 0)
    assert only.payload["security_state"] == "RECOVERY"
