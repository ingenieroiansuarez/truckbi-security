"""Propiedades del reducer con hypothesis: INV-02, INV-03, INV-04, INV-06 y coacción.

Fuente: SPRINT-03-PLAN §1 punto 6 y §5 (propiedades pedidas), §4.2
(`SECURITY_TRANSITIONS`: el reducer nunca produce una transición prohibida), §4.3 (causas no
vacías, de eventos ya reducidos, nunca derivados; un `closed` lleva `action_event_id`), §4.4
y METODOLOGIA §9 (INV-02, INV-03, INV-04, INV-06), ADR-0010 regla 5 (coacción).

Las secuencias se generan evento a evento con `st.data()`: así las `incident.action`
apuntan a incidentes que existen (o a uno desconocido) y siempre respetan el schema (un
conductor nunca emite `close`; `close` siempre es de operador por `remote_signed`), porque
el reducer recibe eventos ya validados.

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

# isort: split
from guardian_domain.reducer import (
    IncidentOpened,
    IncidentUpdated,
    StateChanged,
    fold,
    reduce,
)
from guardian_domain.rules import EVIDENCE_TYPES, RULES, SECURITY_TRANSITIONS
from guardian_domain.state import (
    ConnectivityState,
    Dimension,
    HealthState,
    IncidentStatus,
    PowerState,
    SecurityState,
    state_hash,
)

pytestmark = pytest.mark.spec

PROPS = settings(
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
DELTAS = [0, 0, 1, 5, 30, 130, 400, 700, 2000, 30_000, -50]
UNKNOWN_INCIDENT = UUID("00000000-0000-4000-8000-00000000dead")
OPEN_STATES = (IncidentStatus.open, IncidentStatus.acknowledged)
DERIVED = (
    "security.state_changed",
    "incident.created",
    "incident.updated",
    "device.sensor_fault",
    "evidence.ready",
    "device.heartbeat",
)
INPUT_KINDS = (
    "door.opened",
    "door.closed",
    "identity.authenticated",
    "identity.failed",
    "panic.pressed",
    "tamper.detected",
    "power.main_lost",
    "power.main_restored",
    "power.low_battery",
    "connectivity.cellular_lost",
    "connectivity.gnss_lost",
    "connectivity.restored",
    "motion.changed",
    "ignition.changed",
    "camera.person_detected",
    "incident.action",
    "incident.action",
    "maintenance.window_opened",
    "maintenance.window_closed",
    "config.applied",
)


def _utc(rk: SimpleNamespace, seconds: float) -> str:
    stamp: str = (rk.epoch + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return stamp


class Gen:
    """Generador de secuencias que reduce mientras genera (para conocer los incidentes)."""

    def __init__(
        self,
        rk: SimpleNamespace,
        data: Any,
        start: Any,
        base: int = 0,
        params: dict[str, Any] | None = None,
    ) -> None:
        self.rk = rk
        self.start = start
        self.params = params
        self.data = data
        self.feed = rk.feed(base)
        self.state = start
        self.clock = 0.0
        self.events: list[Any] = []
        self.steps: list[Any] = []
        self.known: dict[UUID, Any] = {}

    def initial_copy(self) -> Any:
        """Un estado inicial nuevo, construido otra vez con los mismos parámetros."""
        if self.params is None:
            return self.start
        return self.rk.initial(**self.params)

    def draw(self, strategy: Any) -> Any:
        return self.data.draw(strategy)

    def next_time(self) -> float:
        self.clock = max(0.0, self.clock + self.draw(st.sampled_from(DELTAS)))
        return self.clock

    def push(self, event: Any) -> Any:
        step = reduce(self.state, event)
        self.events.append(event)
        self.steps.append(step)
        self.state = step.state
        for decision in step.decisions:
            if isinstance(decision, IncidentOpened | IncidentUpdated):
                self.known[decision.incident.incident_id] = decision.incident
        return step

    def any_event(self, kinds: tuple[str, ...] = INPUT_KINDS + DERIVED) -> Any:
        kind = self.draw(st.sampled_from(kinds))
        return self.make(kind, self.next_time())

    def make(self, kind: str, t: float) -> Any:  # noqa: PLR0911 - un caso por tipo
        draw, ev = self.draw, self.feed.ev
        if kind in ("door.opened", "door.closed"):
            return ev(kind, t, sensor_id=draw(st.sampled_from(["door-a", "door-b"])))
        if kind == "identity.authenticated":
            return self.feed.login(t, draw(st.sampled_from([1, 2])))
        if kind == "identity.failed":
            if draw(st.booleans()):
                count = draw(st.integers(1, 5))
                stamp = _utc(self.rk, t)
                aggregate = {
                    "count": count,
                    "first_occurred_at": stamp,
                    "last_occurred_at": stamp,
                    "window_started_at": stamp,
                    "window_s": 600,
                }
                return ev(kind, t, aggregate=aggregate)
            return ev(kind, t, attempt_count=draw(st.integers(1, 9)))
        if kind == "panic.pressed":
            return ev(kind, t, input_id=draw(st.sampled_from(["panic-a", "panic-b"])))
        if kind == "tamper.detected":
            return self._tamper(t)
        if kind.startswith("connectivity."):
            return self._connectivity(kind, t)
        if kind == "motion.changed":
            moving = draw(st.booleans())
            return ev(kind, t, moving=moving, speed_kph=40 if moving else 0)
        if kind == "camera.person_detected":
            return ev(kind, t, confidence=draw(st.floats(0, 1)))
        if kind == "incident.action":
            return self.action(t)
        if kind.startswith("maintenance."):
            return self._maintenance(kind, t)
        if kind == "config.applied":
            return ev(kind, t, config_version=draw(st.integers(1, 50)))
        return ev(kind, t)

    def _tamper(self, t: float) -> Any:
        if self.draw(st.booleans()):
            return self.feed.ev(
                "tamper.detected", t, source="camera", sensor_id="cam-1", kind="camera_occluded"
            )
        sensor = self.draw(st.sampled_from(["tamper-a", "tamper-b"]))
        return self.feed.ev("tamper.detected", t, sensor_id=sensor)

    def _connectivity(self, kind: str, t: float) -> Any:
        if kind == "connectivity.cellular_lost":
            return self.feed.ev(kind, t, link="cellular", signal_dbm=None)
        if kind == "connectivity.gnss_lost":
            return self.feed.ev(kind, t, link="gnss", signal_dbm=None)
        link = self.draw(st.sampled_from(["cellular", "gnss"]))
        return self.feed.ev(kind, t, link=link, signal_dbm=-90)

    def _maintenance(self, kind: str, t: float) -> Any:
        window = str(self.rk.session_uuid(700 + self.draw(st.integers(0, 1))))
        if kind == "maintenance.window_opened":
            expires = t + self.draw(st.sampled_from([60, 3600, 200_000]))
            return self.feed.ev(kind, t, window_id=window, expires_at=_utc(self.rk, expires))
        return self.feed.ev(kind, t, window_id=window)

    def target(self) -> UUID:
        choices = [*sorted(self.known, key=str), UNKNOWN_INCIDENT]
        chosen: UUID = self.draw(st.sampled_from(choices))
        return chosen

    def action(self, t: float, *, driver_only: bool = False) -> Any:
        incident_id = self.target()
        if driver_only or self.draw(st.booleans()):
            action = self.draw(st.sampled_from(["acknowledge", "request_recovery"]))
            session = self.draw(st.sampled_from([1, 2, 3]))
            channel = self.draw(st.sampled_from(["local", "remote_signed"]))
            return self.feed.driver(t, incident_id, action, session=session, channel=channel)
        action = self.draw(st.sampled_from(["acknowledge", "request_recovery", "close", "close"]))
        channel = (
            "remote_signed"
            if action == "close"
            else self.draw(st.sampled_from(["local", "remote_signed"]))
        )
        return self.feed.operator(t, incident_id, action, channel=channel)

    def sequence(self, size: int) -> None:
        for _ in range(size):
            self.push(self.any_event())


def _params(data: Any) -> dict[str, Any]:
    links = [ConnectivityState.ONLINE, ConnectivityState.OFFLINE]
    return {
        "connectivity": data.draw(st.sampled_from(links)),
        "power": data.draw(st.sampled_from(list(PowerState))),
        "parked": data.draw(st.booleans()),
        "maintenance": data.draw(st.booleans()),
        "driver": data.draw(st.booleans()),
    }


def _fresh(rk: SimpleNamespace, data: Any, base: int = 0) -> Gen:
    params = _params(data)
    return Gen(rk, data, rk.initial(**params), base, params)


def _reachable(rk: SimpleNamespace, data: Any, *, base: int = 0, max_size: int = 25) -> Gen:
    gen = _fresh(rk, data, base)
    gen.sequence(data.draw(st.integers(0, max_size)))
    return gen


def _view(state: Any) -> tuple[Any, ...]:
    """Lo observable del estado salvo la conectividad."""
    return (state.security, state.power, state.health, state.incidents, state.sensors)


# ---------------------------------------------------------------------------
# INV-04: misma secuencia, mismo estado y mismo hash
# ---------------------------------------------------------------------------


@settings(PROPS, max_examples=200)
@given(data=st.data())
def test_inv04_same_sequence_same_state_and_hash(rk: SimpleNamespace, data: Any) -> None:
    """Estados iniciales construidos de nuevo (no el mismo objeto) y dos `fold`."""
    gen = _reachable(rk, data, max_size=40)
    final_a, steps_a = fold(gen.initial_copy(), tuple(gen.events))
    final_b, steps_b = fold(gen.initial_copy(), tuple(gen.events))
    assert final_a == final_b == gen.state
    assert state_hash(final_a) == state_hash(final_b) == state_hash(gen.state)
    assert steps_a == steps_b == tuple(gen.steps)


# ---------------------------------------------------------------------------
# INV-03: trazabilidad de cada decisión
# ---------------------------------------------------------------------------


@PROPS
@given(data=st.data())
def test_inv03_every_decision_traces_to_reduced_input_events(
    rk: SimpleNamespace, data: Any
) -> None:
    gen = _reachable(rk, data, max_size=40)
    by_id = {e.event_id: e for e in gen.events}
    seen: set[UUID] = set()
    security = gen.initial_copy().security
    for event, step in zip(gen.events, gen.steps, strict=True):
        seen.add(event.event_id)
        if event.event_type in DERIVED:
            assert step.decisions == ()
        for decision in step.decisions:
            _assert_trace(decision, seen, by_id)
            if isinstance(decision, StateChanged) and decision.dimension == Dimension.security:
                assert decision.from_state == security
                assert decision.from_state != decision.to_state
                pair = (decision.from_state, decision.to_state)
                assert decision.rule_id in SECURITY_TRANSITIONS[pair], pair
                security = decision.to_state
        assert step.state.security == security
        assert step.state.health != HealthState.FAULT
    for incident in gen.known.values():
        _assert_incident(incident, by_id)


def _assert_trace(decision: Any, seen: set[UUID], by_id: dict[UUID, Any]) -> None:
    causes = decision.cause_event_ids
    assert isinstance(causes, tuple)
    assert causes
    assert len(set(causes)) == len(causes)
    assert set(causes) <= seen, "causa que todavía no se redujo"
    assert all(by_id[c].event_type not in DERIVED for c in causes)
    assert decision.rule_id in RULES
    assert decision.rule_version == RULES[decision.rule_id].version
    if isinstance(decision, StateChanged):
        assert decision.from_state != decision.to_state
    if isinstance(decision, IncidentOpened):
        assert causes == decision.incident.source_event_ids
        assert decision.incident.status == IncidentStatus.open
    if isinstance(decision, IncidentUpdated) and decision.incident.status == IncidentStatus.closed:
        assert decision.action_event_id is not None
        _assert_operator_close(by_id[decision.action_event_id], decision.incident.incident_id)


def _assert_operator_close(action: Any, incident_id: UUID) -> None:
    payload = action.payload
    assert action.event_type == "incident.action"
    assert payload["action"] == "close"
    assert payload["actor_kind"] == "operator"
    assert payload["channel"] == "remote_signed"
    assert str(payload["incident_id"]) == str(incident_id)


def _assert_incident(incident: Any, by_id: dict[UUID, Any]) -> None:
    sources = incident.source_event_ids
    assert 1 <= len(sources) <= 256
    assert len(set(sources)) == len(sources)
    assert all(by_id[s].event_type in EVIDENCE_TYPES for s in sources)
    assert incident.kind in ("panic", "unauthorized_entry", "tamper", "power_cut")
    assert incident.security_state in (SecurityState.ALERT, SecurityState.INCIDENT)
    if incident.status in (IncidentStatus.recovery, IncidentStatus.closed):
        assert incident.close_action_id is not None
        _assert_operator_close(by_id[incident.close_action_id], incident.incident_id)
    else:
        assert incident.close_action_id is None


# ---------------------------------------------------------------------------
# INV-02: la conectividad nunca cambia la seguridad ni la evidencia
# ---------------------------------------------------------------------------


CONNECTIVITY = ("connectivity.cellular_lost", "connectivity.gnss_lost", "connectivity.restored")


@PROPS
@given(data=st.data())
def test_inv02_connectivity_alone_from_any_context_never_alerts(
    rk: SimpleNamespace, data: Any
) -> None:
    gen = _fresh(rk, data)
    for _ in range(data.draw(st.integers(1, 40))):
        gen.push(gen.any_event(CONNECTIVITY))
    trail = [gen.initial_copy().security, *(s.state.security for s in gen.steps)]
    assert set(trail) == {SecurityState.NORMAL}
    assert gen.state.incidents == ()
    assert all(
        d.dimension == Dimension.connectivity for d in rk.of(rk.decisions(gen.steps), StateChanged)
    )


@PROPS
@given(data=st.data())
def test_inv02_connectivity_without_time_does_not_touch_security_or_evidence(
    rk: SimpleNamespace, data: Any
) -> None:
    """Desde un estado alcanzable, conectividad sin avanzar el tiempo (`occurred_at` viejo):
    no cambia nada salvo la conectividad, y una evidencia posterior da el mismo resultado
    con y sin esos eventos (la evidencia vigente no cambió)."""
    prefix = _reachable(rk, data)
    with_conn = Gen(rk, data, prefix.state, base=1)
    for _ in range(data.draw(st.integers(1, 15))):
        kind = data.draw(st.sampled_from(CONNECTIVITY))
        step = with_conn.push(with_conn.make(kind, 0))
        assert _view(step.state) == _view(prefix.state)
        assert all(
            isinstance(d, StateChanged) and d.dimension == Dimension.connectivity
            for d in step.decisions
        )
    probe_kind = data.draw(st.sampled_from(sorted(EVIDENCE_TYPES)))
    probe_t = prefix.clock + data.draw(st.sampled_from([0, 10, 590, 610, 2000]))
    probe = Gen(rk, data, prefix.state, base=2).make(probe_kind, probe_t)
    assert _view(reduce(with_conn.state, probe).state) == _view(reduce(prefix.state, probe).state)


@PROPS
@given(data=st.data())
def test_inv02_connectivity_with_time_never_raises_security(rk: SimpleNamespace, data: Any) -> None:
    """Con el tiempo avanzando solo puede vencer algo (R-006, R-009 hacia NORMAL)."""
    prefix = _reachable(rk, data)
    gen = Gen(rk, data, prefix.state, base=1)
    gen.clock = prefix.clock
    previous = prefix.state.security
    for _ in range(data.draw(st.integers(1, 15))):
        step = gen.push(gen.any_event(CONNECTIVITY))
        assert rk.of(step.decisions, IncidentOpened) == []
        for d in rk.of(step.decisions, StateChanged):
            if d.dimension == Dimension.security:
                assert d.to_state == SecurityState.NORMAL
                assert d.rule_id in ("R-006", "R-009")
        for d in rk.of(step.decisions, IncidentUpdated):
            assert d.incident.status == IncidentStatus.closed
            assert d.rule_id == "R-009"
        assert step.state.security in (previous, SecurityState.NORMAL)
        previous = step.state.security


# ---------------------------------------------------------------------------
# INV-06: una detección de persona nunca cambia una dimensión
# ---------------------------------------------------------------------------


@PROPS
@given(data=st.data(), confidence=st.floats(0, 1))
def test_inv06_person_detected_never_changes_a_dimension(
    rk: SimpleNamespace, data: Any, confidence: float
) -> None:
    prefix = _reachable(rk, data)
    feed = rk.feed(3)
    same_time = reduce(prefix.state, feed.ev("camera.person_detected", 0, confidence=confidence))
    assert same_time.decisions == ()
    assert _dims(same_time.state) == _dims(prefix.state)
    assert same_time.state.incidents == prefix.state.incidents
    later = prefix.clock + data.draw(st.sampled_from([1, 700, 2000, 30_000]))
    person = reduce(prefix.state, feed.ev("camera.person_detected", later, confidence=confidence))
    neutral = reduce(prefix.state, feed.ev("ignition.changed", later))
    assert _dims(person.state) == _dims(neutral.state)
    assert [i.status for i in person.state.incidents] == [i.status for i in neutral.state.incidents]


def _dims(state: Any) -> tuple[Any, ...]:
    return (state.security, state.connectivity, state.power, state.health)


# ---------------------------------------------------------------------------
# Coacción: ninguna secuencia de acciones de conductor saca un incidente de abierto
# ---------------------------------------------------------------------------


@PROPS
@given(data=st.data())
def test_driver_actions_never_take_an_incident_out_of_open(rk: SimpleNamespace, data: Any) -> None:
    gen = _reachable(rk, data)
    gen.push(gen.feed.ev("panic.pressed", gen.next_time(), input_id="panic-coerced"))
    watched = {i: inc for i, inc in gen.known.items() if inc.status in OPEN_STATES}
    assert watched
    for _ in range(data.draw(st.integers(1, 30))):
        if data.draw(st.integers(0, 4)) == 0:
            gen.push(gen.feed.login(gen.next_time(), data.draw(st.sampled_from([1, 2, 3]))))
        else:
            gen.push(gen.action(gen.next_time(), driver_only=True))
        for incident_id in watched:
            assert gen.known[incident_id].status in OPEN_STATES
            current = rk.in_state(gen.state, incident_id)
            assert current is not None
            assert current.status in OPEN_STATES
        assert gen.state.security in (SecurityState.ALERT, SecurityState.INCIDENT)
