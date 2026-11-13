"""L2: fuente simulada → validación → lista de eventos, con el reloj virtual real."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from _support.payloads import PAYLOADS
from guardian_adapters.simulated import (
    PORT_EVENT_TYPES,
    SIMULATION_IDENTITY,
    SimulatedPortInputs,
    SimulatedSensorSource,
)
from guardian_contracts import INPUT_EVENT_TYPES, parse_event, serialize_event
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def test_every_input_type_has_a_payload_here() -> None:
    assert set(PAYLOADS) == INPUT_EVENT_TYPES


def test_sensor_and_port_doubles_emit_valid_events_for_every_input_type() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    source = SimulatedSensorSource(SIMULATION_IDENTITY, clock, DeterministicIdGenerator(5))
    ports = SimulatedPortInputs(source)
    for i, event_type in enumerate(sorted(PAYLOADS)):
        clock.schedule_at(T0 + timedelta(seconds=i), event_type)
    delivered = []
    while (due := clock.step()) is not None:
        port = ports if due.item in PORT_EVENT_TYPES else source
        delivered.append(port.emit(due.item, PAYLOADS[due.item]))
    assert [e.event_type for e in delivered] == sorted(PAYLOADS)
    assert [e.sequence for e in delivered] == list(range(len(PAYLOADS)))
    assert len({e.event_id for e in delivered}) == len(delivered)
    for event in delivered:
        # Lo que produce la fuente sobrevive a la frontera JSON completa.
        assert parse_event(serialize_event(event)) == event
