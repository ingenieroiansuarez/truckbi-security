"""Carga del reducer (QUALITY_GATES §3 P1 "evaluación de reglas", ROADMAP Sprint 3).

Dos mediciones, solo del dominio (sin journal: P1 ya mide la ruta del journal):

- ``rules``: 50 eventos/s de reloj virtual durante ``--seconds`` con una mezcla de
  movimiento, puertas, señales, energía, tamper y pánico; latencia de cada ``reduce``
  (evaluación de reglas) con p95 y p99.
- ``replay``: ``fold`` de ``--events`` eventos (1 millón en la corrida completa); tiempo
  total, eventos/s y memoria residente antes y después.
- ``distinct``: como ``replay``, pero cada puerta, tamper y ventana de mantenimiento
  trae un identificador nuevo (ADV-0010-52/60): el estado no debe crecer con ellos.
- ``rules-reps``: p95 de ``rules`` en 5 repeticiones, para la regla §0 contra
  ``perf/baselines/reducer-rules-p95.json``.
- ``throughput``: eventos/s de 5 repeticiones del replay, con mediana e IC 95 %, para la
  regla de regresión de QUALITY_GATES §0 contra ``perf/baselines/reducer-throughput.json``.

Uso:
  uv run python tools/perf/reducer_load.py --profile rules --seconds 60
  uv run python tools/perf/reducer_load.py --profile replay --events 1000000 \
      --write perf/baselines/reducer-replay.json
  uv run python tools/perf/reducer_load.py --profile throughput \
      --write perf/baselines/reducer-throughput.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import statistics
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


def _distinct_events(count: int, rate: float) -> Iterator[InputEvent]:
    """Mezcla adversaria en marcha: tamper con identificadores siempre nuevos, 20 puertas
    que quedan abiertas hasta quedar STUCK (R-040) y 40 ventanas de mantenimiento que se
    reabren en ciclo, más que el tope del estado (ADV-0010-60, V0010-07)."""
    for n in range(count):
        at = T0 + timedelta(seconds=n / rate)
        kind = n % 3
        if kind == 0:
            body: dict[str, object] = {"door": "cargo", "sensor_id": f"door-{n % 20}"}
            yield InputEvent(UUID(int=n + 1), "door.opened", n, at, "simulation", body)
        elif kind == 1:
            body = {"sensor_id": f"enc-{n}", "kind": "enclosure_open"}
            yield InputEvent(UUID(int=n + 1), "tamper.detected", n, at, "simulation", body)
        else:
            body = {
                "window_id": str(UUID(int=10**9 + n % 40)),
                "authorized_by": OPR,
                "expires_at": "2027-01-01T00:00:00Z",
                "reason": "repair",
            }
            yield InputEvent(UUID(int=n + 1), "maintenance.window_opened", n, at, "edge", body)


def run_distinct(events: int) -> dict[str, Any]:
    state = _initial()
    rss_before = rss_bytes()
    started = time.perf_counter()
    for event in _distinct_events(events, 50.0):
        state = reduce(state, event).state
    elapsed = time.perf_counter() - started
    return {
        "profile": "distinct",
        "events": events,
        "elapsed_s": elapsed,
        "events_per_s": events / elapsed,
        "rss_before_bytes": rss_before,
        "rss_after_bytes": rss_bytes(),
        "doors_in_state": len(state.doors_open),
        "windows_in_state": len(state.maintenance),
        "sensors_in_state": len(state.sensors),
        "evidence_in_state": len(state.evidence),
        "incidents_in_state": len(state.incidents),
    }


def bootstrap_ci(values: list[float], rounds: int = 2000) -> tuple[float, float]:
    """IC 95 % de la mediana por bootstrap con semilla fija."""
    rng = random.Random(1)  # noqa: S311  # nosec B311  (estadística, no criptografía)
    medians = sorted(statistics.median(rng.choices(values, k=len(values))) for _ in range(rounds))
    return medians[int(0.025 * rounds)], medians[int(0.975 * rounds) - 1]


def regressed(rates: list[float], baseline: dict[str, Any]) -> bool:
    """QUALITY_GATES §0 para throughput: la mediana empeora más de 10 % **y** el IC 95 %
    no se superpone con el de la línea base (peor es menor)."""
    _, high = bootstrap_ci(rates)
    base_low = float(baseline["ci95"][0])
    return statistics.median(rates) < 0.9 * float(baseline["median"]) and high < base_low


def regressed_latency(samples: list[float], baseline: dict[str, Any]) -> bool:
    """QUALITY_GATES §0 para latencia: la mediana empeora más de 10 % **y** el IC 95 % no
    se superpone con el de la línea base (peor es mayor)."""
    low, _ = bootstrap_ci(samples)
    base_high = float(baseline["ci95"][1])
    return statistics.median(samples) > 1.1 * float(baseline["median"]) and low > base_high


def measure_rules_p95(seconds: float = 60.0, reps: int = 5) -> list[float]:
    """p95 de la evaluación de reglas en ``reps`` corridas de ``seconds`` a 50 ev/s."""
    return [float(run_rules(seconds)["p95_s"]) for _ in range(reps)]


def run_rules_reps(seconds: float = 60.0, reps: int = 5) -> dict[str, Any]:
    samples = measure_rules_p95(seconds, reps)
    low, high = bootstrap_ci(samples)
    return {
        "profile": "rules-reps",
        "metric": "reducer_rules_p95_seconds",
        "seconds_per_rep": seconds,
        "reps": reps,
        "median": statistics.median(samples),
        "ci95": [low, high],
        "samples": samples,
    }


def measure_throughput(events: int = 20_000, reps: int = 5) -> list[float]:
    """Eventos/s del replay con la mezcla de reglas, ``reps`` veces."""
    rates = []
    for _ in range(reps):
        result = run_replay(events)
        rates.append(float(result["events_per_s"]))
    return rates


def run_throughput(events: int = 20_000, reps: int = 5) -> dict[str, Any]:
    rates = measure_throughput(events, reps)
    low, high = bootstrap_ci(rates)
    return {
        "profile": "throughput",
        "metric": "reducer_replay_events_per_second",
        "events_per_rep": events,
        "reps": reps,
        "median": round(statistics.median(rates), 1),
        "ci95": [round(low, 1), round(high, 1)],
        "samples": [round(r, 1) for r in rates],
    }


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
        # Carga de la máquina al medir: una base medida con carga queda inflada (V2-0010-04).
        "loadavg_1m": f"{os.getloadavg()[0]:.2f}",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        choices=("rules", "rules-reps", "replay", "distinct", "throughput"),
        required=True,
    )
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--events", type=int, default=100_000)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args(argv)
    profiles = {
        "rules": lambda: run_rules(args.seconds),
        "rules-reps": lambda: run_rules_reps(args.seconds),
        "replay": lambda: run_replay(args.events),
        "distinct": lambda: run_distinct(args.events),
        "throughput": run_throughput,
    }
    result = profiles[args.profile]()
    result["binding"] = False  # sin máquina de referencia (U-11)
    result["machine"] = _machine()
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.write:
        args.write.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
