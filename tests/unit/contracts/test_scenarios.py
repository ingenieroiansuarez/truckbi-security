"""L1: validación de escenarios (autor)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from guardian_contracts import ContractViolation, load_scenario, validate_scenario
from guardian_contracts import scenarios as scenarios_module

ROOT = Path(__file__).resolve().parents[3]


def test_s06_is_valid_and_frozen(s06: dict[str, Any]) -> None:
    scenario = validate_scenario(s06)
    assert scenario.id == "S06"
    assert scenario.name == "dual_signal_loss_not_theft"
    assert scenario.seed == 123
    assert scenario.invariants == ("INV-01", "INV-02", "INV-04")
    assert [e.event_type for e in scenario.events] == [
        "connectivity.gnss_lost",
        "connectivity.cellular_lost",
    ]
    first = scenario.events[0]
    assert (first.index, first.at_seconds, first.source, first.fault) == (0, 10.0, None, None)
    assert isinstance(first.at_seconds, float)
    with pytest.raises(TypeError):
        first.payload["link"] = "cellular"  # type: ignore[index]
    assert scenario.expect["security_never"] == ("ALERT", "INCIDENT")
    assert scenario.raw["id"] == "S06"


def test_scenario_is_decoupled_from_input(s06: dict[str, Any]) -> None:
    scenario = validate_scenario(s06)
    s06["events"][0]["payload"]["link"] = "cellular"
    assert scenario.events[0].payload["link"] == "gnss"


def test_source_and_fault_are_kept(s06: dict[str, Any]) -> None:
    s06["events"][0]["source"] = "teltonika"
    s06["events"][1]["fault"] = "duplicate"
    scenario = validate_scenario(s06)
    assert scenario.events[0].source == "teltonika"
    assert scenario.events[1].fault == "duplicate"


@pytest.mark.parametrize(
    ("count", "kinds", "ok"),
    [(1, ["panic"], True), (2, ["panic"], True), (1, ["panic", "tamper"], False), (0, [], True)],
)
def test_count_vs_kinds(s06: dict[str, Any], count: int, kinds: list[str], ok: bool) -> None:
    data = copy.deepcopy(s06)
    data["id"] = "S03"  # sin la regla INV-02 por ID
    data["invariants"] = ["INV-01"]
    data["expect"]["incidents"] = {"count": count, "kinds": kinds}
    if ok:
        validate_scenario(data)
    else:
        with pytest.raises(ContractViolation) as info:
            validate_scenario(data)
        assert info.value.issues[0].path == "$.expect.incidents"


@pytest.mark.parametrize(
    "path",
    sorted((ROOT / "packages/contracts/examples/scenarios-invalid").glob("*.json")),
    ids=lambda p: p.name,
)
def test_invalid_scenarios_rejected(path: Path) -> None:
    with pytest.raises(ContractViolation):
        load_scenario(path)


def test_load_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ContractViolation, match="no se pudo leer"):
        load_scenario(tmp_path / "nada.json")


def test_load_oversize(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, s06: dict[str, Any]
) -> None:
    path = tmp_path / "S06_x.json"
    path.write_text(json.dumps(s06), encoding="utf-8")
    monkeypatch.setattr(scenarios_module, "MAX_SCENARIO_BYTES", path.stat().st_size - 1)
    with pytest.raises(ContractViolation, match="supera"):
        load_scenario(path)


def test_non_json_python_input_rejected() -> None:
    with pytest.raises(ContractViolation, match="tipo no JSON"):
        validate_scenario({"id": ("S06",)})


def test_large_seed_allowed_but_bounded(s06: dict[str, Any]) -> None:
    from guardian_contracts._json import MAX_SCENARIO_INT

    s06["seed"] = MAX_SCENARIO_INT
    assert validate_scenario(s06).seed == MAX_SCENARIO_INT
    s06["seed"] = MAX_SCENARIO_INT + 1
    with pytest.raises(ContractViolation, match="rango"):
        validate_scenario(s06)


def test_event_ints_stay_within_safe_range(s06: dict[str, Any]) -> None:
    s06["events"][0]["payload"]["signal_dbm"] = -(2**60)
    with pytest.raises(ContractViolation):
        validate_scenario(s06)


@pytest.mark.parametrize("at", [1e-7, 0.0000015, 12.0000001])
def test_sub_microsecond_at_seconds_is_rejected(s06: dict[str, Any], at: float) -> None:
    data = copy.deepcopy(s06)
    data["events"][1]["at_seconds"] = at
    with pytest.raises(ContractViolation, match="1 µs") as info:
        validate_scenario(data)
    assert info.value.issues[0].path == "$.events[1].at_seconds"


@pytest.mark.parametrize("at", [0, 1e-6, 12.000001, 2**40])
def test_microsecond_resolution_is_accepted(s06: dict[str, Any], at: float) -> None:
    data = copy.deepcopy(s06)
    data["events"][1]["at_seconds"] = at
    validate_scenario(data)


def test_integral_float_seed_is_rejected(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["seed"] = 1.0
    with pytest.raises(ContractViolation) as info:
        validate_scenario(data)
    assert info.value.issues[0].path == "$.seed"
