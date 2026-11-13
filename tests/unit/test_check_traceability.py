"""L1: el verificador de la matriz de trazabilidad detecta huecos (no da verde en falso)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("trace", ROOT / "tools/check_traceability.py")
assert spec is not None
assert spec.loader is not None
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

HEADER = "| R | C | L1 | L2 | L3 | O |\n|---|---|---|---|---|---|\n"


def test_real_matrix_is_complete() -> None:
    assert tool.check((ROOT / "docs/trazabilidad/MATRIZ.md").read_text("utf-8")) == []
    assert "guardian_domain.clock" in tool.public_modules()
    assert not any(m.split(".")[-1].startswith("_") for m in tool.public_modules())


def test_missing_module_row_is_reported() -> None:
    errors = tool.check(HEADER)
    assert any("guardian_domain.clock" in e for e in errors)


def test_missing_l2_and_missing_file_are_reported() -> None:
    row = "| r | `guardian_domain.clock` | `tests/unit/domain/test_clock.py` | | | |\n"
    bad = "| r | x | `tests/no/existe.py` | `tests/unit/domain/test_ids.py` | | |\n"
    errors = tool.check(HEADER + row + bad + "| uno | dos |\n")
    assert any("guardian_domain.clock sin test L1 o L2" in e for e in errors)
    assert any("no existe tests/no/existe.py" in e for e in errors)
    assert any("columnas" in e for e in errors)
