"""Lanza mutmut (G08) con las rutas de import del monorepo.

mutmut 3.x solo antepone ``mutants/``, ``mutants/src`` y ``mutants/source`` a
``sys.path``. Aquí el código vive en ``packages/*/src`` y ``apps/*/src`` (instalados en
modo editable), así que sin este ajuste los tests importarían el original y mutmut
reportaría "no tests" para cada mutante. Este envoltorio antepone las copias mutadas de
cada ``source_paths`` de ``[tool.mutmut]`` y quita las originales de ``sys.path``.

Uso: ``uv run python tools/mutation.py run [nombres de mutantes...]`` (los mismos
argumentos que ``mutmut``).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import _pytest.python as pytest_python
import mutmut.__main__ as mutmut_main
import mutmut.mutation.file_mutation as mutmut_file_mutation
from mutmut.configuration import config
from mutmut.utils import format_utils

_original_get_mutant_name = format_utils.get_mutant_name


def monorepo_mutant_name(relative_source_path: Path, mutant_method_name: str) -> str:
    """Nombre del mutante relativo al ``source_path`` que lo contiene.

    mutmut deriva el nombre de la ruta (``packages.domain.src.guardian_domain...``), pero
    el trampolín registra el módulo importado (``guardian_domain...``); sin quitar el
    prefijo ningún test "cubre" ningún mutante.
    """
    path = Path(relative_source_path)
    for root in config().source_paths:
        if path.is_relative_to(root):
            path = path.relative_to(root)
            break
    return _original_get_mutant_name(path, mutant_method_name)


def setup_monorepo_paths() -> None:
    """Antepone ``mutants/<source_path>`` y elimina ``<source_path>`` de ``sys.path``."""
    originals = {Path(p).resolve() for p in config().source_paths}
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() not in originals]
    for path in reversed(config().source_paths):
        sys.path.insert(0, str((Path("mutants") / path).absolute()))


_original_escape = pytest_python._ascii_escaped_by_config


def stable_escape(val: str | bytes, config: Any) -> str:
    """El escape de los nombres de caso de pytest, sin tocar lo ya escapado.

    mutmut corre pytest varias veces en un mismo proceso. Desde la segunda, pytest vuelve a
    escapar los nombres con tildes (``\\xed`` pasa a ``\\\\xed``) y no encuentra el test que él
    mismo anotó en la primera (CI-0016-04).
    """
    if isinstance(val, str) and val.isascii() and val.isprintable():
        return val
    return _original_escape(val, config)


def main() -> None:
    pytest_python._ascii_escaped_by_config = stable_escape
    mutmut_main.setup_source_paths = setup_monorepo_paths
    for module in (format_utils, mutmut_main, mutmut_file_mutation):
        module.get_mutant_name = monorepo_mutant_name  # type: ignore[attr-defined]
    sys.argv[0] = "mutmut"
    mutmut_main.cli()


if __name__ == "__main__":
    main()
