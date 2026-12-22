"""El envoltorio de mutmut (tools/mutation.py): nombres de caso estables entre corridas de pytest
en un mismo proceso (CI-0016-04, V2-0016-03)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools"
CASES = r"""
import pytest

@pytest.mark.parametrize("x", [1, 2, 3], ids=["vac\u00eda", "a\\b", "llano"])
def test_text(x):
    assert x

@pytest.mark.parametrize("x", [b"\xff", "\u00f1", "\n"])
def test_value(x):
    assert x
"""
RUN = """
import os, sys
sys.path.insert(0, sys.argv[1])
import pytest, _pytest.python, mutation
os.chdir(sys.argv[3])  # mutmut lee su configuración, al importarlo, de la raíz del repositorio

class Names:
    def pytest_collection_modifyitems(self, items):
        self.ids = [i.nodeid for i in items]

if sys.argv[2] == "con":
    _pytest.python._ascii_escaped_by_config = mutation.stable_escape
names = Names()
args = ["-q", "-p", "no:cacheprovider", "--import-mode=importlib"]
assert pytest.main([*args, "test_x.py"], plugins=[names]) == 0
print("SEGUNDA", int(pytest.main([*args, *names.ids])), len(names.ids))
"""


def _second_run(folder: Path, patched: str) -> str:
    (folder / "test_x.py").write_text(CASES, encoding="utf-8")
    out = subprocess.run(
        [sys.executable, "-c", RUN, str(TOOLS), patched, str(folder)],
        cwd=TOOLS.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    (line,) = [x for x in out.stdout.splitlines() if x.startswith("SEGUNDA")]
    return line


def test_the_second_run_finds_every_case(tmp_path: Path) -> None:
    assert _second_run(tmp_path, "con") == "SEGUNDA 0 6"


def test_without_the_wrapper_it_does_not(tmp_path: Path) -> None:
    """Si pytest lo arregla, este test avisa de que el envoltorio sobra."""
    assert _second_run(tmp_path, "sin") == "SEGUNDA 4 6"
