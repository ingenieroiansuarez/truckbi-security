"""INV-06 (arquitectura, desde el Sprint 1): el dominio no depende de la nube, de visión/ML ni
de adaptadores. Complementa al contrato de import-linter con una lista **permitida** cerrada:
cualquier import nuevo en el dominio obliga a revisar este test.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = ROOT / "packages" / "domain" / "src" / "guardian_domain"
ALLOWED_TOP_LEVEL = {
    "__future__",
    "collections",
    "dataclasses",
    "datetime",
    "enum",
    "hashlib",
    "heapq",
    "types",
    "typing",
    "uuid",
}
ALLOWED_INTERNAL = {"guardian_domain"}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"import relativo en {path.name}"
            assert node.module is not None
            found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and getattr(node.func, "id", None) == "__import__":
            raise AssertionError(f"__import__ dinámico en {path.name}")
    return found


def test_domain_has_modules() -> None:
    assert len(list(DOMAIN.glob("*.py"))) >= 3


def test_domain_imports_only_the_closed_allowlist() -> None:
    for path in sorted(DOMAIN.rglob("*.py")):
        extra = _imports(path) - ALLOWED_TOP_LEVEL - ALLOWED_INTERNAL
        assert not extra, f"{path.name} importa {sorted(extra)}"


def test_domain_has_no_importlib_or_dynamic_loading() -> None:
    for path in sorted(DOMAIN.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "importlib" not in text
        assert "__import__" not in text
