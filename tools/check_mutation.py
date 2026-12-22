"""Compuerta G08: puntaje de mutación por paquete contra los umbrales de QUALITY_GATES.

Lee los ``*.meta`` que mutmut deja en ``mutants/`` y calcula, por paquete, la proporción
de mutantes detectados. Detectado: ``killed``, ``timeout``, ``caught by type check`` y
``segfault`` (el test hizo caer el proceso). No detectado: ``survived``, ``no tests`` y
``suspicious``. ``skipped`` (``# pragma: no mutate``) no cuenta. Un mutante ``not checked``
significa que la corrida quedó incompleta y hace fallar la compuerta: nunca da verde por
omisión. Un paquete sin mutantes se informa como "no aplica", nunca como 100 %, y un
archivo de ``--only`` sin mutantes hace fallar la compuerta salvo que esté en ``EXEMPT``
con su razón (ADV-0003-10).

Uso: ``uv run python tools/check_mutation.py [--mutants DIR] [--only RUTA ...]``.
``--only`` limita la compuerta a esos archivos fuente (PR: archivos cambiados).
``--globs RUTA ...`` solo imprime los patrones de mutantes de esos archivos fuente, uno por
línea, para pasarlos a ``tools/mutation.py run`` (los archivos fuera de ``*/src/guardian_*``
se ignoran).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

THRESHOLDS = {"guardian_domain": 90.0}
DEFAULT_THRESHOLD = 80.0

DETECTED = {1, 3, 36, 37, -24, 24, 152, 255, -11, -9}
UNDETECTED = {0, 5, 33, 35}
SKIPPED = {34}

# Archivos fuente que mutmut no puede mutar, con la razón y el test que los cubre.
EXEMPT = {
    "packages/domain/src/guardian_domain/retention.py": (
        "tabla a nivel de módulo, que mutmut 3 no muta; la cubre "
        "tests/spec/test_journal_priority_spec.py tipo por tipo"
    ),
    # Exento por decisión de ian (2026-12-04, PR #13).
    "apps/mock-cloud/src/guardian_mock_cloud/__init__.py": (
        "solo reexporta nombres (imports y __all__), sin funciones que mutmut pueda mutar; "
        "la cubre tests/unit/mock_cloud/test_mock_cloud.py, que importa del paquete"
    ),
    # Mismo caso que el anterior. Propuesto en el PR #16; ian lo confirma o lo revierte al revisar.
    "packages/contracts/src/guardian_contracts/__init__.py": (
        "solo reexporta nombres (imports y __all__), sin funciones que mutmut pueda mutar; "
        "la cubre tests/unit/contracts, que importa del paquete"
    ),
}


@dataclass
class Score:
    package: str
    detected: int = 0
    undetected: int = 0
    unchecked: int = 0

    @property
    def total(self) -> int:
        return self.detected + self.undetected

    @property
    def percent(self) -> float:
        return 100.0 if self.total == 0 else 100.0 * self.detected / self.total

    @property
    def threshold(self) -> float:
        return THRESHOLDS.get(self.package, DEFAULT_THRESHOLD)


def package_of(meta: Path, mutants: Path) -> tuple[str, str]:
    """Paquete (``guardian_x``) y ruta fuente relativa al repo de un ``*.py.meta``."""
    source = meta.relative_to(mutants).with_suffix("")
    package = next(p for p in source.parts if p.startswith("guardian_"))
    return package, source.as_posix()


def mutant_glob(source: str) -> str | None:
    """Patrón de mutmut para un archivo fuente, o ``None`` si no es código mutado."""
    parts = Path(source).with_suffix("").parts
    if Path(source).suffix != ".py" or "src" not in parts:
        return None
    module = parts[parts.index("src") + 1 :]
    if not module or not module[0].startswith("guardian_"):
        return None
    if module[-1] == "__init__":
        return ".".join(module[:-1]) + ".x*"
    return ".".join(module) + ".*"


def scores(mutants: Path, only: Iterable[str] = ()) -> dict[str, Score]:
    wanted = {Path(p).as_posix() for p in only}
    result: dict[str, Score] = {}
    for meta in sorted(mutants.rglob("*.py.meta")):
        package, source = package_of(meta, mutants)
        if wanted and source not in wanted:
            continue
        score = result.setdefault(package, Score(package))
        data = json.loads(meta.read_text("utf-8"))
        for code in data["exit_code_by_key"].values():
            if code in DETECTED:
                score.detected += 1
            elif code in SKIPPED:
                continue
            elif code in UNDETECTED:
                score.undetected += 1
            else:
                score.unchecked += 1
    return result


def files_without_mutants(mutants: Path, only: Iterable[str]) -> list[str]:
    """Archivos de ``only`` sin ningún mutante medido que no estén en ``EXEMPT``."""
    missing = []
    for source in sorted({Path(p).as_posix() for p in only}):
        if mutant_glob(source) is None or source in EXEMPT:
            continue
        meta = mutants / (source + ".meta")
        codes = json.loads(meta.read_text("utf-8"))["exit_code_by_key"] if meta.exists() else {}
        if not [c for c in codes.values() if c not in SKIPPED]:
            missing.append(source)
    return missing


def check(result: dict[str, Score]) -> list[str]:
    if not result:
        return ["no hay resultados de mutmut: ¿se corrió `tools/mutation.py run`?"]
    errors = []
    for score in result.values():
        if score.unchecked:
            errors.append(f"{score.package}: {score.unchecked} mutantes sin resultado")
        if score.total and score.percent < score.threshold:
            errors.append(
                f"{score.package}: {score.percent:.2f} % < {score.threshold:.0f} % "
                f"({score.undetected} sin detectar de {score.total})"
            )
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mutants", type=Path, default=Path("mutants"))
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--globs", nargs="*")
    args = parser.parse_args(argv)
    if args.globs is not None:
        for source in args.globs:
            glob = mutant_glob(source)
            if glob is not None:
                print(glob)
        return 0
    result = scores(args.mutants, args.only)
    in_scope = [
        source
        for source in {Path(p).as_posix() for p in args.only}
        if mutant_glob(source) is not None and source not in EXEMPT
    ]
    if args.only and not in_scope and not result:
        # Un PR que solo toca archivos exentos o fuera de alcance no tiene nada que medir
        # (ADV-0013-CI-08). Con un solo archivo en alcance, la compuerta se aplica completa.
        print("solo archivos exentos o fuera de alcance: G08 no aplica")
        return 0
    for score in result.values():
        if score.total == 0:
            print(f"{score.package}: sin mutantes, no aplica (no cuenta como aprobado)")
            continue
        print(
            f"{score.package}: {score.percent:.2f} % ({score.detected}/{score.total}, "
            f"umbral {score.threshold:.0f} %)"
        )
    errors = check(result)
    errors += [
        f"{source}: ningún mutante medido y no está en EXEMPT"
        for source in files_without_mutants(args.mutants, args.only)
    ]
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
