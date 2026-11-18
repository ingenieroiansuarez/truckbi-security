"""L7 (humo, G19): evaluación de reglas a 50 eventos/s y replay del reducer (QUALITY_GATES
§3 P1 y ROADMAP Sprint 3).

Umbral de evaluación de reglas: p95 ≤ 500 ms, por 2 en runner alojado (QUALITY_GATES §0).
El replay de 1 millón de eventos va en la corrida completa (``GUARDIAN_REDUCER_EVENTS``,
``long-runs.yml``); en cada PR, 100 000. Sin máquina de referencia (U-11) las cifras son
orientativas.
"""

from __future__ import annotations

import importlib.util
import json
import os
import statistics
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HOSTED_FACTOR = 2
RULES_P95_S = 0.5
REPLAY_EVENTS = int(os.environ.get("GUARDIAN_REDUCER_EVENTS", "100000"))
# El estado del reducer es acotado: la memoria no crece con la historia.
RSS_GROWTH_LIMIT = 16 * 1024 * 1024
RULES_BASELINE = ROOT / "perf" / "baselines" / "reducer-rules-p95.json"
THROUGHPUT_BASELINE = ROOT / "perf" / "baselines" / "reducer-throughput.json"


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "reducer_load", ROOT / "tools" / "perf" / "reducer_load.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_rule_evaluation_p95_at_50_events_per_second() -> None:
    result = _tool().run_rules(60.0)
    print(json.dumps(result))
    assert result["events"] == 3000
    assert result["p95_s"] <= RULES_P95_S * HOSTED_FACTOR


def test_reducer_replay_is_bounded_in_memory() -> None:
    result = _tool().run_replay(REPLAY_EVENTS)
    print(json.dumps(result))
    assert result["events"] == REPLAY_EVENTS
    assert result["evidence_in_state"] <= 256
    assert result["incidents_in_state"] <= 8
    assert result["rss_after_bytes"] - result["rss_before_bytes"] < RSS_GROWTH_LIMIT


def test_distinct_identifiers_do_not_grow_the_state() -> None:
    """ADV-0010-52/60: identificadores siempre nuevos no hacen crecer el estado."""
    from guardian_domain.state import STATE_COLLECTION_LIMIT

    result = _tool().run_distinct(min(REPLAY_EVENTS, 30_000))
    print(json.dumps(result))
    assert result["doors_in_state"] <= STATE_COLLECTION_LIMIT
    assert result["windows_in_state"] <= STATE_COLLECTION_LIMIT
    assert 0 < result["sensors_in_state"] <= STATE_COLLECTION_LIMIT
    assert result["evidence_in_state"] <= 256
    assert result["rss_after_bytes"] - result["rss_before_bytes"] < RSS_GROWTH_LIMIT


def test_reducer_throughput_regression_rule() -> None:
    """QUALITY_GATES §0 (G19): mediana de 5 repeticiones contra la línea base, con el
    mismo piso grueso de la mitad de la base que la validación (ADV-0010-60)."""
    tool = _tool()
    baseline = json.loads(THROUGHPUT_BASELINE.read_text("utf-8"))
    assert baseline["reps"] >= 5
    rates = tool.measure_throughput(baseline["events_per_rep"], 5)
    median = statistics.median(rates)
    print(json.dumps({"rates": rates, "baseline": baseline["median"]}))
    assert median >= baseline["median"] / 2, f"mediana {median:.0f} ev/s < 50 % de la base"
    assert not tool.regressed(rates, baseline)


def test_regression_rule_needs_both_conditions() -> None:
    tool = _tool()
    base = {"median": 1000.0, "ci95": [950.0, 1050.0]}
    assert not tool.regressed([1000.0] * 5, base)
    assert tool.regressed([500.0] * 5, base)
    # Mediana peor que 10 % pero IC que alcanza la base: no es regresión.
    assert not tool.regressed([600.0, 700.0, 880.0, 960.0, 1100.0], base)


def test_rule_evaluation_regression_rule() -> None:
    """QUALITY_GATES §0 para la latencia de reglas: mediana de 5 p95 contra la línea base
    (ADV-0010-60). El umbral absoluto por 2 sigue en ``test_rule_evaluation_p95…``."""
    tool = _tool()
    baseline = json.loads(RULES_BASELINE.read_text("utf-8"))
    assert baseline["reps"] >= 5
    samples = tool.measure_rules_p95(baseline["seconds_per_rep"], 5)
    print(json.dumps({"samples": samples, "baseline": baseline["median"]}))
    assert not tool.regressed_latency(samples, baseline)


def test_latency_regression_rule_needs_both_conditions() -> None:
    tool = _tool()
    base = {"median": 1.0, "ci95": [0.9, 1.1]}
    assert not tool.regressed_latency([1.0] * 5, base)
    assert tool.regressed_latency([2.0] * 5, base)
    assert not tool.regressed_latency([0.9, 1.0, 1.15, 1.3, 1.6], base)
