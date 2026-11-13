"""L1: runner de escenarios (autor)."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from guardian_contracts import ContractViolation, validate_scenario
from guardian_edge import runner
from guardian_edge.runner import (
    EPOCH,
    PENDING_CONTEXT,
    PENDING_EXPECT,
    PENDING_INITIAL,
    run_scenario,
    sequence_hash,
)


def test_epoch() -> None:
    assert datetime(2026, 1, 1, tzinfo=UTC) == EPOCH


def test_s06_runs_deterministically(s06: dict[str, Any]) -> None:
    report = run_scenario(validate_scenario(s06))
    assert report.scenario_id == "S06"
    assert report.deterministic is True
    assert len(report.sequence_hashes) == 3
    assert len(set(report.sequence_hashes)) == 1
    assert [e.sequence for e in report.delivered] == [0, 1]
    assert [e.occurred_at for e in report.delivered] == [
        "2026-01-01T00:00:10Z",
        "2026-01-01T00:00:12Z",
    ]
    assert report.pending == (PENDING_EXPECT, PENDING_INITIAL, PENDING_CONTEXT)
    assert report.sequence_hashes[0] == sequence_hash(report.delivered)


def test_order_is_by_time_then_file_order(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["events"] = [
        {
            "at_seconds": 5,
            "event_type": "connectivity.cellular_lost",
            "payload": {"link": "cellular"},
        },
        {"at_seconds": 1, "event_type": "connectivity.gnss_lost", "payload": {"link": "gnss"}},
        {"at_seconds": 5, "event_type": "connectivity.restored", "payload": {"link": "gnss"}},
    ]
    report = run_scenario(validate_scenario(data), replays=1)
    assert [e.event_type for e in report.delivered] == [
        "connectivity.gnss_lost",
        "connectivity.cellular_lost",
        "connectivity.restored",
    ]


def test_fractional_seconds_are_exact(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["events"][0]["at_seconds"] = 0.1
    data["events"][1]["at_seconds"] = 12.000001
    report = run_scenario(validate_scenario(data), replays=1)
    assert [e.occurred_at for e in report.delivered] == [
        "2026-01-01T00:00:00.100000Z",
        "2026-01-01T00:00:12.000001Z",
    ]


def test_seed_changes_ids_but_not_shape(s06: dict[str, Any]) -> None:
    other = copy.deepcopy(s06)
    other["seed"] = 124
    a = run_scenario(validate_scenario(s06), replays=1)
    b = run_scenario(validate_scenario(other), replays=1)
    assert a.sequence_hashes != b.sequence_hashes
    assert [e.event_type for e in a.delivered] == [e.event_type for e in b.delivered]


def test_custom_start(s06: dict[str, Any]) -> None:
    start = datetime(2030, 6, 1, tzinfo=UTC)
    report = run_scenario(validate_scenario(s06), replays=1, start=start)
    assert report.delivered[0].occurred_at == "2030-06-01T00:00:10Z"


def test_faults_are_reported_pending_not_applied(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["events"][1]["fault"] = "duplicate"
    report = run_scenario(validate_scenario(data), replays=1)
    assert len(report.delivered) == 2
    assert report.pending[:3] == (PENDING_EXPECT, PENDING_INITIAL, PENDING_CONTEXT)
    assert "fault `duplicate` en events[1]" in report.pending[3]
    assert "Sprint 2" in report.pending[3]


def test_port_inputs_go_through_the_port_double_and_share_sequence(
    s06: dict[str, Any],
) -> None:
    data = copy.deepcopy(s06)
    data["events"].append(
        {
            "at_seconds": 20,
            "event_type": "config.applied",
            "payload": {"config_version": 1, "sha256": "a" * 64, "signed_by": "key-sim"},
        }
    )
    report = run_scenario(validate_scenario(data), replays=1)
    assert [e.event_type for e in report.delivered][-1] == "config.applied"
    assert report.delivered[-1].source == "edge"
    assert [e.sequence for e in report.delivered] == [0, 1, 2]


@pytest.mark.parametrize("replays", [0, -1, True, 1.5, "3"])
def test_invalid_replays(s06: dict[str, Any], replays: object) -> None:
    with pytest.raises(ValueError, match="replays"):
        run_scenario(validate_scenario(s06), replays=replays)  # type: ignore[arg-type]


@pytest.mark.parametrize("at", [2**53 - 1, 8000 * 365 * 86400.0])
def test_out_of_range_time_is_contract_violation(s06: dict[str, Any], at: float) -> None:
    data = copy.deepcopy(s06)
    data["events"][1]["at_seconds"] = at
    with pytest.raises(ContractViolation) as info:
        run_scenario(validate_scenario(data), replays=1)
    assert info.value.issues[0].path == "$.events[1].at_seconds"


def test_nondeterminism_is_detected(s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    real = runner._replay
    calls = {"n": 0}

    def flaky(scenario: Any, start: datetime) -> Any:
        calls["n"] += 1
        return real(scenario, start + timedelta(seconds=calls["n"]))

    monkeypatch.setattr(runner, "_replay", flaky)
    report = run_scenario(validate_scenario(s06))
    assert report.deterministic is False
    assert len(set(report.sequence_hashes)) == 3


def test_emit_failure_is_wrapped_with_event_path(
    s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise ContractViolation.single("$.payload", "roto")

    monkeypatch.setattr(runner.SimulatedSensorSource, "emit", broken)
    with pytest.raises(ContractViolation) as info:
        run_scenario(validate_scenario(s06), replays=1)
    assert info.value.issues[0].path == "$.events[0]"
    assert "$.payload roto" in info.value.issues[0].message


def test_sequence_hash_of_empty_is_sha256_of_nothing() -> None:
    assert sequence_hash(()) == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_s06_golden_sequence_hash(s06: dict[str, Any]) -> None:
    # ADV-0002-10 (m33): hash fijado. Si cambia el formato del hash, los IDs por semilla o la
    # forma canónica, este valor cambia y el cambio tiene que justificarse en el PR.
    report = run_scenario(validate_scenario(s06), replays=1)
    assert report.sequence_hashes[0] == (
        "144ada4210af8c0f85b7612f9e670676c02de2e53987b1315584d6eee6e72852"
    )


@pytest.mark.parametrize(("at", "expected"), [(2.01, "02.010000"), (4.35, "04.350000")])
def test_decimal_seconds_are_exact_not_float_scaled(
    s06: dict[str, Any], at: float, expected: str
) -> None:
    # ADV-0002-03 (m34) también en L1: ``int(at * 1_000_000)`` daría 02.009999.
    data = copy.deepcopy(s06)
    data["events"] = [{**data["events"][0], "at_seconds": at}]
    report = run_scenario(validate_scenario(data), replays=1)
    assert report.delivered[0].occurred_at == f"2026-01-01T00:00:{expected}Z"
