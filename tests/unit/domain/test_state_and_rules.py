"""L1: estado, hash y tabla de reglas (autor)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest

from guardian_domain.rules import (
    CONFIG_BOUNDS,
    DEFAULT_CONFIG,
    EVIDENCE_TYPES,
    INCIDENT_KIND_PRIORITY,
    RULES,
    SECURITY_TRANSITIONS,
    RuleConfig,
)
from guardian_domain.state import (
    MAINTENANCE_HARD_LIMIT,
    ConnectivityState,
    Context,
    Dimension,
    GuardianState,
    HealthState,
    Incident,
    IncidentStatus,
    PowerState,
    SecurityState,
    SensorStatus,
    require_utc,
    state_hash,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
CTX = Context(parked=True, maintenance_window=False, driver_authenticated=False)


def initial(**kw: object) -> GuardianState:
    args: dict[str, object] = {
        "security": SecurityState.NORMAL,
        "connectivity": ConnectivityState.ONLINE,
        "power": PowerState.MAIN,
        "health": HealthState.HEALTHY,
        "context": CTX,
        "at": T0,
    }
    args.update(kw)
    return GuardianState.initial(**args)  # type: ignore[arg-type]


def test_initial_defaults() -> None:
    s = initial()
    assert s.security is SecurityState.NORMAL
    assert s.connectivity is ConnectivityState.ONLINE
    assert s.lost_links == ()
    assert s.parked is True
    assert s.driver is None
    assert s.maintenance == ()
    assert s.incidents == ()
    assert s.sensors == ()
    assert s.config_version == 0
    assert s.clock == T0


def test_initial_offline_loses_both_links() -> None:
    assert initial(connectivity=ConnectivityState.OFFLINE).lost_links == ("cellular", "gnss")


def test_initial_context_opens_session_and_window() -> None:
    ctx = Context(parked=False, maintenance_window=True, driver_authenticated=True)
    s = initial(context=ctx)
    assert s.parked is False
    assert s.driver is not None
    assert s.driver.session_id is None
    assert s.driver.until == T0 + timedelta(seconds=28800)
    assert len(s.maintenance) == 1
    assert s.maintenance[0].window_id is None
    assert s.maintenance[0].until == T0 + MAINTENANCE_HARD_LIMIT
    custom = GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.BACKUP,
        health=HealthState.HEALTHY,
        context=ctx,
        at=T0,
        driver_session_s=60,
    )
    assert custom.driver is not None
    assert custom.driver.until == T0 + timedelta(seconds=60)
    assert custom.power is PowerState.BACKUP


@pytest.mark.parametrize(
    "kw",
    [
        {"security": SecurityState.ALERT},
        {"security": SecurityState.SUSPICIOUS},
        {"connectivity": ConnectivityState.DEGRADED},
        {"health": HealthState.DEGRADED},
        {"health": HealthState.FAULT},
        {"at": datetime(2026, 1, 1)},
        {"at": datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=-5)))},
    ],
)
def test_initial_rejects_unexplained_states(kw: dict[str, object]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        initial(**kw)


def test_require_utc() -> None:
    require_utc(T0, "x")
    with pytest.raises(ValueError, match="x debe ser UTC"):
        require_utc(datetime(2026, 1, 1), "x")


def test_incident_lookup_and_sensor_default() -> None:
    inc = Incident(
        UUID(int=1),
        "panic",
        "critical",
        IncidentStatus.open,
        SecurityState.INCIDENT,
        (UUID(int=2),),
        "R-001",
    )
    s = replace(initial(), incidents=(inc,), sensors=(("door-1", SensorStatus.STUCK),))
    assert s.incident(UUID(int=1)) is inc
    assert s.incident(UUID(int=9)) is None
    assert s.sensor("door-1") is SensorStatus.STUCK
    assert s.sensor("other") is SensorStatus.OK
    assert inc.awaiting_close
    assert replace(inc, status=IncidentStatus.acknowledged).awaiting_close
    assert not replace(inc, status=IncidentStatus.recovery).awaiting_close
    assert not replace(inc, status=IncidentStatus.closed).awaiting_close


def test_state_hash_is_stable_and_sensitive() -> None:
    a = initial()
    assert state_hash(a) == state_hash(initial())
    assert len(state_hash(a)) == 64
    assert state_hash(a) != state_hash(replace(a, parked=False))
    assert state_hash(a) != state_hash(replace(a, clock=T0 + timedelta(microseconds=1)))
    assert state_hash(a) != state_hash(replace(a, associable=(UUID(int=1),)))


def test_state_hash_rejects_unknown_types() -> None:
    with pytest.raises(TypeError):
        state_hash(replace(initial(), associable=(object(),)))  # type: ignore[arg-type]


def test_dimension_values_match_schema() -> None:
    assert [d.value for d in Dimension] == ["security", "connectivity", "power", "health"]


def test_rules_table() -> None:
    assert set(RULES) == {
        "R-001",
        "R-002",
        "R-003",
        "R-004",
        "R-005",
        "R-006",
        "R-007",
        "R-008",
        "R-009",
        "R-010",
        "R-020",
        "R-030",
        "R-040",
        "R-041",
        "R-042",
        "R-043",
    }
    for rule_id, rule in RULES.items():
        assert rule.rule_id == rule_id
        assert rule.version == 1
        assert rule.summary
    assert RULES["R-020"].dimension is Dimension.connectivity
    assert RULES["R-030"].dimension is Dimension.power
    assert RULES["R-040"].dimension is Dimension.health
    assert RULES["R-042"].dimension is Dimension.health
    assert RULES["R-043"].dimension is Dimension.health
    assert RULES["R-001"].dimension is Dimension.security


def test_security_transitions_cover_all_distinct_pairs() -> None:
    assert len(SECURITY_TRANSITIONS) == 20
    assert all(a is not b for a, b in SECURITY_TRANSITIONS)
    forbidden = {k for k, v in SECURITY_TRANSITIONS.items() if not v}
    s = SecurityState
    assert forbidden == {
        (s.NORMAL, s.RECOVERY),
        (s.SUSPICIOUS, s.RECOVERY),
        (s.ALERT, s.NORMAL),
        (s.ALERT, s.SUSPICIOUS),
        (s.INCIDENT, s.NORMAL),
        (s.INCIDENT, s.SUSPICIOUS),
        (s.INCIDENT, s.ALERT),
        (s.RECOVERY, s.SUSPICIOUS),
    }
    # Solo el operador baja desde ALERT o INCIDENT (ADR-0010 regla 5).
    assert SECURITY_TRANSITIONS[(s.ALERT, s.RECOVERY)] == {"R-007"}
    assert SECURITY_TRANSITIONS[(s.INCIDENT, s.RECOVERY)] == {"R-007"}
    assert SECURITY_TRANSITIONS[(s.RECOVERY, s.NORMAL)] == {"R-008", "R-009"}
    for rules in SECURITY_TRANSITIONS.values():
        assert rules <= set(RULES)


def test_evidence_types_exclude_signal_loss() -> None:
    assert not any(t.startswith("connectivity.") for t in EVIDENCE_TYPES)
    assert "camera.person_detected" not in EVIDENCE_TYPES
    assert INCIDENT_KIND_PRIORITY == ("tamper", "power_cut", "unauthorized_entry", "panic")


def test_default_config() -> None:
    assert RuleConfig() == DEFAULT_CONFIG
    assert DEFAULT_CONFIG.evidence_window_s == 600
    assert DEFAULT_CONFIG.identity_failed_threshold == 3
    assert DEFAULT_CONFIG.driver_session_s == 28800
    assert DEFAULT_CONFIG.recovery_timeout_s == 1800
    assert DEFAULT_CONFIG.door_stuck_after_s == 120
    assert DEFAULT_CONFIG.maintenance_max_s == 43200


@pytest.mark.parametrize("name", sorted(CONFIG_BOUNDS))
def test_config_bounds_are_hard(name: str) -> None:
    low, high = CONFIG_BOUNDS[name]
    RuleConfig(**{name: low})
    RuleConfig(**{name: high})
    with pytest.raises(ValueError, match="límite duro"):
        RuleConfig(**{name: low - 1})
    with pytest.raises(ValueError, match="límite duro"):
        RuleConfig(**{name: high + 1})
    with pytest.raises(TypeError):
        RuleConfig(**{name: True})
    with pytest.raises(TypeError):
        RuleConfig(**{name: float(low)})


def test_maintenance_never_longer_than_12h() -> None:
    assert CONFIG_BOUNDS["maintenance_max_s"][1] == 12 * 3600


def _reference_hash(state: object) -> str:
    def enc(v: object) -> str:
        return v.astimezone(UTC).isoformat() if isinstance(v, datetime) else str(v)

    text = json.dumps(asdict(state), default=enc, sort_keys=True, separators=(",", ":"))  # type: ignore[call-overload]
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.mark.parametrize(
    "text",
    ["", "plain", 'q"b\\', "\n\r\t\b\f", "\x00\x1f\x7f", "ñandú", "\u2028", "camión 🚚"],
)
def test_state_hash_matches_canonical_json(text: str) -> None:
    """El codificador propio del dominio da el mismo JSON que ``json.dumps`` canónico."""
    s = replace(
        initial(),
        lost_links=(text,),
        recovery_since=None,
        moving_since=T0,
        config_version=7,
    )
    assert state_hash(s) == _reference_hash(s)
    with_flags = replace(s, parked=True, lost_links=(text, "z"))
    assert state_hash(with_flags) == _reference_hash(with_flags)
