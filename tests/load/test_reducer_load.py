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
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HOSTED_FACTOR = 2
RULES_P95_S = 0.5
REPLAY_EVENTS = int(os.environ.get("GUARDIAN_REDUCER_EVENTS", "100000"))
# El estado del reducer es acotado: la memoria no crece con la historia.
RSS_GROWTH_LIMIT = 16 * 1024 * 1024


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
