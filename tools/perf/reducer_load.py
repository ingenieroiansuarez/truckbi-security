"""Carga del reducer (QUALITY_GATES §3 P1 "evaluación de reglas", ROADMAP Sprint 3).

Dos mediciones, solo del dominio (sin journal: P1 ya mide la ruta del journal):

- ``rules``: 50 eventos/s de reloj virtual durante ``--seconds`` con una mezcla de
  movimiento, puertas, señales, energía, tamper y pánico; latencia de cada ``reduce``
  (evaluación de reglas) con p95 y p99.
- ``replay``: ``fold`` de ``--events`` eventos (1 millón en la corrida completa); tiempo
  total, eventos/s y memoria residente antes y después.

Uso:
  uv run python tools/perf/reducer_load.py --profile rules --seconds 60
  uv run python tools/perf/reducer_load.py --profile replay --events 1000000 \
      --write perf/baselines/reducer-replay.json
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from guardian_domain.reducer import InputEvent, reduce
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)

PAGE = 4096
T0 = datetime(2026, 1, 1, tzinfo=UTC)
OPR = "opr-" + "f" * 32
_MIX: list[tuple[str, dict[str, object]]] = [
    ("motion.changed", {"moving": True, "speed_kph": 60}),
    ("connectivity.gnss_lost", {"link": "gnss", "signal_dbm": None}),
    ("door.opened", {"door": "cargo", "sensor_id": "door-1"}),
    ("connectivity.restored", {"link": "gnss", "signal_dbm": -110}),
    ("door.closed", {"door": "cargo", "sensor_id": "door-1"}),
    ("motion.changed", {"moving": False, "speed_kph": 0}),
    ("tamper.detected", {"sensor_id": "enc-1", "kind": "enclosure_open"}),
    ("power.main_lost", {"main_voltage_mv": 0, "backup_soc_pct": 90}),
    ("power.main_restored", {"main_voltage_mv": 12000, "backup_soc_pct": 90}),
    ("panic.pressed", {"input_id": "panic-1", "mode": "silent"}),
]


def rss_bytes() -> int:
    with Path("/proc/self/statm").open(encoding="ascii") as statm:
        return int(statm.read().split()[1]) * PAGE


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=False, maintenance_window=False, driver_authenticated=True),
        at=T0,
    )


def _events(count: int, rate: float, state_of: list[GuardianState]) -> Iterator[InputEvent]:
    """Mezcla cíclica; cada 50 eventos el operador cierra lo abierto (dos ``close``), así
    el estado recorre todas las ramas sin crecer."""
    for n in range(count):
        at = T0 + timedelta(seconds=n / rate)
        if n % 50 in (48, 49) and state_of[0].incidents:
            target = state_of[0].incidents[0].incident_id
            payload: dict[str, object] = {
                "incident_id": str(target),
                "action": "close",
                "actor_kind": "operator",
                "actor_ref": OPR,
                "session_id": "00000000-0000-4000-8000-0000000000f2",
                "channel": "remote_signed",
            }
            yield InputEvent(UUID(int=n + 1), "incident.action", n, at, "edge", payload)
            continue
        event_type, body = _MIX[n % len(_MIX)]
        yield InputEvent(UUID(int=n + 1), event_type, n, at, "simulation", body)


def run_rules(seconds: float, rate: float = 50.0) -> dict[str, Any]:
    holder = [_initial()]
    latencies: list[float] = []
    for event in _events(int(seconds * rate), rate, holder):
        started = time.perf_counter()
        holder[0] = reduce(holder[0], event).state
        latencies.append(time.perf_counter() - started)
    return {
        "profile": "rules",
        "events": len(latencies),
        "rate_virtual": rate,
        "p95_s": percentile(latencies, 0.95),
        "p99_s": percentile(latencies, 0.99),
        "max_s": max(latencies),
    }


def run_replay(events: int) -> dict[str, Any]:
    holder = [_initial()]
    rss_before = rss_bytes()
    started = time.perf_counter()
    for event in _events(events, 50.0, holder):
        holder[0] = reduce(holder[0], event).state
    elapsed = time.perf_counter() - started
    return {
        "profile": "replay",
        "events": events,
        "elapsed_s": elapsed,
        "events_per_s": events / elapsed,
        "rss_before_bytes": rss_before,
        "rss_after_bytes": rss_bytes(),
        "incidents_in_state": len(holder[0].incidents),
        "evidence_in_state": len(holder[0].evidence),
    }


def _machine() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "processor": platform.machine(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("rules", "replay"), required=True)
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--events", type=int, default=100_000)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args(argv)
    result = run_rules(args.seconds) if args.profile == "rules" else run_replay(args.events)
    result["binding"] = False  # sin máquina de referencia (U-11)
    result["machine"] = _machine()
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.write:
        args.write.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
