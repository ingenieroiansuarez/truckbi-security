"""G13: INV-02 (edge), INV-03, INV-04 (estado) e INV-06 con propiedades sobre el reducer
(Sprint 3, autor). El especificador tiene sus propias propiedades en ``tests/spec``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from hypothesis import given, settings
from hypothesis import strategies as st

from guardian_domain.reducer import (
    IncidentOpened,
    IncidentUpdated,
    InputEvent,
    SensorFaultDetected,
    StateChanged,
    fold,
    reduce,
)
from guardian_domain.rules import SECURITY_TRANSITIONS
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    IncidentStatus,
    PowerState,
    SecurityState,
    state_hash,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
DRV = "drv-" + "d" * 32
OPR = "opr-" + "e" * 32
SESSION = "00000000-0000-4000-8000-0000000000f1"

_SIMPLE: list[tuple[str, dict[str, object]]] = [
    ("door.opened", {"door": "cargo", "sensor_id": "door-1"}),
    ("door.opened", {"door": "driver", "sensor_id": "door-2"}),
    ("door.closed", {"door": "cargo", "sensor_id": "door-1"}),
    ("tamper.detected", {"sensor_id": "enc-1", "kind": "enclosure_open"}),
    ("tamper.detected", {"sensor_id": "cam-1", "kind": "camera_occluded"}),
    ("power.main_lost", {"main_voltage_mv": 0, "backup_soc_pct": 90}),
    ("power.main_restored", {"main_voltage_mv": 12000, "backup_soc_pct": 90}),
    ("power.low_battery", {"main_voltage_mv": 0, "backup_soc_pct": 5}),
    ("identity.failed", {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1}),
    ("identity.authenticated", {"driver_ref": DRV, "method": "nfc_pin", "session_id": SESSION}),
    ("panic.pressed", {"input_id": "panic-1", "mode": "silent"}),
    ("motion.changed", {"moving": True, "speed_kph": 50}),
    ("motion.changed", {"moving": False, "speed_kph": 0}),
    ("ignition.changed", {"ignition_on": False}),
]
_LINKS: list[tuple[str, dict[str, object]]] = [
    ("connectivity.cellular_lost", {"link": "cellular", "signal_dbm": None}),
    ("connectivity.gnss_lost", {"link": "gnss", "signal_dbm": None}),
    ("connectivity.restored", {"link": "cellular", "signal_dbm": -80}),
    ("connectivity.restored", {"link": "gnss", "signal_dbm": -120}),
]
_CAMERA = (
    "camera.person_detected",
    {
        "camera_id": "cam-1",
        "confidence": 0.99,
        "bbox": [0.1, 0.1, 0.5, 0.9],
        "model_id": "p@" + "1" * 12,
    },
)
# Acciones sobre "el incidente k-ésimo existente" (se resuelve al reducir).
_ACTIONS = [
    ("close", "operator", "remote_signed"),
    ("acknowledge", "operator", "remote_signed"),
    ("acknowledge", "driver", "local"),
    ("request_recovery", "driver", "local"),
]

step_kind = st.one_of(
    st.tuples(st.just("simple"), st.integers(0, len(_SIMPLE) - 1)),
    st.tuples(st.just("link"), st.integers(0, len(_LINKS) - 1)),
    st.tuples(st.just("camera"), st.just(0)),
    st.tuples(st.just("action"), st.integers(0, len(_ACTIONS) - 1), st.integers(0, 3)),
)
script = st.lists(st.tuples(step_kind, st.integers(0, 2000)), max_size=40)
contexts = st.builds(Context, st.booleans(), st.booleans(), st.booleans())


def _initial(ctx: Context) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=ctx,
        at=T0,
    )


def _event(n: int, at: float, kind: tuple[object, ...], state: GuardianState) -> InputEvent:
    tag = kind[0]
    if tag == "simple":
        event_type, payload = _SIMPLE[int(str(kind[1]))]
    elif tag == "link":
        event_type, payload = _LINKS[int(str(kind[1]))]
    elif tag == "camera":
        event_type, payload = _CAMERA
    else:
        act, actor, channel = _ACTIONS[int(str(kind[1]))]
        incidents = state.incidents
        target = (
            incidents[int(str(kind[2])) % len(incidents)].incident_id if incidents else UUID(int=7)
        )
        event_type = "incident.action"
        payload = {
            "incident_id": str(target),
            "action": act,
            "actor_kind": actor,
            "actor_ref": OPR if actor == "operator" else DRV,
            "session_id": SESSION,
            "channel": channel,
        }
    return InputEvent(
        UUID(int=n + 1), event_type, n, T0 + timedelta(seconds=at), "simulation", payload
    )


def _play(
    ctx: Context, steps: list[tuple[tuple[object, ...], int]]
) -> tuple[GuardianState, list[InputEvent], list[object]]:
    state = _initial(ctx)
    events: list[InputEvent] = []
    decisions: list[object] = []
    at = 0
    for n, (kind, delta) in enumerate(steps):
        at += delta
        event = _event(n, at, kind, state)
        step = reduce(state, event)
        events.append(event)
        decisions.extend(step.decisions)
        state = step.state
    return state, events, decisions


@settings(max_examples=200, deadline=None)
@given(
    contexts,
    script,
    st.lists(st.tuples(st.integers(0, len(_LINKS) - 1), st.integers(0, 3000)), max_size=20),
)
def test_inv02_signal_loss_never_changes_security_or_evidence(
    ctx: Context, prefix: list[tuple[tuple[object, ...], int]], links: list[tuple[int, int]]
) -> None:
    state, events, _ = _play(ctx, prefix)
    base = len(events)
    at = int((state.clock - T0).total_seconds())
    for i, (k, delta) in enumerate(links):
        # Sin tiempo nuevo: los vencimientos no se mezclan con la señal (los cubre R-006/R-009).
        event = InputEvent(
            UUID(int=10_000 + base + i),
            _LINKS[k][0],
            base + i,
            T0 + timedelta(seconds=at),
            "simulation",
            _LINKS[k][1],
        )
        step = reduce(state, event)
        assert step.state.security is state.security
        assert step.state.evidence == state.evidence
        assert step.state.incidents == state.incidents
        assert all(not isinstance(d, IncidentOpened | IncidentUpdated) for d in step.decisions)
        state = step.state
        del delta


@settings(max_examples=200, deadline=None)
@given(
    contexts,
    st.lists(st.tuples(st.integers(0, len(_LINKS) - 1), st.integers(0, 5000)), max_size=60),
)
def test_inv02_only_signal_events_never_alert(ctx: Context, links: list[tuple[int, int]]) -> None:
    steps = [(("link", k), d) for k, d in links]
    _, _, decisions = _play(ctx, steps)  # type: ignore[arg-type]
    for d in decisions:
        if isinstance(d, StateChanged) and d.dimension == "security":
            raise AssertionError(d)
        assert not isinstance(d, IncidentOpened | IncidentUpdated)


@settings(max_examples=200, deadline=None)
@given(contexts, script)
def test_inv03_every_decision_traces_to_reduced_input_events(
    ctx: Context, steps: list[tuple[tuple[object, ...], int]]
) -> None:
    state = _initial(ctx)
    seen: dict[UUID, InputEvent] = {}
    at = 0
    for n, (kind, delta) in enumerate(steps):
        at += delta
        event = _event(n, at, kind, state)
        seen[event.event_id] = event
        step = reduce(state, event)
        for d in step.decisions:
            if isinstance(d, StateChanged | IncidentOpened | IncidentUpdated | SensorFaultDetected):
                assert d.cause_event_ids
                assert set(d.cause_event_ids) <= set(seen)
                assert len(d.cause_event_ids) <= 256
            if isinstance(d, StateChanged) and d.dimension == "security":
                assert (
                    d.rule_id
                    in SECURITY_TRANSITIONS[
                        (SecurityState(d.from_state), SecurityState(d.to_state))
                    ]
                )
            if isinstance(d, IncidentOpened):
                assert d.incident.source_event_ids
                assert set(d.incident.source_event_ids) <= set(seen)
            if isinstance(d, IncidentUpdated) and d.incident.status is IncidentStatus.CLOSED:
                assert d.action_event_id is not None
                close = seen[d.action_event_id]
                assert close.event_type == "incident.action"
                assert close.payload["action"] == "close"
                assert close.payload["actor_kind"] == "operator"
                assert close.payload["channel"] == "remote_signed"
        state = step.state


@settings(max_examples=200, deadline=None)
@given(contexts, script)
def test_inv04_same_sequence_same_state(
    ctx: Context, steps: list[tuple[tuple[object, ...], int]]
) -> None:
    a, events, _ = _play(ctx, steps)
    b, _ = fold(_initial(ctx), events)
    assert a == b
    assert state_hash(a) == state_hash(b)


@settings(max_examples=200, deadline=None)
@given(contexts, script, st.integers(0, 50))
def test_inv06_person_detection_never_changes_a_dimension(
    ctx: Context, steps: list[tuple[tuple[object, ...], int]], n: int
) -> None:
    state, _, _ = _play(ctx, steps)
    event = InputEvent(UUID(int=99_999 + n), _CAMERA[0], 9999, state.clock, "camera", _CAMERA[1])
    step = reduce(state, event)
    assert step.decisions == ()
    for dim in ("security", "connectivity", "power", "health"):
        assert step.state.__getattribute__(dim) == state.__getattribute__(dim)


@settings(max_examples=200, deadline=None)
@given(contexts, script)
def test_driver_actions_never_close_an_incident(
    ctx: Context, steps: list[tuple[tuple[object, ...], int]]
) -> None:
    """Coacción (ADR-0010 regla 5): sin acciones de operador, ningún incidente sale de
    ``open``/``acknowledged`` y la seguridad nunca baja de ALERT/INCIDENT."""
    only_driver = [s for s in steps if not (s[0][0] == "action" and int(str(s[0][1])) < 2)]
    state = _initial(ctx)
    at = 0
    for n, (kind, delta) in enumerate(only_driver):
        at += delta
        step = reduce(state, _event(n, at, kind, state))
        for inc in step.state.incidents:
            assert inc.status in (IncidentStatus.OPEN, IncidentStatus.ACKNOWLEDGED)
        if state.security in (SecurityState.ALERT, SecurityState.INCIDENT):
            assert step.state.security in (SecurityState.ALERT, SecurityState.INCIDENT)
        state = step.state
