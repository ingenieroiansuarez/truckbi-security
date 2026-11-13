"""L7 (humo, G19): el throughput de validación no empeora groseramente frente a la línea base.

En runner alojado el umbral es 2 veces la línea base (QUALITY_GATES §0, decisión 7 aprobada):
falla si la mediana de 5 repeticiones cae por debajo de la mitad de la mediana guardada.
"""

from __future__ import annotations

import importlib.util
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "perf" / "baselines" / "validation-throughput.json"


def _tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "validation_throughput", ROOT / "tools" / "perf" / "validation_throughput.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_baseline_file_is_well_formed() -> None:
    data = json.loads(BASELINE.read_text("utf-8"))
    assert data["metric"] == "parse_event_events_per_second"
    assert data["reps"] >= 5
    low, high = data["ci95"]
    assert low <= data["median"] <= high
    assert data["binding"] is False


def test_validation_throughput_not_below_half_of_baseline() -> None:
    baseline = json.loads(BASELINE.read_text("utf-8"))["median"]
    rates = _tool().measure(events=2000, reps=5)
    median = statistics.median(rates)
    floor = baseline / 2
    assert median >= floor, f"mediana {median:.0f} ev/s < {floor:.0f} (50 % de la base)"


def test_bootstrap_ci_contains_median() -> None:
    tool = _tool()
    values = [10.0, 11.0, 9.0, 10.5, 9.5]
    low, high = tool.bootstrap_ci(values)
    assert low <= statistics.median(values) <= high
    summary = tool.summarize(values, 100)
    assert summary["median"] == 10.0
