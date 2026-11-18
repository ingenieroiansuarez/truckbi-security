"""L1: reducer y reglas R-001 a R-041 (autor)."""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

import pytest

from guardian_domain import reducer
from guardian_domain.reducer import (
    DERIVED_TYPES,
    INCIDENT_NAMESPACE,
    INPUT_TYPES,
    ActionRejected,
    IncidentOpened,
    IncidentUpdated,
    InputEvent,
    SensorFaultDetected,
    StateChanged,
    Step,
    TransitionForbiddenError,
    fold,
    reduce,
)
from guardian_domain.rules import RuleConfig
from guardian_domain.state import (
    CLOSED_LIMIT,
    ConnectivityState,
    Context,
    Dimension,
    GuardianState,
    HealthState,
    IncidentStatus,
    PowerState,
    SecurityState,
    SensorStatus,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
DRV = "drv-" + "a" * 32
OPR = "opr-" + "b" * 32
SESSION = UUID("00000000-0000-4000-8000-0000000000aa")
_ids = itertools.count(1)


def ev(event_type: str, payload: Mapping[str, object] | None = None, at: float = 0) -> InputEvent:
    n = next(_ids)
    return InputEvent(
        event_id=UUID(int=n),
        event_type=event_type,
        sequence=n,
        occurred_at=T0 + timedelta(seconds=at),
        source="simulation",
        payload=payload or {},
    )


def start(parked: bool = True, driver: bool = False, maintenance: bool = False) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=parked, maintenance_window=maintenance, driver_authenticated=driver),
        at=T0,
    )


def run(state: GuardianState, *events: InputEvent, config: RuleConfig | None = None) -> Step:
    """Reduce todos y devuelve el último paso, con las decisiones de todos."""
    decisions = []
    step = Step(state, ())
    for e in events:
        step = reduce(step.state, e) if config is None else reduce(step.state, e, config)
        decisions.extend(step.decisions)
    return Step(step.state, tuple(decisions))


def changes(step: Step, dimension: Dimension | None = None) -> list[tuple[str, str, str]]:
    return [
        (d.from_state, d.to_state, d.rule_id)
        for d in step.decisions
        if isinstance(d, StateChanged) and (dimension is None or d.dimension is dimension)
    ]


def door(at: float = 0, sensor: str = "door-1", opened: bool = True) -> InputEvent:
    kind = "door.opened" if opened else "door.closed"
    return ev(kind, {"door": "cargo", "sensor_id": sensor}, at)


def tamper(at: float = 0, sensor: str = "enc-1", kind: str = "enclosure_open") -> InputEvent:
    return ev("tamper.detected", {"sensor_id": sensor, "kind": kind}, at)


def power(kind: str = "main_lost", at: float = 0) -> InputEvent:
    return ev(f"power.{kind}", {"main_voltage_mv": 0, "backup_soc_pct": 80}, at)


def panic(at: float = 0) -> InputEvent:
    return ev("panic.pressed", {"input_id": "panic-1", "mode": "silent"}, at)


def link(kind: str, name: str, at: float = 0) -> InputEvent:
    return ev(f"connectivity.{kind}", {"link": name, "signal_dbm": None}, at)


def motion(moving: bool, at: float = 0) -> InputEvent:
    return ev("motion.changed", {"moving": moving, "speed_kph": 40 if moving else 0}, at)


def auth(at: float = 0, session: UUID = SESSION) -> InputEvent:
    payload = {"driver_ref": DRV, "method": "nfc_pin", "session_id": str(session)}
    return ev("identity.authenticated", payload, at)


def failed(at: float = 0, count: int | None = None) -> InputEvent:
    payload: dict[str, object] = {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1}
    if count is not None:
        payload["aggregate"] = {"count": count}
    return ev("identity.failed", payload, at)


def action(
    incident_id: UUID,
    act: str,
    at: float = 0,
    actor: str = "operator",
    *,
    channel: str = "remote_signed",
    session: UUID = SESSION,
) -> InputEvent:
    return ev(
        "incident.action",
        {
            "incident_id": str(incident_id),
            "action": act,
            "actor_kind": actor,
            "actor_ref": OPR if actor == "operator" else DRV,
            "session_id": str(session),
            "channel": channel,
        },
        at,
    )


def opened(step: Step) -> list[IncidentOpened]:
    return [d for d in step.decisions if isinstance(d, IncidentOpened)]


# ------------------------------------------------------------------- generales


def test_types_partition() -> None:
    assert not INPUT_TYPES & DERIVED_TYPES
    assert len(INPUT_TYPES) == 20


@pytest.mark.parametrize("kind", sorted(DERIVED_TYPES))
def test_derived_events_are_ignored(kind: str) -> None:
    s = start()
    step = reduce(s, ev(kind, {}, at=99))
    assert step.state is s
    assert step.decisions == ()


def test_unknown_type_fails_closed() -> None:
    with pytest.raises(ValueError, match="desconocido"):
        reduce(start(), ev("door.kicked"))


def test_input_event_requires_utc() -> None:
    with pytest.raises(ValueError, match="UTC"):
        InputEvent(UUID(int=1), "door.opened", 0, datetime(2026, 1, 1), "simulation", {})


def test_clock_never_goes_back() -> None:
    s = run(start(), motion(True, at=50)).state
    assert s.clock == T0 + timedelta(seconds=50)
    s2 = reduce(s, motion(True, at=10)).state
    assert s2.clock == T0 + timedelta(seconds=50)


def test_fold_matches_reduce() -> None:
    events = [motion(False), door(at=1)]
    final, steps = fold(start(), events)
    assert len(steps) == 2
    assert final is steps[-1].state
    assert final.security is SecurityState.ALERT
    final2, _ = fold(start(), events, RuleConfig())
    assert final2 == final


# ------------------------------------------------------------------- R-001


def test_r001_panic_from_normal() -> None:
    step = run(start(parked=False, driver=True), panic())
    assert changes(step, Dimension.security) == [("NORMAL", "INCIDENT", "R-001")]
    [inc] = opened(step)
    assert inc.incident.kind == "panic"
    assert inc.incident.severity == "critical"
    assert inc.incident.security_state is SecurityState.INCIDENT
    assert inc.incident.incident_id == uuid5(INCIDENT_NAMESPACE, f"{inc.cause_event_ids[0]}:R-001")
    assert inc.rule_version == 1


def test_r001_second_panic_updates_the_open_one() -> None:
    p1, p2 = panic(), panic(at=1)
    step = run(start(), p1, p2)
    assert len(opened(step)) == 1
    [upd] = [d for d in step.decisions if isinstance(d, IncidentUpdated)]
    assert upd.incident.source_event_ids == (p1.event_id, p2.event_id)
    assert upd.action_event_id is None
    assert step.state.security is SecurityState.INCIDENT


def test_r001_panic_escalates_alert() -> None:
    step = run(start(), door(), panic(at=1))
    assert changes(step, Dimension.security) == [
        ("NORMAL", "ALERT", "R-002"),
        ("ALERT", "INCIDENT", "R-001"),
    ]
    assert {d.incident.kind for d in opened(step)} == {"unauthorized_entry", "panic"}


# ------------------------------------------------------------------- R-002


def test_r002_door_unattended() -> None:
    step = run(start(), door())
    assert changes(step) == [("NORMAL", "ALERT", "R-002")]
    [inc] = opened(step)
    assert inc.incident.kind == "unauthorized_entry"
    assert inc.incident.severity == "high"


@pytest.mark.parametrize(
    "state",
    [start(parked=False), start(driver=True), start(maintenance=True)],
    ids=["moving", "driver", "maintenance"],
)
def test_r002_door_attended_is_nothing(state: GuardianState) -> None:
    step = run(state, door())
    assert step.decisions == ()
    assert step.state.evidence == ()


def test_r002_repeat_same_door_updates_incident() -> None:
    d1, d2 = door(), door(at=1)
    step = run(start(), d1, door(at=0.5, opened=False), d2)
    assert len(opened(step)) == 1
    assert step.state.incidents[0].source_event_ids == (d1.event_id, d2.event_id)


# ------------------------------------------------------------------- R-003/R-004/R-006


def test_r003_single_evidence_is_suspicious_then_r006() -> None:
    s = start(parked=False, driver=True)
    step = run(s, tamper())
    assert changes(step) == [("NORMAL", "SUSPICIOUS", "R-003")]
    later = run(step.state, motion(False, at=600))
    assert changes(later) == [("SUSPICIOUS", "NORMAL", "R-006")]


def test_r003_same_key_twice_stays_suspicious() -> None:
    step = run(start(parked=False), tamper(), tamper(at=1))
    assert changes(step) == [("NORMAL", "SUSPICIOUS", "R-003")]
    assert opened(step) == []


def test_r004_two_independent_evidences() -> None:
    t, p = tamper(), power(at=5)
    step = run(start(parked=False, driver=True), t, p)
    assert changes(step, Dimension.security) == [
        ("NORMAL", "SUSPICIOUS", "R-003"),
        ("SUSPICIOUS", "ALERT", "R-004"),
    ]
    [inc] = opened(step)
    assert inc.incident.kind == "tamper"
    assert inc.incident.source_event_ids == (t.event_id, p.event_id)


def test_r004_two_tamper_sensors_are_independent() -> None:
    step = run(start(parked=False), tamper(), tamper(sensor="enc-2", at=1))
    assert step.state.security is SecurityState.ALERT


def test_r004_outside_window_is_not_independent() -> None:
    step = run(start(parked=False), tamper(), tamper(sensor="enc-2", at=600))
    # La primera venció en t=600: vuelve a NORMAL (R-006) y la segunda abre SUSPICIOUS.
    assert changes(step) == [
        ("NORMAL", "SUSPICIOUS", "R-003"),
        ("SUSPICIOUS", "NORMAL", "R-006"),
        ("NORMAL", "SUSPICIOUS", "R-003"),
    ]


def test_r004_kind_priority_power_over_identity() -> None:
    s = start(parked=False, driver=True)
    step = run(s, failed(), failed(), failed(), power(at=1))
    [inc] = opened(step)
    assert inc.incident.kind == "power_cut"


def test_r004_identity_kind() -> None:
    s = start(parked=False, driver=True)
    step = run(s, failed(count=3), door(at=1))  # puerta atendida: no es evidencia
    assert step.state.security is SecurityState.SUSPICIOUS
    step = run(step.state, tamper(at=2))
    assert opened(step)[0].incident.kind == "tamper"


def test_evidence_in_alert_feeds_open_incident_of_its_kind() -> None:
    t1, t2, t3 = tamper(), tamper(sensor="enc-2", at=1), tamper(at=700)
    step = run(start(parked=False), t1, t2)
    assert step.state.security is SecurityState.ALERT
    # t=700: las dos primeras vencieron; una sola clave vigente.
    step = run(step.state, t3)
    [upd] = [d for d in step.decisions if isinstance(d, IncidentUpdated)]
    assert upd.incident.source_event_ids[-1] == t3.event_id
    assert step.state.security is SecurityState.ALERT


def test_evidence_in_alert_without_incident_of_its_kind() -> None:
    step = run(start(), door())
    step2 = run(step.state, motion(False, at=700), power(at=701))
    # power.main_lost desatendido: R-005 abre power_cut.
    assert {d.incident.kind for d in opened(step2)} == {"power_cut"}
    step3 = run(start(parked=False, driver=True), tamper(), tamper(sensor="e2", at=1))
    f = failed(at=700, count=3)
    step4 = run(step3.state, f)
    # Sin incidente de su clase, la evidencia se suma al último abierto (no se pierde).
    [upd] = [d for d in step4.decisions if isinstance(d, IncidentUpdated | IncidentOpened)]
    assert isinstance(upd, IncidentUpdated)
    assert upd.incident.kind == "tamper"
    assert f.event_id in upd.incident.source_event_ids


# ------------------------------------------------------------------- R-005, R-030


def test_r005_power_unattended() -> None:
    step = run(start(), power())
    # Orden de transiciones: seguridad antes que energía.
    assert changes(step) == [("NORMAL", "ALERT", "R-005"), ("MAIN", "BACKUP", "R-030")]
    assert opened(step)[0].incident.kind == "power_cut"


def test_r030_power_dimension() -> None:
    s = start(parked=False, driver=True)
    step = run(
        s, power(), power("low_battery", 1), power("main_lost", 2), power("main_restored", 3)
    )
    assert changes(step, Dimension.power) == [
        ("MAIN", "BACKUP", "R-030"),
        ("BACKUP", "LOW_POWER", "R-030"),
        ("LOW_POWER", "MAIN", "R-030"),
    ]
    assert run(s, power("low_battery")).decisions == ()


# ------------------------------------------------------------------- R-020 (INV-02)


def test_r020_connectivity() -> None:
    s = start()
    step = run(
        s,
        link("gnss_lost", "gnss"),
        link("cellular_lost", "cellular", 1),
        link("restored", "gnss", 2),
        link("restored", "gnss", 3),
        link("restored", "cellular", 4),
    )
    assert changes(step) == [
        ("ONLINE", "DEGRADED", "R-020"),
        ("DEGRADED", "OFFLINE", "R-020"),
        ("OFFLINE", "DEGRADED", "R-020"),
        ("DEGRADED", "ONLINE", "R-020"),
    ]
    assert step.state.security is SecurityState.NORMAL
    assert step.state.evidence == ()


# ------------------------------------------------------------------- R-040, R-041


def test_r040_stuck_door_and_r041() -> None:
    s = start(parked=False, driver=True)
    d = door(at=0)
    tick = motion(True, at=120)
    step = run(s, motion(True, at=0), d, tick)
    [fault] = [x for x in step.decisions if isinstance(x, SensorFaultDetected)]
    assert fault.sensor_id == "door-1"
    assert fault.fault == "stuck"
    # Un vencimiento tiene como causa el evento que lo descubre.
    assert fault.cause_event_ids == (tick.event_id,)
    assert changes(step, Dimension.health) == [("HEALTHY", "DEGRADED", "R-040")]
    assert step.state.sensor("door-1") is SensorStatus.STUCK
    # Sus lecturas no cuentan, aunque el vehículo quede desatendido.
    later = run(step.state, motion(False, at=121), door(at=122))
    assert later.state.security is SecurityState.NORMAL
    closed = run(later.state, door(at=130, opened=False))
    assert changes(closed) == [("DEGRADED", "HEALTHY", "R-041")]
    assert closed.state.sensors == ()


def test_r040_not_before_threshold_or_parked() -> None:
    s = start(parked=False, driver=True)
    step = run(s, motion(True), door(), motion(True, at=119))
    assert step.state.sensors == ()
    parked = run(start(parked=True, driver=True), door(), motion(False, at=500))
    assert parked.state.sensors == ()
    # En marcha según el contexto: R-040 corre sin esperar un motion.changed.
    driving = run(start(parked=False, driver=True), door(), motion(False, at=500))
    assert driving.state.sensor("door-1") is SensorStatus.STUCK


def test_r040_counts_from_later_of_door_and_motion() -> None:
    s = start(parked=True, driver=True)
    step = run(s, door(at=0), motion(True, at=100), motion(True, at=200))
    assert step.state.sensors == ()
    step = run(step.state, motion(True, at=220))
    assert step.state.sensor("door-1") is SensorStatus.STUCK
    # Ya STUCK: no se vuelve a reportar.
    again = run(step.state, motion(True, at=400))
    assert again.decisions == ()


def test_r041_health_stays_degraded_with_another_fault() -> None:
    s = start(parked=False, driver=True)
    step = run(s, motion(True), door(sensor="a"), door(sensor="b"), motion(True, at=200))
    assert len(step.state.sensors) == 2
    one = run(step.state, door(at=201, sensor="a", opened=False))
    assert changes(one) == []
    assert one.state.health is HealthState.DEGRADED


def test_door_closed_of_ok_sensor() -> None:
    step = run(start(parked=False), door(), door(at=1, opened=False))
    assert step.state.doors_open == ()
    assert step.decisions == ()


def test_repeated_open_keeps_open_since() -> None:
    s = start(parked=False, driver=True)
    step = run(s, motion(True), door(at=0), door(at=100), motion(True, at=120))
    assert step.state.sensor("door-1") is SensorStatus.STUCK


# ------------------------------------------------------------------- tamper, identidad, cámara


def test_camera_occluded_with_missing_camera_is_not_evidence() -> None:
    s = replace(start(parked=False), sensors=(("cam-1", SensorStatus.MISSING),))
    step = run(s, tamper(sensor="cam-1", kind="camera_occluded"))
    assert step.decisions == ()
    ok = run(start(parked=False), tamper(sensor="cam-1", kind="camera_occluded"))
    assert ok.state.security is SecurityState.SUSPICIOUS
    other = run(s, tamper(sensor="cam-1", kind="wire_cut"))
    assert other.state.security is SecurityState.SUSPICIOUS


def test_identity_threshold_and_window() -> None:
    s = start(parked=False, driver=True)
    assert run(s, failed(), failed()).state.security is SecurityState.NORMAL
    assert run(s, failed(), failed(), failed()).state.security is SecurityState.SUSPICIOUS
    assert run(s, failed(count=3)).state.security is SecurityState.SUSPICIOUS
    assert run(s, failed(), failed(), failed(at=600)).state.security is SecurityState.NORMAL
    cfg = RuleConfig(identity_failed_threshold=2)
    assert run(s, failed(), failed(), config=cfg).state.security is SecurityState.SUSPICIOUS


@pytest.mark.parametrize("bad", [0, True, "3", None])
def test_identity_bad_aggregate(bad: object) -> None:
    payload = {
        "method": "nfc_pin",
        "reason": "bad_pin",
        "attempt_count": 1,
        "aggregate": {"count": bad},
    }
    with pytest.raises(ValueError, match="aggregate"):
        reduce(start(), ev("identity.failed", payload))


def test_camera_detection_changes_nothing_but_is_kept() -> None:
    s = start()
    payload = {
        "camera_id": "cam-1",
        "confidence": 1.0,
        "bbox": [0, 0, 1, 1],
        "model_id": "m@" + "0" * 12,
    }
    events = [ev("camera.person_detected", payload, at=i) for i in range(70)]
    step = run(s, *events)
    assert step.decisions == ()
    assert step.state.security is SecurityState.NORMAL
    assert len(step.state.associable) == 64
    assert step.state.associable[-1] == events[-1].event_id


def test_ignition_and_config() -> None:
    s = start()
    step = run(s, ev("ignition.changed", {"ignition_on": True}))
    assert step.decisions == ()
    cfg = ev("config.applied", {"config_version": 7, "sha256": "0" * 64, "signed_by": "key-a"})
    assert reduce(s, cfg).state.config_version == 7


@pytest.mark.parametrize(
    ("kind", "payload", "error"),
    [
        ("motion.changed", {"moving": "yes", "speed_kph": 0}, TypeError),
        ("config.applied", {"config_version": True}, TypeError),
        ("door.opened", {"sensor_id": 1}, TypeError),
    ],
)
def test_bad_payload_types(
    kind: str, payload: Mapping[str, object], error: type[Exception]
) -> None:
    with pytest.raises(error):
        reduce(start(), ev(kind, payload))


# ------------------------------------------------------------------- contexto


def test_motion_sets_parked() -> None:
    s = start(parked=True)
    m = run(s, motion(True, at=1), motion(True, at=5))
    assert m.state.parked is False
    assert m.state.moving_since == T0 + timedelta(seconds=1)
    p = run(m.state, motion(False, at=6))
    assert p.state.parked is True
    assert p.state.moving_since is None


def test_driver_session_expires() -> None:
    s = start(parked=True)
    a = run(s, auth())
    assert a.state.driver is not None
    assert a.state.driver.session_id == SESSION
    assert run(a.state, door(at=1)).state.security is SecurityState.NORMAL
    late = run(a.state, door(at=28800))
    assert late.state.driver is None
    assert late.state.security is SecurityState.ALERT


def test_maintenance_window_open_close_and_expiry() -> None:
    w = "00000000-0000-4000-8000-0000000000ee"
    opened_ev = ev(
        "maintenance.window_opened",
        {
            "window_id": w,
            "authorized_by": OPR,
            "expires_at": "2026-01-01T01:00:00Z",
            "reason": "repair",
        },
    )
    s = run(start(), opened_ev).state
    assert len(s.maintenance) == 1
    assert run(s, door(at=10)).state.security is SecurityState.NORMAL
    assert run(s, door(at=3600)).state.security is SecurityState.ALERT
    closed = ev("maintenance.window_closed", {"window_id": w, "reason": "closed_by_operator"}, 5)
    s2 = run(s, closed).state
    assert s2.maintenance == ()
    assert run(s2, door(at=6)).state.security is SecurityState.ALERT


def test_maintenance_window_capped_and_past() -> None:
    w = "00000000-0000-4000-8000-0000000000ef"
    long = ev(
        "maintenance.window_opened",
        {
            "window_id": w,
            "authorized_by": OPR,
            "expires_at": "2026-01-03T00:00:00Z",
            "reason": "repair",
        },
    )
    s = run(start(), long).state
    assert s.maintenance[0].until == T0 + timedelta(hours=12)
    past = ev(
        "maintenance.window_opened",
        {
            "window_id": w,
            "authorized_by": OPR,
            "expires_at": "2025-12-31T00:00:00Z",
            "reason": "repair",
        },
    )
    assert run(start(), past).state.maintenance == ()
    offset = ev(
        "maintenance.window_opened",
        {
            "window_id": w,
            "authorized_by": OPR,
            "expires_at": "2026-01-01T01:00:00+01:00",
            "reason": "repair",
        },
    )
    with pytest.raises(ValueError, match="UTC"):
        reduce(start(), offset)


# ------------------------------------------------------------------- incident.action


def alert_state() -> tuple[GuardianState, UUID]:
    step = run(start(), door())
    return step.state, step.state.incidents[0].incident_id


def test_unknown_incident_rejected() -> None:
    s, _ = alert_state()
    a = action(UUID(int=999), "acknowledge")
    step = reduce(s, a)
    assert step.decisions == (
        ActionRejected(a.event_id, "unknown_incident", "R-010", 1, (a.event_id,)),
    )
    assert step.state.incidents == s.incidents


def test_driver_needs_matching_session() -> None:
    s, inc = alert_state()
    no_session = reduce(s, action(inc, "acknowledge", actor="driver", channel="local"))
    assert isinstance(no_session.decisions[0], ActionRejected)
    assert no_session.decisions[0].reason == "driver_session_mismatch"
    s2 = run(s, auth(at=1)).state
    other = reduce(
        s2, action(inc, "acknowledge", 2, "driver", channel="local", session=UUID(int=5))
    )
    rejected = other.decisions[0]
    assert isinstance(rejected, ActionRejected)
    assert (rejected.reason, rejected.rule_id) == ("driver_session_mismatch", "R-010")
    ok = reduce(s2, action(inc, "request_recovery", 2, "driver", channel="local"))
    [upd] = ok.decisions
    assert isinstance(upd, IncidentUpdated)
    assert upd.incident.status is IncidentStatus.acknowledged
    assert upd.rule_id == "R-010"
    assert ok.state.security is SecurityState.ALERT


def test_driver_can_never_close() -> None:
    s, inc = alert_state()
    s = run(s, auth(at=1)).state
    for channel in ("local", "remote_signed"):
        step = reduce(s, action(inc, "close", 2, "driver", channel=channel))
        assert step.decisions[0].reason == "not_authorized"  # type: ignore[union-attr]
        assert step.state.security is SecurityState.ALERT


def test_operator_close_needs_remote_signed() -> None:
    s, inc = alert_state()
    step = reduce(s, action(inc, "close", channel="local"))
    assert step.decisions[0].reason == "not_authorized"  # type: ignore[union-attr]


def test_close_twice_and_r008() -> None:
    s, inc = alert_state()
    c1 = action(inc, "close", 10)
    step = reduce(s, c1)
    assert changes(step) == [("ALERT", "RECOVERY", "R-007")]
    assert step.state.incidents[0].status is IncidentStatus.recovery
    assert step.state.incidents[0].close_action_id == c1.event_id
    ack = reduce(step.state, action(inc, "acknowledge", 11))
    assert ack.decisions[0].reason == "incident_not_open"  # type: ignore[union-attr]
    c2 = action(inc, "close", 12)
    step2 = reduce(step.state, c2)
    assert changes(step2) == [("RECOVERY", "NORMAL", "R-008")]
    upd = next(d for d in step2.decisions if isinstance(d, IncidentUpdated))
    assert upd.incident.status is IncidentStatus.closed
    assert upd.action_event_id == c2.event_id
    again = reduce(step2.state, action(inc, "close", 13))
    assert again.decisions[0].reason == "incident_not_open"  # type: ignore[union-attr]


def test_close_closed_incident_rejected() -> None:
    s, inc = alert_state()
    s = run(s, action(inc, "close", 1), action(inc, "close", 2)).state
    assert s.incidents == ()
    assert s.closed_ids == (inc,)
    step = reduce(s, action(inc, "close", 3))
    assert step.decisions[0].reason == "incident_not_open"  # type: ignore[union-attr]
    assert step.decisions[0].rule_id == "R-007"  # type: ignore[union-attr]
    ack = reduce(s, action(inc, "acknowledge", 3))
    assert ack.decisions[0].reason == "incident_not_open"  # type: ignore[union-attr]
    assert (ack.state.incidents, ack.state.closed_ids) == (s.incidents, s.closed_ids)


def test_closed_registry_is_bounded() -> None:
    s = start()
    first: UUID | None = None
    for n in range(CLOSED_LIMIT + 1):
        s = run(s, door(at=n * 10)).state
        inc = s.incidents[0].incident_id
        first = first or inc
        s = run(s, action(inc, "close", n * 10 + 1), action(inc, "close", n * 10 + 2)).state
    assert len(s.closed_ids) == CLOSED_LIMIT
    assert first not in s.closed_ids
    old = reduce(s, action(first, "close", 10_000))
    assert old.decisions[0].reason == "unknown_incident"  # type: ignore[union-attr]


def test_same_close_twice_is_not_the_second_close() -> None:
    s, inc = alert_state()
    c1 = action(inc, "close", 1)
    s = reduce(s, c1).state
    step = reduce(s, c1)
    assert step.decisions == (
        ActionRejected(c1.event_id, "duplicate_action", "R-008", 1, (c1.event_id,)),
    )
    assert step.state.security is SecurityState.RECOVERY


def test_r009_recovery_timeout() -> None:
    s, inc = alert_state()
    c1 = action(inc, "close", 10)
    s = reduce(s, c1).state
    assert run(s, motion(False, at=10 + 1799)).state.security is SecurityState.RECOVERY
    step = run(s, motion(False, at=10 + 1800))
    assert changes(step) == [("RECOVERY", "NORMAL", "R-009")]
    upd = next(d for d in step.decisions if isinstance(d, IncidentUpdated))
    assert upd.incident.status is IncidentStatus.closed
    assert upd.action_event_id == c1.event_id
    assert step.state.recovery_since is None


def test_recovery_timer_restarts_with_new_evidence() -> None:
    s, inc = alert_state()
    s = reduce(s, action(inc, "close", 10)).state
    s = run(
        s,
        motion(False, at=1000),
        ev("power.main_restored", {"main_voltage_mv": 1, "backup_soc_pct": 1}, 1001),
    ).state
    tam = run(s, tamper(at=1500))
    assert tam.state.security is SecurityState.RECOVERY
    assert run(tam.state, motion(False, at=1810)).state.security is SecurityState.RECOVERY
    assert run(tam.state, motion(False, at=1500 + 1800)).state.security is SecurityState.NORMAL


def test_new_alert_during_recovery_and_close_all() -> None:
    s, inc = alert_state()
    s = reduce(s, action(inc, "close", 10)).state
    step = run(s, power(at=20))
    assert changes(step, Dimension.security) == [("RECOVERY", "ALERT", "R-005")]
    assert step.state.recovery_since is None
    new = next(i for i in step.state.incidents if i.kind == "power_cut")
    # El primero sigue en recovery: el segundo cierre de ese no baja a NORMAL.
    two = reduce(step.state, action(inc, "close", 30))
    assert two.state.security is SecurityState.ALERT
    three = run(two.state, action(new.incident_id, "close", 40))
    assert three.state.security is SecurityState.RECOVERY


def test_two_open_incidents_need_both_closes() -> None:
    step = run(start(), door(), power(at=1))
    kinds = {i.kind: i.incident_id for i in step.state.incidents}
    one = reduce(step.state, action(kinds["unauthorized_entry"], "close", 2))
    assert one.state.security is SecurityState.ALERT
    both = reduce(one.state, action(kinds["power_cut"], "close", 3))
    assert both.state.security is SecurityState.RECOVERY


def test_recovery_timeout_with_partially_closed() -> None:
    step = run(start(), door(), power(at=1))
    kinds = {i.kind: i.incident_id for i in step.state.incidents}
    s = run(
        step.state,
        action(kinds["unauthorized_entry"], "close", 2),
        action(kinds["power_cut"], "close", 3),
        action(kinds["power_cut"], "close", 4),
    ).state
    assert s.security is SecurityState.RECOVERY
    end = run(s, motion(False, at=4000))
    closes = [d for d in end.decisions if isinstance(d, IncidentUpdated)]
    assert len(closes) == 1
    assert end.state.security is SecurityState.NORMAL


def test_operator_ack() -> None:
    s, inc = alert_state()
    step = reduce(s, action(inc, "acknowledge", channel="local"))
    assert step.state.incidents[0].status is IncidentStatus.acknowledged


# ------------------------------------------------------------------- límites e internos


def test_source_lists_are_capped() -> None:
    s = start()
    events = [door(at=i * 0.01) for i in range(300)]
    step = run(s, *events)
    assert len(step.state.incidents[0].source_event_ids) == 256
    assert len(step.state.evidence) <= 256
    fails = run(start(parked=False, driver=True), *[failed(at=i * 0.01) for i in range(300)])
    assert len(fails.state.identity_failures) == 256


def test_forbidden_transition_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    run_ = reducer._Run(start(), door(), RuleConfig())
    with pytest.raises(TransitionForbiddenError):
        run_.set_dimension(Dimension.security, SecurityState.RECOVERY, "R-001", [UUID(int=1)])
    run_.set_dimension(Dimension.security, SecurityState.NORMAL, "R-001", [UUID(int=1)])
    assert run_.decisions == []


@pytest.mark.parametrize("listed", ["enc-2", ["enc-2", 3]])
def test_aggregated_tamper_sensor_ids_must_be_texts(listed: object) -> None:
    payload = {"sensor_id": "enc-1", "kind": "wire_cut", "aggregate": {"sensor_ids": listed}}
    with pytest.raises(TypeError, match="sensor_ids"):
        reduce(start(), ev("tamper.detected", payload, 0))


def test_saturating_add_caps_at_end_of_time() -> None:
    from guardian_domain.state import END_OF_TIME, saturating_add

    assert saturating_add(T0, timedelta(seconds=1)) == T0 + timedelta(seconds=1)
    assert saturating_add(END_OF_TIME, timedelta(seconds=1)) == END_OF_TIME


def test_tamper_from_stuck_sensor_is_not_evidence() -> None:
    s = start(parked=False, driver=True)
    s = run(s, door(at=0, sensor="x-1"), motion(True, at=200)).state
    assert s.sensor("x-1") is SensorStatus.STUCK
    step = run(s, tamper(at=201, sensor="x-1"))
    assert step.decisions == ()
    assert step.state.security is SecurityState.NORMAL


def test_reopened_window_never_extends_and_expired_reopen_is_dropped() -> None:
    wid = "00000000-0000-4000-8000-00000000aa01"

    def opened_window(at: float, expires: str) -> InputEvent:
        payload = {
            "window_id": wid,
            "authorized_by": "opr-" + "e" * 32,
            "expires_at": expires,
            "reason": "repair",
        }
        return ev("maintenance.window_opened", payload, at)

    s = run(start(), opened_window(0, "2027-01-01T00:00:00Z")).state
    first = s.maintenance[0].until
    s = run(s, opened_window(11 * 3600, "2027-01-01T00:00:00Z")).state
    assert s.maintenance[0].until == first
    # Reabrirla con un vencimiento ya pasado la quita.
    s = run(s, opened_window(11 * 3600 + 1, "2026-01-01T00:00:00Z")).state
    assert s.maintenance == ()


def test_fault_cap_evicts_the_oldest_and_its_open_door() -> None:
    from guardian_domain.state import STATE_COLLECTION_LIMIT

    s = run(start(parked=False, driver=True), door(at=0, sensor="z-old")).state
    s = run(s, motion(True, at=200)).state
    assert s.fault_order == ("z-old",)
    for i in range(STATE_COLLECTION_LIMIT):
        s = run(s, door(at=300 + i, sensor=f"b-{i:02d}")).state
    s = run(s, motion(True, at=1000)).state
    assert len(s.sensors) == STATE_COLLECTION_LIMIT
    assert s.sensor("z-old") is SensorStatus.OK
    assert all(d.sensor_id != "z-old" for d in s.doors_open)
    again = run(s, motion(True, at=1100))
    assert not any(isinstance(d, SensorFaultDetected) for d in again.decisions)


def test_close_consumes_only_identity_failures_that_formed_evidence() -> None:
    """R-007 consume los fallos que formaron evidencia, no los posteriores bajo el
    umbral (V0010-03, V2-0010-01)."""
    s, inc = alert_state()
    below = run(s, failed(at=5), failed(at=6)).state
    kept = reduce(below, action(inc, "close", 10)).state
    assert kept.security is SecurityState.RECOVERY
    assert [f.at for f in kept.identity_failures] == [T0 + timedelta(seconds=n) for n in (5, 6)]
    formed = run(below, failed(at=7)).state
    assert any(e.key == ("identity",) for e in formed.evidence)
    after = reduce(formed, action(inc, "close", 10)).state
    assert after.security is SecurityState.RECOVERY
    assert after.identity_failures == ()


def test_fault_cap_drops_the_open_door_of_an_evicted_sensor_reopened_late() -> None:
    """El tope de fallas saca la puerta del sensor descartado aunque esté al final de
    ``doors_open`` (V3-0010-02: llevado a los unitarios, que son los que corre mutmut)."""
    from guardian_domain.state import STATE_COLLECTION_LIMIT

    others = [f"b{i:02d}" for i in range(STATE_COLLECTION_LIMIT - 1)]
    events = [door(0, "x")]
    events += [door(50 + i, sensor) for i, sensor in enumerate(others)]
    events += [door(90, "x"), motion(True, 125), motion(True, 300), door(301, "c")]
    events += [motion(True, 430)]
    s = run(start(parked=False, driver=True), *events).state
    assert "x" not in s.fault_order
    assert {d.sensor_id for d in s.doors_open} == {*others[1:], "c"}
    step = reduce(s, motion(True, 440))
    assert not any(isinstance(d, SensorFaultDetected) for d in step.decisions)


def _link(kind: str, at: float) -> InputEvent:
    return ev(kind, {"link": "cellular", "signal_dbm": None}, at=at)


def test_a_very_late_link_event_does_not_hide_a_newer_loss() -> None:
    # V0011-02: el último no está adelantado al reloj de reglas, así que manda aunque el
    # atrasado lo sea por más de LINK_REORDER_WINDOW.
    s = run(start(), ev("ignition.changed", {"ignition_on": True}, at=1000)).state
    s = run(
        s, _link("connectivity.cellular_lost", 1000), _link("connectivity.restored", 1000 - 301)
    ).state
    assert s.lost_links == ("cellular",)


def test_a_link_event_ahead_of_the_clock_rules_only_inside_the_window() -> None:
    # ADV-0011-06, -54: el reloj de reglas sigue en T0; un `restored` adelantado no tapa
    # una pérdida más vieja por más de la ventana, y sí una que cabe en ella.
    ahead = run(start(), _link("connectivity.restored", 1000))
    inside = run(ahead.state, _link("connectivity.cellular_lost", 1000 - 300))
    assert inside.state.lost_links == ()
    assert inside.decisions == ()
    outside = run(ahead.state, _link("connectivity.cellular_lost", 1000 - 301))
    assert outside.state.lost_links == ("cellular",)
    # Al borde: adelantado justo la ventana todavía manda.
    edge = run(start(), _link("connectivity.restored", 300))
    assert run(edge.state, _link("connectivity.cellular_lost", 0)).state.lost_links == ()


def test_link_events_near_the_datetime_bounds_do_not_overflow() -> None:
    # Revisión automática del PR #11: sin OverflowError cerca del año 1 o del 9999.
    from datetime import datetime as dt

    def at(when: datetime, kind: str) -> InputEvent:
        n = next(_ids)
        payload = {"link": "gnss", "signal_dbm": None}
        return InputEvent(UUID(int=n), kind, n, when, "simulation", payload)

    early = dt(1, 1, 1, 0, 1, tzinfo=UTC)
    s = run(start(), at(early, "connectivity.restored"))
    s = run(s.state, at(early - timedelta(minutes=1), "connectivity.gnss_lost"))
    assert s.state.lost_links == ()
    late = dt(9999, 12, 31, 23, 59, tzinfo=UTC)
    s = run(start(), ev("ignition.changed", {"ignition_on": True}, at=0))
    s = run(
        s.state,
        InputEvent(
            UUID(int=next(_ids)), "ignition.changed", 0, late, "simulation", {"ignition_on": True}
        ),
    )
    s = run(
        s.state,
        at(late, "connectivity.restored"),
        at(late - timedelta(hours=1), "connectivity.gnss_lost"),
    )
    assert s.state.lost_links == ()


def test_saturating_sub_floors_at_start_of_time() -> None:
    from guardian_domain.state import START_OF_TIME, saturating_sub

    assert saturating_sub(T0, timedelta(seconds=1)) == T0 - timedelta(seconds=1)
    assert saturating_sub(START_OF_TIME, timedelta(seconds=1)) == START_OF_TIME


def test_maintenance_cap_near_year_1_does_not_overflow() -> None:
    # V8-0011-01: el tope acumulado de mantenimiento resta 24 h al reloj de reglas.
    from datetime import datetime as dt

    from guardian_domain.state import START_OF_TIME

    def opened(n: int, when: datetime, expires: str) -> InputEvent:
        payload = {
            "window_id": f"00000000-0000-4000-8000-0000000{n:05d}",
            "authorized_by": "opr-" + "f" * 32,
            "expires_at": expires,
            "reason": "repair",
        }
        return InputEvent(
            UUID(int=next(_ids)), "maintenance.window_opened", n, when, "simulation", payload
        )

    y1 = dt(1, 1, 1, tzinfo=UTC)
    s = GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=START_OF_TIME,
    )
    s = run(s, opened(1, y1 + timedelta(hours=1), "0001-01-01T09:00:00Z")).state
    s = run(s, opened(2, y1 + timedelta(hours=10), "0001-01-01T20:00:00Z")).state
    total = sum((g.until - g.start for g in s.maintenance_grants), timedelta(0))
    # La primera ya venció; la segunda se recorta a lo que queda del tope de 12 h en 24 h.
    assert [w.until for w in s.maintenance] == [y1 + timedelta(hours=14)]
    assert total == timedelta(hours=12)
