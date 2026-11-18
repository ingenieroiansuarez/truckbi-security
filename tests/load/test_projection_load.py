"""L7 (humo, G19): la proyección viva del edge (QUALITY_GATES §3 P1, ADR-0017).

P1 por el camino nuevo del PR B (store real + ``LiveProjection``): a 50 eventos/s, cada
lote persistido y reducido (con sus derivados y tics) en p95 ≤ 2 s, por 2 en runner
alojado (QUALITY_GATES §0); RAM estable tras el calentamiento. Además, el reinicio no
reescribe nada y llega al mismo estado, y miles de P0 en conflicto no hacen lento cada
``catch_up`` (ADV-0011-55). Sin máquina de referencia (U-11) las cifras son orientativas.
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
PERSISTED_P95_S = 2.0
RULES_P95_S = 0.5
# Crecimiento de RSS tras el calentamiento: "< 5 %" de P1, con un piso de 4 MiB porque
# el proceso de pytest arranca chico y el asignador reserva por arenas.
RSS_GROWTH_FRACTION = 0.05
RSS_FLOOR_BYTES = 4 * 1024 * 1024
LIVE_SECONDS = float(os.environ.get("GUARDIAN_PROJECTION_SECONDS", "60"))
RESTART_EVENTS = int(os.environ.get("GUARDIAN_PROJECTION_RESTART_EVENTS", "5000"))


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "projection_load", ROOT / "tools" / "perf" / "projection_load.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_live_projection_at_50_events_per_second() -> None:
    result = _tool().run_live(LIVE_SECONDS)
    print(json.dumps(result))
    assert result["events"] == int(LIVE_SECONDS * 50)
    # Un lote de 1 s: persistir, reducir y escribir derivados y tics.
    assert result["p95_s"] <= PERSISTED_P95_S * HOSTED_FACTOR
    # Por evento, la evaluación de reglas queda muy por debajo de los 500 ms.
    assert result["p95_s"] / 50 <= RULES_P95_S * HOSTED_FACTOR
    growth = result["rss_after_bytes"] - result["rss_warm_bytes"]
    assert growth < max(RSS_GROWTH_FRACTION * result["rss_warm_bytes"], RSS_FLOOR_BYTES)
    assert result["steps_kept"] <= 256
    assert result["health"] == "HEALTHY"


def test_restart_rewrites_nothing_and_reaches_the_same_state() -> None:
    result = _tool().run_restart(RESTART_EVENTS)
    print(json.dumps(result))
    assert result["rewritten"] == 0
    assert result["same_state"] is True


def test_conflict_flood_does_not_slow_an_idle_catch_up() -> None:
    result = _tool().run_conflicts(5000)
    print(json.dumps(result))
    assert result["anomalies"] >= 5000
    assert result["idle_catch_up_and_health_s"] <= RULES_P95_S * HOSTED_FACTOR
