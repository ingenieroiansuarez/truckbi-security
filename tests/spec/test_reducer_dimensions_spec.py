"""Especificación de conectividad (R-020), energía (R-030) y salud (R-040, R-041).

Fuente: SPRINT-03-PLAN §4.4 (R-020: sin señales perdidas ONLINE, una DEGRADED, dos
OFFLINE, nunca toca la seguridad ni la evidencia; R-030; R-040 puerta abierta en marcha
durante `door_stuck_after_s`; R-041; "Salud FAULT no tiene disparo en el PR A") y
ADR-0010 reglas 2 y 4.

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

# isort: split
from guardian_domain.reducer import SensorFaultDetected, StateChanged
from guardian_domain.rules import RuleConfig
from guardian_domain.state import (
    ConnectivityState,
    Dimension,
    HealthState,
    PowerState,
    SecurityState,
    SensorStatus,
)

pytestmark = pytest.mark.spec

ON, DG, OFF = ConnectivityState.ONLINE, ConnectivityState.DEGRADED, ConnectivityState.OFFLINE
MAIN, BACKUP, LOW = PowerState.MAIN, PowerState.BACKUP, PowerState.LOW_POWER


def _lost(feed: Any, link: str, t: float) -> Any:
    kind = "connectivity.cellular_lost" if link == "cellular" else "connectivity.gnss_lost"
    return feed.ev(kind, t, link=link, signal_dbm=None)


def _restored(feed: Any, link: str, t: float) -> Any:
    return feed.ev("connectivity.restored", t, link=link, signal_dbm=-90)


def _dim(rk: SimpleNamespace, steps: Any, dimension: Dimension) -> list[tuple[Any, Any, str]]:
    return [(c[1], c[2], c[3]) for c in rk.changes(steps, dimension)]


# ---------------------------------------------------------------------------
# R-020: conectividad
# ---------------------------------------------------------------------------


def test_r020_one_lost_is_degraded_two_is_offline_and_back(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        _lost(feed, "cellular", 10),
        _lost(feed, "gnss", 20),
        _restored(feed, "cellular", 30),
        _restored(feed, "gnss", 40),
    ]
    final, steps = rk.run(events)
    assert _dim(rk, steps, Dimension.connectivity) == [
        (ON, DG, "R-020"),
        (DG, OFF, "R-020"),
        (OFF, DG, "R-020"),
        (DG, ON, "R-020"),
    ]
    for event, step in zip(events, steps, strict=True):
        (change,) = rk.of(step.decisions, StateChanged)
        assert change.cause_event_ids == (event.event_id,)
    assert final.connectivity == ON
    assert _dim(rk, steps, Dimension.security) == []


@pytest.mark.parametrize("link", ["cellular", "gnss"])
def test_r020_repeated_loss_of_the_same_link_changes_nothing(
    rk: SimpleNamespace, link: str
) -> None:
    feed = rk.feed()
    events = [_lost(feed, link, 10), _lost(feed, link, 20), _lost(feed, link, 30)]
    final, steps = rk.run(events)
    assert final.connectivity == DG
    assert steps[1].decisions == ()
    assert steps[2].decisions == ()


@pytest.mark.parametrize("link", ["cellular", "gnss"])
def test_r020_restore_of_a_link_that_was_not_lost_changes_nothing(
    rk: SimpleNamespace, link: str
) -> None:
    feed = rk.feed()
    final, steps = rk.run([_restored(feed, link, 10)])
    assert final.connectivity == ON
    assert steps[0].decisions == ()


def test_r020_restore_of_the_other_link_keeps_degraded(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [_lost(feed, "cellular", 10), _restored(feed, "gnss", 20)]
    assert rk.run(events)[0].connectivity == DG


@pytest.mark.parametrize("first", ["cellular", "gnss"])
def test_r020_initial_offline_means_both_links_lost(rk: SimpleNamespace, first: str) -> None:
    second = "gnss" if first == "cellular" else "cellular"
    feed = rk.feed()
    start = rk.initial(connectivity=OFF)
    events = [_restored(feed, first, 10), _restored(feed, second, 20)]
    final, steps = rk.run(events, start)
    assert _dim(rk, steps, Dimension.connectivity) == [(OFF, DG, "R-020"), (DG, ON, "R-020")]
    assert final.connectivity == ON


def test_r020_never_touches_security_even_unattended(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [_lost(feed, "cellular", 10), _lost(feed, "gnss", 11)]
    events += [_restored(feed, "gnss", 12), _lost(feed, "gnss", 13)]
    final, steps = rk.run(events, rk.initial(parked=True))
    assert final.security == SecurityState.NORMAL
    assert final.incidents == ()
    assert all(c[0] == Dimension.connectivity for c in rk.changes(steps))


# ---------------------------------------------------------------------------
# R-030: energía
# ---------------------------------------------------------------------------


def test_r030_main_lost_backup_low_battery_and_restored(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("power.main_lost", 10),
        feed.ev("power.low_battery", 20),
        feed.ev("power.main_restored", 30),
    ]
    final, steps = rk.run(events, rk.initial(driver=True))
    assert _dim(rk, steps, Dimension.power) == [
        (MAIN, BACKUP, "R-030"),
        (BACKUP, LOW, "R-030"),
        (LOW, MAIN, "R-030"),
    ]
    assert final.power == MAIN


def test_r030_low_battery_on_main_changes_nothing(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    final, steps = rk.run([feed.ev("power.low_battery", 10)])
    assert final.power == MAIN
    assert _dim(rk, steps, Dimension.power) == []


def test_r030_restored_from_backup_and_repeated_loss(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("power.main_lost", 10),
        feed.ev("power.main_lost", 20),
        feed.ev("power.main_restored", 30),
        feed.ev("power.main_restored", 40),
    ]
    final, steps = rk.run(events, rk.initial(driver=True))
    assert _dim(rk, steps, Dimension.power) == [(MAIN, BACKUP, "R-030"), (BACKUP, MAIN, "R-030")]
    assert final.power == MAIN


@pytest.mark.parametrize("power", [BACKUP, LOW])
def test_r030_initial_power_is_honoured(rk: SimpleNamespace, power: PowerState) -> None:
    feed = rk.feed()
    final, steps = rk.run([feed.ev("power.main_restored", 10)], rk.initial(power=power))
    assert _dim(rk, steps, Dimension.power) == [(power, MAIN, "R-030")]
    assert final.power == MAIN


def test_r030_restoring_power_does_not_lower_security(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("power.main_lost", 10), feed.ev("power.main_restored", 20)]
    final, _ = rk.run(events, rk.initial(parked=True))
    assert final.security == SecurityState.ALERT
    assert final.power == MAIN


# ---------------------------------------------------------------------------
# R-040 y R-041: sensor de puerta pegado
# ---------------------------------------------------------------------------


def _stuck_events(feed: Any, *, sensor: str = "door-sleeper-1", tick: float = 140) -> list[Any]:
    return [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10, door="sleeper", sensor_id=sensor),
        feed.ev("motion.changed", tick, moving=True, speed_kph=55),
    ]


def test_r040_door_open_while_moving_for_the_limit_is_stuck(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = _stuck_events(feed)
    final, steps = rk.run(events)
    assert final.health == HealthState.DEGRADED
    assert dict(final.sensors)["door-sleeper-1"] == SensorStatus.STUCK
    assert [s for s, _ in final.sensors] == sorted(s for s, _ in final.sensors)
    (fault,) = rk.of(steps[2].decisions, SensorFaultDetected)
    assert (fault.sensor_id, fault.fault) == ("door-sleeper-1", "stuck")
    assert fault.rule_id == "R-040"
    assert fault.cause_event_ids == (events[2].event_id,)
    (change,) = rk.of(steps[2].decisions, StateChanged)
    assert (change.dimension, change.from_state, change.to_state, change.rule_id) == (
        Dimension.health,
        HealthState.HEALTHY,
        HealthState.DEGRADED,
        "R-040",
    )
    assert change.cause_event_ids == (events[2].event_id,)
    assert final.security == SecurityState.NORMAL


def test_r040_not_before_the_limit(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    final, steps = rk.run(_stuck_events(feed, tick=10 + 119))
    assert final.health == HealthState.HEALTHY
    assert rk.of(rk.decisions(steps), SensorFaultDetected) == []


def test_r040_limit_is_configurable(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = _stuck_events(feed, tick=10 + 31)
    assert rk.run(events, None, RuleConfig(door_stuck_after_s=30))[0].health == HealthState.DEGRADED
    assert rk.run(events)[0].health == HealthState.HEALTHY


def test_r040_door_closed_in_time_is_not_stuck(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = _stuck_events(feed, tick=60)
    events.append(feed.ev("door.closed", 70, door="sleeper", sensor_id="door-sleeper-1"))
    events.append(feed.ev("motion.changed", 400, moving=True, speed_kph=60))
    assert rk.run(events)[0].health == HealthState.HEALTHY


def test_r040_vehicle_stopped_in_time_is_not_stuck(rk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3-16: no se dice si la marcha se acumula entre paradas; solo se fija que
    detenerse antes del límite y quedarse detenido no la marca."""
    feed = rk.feed()
    events = _stuck_events(feed, tick=60)
    events.append(feed.ev("motion.changed", 70, moving=False, speed_kph=0))
    events.append(feed.ev("ignition.changed", 1000, ignition_on=False))
    assert rk.run(events, rk.initial(driver=True))[0].health == HealthState.HEALTHY


def test_r040_door_open_while_parked_is_not_stuck(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("door.opened", 10), feed.ev("ignition.changed", 10000)]
    assert rk.run(events, rk.initial(parked=True, driver=True))[0].health == HealthState.HEALTHY


def test_r040_is_reported_once(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = _stuck_events(feed)
    events += [feed.ev("motion.changed", t, moving=True, speed_kph=50) for t in (400, 800, 5000)]
    _, steps = rk.run(events)
    assert len(rk.of(rk.decisions(steps), SensorFaultDetected)) == 1
    assert len(rk.changes(steps, Dimension.health)) == 1


def test_r041_door_closed_of_stuck_sensor_recovers(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = _stuck_events(feed)
    closed = feed.ev("door.closed", 200, door="sleeper", sensor_id="door-sleeper-1")
    final, steps = rk.run([*events, closed])
    assert final.health == HealthState.HEALTHY
    assert dict(final.sensors).get("door-sleeper-1", SensorStatus.OK) == SensorStatus.OK
    (change,) = rk.of(steps[-1].decisions, StateChanged)
    assert (change.from_state, change.to_state, change.rule_id) == (
        HealthState.DEGRADED,
        HealthState.HEALTHY,
        "R-041",
    )
    assert change.cause_event_ids == (closed.event_id,)


def test_r041_health_stays_degraded_while_another_sensor_is_stuck(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10, door="sleeper", sensor_id="door-a"),
        feed.ev("door.opened", 20, door="cargo", sensor_id="door-b"),
        feed.ev("motion.changed", 200, moving=True, speed_kph=55),
        feed.ev("door.closed", 210, door="sleeper", sensor_id="door-a"),
    ]
    mid, steps = rk.run(events)
    assert mid.health == HealthState.DEGRADED
    assert dict(mid.sensors)["door-b"] == SensorStatus.STUCK
    assert len(rk.of(rk.decisions(steps), SensorFaultDetected)) == 2
    events.append(feed.ev("door.closed", 220, door="cargo", sensor_id="door-b"))
    final, steps = rk.run(events)
    assert final.health == HealthState.HEALTHY
    assert _dim(rk, steps, Dimension.health) == [
        (HealthState.HEALTHY, HealthState.DEGRADED, "R-040"),
        (HealthState.DEGRADED, HealthState.HEALTHY, "R-041"),
    ]


def test_door_closed_of_a_healthy_sensor_changes_no_health(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    final, steps = rk.run([feed.ev("door.opened", 10), feed.ev("door.closed", 20)])
    assert final.health == HealthState.HEALTHY
    assert _dim(rk, steps, Dimension.health) == []


def test_fault_is_not_reachable_in_pr_a(rk: SimpleNamespace) -> None:
    """Salud FAULT no tiene disparo en el PR A (llega con las señales del store, PR B).

    Ni un `device.sensor_fault` inyectado (derivado, se ignora) la produce.
    """
    feed = rk.feed()
    events = _stuck_events(feed)
    events += [
        feed.ev("device.sensor_fault", 300, sensor_id="door-sleeper-1", fault="missing"),
        feed.ev("device.sensor_fault", 301, sensor_id="cam-cabin", fault="unknown"),
        feed.ev("door.opened", 310, sensor_id="door-b"),
        feed.ev("motion.changed", 2000, moving=True, speed_kph=10),
    ]
    final, steps = rk.run(events)
    assert HealthState.FAULT not in [s.state.health for s in steps]
    assert final.health == HealthState.DEGRADED
