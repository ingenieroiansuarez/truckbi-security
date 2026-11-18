"""L3/E2E: la CLI instalada (`guardian`) valida y reproduce escenarios de punta a punta.

Verifica solo lo observable: código de salida y salida de la CLI (METODOLOGIA §2.3).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCENARIO_FILES = sorted((ROOT / "scenarios").glob("S[0-9][0-9]_*.json"))


def guardian(*args: str) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("guardian")
    cmd = [exe] if exe else [sys.executable, "-m", "guardian_edge"]
    return subprocess.run([*cmd, *args], capture_output=True, text=True, cwd=ROOT, check=False)


def test_validate_all_repo_scenarios() -> None:
    result = guardian("scenario", "validate", *map(str, SCENARIO_FILES))
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("ok:") == len(SCENARIO_FILES)


def test_validate_rejects_every_invalid_scenario_example() -> None:
    invalid = sorted((ROOT / "packages/contracts/examples/scenarios-invalid").glob("*.json"))
    result = guardian("scenario", "validate", *map(str, invalid))
    assert result.returncode == 1
    assert result.stdout.count("inválido:") == len(invalid)
    assert "ok:" not in result.stdout


def test_run_s06_reports_delivered_sequence_and_expectations() -> None:
    result = guardian("scenario", "run", "S06")
    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert "escenario S06: 2 eventos entregados" in out
    lines = [line.strip() for line in out.splitlines() if line.strip().startswith("#")]
    assert lines[0].startswith("#0 2026-01-01T00:00:10Z connectivity.gnss_lost source=simulation")
    assert lines[1].startswith(
        "#1 2026-01-01T00:00:12Z connectivity.cellular_lost source=simulation"
    )
    hashes = {line.split()[-1] for line in out.splitlines() if "sha256" in line}
    assert len(hashes) == 1
    assert "replays: 3, secuencias idénticas" in out
    assert "estado final: security=NORMAL, connectivity=OFFLINE, power=MAIN, health=HEALTHY" in out
    assert "expect.final: ok" in out
    assert "expect.transitions: ok" in out
    assert "FALLA" not in out
    assert "pendiente: expect.vehicle_actuator_commands" in out


@pytest.mark.parametrize("path", SCENARIO_FILES, ids=lambda p: p.name)
def test_every_scenario_is_deterministic_x3_json(path: Path) -> None:
    result = guardian("scenario", "run", str(path), "--json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["deterministic"] is True
    assert len(report["sequence_hashes"]) == 3
    assert len(set(report["sequence_hashes"])) == 1


@pytest.mark.parametrize("scenario_id", ["S11", "S12"])
def test_s11_s12_journal_level_expectations(scenario_id: str) -> None:
    # Sprint 2 (ESCENARIOS §2): sin pérdidas ni duplicados, replay en orden, base íntegra.
    result = guardian("scenario", "run", scenario_id, "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    data = json.loads(next((ROOT / "scenarios").glob(f"{scenario_id}_*.json")).read_text("utf-8"))
    assert report["journal_checks"] == {
        "lost": 0,
        "duplicated": 0,
        "in_sequence_order": True,
        "integrity_ok": True,
    }
    assert report["journal_conflicts"] == 0
    assert len(set(report["journal_hashes"])) == 1
    # La parte de entrada; los derivados y tics del edge van con su dispositivo (ADR-0017).
    inputs = [e for e in report["journal"] if e["device_id"] != "sim-edge-01"]
    assert len(inputs) == len(data["events"])
    sequences = [e["sequence"] for e in inputs]
    assert sequences == sorted(sequences) == list(range(len(data["events"])))
    faults = [e.get("fault") for e in data["events"] if e.get("fault") not in (None, "clock_jump")]
    assert len(report["faults_applied"]) == len(faults)
    assert all(any(f in item for f in faults) for item in report["faults_applied"])


def test_same_hash_in_two_separate_cli_processes() -> None:
    first = json.loads(guardian("scenario", "run", "S06", "--json").stdout)
    second = json.loads(guardian("scenario", "run", "S06", "--json").stdout)
    assert first["sequence_hashes"] == second["sequence_hashes"]
    assert first["delivered"] == second["delivered"]


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (("scenario", "run", "S99"), 2),
        (("scenario", "run", "no-existe.json"), 2),
        (("scenario",), 2),
        (("scenario", "run", "S06", "--replays", "0"), 2),
    ],
)
def test_usage_errors_exit_2(args: tuple[str, ...], code: int) -> None:
    assert guardian(*args).returncode == code
