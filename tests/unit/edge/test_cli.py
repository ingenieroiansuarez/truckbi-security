"""L1: CLI ``guardian`` llamada en proceso (autor). El E2E por subproceso está en tests/e2e/."""

from __future__ import annotations

import io
import json
import runpy
import shutil
from pathlib import Path
from typing import Any

import pytest

from guardian_edge import cli
from guardian_edge.cli import EXIT_FAILED, EXIT_OK, EXIT_USAGE, main

ROOT = Path(__file__).resolve().parents[3]
S06 = ROOT / "scenarios" / "S06_dual_signal_loss_not_theft.json"
INVALID = ROOT / "packages/contracts/examples/scenarios-invalid/no-invariants.json"


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    code = main(list(argv), out=out)
    return code, out.getvalue()


def test_validate_ok_and_invalid() -> None:
    code, text = run("scenario", "validate", str(S06))
    assert code == EXIT_OK
    assert "ok:" in text
    assert "(S06, 2 eventos)" in text
    code, text = run("scenario", "validate", str(S06), str(INVALID))
    assert code == EXIT_FAILED
    assert "inválido:" in text
    assert "$.invariants" in text


def test_validate_missing_file_is_usage_error_but_others_are_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # ADV-0002-06: igual que ``run``, un archivo inexistente es 2 y tiene prioridad sobre 1.
    missing = tmp_path / "S01_no_existe.json"
    code, text = run("scenario", "validate", str(missing), str(S06), str(INVALID))
    assert code == EXIT_USAGE
    assert "ok:" in text
    assert "inválido:" in text
    assert "no existe el archivo de escenario" in capsys.readouterr().err
    assert run("scenario", "validate", str(tmp_path))[0] == EXIT_USAGE


def test_run_by_id_text() -> None:
    code, text = run("scenario", "run", "S06", "--scenarios-dir", str(ROOT / "scenarios"))
    assert code == EXIT_OK
    assert "escenario S06: 2 eventos entregados" in text
    assert "#0 2026-01-01T00:00:10Z connectivity.gnss_lost source=simulation" in text
    assert "secuencias idénticas" in text
    assert text.count("sha256 ") == 3
    assert "pendiente: expect" in text


def test_run_by_path_json() -> None:
    code, text = run("scenario", "run", str(S06), "--json", "--replays", "2")
    assert code == EXIT_OK
    report = json.loads(text)
    assert report["scenario_id"] == "S06"
    assert report["deterministic"] is True
    assert len(report["sequence_hashes"]) == 2
    assert [e["sequence"] for e in report["delivered"]] == [0, 1]
    assert report["pending"][0].startswith("expect.vehicle_actuator_commands:")
    assert report["passed"] is True


def test_run_invalid_scenario_file_is_failed() -> None:
    code, text = run("scenario", "run", str(INVALID))
    assert code == EXIT_FAILED
    assert "inválido:" in text


def test_run_nondeterministic_is_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    from guardian_edge import runner

    real = runner.run_scenario

    def fake(scenario: Any, replays: int = 3, cloud: Any = None) -> Any:
        import dataclasses

        return dataclasses.replace(real(scenario, replays=replays), deterministic=False)

    monkeypatch.setattr(cli, "run_scenario", fake)
    code, text = run("scenario", "run", str(S06))
    assert code == EXIT_FAILED
    assert "\nreplays: 3, secuencias DISTINTAS\n" in text


@pytest.mark.parametrize(
    "broken",
    [
        {"lost": 1},
        {"duplicated": 1},
        {"conflicts": 1},
        {"in_sequence_order": False},
        {"integrity_ok": False},
    ],
)
def test_run_with_unhealthy_journal_is_failed(
    monkeypatch: pytest.MonkeyPatch, broken: dict[str, Any]
) -> None:
    import dataclasses

    from guardian_edge import runner

    real = runner.run_scenario

    def fake(scenario: Any, replays: int = 3, cloud: Any = None) -> Any:
        report = real(scenario, replays=replays)
        checks = dataclasses.replace(report.journal_checks, **broken)
        return dataclasses.replace(report, journal_checks=checks)

    monkeypatch.setattr(cli, "run_scenario", fake)
    code, text = run("scenario", "run", str(S06))
    assert code == EXIT_FAILED
    key, value = next(iter(broken.items()))
    label = {
        "lost": "perdidos",
        "duplicated": "duplicados",
        "conflicts": "conflictos",
        "in_sequence_order": "en_orden",
        "integrity_ok": "integro",
    }[key]
    assert f"{label}={value}" in text
    code, text = run("scenario", "run", str(S06), "--json")
    assert code == EXIT_FAILED
    report = json.loads(text)
    checks = report["journal_checks"] | {"conflicts": report["journal_conflicts"]}
    assert checks[key] == value


def test_run_text_reports_applied_faults(tmp_path: Path) -> None:
    data = json.loads(S06.read_text(encoding="utf-8"))
    data["events"][1]["fault"] = "duplicate"
    path = tmp_path / "S06_dup.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    code, text = run("scenario", "run", str(path))
    assert code == EXIT_OK
    assert "falla inyectada: duplicate en events[1]" in text
    assert "journal: 2 eventos de entrada y 2 del edge, perdidos=0, duplicados=0" in text
    assert "estado vivo: hash=" in text
    assert ", salud=HEALTHY" in text


def test_run_json_reports_journal(monkeypatch: pytest.MonkeyPatch) -> None:
    code, text = run("scenario", "run", str(S06), "--json")
    report = json.loads(text)
    assert code == EXIT_OK
    assert report["journal_checks"] == {
        "lost": 0,
        "duplicated": 0,
        "in_sequence_order": True,
        "integrity_ok": True,
    }
    assert report["journal_conflicts"] == 0
    inputs = [e for e in report["journal"] if e["device_id"] != "sim-edge-01"]
    assert [e["sequence"] for e in inputs] == [0, 1]
    assert report["live_state_hash"] in report["state_hashes"]
    assert report["live_health"] == "HEALTHY"
    assert len(set(report["journal_hashes"])) == 1
    assert report["faults_applied"] == []


@pytest.mark.parametrize(
    "argv",
    [
        ("scenario", "run", "S99"),
        ("scenario", "run", "no/existe.json"),
        ("scenario", "run", str(S06), "--replays", "0"),
    ],
)
def test_usage_errors(argv: tuple[str, ...], capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = run(*argv, "--scenarios-dir", str(ROOT / "scenarios"))
    assert code == EXIT_USAGE
    assert capsys.readouterr().err.startswith("error:")


def test_ambiguous_id(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shutil.copy(S06, tmp_path / "S06_a.json")
    shutil.copy(S06, tmp_path / "S06_b.json")
    code, _ = run("scenario", "run", "S06", "--scenarios-dir", str(tmp_path))
    assert code == EXIT_USAGE
    assert "S06_a.json, S06_b.json" in capsys.readouterr().err


def test_argparse_usage_exits_2() -> None:
    with pytest.raises(SystemExit) as info:
        main(["scenario"])
    assert info.value.code == EXIT_USAGE


def test_default_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scenario", "validate", str(S06)]) == EXIT_OK
    assert "ok:" in capsys.readouterr().out


def test_module_entry_point(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["guardian", "scenario", "validate", str(S06)])
    with pytest.raises(SystemExit) as info:
        runpy.run_module("guardian_edge", run_name="__main__")
    assert info.value.code == EXIT_OK
