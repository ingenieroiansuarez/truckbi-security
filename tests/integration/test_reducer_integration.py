"""L2: fuente simulada → journal SQLite real → reducer → proyección; reinicio → mismo
estado (ROADMAP Sprint 3, integración)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from guardian_adapters.simulated import (
    SIMULATION_IDENTITY,
    SimulatedPortInputs,
    SimulatedSensorSource,
)
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import INPUT_EVENT_TYPES, validate_event
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_domain.reducer import INPUT_TYPES, IncidentOpened
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
    state_hash,
)
from guardian_edge.reduction import reduce_journal, to_input_event

T0 = datetime(2026, 1, 1, tzinfo=UTC)
OPR = "opr-" + "c" * 32


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def test_domain_input_types_match_the_contract() -> None:
    assert INPUT_TYPES == INPUT_EVENT_TYPES


def test_journal_reducer_projection_and_restart(tmp_path: Path) -> None:
    db = tmp_path / "edge" / "journal.sqlite3"
    clock: VirtualClock[int] = VirtualClock(T0)
    ids = DeterministicIdGenerator(33)
    sensors = SimulatedSensorSource(SIMULATION_IDENTITY, clock, ids)
    ports = SimulatedPortInputs(sensors)
    with SqliteEventStore.open(db, boot_id=sensors.boot_id, clock=clock) as store:
        clock.advance(timedelta(seconds=5))
        opened = sensors.emit("door.opened", {"door": "cargo", "sensor_id": "door-1"})
        clock.advance(timedelta(seconds=5))
        lost = sensors.emit("connectivity.gnss_lost", {"link": "gnss"})
        for e in (opened, lost):
            store.receive(e)
        store.process_inbox()
        first, steps = reduce_journal(_initial(), store.replay())
        incident = first.incidents[0]
        clock.advance(timedelta(seconds=5))
        close = ports.emit(
            "incident.action",
            {
                "incident_id": str(incident.incident_id),
                "action": "close",
                "actor_kind": "operator",
                "actor_ref": OPR,
                "session_id": "00000000-0000-4000-8000-0000000000c1",
                "channel": "remote_signed",
            },
        )
        store.receive(close)
        store.process_inbox()
        live, _ = reduce_journal(_initial(), store.replay())
    assert first.security is SecurityState.ALERT
    assert first.connectivity is ConnectivityState.DEGRADED
    assert [type(d).__name__ for s in steps for d in s.decisions].count("IncidentOpened") == 1
    assert incident.source_event_ids == (opened.event_id,)
    assert live.security is SecurityState.RECOVERY
    # Reinicio: el mismo journal da el mismo estado.
    with SqliteEventStore.open(db, boot_id=ids.next_uuid(), clock=clock) as store:
        again, _ = reduce_journal(_initial(), store.replay())
    assert state_hash(again) == state_hash(live)


def test_derived_events_in_the_journal_do_not_feed_the_reducer() -> None:
    derived = validate_event(
        {
            "schema_version": "1.0",
            "event_id": "00000000-0000-4000-8000-0000000000d1",
            "tenant_id": "sim-tenant",
            "device_id": "sim-device-01",
            "vehicle_id": "sim-vehicle-01",
            "boot_id": "00000000-0000-4000-8000-0000000000b0",
            "sequence": 0,
            "occurred_at": "2026-01-01T00:10:00Z",
            "clock_uncertainty_ms": 0,
            "event_type": "security.state_changed",
            "source": "edge",
            "payload": {
                "dimension": "security",
                "from_state": "NORMAL",
                "to_state": "INCIDENT",
                "rule_id": "R-001",
                "rule_version": 1,
                "cause_event_ids": ["00000000-0000-4000-8000-0000000000d2"],
            },
        }
    )
    state, steps = reduce_journal(_initial(), [derived])
    assert state == _initial()
    assert steps[0].decisions == ()
    converted = to_input_event(derived)
    assert converted.occurred_at == T0 + timedelta(minutes=10)
    assert not any(isinstance(d, IncidentOpened) for d in steps[0].decisions)
