"""Especificación de las reglas de seguridad R-001 a R-006 y de la evidencia independiente.

Fuente: SPRINT-03-PLAN §4.3 (`reduce`, decisiones, causas), §4.4 (tabla de reglas,
"desatendido", evidencia independiente y sus claves, comportamiento en RECOVERY, ALERT e
INCIDENT, contexto) y ADR-0010 reglas 1 a 4.

Contexto de cada test: estado inicial `NORMAL/ONLINE/MAIN/HEALTHY` y el contexto que se
indica (`parked`, `driver` = conductor autenticado por contexto, `maintenance`). Los
instantes son segundos desde la época virtual; los márgenes contra cada plazo son de al
menos 1 s para no depender de si el borde es inclusivo (ver S3-07).

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

# isort: split
from guardian_domain.reducer import IncidentOpened, IncidentUpdated, StateChanged
from guardian_domain.rules import RULES, RuleConfig
from guardian_domain.state import Dimension, IncidentStatus, SecurityState

pytestmark = pytest.mark.spec

N, SU, AL, IN, RE = (
    SecurityState.NORMAL,
    SecurityState.SUSPICIOUS,
    SecurityState.ALERT,
    SecurityState.INCIDENT,
    SecurityState.RECOVERY,
)
ALL_CONTEXTS = [
    {"parked": p, "maintenance": m, "driver": d}
    for p in (False, True)
    for m in (False, True)
    for d in (False, True)
]


def _security_changes(rk: SimpleNamespace, steps: Any) -> list[tuple[Any, Any, str]]:
    return [(c[1], c[2], c[3]) for c in rk.changes(steps, Dimension.security)]


def _ids(events: list[Any]) -> tuple[UUID, ...]:
    return tuple(e.event_id for e in events)


def _assert_decision_trace(decision: Any, *events: Any) -> None:
    assert decision.cause_event_ids == _ids(list(events))
    assert decision.rule_version == RULES[decision.rule_id].version


# ---------------------------------------------------------------------------
# R-001: pánico en cualquier estado y contexto
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ctx", ALL_CONTEXTS, ids=str)
def test_r001_panic_goes_to_incident_in_every_context(
    rk: SimpleNamespace, ctx: dict[str, bool]
) -> None:
    feed = rk.feed()
    panic = feed.ev("panic.pressed", 10)
    final, steps = rk.run([panic], rk.initial(**ctx))
    assert final.security == IN
    (change,) = rk.of(steps[0].decisions, StateChanged)
    assert (change.dimension, change.from_state, change.to_state, change.rule_id) == (
        Dimension.security,
        N,
        IN,
        "R-001",
    )
    _assert_decision_trace(change, panic)
    (opened,) = rk.of(steps[0].decisions, IncidentOpened)
    incident = opened.incident
    assert incident.kind == "panic"
    assert incident.severity == "critical"
    assert incident.status == IncidentStatus.open
    assert incident.security_state == IN
    assert incident.rule_id == "R-001"
    assert incident.source_event_ids == (panic.event_id,)
    assert incident.close_action_id is None
    assert opened.cause_event_ids == incident.source_event_ids
    assert final.incidents == (incident,)


@pytest.mark.parametrize("moving", [True, False])
def test_r001_panic_while_moving_or_stopped(rk: SimpleNamespace, moving: bool) -> None:
    feed = rk.feed()
    events = [feed.ev("motion.changed", 0, moving=moving, speed_kph=60 if moving else 0)]
    events.append(feed.ev("panic.pressed", 5, mode="audible"))
    final, _ = rk.run(events, rk.initial(driver=True))
    assert final.security == IN


def test_r001_second_panic_updates_the_open_panic_incident(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    first = feed.ev("panic.pressed", 10)
    second = feed.ev("panic.pressed", 20, input_id="panic-sleeper")
    final, steps = rk.run([first, second])
    assert final.security == IN
    assert len(rk.opened(steps)) == 1
    assert rk.of(steps[1].decisions, StateChanged) == []
    (updated,) = rk.of(steps[1].decisions, IncidentUpdated)
    assert updated.incident.kind == "panic"
    assert updated.incident.source_event_ids == (first.event_id, second.event_id)
    assert updated.incident.status == IncidentStatus.open
    assert updated.rule_id == "R-001"
    assert updated.action_event_id is None
    assert second.event_id in updated.cause_event_ids
    assert len(final.incidents) == 1


def test_r001_panic_in_alert_raises_to_incident_and_opens_a_panic_incident(
    rk: SimpleNamespace,
) -> None:
    feed = rk.feed()
    door = feed.ev("door.opened", 10)
    panic = feed.ev("panic.pressed", 20)
    final, steps = rk.run([door, panic], rk.initial(parked=True))
    assert _security_changes(rk, steps) == [(N, AL, "R-002"), (AL, IN, "R-001")]
    assert sorted(i.kind for i in rk.opened(steps)) == ["panic", "unauthorized_entry"]
    assert final.security == IN


def test_r001_panic_on_acknowledged_panic_updates_it(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("panic.pressed", 10)]
    _, steps = rk.run(events)
    (incident,) = rk.opened(steps)
    events += [feed.operator(20, incident.incident_id, "acknowledge")]
    events += [feed.ev("panic.pressed", 30)]
    final, steps = rk.run(events)
    assert len(rk.opened(steps)) == 1
    latest = rk.latest(steps)[incident.incident_id]
    assert latest.source_event_ids == (events[0].event_id, events[2].event_id)
    # AMBIGÜEDAD S3-12: no se dice si la fuente nueva devuelve el incidente a `open`.
    assert latest.status in (IncidentStatus.open, IncidentStatus.acknowledged)
    assert final.security == IN


def test_r001_source_list_never_exceeds_256_nor_repeats(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3-08: no se dice qué pasa con la fuente 257; se fija el tope y nada más."""
    feed = rk.feed()
    events = [feed.ev("panic.pressed", i) for i in range(300)]
    final, steps = rk.run(events)
    for incident in rk.latest(steps).values():
        assert 1 <= len(incident.source_event_ids) <= 256
        assert len(set(incident.source_event_ids)) == len(incident.source_event_ids)
    assert final.security == IN


# ---------------------------------------------------------------------------
# R-002: puerta abierta desatendida
# ---------------------------------------------------------------------------


def test_r002_door_unattended_goes_to_alert(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    door = feed.ev("door.opened", 10, door="cargo", sensor_id="door-cargo-1")
    final, steps = rk.run([door], rk.initial(parked=True))
    assert final.security == AL
    (change,) = rk.of(steps[0].decisions, StateChanged)
    assert (change.from_state, change.to_state, change.rule_id) == (N, AL, "R-002")
    _assert_decision_trace(change, door)
    (incident,) = rk.opened(steps)
    assert (incident.kind, incident.severity, incident.status) == (
        "unauthorized_entry",
        "high",
        IncidentStatus.open,
    )
    assert incident.security_state == AL
    assert incident.rule_id == "R-002"
    assert incident.source_event_ids == (door.event_id,)


def test_r002_unattended_after_motion_stops(rk: SimpleNamespace) -> None:
    """Estacionado sale del último `motion.changed` con `moving: false`."""
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=40),
        feed.ev("motion.changed", 60, moving=False, speed_kph=0),
        feed.ev("door.opened", 70),
    ]
    final, _ = rk.run(events, rk.initial(parked=False))
    assert final.security == AL


@pytest.mark.parametrize(
    ("ctx", "prefix"),
    [
        ({"parked": False}, []),
        ({"parked": True, "driver": True}, []),
        ({"parked": True, "maintenance": True}, []),
        ({"parked": True}, [("motion.changed", {"moving": True, "speed_kph": 30})]),
        ({"parked": True}, [("identity.authenticated", {})]),
    ],
    ids=["moving", "driver-context", "maintenance-context", "motion-moving", "login"],
)
def test_r002_door_not_unattended_is_not_even_evidence(
    rk: SimpleNamespace, ctx: dict[str, bool], prefix: list[tuple[str, dict[str, Any]]]
) -> None:
    """Puerta abierta atendida: ni ALERT ni SUSPICIOUS (no es evidencia, ADR-0010 regla 2)."""
    feed = rk.feed()
    events = [feed.ev(t, 0, **p) for t, p in prefix]
    events.append(feed.ev("door.opened", 10))
    final, steps = rk.run(events, rk.initial(**ctx))
    assert final.security == N
    assert rk.opened(steps) == []
    assert _security_changes(rk, steps) == []


def test_r002_second_door_updates_the_open_unauthorized_entry(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    first = feed.ev("door.opened", 10, sensor_id="door-driver")
    second = feed.ev("door.opened", 20, door="cargo", sensor_id="door-cargo-1")
    final, steps = rk.run([first, second], rk.initial(parked=True))
    assert final.security == AL
    assert len(rk.opened(steps)) == 1
    (updated,) = rk.of(steps[1].decisions, IncidentUpdated)
    assert updated.incident.kind == "unauthorized_entry"
    assert updated.incident.source_event_ids == (first.event_id, second.event_id)
    assert _security_changes(rk, steps[1:]) == []


def test_r002_in_incident_opens_unauthorized_entry_without_lowering(rk: SimpleNamespace) -> None:
    """En INCIDENT la seguridad solo sube: la puerta abre otra clase y se queda en INCIDENT."""
    feed = rk.feed()
    events = [feed.ev("panic.pressed", 10), feed.ev("door.opened", 20)]
    final, steps = rk.run(events, rk.initial(parked=True))
    assert final.security == IN
    assert _security_changes(rk, steps[1:]) == []
    assert sorted(i.kind for i in rk.opened(steps)) == ["panic", "unauthorized_entry"]
    assert len(final.incidents) == 2


# ---------------------------------------------------------------------------
# Sesión del conductor y ventana de mantenimiento: vencimientos
# ---------------------------------------------------------------------------


def test_context_driver_session_expires_after_driver_session_s(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    start = rk.initial(parked=True, driver=True)
    early = rk.run([feed.ev("door.opened", 28800 - 1)], start)[0]
    late = rk.run([rk.feed(1).ev("door.opened", 28800 + 1)], start)[0]
    assert early.security == N
    assert late.security == AL


def test_login_session_lasts_driver_session_s_from_its_time(rk: SimpleNamespace) -> None:
    config = RuleConfig(driver_session_s=600)
    start = rk.initial(parked=True)
    for door_at, expected in ((100 + 599, N), (100 + 601, AL)):
        feed = rk.feed()
        events = [feed.login(100), feed.ev("door.opened", door_at)]
        assert rk.run(events, start, config)[0].security == expected


def test_context_session_uses_the_default_driver_session(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3-01: `initial` no recibe config; se fija que la sesión del contexto
    vence con `DEFAULT_CONFIG.driver_session_s` aunque `reduce` reciba otra config.
    Aquí solo se exige con la config por defecto; con otra config no se fija nada."""
    feed = rk.feed()
    final, _ = rk.run([feed.ev("door.opened", 3600)], rk.initial(parked=True, driver=True))
    assert final.security == N


def test_maintenance_window_suppresses_and_closing_it_restores(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    window = str(rk.session_uuid(77))
    events = [
        feed.ev(
            "maintenance.window_opened",
            0,
            window_id=window,
            expires_at="2026-01-01T02:00:00Z",
        ),
        feed.ev("door.opened", 60),
        feed.ev("maintenance.window_closed", 120, window_id=window, reason="closed_by_operator"),
    ]
    mid, steps = rk.run(events, rk.initial(parked=True))
    assert rk.security_trail(rk.initial(), steps) == [N, N, N, N]
    events.append(feed.ev("door.opened", 130))
    final, _ = rk.run(events, rk.initial(parked=True))
    assert mid.security == N
    assert final.security == AL


def test_maintenance_window_closed_with_another_id_does_not_close_it(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev(
            "maintenance.window_opened",
            0,
            window_id=str(rk.session_uuid(77)),
            expires_at="2026-01-01T02:00:00Z",
        ),
        feed.ev("maintenance.window_closed", 10, window_id=str(rk.session_uuid(78))),
        feed.ev("door.opened", 20),
    ]
    assert rk.run(events, rk.initial(parked=True))[0].security == N


@pytest.mark.parametrize(("door_at", "expected"), [(3599, N), (3601, AL)])
def test_maintenance_window_expires_at_expires_at(
    rk: SimpleNamespace, door_at: int, expected: SecurityState
) -> None:
    feed = rk.feed()
    events = [
        feed.ev(
            "maintenance.window_opened",
            0,
            window_id=str(rk.session_uuid(77)),
            expires_at="2026-01-01T01:00:00Z",
        ),
        feed.ev("door.opened", door_at),
    ]
    assert rk.run(events, rk.initial(parked=True))[0].security == expected


@pytest.mark.parametrize(
    ("max_s", "door_at", "expected"),
    [(43200, 43200 - 1, N), (43200, 43200 + 1, AL), (3600, 3599, N), (3600, 3601, AL)],
)
def test_maintenance_window_is_capped_by_maintenance_max_s(
    rk: SimpleNamespace, max_s: int, door_at: int, expected: SecurityState
) -> None:
    """`expires_at` a 48 h: la ventana dura `min(expires_at, t + maintenance_max_s)`."""
    feed = rk.feed()
    events = [
        feed.ev(
            "maintenance.window_opened",
            0,
            window_id=str(rk.session_uuid(77)),
            expires_at="2026-01-03T00:00:00Z",
        ),
        feed.ev("door.opened", door_at),
    ]
    config = RuleConfig(maintenance_max_s=max_s)
    assert rk.run(events, rk.initial(parked=True), config)[0].security == expected


@pytest.mark.parametrize(("door_at", "expected"), [(43200 - 1, N), (43200 + 1, AL)])
def test_context_maintenance_window_lasts_twelve_hours(
    rk: SimpleNamespace, door_at: int, expected: SecurityState
) -> None:
    feed = rk.feed()
    start = rk.initial(parked=True, maintenance=True)
    assert rk.run([feed.ev("door.opened", door_at)], start)[0].security == expected


def test_context_maintenance_window_cannot_be_closed_by_id(rk: SimpleNamespace) -> None:
    """La ventana del contexto no tiene `window_id`: ningún `window_closed` la cierra."""
    feed = rk.feed()
    events = [
        feed.ev("maintenance.window_closed", 10, window_id=str(rk.session_uuid(77))),
        feed.ev("door.opened", 20),
    ]
    start = rk.initial(parked=True, maintenance=True)
    assert rk.run(events, start)[0].security == N


def test_maintenance_window_already_expired_does_not_suppress(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3-09: `expires_at` anterior a `t`; se fija que la ventana ya venció."""
    feed = rk.feed()
    events = [
        feed.ev("ignition.changed", 7200),
        feed.ev(
            "maintenance.window_opened",
            7200,
            window_id=str(rk.session_uuid(77)),
            expires_at="2026-01-01T01:00:00Z",
        ),
        feed.ev("door.opened", 7210),
    ]
    assert rk.run(events, rk.initial(parked=True))[0].security == AL


# ---------------------------------------------------------------------------
# R-003: primera evidencia vigente desde NORMAL
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("event_type", "ctx"),
    [
        ("tamper.detected", {}),
        ("tamper.detected", {"parked": True, "driver": True}),
        ("power.main_lost", {"driver": True}),
        ("power.main_lost", {"parked": False}),
        ("power.main_lost", {"parked": True, "maintenance": True}),
    ],
    ids=["tamper", "tamper-attended", "power-driver", "power-moving", "power-maintenance"],
)
def test_r003_first_evidence_goes_to_suspicious(
    rk: SimpleNamespace, event_type: str, ctx: dict[str, bool]
) -> None:
    feed = rk.feed()
    event = feed.ev(event_type, 10)
    final, steps = rk.run([event], rk.initial(**ctx))
    assert final.security == SU
    (change,) = [
        d for d in steps[0].decisions if isinstance(d, StateChanged) and d.dimension == "security"
    ]
    assert (change.from_state, change.to_state, change.rule_id) == (N, SU, "R-003")
    _assert_decision_trace(change, event)
    assert rk.opened(steps) == []


def test_r003_tamper_camera_occluded_counts(rk: SimpleNamespace) -> None:
    """En el PR A ningún sensor llega a `MISSING` (no hay disparo): `camera_occluded` cuenta.

    AMBIGÜEDAD S3-10: la exclusión de `camera_occluded` con el sensor `MISSING` no es
    alcanzable en el PR A (MISSING llega con las señales del PR B).
    """
    feed = rk.feed()
    event = feed.ev(
        "tamper.detected", 10, source="camera", sensor_id="cam-cabin", kind="camera_occluded"
    )
    assert rk.run([event])[0].security == SU


NOT_EVIDENCE: list[tuple[str, dict[str, Any]]] = [
    ("door.closed", {}),
    ("identity.authenticated", {}),
    ("power.main_restored", {}),
    ("power.low_battery", {}),
    ("connectivity.cellular_lost", {}),
    ("connectivity.gnss_lost", {"link": "gnss"}),
    ("connectivity.restored", {}),
    ("motion.changed", {}),
    ("ignition.changed", {}),
    ("camera.person_detected", {"confidence": 1.0}),
    ("config.applied", {}),
    (
        "maintenance.window_opened",
        {"window_id": "00000000-0000-4000-8000-000000000777"},
    ),
    ("maintenance.window_closed", {}),
]


@pytest.mark.parametrize(("event_type", "payload"), NOT_EVIDENCE, ids=[t for t, _ in NOT_EVIDENCE])
@pytest.mark.parametrize("ctx", [{"parked": True}, {"parked": False, "driver": True}], ids=str)
def test_r003_non_evidence_keeps_normal(
    rk: SimpleNamespace, event_type: str, payload: dict[str, Any], ctx: dict[str, bool]
) -> None:
    feed = rk.feed()
    events = [feed.ev(event_type, 10, **payload) for _ in range(3)]
    final, steps = rk.run(events, rk.initial(**ctx))
    assert final.security == N
    assert _security_changes(rk, steps) == []
    assert rk.opened(steps) == []


# ---------------------------------------------------------------------------
# Evidencia independiente: claves, ventana y umbral de identity.failed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [
        ("tamper.detected", {"sensor_id": "tamper-a"}),
        ("power.main_lost", {}),
    ],
)
def test_same_key_is_a_single_evidence(
    rk: SimpleNamespace, event_type: str, payload: dict[str, Any]
) -> None:
    feed = rk.feed()
    events = [feed.ev(event_type, 10, **payload), feed.ev(event_type, 20, **payload)]
    final, steps = rk.run(events, rk.initial(driver=True))
    assert final.security == SU
    assert _security_changes(rk, steps) == [(N, SU, "R-003")]


def test_tamper_of_another_kind_same_sensor_is_the_same_key(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("tamper.detected", 10, sensor_id="tamper-a", kind="enclosure_open"),
        feed.ev("tamper.detected", 20, sensor_id="tamper-a", kind="wire_cut"),
    ]
    assert rk.run(events)[0].security == SU


def test_r004_two_tamper_sensors_go_to_alert_with_both_sources(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    first = feed.ev("tamper.detected", 10, sensor_id="tamper-a")
    second = feed.ev("tamper.detected", 20, sensor_id="tamper-b", kind="wire_cut")
    final, steps = rk.run([first, second])
    assert _security_changes(rk, steps) == [(N, SU, "R-003"), (SU, AL, "R-004")]
    (incident,) = rk.opened(steps)
    assert (incident.kind, incident.severity, incident.rule_id) == ("tamper", "high", "R-004")
    assert incident.security_state == AL
    assert incident.source_event_ids == (first.event_id, second.event_id)
    assert final.security == AL


@pytest.mark.parametrize(
    ("first", "second", "kind"),
    [
        (("tamper.detected", {}), ("power.main_lost", {}), "tamper"),
        (("power.main_lost", {}), ("tamper.detected", {}), "tamper"),
        (("identity.failed", {"aggregate": True}), ("power.main_lost", {}), "power_cut"),
        (("power.main_lost", {}), ("identity.failed", {"aggregate": True}), "power_cut"),
        (("identity.failed", {"aggregate": True}), ("tamper.detected", {}), "tamper"),
    ],
    ids=["tamper-power", "power-tamper", "identity-power", "power-identity", "identity-tamper"],
)
def test_r004_class_is_the_highest_priority_among_the_evidences(
    rk: SimpleNamespace,
    first: tuple[str, dict[str, Any]],
    second: tuple[str, dict[str, Any]],
    kind: str,
) -> None:
    """`tamper` > `power_cut` > `unauthorized_entry`; con el conductor presente R-005 no
    aplica y el corte solo es evidencia."""
    feed = rk.feed()
    events = [_evidence(rk, feed, *first, t=10), _evidence(rk, feed, *second, t=20)]
    final, steps = rk.run(events, rk.initial(driver=True))
    assert final.security == AL
    (incident,) = rk.opened(steps)
    assert incident.kind == kind
    assert incident.rule_id == "R-004"
    assert events[0].event_id in incident.source_event_ids
    assert events[1].event_id in incident.source_event_ids
    assert set(incident.source_event_ids) <= {e.event_id for e in events}


def _evidence(
    rk: SimpleNamespace, feed: Any, event_type: str, opts: dict[str, Any], *, t: float
) -> Any:
    if event_type == "identity.failed" and opts.get("aggregate"):
        return feed.ev("identity.failed", t, aggregate=_aggregate(3, t))
    return feed.ev(event_type, t)


def _aggregate(count: int, t: float) -> dict[str, Any]:
    stamp = f"2026-01-01T00:{int(t) // 60:02d}:{int(t) % 60:02d}Z"
    return {
        "count": count,
        "first_occurred_at": stamp,
        "last_occurred_at": stamp,
        "window_started_at": stamp,
        "window_s": 600,
    }


def test_r004_evidence_outside_the_window_is_not_a_second_one(rk: SimpleNamespace) -> None:
    """Con la primera vencida, la segunda es otra vez la primera: R-006 y luego R-003."""
    feed = rk.feed()
    events = [
        feed.ev("tamper.detected", 10, sensor_id="tamper-a"),
        feed.ev("tamper.detected", 10 + 601, sensor_id="tamper-b"),
    ]
    final, steps = rk.run(events)
    assert final.security == SU
    assert _security_changes(rk, steps) == [(N, SU, "R-003"), (SU, N, "R-006"), (N, SU, "R-003")]
    # Las dos transiciones del segundo evento: primero el vencimiento, después el evento.
    step = steps[1]
    first_change, second_change = rk.of(step.decisions, StateChanged)
    assert first_change.rule_id == "R-006"
    assert second_change.rule_id == "R-003"
    assert first_change.cause_event_ids == (events[1].event_id,)


def test_r004_window_is_configurable(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("tamper.detected", 10, sensor_id="tamper-a"),
        feed.ev("tamper.detected", 10 + 120, sensor_id="tamper-b"),
    ]
    assert rk.run(events, None, RuleConfig(evidence_window_s=3600))[0].security == AL
    assert rk.run(events, None, RuleConfig(evidence_window_s=60))[0].security == SU


def test_identity_failed_below_the_threshold_is_not_evidence(rk: SimpleNamespace) -> None:
    """`attempt_count` no se suma: cada evento sin `aggregate` vale 1."""
    feed = rk.feed()
    events = [
        feed.ev("identity.failed", 10, attempt_count=5),
        feed.ev("identity.failed", 20, attempt_count=9, reason="locked_out"),
    ]
    final, steps = rk.run(events)
    assert final.security == N
    assert _security_changes(rk, steps) == []


def test_identity_failed_reaching_the_threshold_is_evidence(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("identity.failed", t) for t in (10, 20, 30)]
    final, steps = rk.run(events)
    assert rk.security_trail(rk.initial(), steps) == [N, N, N, SU]
    assert _security_changes(rk, steps)[0][2] == "R-003"
    assert final.security == SU


def test_identity_failed_threshold_is_configurable(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("identity.failed", t) for t in (10, 20)]
    assert rk.run(events, None, RuleConfig(identity_failed_threshold=2))[0].security == SU
    assert rk.run(events)[0].security == N


def test_identity_failed_only_counts_attempts_inside_the_window(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("identity.failed", t) for t in (0, 1, 1 + 601)]
    assert rk.run(events)[0].security == N


@pytest.mark.parametrize(("count", "expected"), [(1, N), (2, N), (3, SU), (1000, SU)])
def test_identity_failed_aggregate_count_is_summed(
    rk: SimpleNamespace, count: int, expected: SecurityState
) -> None:
    feed = rk.feed()
    event = feed.ev("identity.failed", 10, aggregate=_aggregate(count, 10))
    assert rk.run([event])[0].security == expected


def test_identity_failed_aggregate_plus_individual_reaches_the_threshold(
    rk: SimpleNamespace,
) -> None:
    feed = rk.feed()
    events = [
        feed.ev("identity.failed", 10, aggregate=_aggregate(2, 10)),
        feed.ev("identity.failed", 20),
    ]
    final, steps = rk.run(events)
    assert rk.security_trail(rk.initial(), steps) == [N, N, SU]
    assert final.security == SU


def test_identity_is_a_single_key_however_many_attempts(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("identity.failed", t) for t in range(10, 40)]
    final, steps = rk.run(events)
    assert final.security == SU
    assert _security_changes(rk, steps) == [(N, SU, "R-003")]


def test_door_unattended_and_tamper_are_independent_evidences(rk: SimpleNamespace) -> None:
    """La puerta desatendida es evidencia (`("door", sensor_id)`): con un tamper vigente
    lo que ya está en ALERT por R-002 suma la evidencia al incidente o abre otro."""
    feed = rk.feed()
    door = feed.ev("door.opened", 10)
    tamper = feed.ev("tamper.detected", 20)
    final, steps = rk.run([door, tamper], rk.initial(parked=True))
    assert final.security == AL
    sources = {s for i in rk.latest(steps).values() for s in i.source_event_ids}
    assert {door.event_id, tamper.event_id} <= sources


def test_stuck_sensor_door_is_not_evidence(rk: SimpleNamespace) -> None:
    """Lecturas de un sensor `STUCK` no cuentan (ADR-0010 regla 4)."""
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10, sensor_id="door-sleeper-1", door="sleeper"),
        feed.ev("motion.changed", 200, moving=False, speed_kph=0),
        feed.ev("door.opened", 210, sensor_id="door-sleeper-1", door="sleeper"),
    ]
    final, steps = rk.run(events)
    assert dict(final.sensors)["door-sleeper-1"] == "STUCK"
    assert final.security == N
    assert rk.opened(steps) == []
    # Otra puerta, sana, sí dispara R-002.
    events.append(feed.ev("door.opened", 220, sensor_id="door-driver"))
    assert rk.run(events)[0].security == AL


# ---------------------------------------------------------------------------
# R-005: corte de energía desatendido
# ---------------------------------------------------------------------------


def test_r005_power_cut_unattended_goes_to_alert(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    cut = feed.ev("power.main_lost", 10)
    final, steps = rk.run([cut], rk.initial(parked=True))
    assert final.security == AL
    assert final.power == "BACKUP"
    assert _security_changes(rk, steps) == [(N, AL, "R-005")]
    (incident,) = rk.opened(steps)
    assert (incident.kind, incident.severity, incident.rule_id) == ("power_cut", "high", "R-005")
    assert incident.source_event_ids == (cut.event_id,)


def test_r005_in_alert_by_door_opens_a_power_cut_incident(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("door.opened", 10), feed.ev("power.main_lost", 20)]
    final, steps = rk.run(events, rk.initial(parked=True))
    assert final.security == AL
    assert sorted(i.kind for i in rk.opened(steps)) == ["power_cut", "unauthorized_entry"]
    assert _security_changes(rk, steps[1:]) == []


def test_r005_repeated_cut_updates_the_open_power_cut(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("power.main_lost", 10), feed.ev("power.main_lost", 300)]
    final, steps = rk.run(events, rk.initial(parked=True))
    assert len(rk.opened(steps)) == 1
    assert final.security == AL


# ---------------------------------------------------------------------------
# R-006: SUSPICIOUS sin evidencia vigente
# ---------------------------------------------------------------------------


def test_r006_suspicious_returns_to_normal_when_the_evidence_expires(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    tamper = feed.ev("tamper.detected", 10)
    tick = feed.ev("ignition.changed", 10 + 601)
    final, steps = rk.run([tamper, tick])
    assert final.security == N
    (change,) = rk.of(steps[1].decisions, StateChanged)
    assert (change.from_state, change.to_state, change.rule_id) == (SU, N, "R-006")
    assert change.cause_event_ids == (tick.event_id,)


def test_r006_not_before_the_window(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("tamper.detected", 10), feed.ev("ignition.changed", 10 + 599)]
    assert rk.run(events)[0].security == SU


def test_r006_repeated_same_key_refreshes_the_evidence(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3-11: una evidencia con la misma clave renueva su vigencia (cuenta la
    última). Se fija lo más seguro: mientras se repite dentro de la ventana, sigue vigente."""
    feed = rk.feed()
    events = [
        feed.ev("tamper.detected", 10),
        feed.ev("tamper.detected", 500),
        feed.ev("ignition.changed", 900),
    ]
    assert rk.run(events)[0].security == SU


def test_suspicious_is_not_lowered_by_non_evidence(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("tamper.detected", 10)]
    events += [feed.ev(t, 20, **p) for t, p in NOT_EVIDENCE]
    final, _ = rk.run(events)
    assert final.security == SU


# ---------------------------------------------------------------------------
# ALERT e INCIDENT nunca bajan solos
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("opener", ["door.opened", "panic.pressed", "power.main_lost"])
def test_alert_and_incident_never_go_down_without_operator(
    rk: SimpleNamespace, opener: str
) -> None:
    feed = rk.feed()
    events = [feed.ev(opener, 10)]
    events += [feed.ev("ignition.changed", t) for t in (700, 5000, 100000, 10_000_000)]
    final, steps = rk.run(events, rk.initial(parked=True))
    trail = rk.security_trail(rk.initial(), steps)
    assert trail[1] in (AL, IN)
    assert set(trail[1:]) == {trail[1]}
    assert final.incidents
    assert all(i.status == IncidentStatus.open for i in final.incidents)
