"""Reparte G08 (mutmut) en trozos que caben en un runner alojado de GitHub.

Un runner alojado tiene 4 vCPU con el repo público y 2 con el repo privado, y un job dura
como mucho 6 h. Un archivo grande
(``sqlite_store.py``, ~1 800 mutantes) no cabe en un solo job, así que cada archivo cambiado
se parte en trozos de a lo sumo ``--per-shard`` mutantes. mutmut deja en
``mutants/<fuente>.meta`` todos los mutantes del archivo apenas los genera (con resultado
``null``); de ahí salen los nombres.

Comandos:

- ``plan [--per-shard N] FUENTE...``: imprime en JSON la matriz ``[{file, part, parts}]``.
  Un archivo sin ``.meta`` o sin mutantes va en un solo trozo (la compuerta decide).
- ``names FUENTE PARTE PARTES``: imprime los nombres de mutante de ese trozo, uno por línea.
- ``merge DESTINO ORIGEN...``: junta los ``.meta`` de los trozos (cada uno con sus
  resultados y ``null`` en los demás) en ``DESTINO/<fuente>.meta``. Un mutante con dos
  resultados distintos es un error.

Uso: ``uv run python tools/g08_shards.py <comando> ...`` desde la raíz, con ``mutants/``
ya generado (``plan`` y ``names``).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

DEFAULT_PER_SHARD = 600


def mutant_names(mutants: Path, source: str) -> list[str]:
    """Nombres de mutante de un archivo fuente, en orden, o ``[]`` si no tiene ``.meta``."""
    meta = mutants / (source + ".meta")
    if not meta.is_file():
        return []
    return sorted(json.loads(meta.read_text("utf-8"))["exit_code_by_key"])


def plan(mutants: Path, sources: Sequence[str], per_shard: int) -> list[dict[str, object]]:
    if per_shard < 1:
        raise ValueError("per_shard debe ser al menos 1")
    matrix: list[dict[str, object]] = []
    for source in sources:
        parts = max(1, math.ceil(len(mutant_names(mutants, source)) / per_shard))
        matrix += [{"file": source, "part": k, "parts": parts} for k in range(parts)]
    return matrix


def shard_names(names: Sequence[str], part: int, parts: int) -> list[str]:
    if not 0 <= part < parts:
        raise ValueError(f"parte {part} fuera de 0..{parts - 1}")
    return list(names[part::parts])


def merge(dest: Path, sources: Sequence[Path]) -> list[str]:
    """Junta los ``.meta`` de cada trozo por ruta relativa; devuelve los conflictos."""
    merged: dict[str, dict[str, Any]] = {}
    conflicts: list[str] = []
    for root in sources:
        for meta in sorted(root.rglob("*.py.meta")):
            rel = meta.relative_to(root).as_posix()
            data = json.loads(meta.read_text("utf-8"))
            if rel not in merged:
                merged[rel] = data
                continue
            codes = merged[rel]["exit_code_by_key"]
            for key, code in data["exit_code_by_key"].items():
                if code is None:
                    continue
                if codes.get(key) is not None and codes[key] != code:
                    conflicts.append(f"{rel}: {key} tiene {codes[key]} y {code}")
                    continue
                codes[key] = code
    for rel, data in merged.items():
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), "utf-8")
    return conflicts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mutants", type=Path, default=Path("mutants"))
    sub = parser.add_subparsers(dest="command", required=True)
    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--per-shard", type=int, default=DEFAULT_PER_SHARD)
    p_plan.add_argument("sources", nargs="*")
    p_names = sub.add_parser("names")
    p_names.add_argument("source")
    p_names.add_argument("part", type=int)
    p_names.add_argument("parts", type=int)
    p_merge = sub.add_parser("merge")
    p_merge.add_argument("dest", type=Path)
    p_merge.add_argument("roots", type=Path, nargs="*")
    args = parser.parse_args(argv)
    if args.command == "plan":
        print(json.dumps(plan(args.mutants, args.sources, args.per_shard)))
        return 0
    if args.command == "names":
        names = mutant_names(args.mutants, args.source)
        for name in shard_names(names, args.part, args.parts):
            print(name)
        return 0
    conflicts = merge(args.dest, args.roots)
    for conflict in conflicts:
        print(f"error: {conflict}", file=sys.stderr)
    return 1 if conflicts else 0


if __name__ == "__main__":
    raise SystemExit(main())
