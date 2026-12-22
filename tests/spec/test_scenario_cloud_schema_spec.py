"""Especificación de `cloud` y `expect.cloud` en el schema de escenarios, y de S13 y S18.

Fuente: SPRINT-04-PLAN §7.4 y §7.6, ESCENARIOS §1 y §2. Los casos que el schema puede expresar
se comprueban también con un oráculo de `jsonschema` sobre el archivo del schema; las tres reglas
que no puede (orden de la ventana, solape y resolución) son de `validate_scenario`.

Ambigüedades S4B-09, S4B-10 y S4B-13 (ver cada test y el informe).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from _support import cloud_spec_kit_b as kb
from guardian_contracts import ContractViolation, load_scenario, validate_scenario

pytestmark = pytest.mark.spec

EVENTS = [(10, kb.IGNITION)]


def _data(*faults: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    return kb.scenario_dict(EVENTS, faults or [kb.fault("offline", 0, 60)], **kwargs)


def _rejected(data: dict[str, Any]) -> set[str]:
    with pytest.raises(ContractViolation) as info:
        validate_scenario(data)
    return {i.path for i in info.value.issues}


@pytest.mark.parametrize(
    "faults",
    [
        [kb.fault("offline", 0, 259_200)],
        [kb.fault("http_429", 0, 1, 0)],
        [kb.fault("http_429", 0, 1, 900)],
        [kb.fault("http_429", 0, 1)],
        [kb.fault("http_500", 0.5, 0.500001)],
        [kb.fault("ack_lost", 3, 4)],
        [kb.fault("offline", 0, 10), kb.fault("http_500", 10, 20), kb.fault("offline", 30, 40)],
    ],
)
def test_valid_faults(spec: SimpleNamespace, faults: list[dict[str, Any]]) -> None:
    data = _data(*faults)
    assert spec.oracle_scenario_valid(data)
    scenario = validate_scenario(copy.deepcopy(data))
    assert spec.to_plain(scenario.raw)["cloud"] == {"faults": faults}
    assert spec.to_plain(scenario.expect)["cloud"] == kb.CLOUD_OK


def test_windows_out_of_order_but_disjoint_are_valid() -> None:
    """AMBIGÜEDAD S4B-09: el plan prohíbe el solape, no exige que vengan ordenadas."""
    validate_scenario(_data(kb.fault("http_500", 100, 200), kb.fault("offline", 0, 100)))


@pytest.mark.parametrize("minimum", [None, 0, 1, 500])
def test_valid_expectations(spec: SimpleNamespace, minimum: int | None) -> None:
    expect = dict(kb.CLOUD_OK)
    if minimum is not None:
        expect["min_failed_attempts"] = minimum
    data = _data(expect_cloud=expect)
    assert spec.oracle_scenario_valid(data)
    validate_scenario(data)


def test_a_scenario_without_cloud_is_still_valid(spec: SimpleNamespace) -> None:
    data = kb.scenario_dict(EVENTS)
    assert spec.oracle_scenario_valid(data)
    validate_scenario(data)


# ---------------------------------------------------------------------------
# Lo que rechaza el schema
# ---------------------------------------------------------------------------


def _with_fault(**changes: Any) -> dict[str, Any]:
    item = {**kb.fault("http_429", 0, 60, 5), **changes}
    return _data({k: v for k, v in item.items() if v is not ...})


def _drop(*path: str) -> Callable[[], dict[str, Any]]:
    def make() -> dict[str, Any]:
        data = _data()
        node: Any = data
        for step in path[:-1]:
            node = node[step]
        del node[path[-1]]
        return data

    return make


BAD_BY_SCHEMA: dict[str, Callable[[], dict[str, Any]]] = {
    "kind desconocido": lambda: _with_fault(kind="http_503"),
    "sin kind": lambda: _with_fault(kind=...),
    "sin from": lambda: _with_fault(from_seconds=...),
    "sin to": lambda: _with_fault(to_seconds=...),
    "from negativo": lambda: _with_fault(from_seconds=-1),
    "from texto": lambda: _with_fault(from_seconds="0"),
    "to nulo": lambda: _with_fault(to_seconds=None),
    "campo de más en la falla": lambda: _with_fault(note="x"),
    "retry_after 901": lambda: _with_fault(retry_after_s=901),
    "retry_after -1": lambda: _with_fault(retry_after_s=-1),
    "retry_after texto": lambda: _with_fault(retry_after_s="5"),
    "retry_after booleano": lambda: _with_fault(retry_after_s=True),
    "retry_after con offline": lambda: _with_fault(kind="offline"),
    "retry_after con http_500": lambda: _with_fault(kind="http_500"),
    "retry_after con ack_lost": lambda: _with_fault(kind="ack_lost"),
    "campo de más en cloud": lambda: {**_data(), "cloud": {"faults": [], "url": "x"}},
    "cloud sin faults": _drop("cloud", "faults"),
    "cloud no es objeto": lambda: {**_data(), "cloud": []},
    "lost 1": lambda: _data(expect_cloud={"lost": 1, "duplicated": 0}),
    "duplicated 1": lambda: _data(expect_cloud={"lost": 0, "duplicated": 1}),
    "sin lost": lambda: _data(expect_cloud={"duplicated": 0}),
    "sin duplicated": lambda: _data(expect_cloud={"lost": 0}),
    "min negativo": lambda: _data(expect_cloud={**kb.CLOUD_OK, "min_failed_attempts": -1}),
    "min decimal": lambda: _data(expect_cloud={**kb.CLOUD_OK, "min_failed_attempts": 1.5}),
    "campo de más en expect.cloud": lambda: _data(expect_cloud={**kb.CLOUD_OK, "synced": 3}),
    "cloud sin expect.cloud": _drop("expect", "cloud"),
    "expect.cloud sin cloud": _drop("cloud"),
}


@pytest.mark.parametrize("case", BAD_BY_SCHEMA)
def test_the_schema_rejects(spec: SimpleNamespace, case: str) -> None:
    # Control: la base sin el defecto es válida, así el rechazo es por el defecto.
    assert spec.oracle_scenario_valid(_with_fault())
    data = BAD_BY_SCHEMA[case]()
    assert not spec.oracle_scenario_valid(data)
    assert _rejected(data)


@pytest.mark.parametrize("scenario_id", ["S13", "S18"])
def test_s13_and_s18_require_cloud_and_inv05(spec: SimpleNamespace, scenario_id: str) -> None:
    good = {**_data(), "id": scenario_id}
    assert spec.oracle_scenario_valid(good)
    validate_scenario(copy.deepcopy(good))
    without = {**kb.scenario_dict(EVENTS), "id": scenario_id}
    without["scenario_version"] = good["scenario_version"]
    other_focus = {**good, "invariants": ["INV-01"]}
    for bad in (without, other_focus):
        assert not spec.oracle_scenario_valid(bad)
        assert _rejected(bad)


# ---------------------------------------------------------------------------
# Lo que el schema no puede expresar
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "faults",
    [
        [kb.fault("offline", 10, 10)],
        [kb.fault("offline", 10, 9)],
        [kb.fault("offline", 0, 10), kb.fault("http_500", 9, 20)],
        [kb.fault("offline", 0, 10), kb.fault("offline", 0, 10)],
        [kb.fault("offline", 0, 100), kb.fault("http_500", 20, 30)],
        [kb.fault("http_500", 9, 20), kb.fault("offline", 0, 10)],
        [kb.fault("offline", 0, 10), kb.fault("http_500", 20, 30), kb.fault("ack_lost", 5, 6)],
        [kb.fault("offline", 0.0000001, 10)],
        [kb.fault("offline", 0, 10.0000001)],
    ],
    ids=[
        "vacía",
        "al revés",
        "solape",
        "repetida",
        "contenida",
        "solape desordenado",
        "solape no contiguo",
        "resolución de from",
        "resolución de to",
    ],
)
def test_validate_scenario_rejects(spec: SimpleNamespace, faults: list[dict[str, Any]]) -> None:
    """AMBIGÜEDAD S4B-10: el problema se reporta en una ruta bajo `$.cloud`."""
    data = _data(*faults)
    assert spec.oracle_scenario_valid(data), "esto no lo puede ver el schema"
    assert any(path.startswith("$.cloud") for path in _rejected(data))


# ---------------------------------------------------------------------------
# S13 y S18
# ---------------------------------------------------------------------------


def _file(spec: SimpleNamespace, scenario_id: str) -> dict[str, Any]:
    paths = sorted(spec.scenarios_dir.glob(f"{scenario_id}_*.json"))
    assert len(paths) == 1, f"falta scenarios/{scenario_id}_*.json"
    data: dict[str, Any] = spec.load_json(paths[0])
    assert load_scenario(paths[0]).id == scenario_id
    assert paths[0].name == f"{scenario_id}_{data['name']}.json"
    assert spec.oracle_scenario_valid(data)
    assert {"INV-01", "INV-05"} <= set(data["invariants"])
    return data


def test_s13_file(spec: SimpleNamespace) -> None:
    data = _file(spec, "S13")
    (fault,) = data["cloud"]["faults"]
    assert fault == {"kind": "offline", "from_seconds": 0, "to_seconds": 259_200}
    doors = [e["at_seconds"] for e in data["events"] if e["event_type"] == "door.opened"]
    assert any(0 < at < 259_200 for at in doors)
    assert "unauthorized_entry" in data["expect"]["incidents"]["kinds"]
    assert data["expect"]["cloud"].get("min_failed_attempts", 0) >= 1


def test_s18_file(spec: SimpleNamespace) -> None:
    data = _file(spec, "S18")
    faults = sorted(data["cloud"]["faults"], key=lambda f: f["from_seconds"])
    assert [f["kind"] for f in faults] == ["http_429", "http_500", "ack_lost"]
    assert "retry_after_s" in faults[0]
    panics = [e["at_seconds"] for e in data["events"] if e["event_type"] == "panic.pressed"]
    assert any(faults[0]["from_seconds"] < at < faults[-1]["to_seconds"] for at in panics)
    assert "panic" in data["expect"]["incidents"]["kinds"]
    assert data["expect"]["cloud"].get("min_failed_attempts", 0) >= 1
