"""Especificación de `guardian_domain.state` (Sprint 3, PR A).

Fuente: SPRINT-03-PLAN §4.1 (enums, `Context`, `Incident`, `GuardianState`,
`GuardianState.initial` y sus `ValueError`, `state_hash`), ADR-0010 (cuatro dimensiones) y
el schema de eventos (valores de los enums).

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN` y se listan en el informe del
especificador del Sprint 3 (PR-0010).

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import dataclasses
import re
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

# isort: split
from guardian_domain.state import (
    ConnectivityState,
    Context,
    Dimension,
    GuardianState,
    HealthState,
    IncidentStatus,
    PowerState,
    SecurityState,
    SensorStatus,
    state_hash,
)

pytestmark = pytest.mark.spec

EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
HEX64 = re.compile(r"[0-9a-f]{64}")


# ---------------------------------------------------------------------------
# Enums: mismos valores que ADR-0010 y el schema
# ---------------------------------------------------------------------------


def _defs(spec: SimpleNamespace, name: str) -> list[str]:
    values: list[str] = spec.event_schema["$defs"][name]["enum"]
    return values


def test_security_state_values_match_the_schema(spec: SimpleNamespace) -> None:
    assert [s.value for s in SecurityState] == [
        "NORMAL",
        "SUSPICIOUS",
        "ALERT",
        "INCIDENT",
        "RECOVERY",
    ]
    assert {s.value for s in SecurityState} == set(_defs(spec, "security_state"))


def test_connectivity_power_health_values_match_the_schema(spec: SimpleNamespace) -> None:
    assert [s.value for s in ConnectivityState] == ["ONLINE", "DEGRADED", "OFFLINE"]
    assert [s.value for s in PowerState] == ["MAIN", "BACKUP", "LOW_POWER"]
    assert [s.value for s in HealthState] == ["HEALTHY", "DEGRADED", "FAULT"]
    assert {s.value for s in ConnectivityState} == set(_defs(spec, "connectivity_state"))
    assert {s.value for s in PowerState} == set(_defs(spec, "power_state"))
    assert {s.value for s in HealthState} == set(_defs(spec, "health_state"))


def test_sensor_dimension_and_incident_status_values(spec: SimpleNamespace) -> None:
    assert [s.value for s in SensorStatus] == ["OK", "STUCK", "MISSING", "UNKNOWN"]
    assert [d.value for d in Dimension] == ["security", "connectivity", "power", "health"]
    dims = spec.event_schema["$defs"]["payload_security_state_changed"]["properties"]["dimension"]
    assert {d.value for d in Dimension} == set(dims["enum"])
    assert [s.value for s in IncidentStatus] == ["open", "acknowledged", "recovery", "closed"]
    statuses = spec.event_schema["$defs"]["payload_incident_updated"]["properties"]["status"]
    assert {s.value for s in IncidentStatus} == set(statuses["enum"])


def test_enums_are_str_enums() -> None:
    """`StrEnum`: cada valor es igual a su cadena (así se compara con el schema)."""
    for enum in (
        SecurityState,
        ConnectivityState,
        PowerState,
        HealthState,
        SensorStatus,
        Dimension,
        IncidentStatus,
    ):
        for member in enum:
            assert isinstance(member, str)
            assert member == member.value


# ---------------------------------------------------------------------------
# Context e inmutabilidad
# ---------------------------------------------------------------------------


def _initial(**overrides: object) -> GuardianState:
    kwargs: dict[str, object] = {
        "security": SecurityState.NORMAL,
        "connectivity": ConnectivityState.ONLINE,
        "power": PowerState.MAIN,
        "health": HealthState.HEALTHY,
        "context": Context(parked=False, maintenance_window=False, driver_authenticated=False),
        "at": EPOCH,
    }
    kwargs.update(overrides)
    return GuardianState.initial(**kwargs)  # type: ignore[arg-type]


def test_context_is_frozen() -> None:
    context = Context(parked=True, maintenance_window=False, driver_authenticated=True)
    assert (context.parked, context.maintenance_window, context.driver_authenticated) == (
        True,
        False,
        True,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        context.parked = False  # type: ignore[misc]


def test_guardian_state_is_frozen_and_exposes_the_minimum_fields() -> None:
    state = _initial()
    assert state.security == SecurityState.NORMAL
    assert state.connectivity == ConnectivityState.ONLINE
    assert state.power == PowerState.MAIN
    assert state.health == HealthState.HEALTHY
    assert state.incidents == ()
    assert isinstance(state.sensors, tuple)
    assert isinstance(state.config_version, int)
    assert not isinstance(state.config_version, bool)
    with pytest.raises(dataclasses.FrozenInstanceError):
        state.security = SecurityState.ALERT  # type: ignore[misc]


def test_initial_state_has_no_sensor_in_fault() -> None:
    """AMBIGÜEDAD S3-14: no se dice si `sensors` arranca vacío; se fija que ninguno falla."""
    state = _initial()
    assert all(status == SensorStatus.OK for _, status in state.sensors)


# ---------------------------------------------------------------------------
# GuardianState.initial: lo representable y los ValueError
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "security",
    [SecurityState.SUSPICIOUS, SecurityState.ALERT, SecurityState.INCIDENT, SecurityState.RECOVERY],
)
def test_initial_security_other_than_normal_is_value_error(security: SecurityState) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el contrato solo fija el tipo
        _initial(security=security)


def test_initial_connectivity_degraded_is_value_error() -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        _initial(connectivity=ConnectivityState.DEGRADED)


@pytest.mark.parametrize("connectivity", [ConnectivityState.ONLINE, ConnectivityState.OFFLINE])
def test_initial_connectivity_online_or_offline(connectivity: ConnectivityState) -> None:
    assert _initial(connectivity=connectivity).connectivity == connectivity


@pytest.mark.parametrize("power", list(PowerState))
def test_initial_power_accepts_every_value(power: PowerState) -> None:
    assert _initial(power=power).power == power


@pytest.mark.parametrize("health", [HealthState.DEGRADED, HealthState.FAULT])
def test_initial_health_other_than_healthy_is_value_error(health: HealthState) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        _initial(health=health)


@pytest.mark.parametrize(
    "at",
    [
        datetime(2026, 1, 1),
        datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=1))),
        datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=-3))),
    ],
    ids=["naive", "plus-1h", "minus-3h"],
)
def test_initial_at_without_zone_or_with_offset_is_value_error(at: datetime) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        _initial(at=at)


def test_initial_at_with_a_zero_offset_zone_is_accepted() -> None:
    """Offset 0 con otra `tzinfo` (no `UTC`) es UTC: se acepta y da el mismo estado."""
    other = _initial(at=datetime(2026, 1, 1, tzinfo=timezone(timedelta(0))))
    assert other == _initial()
    assert state_hash(other) == state_hash(_initial())


@pytest.mark.parametrize("parked", [False, True])
@pytest.mark.parametrize("maintenance", [False, True])
@pytest.mark.parametrize("driver", [False, True])
def test_initial_accepts_every_context(parked: bool, maintenance: bool, driver: bool) -> None:
    context = Context(parked=parked, maintenance_window=maintenance, driver_authenticated=driver)
    state = _initial(context=context)
    assert state.security == SecurityState.NORMAL
    assert state.incidents == ()


# ---------------------------------------------------------------------------
# state_hash
# ---------------------------------------------------------------------------


def test_state_hash_is_lowercase_sha256_hex() -> None:
    value = state_hash(_initial())
    assert isinstance(value, str)
    assert HEX64.fullmatch(value)


def test_equal_states_have_equal_hashes() -> None:
    assert _initial() == _initial()
    assert state_hash(_initial()) == state_hash(_initial())


@pytest.mark.parametrize(
    "overrides",
    [
        {"connectivity": ConnectivityState.OFFLINE},
        {"power": PowerState.BACKUP},
        {"power": PowerState.LOW_POWER},
        {"context": Context(parked=True, maintenance_window=False, driver_authenticated=False)},
        {"context": Context(parked=False, maintenance_window=True, driver_authenticated=False)},
        {"context": Context(parked=False, maintenance_window=False, driver_authenticated=True)},
        {"at": EPOCH + timedelta(seconds=1)},
    ],
    ids=["offline", "backup", "low-power", "parked", "maintenance", "driver", "later-at"],
)
def test_distinct_states_have_distinct_hashes(overrides: dict[str, object]) -> None:
    """El contexto, las ventanas y el instante no son campos públicos, pero entran en el hash.

    AMBIGÜEDAD S3-02: se fija que el instante `t` del estado (el de `at` y luego
    `max(t_anterior, occurred_at)`) es parte del estado completo y cambia el hash.
    """
    base = _initial()
    other = _initial(**overrides)
    assert other != base
    assert state_hash(other) != state_hash(base)


def test_hash_is_stable_across_constructions_and_is_not_identity_based() -> None:
    hashes = {state_hash(_initial(power=PowerState.BACKUP)) for _ in range(5)}
    assert len(hashes) == 1
