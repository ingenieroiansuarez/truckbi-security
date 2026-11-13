"""Línea base de carga del Sprint 1: throughput de validación de eventos (G19).

Mide ``parse_event`` (frontera JSON completa: tamaño, decodificación estricta, schema con
``format``, modelo) sobre los ejemplos válidos del contrato. Repite ``--reps`` veces y
reporta mediana e intervalo de confianza del 95 % (bootstrap determinista), como pide la
regla de regresión de QUALITY_GATES §0.

Uso:
  uv run python tools/perf/validation_throughput.py \
      --write perf/baselines/validation-throughput.json
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import sys
import time
from pathlib import Path

from guardian_contracts import parse_event

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = sorted((ROOT / "packages/contracts/examples/valid").glob("*.json"))


def measure(events: int, reps: int) -> list[float]:
    """Devuelve eventos/s de cada repetición."""
    payloads = [p.read_bytes() for p in EXAMPLES]
    rates = []
    for _ in range(reps):
        start = time.perf_counter()
        for i in range(events):
            parse_event(payloads[i % len(payloads)])
        rates.append(events / (time.perf_counter() - start))
    return rates


def bootstrap_ci(values: list[float], rounds: int = 2000) -> tuple[float, float]:
    """IC 95 % de la mediana por bootstrap con semilla fija."""
    rng = random.Random(1)  # noqa: S311  # nosec B311  (estadística, no criptografía)
    medians = sorted(statistics.median(rng.choices(values, k=len(values))) for _ in range(rounds))
    return medians[int(0.025 * rounds)], medians[int(0.975 * rounds) - 1]


def regressed(rates: list[float], baseline: dict[str, object]) -> bool:
    """Regla de regresión de QUALITY_GATES §0 para una métrica de throughput.

    Falla si la mediana empeora más de 10 % **y** el IC 95 % no se superpone con el de
    la línea base (para throughput, peor es menor).
    """
    base_median = float(baseline["median"])  # type: ignore[arg-type]
    base_low = float(baseline["ci95"][0])  # type: ignore[index]
    _, high = bootstrap_ci(rates)
    return statistics.median(rates) < 0.9 * base_median and high < base_low


def summarize(rates: list[float], events: int) -> dict[str, object]:
    low, high = bootstrap_ci(rates)
    return {
        "metric": "parse_event_events_per_second",
        "events_per_rep": events,
        "reps": len(rates),
        "median": round(statistics.median(rates), 1),
        "ci95": [round(low, 1), round(high, 1)],
        "samples": [round(r, 1) for r in rates],
        "machine": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "processor": platform.machine(),
        },
        "binding": False,
        "note": "Medido fuera de la máquina de referencia (U-11): orientativo, no vinculante.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", type=int, default=5000)
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    result = summarize(measure(args.events, args.reps), args.events)
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.write:
        args.write.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
