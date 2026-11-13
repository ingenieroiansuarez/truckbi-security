"""Tests adversariales del PR #2, enfoques A (corrección) y B (calidad de los tests).

Escritos por el adversario A/B (ADV-0002-NN). Los marcados ``ROJO`` fallan contra la
rama ``feat/sprint-01-esqueleto-contratos-reloj`` en 950debb y reproducen un hallazgo.
Los marcados ``MUTANTE`` pasan hoy y matan un mutante que la suite actual deja vivo.
Datos 100 % sintéticos: los "PIN" y "UID" se arman en tiempo de ejecución.

Incorporado al repo en ``tests/adversarial/`` sin cambiar aserciones, salvo los cuatro tests
marcados ADAPTADO. Ahora todos deben pasar.
"""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from jsonschema import FormatChecker

from guardian_contracts import (
    ContractViolation,
    GuardianEvent,
    parse_event,
    serialize_event,
    validate_event,
    validate_scenario,
)
from guardian_contracts._schemas import assert_format_enforced
from guardian_edge.cli import main
from guardian_edge.runner import run_scenario

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "packages" / "contracts" / "examples" / "valid" / "connectivity-gnss-lost.json"
S06 = ROOT / "scenarios" / "S06_dual_signal_loss_not_theft.json"

# Valores con forma de PIN (dígitos) y de UID NFC de 7 bytes en hex minúscula, armados
# en tiempo de ejecución para que sean obviamente sintéticos.
FAKE_PIN = "".join(str(d) for d in (4, 8, 1, 5))
FAKE_UID = "04" + "a1b2c3d4e5f6"


def _event() -> dict[str, Any]:
    return json.loads(EXAMPLE.read_text("utf-8"))


def _scenario() -> dict[str, Any]:
    return json.loads(S06.read_text("utf-8"))


# --------------------------------------------------------------------------- ADV-0002-01
@pytest.mark.parametrize("secret", [FAKE_PIN, FAKE_UID], ids=["pin", "uid"])
def test_rojo_issue_path_does_not_echo_sensitive_key_from_raw_json(secret: str) -> None:
    """ROJO. errors.py promete no copiar a los mensajes ninguna clave arbitraria.

    Una clave con forma de PIN o de UID en minúscula pasa ``_SAFE_KEY`` y se imprime
    tal cual en ``Issue.path`` y en ``str(exc)`` (lo que la CLI y los logs muestran).
    """
    raw = json.dumps(_event()).replace('"payload": {', f'"payload": {{"{secret}": {2**60}, ', 1)
    with pytest.raises(ContractViolation) as info:
        parse_event(raw)
    assert secret not in str(info.value)
    assert all(secret not in issue.path for issue in info.value.issues)


def test_rojo_issue_path_does_not_echo_sensitive_key_from_object() -> None:
    """ROJO. Mismo hallazgo por ``validate_event`` (lo que usan los adaptadores)."""
    event = _event()
    event["payload"] = {**event["payload"], FAKE_PIN: float("nan")}
    with pytest.raises(ContractViolation) as info:
        validate_event(event)
    assert FAKE_PIN not in str(info.value)


def test_rojo_cli_validate_does_not_echo_sensitive_key(tmp_path: Path) -> None:
    """ROJO. La CLI imprime la ruta: ``guardian scenario validate`` deja la clave en stdout."""
    data = _scenario()
    nested: Any = 0
    for _ in range(40):
        nested = [nested]
    data["events"][0]["payload"] = {**data["events"][0]["payload"], FAKE_PIN: nested}
    path = tmp_path / "S01_leak.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    out = io.StringIO()
    assert main(["scenario", "validate", str(path)], out=out) == 1
    assert FAKE_PIN not in out.getvalue()


# --------------------------------------------------------------------------- ADV-0002-02
def test_rojo_sub_microsecond_at_seconds_keeps_at_seconds_order() -> None:
    """ADAPTADO por el autor (ver docs/revisiones/PR-0002.md, ADV-0002-02): el original
    exigía ordenar por el valor exacto; se eligió la otra corrección propuesta, rechazar
    ``at_seconds`` con resolución menor que 1 µs. Original literal en
    docs/revisiones/PR-0002/adversario-1-A-B-tests.py.txt. Lo decide el verificador o ian.
    """
    data = _scenario()
    data["events"] = [
        {
            "at_seconds": 1.0000004,
            "event_type": "connectivity.cellular_lost",
            "payload": copy.deepcopy(data["events"][1]["payload"]),
        },
        {
            "at_seconds": 1.0000001,
            "event_type": "connectivity.gnss_lost",
            "payload": copy.deepcopy(data["events"][0]["payload"]),
        },
    ]
    with pytest.raises(ContractViolation, match="1 µs"):
        validate_scenario(data)


# --------------------------------------------------------------------------- ADV-0002-03
@pytest.mark.parametrize(("at", "expected"), [(2.01, "02.010000"), (4.35, "04.350000")])
def test_mutante_offset_is_exact_for_decimal_seconds(at: float, expected: str) -> None:
    """MUTANTE. Mata ``micros = int(at_seconds * 1_000_000)`` en runner._offset.

    Con ese cambio 2.01 s se entrega como 02.009999Z y ningún test de la suite lo nota.
    """
    data = _scenario()
    data["events"] = [{**data["events"][0], "at_seconds": at}]
    report = run_scenario(validate_scenario(data), replays=1)
    assert report.delivered[0].occurred_at == f"2026-01-01T00:00:{expected}Z"


# --------------------------------------------------------------------------- ADV-0002-04
def test_mutante_self_check_fails_when_only_date_time_is_missing() -> None:
    """MUTANTE. El riesgo documentado (plan §2) es que falte solo ``rfc3339-validator``.

    Un checker con ``uuid`` activo y sin ``date-time`` debe hacer fallar la autoprueba;
    la suite actual solo prueba checkers a los que les faltan ambos formatos.
    """
    checker = FormatChecker()
    del checker.checkers["date-time"]
    assert checker.conforms("2026-02-30T00:00:00Z", "date-time")  # el hueco existe
    assert not checker.conforms("no-es-un-uuid", "uuid")
    with pytest.raises(RuntimeError):
        assert_format_enforced(checker)


# --------------------------------------------------------------------------- ADV-0002-05
def _invalid_but_constructible() -> GuardianEvent:
    return GuardianEvent(
        schema_version="9.9",
        event_id=UUID(int=0),
        tenant_id="Nombre Apellido",
        device_id="sim-device-01",
        vehicle_id="sim-vehicle-01",
        boot_id=UUID(int=0),
        sequence=-1,
        occurred_at="2026-02-30T00:00:00Z",
        clock_uncertainty_ms=-5,
        event_type="incident.created",
        source="teltonika",
        payload={"pin": FAKE_PIN},
    )


def test_rojo_guardian_event_cannot_be_built_outside_the_schema() -> None:
    """ROJO. El modelo público acepta sobres que el schema rechaza (nil UUID, PIN, secuencia
    negativa, tenant con nombre propio, tipo derivado desde ``teltonika``)."""
    with pytest.raises((ContractViolation, ValueError)):
        _invalid_but_constructible()


def test_rojo_serialize_round_trip_holds_for_every_guardian_event() -> None:
    """ROJO. Plan §4.3: ``parse_event(serialize_event(e)) == e`` para todo ``GuardianEvent``.

    ADAPTADO por el autor (ADV-0002-05): la corrección hace imposible construir ``forged``
    (``model_copy`` valida contra el schema), así que la aserción original no se puede
    evaluar. Se exige el rechazo y el round-trip de una copia válida.
    """
    valid = validate_event(_event())
    with pytest.raises(ContractViolation):
        valid.model_copy(update={"tenant_id": "OTRO TENANT", "sequence": -1})
    copied = valid.model_copy(update={"sequence": 7})
    assert copied.sequence == 7
    assert parse_event(serialize_event(copied)) == copied


# --------------------------------------------------------------------------- ADV-0002-06
def test_rojo_validate_reports_missing_file_as_not_found_exit_2(tmp_path: Path) -> None:
    """ROJO. Plan §4.5: código 2 "si el uso es incorrecto o no se encuentra el escenario"."""
    assert main(["scenario", "validate", str(tmp_path / "S01_no_existe.json")]) == 2


# --------------------------------------------------------------------------- ADV-0002-07
def test_rojo_validate_ok_implies_run_ok() -> None:
    """ROJO. ``validate`` dice ok a un escenario que ``run`` luego rechaza.

    ``config.applied.config_version`` no tiene máximo en el schema; el escenario admite
    enteros hasta 2^1023, pero el evento armado solo hasta 2^53 - 1.
    """
    data = _scenario()
    data["events"] = [
        {
            "at_seconds": 1,
            "event_type": "config.applied",
            "payload": {"config_version": 2**60, "sha256": "0" * 64, "signed_by": "key-sim"},
        }
    ]
    # ADAPTADO por el autor (ADV-0002-07): se eligió la corrección propuesta (tope de
    # eventos en los payloads del escenario), así que ``validate`` ya no dice ok y el
    # original no puede llegar a ``run``. Se exige el rechazo en ``validate`` con la ruta.
    with pytest.raises(ContractViolation) as info:
        validate_scenario(data)
    assert info.value.issues[0].path == "$.events[0].payload.config_version"
    assert run_scenario is not None


# --------------------------------------------------------------------------- ADV-0002-08
def _inv01() -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "inv01", ROOT / "tests" / "invariants" / "test_inv01_no_actuation.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "line",
    [
        "s = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)",
        "s = socket.socket(socket.PF_CAN, socket.SOCK_DGRAM, socket.CAN_J1939)",
    ],
)
def test_rojo_inv01_detector_catches_stdlib_socketcan(line: str) -> None:
    """ROJO. SocketCAN de la stdlib escribe en el bus sin ninguna librería prohibida."""
    assert _inv01().FORBIDDEN_WORDS.search(line)


def test_rojo_inv01_scan_does_not_stop_at_hash_inside_a_string() -> None:
    """ROJO. ``line.split("#", 1)[0]`` trata como comentario todo lo que sigue a un ``#``
    dentro de una cadena; ``engine_cut`` queda fuera del escaneo."""
    # ADAPTADO por el autor (ADV-0002-08): el original reimplementaba aquí el corte por
    # ``#``; ahora el escaneo es por AST (``_identifiers``) y se prueba esa función.
    line = '_TAG = "#"; engine_cut = None'
    inv01 = _inv01()
    assert any(inv01.FORBIDDEN_WORDS.search(name) for _, name in inv01._identifiers(line))
