"""Verifica docs/trazabilidad/MATRIZ.md (METODOLOGIA §2.2).

- Todo módulo público (sin ``_`` inicial) de ``packages/*/src`` y ``apps/*/src`` aparece en
  la columna *Componente*, con al menos un test L1 y uno L2.
- Toda ruta citada entre comillas invertidas en las columnas de tests existe.
- Las celdas L1 y L2 de un módulo solo cuentan si citan un archivo ``tests/...py`` que
  existe: un texto cualquiera entre comillas invertidas no es un test (ADV-0002-62).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "docs" / "trazabilidad" / "MATRIZ.md"
PATH = re.compile(r"`([^`]+)`")


def public_modules(root: Path = ROOT) -> set[str]:
    found = set()
    for src in [*root.glob("packages/*/src"), *root.glob("apps/*/src")]:
        for path in src.rglob("*.py"):
            if path.name.startswith("_"):
                continue
            found.add(".".join(path.relative_to(src).with_suffix("").parts))
    return found


def rows(text: str) -> list[list[str]]:
    out = []
    for line in text.splitlines():
        if line.startswith("|") and not line.startswith("|---"):
            out.append([cell.strip() for cell in line.strip("|").split("|")])
    return out[1:]  # sin encabezado


def _is_test_file(ref: str, root: Path) -> bool:
    # Ruta normalizada dentro de ``tests/`` y nombre ``test_*.py``: ni ``tests/../x.py``
    # ni ``tests/conftest.py`` cuentan como test (verificador, N2).
    parts = Path(ref).parts
    return (
        len(parts) >= 2
        and parts[0] == "tests"
        and ".." not in parts
        and parts[-1].startswith("test_")
        and parts[-1].endswith(".py")
        and (root / ref).is_file()
    )


def check(text: str, root: Path = ROOT) -> list[str]:
    errors = []
    by_component: dict[str, list[str]] = {}
    for cells in rows(text):
        if len(cells) != 6:
            errors.append(f"fila con {len(cells)} columnas: {cells[:1]}")
            continue
        for name in PATH.findall(cells[1]):
            by_component[name] = cells
        for cell in cells[2:]:
            for ref in PATH.findall(cell):
                if "/" in ref and not (root / ref).exists():
                    errors.append(f"no existe {ref}")
    for module in sorted(public_modules(root)):
        cells = by_component.get(module)
        if cells is None:
            errors.append(f"módulo sin fila en la matriz: {module}")
        elif not any(_is_test_file(r, root) for r in PATH.findall(cells[2])) or not any(
            _is_test_file(r, root) for r in PATH.findall(cells[3])
        ):
            errors.append(f"{module} sin test L1 o L2")
    return errors


def main() -> int:
    errors = check(MATRIX.read_text(encoding="utf-8"))
    for error in errors:
        print(f"::error::trazabilidad: {error}")
    print(f"trazabilidad: {len(public_modules())} módulos públicos, {len(errors)} errores")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
