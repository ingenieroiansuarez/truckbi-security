"""``guardian_edge.reduction``: conversión al dominio y journal de un solo vehículo."""

from __future__ import annotations

from datetime import UTC, datetime

from guardian_contracts import GuardianEvent, validate_event
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge.reduction import reduce_journal, to_input_event

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _event(n: int, tenant: str, vehicle: str) -> GuardianEvent:
    return validate_event(
        {
            "schema_version": "1.0",
            "event_id": f"00000000-0000-4000-8000-{n:012x}",
            "tenant_id": tenant,
            "device_id": "dev-1",
            "vehicle_id": vehicle,
            "boot_id": "00000000-0000-4000-8000-00000000b001",
            "sequence": n,
            "occurred_at": f"2026-01-01T00:00:{n:02d}Z",
            "clock_uncertainty_ms": 0,
            "event_type": "panic.pressed",
            "source": "sensor_board",
            "payload": {"input_id": f"p{n}", "mode": "silent"},
        }
    )


def test_to_input_event_keeps_time_and_ids() -> None:
    event = _event(3, "t-a", "veh-a")
    converted = to_input_event(event)
    assert converted.event_id == event.event_id
    assert converted.sequence == 3
    assert converted.occurred_at == datetime(2026, 1, 1, 0, 0, 3, tzinfo=UTC)


def test_foreign_tenant_or_vehicle_is_ignored() -> None:
    own = _event(1, "t-a", "veh-a")
    other_vehicle = _event(2, "t-a", "veh-b")
    other_tenant = _event(3, "t-b", "veh-a")
    final, steps = reduce_journal(_initial(), [own, other_vehicle, other_tenant])
    assert [len(s.decisions) > 0 for s in steps] == [True, False, False]
    assert steps[1].state is steps[0].state
    assert steps[2].state is steps[0].state
    assert [i.source_event_ids for i in final.incidents] == [(own.event_id,)]
