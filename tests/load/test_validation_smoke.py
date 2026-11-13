"""L7 (humo, G19): el throughput de validación no empeora frente a la línea base.

QUALITY_GATES G19 (decisión 7 aprobada): umbrales de la §3 por 2 en runner alojado y regla
de regresión de la §0. Se aplican las dos (ADV-0002-09):

- absoluto: validar sostiene al menos 2 por 50 eventos/s (P1 de la §3, por 2);
- regresión: falla si la mediana de 5 repeticiones empeora más de 10 % y su IC 95 % no
  se superpone con el de la línea base;
- piso grueso: la mediana nunca cae por debajo de la mitad de la base, aunque las
  muestras sean tan dispersas que el IC alcance la base (verificador, N3).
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


P1_EVENTS_PER_SECOND = 50


def test_validation_throughput_meets_threshold_and_regression_rule() -> None:
    tool = _tool()
    baseline = json.loads(BASELINE.read_text("utf-8"))
    rates = tool.measure(events=2000, reps=5)
    median = statistics.median(rates)
    assert median >= 2 * P1_EVENTS_PER_SECOND, f"mediana {median:.0f} ev/s < 2 por P1"
    assert median >= baseline["median"] / 2, f"mediana {median:.0f} ev/s < 50 % de la base"
    assert not tool.regressed(rates, baseline), (
        f"regresión §0: mediana {median:.0f} ev/s, IC {tool.bootstrap_ci(rates)} "
        f"frente a la base {baseline['median']} ev/s, IC {baseline['ci95']}"
    )


def test_regression_rule_needs_both_conditions() -> None:
    tool = _tool()
    base = {"median": 1000.0, "ci95": [950.0, 1050.0]}
    assert tool.regressed([800.0, 810.0, 790.0, 805.0, 795.0], base)  # -20 %, sin solape
    assert not tool.regressed([920.0, 930.0, 910.0, 925.0, 915.0], base)  # -8 %
    # -15 % de mediana pero con una muestra que hace solapar el IC: no es regresión.
    assert not tool.regressed([850.0, 860.0, 840.0, 980.0, 990.0], base)
    assert not tool.regressed([1000.0] * 5, base)


def test_bootstrap_ci_contains_median() -> None:
    tool = _tool()
    values = [10.0, 11.0, 9.0, 10.5, 9.5]
    low, high = tool.bootstrap_ci(values)
    assert low <= statistics.median(values) <= high
    summary = tool.summarize(values, 100)
    assert summary["median"] == 10.0
