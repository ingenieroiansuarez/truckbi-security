"""Especificación del flujo de `incident.action` y de la salida de incidentes (R-007 a R-010).

Fuente: SPRINT-03-PLAN §4.3 (`IncidentUpdated` con `action_event_id`, `ActionRejected` y sus
razones), §4.4 (R-007 a R-010, `incident.action`, `incident_id` por `uuid5`, plazo de
RECOVERY) y ADR-0010 regla 5 (el conductor nunca cierra; solo un operador por
`remote_signed`; el plazo solo corre después del cierre del operador).

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

# isort: split
from guardian_domain.reducer import ActionRejected, IncidentUpdated, StateChanged
from guardian_domain.rules import RuleConfig
from guardian_domain.state import Dimension, IncidentStatus, SecurityState, state_hash

pytestmark = pytest.mark.spec

N, SU, AL, IN, RE = (
    SecurityState.NORMAL,
    SecurityState.SUSPICIOUS,
    SecurityState.ALERT,
    SecurityState.INCIDENT,
    SecurityState.RECOVERY,
)
OPEN_STATES = (IncidentStatus.open, IncidentStatus.acknowledged)


def _panic(rk: SimpleNamespace, feed: Any, t: float = 10, **ctx: bool) -> tuple[Any, list[Any]]:
    """Estado con un pánico abierto; devuelve (incidente, eventos)."""
    events = [feed.ev("panic.pressed", t)]
    _, steps = rk.run(events, rk.initial(**ctx))
    (incident,) = rk.opened(steps)
    return incident, events


def _sec(rk: SimpleNamespace, steps: Any) -> list[tuple[Any, Any, str]]:
    return [(c[1], c[2], c[3]) for c in rk.changes(steps, Dimension.security)]


# ---------------------------------------------------------------------------
# incident_id determinista
# ---------------------------------------------------------------------------


def test_incident_id_is_uuid5_and_depends_only_on_event_and_rule(rk: SimpleNamespace) -> None:
    """`uuid5` fijo del proyecto sobre `"<event_id que lo abrió>:<rule_id>"`.

    El espacio de nombres no está documentado (AMBIGÜEDAD S3-13); se prueba la versión y
    que el id no depende del estado previo: el mismo evento con la misma regla da el mismo
    id desde dos estados distintos.
    """
    feed = rk.feed()
    panic = feed.ev("panic.pressed", 100)
    alone = rk.opened(rk.run([panic])[1])
    other_start = rk.initial(parked=True, driver=True)
    prefix = rk.feed(1)
    with_prefix = rk.opened(
        rk.run(
            [prefix.ev("ignition.changed", 0), prefix.ev("motion.changed", 5), panic], other_start
        )[1]
    )
    assert isinstance(alone[0].incident_id, UUID)
    assert alone[0].incident_id.version == 5
    assert alone[0].incident_id == with_prefix[0].incident_id


def test_distinct_openings_have_distinct_ids(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("panic.pressed", 10), feed.ev("door.opened", 20)]
    opened = rk.opened(rk.run(events, rk.initial(parked=True))[1])
    assert len({i.incident_id for i in opened}) == 2


# ---------------------------------------------------------------------------
# R-007 y R-008: cierre del operador
# ---------------------------------------------------------------------------


def test_r007_operator_close_moves_incident_to_recovery(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    close = feed.close(20, incident.incident_id)
    final, steps = rk.run([*events, close])
    assert final.security == RE
    (updated,) = rk.of(steps[1].decisions, IncidentUpdated)
    assert updated.incident.incident_id == incident.incident_id
    assert updated.incident.status == IncidentStatus.recovery
    assert updated.incident.close_action_id == close.event_id
    assert updated.action_event_id == close.event_id
    assert close.event_id in updated.cause_event_ids
    (change,) = rk.of(steps[1].decisions, StateChanged)
    assert (change.from_state, change.to_state, change.rule_id) == (IN, RE, "R-007")
    assert change.cause_event_ids == (close.event_id,)


def test_r007_with_two_open_incidents_recovery_waits_for_both(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("panic.pressed", 10), feed.ev("door.opened", 20)]
    start = rk.initial(parked=True)
    panic, door = rk.opened(rk.run(events, start)[1])
    events.append(feed.close(30, panic.incident_id))
    mid, steps = rk.run(events, start)
    assert mid.security == IN
    assert rk.latest(steps)[panic.incident_id].status == IncidentStatus.recovery
    assert rk.latest(steps)[door.incident_id].status == IncidentStatus.open
    events.append(feed.close(40, door.incident_id))
    final, steps = rk.run(events, start)
    assert final.security == RE
    assert _sec(rk, steps[-1:]) == [(IN, RE, "R-007")]


def test_r007_acknowledged_incident_can_be_closed(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.login(5), feed.ev("panic.pressed", 10)]
    (incident,) = rk.opened(rk.run(events)[1])
    events += [feed.driver(15, incident.incident_id), feed.close(20, incident.incident_id)]
    final, steps = rk.run(events)
    assert rk.latest(steps[:3])[incident.incident_id].status == IncidentStatus.acknowledged
    assert rk.latest(steps)[incident.incident_id].status == IncidentStatus.recovery
    assert final.security == RE


def test_r008_second_close_closes_and_returns_to_normal(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    first = feed.close(20, incident.incident_id)
    second = feed.close(30, incident.incident_id)
    final, steps = rk.run([*events, first, second])
    assert final.security == N
    (updated,) = rk.of(steps[2].decisions, IncidentUpdated)
    assert updated.incident.status == IncidentStatus.closed
    assert updated.action_event_id == second.event_id
    assert updated.incident.close_action_id == first.event_id
    assert _sec(rk, steps[2:]) == [(RE, N, "R-008")]
    remaining = rk.in_state(final, incident.incident_id)
    assert remaining is None or remaining.status == IncidentStatus.closed


def test_r008_second_close_with_another_still_in_recovery_stays_in_recovery(
    rk: SimpleNamespace,
) -> None:
    feed = rk.feed()
    start = rk.initial(parked=True)
    events = [feed.ev("panic.pressed", 10), feed.ev("door.opened", 20)]
    panic, door = rk.opened(rk.run(events, start)[1])
    events += [feed.close(30, panic.incident_id), feed.close(40, door.incident_id)]
    events.append(feed.close(50, panic.incident_id))
    final, steps = rk.run(events, start)
    assert final.security == RE
    assert rk.latest(steps)[panic.incident_id].status == IncidentStatus.closed
    assert rk.latest(steps)[door.incident_id].status == IncidentStatus.recovery
    events.append(feed.close(60, door.incident_id))
    assert rk.run(events, start)[0].security == N


def test_r008_close_of_recovery_incident_while_another_is_open(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    start = rk.initial(parked=True)
    events = [feed.ev("panic.pressed", 10)]
    (panic,) = rk.opened(rk.run(events, start)[1])
    events += [feed.close(20, panic.incident_id), feed.ev("door.opened", 700)]
    events.append(feed.close(710, panic.incident_id))
    final, steps = rk.run(events, start)
    assert rk.latest(steps)[panic.incident_id].status == IncidentStatus.closed
    assert final.security == AL


@pytest.mark.parametrize("action", ["acknowledge", "close"])
def test_operator_action_on_closed_incident_is_rejected(rk: SimpleNamespace, action: str) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    events += [feed.close(20, incident.incident_id), feed.close(30, incident.incident_id)]
    before, _ = rk.run(events)
    late = feed.operator(30, incident.incident_id, action)
    final, steps = rk.run([*events, late])
    (rejected,) = rk.of(steps[-1].decisions, ActionRejected)
    assert rejected.action_event_id == late.event_id
    assert rejected.reason == "incident_not_open"
    assert [d for d in steps[-1].decisions if not isinstance(d, ActionRejected)] == []
    assert final == before
    assert state_hash(final) == state_hash(before)


@pytest.mark.parametrize("actor", ["operator", "driver"])
def test_action_on_unknown_incident_is_rejected(rk: SimpleNamespace, actor: str) -> None:
    feed = rk.feed()
    unknown = UUID("00000000-0000-4000-8000-00000000dead")
    events = [feed.login(10)]
    before, _ = rk.run(events)
    action = (
        feed.operator(10, unknown, "acknowledge")
        if actor == "operator"
        else feed.driver(10, unknown)
    )
    final, steps = rk.run([*events, action])
    (rejected,) = rk.of(steps[-1].decisions, ActionRejected)
    assert rejected.reason == "unknown_incident"
    assert rejected.action_event_id == action.event_id
    assert final == before


def test_close_on_unknown_incident_in_normal_never_reaches_recovery(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    final, steps = rk.run([feed.close(10, UUID("00000000-0000-4000-8000-00000000beef"))])
    assert final.security == N
    assert _sec(rk, steps) == []


def test_every_rejection_carries_a_trace(rk: SimpleNamespace) -> None:
    """Cada decisión tiene `rule_id`, `rule_version` y causas no vacías (§4.3)."""
    feed = rk.feed()
    action = feed.close(10, UUID("00000000-0000-4000-8000-00000000beef"))
    (rejected,) = rk.of(rk.run([action])[1][0].decisions, ActionRejected)
    assert rejected.cause_event_ids
    assert action.event_id in rejected.cause_event_ids
    assert isinstance(rejected.rule_id, str)
    assert isinstance(rejected.rule_version, int)


# ---------------------------------------------------------------------------
# R-009: plazo de RECOVERY
# ---------------------------------------------------------------------------


def test_r009_recovery_times_out_without_new_evidence(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    close = feed.close(20, incident.incident_id)
    tick = feed.ev("ignition.changed", 20 + 1800 + 1)
    final, steps = rk.run([*events, close, tick])
    assert final.security == N
    (updated,) = rk.of(steps[-1].decisions, IncidentUpdated)
    assert updated.incident.status == IncidentStatus.closed
    assert updated.incident.close_action_id == close.event_id
    assert updated.action_event_id == close.event_id
    assert updated.rule_id == "R-009"
    # SPRINT-03-PLAN §6.3 (b3cd985): la causa del cierre por plazo es solo el evento que
    # venció el plazo; el `close` queda en `action_event_id` y `close_action_id`.
    assert updated.cause_event_ids == (tick.event_id,)
    (change,) = rk.of(steps[-1].decisions, StateChanged)
    assert (change.from_state, change.to_state, change.rule_id) == (RE, N, "R-009")
    assert change.cause_event_ids == (tick.event_id,)


def test_r009_not_before_the_timeout(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    events += [feed.close(20, incident.incident_id), feed.ev("ignition.changed", 20 + 1799)]
    assert rk.run(events)[0].security == RE


def test_r009_timeout_is_configurable(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    events += [feed.close(20, incident.incident_id), feed.ev("ignition.changed", 20 + 301)]
    assert rk.run(events, None, RuleConfig(recovery_timeout_s=300))[0].security == N
    assert rk.run(events)[0].security == RE


def test_r009_single_evidence_in_recovery_restarts_the_timer(rk: SimpleNamespace) -> None:
    """Una evidencia sola (la previa ya vencida) reinicia el plazo y no cambia el estado."""
    feed = rk.feed()
    incident, events = _panic(rk, feed, driver=True)
    events += [feed.close(20, incident.incident_id), feed.ev("tamper.detected", 700)]
    mid, steps = rk.run(events, rk.initial(driver=True))
    assert mid.security == RE
    assert rk.opened(steps[1:]) == []
    for t, expected in ((20 + 1801, RE), (700 + 1799, RE), (700 + 1801, N)):
        later = [*events, rk.feed(9).ev("ignition.changed", t)]
        assert rk.run(later, rk.initial(driver=True))[0].security == expected, t


@pytest.mark.parametrize(
    "event", [("camera.person_detected", {"confidence": 1.0}), ("connectivity.cellular_lost", {})]
)
def test_r009_non_evidence_does_not_restart_the_timer(
    rk: SimpleNamespace, event: tuple[str, dict[str, Any]]
) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    events += [feed.close(20, incident.incident_id), feed.ev(event[0], 1000, **event[1])]
    events.append(feed.ev("ignition.changed", 20 + 1801))
    assert rk.run(events)[0].security == N


def test_r009_timer_never_runs_before_the_operator_close(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed, driver=True)
    events.append(feed.login(15))
    events += [feed.driver(20, incident.incident_id, "request_recovery")]
    events += [feed.ev("ignition.changed", t) for t in (5000, 100000)]
    final, steps = rk.run(events, rk.initial(driver=True))
    assert final.security == IN
    assert rk.latest(steps)[incident.incident_id].status in OPEN_STATES


def test_r009_closes_every_incident_in_recovery(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    start = rk.initial(parked=True)
    events = [feed.ev("panic.pressed", 10), feed.ev("door.opened", 20)]
    panic, door = rk.opened(rk.run(events, start)[1])
    events += [feed.close(30, panic.incident_id), feed.close(40, door.incident_id)]
    events.append(feed.ev("ignition.changed", 40 + 1801))
    final, steps = rk.run(events, start)
    assert final.security == N
    closed = [d.incident for d in rk.of(steps[-1].decisions, IncidentUpdated)]
    assert {i.incident_id for i in closed} == {panic.incident_id, door.incident_id}
    assert all(i.status == IncidentStatus.closed for i in closed)


# ---------------------------------------------------------------------------
# R-010: acknowledge y request_recovery
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["acknowledge", "request_recovery"])
def test_r010_driver_action_with_its_session_acknowledges(rk: SimpleNamespace, action: str) -> None:
    """AMBIGÜEDAD S3-15: el plan dice "(acknowledged)" para las dos acciones; se fija que
    `request_recovery` también deja el incidente en `acknowledged`."""
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    events = [feed.login(5), *events]
    act = feed.driver(20, incident.incident_id, action, session=1)
    final, steps = rk.run([*events, act])
    (updated,) = rk.of(steps[-1].decisions, IncidentUpdated)
    assert updated.incident.status == IncidentStatus.acknowledged
    assert updated.action_event_id == act.event_id
    assert updated.rule_id == "R-010"
    assert act.event_id in updated.cause_event_ids
    assert rk.of(steps[-1].decisions, StateChanged) == []
    assert final.security == IN


@pytest.mark.parametrize("channel", ["local", "remote_signed"])
def test_r010_operator_acknowledge(rk: SimpleNamespace, channel: str) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    act = feed.operator(20, incident.incident_id, "acknowledge", channel=channel)
    final, steps = rk.run([*events, act])
    (updated,) = rk.of(steps[-1].decisions, IncidentUpdated)
    assert updated.incident.status == IncidentStatus.acknowledged
    assert updated.action_event_id == act.event_id
    assert final.security == IN


# ---------------------------------------------------------------------------
# Sesión del conductor: driver_session_mismatch
# ---------------------------------------------------------------------------


def _assert_rejected_mismatch(rk: SimpleNamespace, events: list[Any], start: Any) -> None:
    before, _ = rk.run(events[:-1], start)
    final, steps = rk.run(events, start)
    (rejected,) = rk.of(steps[-1].decisions, ActionRejected)
    assert rejected.reason == "driver_session_mismatch"
    assert rejected.action_event_id == events[-1].event_id
    assert [d for d in steps[-1].decisions if not isinstance(d, ActionRejected)] == []
    assert final == before


def test_driver_action_without_any_session_is_rejected(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed, t=20)
    events.append(feed.driver(20, incident.incident_id))
    _assert_rejected_mismatch(rk, events, rk.initial())


def test_driver_action_with_the_context_session_is_rejected(rk: SimpleNamespace) -> None:
    """La sesión del contexto no tiene `session_id`: ninguna acción de conductor la usa."""
    feed = rk.feed()
    incident, events = _panic(rk, feed, t=20, driver=True)
    events.append(feed.driver(20, incident.incident_id))
    _assert_rejected_mismatch(rk, events, rk.initial(driver=True))


def test_driver_action_with_another_session_id_is_rejected(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    incident, events = _panic(rk, feed, t=20)
    events = [feed.login(5, session=1), *events]
    events.append(feed.driver(20, incident.incident_id, session=2))
    _assert_rejected_mismatch(rk, events, rk.initial())


def test_driver_action_after_the_session_expired_is_rejected(rk: SimpleNamespace) -> None:
    config = RuleConfig(driver_session_s=600)
    feed = rk.feed()
    events = [feed.login(0, session=1), feed.ev("panic.pressed", 700)]
    (incident,) = rk.opened(rk.run(events, None, config)[1])
    events.append(feed.driver(700, incident.incident_id, session=1))
    before, _ = rk.run(events[:-1], None, config)
    final, steps = rk.run(events, None, config)
    (rejected,) = rk.of(steps[-1].decisions, ActionRejected)
    assert rejected.reason == "driver_session_mismatch"
    assert final == before


@pytest.mark.parametrize("channel", ["local", "remote_signed"])
def test_driver_never_closes_whatever_the_channel(rk: SimpleNamespace, channel: str) -> None:
    """ADR-0010 regla 5: ninguna acción válida de conductor saca el incidente de abierto."""
    feed = rk.feed()
    incident, events = _panic(rk, feed)
    events = [feed.login(5), *events]
    for i, action in enumerate(["acknowledge", "request_recovery"] * 5):
        events.append(feed.driver(20 + i, incident.incident_id, action, channel=channel))
    events.append(feed.ev("ignition.changed", 1_000_000))
    final, steps = rk.run(events)
    assert final.security == IN
    assert rk.latest(steps)[incident.incident_id].status in OPEN_STATES
    assert all(i.status in OPEN_STATES for i in final.incidents)
