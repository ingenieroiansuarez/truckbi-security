"""L2: el runner carga escenarios desde disco y los reproduce (ROADMAP Sprint 1)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from guardian_contracts import ContractViolation, load_scenario
from guardian_edge.runner import EDGE_DEVICE_ID, run_scenario


def test_every_repo_scenario_loads_and_replays_identically(repo_root: Path) -> None:
    paths = sorted((repo_root / "scenarios").glob("S[0-9][0-9]_*.json"))
    assert paths, "no hay escenarios en scenarios/"
    for path in paths:
        scenario = load_scenario(path)
        assert path.name.startswith(scenario.id + "_")
        report = run_scenario(scenario, replays=3)
        assert report.deterministic, path.name
        assert report.journal_checks.ok, path.name
        # Desde el Sprint 2 ``delivered`` cuenta cada entrega (las fallas ``duplicate`` y
        # de crash re-entregan); el journal guarda cada evento del escenario una sola vez.
        redeliveries = sum(
            e.fault in ("duplicate", "crash_before_commit", "crash_after_commit")
            for e in scenario.events
        )
        assert len(report.delivered) == len(scenario.events) + redeliveries, path.name
        inputs = [e for e in report.journal if e.device_id != EDGE_DEVICE_ID]
        assert len(inputs) == len(scenario.events), path.name
        assert report.live_state_hash in report.state_hashes, path.name


def test_scenario_written_to_disk_round_trips(tmp_path: Path, repo_root: Path) -> None:
    data = json.loads((repo_root / "scenarios" / "S06_dual_signal_loss_not_theft.json").read_text())
    data["events"].append(
        {"at_seconds": 20, "event_type": "connectivity.restored", "payload": {"link": "gnss"}}
    )
    path = tmp_path / "S06_extended.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = run_scenario(load_scenario(path), replays=3)
    assert [e.event_type for e in report.delivered][-1] == "connectivity.restored"


def test_corrupt_file_is_contract_violation(tmp_path: Path) -> None:
    path = tmp_path / "S01_bad.json"
    path.write_bytes(b"\x00\x01garbage")
    with pytest.raises(ContractViolation):
        load_scenario(path)
