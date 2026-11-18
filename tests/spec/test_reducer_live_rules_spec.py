"""Especificación de las reglas nuevas del PR B en el dominio: R-042, R-043, el tope
acumulado de mantenimiento y el tope de puertas abiertas.

Fuente: SPRINT-03-PLAN §6.3:

- `InputEvent.conflict: bool = False`. R-042 (salud): un `InputEvent` con `conflict=True` de
  tipo P0 marca la salud `DEGRADED` con causa ese evento y lo recuerda en el estado; si es
  `panic.pressed` además aplica R-001 como un pánico normal; otro tipo P0 en conflicto solo
  aplica R-042 (su contenido no es confiable); la salud no vuelve a `HEALTHY` mientras quede
  daño (R-041 la deja `DEGRADED`).
- Mantenimiento: en cualquier periodo de 24 h la suma de lo concedido (`until - apertura`,
  recortado al periodo) no pasa de `maintenance_max_s`; una apertura que no cabe se concede
  recortada o no se concede; vale también para un `window_id` que el tope de 32 sacó.
- Cuarta pasada (plan después de PR-0011): el tope de mantenimiento se mide en cada periodo
  de 24 h que toca la concesión (ADV-0011-07); `LINK_REORDER_WINDOW` (5 min) para eventos
  de enlace fuera de orden (ADV-0011-06, -54); un P0 en conflicto que no es pánico no mueve
  el reloj de reglas (ADV-0011-09); un incidente nuevo no reusa un `incident_id` recordado
  (ADV-0011-57).
- Puertas (plan vigente, b3cd985): con `doors_open` lleno sale la puerta más vieja, como en
  el PR A, la que llega entra y la salud queda `DEGRADED` por R-043 (causa el `door.opened`
  que lo llenó) mientras siga lleno. Una puerta `STUCK` sigue en `doors_open` (V3-0010-02,
  `tests/adversarial/test_verif3_0010.py::test_v3_0010_02`). R-043 es una señal, no un
  rechazo.

También ADR-0017 decisiones 4 y 6, ADR-0010 reglas 3, 4 y 7, ADR-0016 decisión 4
(`STATE_COLLECTION_LIMIT` = 32) y la decisión de ian del 2026-11-17 (pánico en conflicto).

Las ambigüedades se marcan con `AMBIGÜEDAD S3B-NN` (lista en el informe del especificador).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import pytest

# isort: split
from guardian_domain.reducer import IncidentOpened, IncidentUpdated, StateChanged
from guardian_domain.rules import RuleConfig
from guardian_domain.state import (
    STATE_COLLECTION_LIMIT,
    ConnectivityState,
    Dimension,
    HealthState,
    SecurityState,
    SensorStatus,
    state_hash,
)

pytestmark = pytest.mark.spec

N, SU, AL, IN, RE = (
    SecurityState.NORMAL,
    SecurityState.SUSPICIOUS,
    SecurityState.ALERT,
    SecurityState.INCIDENT,
    SecurityState.RECOVERY,
)
HEALTHY, DEGRADED, FAULT = HealthState.HEALTHY, HealthState.DEGRADED, HealthState.FAULT
HOUR = 3600


def _conflict(event: Any) -> Any:
    return dataclasses.replace(event, conflict=True)


def _health(rk: SimpleNamespace, steps: Any) -> list[tuple[Any, Any, str, tuple[Any, ...]]]:
    return [
        (d.from_state, d.to_state, d.rule_id, d.cause_event_ids)
        for d in rk.of(rk.decisions(steps), StateChanged)
        if d.dimension == Dimension.health
    ]


# ---------------------------------------------------------------------------
# InputEvent.conflict
# ---------------------------------------------------------------------------


def test_rules_table_has_r042_and_r043() -> None:
    from guardian_domain.rules import RULES

    for rule_id in ("R-042", "R-043"):
        rule = RULES[rule_id]
        assert rule.dimension == Dimension.health
        assert rule.version == 1
        assert rule.summary.strip()


def test_input_event_conflict_defaults_to_false(rk: SimpleNamespace) -> None:
    event = rk.feed().ev("panic.pressed", 0)
    assert event.conflict is False
    assert _conflict(event).conflict is True


def test_input_event_is_still_frozen(rk: SimpleNamespace) -> None:
    event = rk.feed().ev("panic.pressed", 0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.conflict = True  # type: ignore[misc]


def test_conflict_false_is_the_same_as_before(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    plain = feed.ev("panic.pressed", 0)
    explicit = dataclasses.replace(plain, conflict=False)
    a = rk.reducer.reduce(rk.initial(), plain)
    b = rk.reducer.reduce(rk.initial(), explicit)
    assert state_hash(a.state) == state_hash(b.state)
    assert a.decisions == b.decisions
    assert a.state.health == HEALTHY


# ---------------------------------------------------------------------------
# R-042: pánico en conflicto
# ---------------------------------------------------------------------------


def test_r042_panic_in_conflict_opens_incident_and_degrades_health(rk: SimpleNamespace) -> None:
    """Decisión de ian del 2026-11-17: `INCIDENT` **y** `DEGRADED`, con el evento en la traza."""
    feed = rk.feed()
    panic = _conflict(feed.ev("panic.pressed", 10))
    step = rk.reducer.reduce(rk.initial(), panic)
    assert step.state.security == IN
    assert step.state.health == DEGRADED
    changes = rk.of(step.decisions, StateChanged)
    assert [(c.dimension, c.from_state, c.to_state, c.rule_id) for c in changes] == [
        (Dimension.security, N, IN, "R-001"),
        (Dimension.health, HEALTHY, DEGRADED, "R-042"),
    ]
    assert all(c.cause_event_ids == (panic.event_id,) for c in changes)
    (opened,) = rk.of(step.decisions, IncidentOpened)
    assert opened.incident.kind == "panic"
    assert opened.incident.severity == "critical"
    assert opened.incident.source_event_ids == (panic.event_id,)
    assert opened.incident.rule_id == "R-001"


def test_r042_panic_in_conflict_is_the_same_incident_id_as_a_normal_panic(
    rk: SimpleNamespace,
) -> None:
    """R-001 "como un pánico normal": `incident_id = uuid5(event_id:R-001)`."""
    feed = rk.feed()
    plain = feed.ev("panic.pressed", 10)
    normal = rk.opened([rk.reducer.reduce(rk.initial(), plain)])
    conflicted = rk.opened([rk.reducer.reduce(rk.initial(), _conflict(plain))])
    assert normal[0].incident_id == conflicted[0].incident_id


def test_r042_panic_in_conflict_updates_an_open_panic(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    first = feed.ev("panic.pressed", 10)
    second = _conflict(feed.ev("panic.pressed", 20, input_id="panic-b"))
    final, steps = rk.run([first, second])
    assert final.security == IN
    assert final.health == DEGRADED
    assert len(rk.opened(steps)) == 1
    (updated,) = rk.of(steps[1].decisions, IncidentUpdated)
    assert updated.incident.source_event_ids == (first.event_id, second.event_id)
    assert _health(rk, steps) == [(HEALTHY, DEGRADED, "R-042", (second.event_id,))]


@pytest.mark.parametrize("start_security", ["ALERT", "RECOVERY"])
def test_r042_panic_in_conflict_from_alert_or_recovery(
    rk: SimpleNamespace, start_security: str
) -> None:
    feed = rk.feed()
    events = [feed.ev("door.opened", 10)]
    start = rk.initial(parked=True)
    if start_security == "RECOVERY":
        incident = rk.opened(rk.run(events, start)[1])[0]
        events.append(feed.close(20, incident.incident_id))
    events.append(_conflict(feed.ev("panic.pressed", 30)))
    final, steps = rk.run(events, start)
    assert steps[-2].state.security == SecurityState(start_security)
    assert final.security == IN
    assert final.health == DEGRADED
    assert any(i.kind == "panic" for i in rk.opened(steps))


# ---------------------------------------------------------------------------
# R-042: otro P0 en conflicto solo degrada la salud (su contenido no es confiable)
# ---------------------------------------------------------------------------


def _assert_only_r042(rk: SimpleNamespace, step: Any, before: Any, event: Any) -> None:
    assert step.state.security == before.security
    assert step.state.connectivity == before.connectivity
    assert step.state.power == before.power
    assert step.state.health == DEGRADED
    assert step.state.incidents == before.incidents
    assert [
        (d.dimension, d.from_state, d.to_state, d.rule_id, d.cause_event_ids)
        for d in step.decisions
        if isinstance(d, StateChanged)
    ] == [(Dimension.health, HEALTHY, DEGRADED, "R-042", (event.event_id,))]
    assert not [d for d in step.decisions if not isinstance(d, StateChanged)]


@pytest.mark.parametrize(
    "event_type",
    [
        "tamper.detected",
        "identity.failed",
        "identity.authenticated",
        "maintenance.window_opened",
        "maintenance.window_closed",
        "config.applied",
    ],
)
def test_r042_other_p0_in_conflict_only_degrades_health(
    rk: SimpleNamespace, event_type: str
) -> None:
    feed = rk.feed()
    start = rk.initial(parked=True)
    event = _conflict(feed.ev(event_type, 10))
    _assert_only_r042(rk, rk.reducer.reduce(start, event), start, event)


def test_r042_tamper_in_conflict_is_not_evidence(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        _conflict(feed.ev("tamper.detected", 10, sensor_id="tamper-a")),
        feed.ev("tamper.detected", 20, sensor_id="tamper-b"),
    ]
    final, steps = rk.run(events)
    assert final.security == SU
    assert rk.opened(steps) == []


def test_r042_identity_failed_in_conflict_does_not_count_attempts(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [_conflict(feed.ev("identity.failed", t, attempt_count=1)) for t in (10, 20, 30)]
    events += [_conflict(feed.ev("identity.failed", 40, attempt_count=9))]
    final, _ = rk.run(events)
    assert final.security == N
    assert final.health == DEGRADED


def test_r042_authentication_in_conflict_opens_no_session(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [_conflict(feed.login(10)), feed.ev("door.opened", 20)]
    final, _ = rk.run(events, rk.initial(parked=True))
    assert final.security == AL


def test_r042_driver_action_with_conflicted_session_is_rejected(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    panic = feed.ev("panic.pressed", 0)
    incident = rk.opened(rk.run([panic])[1])[0]
    events = [panic, _conflict(feed.login(10)), feed.driver(20, incident.incident_id)]
    final, steps = rk.run(events)
    rejected = rk.of(steps[-1].decisions, rk.reducer.ActionRejected)
    assert [r.reason for r in rejected] == ["driver_session_mismatch"]
    assert rk.in_state(final, incident.incident_id).status == rk.IS.open


def test_r042_operator_close_in_conflict_does_not_close(rk: SimpleNamespace) -> None:
    """Un `close` en conflicto no es confiable: el incidente sigue abierto (ADR-0010 regla 5)."""
    feed = rk.feed()
    panic = feed.ev("panic.pressed", 0)
    incident = rk.opened(rk.run([panic])[1])[0]
    close = _conflict(feed.close(10, incident.incident_id))
    final, steps = rk.run([panic, close])
    assert final.security == IN
    assert rk.in_state(final, incident.incident_id).status == rk.IS.open
    assert final.health == DEGRADED
    assert rk.of(steps[1].decisions, IncidentUpdated) == []
    assert _health(rk, steps) == [(HEALTHY, DEGRADED, "R-042", (close.event_id,))]


def test_r042_maintenance_in_conflict_does_not_suppress(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    window = str(rk.session_uuid(77))
    events = [
        _conflict(
            feed.ev(
                "maintenance.window_opened",
                0,
                window_id=window,
                expires_at="2026-01-01T02:00:00Z",
            )
        ),
        feed.ev("door.opened", 60),
    ]
    assert rk.run(events, rk.initial(parked=True))[0].security == AL


def test_r042_maintenance_close_in_conflict_does_not_close_the_window(
    rk: SimpleNamespace,
) -> None:
    feed = rk.feed()
    window = str(rk.session_uuid(77))
    events = [
        feed.ev(
            "maintenance.window_opened",
            0,
            window_id=window,
            expires_at="2026-01-01T02:00:00Z",
        ),
        _conflict(feed.ev("maintenance.window_closed", 30, window_id=window, reason="expired")),
        feed.ev("door.opened", 60),
    ]
    final, _ = rk.run(events, rk.initial(parked=True))
    assert final.security == N
    assert final.health == DEGRADED


def test_r042_config_in_conflict_keeps_the_config_version(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("config.applied", 0, config_version=3),
        _conflict(feed.ev("config.applied", 10, config_version=9)),
    ]
    final, _ = rk.run(events)
    assert final.config_version == 3


# ---------------------------------------------------------------------------
# R-042: el daño queda
# ---------------------------------------------------------------------------


def _stuck(feed: Any, sensor: str = "door-sleeper-1", t0: float = 100) -> list[Any]:
    return [
        feed.ev("motion.changed", t0, moving=True, speed_kph=50),
        feed.ev("door.opened", t0 + 10, door="sleeper", sensor_id=sensor),
        feed.ev("motion.changed", t0 + 140, moving=True, speed_kph=55),
    ]


def test_r042_health_stays_degraded_after_r041(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [_conflict(feed.ev("tamper.detected", 10)), *_stuck(feed)]
    events.append(feed.ev("door.closed", 300, door="sleeper", sensor_id="door-sleeper-1"))
    final, steps = rk.run(events)
    assert dict(final.sensors).get("door-sleeper-1", SensorStatus.OK) == SensorStatus.OK
    assert final.health == DEGRADED
    assert all(to != HEALTHY for _, to, _, _ in _health(rk, steps))


def test_r042_after_a_stuck_sensor_keeps_degraded_without_new_transition(
    rk: SimpleNamespace,
) -> None:
    feed = rk.feed()
    events = [*_stuck(feed), _conflict(feed.ev("tamper.detected", 260))]
    events.append(feed.ev("door.closed", 300, door="sleeper", sensor_id="door-sleeper-1"))
    final, steps = rk.run(events)
    assert final.health == DEGRADED
    assert [rule for _, _, rule, _ in _health(rk, steps)] == ["R-040"]


def test_r042_second_conflict_is_remembered_without_a_new_transition(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    first = _conflict(feed.ev("tamper.detected", 10))
    second = _conflict(feed.ev("tamper.detected", 20, sensor_id="tamper-b"))
    after_first, _ = rk.run([first])
    final, steps = rk.run([first, second])
    assert final.health == DEGRADED
    assert len(_health(rk, steps)) == 1
    # El estado recuerda el evento (`damage_event_ids`): el hash cambia.
    assert state_hash(final) != state_hash(after_first)


def test_r042_nothing_empties_the_damage_in_this_sprint(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    panic = feed.ev("panic.pressed", 0)
    incident_id = rk.opened(rk.run([_conflict(panic)])[1])[0].incident_id
    events = [
        _conflict(panic),
        feed.close(10, incident_id),
        feed.close(20, incident_id),
        feed.ev("config.applied", 30, config_version=2),
        feed.ev("motion.changed", 100_000, moving=False, speed_kph=0),
        feed.ev("ignition.changed", 200_000, ignition_on=False),
    ]
    final, _ = rk.run(events)
    assert final.security == N
    assert final.health == DEGRADED


def test_r042_many_conflicts_stay_bounded_and_never_fault(rk: SimpleNamespace) -> None:
    """El recuerdo está acotado: muchas evidencias en conflicto no rompen el estado."""
    feed = rk.feed()
    events = [
        _conflict(feed.ev("tamper.detected", i, sensor_id=f"tamper-{i % 50:02d}"))
        for i in range(400)
    ]
    final, steps = rk.run(events)
    assert final.health == DEGRADED
    assert FAULT not in [s.state.health for s in steps]
    assert len(_health(rk, steps)) == 1
    assert final.security == N


# ---------------------------------------------------------------------------
# Puertas: `STUCK` sale de `doors_open`; R-043 con `doors_open` lleno
# ---------------------------------------------------------------------------


def _door(feed: Any, t: float, sensor: str) -> Any:
    return feed.ev("door.opened", t, door="cargo", sensor_id=sensor)


def _closed(feed: Any, t: float, sensor: str) -> Any:
    return feed.ev("door.closed", t, door="cargo", sensor_id=sensor)


def _fill_while_moving(feed: Any, count: int = STATE_COLLECTION_LIMIT) -> list[Any]:
    """`count` puertas abiertas en marcha (no son evidencia) y luego se estaciona."""
    events = [feed.ev("motion.changed", 0, moving=True, speed_kph=50)]
    events += [_door(feed, 1 + i, f"door-{i:02d}") for i in range(count)]
    events.append(feed.ev("motion.changed", 40, moving=False, speed_kph=0))
    return events


def test_state_collection_limit_is_32() -> None:
    assert STATE_COLLECTION_LIMIT == 32


def test_r043_full_doors_open_degrades_health_with_the_new_door_as_cause(
    rk: SimpleNamespace,
) -> None:
    feed = rk.feed()
    events = _fill_while_moving(feed)
    extra = _door(feed, 50, "door-extra")
    final, steps = rk.run([*events, extra])
    assert final.health == DEGRADED
    assert _health(rk, steps) == [(HEALTHY, DEGRADED, "R-043", (extra.event_id,))]
    # No es un sensor en falla.
    assert dict(final.sensors).get("door-extra", SensorStatus.OK) == SensorStatus.OK
    assert rk.of(rk.decisions(steps), rk.reducer.SensorFaultDetected) == []


def _open_ids(state: Any) -> set[str]:
    return {d.sensor_id for d in state.doors_open}


def test_r043_the_door_that_overflows_enters_and_the_oldest_leaves(rk: SimpleNamespace) -> None:
    """§6.3: R-043 es una señal, no un rechazo. La puerta 33 entra y sale la más vieja."""
    feed = rk.feed()
    final, _ = rk.run([*_fill_while_moving(feed), _door(feed, 50, "door-extra")])
    assert _open_ids(final) == {*(f"door-{i:02d}" for i in range(1, 32)), "door-extra"}
    assert len(final.doors_open) == STATE_COLLECTION_LIMIT


def test_r043_the_door_that_overflows_still_counts_as_evidence(rk: SimpleNamespace) -> None:
    """Desatendido (estacionado, sin sesión): la puerta 33 da R-002 y además R-043, en el
    orden del plan §4: dentro de un grupo, las transiciones van por dimensión (seguridad,
    conectividad, energía, salud)."""
    feed = rk.feed()
    events = _fill_while_moving(feed)
    extra = _door(feed, 50, "door-extra")
    final, steps = rk.run([*events, extra])
    assert final.security == AL
    changes = rk.of(steps[-1].decisions, StateChanged)
    assert [(c.dimension, c.rule_id) for c in changes] == [
        (Dimension.security, "R-002"),
        (Dimension.health, "R-043"),
    ]
    (opened,) = rk.of(steps[-1].decisions, IncidentOpened)
    assert opened.incident.kind == "unauthorized_entry"
    assert extra.event_id in opened.incident.source_event_ids


def test_r043_not_with_exactly_32_doors(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    final, steps = rk.run(_fill_while_moving(feed))
    assert final.health == HEALTHY
    assert _health(rk, steps) == []


def test_r043_reopening_a_door_that_is_already_open_is_not_new(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-05: una `door.opened` repetida de una puerta que ya está en
    `doors_open` no es "una puerta nueva"."""
    feed = rk.feed()
    events = [*_fill_while_moving(feed), _door(feed, 50, "door-05")]
    final, steps = rk.run(events, rk.initial(driver=True))
    assert final.health == HEALTHY
    assert _health(rk, steps) == []


def test_r043_health_comes_back_when_doors_open_is_not_full(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-06: "mientras `doors_open` siga lleno". Al cerrarse una puerta que
    está en `doors_open` deja de estar lleno y la salud vuelve a `HEALTHY`; se fija que lo
    registra R-043 con la causa del `door.closed`. `door-01` sigue dentro (salió `door-00`)."""
    feed = rk.feed()
    events = [*_fill_while_moving(feed), _door(feed, 50, "door-extra")]
    closing = _closed(feed, 60, "door-01")
    final, steps = rk.run([*events, closing], rk.initial(driver=True))
    assert final.health == HEALTHY
    assert _health(rk, steps) == [
        (HEALTHY, DEGRADED, "R-043", (events[-1].event_id,)),
        (DEGRADED, HEALTHY, "R-043", (closing.event_id,)),
    ]


def test_r043_health_stays_degraded_while_still_full(rk: SimpleNamespace) -> None:
    """Cerrar la puerta que salió por el tope (`door-00`, la más vieja) no vacía
    `doors_open`: no estaba."""
    feed = rk.feed()
    events = [*_fill_while_moving(feed), _door(feed, 50, "door-extra")]
    events.append(_closed(feed, 60, "door-00"))
    final, steps = rk.run(events, rk.initial(driver=True))
    assert final.health == DEGRADED
    assert len(_health(rk, steps)) == 1


def test_r043_the_evicted_door_is_never_stuck_and_the_new_one_is(rk: SimpleNamespace) -> None:
    """Sale la más vieja (`door-00`): no se declara; la que entró sí se pega."""
    feed = rk.feed()
    events = [feed.ev("motion.changed", 0, moving=True, speed_kph=50)]
    events += [_door(feed, 1 + i, f"door-{i:02d}") for i in range(STATE_COLLECTION_LIMIT)]
    events.append(_door(feed, 40, "door-extra"))
    events.append(feed.ev("motion.changed", 40 + 500, moving=True, speed_kph=50))
    final, steps = rk.run(events, rk.initial(driver=True))
    sensors = dict(final.sensors)
    assert sensors.get("door-00", SensorStatus.OK) == SensorStatus.OK
    assert sensors["door-extra"] == SensorStatus.STUCK
    assert all(sensors[f"door-{i:02d}"] == SensorStatus.STUCK for i in range(1, 32))
    faults = rk.of(rk.decisions(steps), rk.reducer.SensorFaultDetected)
    assert "door-00" not in {f.sensor_id for f in faults}


def test_stuck_door_stays_in_doors_open(rk: SimpleNamespace) -> None:
    """§6.3 y V3-0010-02: una puerta `STUCK` sigue en `doors_open` (no sale al declararse) y
    su `door.closed` la saca y la devuelve a `OK` por R-041."""
    feed = rk.feed()
    events = [*_stuck(feed)]
    stuck, _ = rk.run(events)
    assert dict(stuck.sensors)["door-sleeper-1"] == SensorStatus.STUCK
    assert "door-sleeper-1" in _open_ids(stuck)
    closing = feed.ev("door.closed", 300, door="sleeper", sensor_id="door-sleeper-1")
    final, _ = rk.run([*events, closing])
    assert "door-sleeper-1" not in _open_ids(final)
    assert dict(final.sensors).get("door-sleeper-1", SensorStatus.OK) == SensorStatus.OK


def test_stuck_door_still_takes_a_place_in_doors_open(rk: SimpleNamespace) -> None:
    """La pegada `door-x` ocupa sitio: con ella y 31 puertas más, `doors_open` está lleno y la
    puerta `door-y` lo desborda; sale la más vieja, que es `door-x`."""
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        _door(feed, 0, "door-x"),
    ]
    events += [_door(feed, 10 + i, f"door-{i:02d}") for i in range(STATE_COLLECTION_LIMIT - 1)]
    events.append(feed.ev("motion.changed", 125, moving=True, speed_kph=50))  # door-x pega
    full, _ = rk.run(events, rk.initial(driver=True))
    assert dict(full.sensors)["door-x"] == SensorStatus.STUCK
    assert len(full.doors_open) == STATE_COLLECTION_LIMIT
    assert "door-x" in _open_ids(full)
    overflow = _door(feed, 126, "door-y")
    final, steps = rk.run([*events, overflow], rk.initial(driver=True))
    assert _open_ids(final) == {*(f"door-{i:02d}" for i in range(31)), "door-y"}
    # La salud ya estaba DEGRADED por R-040: R-043 no produce otra transición.
    assert final.health == DEGRADED
    assert _health(rk, steps[-1:]) == []


def test_all_doors_stuck_a_new_one_still_enters(rk: SimpleNamespace) -> None:
    """Con 32 puertas pegadas en `doors_open`, la nueva entra (sale la más vieja) y también
    se pega. La salud ya está `DEGRADED` por R-040, así que R-043 no es una transición."""
    feed = rk.feed()
    events = [feed.ev("motion.changed", 0, moving=True, speed_kph=50)]
    events += [_door(feed, i, f"door-{i:02d}") for i in range(STATE_COLLECTION_LIMIT)]
    events.append(feed.ev("motion.changed", 200, moving=True, speed_kph=50))  # 32 pegadas
    events.append(_door(feed, 201, "door-new"))
    events.append(feed.ev("motion.changed", 201 + 121, moving=True, speed_kph=50))
    final, steps = rk.run(events, rk.initial(driver=True))
    assert dict(final.sensors)["door-new"] == SensorStatus.STUCK
    assert "R-043" not in {d.rule_id for d in rk.decisions(steps)}


def test_stuck_door_closed_returns_to_ok_by_r041(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        *_stuck(feed),
        feed.ev("door.closed", 300, door="sleeper", sensor_id="door-sleeper-1"),
    ]
    final, steps = rk.run(events)
    assert final.health == HEALTHY
    assert [rule for _, _, rule, _ in _health(rk, steps)] == ["R-040", "R-041"]


# ---------------------------------------------------------------------------
# Mantenimiento: tope acumulado en 24 h
# ---------------------------------------------------------------------------


def _window(rk: SimpleNamespace, feed: Any, t: float, seconds: float, n: int = 77) -> Any:
    from guardian_domain.clock import format_utc

    return feed.ev(
        "maintenance.window_opened",
        t,
        window_id=str(rk.session_uuid(n)),
        expires_at=format_utc(rk.at(t + seconds)),
    )


def _door_security(
    rk: SimpleNamespace, events: list[Any], feed: Any, at: float, config: Any = None
) -> SecurityState:
    probe = [*events, feed.ev("door.opened", at)]
    state: SecurityState = rk.run(probe, rk.initial(parked=True), config)[0].security
    return state


def test_maintenance_second_window_inside_24h_after_a_full_one_is_not_granted(
    rk: SimpleNamespace,
) -> None:
    feed = rk.feed()
    events = [_window(rk, feed, 0, 12 * HOUR, 1), _window(rk, feed, 12 * HOUR + 10, 2 * HOUR, 2)]
    assert _door_security(rk, events, feed, 12 * HOUR + 20) == AL


def test_maintenance_second_window_is_granted_if_the_first_was_short(
    rk: SimpleNamespace,
) -> None:
    feed = rk.feed()
    events = [_window(rk, feed, 0, 1 * HOUR, 1), _window(rk, feed, 12 * HOUR + 10, 2 * HOUR, 2)]
    assert _door_security(rk, events, feed, 12 * HOUR + 20) == N


@pytest.mark.parametrize(("door_at", "expected"), [(12 * HOUR - 1, N), (12 * HOUR + 1, AL)])
def test_maintenance_window_that_does_not_fit_is_cut(
    rk: SimpleNamespace, door_at: int, expected: SecurityState
) -> None:
    """6 h concedidas y se pide otra de 12 h a las 6 h: se concede recortada a 6 h."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, 6 * HOUR, 1), _window(rk, feed, 6 * HOUR, 12 * HOUR, 2)]
    assert _door_security(rk, events, feed, door_at) == expected


def test_maintenance_full_grant_again_after_the_period(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-07: no se fija el borde exacto de las 24 h; a las 36 h (24 h después
    del fin de la primera) vuelve a caber una ventana completa."""
    feed = rk.feed()
    start = 36 * HOUR
    events = [_window(rk, feed, 0, 12 * HOUR, 1), _window(rk, feed, start, 12 * HOUR, 2)]
    assert _door_security(rk, events, feed, start + 12 * HOUR - 1) == N
    assert _door_security(rk, events, feed, start + 12 * HOUR + 1) == AL


def test_maintenance_overlapping_windows_add_up(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-08: "la suma de lo concedido" se lee como suma, no como unión: 8 h y
    luego otra a la 1 h de 10 h se recorta a 4 h (vence a las 5 h, dentro de la primera)."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, 8 * HOUR, 1), _window(rk, feed, 1 * HOUR, 10 * HOUR, 2)]
    assert _door_security(rk, events, feed, 7 * HOUR) == N
    assert _door_security(rk, events, feed, 9 * HOUR) == AL


def test_maintenance_cap_follows_the_config(rk: SimpleNamespace) -> None:
    config = RuleConfig(maintenance_max_s=HOUR)
    feed = rk.feed()
    events = [_window(rk, feed, 0, HOUR, 1), _window(rk, feed, 2 * HOUR, HOUR, 2)]
    assert _door_security(rk, events, feed, 2 * HOUR + 10, config) == AL
    assert _door_security(rk, events, feed, 2 * HOUR + 10) == N


def test_maintenance_cap_counts_windows_evicted_by_the_32_limit(rk: SimpleNamespace) -> None:
    """36 ventanas de 20 min agotan las 12 h; las 4 primeras ya salieron del estado por el
    tope de 32, pero siguen contando: una ventana nueva a los 1300 s no se concede."""
    feed = rk.feed()
    events = [_window(rk, feed, i, 1200, 100 + i) for i in range(36)]
    events.append(_window(rk, feed, 1300, HOUR, 200))
    assert _door_security(rk, events, feed, 1310) == AL


def test_maintenance_cap_remembers_expired_windows(rk: SimpleNamespace) -> None:
    """36 ventanas seguidas de 20 min (sin solaparse) suman 12 h; ya vencieron, pero una
    nueva dentro de las mismas 24 h no se concede (no depende de S3B-08)."""
    feed = rk.feed()
    events = [_window(rk, feed, i * 1200, 1200, 100 + i) for i in range(36)]
    events.append(_window(rk, feed, 12 * HOUR + 100, HOUR, 200))
    assert _door_security(rk, events, feed, 12 * HOUR + 110) == AL


def test_maintenance_cap_with_few_windows_still_grants(rk: SimpleNamespace) -> None:
    """Control del anterior: con 31 ventanas de 20 min queda espacio para la nueva."""
    feed = rk.feed()
    events = [_window(rk, feed, i, 1200, 100 + i) for i in range(31)]
    events.append(_window(rk, feed, 1300, HOUR, 200))
    assert _door_security(rk, events, feed, 1310) == N


def test_maintenance_refused_window_produces_no_decision(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [_window(rk, feed, 0, 12 * HOUR, 1), _window(rk, feed, 12 * HOUR + 10, HOUR, 2)]
    final, steps = rk.run(events, rk.initial(parked=True))
    assert final.security == N
    assert rk.decisions(steps) == []


# Plan vigente (b3cd985) §6.3: reglas añadidas al tope acumulado.


def test_maintenance_same_window_id_is_not_granted_again(rk: SimpleNamespace) -> None:
    """Un `window_id` ya concedido no se vuelve a conceder mientras su concesión cuente,
    aunque ya venció: 1 h a las 0 h y el mismo id otra vez a las 2 h no suprime."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, HOUR, 1), _window(rk, feed, 2 * HOUR, HOUR, 1)]
    assert _door_security(rk, events, feed, 2 * HOUR + 10) == AL


def test_maintenance_a_new_window_id_is_granted(rk: SimpleNamespace) -> None:
    """Control del anterior: con otro `window_id` sí se concede."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, HOUR, 1), _window(rk, feed, 2 * HOUR, HOUR, 2)]
    assert _door_security(rk, events, feed, 2 * HOUR + 10) == N


def test_maintenance_same_window_id_cannot_be_extended(rk: SimpleNamespace) -> None:
    """ "Solo puede acortarse": reabrir el id 1 a los 30 min con 5 h no la alarga más allá
    de la 1 h concedida."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, HOUR, 1), _window(rk, feed, HOUR / 2, 5 * HOUR, 1)]
    assert _door_security(rk, events, feed, HOUR - 10) == N
    assert _door_security(rk, events, feed, 2 * HOUR) == AL


def test_maintenance_same_window_id_can_be_shortened(rk: SimpleNamespace) -> None:
    """Reabrir el id 1 (4 h) a la 1 h con vencimiento a las 2 h la acorta."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, 4 * HOUR, 1), _window(rk, feed, HOUR, HOUR, 1)]
    assert _door_security(rk, events, feed, 1.5 * HOUR) == N
    assert _door_security(rk, events, feed, 3 * HOUR) == AL


def test_maintenance_32_grants_in_24h_refuse_the_next(rk: SimpleNamespace) -> None:
    """Con 32 concesiones en las últimas 24 h no se concede otra, aunque sumen poco
    (32 ventanas de 1 min)."""
    feed = rk.feed()
    events = [_window(rk, feed, i * 100, 60, 100 + i) for i in range(STATE_COLLECTION_LIMIT)]
    events.append(_window(rk, feed, 3300, HOUR, 200))
    assert _door_security(rk, events, feed, 3310) == AL


def test_maintenance_31_grants_in_24h_still_grant_the_next(rk: SimpleNamespace) -> None:
    """Control del anterior: con 31 concesiones la 32 se concede."""
    feed = rk.feed()
    events = [_window(rk, feed, i * 100, 60, 100 + i) for i in range(STATE_COLLECTION_LIMIT - 1)]
    events.append(_window(rk, feed, 3300, HOUR, 200))
    assert _door_security(rk, events, feed, 3310) == N


@pytest.mark.parametrize(("maintenance", "expected"), [(True, AL), (False, N)])
def test_maintenance_initial_context_window_counts(
    rk: SimpleNamespace, maintenance: bool, expected: SecurityState
) -> None:
    """La ventana del contexto inicial (§4: vence en `at + 12 h`) también cuenta: agota el
    tope y una ventana nueva a las 12 h no se concede. Sin ella, sí."""
    feed = rk.feed()
    events = [_window(rk, feed, 12 * HOUR + 10, 2 * HOUR, 1)]
    probe = [*events, feed.ev("door.opened", 12 * HOUR + 20)]
    start = rk.initial(parked=True, maintenance=maintenance)
    assert rk.run(probe, start)[0].security == expected


def test_maintenance_early_close_does_not_refund(rk: SimpleNamespace) -> None:
    """Cerrar una ventana antes no devuelve lo concedido: 12 h concedidas a las 0 h, cerrada
    a la 1 h; otra a las 2 h no se concede."""
    feed = rk.feed()
    events = [
        _window(rk, feed, 0, 12 * HOUR, 1),
        feed.ev("maintenance.window_closed", HOUR, window_id=str(rk.session_uuid(1))),
        _window(rk, feed, 2 * HOUR, HOUR, 2),
    ]
    assert _door_security(rk, events, feed, 2 * HOUR + 10) == AL


def test_maintenance_early_close_ends_the_window(rk: SimpleNamespace) -> None:
    """Control del anterior: el cierre sí termina la supresión (a la 1 h y media alarma)."""
    feed = rk.feed()
    events = [
        _window(rk, feed, 0, 12 * HOUR, 1),
        feed.ev("maintenance.window_closed", HOUR, window_id=str(rk.session_uuid(1))),
    ]
    assert _door_security(rk, events, feed, 1.5 * HOUR) == AL


# ---------------------------------------------------------------------------
# Cuarta pasada (§6.3 después de la revisión adversarial)
# ---------------------------------------------------------------------------


def test_maintenance_daily_12h_window_at_the_same_hour_fits(rk: SimpleNamespace) -> None:
    """ADV-0011-07: el tope se mide en cada periodo de 24 h que toca la concesión nueva, no
    sumando las 24 h hacia atrás más la concesión hacia adelante. Una ventana diaria de 12 h
    a la misma hora cabe en todo periodo de 24 h."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, 12 * HOUR, 1), _window(rk, feed, 24 * HOUR, 12 * HOUR, 2)]
    assert _door_security(rk, events, feed, 24 * HOUR + 10) == N
    assert _door_security(rk, events, feed, 36 * HOUR - 10) == N
    assert _door_security(rk, events, feed, 36 * HOUR + 10) == AL


def test_maintenance_daily_window_three_days_in_a_row(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [_window(rk, feed, d * 24 * HOUR, 12 * HOUR, 10 + d) for d in range(3)]
    assert _door_security(rk, events, feed, 48 * HOUR + 11 * HOUR) == N
    assert _door_security(rk, events, feed, 48 * HOUR + 13 * HOUR) == AL


def test_maintenance_12h_window_one_hour_early_does_not_fit(rk: SimpleNamespace) -> None:
    """Control del anterior: a las 23 h, el periodo [0 h, 24 h] ya tiene 12 h y la ventana
    nueva le sumaría su primera hora; recortarla no la hace caber (empieza a las 23 h), así
    que no se concede."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, 12 * HOUR, 1), _window(rk, feed, 23 * HOUR, 12 * HOUR, 2)]
    assert _door_security(rk, events, feed, 23 * HOUR + 600) == AL


def test_maintenance_window_fits_when_every_period_has_room(rk: SimpleNamespace) -> None:
    """4 h a las 0 h y otra de 12 h a las 20 h. Todo periodo de 24 h que toca la nueva suma
    a lo sumo 8 h de las dos, así que se concede entera hasta las 32 h. Sumando las 24 h
    hacia atrás (4 h) más las 12 h hacia adelante se recortaría a 8 h (antes de
    ADV-0011-07)."""
    feed = rk.feed()
    events = [_window(rk, feed, 0, 4 * HOUR, 1), _window(rk, feed, 20 * HOUR, 12 * HOUR, 2)]
    assert _door_security(rk, events, feed, 31 * HOUR) == N
    assert _door_security(rk, events, feed, 32 * HOUR + 10) == AL


def _lost(feed: Any, link: str, t: float) -> Any:
    kind = "connectivity.cellular_lost" if link == "cellular" else "connectivity.gnss_lost"
    return feed.ev(kind, t, link=link, signal_dbm=None)


def _restored(feed: Any, link: str, t: float) -> Any:
    return feed.ev("connectivity.restored", t, link=link, signal_dbm=-90)


def test_link_reorder_window_is_five_minutes() -> None:
    """§6.3: `LINK_REORDER_WINDOW` (5 min). AMBIGÜEDAD S3B-53: el plan no nombra el módulo;
    se importa de `guardian_domain.reducer`."""
    from datetime import timedelta

    from guardian_domain.reducer import LINK_REORDER_WINDOW

    assert timedelta(minutes=5) == LINK_REORDER_WINDOW


@pytest.mark.parametrize("older_by", [1, 60, 299])
def test_link_event_older_inside_the_window_is_ignored(rk: SimpleNamespace, older_by: int) -> None:
    """S11: un `cellular_lost` que llega tarde, más viejo que el `restored` ya aplicado
    hasta por 5 min, no cambia nada ni produce decisión."""
    feed = rk.feed()
    t = 1000
    events = [_lost(feed, "cellular", t - 400), _restored(feed, "cellular", t)]
    events.append(_lost(feed, "cellular", t - older_by))
    final, steps = rk.run(events)
    assert final.connectivity == ConnectivityState.ONLINE
    assert steps[-1].decisions == ()


@pytest.mark.parametrize("older_by", [301, 3600, 86_400])
def test_link_event_older_than_the_window_is_applied(rk: SimpleNamespace, older_by: int) -> None:
    """ADV-0011-06, -54: uno más viejo que `LINK_REORDER_WINDOW` se aplica en orden de
    llegada."""
    feed = rk.feed()
    t = 100_000
    events = [_lost(feed, "cellular", 10), _restored(feed, "cellular", t)]
    events.append(_lost(feed, "cellular", t - older_by))
    final, steps = rk.run(events)
    assert final.connectivity == ConnectivityState.DEGRADED
    (change,) = rk.of(steps[-1].decisions, StateChanged)
    assert (change.dimension, change.rule_id) == (Dimension.connectivity, "R-020")
    assert change.cause_event_ids == (events[-1].event_id,)


def test_future_dated_link_event_does_not_freeze_the_link(rk: SimpleNamespace) -> None:
    """ADV-0011-54: un `restored` fechado un día en el futuro no deja ciego al enlace: un
    `cellular_lost` real (más viejo que eso por más de 5 min) se aplica."""
    feed = rk.feed()
    events = [_lost(feed, "cellular", 10), _restored(feed, "cellular", 86_400)]
    events.append(_lost(feed, "cellular", 20))
    final, _ = rk.run(events)
    assert final.connectivity == ConnectivityState.DEGRADED
    # Ningún evento de señal toca la seguridad (INV-02).
    assert final.security == N


def test_link_reorder_is_per_link(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [_restored(feed, "cellular", 1000), _lost(feed, "gnss", 990)]
    final, steps = rk.run(events)
    assert final.connectivity == ConnectivityState.DEGRADED
    assert rk.of(steps[-1].decisions, StateChanged)


@pytest.mark.parametrize("event_type", ["tamper.detected", "identity.failed", "config.applied"])
def test_other_p0_in_conflict_does_not_move_the_rule_clock(
    rk: SimpleNamespace, event_type: str
) -> None:
    """ADV-0011-09: un P0 en conflicto que no es pánico no mueve el reloj de reglas ni
    aplica vencimientos. En `SUSPICIOUS` (vence a los 700 s), uno a los 5000 s no baja a
    `NORMAL`, el plazo sigue igual y un evento normal a los 200 s tampoco vence nada."""
    from guardian_domain.reducer import next_deadline

    feed = rk.feed()
    tamper = feed.ev("tamper.detected", 100, sensor_id="tamper-a")
    suspicious, _ = rk.run([tamper])
    assert suspicious.security == SU
    deadline = next_deadline(suspicious)
    assert deadline == rk.at(700)
    late = _conflict(feed.ev(event_type, 5000))
    step = rk.reducer.reduce(suspicious, late)
    _assert_only_r042(rk, step, suspicious, late)
    assert next_deadline(step.state) == deadline
    after = rk.reducer.reduce(step.state, feed.ev("ignition.changed", 200))
    assert after.state.security == SU
    assert rk.of(after.decisions, StateChanged) == []
    # Control: un evento normal a los 5000 s sí vence la evidencia.
    plain = rk.reducer.reduce(suspicious, feed.ev("ignition.changed", 5000))
    assert plain.state.security == N


def test_panic_in_conflict_moves_the_clock_like_any_panic(rk: SimpleNamespace) -> None:
    """§6.3: un pánico en conflicto sí mueve el reloj, como cualquier pánico: sus
    transiciones de seguridad son las de un pánico normal en el mismo instante."""
    feed = rk.feed()
    suspicious, _ = rk.run([feed.ev("tamper.detected", 100, sensor_id="tamper-a")])
    panic = feed.ev("panic.pressed", 5000)
    normal = rk.reducer.reduce(suspicious, panic)
    conflicted = rk.reducer.reduce(suspicious, _conflict(panic))

    def security(step: Any) -> list[tuple[Any, ...]]:
        return [
            (d.from_state, d.to_state, d.rule_id)
            for d in rk.of(step.decisions, StateChanged)
            if d.dimension == Dimension.security
        ]

    assert security(conflicted) == security(normal)
    assert conflicted.state.security == IN


def _closed_panic(rk: SimpleNamespace) -> tuple[Any, Any, Any]:
    """Un pánico abierto, cerrado por el operador y cerrado por R-009: el `incident_id`
    queda en `closed_ids`."""
    feed = rk.feed()
    panic = feed.ev("panic.pressed", 10)
    _, steps = rk.run([panic])
    (incident,) = rk.opened(steps)
    events = [panic, feed.close(20, incident.incident_id), feed.ev("ignition.changed", 2000)]
    final, _ = rk.run(events)
    assert final.security == N
    assert final.incidents == ()
    return final, panic, incident


def test_new_incident_does_not_reuse_a_closed_incident_id(rk: SimpleNamespace) -> None:
    """ADV-0011-57: un pánico en conflicto `event_id_reused` con el `event_id` del pánico
    ya cerrado abre un incidente nuevo con otro `incident_id`: `uuid5(evento:regla:k)` con
    el primer `k` libre. AMBIGÜEDAD S3B-48: el plan no dice si `k` empieza en 0 o en 1."""
    from datetime import timedelta
    from uuid import uuid5

    final, panic, incident = _closed_panic(rk)
    ns = rk.reducer.INCIDENT_NAMESPACE
    assert incident.incident_id == uuid5(ns, f"{panic.event_id}:R-001")
    again = dataclasses.replace(
        panic, conflict=True, occurred_at=panic.occurred_at + timedelta(hours=1)
    )
    step = rk.reducer.reduce(final, again)
    assert step.state.security == IN
    (opened,) = rk.of(step.decisions, IncidentOpened)
    new_id = opened.incident.incident_id
    assert new_id != incident.incident_id
    assert new_id in {uuid5(ns, f"{panic.event_id}:R-001:{k}") for k in (0, 1)}
    assert [i.incident_id for i in step.state.incidents] == [new_id]
    # Un `close` del incidente viejo sigue rechazado: no se confunde con el nuevo.
    close = rk.feed(1).close(3 * HOUR, incident.incident_id)
    rejected = rk.reducer.reduce(step.state, close)
    assert [r.reason for r in rk.of(rejected.decisions, rk.reducer.ActionRejected)] == [
        "incident_not_open"
    ]


def test_second_reuse_takes_the_next_free_k(rk: SimpleNamespace) -> None:
    """Dos reusos seguidos del mismo `event_id` dan tres `incident_id` distintos."""
    from datetime import timedelta

    final, panic, incident = _closed_panic(rk)
    feed = rk.feed(2)
    first = dataclasses.replace(
        panic, conflict=True, occurred_at=panic.occurred_at + timedelta(hours=1)
    )
    state = rk.reducer.reduce(final, first).state
    (open_one,) = state.incidents
    for event in (
        feed.close(2 * HOUR, open_one.incident_id),
        feed.ev("ignition.changed", 2 * HOUR + 1900),
    ):
        state = rk.reducer.reduce(state, event).state
    assert state.incidents == ()
    second = dataclasses.replace(
        panic, conflict=True, occurred_at=panic.occurred_at + timedelta(hours=4)
    )
    step = rk.reducer.reduce(state, second)
    (opened,) = rk.of(step.decisions, IncidentOpened)
    ids = {incident.incident_id, open_one.incident_id, opened.incident.incident_id}
    assert len(ids) == 3
