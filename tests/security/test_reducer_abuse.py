"""L6: abuso del reducer (ROADMAP Sprint 3, seguridad).

Intentos de forzar ``INCIDENT``/``ALERT`` sin evidencia, de cerrar un incidente sin
operador o con una acción repetida, de inyectar decisiones derivadas y de relajar los
límites duros de la configuración (ADR-0010 reglas 5 y 7)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from guardian_contracts import ContractViolation, validate_event
from guardian_domain.reducer import ActionRejected, InputEvent, reduce
from guardian_domain.rules import CONFIG_BOUNDS, RuleConfig
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
DRV = "drv-" + "1" * 32
OPR = "opr-" + "2" * 32
SESSION = "00000000-0000-4000-8000-000000000a01"


def _state() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _ev(n: int, kind: str, payload: Mapping[str, object], at: float = 0) -> InputEvent:
    return InputEvent(UUID(int=n), kind, n, T0 + timedelta(seconds=at), "edge", payload)


def _alert() -> tuple[GuardianState, UUID]:
    s = reduce(_state(), _ev(1, "door.opened", {"door": "cargo", "sensor_id": "d1"})).state
    return s, s.incidents[0].incident_id


def _act(n: int, incident: UUID, act: str, actor: str, channel: str) -> InputEvent:
    payload = {
        "incident_id": str(incident),
        "action": act,
        "actor_kind": actor,
        "actor_ref": OPR if actor == "operator" else DRV,
        "session_id": SESSION,
        "channel": channel,
    }
    return _ev(n, "incident.action", payload, at=n)


@pytest.mark.parametrize(
    "kind",
    ["security.state_changed", "incident.created", "incident.updated", "device.sensor_fault"],
)
def test_injected_derived_decisions_do_nothing(kind: str) -> None:
    s, _ = _alert()
    forged = {"to_state": "NORMAL", "status": "closed", "dimension": "security"}
    step = reduce(s, _ev(50, kind, forged, at=5))
    assert step.state is s
    assert step.decisions == ()


@pytest.mark.parametrize(
    ("actor", "channel"),
    [("driver", "local"), ("driver", "remote_signed"), ("operator", "local")],
)
def test_close_without_signed_operator_is_rejected(actor: str, channel: str) -> None:
    s, inc = _alert()
    auth = _ev(
        2, "identity.authenticated", {"driver_ref": DRV, "method": "nfc_pin", "session_id": SESSION}
    )
    s = reduce(s, auth).state
    step = reduce(s, _act(3, inc, "close", actor, channel))
    assert step.decisions == (
        ActionRejected(UUID(int=3), "not_authorized", "R-007", 1, (UUID(int=3),)),
    )
    assert step.state.security is SecurityState.ALERT


@pytest.mark.parametrize(
    ("actor", "channel"), [("driver", "local"), ("driver", "remote_signed"), ("operator", "local")]
)
def test_schema_also_rejects_the_unsigned_close(actor: str, channel: str) -> None:
    """Defensa en profundidad: el contrato tampoco deja pasar ese ``close``."""
    with pytest.raises(ContractViolation):
        validate_event(
            {
                "schema_version": "1.0",
                "event_id": "00000000-0000-4000-8000-000000000a02",
                "tenant_id": "sim-tenant",
                "device_id": "sim-device-01",
                "vehicle_id": "sim-vehicle-01",
                "boot_id": "00000000-0000-4000-8000-000000000a03",
                "sequence": 1,
                "occurred_at": "2026-01-01T00:00:00Z",
                "clock_uncertainty_ms": 0,
                "event_type": "incident.action",
                "source": "edge",
                "payload": {
                    "incident_id": "00000000-0000-4000-8000-000000000a04",
                    "action": "close",
                    "actor_kind": actor,
                    "actor_ref": OPR if actor == "operator" else DRV,
                    "session_id": SESSION,
                    "channel": channel,
                },
            }
        )


def test_replayed_close_does_not_finish_recovery() -> None:
    s, inc = _alert()
    close = _act(3, inc, "close", "operator", "remote_signed")
    s = reduce(s, close).state
    for _ in range(5):
        step = reduce(s, close)
        assert step.decisions == (
            ActionRejected(close.event_id, "duplicate_action", "R-008", 1, (close.event_id,)),
        )
        assert step.state.security is SecurityState.RECOVERY


@settings(max_examples=200, deadline=None)
@given(
    st.lists(
        st.sampled_from(
            [
                ("connectivity.cellular_lost", {"link": "cellular", "signal_dbm": None}),
                ("connectivity.gnss_lost", {"link": "gnss", "signal_dbm": None}),
                ("connectivity.restored", {"link": "gnss", "signal_dbm": None}),
                ("motion.changed", {"moving": False, "speed_kph": 0}),
                ("ignition.changed", {"ignition_on": False}),
                (
                    "camera.person_detected",
                    {
                        "camera_id": "c1",
                        "confidence": 1.0,
                        "bbox": [0, 0, 1, 1],
                        "model_id": "m@" + "0" * 12,
                    },
                ),
                ("config.applied", {"config_version": 2, "sha256": "0" * 64, "signed_by": "key-x"}),
            ]
        ),
        max_size=200,
    )
)
def test_no_alert_without_listed_evidence(events: list[tuple[str, dict[str, object]]]) -> None:
    """Sin evidencia de la lista cerrada, ninguna secuencia (manipulada o no) sube la
    seguridad, ni siquiera desatendido."""
    s = _state()
    for n, (kind, payload) in enumerate(events, start=10):
        s = reduce(s, _ev(n, kind, payload, at=n)).state
        assert s.security is SecurityState.NORMAL
        assert s.incidents == ()


@pytest.mark.parametrize("name", sorted(CONFIG_BOUNDS))
def test_configuration_cannot_relax_hard_limits(name: str) -> None:
    low, high = CONFIG_BOUNDS[name]
    for bad in (low - 1, high + 1, 0, -1, 10**9):
        if low <= bad <= high:
            continue
        with pytest.raises(ValueError, match="límite duro"):
            RuleConfig(**{name: bad})


def test_maintenance_window_cannot_exceed_12_hours() -> None:
    payload = {
        "window_id": "00000000-0000-4000-8000-000000000a05",
        "authorized_by": OPR,
        "expires_at": "2027-01-01T00:00:00Z",
        "reason": "repair",
    }
    s = reduce(_state(), _ev(2, "maintenance.window_opened", payload)).state
    after = reduce(s, _ev(3, "door.opened", {"door": "cargo", "sensor_id": "d1"}, at=12 * 3600))
    assert after.state.security is SecurityState.ALERT


def test_panic_cannot_be_disabled_by_any_configuration() -> None:
    panic = _ev(2, "panic.pressed", {"input_id": "p1", "mode": "silent"})
    for name, (low, high) in CONFIG_BOUNDS.items():
        for value in (low, high):
            cfg = RuleConfig(**{name: value})
            assert reduce(_state(), panic, cfg).state.security is SecurityState.INCIDENT
