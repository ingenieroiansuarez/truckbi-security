"""L1: el envoltorio de mutmut apunta los imports a las copias mutadas del monorepo."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("mutation_wrapper", ROOT / "tools/mutation.py")
assert spec is not None
assert spec.loader is not None
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def test_mutant_name_drops_the_source_path_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    name = tool.monorepo_mutant_name(
        Path("packages/domain/src/guardian_domain/retention.py"), "x_priority_of__mutmut_1"
    )
    assert name == "guardian_domain.retention.x_priority_of__mutmut_1"
    # Fuera de los source_paths se conserva el comportamiento original de mutmut.
    assert tool.monorepo_mutant_name(Path("src/m.py"), "x_f") == "m.x_f"


def test_setup_puts_mutants_first_and_removes_originals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    original = str(ROOT / "packages/domain/src")
    monkeypatch.setattr(sys, "path", [original, "", "/otro"])
    tool.setup_monorepo_paths()
    assert original not in sys.path
    assert sys.path[0] == str(ROOT / "mutants/packages/domain/src")
    assert sys.path[-1] == "/otro"


def test_main_patches_mutmut_and_runs_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(tool.mutmut_main, "cli", lambda: calls.append(sys.argv[0]))
    for module in (tool.format_utils, tool.mutmut_main, tool.mutmut_file_mutation):
        monkeypatch.setattr(module, "get_mutant_name", module.get_mutant_name)
    monkeypatch.setattr(tool.mutmut_main, "setup_source_paths", tool.mutmut_main.setup_source_paths)
    monkeypatch.setattr(sys, "argv", ["tools/mutation.py", "run"])
    tool.main()
    assert calls == ["mutmut"]
    assert tool.mutmut_main.setup_source_paths is tool.setup_monorepo_paths
    assert tool.mutmut_file_mutation.get_mutant_name is tool.monorepo_mutant_name
