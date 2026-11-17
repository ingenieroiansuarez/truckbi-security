"""Tests del segundo verificador del PR #10 (Sprint 3, PR A), sobre ``af1842d``.

Los marcados ``xfail(strict=True)`` son problemas nuevos (V2-0010-NN), rojos hoy; la
aserción no se cambia, solo ian puede declarar inválido un test.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from uuid import UUID

import pytest

from guardian_domain.reducer import IncidentOpened, InputEvent, SensorFaultDetected, fold, reduce
from guardian_domain.state import (
    STATE_COLLECTION_LIMIT,
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]
FAILED = {"method": "nfc_pin", "reason": "bad_pin"}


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


def _tamper(sensor_id: str) -> dict[str, object]:
    return {"sensor_id": sensor_id, "kind": "enclosure_open"}


def _close(state: GuardianState, n: int, at: float) -> InputEvent:
    body = {
        "incident_id": str(state.incidents[0].incident_id),
        "action": "close",
        "actor_kind": "operator",
        "actor_ref": "opr-" + "c" * 32,
        "session_id": "00000000-0000-4000-8000-0000000000cc",
        "channel": "remote_signed",
    }
    return _ev(n, "incident.action", body, at)


def test_v2_0010_01_sub_threshold_identity_failures_are_not_consumed_by_the_close() -> None:
    """Dos tamper (s1, s2) llevan a ALERT por R-004. Durante el ALERT hay dos
    ``identity.failed`` (2 de 3: no son evidencia, no están en ningún incidente). El operador
    cierra. Un tercer ``identity.failed`` dentro de la ventana completa el umbral con una
    tentativa posterior al cierre, y un tamper de un sensor nuevo (s9) es otra evidencia
    nueva: dos evidencias nuevas en RECOVERY abren incidente (control: si los dos fallos
    llegan segundos después del cierre, sí se abre)."""
    s, _ = fold(
        _moving_with_driver(),
        [
            _ev(1, "tamper.detected", _tamper("s1"), 0),
            _ev(2, "tamper.detected", _tamper("s2"), 1),
            _ev(3, "identity.failed", FAILED, 5),
            _ev(4, "identity.failed", FAILED, 6),
        ],
    )
    assert s.security is SecurityState.ALERT
    s, _ = fold(s, [_close(s, 5, 20)])
    assert s.security is SecurityState.RECOVERY
    s, steps = fold(
        s, [_ev(6, "identity.failed", FAILED, 30), _ev(7, "tamper.detected", _tamper("s9"), 31)]
    )
    assert any(isinstance(d, IncidentOpened) for st in steps for d in st.decisions)
    assert s.security is SecurityState.ALERT


def _load_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "reducer_load_v2", ROOT / "tools" / "perf" / "reducer_load.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.xfail(
    strict=True,
    reason="V2-0010-02: el perfil distinct ya no llega al tope de puertas ni al de sensores "
    "(20 identificadores de puerta < 32)",
)
def test_v2_0010_02_distinct_profile_reaches_the_door_and_sensor_caps() -> None:
    """V0010-07 pedía que ``distinct`` ejercitara la colección de sensores en falla y su
    tope, que es el código que cambió V0010-02. Con 20 puertas el estado queda en 20
    sensores y 20 puertas: ni el tope de sensores ni el de puertas (que antes sí se
    alcanzaba, 32) se ejercitan."""
    result = _load_tool().run_distinct(12_000)
    assert result["sensors_in_state"] == STATE_COLLECTION_LIMIT
    assert result["doors_in_state"] == STATE_COLLECTION_LIMIT


@pytest.mark.xfail(
    strict=True,
    reason="V2-0010-03: con más de 32 puertas abiertas, el tope de doors_open reinicia su "
    "tiempo abierto y R-040 no declara ninguna",
)
def test_v2_0010_03_more_open_doors_than_the_cap_still_detects_stuck() -> None:
    """En marcha, 40 puertas que reportan ``door.opened`` en ciclo durante 10 minutos (el
    umbral de R-040 es 120 s). El tope de ``doors_open`` saca la más vieja y su reapertura
    entra con ``since`` nuevo: ninguna llega al umbral y no hay ningún
    ``SensorFaultDetected``. Con 20 puertas, las 20 quedan STUCK."""
    s = _moving_with_driver()
    faults = 0
    for n in range(1, 30_001):
        body = {"door": "cargo", "sensor_id": f"door-{n % 40}"}
        step = reduce(s, _ev(n, "door.opened", body, n / 50))
        s = step.state
        faults += sum(isinstance(d, SensorFaultDetected) for d in step.decisions)
    assert faults > 0
