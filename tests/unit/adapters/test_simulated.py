"""L1: fuente de sensores simulada (autor)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from guardian_adapters.simulated import (
    PORT_EVENT_TYPES,
    SENSOR_EVENT_TYPES,
    SIMULATION_IDENTITY,
    DeviceIdentity,
    SimulatedPortInputs,
    SimulatedSensorSource,
)
from guardian_contracts import INPUT_EVENT_TYPES, ContractViolation
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator

T0 = datetime(2026, 1, 1, tzinfo=UTC)
GNSS = {"link": "gnss", "signal_dbm": None}


def make(
    seed: int = 1, boot: UUID | None = None
) -> tuple[SimulatedSensorSource, VirtualClock[int]]:
    clock: VirtualClock[int] = VirtualClock(T0)
    return SimulatedSensorSource(
        SIMULATION_IDENTITY, clock, DeterministicIdGenerator(seed), boot
    ), clock


def test_identity_constants() -> None:
    assert DeviceIdentity("sim-tenant", "sim-device-01", "sim-vehicle-01") == SIMULATION_IDENTITY


def test_envelope_is_filled_and_valid() -> None:
    source, clock = make()
    clock.advance(timedelta(seconds=10, microseconds=5))
    event = source.emit("connectivity.gnss_lost", GNSS)
    assert event.schema_version == "1.0"
    assert (event.tenant_id, event.device_id, event.vehicle_id) == (
        "sim-tenant",
        "sim-device-01",
        "sim-vehicle-01",
    )
    assert event.sequence == 0
    assert event.occurred_at == "2026-01-01T00:00:10.000005Z"
    assert event.clock_uncertainty_ms == 0
    assert event.source == "simulation"
    assert event.boot_id == source.boot_id
    assert event.event_id != event.boot_id
    assert event.correlation_id is None


def test_boot_id_comes_from_ids_when_absent_and_is_kept_when_given() -> None:
    gen = DeterministicIdGenerator(1)
    expected_boot = gen.next_uuid()
    source, _ = make(seed=1)
    assert source.boot_id == expected_boot
    fixed = UUID("6f1c2a3e-9b4d-4e7a-8c21-0d5e6f7a8b90")
    given_boot, _ = make(seed=1, boot=fixed)
    assert given_boot.boot_id == fixed
    assert given_boot.emit("connectivity.gnss_lost", GNSS).event_id == expected_boot


def test_sequence_increments_by_one() -> None:
    source, _ = make()
    seqs = [source.emit("connectivity.gnss_lost", GNSS).sequence for _ in range(5)]
    assert seqs == [0, 1, 2, 3, 4]


def test_port_and_sensor_types_partition_the_inputs() -> None:
    assert PORT_EVENT_TYPES | SENSOR_EVENT_TYPES == INPUT_EVENT_TYPES
    assert not PORT_EVENT_TYPES & SENSOR_EVENT_TYPES
    assert {
        "clock.tick",
        "config.applied",
        "identity.authenticated",
        "identity.failed",
        "incident.action",
        "maintenance.window_closed",
        "maintenance.window_opened",
    } == PORT_EVENT_TYPES


@pytest.mark.parametrize("event_type", sorted(PORT_EVENT_TYPES))
def test_sensor_source_rejects_port_types_without_consuming_sequence(event_type: str) -> None:
    from _support.payloads import PAYLOADS

    source, _ = make()
    with pytest.raises(ContractViolation, match="puerto de sensores"):
        source.emit(event_type, PAYLOADS[event_type])
    assert source.emit("connectivity.gnss_lost", GNSS).sequence == 0


def test_clock_tick_is_emitted_with_schema_1_2() -> None:
    source, _ = make()
    event = SimulatedPortInputs(source).emit("clock.tick", {"due_at": "2026-01-01T00:02:00Z"})
    assert event.schema_version == "1.2"
    assert source.emit("connectivity.gnss_lost", GNSS).schema_version == "1.0"


def test_port_inputs_default_to_edge_and_share_sequence_with_sensors() -> None:
    source, _ = make()
    ports = SimulatedPortInputs(source)
    first = source.emit("connectivity.gnss_lost", GNSS)
    event = ports.emit(
        "config.applied", {"config_version": 1, "sha256": "a" * 64, "signed_by": "key-sim"}
    )
    assert event.source == "edge"
    assert event.boot_id == first.boot_id
    assert event.sequence == 1


def test_port_inputs_reject_sensor_and_derived_types() -> None:
    source, _ = make()
    ports = SimulatedPortInputs(source)
    with pytest.raises(ContractViolation, match="puerto autenticado"):
        ports.emit("connectivity.gnss_lost", GNSS)
    with pytest.raises(ContractViolation, match="derivado"):
        ports.emit("incident.created", {})
    assert source.emit("connectivity.gnss_lost", GNSS).sequence == 0


def test_explicit_source_and_correlation() -> None:
    source, _ = make()
    corr = UUID(int=99, version=4)
    event = source.emit("connectivity.gnss_lost", GNSS, source="teltonika", correlation_id=corr)
    assert event.source == "teltonika"
    assert event.correlation_id == corr


@pytest.mark.parametrize(
    ("event_type", "payload", "source", "fragment"),
    [
        ("incident.created", {}, None, "derivado"),
        ("device.heartbeat", {}, "edge", "derivado"),
        ("door.exploded", {}, None, "desconocido"),
        ("connectivity.gnss_lost", {"link": "cellular"}, None, "const"),
        ("connectivity.gnss_lost", {"link": "gnss", "pin": "0" * 4}, None, "additionalProperties"),
        ("door.opened", {"door": "driver", "sensor_id": "door-1"}, "edge", "enum"),
    ],
)
def test_rejections_do_not_consume_sequence(
    event_type: str, payload: dict[str, object], source: str | None, fragment: str
) -> None:
    src, _ = make()
    with pytest.raises(ContractViolation) as info:
        src.emit(event_type, payload, source=source)
    assert fragment in str(info.value)
    assert src.emit("connectivity.gnss_lost", GNSS).sequence == 0


def test_accepts_frozen_mappings_from_scenarios() -> None:
    from types import MappingProxyType

    source, _ = make()
    event = source.emit("connectivity.gnss_lost", MappingProxyType(GNSS))
    assert event.payload == GNSS


def test_first_sequence_continues_a_persisted_sequence() -> None:
    from datetime import UTC, datetime

    from guardian_adapters.simulated import SIMULATION_IDENTITY, SimulatedSensorSource
    from guardian_domain.clock import VirtualClock
    from guardian_domain.ids import DeterministicIdGenerator

    clock: VirtualClock[int] = VirtualClock(datetime(2026, 1, 1, tzinfo=UTC))
    source = SimulatedSensorSource(
        SIMULATION_IDENTITY, clock, DeterministicIdGenerator(1), first_sequence=41
    )
    assert source.emit("connectivity.gnss_lost", {"link": "gnss"}).sequence == 41
    assert source.emit("connectivity.gnss_lost", {"link": "gnss"}).sequence == 42


@pytest.mark.parametrize("bad", [-1, True, 1.0, "3"])
def test_first_sequence_must_be_a_non_negative_int(bad: object) -> None:
    from datetime import UTC, datetime

    from guardian_adapters.simulated import SIMULATION_IDENTITY, SimulatedSensorSource
    from guardian_domain.clock import VirtualClock
    from guardian_domain.ids import DeterministicIdGenerator

    clock: VirtualClock[int] = VirtualClock(datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(ValueError, match="first_sequence"):
        SimulatedSensorSource(
            SIMULATION_IDENTITY,
            clock,
            DeterministicIdGenerator(1),
            first_sequence=bad,  # type: ignore[arg-type]
        )
