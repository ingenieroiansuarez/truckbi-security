"""L1: el reparto de G08 en trozos cubre cada mutante una sola vez y no inventa resultados."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("g08_shards", ROOT / "tools/g08_shards.py")
assert spec is not None
assert spec.loader is not None
tool = importlib.util.module_from_spec(spec)
sys.modules["g08_shards"] = tool
spec.loader.exec_module(tool)

SRC = "packages/adapters/src/guardian_adapters/big.py"


def _meta(root: Path, source: str, codes: dict[str, int | None]) -> None:
    path = root / f"{source}.meta"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"exit_code_by_key": codes, "other": 1}), "utf-8")


def _codes(root: Path, source: str) -> dict[str, int | None]:
    data = json.loads((root / f"{source}.meta").read_text("utf-8"))
    return data["exit_code_by_key"]  # type: ignore[no-any-return]


def test_mutant_names_are_sorted_and_empty_without_meta(tmp_path: Path) -> None:
    _meta(tmp_path, SRC, {"m.b": None, "m.a": None})
    assert tool.mutant_names(tmp_path, SRC) == ["m.a", "m.b"]
    assert tool.mutant_names(tmp_path, "apps/x/src/guardian_x/none.py") == []


def test_plan_splits_big_files_and_keeps_small_or_unknown_whole(tmp_path: Path) -> None:
    _meta(tmp_path, SRC, {f"m.{i}": None for i in range(5)})
    small = "apps/edge/src/guardian_edge/s.py"
    _meta(tmp_path, small, {"m.x": None, "m.y": None})
    empty = "apps/edge/src/guardian_edge/e.py"
    _meta(tmp_path, empty, {})
    missing = "apps/edge/src/guardian_edge/__init__.py"
    matrix = tool.plan(tmp_path, [SRC, small, empty, missing], 2)
    assert matrix == [
        {"file": SRC, "part": 0, "parts": 3},
        {"file": SRC, "part": 1, "parts": 3},
        {"file": SRC, "part": 2, "parts": 3},
        {"file": small, "part": 0, "parts": 1},
        {"file": empty, "part": 0, "parts": 1},
        {"file": missing, "part": 0, "parts": 1},
    ]
    assert tool.plan(tmp_path, [SRC], 5) == [{"file": SRC, "part": 0, "parts": 1}]


def test_plan_rejects_a_non_positive_shard_size(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="al menos 1"):
        tool.plan(tmp_path, [SRC], 0)


def test_shards_cover_every_name_exactly_once() -> None:
    names = [f"m.{i:02d}" for i in range(11)]
    parts = [tool.shard_names(names, k, 3) for k in range(3)]
    assert sorted(n for part in parts for n in part) == names
    assert all(set(a).isdisjoint(b) for a in parts for b in parts if a is not b)
    assert tool.shard_names(names, 0, 1) == names


@pytest.mark.parametrize(("part", "parts"), [(-1, 2), (2, 2), (0, 0)])
def test_shard_rejects_a_part_out_of_range(part: int, parts: int) -> None:
    with pytest.raises(ValueError, match="fuera de"):
        tool.shard_names(["m.a"], part, parts)


def test_merge_takes_each_result_from_the_part_that_ran_it(tmp_path: Path) -> None:
    a, b, dest = tmp_path / "a", tmp_path / "b", tmp_path / "dest"
    _meta(a, SRC, {"m.1": 1, "m.2": None, "m.3": None})
    _meta(b, SRC, {"m.1": None, "m.2": 0, "m.3": None})
    other = "apps/edge/src/guardian_edge/o.py"
    _meta(b, other, {"m.o": 33})
    assert tool.merge(dest, [a, b]) == []
    assert _codes(dest, SRC) == {"m.1": 1, "m.2": 0, "m.3": None}
    assert _codes(dest, other) == {"m.o": 33}
    assert json.loads((dest / f"{SRC}.meta").read_text("utf-8"))["other"] == 1


def test_merge_keeps_the_same_result_and_reports_a_contradiction(tmp_path: Path) -> None:
    a, b, dest = tmp_path / "a", tmp_path / "b", tmp_path / "dest"
    _meta(a, SRC, {"m.1": 1, "m.2": 1})
    _meta(b, SRC, {"m.1": 1, "m.2": 0})
    assert tool.merge(dest, [a, b]) == [f"{SRC}.meta: m.2 tiene 1 y 0"]
    assert _codes(dest, SRC) == {"m.1": 1, "m.2": 1}


def test_cli_plan_names_and_merge(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mutants = tmp_path / "mutants"
    _meta(mutants, SRC, {"m.a": None, "m.b": None, "m.c": None})
    assert tool.main(["--mutants", str(mutants), "plan", "--per-shard", "2", SRC]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"file": SRC, "part": 0, "parts": 2},
        {"file": SRC, "part": 1, "parts": 2},
    ]
    assert tool.main(["--mutants", str(mutants), "names", SRC, "1", "2"]) == 0
    assert capsys.readouterr().out == "m.b\n"
    a, b = tmp_path / "a", tmp_path / "b"
    _meta(a, SRC, {"m.a": 1})
    _meta(b, SRC, {"m.a": 0})
    assert tool.main(["merge", str(tmp_path / "d"), str(a)]) == 0
    assert tool.main(["merge", str(tmp_path / "e"), str(a), str(b)]) == 1
    assert "error: " in capsys.readouterr().err
