"""L1: el runner aplica ``initial``/``context`` y evalúa ``expect`` (Sprint 3, autor)."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any

import pytest

from guardian_contracts import ContractViolation, validate_scenario
from guardian_domain.state import (
    ConnectivityState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge import cli
from guardian_edge.runner import (
    EPOCH,
    PENDING_CONSTANTS,
    PENDING_OUTBOX,
    RunReport,
    initial_state,
    run_scenario,
)


def results(report: RunReport) -> dict[str, bool]:
    return {e.name: e.ok for e in report.expectations}


def test_s06_expectations_all_pass(s06: dict[str, Any]) -> None:
    report = run_scenario(validate_scenario(s06))
    assert report.passed
    assert results(report) == {
        "final": True,
        "security_never": True,
        "transitions": True,
        "incidents": True,
        "vehicle_actuator_commands": True,
    }
    assert report.final_state is not None
    assert report.final_state.connectivity is ConnectivityState.OFFLINE
    assert len(set(report.state_hashes)) == 1
    assert len(report.state_hashes) == 3
    assert [(t.at_seconds, t.to_state, t.rule_id) for t in report.transitions] == [
        (10.0, "DEGRADED", "R-020"),
        (12.0, "OFFLINE", "R-020"),
    ]
    assert report.incidents == ()
    assert report.pending == PENDING_CONSTANTS


def test_wrong_final_fails(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["expect"]["final"]["connectivity"] = "ONLINE"
    report = run_scenario(validate_scenario(data), replays=1)
    assert not report.passed
    assert results(report)["final"] is False


def test_security_never_includes_initial(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["invariants"] = ["INV-01"]
    data["id"] = "S90"
    data["expect"]["security_never"] = ["NORMAL"]
    report = run_scenario(validate_scenario(data), replays=1)
    assert results(report)["security_never"] is False


@pytest.mark.parametrize(
    "transitions",
    [
        [{"dimension": "connectivity", "to": "DEGRADED"}],
        [
            {"dimension": "connectivity", "to": "DEGRADED", "at_seconds": 11},
            {"dimension": "connectivity", "to": "OFFLINE"},
        ],
        [
            {"dimension": "connectivity", "to": "OFFLINE"},
            {"dimension": "connectivity", "to": "DEGRADED"},
        ],
        [
            {"dimension": "power", "to": "BACKUP"},
            {"dimension": "connectivity", "to": "OFFLINE"},
        ],
    ],
)
def test_transitions_are_exact(s06: dict[str, Any], transitions: list[dict[str, Any]]) -> None:
    data = copy.deepcopy(s06)
    data["expect"]["transitions"] = transitions
    report = run_scenario(validate_scenario(data), replays=1)
    assert results(report)["transitions"] is False


def test_transitions_without_at_seconds_pass(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    for t in data["expect"]["transitions"]:
        del t["at_seconds"]
    assert run_scenario(validate_scenario(data), replays=1).passed


def test_no_transitions_key_is_not_evaluated(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    del data["expect"]["transitions"]
    report = run_scenario(validate_scenario(data), replays=1)
    assert "transitions" not in results(report)
    assert report.passed


def test_incidents_count_and_kinds(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["invariants"] = ["INV-01"]
    data["id"] = "S90"
    data["context"] = {"parked": True, "maintenance_window": False, "driver_authenticated": False}
    data["events"].append(
        {
            "at_seconds": 20,
            "event_type": "door.opened",
            "payload": {"door": "cargo", "sensor_id": "d1"},
        }
    )
    data["expect"]["final"] = {"security": "ALERT"}
    data["expect"]["security_never"] = ["INCIDENT"]
    data["expect"]["incidents"] = {"count": 1, "kinds": ["unauthorized_entry"]}
    data["expect"]["transitions"].append({"dimension": "security", "to": "ALERT", "at_seconds": 20})
    report = run_scenario(validate_scenario(data), replays=1)
    assert report.passed, report.expectations
    assert [i.kind for i in report.incidents] == ["unauthorized_entry"]
    assert any(type(d).__name__ == "IncidentOpened" for d in report.decisions)
    wrong = copy.deepcopy(data)
    wrong["expect"]["incidents"] = {"count": 1, "kinds": ["panic"]}
    assert results(run_scenario(validate_scenario(wrong), replays=1))["incidents"] is False
    count = copy.deepcopy(data)
    count["expect"]["incidents"] = {"count": 2}
    assert results(run_scenario(validate_scenario(count), replays=1))["incidents"] is False
    nokinds = copy.deepcopy(data)
    nokinds["expect"]["incidents"] = {"count": 1}
    assert run_scenario(validate_scenario(nokinds), replays=1).passed


def test_outbox_count_is_pending(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["expect"]["outbox_count"] = 0
    report = run_scenario(validate_scenario(data), replays=1)
    assert report.pending == (PENDING_OUTBOX, *PENDING_CONSTANTS)
    assert "outbox_count" not in results(report)


def test_initial_state_applies_context(s06: dict[str, Any]) -> None:
    state = initial_state(validate_scenario(s06))
    assert state.security is SecurityState.NORMAL
    assert state.driver is not None
    assert state.parked is False


@pytest.mark.parametrize(
    ("field", "value"),
    [("security", "ALERT"), ("connectivity", "DEGRADED"), ("health", "FAULT")],
)
def test_unrepresentable_initial_is_contract_violation(
    s06: dict[str, Any], field: str, value: str
) -> None:
    data = copy.deepcopy(s06)
    data["initial"][field] = value
    with pytest.raises(ContractViolation) as exc:
        run_scenario(validate_scenario(data), replays=1)
    assert exc.value.issues[0].path == "$.initial"


def run_cli(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    return cli.main(list(argv), out=out), out.getvalue()


def test_cli_exits_1_on_failed_expectation(s06: dict[str, Any], tmp_path: Path) -> None:
    data = copy.deepcopy(s06)
    data["expect"]["final"]["connectivity"] = "ONLINE"
    path = tmp_path / "S06_bad.json"
    path.write_text(json.dumps(data), "utf-8")
    code, text = run_cli("scenario", "run", str(path), "--replays", "1")
    assert code == cli.EXIT_FAILED
    assert "expect.final: FALLA" in text
    code, text = run_cli("scenario", "run", str(path), "--replays", "1", "--json")
    assert code == cli.EXIT_FAILED
    report = json.loads(text)
    assert report["passed"] is False
    assert report["final_state"]["connectivity"] == "OFFLINE"
    assert report["transitions"][0]["rule_id"] == "R-020"


def test_cli_json_lists_incidents(s06: dict[str, Any], tmp_path: Path) -> None:
    data = copy.deepcopy(s06)
    data["invariants"] = ["INV-01"]
    data["id"] = "S90"
    data["events"].append(
        {
            "at_seconds": 20,
            "event_type": "panic.pressed",
            "payload": {"input_id": "p1", "mode": "silent"},
        }
    )
    path = tmp_path / "S90_panic.json"
    path.write_text(json.dumps(data), "utf-8")
    code, text = run_cli("scenario", "run", str(path), "--replays", "1", "--json")
    assert code == cli.EXIT_FAILED  # la expectativa dice NORMAL y 0 incidentes
    report = json.loads(text)
    assert report["incidents"][0]["kind"] == "panic"
    assert report["incidents"][0]["status"] == "open"


def test_final_dict_without_state() -> None:
    report = RunReport("S00", (), (), deterministic=True, pending=())
    assert cli._final_dict(report) == {}
    assert report.passed


def test_security_values_include_intermediate_states() -> None:
    """R-009 y R-001 en el mismo evento: NORMAL queda entre los valores vistos."""
    from datetime import timedelta
    from uuid import UUID

    from guardian_domain.reducer import InputEvent, fold
    from guardian_domain.state import Context, GuardianState
    from guardian_edge.runner import _security_values

    t0 = EPOCH
    start = GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=False, maintenance_window=False, driver_authenticated=True),
        at=t0,
    )
    panic = {"input_id": "p1", "mode": "silent"}
    s, steps1 = fold(start, [InputEvent(UUID(int=1), "panic.pressed", 1, t0, "edge", panic)])
    close = {
        "incident_id": str(s.incidents[0].incident_id),
        "action": "close",
        "actor_kind": "operator",
        "actor_ref": "opr-" + "a" * 32,
        "session_id": str(UUID(int=9)),
        "channel": "remote_signed",
    }
    late = t0 + timedelta(seconds=1900)
    s, steps2 = fold(
        s,
        [
            InputEvent(
                UUID(int=2), "incident.action", 2, t0 + timedelta(seconds=10), "edge", close
            ),
            InputEvent(UUID(int=3), "panic.pressed", 3, late, "edge", panic),
        ],
    )
    values = _security_values(start, (*steps1, *steps2))
    assert values == ("NORMAL", "INCIDENT", "RECOVERY", "NORMAL", "INCIDENT")
