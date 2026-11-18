"""Tests del tercer verificador del PR #10 (Sprint 3, PR A), sobre ``3784257``.

Los marcados ``xfail(strict=True)`` son problemas nuevos (V3-0010-NN), rojos hoy; la
aserción no se cambia, solo ian puede declarar inválido un test.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from uuid import UUID

from guardian_domain.reducer import (
    SOURCE_LIMIT,
    IncidentOpened,
    InputEvent,
    SensorFaultDetected,
    fold,
)
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
FAILED = {"method": "nfc_pin", "reason": "bad_pin"}
TAMPER = {"sensor_id": "s1", "kind": "enclosure_open"}


def _ev(n: int, kind: str, payload: Mapping[str, object], at: float) -> InputEvent:
    return InputEvent(UUID(int=n), kind, n, T0 + timedelta(seconds=at), "simulation", payload)


def _moving_with_driver() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=False, maintenance_window=False, driver_authenticated=True),
        at=T0,
    )


def test_v3_0010_01_failures_that_formed_evicted_evidence_are_consumed_by_the_close() -> None:
    """Escenario de V0010-03 (tres ``identity.failed`` y un tamper de s1 llevan a ALERT; el
    operador cierra; un solo ``identity.failed`` nuevo y una relectura de s1 no deben abrir
    incidente en RECOVERY), con una diferencia: entre la formación de la evidencia
    ``identity`` y el cierre, s1 se relee ``SOURCE_LIMIT - 1`` veces. El tope de
    ``evidence`` saca la evidencia ``identity``; ``_unconsumed_failures`` ya no encuentra
    el fallo que la formó y no consume ninguno. Con ``af1842d`` (consume todos) pasa."""
    events = [
        _ev(1, "identity.failed", FAILED, 0),
        _ev(2, "identity.failed", FAILED, 1),
        _ev(3, "identity.failed", FAILED, 2),
        _ev(4, "tamper.detected", TAMPER, 3),
    ]
    events += [
        _ev(100 + k, "tamper.detected", TAMPER, 4 + k * 0.5) for k in range(SOURCE_LIMIT - 1)
    ]
    s, _ = fold(_moving_with_driver(), events)
    assert s.security is SecurityState.ALERT
    close = {
        "incident_id": str(s.incidents[0].incident_id),
        "action": "close",
        "actor_kind": "operator",
        "actor_ref": "opr-" + "c" * 32,
        "session_id": "00000000-0000-4000-8000-0000000000cc",
        "channel": "remote_signed",
    }
    s, _ = fold(s, [_ev(5000, "incident.action", close, 200)])
    assert s.security is SecurityState.RECOVERY
    s, steps = fold(
        s, [_ev(5001, "identity.failed", FAILED, 210), _ev(5002, "tamper.detected", TAMPER, 211)]
    )
    assert s.security is SecurityState.RECOVERY
    assert not any(isinstance(d, IncidentOpened) for st in steps for d in st.decisions)


def test_v3_0010_02_fault_cap_drops_the_open_door_of_the_evicted_sensor() -> None:
    """Rama de V0010-02 que ningún test mata (mutantes ``_Faults.commit`` 9 y
    ``_Faults.mark`` 15 sobreviven en el CI de ``3784257``). En los tests existentes la
    puerta del sensor más viejo ya salió por el tope de ``doors_open`` antes de que el tope
    de fallas lo descarte. Aquí X se reabre antes de quedar STUCK: queda al final de
    ``doors_open`` aunque es la primera falla. Cuando C es la falla 33, el tope descarta X
    y su puerta tiene que salir; si queda, R-040 declara X otra vez en el evento siguiente."""
    from guardian_domain.state import STATE_COLLECTION_LIMIT

    def door(n: int, sensor: str, at: float) -> InputEvent:
        return _ev(n, "door.opened", {"door": "cargo", "sensor_id": sensor}, at)

    def tick(n: int, at: float) -> InputEvent:
        return _ev(n, "motion.changed", {"moving": True}, at)

    others = [f"b{i:02d}" for i in range(STATE_COLLECTION_LIMIT - 1)]
    events = [door(1, "x", 0)]
    events += [door(10 + i, sensor, 50 + i) for i, sensor in enumerate(others)]
    events += [door(2, "x", 90), tick(3, 125), tick(4, 300), door(5, "c", 301), tick(6, 430)]
    s, _ = fold(_moving_with_driver(), events)
    assert "x" not in s.fault_order
    assert {d.sensor_id for d in s.doors_open} == {*others[1:], "c"}
    step = fold(s, [tick(7, 440)])[1][0]
    assert not any(isinstance(d, SensorFaultDetected) for d in step.decisions)
