"""Reproducciones adversariales del PR #2 (enfoques C, G, E). Cada test FALLA hoy.

Rama adv/2-CGE. No modifica código de producción.

Incorporado al repo en ``tests/adversarial/`` sin cambiar aserciones, salvo
``test_adv57`` (marcado ADAPTADO). Ahora todos deben pasar.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from _support.payloads import PAYLOADS
from guardian_adapters.simulated import SIMULATION_IDENTITY, SimulatedSensorSource
from guardian_contracts import ContractViolation, load_scenario, serialize_event, validate_event
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_edge.runner import EPOCH, run_scenario

ROOT = Path(__file__).resolve().parents[2]
ENVELOPE: dict[str, Any] = {
    "schema_version": "1.0",
    "event_id": "00000000-0000-4000-8000-0000000000aa",
    "tenant_id": "sim-tenant",
    "device_id": "sim-device-01",
    "vehicle_id": "sim-vehicle-01",
    "boot_id": "00000000-0000-4000-8000-0000000000bb",
    "sequence": 0,
    "occurred_at": "2026-01-01T00:00:00Z",
    "clock_uncertainty_ms": 0,
}


def _inv01_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "inv01", ROOT / "tests/invariants/test_inv01_no_actuation.py"
    )
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------- ADV-0002-50: el detector de INV-01 (a) no ve rutas de actuación comunes ----------
@pytest.mark.parametrize(
    "name",
    [
        "socket.AF_CAN",  # escritura CAN cruda con la librería estándar, sin dependencias
        "CAN_RAW",
        "can_send",
        "cortar_motor",
        "corte_motor",
        "inhibir_arranque",
        "bloquear_puertas",
        "kill_switch",
        "fuel_cut",
        "engine_stop",
        "stop_engine",
        "disable_ignition",
        "starter_relay_off",
        "set_digital_output",
    ],
)
def test_adv50_detector_catches_actuation_names(name: str) -> None:
    assert _inv01_module().FORBIDDEN_WORDS.search(name), name


# ---------- ADV-0002-51: exención por archivo completo y '#' dentro de cadenas ----------
def _fake_repo(tmp_path: Path, rel: str, code: str) -> Any:
    mod = _inv01_module()
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(code, encoding="utf-8")
    mod.ROOT = tmp_path
    mod.SOURCE_ROOTS = [tmp_path / "packages", tmp_path / "apps"]
    return mod


def test_adv51_whole_file_exemption_hides_actuator(tmp_path: Path) -> None:
    mod = _fake_repo(
        tmp_path,
        "packages/adapters/src/guardian_adapters/__init__.py",
        "def send_can_frame(bus):\n    bus.write(b'immobilize')\n",
    )
    with pytest.raises(AssertionError):
        mod.test_no_actuation_identifiers_in_code()


def test_adv51_hash_inside_string_hides_actuator(tmp_path: Path) -> None:
    mod = _fake_repo(
        tmp_path,
        "packages/adapters/src/guardian_adapters/out.py",
        'TAG = "#"; send_can_frame(bus)\n',
    )
    with pytest.raises(AssertionError):
        mod.test_no_actuation_identifiers_in_code()


# ---------- ADV-0002-52: import-linter INV-01 no prohíbe socket/serial/scapy en adapters ----
def test_adv52_import_linter_forbids_raw_can_transports() -> None:
    cfg = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    inv01 = cfg.split('name = "INV-01 (a)')[1]
    forbidden = inv01.split("forbidden_modules = [")[1].split("]")[0]
    for module in ('"socket"', '"serial"', '"scapy"', '"canopen"', '"pyvit"'):
        assert module in forbidden, module


# ---------- ADV-0002-53: el puerto SensorSource emite acciones de operador y configuración ----
def _source() -> SimulatedSensorSource:
    return SimulatedSensorSource(
        SIMULATION_IDENTITY, VirtualClock(EPOCH), DeterministicIdGenerator(1)
    )


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [
        (
            "incident.action",
            {
                "incident_id": "00000000-0000-4000-8000-000000000002",
                "action": "close",
                "actor_kind": "operator",
                "actor_ref": "opr-" + "0" * 32,
                "session_id": "00000000-0000-4000-8000-000000000003",
                "channel": "remote_signed",
            },
        ),
        ("config.applied", PAYLOADS["config.applied"]),
        ("maintenance.window_opened", PAYLOADS["maintenance.window_opened"]),
        ("identity.authenticated", PAYLOADS["identity.authenticated"]),
    ],
)
def test_adv53_sensor_source_rejects_non_sensor_inputs(
    event_type: str, payload: dict[str, Any]
) -> None:
    with pytest.raises(ContractViolation):
        _source().emit(event_type, payload)


# ---------- ADV-0002-54: enteros como float evaden ±(2^53 - 1) y la forma canónica ----------
def _event(event_type: str, payload: dict[str, Any], source: str) -> dict[str, Any]:
    return {**ENVELOPE, "event_type": event_type, "source": source, "payload": payload}


def test_adv54_float_integer_beyond_safe_range_is_rejected() -> None:
    payload = {**PAYLOADS["config.applied"], "config_version": 1e300}
    with pytest.raises(ContractViolation):
        validate_event(_event("config.applied", payload, "edge"))


def test_adv54_canonical_form_is_unique_for_integers() -> None:
    a = copy.deepcopy(PAYLOADS["identity.failed"])
    b = {**a, "attempt_count": float(a["attempt_count"])}  # type: ignore[arg-type]
    ea = validate_event(_event("identity.failed", a, "edge"))
    eb = validate_event(_event("identity.failed", b, "edge"))
    assert serialize_event(ea) == serialize_event(eb)


# ---------- ADV-0002-55: semilla float: validate dice ok, run revienta con TypeError ----------
def test_adv55_float_seed_is_contract_violation(tmp_path: Path) -> None:
    s = json.loads((ROOT / "scenarios/S06_dual_signal_loss_not_theft.json").read_text("utf-8"))
    s["seed"] = 1.0
    path = tmp_path / "S06_x.json"
    path.write_text(json.dumps(s), encoding="utf-8")
    try:
        run_scenario(load_scenario(path))
    except ContractViolation:
        return
    except TypeError as exc:
        pytest.fail(f"excepción no de contrato: {exc}")
    pytest.fail("la semilla 1.0 se aceptó")


def test_adv55_cli_float_seed_exit_is_controlled(tmp_path: Path) -> None:
    s = json.loads((ROOT / "scenarios/S06_dual_signal_loss_not_theft.json").read_text("utf-8"))
    s["seed"] = 1.0
    path = tmp_path / "S06_x.json"
    path.write_text(json.dumps(s), encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "guardian_edge", "scenario", "run", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert "Traceback" not in r.stderr, r.stderr[-300:]


# ---------- ADV-0002-56: claves con forma de PIN/UID/cédula se copian en el mensaje ----------
@pytest.mark.parametrize("key", ["4821", "04a2b3c4d5e6f7", "1023456789"])
def test_adv56_sensitive_looking_key_not_in_error(key: str) -> None:
    payload = {**PAYLOADS["door.opened"], "x": {key: float("inf")}}
    with pytest.raises(ContractViolation) as info:
        validate_event(_event("door.opened", payload, "simulation"))
    assert key not in str(info.value)


# ---------- ADV-0002-57: at_seconds sub-microsegundo se entrega fuera de orden ----------
def test_adv57_delivery_follows_at_seconds(tmp_path: Path) -> None:
    # ADAPTADO por el autor (ver docs/revisiones/PR-0002.md, ADV-0002-57): el original
    # exigía la otra corrección propuesta (ordenar por el valor exacto); el reloj tiene
    # resolución de 1 µs y se eligió rechazar en la frontera. El test original está
    # literal en docs/revisiones/PR-0002/adversario-2-C-G-E-tests.py.txt. Lo decide el
    # verificador o ian.
    s = json.loads((ROOT / "scenarios/S06_dual_signal_loss_not_theft.json").read_text("utf-8"))
    first = s["events"][0]
    s["events"] = [{**first, "at_seconds": 4e-7}, {**first, "at_seconds": 1e-7}]
    path = tmp_path / "S06_y.json"
    path.write_text(json.dumps(s), encoding="utf-8")
    with pytest.raises(ContractViolation, match="1 µs"):
        load_scenario(path)
