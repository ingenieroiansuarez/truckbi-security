"""Especificación de `next_deadline(state, config=DEFAULT_CONFIG)`.

Fuente: SPRINT-03-PLAN §6.3: "el primer instante en que un vencimiento produciría una
decisión con el estado actual, o `None`". Considera R-006 (en `SUSPICIOUS`, el máximo de
`e.at + evidence_window_s` de las evidencias vigentes), R-040 (cada puerta abierta de un
sensor `OK` con el vehículo en marcha: `max(since, moving_since) + door_stuck_after_s`) y
R-009 (en `RECOVERY`: `recovery_since + recovery_timeout_s`). "Un `reduce` de un
`clock.tick` con `occurred_at >= next_deadline(state)` produce al menos una decisión."
§6.8: cada plazo, su ausencia y esa propiedad.

AMBIGÜEDAD S3B-03: `next_deadline` se importa de `guardian_domain.reducer` (el apartado
§6.3 es "Dominio" y no nombra el módulo).
AMBIGÜEDAD S3B-04: los bordes. La fórmula del plan (`e.at + evidence_window_s`) junto con
la propiedad exige que en ese instante exacto la evidencia ya no esté vigente; el
especificador del PR A (S3-07) había supuesto vigencia con `t - t0 <= ventana`, sin test que
fije el borde. Aquí se fija la fórmula del plan y que un tick 1 ms antes no decide nada.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from guardian_domain.clock import format_utc

pytestmark = pytest.mark.spec

PROPS = settings(
    max_examples=150,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
MS = timedelta(milliseconds=1)


def _nd(state: Any, config: Any = None) -> datetime | None:
    from guardian_domain.reducer import next_deadline

    if config is None:
        return next_deadline(state)
    return next_deadline(state, config)


def _tick(rk: SimpleNamespace, feed: Any, when: datetime) -> Any:
    seconds = (when - rk.epoch).total_seconds()
    return feed.ev("clock.tick", seconds, due_at=format_utc(when), source="edge")


def _final(rk: SimpleNamespace, events: list[Any], start: Any = None, config: Any = None) -> Any:
    return rk.run(events, start, config)[0]


# ---------------------------------------------------------------------------
# Sin plazo
# ---------------------------------------------------------------------------


def test_initial_state_has_no_deadline(rk: SimpleNamespace) -> None:
    assert _nd(rk.initial()) is None
    assert _nd(rk.initial(parked=True, driver=True, maintenance=True)) is None


def test_driver_session_and_maintenance_expiry_are_not_deadlines(rk: SimpleNamespace) -> None:
    """Vencer una sesión o una ventana no produce una decisión por sí solo."""
    feed = rk.feed()
    events = [
        feed.login(0),
        feed.ev(
            "maintenance.window_opened",
            0,
            window_id=str(rk.session_uuid(77)),
            expires_at="2026-01-01T01:00:00Z",
        ),
    ]
    assert _nd(_final(rk, events, rk.initial(parked=True))) is None


def test_alert_with_evidence_has_no_deadline(rk: SimpleNamespace) -> None:
    """En `ALERT` vencer la evidencia no cambia nada (R-006 es solo desde `SUSPICIOUS`)."""
    feed = rk.feed()
    events = [feed.ev("tamper.detected", 10), feed.ev("power.main_lost", 20)]
    state = _final(rk, events, rk.initial(driver=True))
    assert state.security == rk.S.ALERT
    assert _nd(state) is None


def test_incident_has_no_deadline(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    state = _final(rk, [feed.ev("panic.pressed", 10)])
    assert state.security == rk.S.INCIDENT
    assert _nd(state) is None


def test_identity_failed_below_threshold_is_not_a_deadline(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    state = _final(rk, [feed.ev("identity.failed", 10, attempt_count=1)])
    assert state.security == rk.S.NORMAL
    assert _nd(state) is None


def test_door_open_while_parked_has_no_deadline(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    state = _final(rk, [feed.ev("door.opened", 10)], rk.initial(parked=True, driver=True))
    assert _nd(state) is None


def test_door_closed_removes_the_deadline(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10),
        feed.ev("door.closed", 20),
    ]
    assert _nd(_final(rk, events)) is None


def test_stuck_door_is_no_longer_a_deadline(rk: SimpleNamespace) -> None:
    """R-040 cuenta solo puertas de un sensor `OK`; una pegada ya se declaró."""
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10, door="sleeper", sensor_id="door-sleeper-1"),
        feed.ev("motion.changed", 200, moving=True, speed_kph=55),
    ]
    state = _final(rk, events)
    assert dict(state.sensors)["door-sleeper-1"] == rk.state.SensorStatus.STUCK
    assert _nd(state) is None


def test_stopping_the_vehicle_removes_the_door_deadline(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10),
        feed.ev("motion.changed", 30, moving=False, speed_kph=0),
    ]
    assert _nd(_final(rk, events, rk.initial(driver=True))) is None


# ---------------------------------------------------------------------------
# R-006
# ---------------------------------------------------------------------------


def test_r006_deadline_is_evidence_plus_window(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    state = _final(rk, [feed.ev("tamper.detected", 100)])
    assert state.security == rk.S.SUSPICIOUS
    deadline = _nd(state)
    assert deadline == rk.at(100 + 600)
    assert deadline is not None
    assert deadline.tzinfo is not None
    assert deadline.utcoffset() == timedelta(0)


def test_r006_deadline_follows_the_config(rk: SimpleNamespace) -> None:
    config = rk.rules.RuleConfig(evidence_window_s=120)
    feed = rk.feed()
    state = _final(rk, [feed.ev("tamper.detected", 100)], None, config)
    assert _nd(state, config) == rk.at(100 + 120)
    assert _nd(state) == rk.at(100 + 600)


def test_r006_deadline_uses_the_rule_clock_of_an_old_event(rk: SimpleNamespace) -> None:
    """Un evento viejo se evalúa en el `t` vigente (ADR-0016): su evidencia empieza en `t`."""
    feed = rk.feed()
    state = _final(rk, [feed.ev("ignition.changed", 1000), feed.ev("tamper.detected", 10)])
    assert _nd(state) == rk.at(1000 + 600)


def test_r006_tick_at_the_deadline_goes_back_to_normal(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    tamper = feed.ev("tamper.detected", 100)
    state = _final(rk, [tamper])
    deadline = _nd(state)
    assert deadline is not None
    step = rk.reducer.reduce(state, _tick(rk, feed, deadline))
    assert step.state.security == rk.S.NORMAL
    assert [d.rule_id for d in step.decisions] == ["R-006"]
    early = rk.reducer.reduce(state, _tick(rk, rk.feed(1), deadline - MS))
    assert early.decisions == ()
    assert _nd(step.state) is None


# ---------------------------------------------------------------------------
# R-040
# ---------------------------------------------------------------------------


def test_r040_deadline_from_the_door_opening(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10),
    ]
    assert _nd(_final(rk, events)) == rk.at(10 + 120)


def test_r040_deadline_from_the_start_of_motion(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("door.opened", 10),
        feed.ev("motion.changed", 50, moving=True, speed_kph=50),
    ]
    assert _nd(_final(rk, events, rk.initial(parked=True, driver=True))) == rk.at(50 + 120)


def test_r040_deadline_is_the_earliest_door(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 40, sensor_id="door-b"),
        feed.ev("door.opened", 20, sensor_id="door-a"),  # viejo: entra en t=40
        feed.ev("door.opened", 60, sensor_id="door-c"),
    ]
    assert _nd(_final(rk, events)) == rk.at(40 + 120)


def test_r040_deadline_follows_the_config(rk: SimpleNamespace) -> None:
    config = rk.rules.RuleConfig(door_stuck_after_s=30)
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10),
    ]
    state = _final(rk, events, None, config)
    assert _nd(state, config) == rk.at(10 + 30)


def test_r040_tick_at_the_deadline_marks_the_sensor(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10, door="sleeper", sensor_id="door-sleeper-1"),
    ]
    state = _final(rk, events)
    deadline = _nd(state)
    assert deadline is not None
    step = rk.reducer.reduce(state, _tick(rk, feed, deadline))
    assert any(isinstance(d, rk.reducer.SensorFaultDetected) for d in step.decisions)
    early = rk.reducer.reduce(state, _tick(rk, rk.feed(1), deadline - MS))
    assert early.decisions == ()


# ---------------------------------------------------------------------------
# R-009
# ---------------------------------------------------------------------------


def _in_recovery(rk: SimpleNamespace, feed: Any, close_at: float = 50) -> Any:
    panic = feed.ev("panic.pressed", 0)
    _, steps = rk.run([panic])
    (incident,) = rk.opened(steps)
    return [panic, feed.close(close_at, incident.incident_id)]


def test_r009_deadline_is_recovery_plus_timeout(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    state = _final(rk, _in_recovery(rk, feed))
    assert state.security == rk.S.RECOVERY
    assert _nd(state) == rk.at(50 + 1800)


def test_r009_deadline_follows_the_config(rk: SimpleNamespace) -> None:
    config = rk.rules.RuleConfig(recovery_timeout_s=300)
    feed = rk.feed()
    state = _final(rk, _in_recovery(rk, feed), None, config)
    assert _nd(state, config) == rk.at(50 + 300)


def test_r009_new_evidence_restarts_the_deadline(rk: SimpleNamespace) -> None:
    """En `RECOVERY`, una evidencia sola reinicia el plazo (§4.4)."""
    feed = rk.feed()
    # A t=700 la evidencia del pánico (t=0) ya venció: el tamper es una evidencia sola.
    events = [*_in_recovery(rk, feed), feed.ev("tamper.detected", 700)]
    state = _final(rk, events, rk.initial(driver=True))
    assert state.security == rk.S.RECOVERY
    assert _nd(state) == rk.at(700 + 1800)


def test_r009_tick_at_the_deadline_closes(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    state = _final(rk, _in_recovery(rk, feed))
    deadline = _nd(state)
    assert deadline is not None
    step = rk.reducer.reduce(state, _tick(rk, feed, deadline))
    assert step.state.security == rk.S.NORMAL
    assert "R-009" in [d.rule_id for d in step.decisions]
    assert _nd(step.state) is None
    early = rk.reducer.reduce(state, _tick(rk, rk.feed(1), deadline - MS))
    assert early.decisions == ()


# ---------------------------------------------------------------------------
# Varios plazos: el primero
# ---------------------------------------------------------------------------


def test_the_earliest_of_several_deadlines(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("tamper.detected", 5),
        feed.ev("door.opened", 10),
    ]
    state = _final(rk, events)
    assert state.security == rk.S.SUSPICIOUS
    assert _nd(state) == rk.at(10 + 120)
    config = rk.rules.RuleConfig(evidence_window_s=60)
    state = _final(rk, events, None, config)
    assert _nd(state, config) == rk.at(5 + 60)


def test_next_deadline_is_pure(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    state = _final(rk, [feed.ev("tamper.detected", 100)])
    before = rk.state.state_hash(state)
    assert _nd(state) == _nd(state)
    assert rk.state.state_hash(state) == before


# ---------------------------------------------------------------------------
# Propiedad: un tick en el plazo decide; antes, no; sin plazo, nunca
# ---------------------------------------------------------------------------

KINDS = (
    "door.opened",
    "door.closed",
    "tamper.detected",
    "power.main_lost",
    "power.main_restored",
    "motion.changed",
    "identity.authenticated",
    "identity.failed",
    "panic.pressed",
    "close",
    "ignition.changed",
    "connectivity.gnss_lost",
    "clock.tick",
)
DELTAS = [0, 1, 5, 30, 119, 121, 400, 601, 1801, -40]


@st.composite
def _histories(draw: Any) -> list[tuple[str, int, int]]:
    return draw(
        st.lists(
            st.tuples(
                st.sampled_from(KINDS),
                st.sampled_from(DELTAS),
                st.integers(min_value=0, max_value=2),
            ),
            max_size=14,
        )
    )


def _build(rk: SimpleNamespace, history: list[tuple[str, int, int]], start: Any) -> Any:
    """Reduce la historia y devuelve `(estado, t de reglas conocido, feed)`."""
    feed = rk.feed()
    state = start
    clock = 0.0
    rule_clock = rk.epoch
    for kind, delta, pick in history:
        clock = max(0.0, clock + delta)
        when = rk.epoch + timedelta(seconds=clock)
        if kind in ("door.opened", "door.closed"):
            event = feed.ev(kind, clock, sensor_id=("door-a", "door-b", "door-c")[pick])
        elif kind == "tamper.detected":
            event = feed.ev(kind, clock, sensor_id=("tamper-a", "tamper-b", "tamper-c")[pick])
        elif kind == "motion.changed":
            moving = pick != 0
            event = feed.ev(kind, clock, moving=moving, speed_kph=40 if moving else 0)
        elif kind == "identity.authenticated":
            event = feed.login(clock, 1 + pick)
        elif kind == "identity.failed":
            event = feed.ev(kind, clock, attempt_count=1 + pick)
        elif kind == "close":
            if not state.incidents:
                continue
            target = state.incidents[pick % len(state.incidents)]
            event = feed.close(clock, target.incident_id)
        elif kind == "connectivity.gnss_lost":
            event = feed.ev(kind, clock, link="gnss", signal_dbm=None)
        elif kind == "clock.tick":
            event = _tick(rk, feed, when)
        else:
            event = feed.ev(kind, clock)
        if not kind.startswith("connectivity."):
            rule_clock = max(rule_clock, when)
        state = rk.reducer.reduce(state, event).state
    return state, rule_clock, feed


@PROPS
@given(history=_histories(), parked=st.booleans())
def test_property_tick_at_next_deadline_decides(
    rk: SimpleNamespace, history: list[tuple[str, int, int]], parked: bool
) -> None:
    state, rule_clock, feed = _build(rk, history, rk.initial(parked=parked))
    deadline = _nd(state)
    if deadline is None:
        far = rule_clock + timedelta(days=10)
        assert rk.reducer.reduce(state, _tick(rk, feed, far)).decisions == ()
        return
    assert deadline.tzinfo is not None
    at = max(deadline, rule_clock)
    assert rk.reducer.reduce(state, _tick(rk, feed, at)).decisions != ()
    if deadline - MS > rule_clock:
        assert rk.reducer.reduce(state, _tick(rk, feed, deadline - MS)).decisions == ()


@PROPS
@given(history=_histories())
def test_property_ticking_every_deadline_ends_without_deadline(
    rk: SimpleNamespace, history: list[tuple[str, int, int]]
) -> None:
    """Dar un tick en cada plazo termina: cada tick decide y la cadena es finita."""
    state, rule_clock, feed = _build(rk, history, rk.initial())
    for _ in range(64):
        deadline = _nd(state)
        if deadline is None:
            break
        step = rk.reducer.reduce(state, _tick(rk, feed, max(deadline, rule_clock)))
        assert step.decisions != ()
        rule_clock = max(rule_clock, deadline)
        state = step.state
    assert _nd(state) is None


def test_deadline_type(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    deadline = _nd(_final(rk, [feed.ev("tamper.detected", 1)]))
    assert isinstance(deadline, datetime)
    assert deadline.astimezone(UTC) == rk.at(601)
