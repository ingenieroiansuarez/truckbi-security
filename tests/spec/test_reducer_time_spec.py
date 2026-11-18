"""Especificación del tiempo del reducer, de los derivados ignorados y de `fold`.

Fuente: SPRINT-03-PLAN §2 (el tiempo de las reglas es `occurred_at`; `t = max(t_anterior,
occurred_at)`; los plazos se evalúan al llegar el siguiente evento), §4.3 (pasos de
`reduce`: tiempo, vencimientos con la causa `[event.event_id]`, el evento; un tipo
derivado no cambia nada ni produce decisiones; `reduce` es puro; `fold`), §4.4
(`camera.person_detected` queda como evidencia asociable, sin decisiones;
`config.applied` guarda `config_version`) e INV-06.

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

# isort: split
from guardian_domain.reducer import Step, fold, reduce
from guardian_domain.rules import DEFAULT_CONFIG
from guardian_domain.state import SecurityState, state_hash

pytestmark = pytest.mark.spec

N, SU, AL = SecurityState.NORMAL, SecurityState.SUSPICIOUS, SecurityState.ALERT

DERIVED: dict[str, dict[str, Any]] = {
    "security.state_changed": {},
    "incident.created": {},
    "incident.updated": {},
    "device.sensor_fault": {},
    "evidence.ready": {},
    "device.heartbeat": {},
}


def test_reducer_default_config_is_the_rules_default() -> None:
    """`reduce(..., config=DEFAULT_CONFIG)`: el defecto es el de `guardian_domain.rules`.

    AMBIGÜEDAD S3-17: se asume que `guardian_domain.reducer` reexporta `DEFAULT_CONFIG`
    (la firma lo usa como valor por defecto).
    """
    from guardian_domain import reducer

    assert reducer.DEFAULT_CONFIG == DEFAULT_CONFIG


# ---------------------------------------------------------------------------
# reduce y fold
# ---------------------------------------------------------------------------


def test_reduce_returns_a_step_and_does_not_mutate_the_input(rk: SimpleNamespace) -> None:
    start = rk.initial(parked=True)
    before = state_hash(start)
    feed = rk.feed()
    step = reduce(start, feed.ev("door.opened", 10))
    assert isinstance(step, Step)
    assert isinstance(step.decisions, tuple)
    assert step.state.security == AL
    assert start.security == N
    assert state_hash(start) == before


def test_reduce_with_explicit_default_config_is_the_same(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    event = feed.ev("tamper.detected", 10)
    assert reduce(rk.initial(), event) == reduce(rk.initial(), event, DEFAULT_CONFIG)


def test_fold_equals_successive_reduce(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = (
        feed.ev("tamper.detected", 10),
        feed.ev("connectivity.gnss_lost", 20, link="gnss"),
        feed.ev("power.main_lost", 30),
        feed.ev("ignition.changed", 900),
    )
    start = rk.initial(parked=True)
    final, steps = fold(start, events)
    assert isinstance(steps, tuple)
    assert len(steps) == len(events)
    current = start
    for event, step in zip(events, steps, strict=True):
        expected = reduce(current, event)
        assert step == expected
        current = expected.state
    assert final == current
    assert final == steps[-1].state


def test_fold_of_nothing_is_the_initial_state(rk: SimpleNamespace) -> None:
    start = rk.initial()
    final, steps = fold(start, ())
    assert final == start
    assert steps == ()


def test_fold_accepts_a_config(rk: SimpleNamespace) -> None:
    from guardian_domain.rules import RuleConfig

    feed = rk.feed()
    events = (feed.ev("identity.failed", 10), feed.ev("identity.failed", 20))
    assert fold(rk.initial(), events, RuleConfig(identity_failed_threshold=2))[0].security == SU
    assert fold(rk.initial(), events)[0].security == N


# ---------------------------------------------------------------------------
# Derivados: no cambian nada y no producen decisiones
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("event_type", sorted(DERIVED))
def test_derived_event_changes_nothing_even_after_a_deadline(
    rk: SimpleNamespace, event_type: str
) -> None:
    """Ni el tiempo avanza ni vence nada: el reducer no se alimenta de sus salidas."""
    feed = rk.feed()
    suspicious, _ = rk.run([feed.ev("tamper.detected", 10)])
    assert suspicious.security == SU
    step = reduce(suspicious, feed.ev(event_type, 100_000))
    assert step.decisions == ()
    assert step.state == suspicious
    assert state_hash(step.state) == state_hash(suspicious)


def test_derived_event_does_not_advance_the_clock(rk: SimpleNamespace) -> None:
    """Si un derivado moviera `t`, la evidencia vencería con el siguiente evento viejo."""
    feed = rk.feed()
    events = [
        feed.ev("tamper.detected", 10),
        feed.ev("device.heartbeat", 5000),
        feed.ev("ignition.changed", 20),
    ]
    assert rk.run(events)[0].security == SU


# ---------------------------------------------------------------------------
# El tiempo nunca retrocede: t es el máximo entre el anterior y occurred_at
# ---------------------------------------------------------------------------


def test_time_never_goes_back(rk: SimpleNamespace) -> None:
    """Un evento con `occurred_at` viejo se evalúa en el `t` vigente, no en el suyo."""
    feed = rk.feed()
    events = [feed.ev("ignition.changed", 1000), feed.ev("tamper.detected", 10)]
    suspicious, _ = rk.run(events)
    assert suspicious.security == SU
    for t, expected in ((1000 + 599, SU), (1000 + 601, N)):
        later = [*events, rk.feed(1).ev("ignition.changed", t)]
        assert rk.run(later)[0].security == expected, t


def test_old_event_does_not_rewind_deadlines(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("tamper.detected", 10),
        feed.ev("ignition.changed", 700),
        feed.ev("ignition.changed", 5),
    ]
    final, steps = rk.run(events)
    assert rk.security_trail(rk.initial(), steps) == [N, SU, N, N]
    assert final.security == N


def test_initial_at_is_the_first_t(rk: SimpleNamespace) -> None:
    start = rk.initial(at=rk.at(10_000))
    feed = rk.feed()
    events = [feed.ev("tamper.detected", 0), feed.ev("ignition.changed", 10_000 + 599)]
    assert rk.run(events, start)[0].security == SU


def test_future_occurred_at_advances_the_rule_clock(rk: SimpleNamespace) -> None:
    """Riesgo documentado (§2): una fuente con `occurred_at` futuro adelanta el reloj."""
    feed = rk.feed()
    events = [feed.ev("tamper.detected", 10), feed.ev("ignition.changed", 10 + 601)]
    events.append(feed.ev("tamper.detected", 20, sensor_id="tamper-b"))
    final, steps = rk.run(events)
    assert final.security == SU
    assert rk.opened(steps) == []


# ---------------------------------------------------------------------------
# Vencimientos perezosos
# ---------------------------------------------------------------------------


def test_nothing_expires_without_an_event(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    final, _ = rk.run([feed.ev("tamper.detected", 10)])
    assert final.security == SU


def test_expiry_is_caused_by_the_event_that_triggers_it(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    tick = feed.ev("connectivity.gnss_lost", 10 + 601, link="gnss")
    events = [feed.ev("tamper.detected", 10), tick]
    _, steps = rk.run(events)
    causes = {c for d in steps[1].decisions for c in d.cause_event_ids}
    assert causes == {tick.event_id}


# ---------------------------------------------------------------------------
# camera.person_detected y config.applied
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("confidence", [0.0, 0.5, 0.99, 1.0])
@pytest.mark.parametrize("ctx", [{"parked": True}, {"driver": True}], ids=str)
def test_person_detected_produces_no_decision(
    rk: SimpleNamespace, confidence: float, ctx: dict[str, bool]
) -> None:
    feed = rk.feed()
    start = rk.initial(**ctx)
    step = reduce(start, feed.ev("camera.person_detected", 0, confidence=confidence))
    assert step.decisions == ()
    assert (step.state.security, step.state.connectivity, step.state.power, step.state.health) == (
        start.security,
        start.connectivity,
        start.power,
        start.health,
    )
    assert step.state.incidents == start.incidents


def test_person_detected_is_kept_as_associable_evidence(rk: SimpleNamespace) -> None:
    """ "Queda como evidencia asociable en el estado": el estado cambia (hash) sin decisiones.

    AMBIGÜEDAD S3-18: no se dice dónde ni por cuánto tiempo; solo se fija que entra en el
    estado completo (y por eso en el hash).
    """
    feed = rk.feed()
    start = rk.initial()
    step = reduce(start, feed.ev("camera.person_detected", 0, confidence=0.9))
    assert step.state != start
    assert state_hash(step.state) != state_hash(start)


def test_person_detected_is_not_a_second_evidence(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("tamper.detected", 10)]
    events += [feed.ev("camera.person_detected", 10 + i, confidence=1.0) for i in range(5)]
    final, steps = rk.run(events, rk.initial(parked=True))
    assert final.security == SU
    assert rk.opened(steps) == []


def test_config_applied_stores_the_config_version(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    final, steps = rk.run([feed.ev("config.applied", 10, config_version=7)])
    assert final.config_version == 7
    assert rk.changes(steps) == []
    final, _ = rk.run([*feed.events, feed.ev("config.applied", 20, config_version=8)])
    assert final.config_version == 8
