"""L1: la compuerta G08 no da verde en falso (corridas incompletas, umbral por paquete)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_mutation", ROOT / "tools/check_mutation.py")
assert spec is not None
assert spec.loader is not None
tool = importlib.util.module_from_spec(spec)
sys.modules["check_mutation"] = tool
spec.loader.exec_module(tool)


def _meta(root: Path, source: str, codes: dict[str, int | None]) -> None:
    path = root / f"{source}.meta"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"exit_code_by_key": codes}), "utf-8")


def test_scores_classify_every_exit_code(tmp_path: Path) -> None:
    src = "packages/domain/src/guardian_domain/a.py"
    codes = {f"k{i}": c for i, c in enumerate([1, 36, 37, -9, 0, 33, 35, 34, None])}
    _meta(tmp_path, src, codes)
    score = tool.scores(tmp_path)["guardian_domain"]
    assert (score.detected, score.undetected, score.unchecked) == (4, 3, 1)
    assert score.total == 7
    assert score.percent == pytest.approx(400 / 7)


def test_domain_threshold_is_90_and_rest_80(tmp_path: Path) -> None:
    # 17 de 20 = 85 %: pasa en adapters (80 %) y falla en domain (90 %).
    codes = {f"k{i}": 1 if i < 17 else 0 for i in range(20)}
    _meta(tmp_path, "packages/domain/src/guardian_domain/a.py", codes)
    _meta(tmp_path, "packages/adapters/src/guardian_adapters/b.py", codes)
    errors = tool.check(tool.scores(tmp_path))
    assert len(errors) == 1
    assert errors[0].startswith("guardian_domain: 85.00 % < 90 %")


def test_unchecked_mutants_fail_the_gate(tmp_path: Path) -> None:
    _meta(tmp_path, "apps/edge/src/guardian_edge/c.py", {"k": 1, "u": None})
    assert tool.check(tool.scores(tmp_path)) == ["guardian_edge: 1 mutantes sin resultado"]


def test_no_results_is_an_error_and_empty_package_scores_100(tmp_path: Path) -> None:
    assert tool.check({}) != []
    _meta(tmp_path, "apps/edge/src/guardian_edge/c.py", {"s": 34})
    result = tool.scores(tmp_path)
    assert result["guardian_edge"].percent == 100.0
    assert tool.check(result) == []


def test_only_limits_to_changed_files(tmp_path: Path) -> None:
    _meta(tmp_path, "apps/edge/src/guardian_edge/c.py", {"k": 0})
    _meta(tmp_path, "apps/edge/src/guardian_edge/d.py", {"k": 1})
    only = tool.scores(tmp_path, ["apps/edge/src/guardian_edge/d.py"])
    assert only["guardian_edge"].percent == 100.0


def test_main_reports_and_exits(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _meta(tmp_path, "apps/edge/src/guardian_edge/c.py", {"k": 0})
    assert tool.main(["--mutants", str(tmp_path)]) == 1
    out = capsys.readouterr()
    assert "guardian_edge: 0.00 % (0/1, umbral 80 %)" in out.out
    assert "error: guardian_edge" in out.err
    _meta(tmp_path, "apps/edge/src/guardian_edge/c.py", {"k": 1})
    assert tool.main(["--mutants", str(tmp_path)]) == 0


def test_mutant_glob_maps_sources_and_ignores_the_rest() -> None:
    assert tool.mutant_glob("packages/adapters/src/guardian_adapters/sqlite_store.py") == (
        "guardian_adapters.sqlite_store.*"
    )
    assert tool.mutant_glob("apps/edge/src/guardian_edge/__init__.py") == "guardian_edge.x*"
    assert tool.mutant_glob("tests/unit/test_x.py") is None
    assert tool.mutant_glob("packages/contracts/src/guardian_contracts/schema.json") is None
    assert tool.mutant_glob("packages/domain/src/otro/m.py") is None
    assert tool.mutant_glob("packages/domain/src.py") is None


def test_main_globs_prints_one_pattern_per_source(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--globs", "packages/domain/src/guardian_domain/retention.py", "docs/x.md"]
    assert tool.main(args) == 0
    assert capsys.readouterr().out == "guardian_domain.retention.*\n"


def test_only_file_without_mutants_fails_unless_exempt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # ADV-0003-10: un archivo cambiado sin mutantes no da 100 % en silencio.
    empty = "packages/domain/src/guardian_domain/empty.py"
    _meta(tmp_path, empty, {})
    _meta(tmp_path, "packages/domain/src/guardian_domain/retention.py", {})
    missing = "packages/adapters/src/guardian_adapters/missing.py"
    assert tool.files_without_mutants(tmp_path, [empty, missing, "tools/x.py"]) == [
        missing,
        empty,
    ]
    assert tool.files_without_mutants(tmp_path, list(tool.EXEMPT)) == []
    rc = tool.main(["--mutants", str(tmp_path), "--only", empty])
    out, err = capsys.readouterr()
    assert rc == 1
    assert "guardian_domain: sin mutantes, no aplica (no cuenta como aprobado)" in out
    assert f"error: {empty}: ningún mutante medido y no está en EXEMPT" in err


def test_skipped_only_counts_as_without_mutants(tmp_path: Path) -> None:
    src = "apps/edge/src/guardian_edge/c.py"
    _meta(tmp_path, src, {"s": 34})
    assert tool.files_without_mutants(tmp_path, [src]) == [src]
    _meta(tmp_path, src, {"s": 34, "k": 1})
    assert tool.files_without_mutants(tmp_path, [src]) == []


def test_exempt_entries_name_existing_files_and_a_reason() -> None:
    for source, reason in tool.EXEMPT.items():
        assert (ROOT / source).is_file(), source
        assert "tests/" in reason


def test_only_exempt_or_out_of_scope_files_is_not_applicable(tmp_path: Path) -> None:
    # ADV-0013-CI-08: un PR que solo toca archivos exentos no deja G08 en rojo.
    exempt = sorted(tool.EXEMPT)[0]
    args = ["--mutants", str(tmp_path), "--only", exempt, "README.md"]
    assert tool.main(args) == 0


def test_an_in_scope_file_without_results_still_fails(tmp_path: Path) -> None:
    # Basta un archivo en alcance para que la compuerta se aplique completa.
    exempt = sorted(tool.EXEMPT)[0]
    source = "packages/adapters/src/guardian_adapters/cloud.py"
    assert tool.main(["--mutants", str(tmp_path), "--only", exempt, source]) == 1


def test_an_exempt_file_with_measured_mutants_still_gets_the_threshold(tmp_path: Path) -> None:
    # V1-0013-CI-02: EXEMPT solo perdona no tener mutantes; si el archivo exento tiene
    # resultados, el umbral se aplica (retention.py tiene mutantes que sí se miden).
    source = "packages/domain/src/guardian_domain/retention.py"
    assert source in tool.EXEMPT
    _meta(tmp_path, source, {f"k{i}": 1 if i < 8 else 0 for i in range(10)})
    assert tool.main(["--mutants", str(tmp_path), "--only", source]) == 1
