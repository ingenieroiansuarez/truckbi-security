"""Tests del verificador del PR #10 (Sprint 3, PR A).

CDX-0010-01 no traía test rojo: el primero lo fija (al actualizar un incidente existente,
R-004 suma como fuentes toda la evidencia vigente, no solo el evento actual). Los marcados
``xfail(strict=True)`` son problemas nuevos del verificador (V0010-NN), rojos hoy; la
aserción no se cambia, solo ian puede declarar inválido un test.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from guardian_domain.reducer import (
    IncidentOpened,
    IncidentUpdated,
    InputEvent,
    SensorFaultDetected,
    fold,
    reduce,
)
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
    SensorStatus,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _state() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _ev(n: int, kind: str, payload: Mapping[str, object], at: float) -> InputEvent:
    return InputEvent(UUID(int=n), kind, n, T0 + timedelta(seconds=at), "simulation", payload)


def test_cdx_0010_01_r004_update_adds_all_current_evidence() -> None:
    """Tamper s1 + s2 abren por R-004 un incidente ``tamper`` con {1, 2}. Una puerta
    desatendida (R-002) abre otro ``unauthorized_entry`` solo con {3}. Un tercer tamper
    dispara R-004 de nuevo; la clase prioritaria es ``tamper`` y el incidente existe: sus
    fuentes deben quedar con toda la evidencia vigente, también la puerta (3)."""
    events = [
        _ev(1, "tamper.detected", {"sensor_id": "enc-1", "kind": "enclosure_open"}, 0),
        _ev(2, "tamper.detected", {"sensor_id": "enc-2", "kind": "enclosure_open"}, 1),
        _ev(3, "door.opened", {"door": "cargo", "sensor_id": "door-1"}, 2),
        _ev(4, "tamper.detected", {"sensor_id": "enc-3", "kind": "enclosure_open"}, 3),
    ]
    final, steps = fold(_state(), events)
    [opened] = [d for d in steps[1].decisions if isinstance(d, IncidentOpened)]
    assert opened.incident.kind == "tamper"
    assert opened.incident.rule_id == "R-004"
    [updated] = [d for d in steps[3].decisions if isinstance(d, IncidentUpdated)]
    assert updated.rule_id == "R-004"
    assert updated.incident.incident_id == opened.incident.incident_id
    assert set(updated.incident.source_event_ids) == {UUID(int=n) for n in (1, 2, 3, 4)}
    [tamper] = [i for i in final.incidents if i.kind == "tamper"]
    assert set(tamper.source_event_ids) == {UUID(int=n) for n in (1, 2, 3, 4)}


def test_v0010_02_sensor_cap_drops_the_oldest_and_does_not_reemit_faults() -> None:
    """ADR-0016 decisión 4: "se descarta el más viejo". ``_set_sensor`` ordena por
    ``sensor_id`` y recorta la cola: descarta el de menor nombre. Con más de 32 puertas
    pegadas, una puerta sigue en ``doors_open`` sin estar en ``sensors`` y R-040 la vuelve
    a declarar pegada en cada evento: ``device.sensor_fault`` repetido sin fin."""
    n = 0

    def ev(kind: str, payload: Mapping[str, object], at: float) -> InputEvent:
        nonlocal n
        n += 1
        return _ev(n, kind, payload, at)

    s = GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=False, maintenance_window=False, driver_authenticated=True),
        at=T0,
    )
    s = reduce(s, ev("door.opened", {"door": "cargo", "sensor_id": "z-old"}, 0)).state
    s = reduce(s, ev("door.opened", {"door": "cargo", "sensor_id": "probe"}, 500)).state
    for i in range(32):
        s = reduce(
            s, ev("door.opened", {"door": "cargo", "sensor_id": f"b-{i:02d}"}, 600 + i)
        ).state
    s = reduce(s, ev("door.closed", {"door": "cargo", "sensor_id": "none"}, 2000)).state
    # El más viejo es ``z-old``: es el que debía salir.
    assert s.sensor("z-old") is SensorStatus.OK
    later = [
        reduce(s, ev("door.closed", {"door": "cargo", "sensor_id": "none"}, 2100 + k))
        for k in range(3)
    ]
    assert all(
        not any(isinstance(d, SensorFaultDetected) for d in step.decisions) for step in later
    )


def _parked_state(*, driver: bool) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=not driver, maintenance_window=False, driver_authenticated=driver),
        at=T0,
    )


def test_v0010_03_pre_close_identity_failures_do_not_reopen_in_recovery() -> None:
    """Variante de ADV-0010-01. Tres ``identity.failed`` y un tamper (s1) llevan a ALERT; el
    operador cierra y se pasa a RECOVERY con la evidencia consumida. Un solo
    ``identity.failed`` nuevo (1 de 3) suma con los tres de antes del cierre y reactiva la
    clave ``identity``; con una relectura de s1, R-004 abre otro incidente."""
    failed = {"method": "nfc_pin", "reason": "bad_pin"}
    tamper = {"sensor_id": "s1", "kind": "enclosure_open"}
    s, _ = fold(
        _parked_state(driver=True),
        [
            _ev(1, "identity.failed", failed, 0),
            _ev(2, "identity.failed", failed, 1),
            _ev(3, "identity.failed", failed, 2),
            _ev(4, "tamper.detected", tamper, 3),
        ],
    )
    assert s.security is SecurityState.ALERT
    close = {
        "incident_id": str(s.incidents[0].incident_id),
        "action": "close",
        "actor_kind": "operator",
        "actor_ref": "opr-" + "c" * 32,
        "session_id": "00000000-0000-4000-8000-0000000000cc",
        "channel": "remote_signed",
    }
    s, _ = fold(s, [_ev(5, "incident.action", close, 20)])
    assert s.security is SecurityState.RECOVERY
    s, steps = fold(
        s, [_ev(6, "identity.failed", failed, 30), _ev(7, "tamper.detected", tamper, 31)]
    )
    assert s.security is SecurityState.RECOVERY
    assert not any(isinstance(d, IncidentOpened) for st in steps for d in st.decisions)


@pytest.mark.xfail(
    strict=True,
    reason="V0010-04: una ventana descartada por el tope y reabierta vuelve a durar 12 h",
)
def test_v0010_04_window_evicted_by_the_cap_cannot_be_renewed() -> None:
    """ADV-0010-53 se corrigió midiendo el límite desde la ventana que sigue en el estado.
    Si 32 ventanas más la sacan del estado (``STATE_COLLECTION_LIMIT``) y se cierran,
    reabrir ``wid`` a las 11 h la renueva por 12 h más: a las 20 h una puerta desatendida no
    alerta, aunque ``wid`` se abrió por primera vez hace 20 h (ADR-0010 regla 7)."""
    wid = "00000000-0000-4000-8000-00000000d530"
    n = 100

    def ev(kind: str, payload: Mapping[str, object], at: float) -> InputEvent:
        nonlocal n
        n += 1
        return _ev(n, kind, payload, at)

    def window(kind: str, window_id: str, at: float) -> InputEvent:
        body = {"window_id": window_id, "expires_at": "2027-01-01T00:00:00Z"}
        return ev(f"maintenance.window_{kind}", body, at)

    s = _parked_state(driver=False)
    s = reduce(s, window("opened", wid, 0)).state
    others = [str(UUID(int=10**6 + j)) for j in range(32)]
    for j, other in enumerate(others):
        s = reduce(s, window("opened", other, 1 + j)).state
    for j, other in enumerate(others):
        s = reduce(s, window("closed", other, 40 + j)).state
    s = reduce(s, window("opened", wid, 11 * 3600)).state
    step = reduce(s, ev("door.opened", {"door": "cargo", "sensor_id": "d1"}, 20 * 3600))
    assert step.state.security is SecurityState.ALERT
