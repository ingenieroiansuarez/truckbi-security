"""L1: salida exacta de la CLI (ayuda, texto, JSON y errores de uso).

G08 mostró que los tests de la CLI miraban fragmentos: un cambio en la ayuda, en la
numeración de los replays o en el formato JSON pasaba inadvertido. La ayuda se compara con
``golden/cli_help.txt``; si cambia a propósito, se regenera y se revisa el diff.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest

from guardian_edge.cli import EXIT_FAILED, EXIT_OK, EXIT_USAGE, _parser, main

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden" / "cli_help.txt"
S06 = ROOT / "scenarios" / "S06_dual_signal_loss_not_theft.json"
INVALID = ROOT / "packages/contracts/examples/scenarios-invalid/no-invariants.json"


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    code = main(list(argv), out=out)
    return code, out.getvalue()


def _help(argv: list[str]) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit):
        _parser().parse_args([*argv, "--help"])
    return f"$ guardian {' '.join([*argv, '--help'])}\n{buf.getvalue()}"


def test_help_matches_golden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "100")
    commands: list[list[str]] = [[], ["scenario"], ["scenario", "validate"], ["scenario", "run"]]
    text = "\n".join(_help(argv) for argv in commands)
    assert text == GOLDEN.read_text("utf-8")


def test_missing_command_names_it(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == EXIT_USAGE
    assert capsys.readouterr().err.endswith(
        "guardian: error: the following arguments are required: command\n"
    )


def test_default_scenarios_dir_is_scenarios(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    code, text = run("scenario", "run", "S06", "--replays", "1")
    assert code == EXIT_OK
    assert text.startswith("escenario S06: 2 eventos entregados\n")
    # Con un solo replay los replays se numeran desde 1.
    assert "\nreplays: 1, secuencias idénticas\n  replay 1: sha256 " in text
    assert "replay 2" not in text


def test_replays_zero_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert run("scenario", "run", str(S06), "--replays", "0")[0] == EXIT_USAGE
    assert capsys.readouterr().err == "error: --replays debe ser >= 1\n"


def test_unknown_id_reports_none_found(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run("scenario", "run", "S99", "--scenarios-dir", str(tmp_path))[0] == EXIT_USAGE
    assert capsys.readouterr().err == (
        f"error: se esperaba un archivo S99_*.json en {tmp_path}: ninguno\n"
    )


def test_invalid_scenario_names_the_file() -> None:
    code, text = run("scenario", "validate", str(INVALID))
    assert code == EXIT_FAILED
    assert text.startswith(f"inválido: {INVALID}\n")
    code, text = run("scenario", "run", str(INVALID))
    assert code == EXIT_FAILED
    assert text.startswith(f"inválido: {INVALID}\n")


def test_json_is_indented_by_two() -> None:
    code, text = run("scenario", "run", str(S06), "--json")
    assert code == EXIT_OK
    assert text.startswith('{\n  "scenario_id": "S06",\n  "deterministic": true,\n')
    assert text == json.dumps(json.loads(text), ensure_ascii=False, indent=2) + "\n"
