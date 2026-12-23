"""L1 (autor): las ventanas de falla de nube que valida `guardian_contracts.scenarios`."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from guardian_contracts import CloudFault, ContractViolation, validate_scenario

EXPECT = {"lost": 0, "duplicated": 0}


def _scenario(s06: dict[str, Any], *faults: tuple[str, float, float]) -> dict[str, Any]:
    data = copy.deepcopy(s06)
    data["scenario_version"] = "1.1"
    data["cloud"] = {
        "faults": [{"kind": k, "from_seconds": a, "to_seconds": b} for k, a, b in faults]
    }
    data["expect"]["cloud"] = dict(EXPECT)
    return data


def test_a_scenario_without_cloud_has_no_faults(s06: dict[str, Any]) -> None:
    assert validate_scenario(s06).cloud_faults is None


def test_an_empty_list_is_a_healthy_cloud(s06: dict[str, Any]) -> None:
    assert validate_scenario(_scenario(s06)).cloud_faults == ()


def test_faults_are_sorted_by_start_and_keep_their_retry(s06: dict[str, Any]) -> None:
    data = _scenario(s06, ("http_500", 20, 30), ("http_429", 0, 20))
    data["cloud"]["faults"][1]["retry_after_s"] = 7
    assert validate_scenario(data).cloud_faults == (
        CloudFault("http_429", 0.0, 20.0, 7),
        CloudFault("http_500", 20.0, 30.0, None),
    )


@pytest.mark.parametrize(
    ("faults", "path", "message"),
    [
        ([("offline", 5, 5)], "$.cloud.faults[0]", "from_seconds debe ser menor que to_seconds"),
        (
            [("offline", 0, 1), ("offline", 0.0000001, 5)],
            "$.cloud.faults[1].from_seconds",
            "resolución menor que 1 µs (el reloj es de 1 µs)",
        ),
        (
            [("offline", 0, 1.0000001)],
            "$.cloud.faults[0].to_seconds",
            "resolución menor que 1 µs (el reloj es de 1 µs)",
        ),
        (
            # Se reporta la ventana que empieza después, por su posición en el archivo.
            [("offline", 9, 20), ("http_500", 0, 10)],
            "$.cloud.faults[0]",
            "la ventana se solapa con otra falla de nube",
        ),
    ],
)
def test_errors_name_the_window(
    s06: dict[str, Any], faults: list[Any], path: str, message: str
) -> None:
    with pytest.raises(ContractViolation) as info:
        validate_scenario(_scenario(s06, *faults))
    assert [(i.path, i.message) for i in info.value.issues] == [(path, message)]


@pytest.mark.parametrize(("end", "ok"), [(2_592_000, True), (2_592_001, False)])
def test_a_window_ends_within_30_days(s06: dict[str, Any], end: int, ok: bool) -> None:
    data = _scenario(s06, ("offline", 0, end))
    if ok:
        validate_scenario(data)
    else:
        with pytest.raises(ContractViolation):
            validate_scenario(data)


def test_s13_and_s18_need_at_least_one_fault(s06: dict[str, Any]) -> None:
    for scenario_id in ("S13", "S18"):
        data = {**_scenario(s06), "id": scenario_id, "invariants": ["INV-05", "INV-02"]}
        with pytest.raises(ContractViolation) as info:
            validate_scenario(data)
        assert [i.path for i in info.value.issues] == ["$.cloud.faults"]


@pytest.mark.parametrize(("version", "ok"), [("1.0", False), ("1.1", True), ("1.2", True)])
def test_cloud_needs_scenario_version_1_1(s06: dict[str, Any], version: str, ok: bool) -> None:
    """ADV-0016-62: un lector de 1.0 no conoce `cloud`."""
    data = _scenario(s06) | {"scenario_version": version}
    if ok:
        assert validate_scenario(data).cloud_faults == ()
    else:
        with pytest.raises(ContractViolation, match="scenario_version"):
            validate_scenario(data)
