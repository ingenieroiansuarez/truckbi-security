"""Carga de la proyección viva del edge (QUALITY_GATES §3 P1, ADR-0017; ADV-0011-55/-58).

Mide el camino nuevo del PR B, store SQLite real + ``LiveProjection``:

- ``live``: 50 eventos/s de reloj virtual durante ``--seconds``, en lotes de 1 s
  (``receive_many`` + ``process_inbox`` + ``catch_up``), con tics en los plazos. Latencia de
  cada lote (evento persistido y reducido) con p95 y p99, y memoria residente después del
  calentamiento y al final.
- ``restart``: construir ``LiveProjection`` sobre un journal de ``--events`` eventos ya
  proyectados (reinicio del edge: reduce todo y no escribe nada).
- ``conflicts``: ``catch_up`` sin nada nuevo y ``health`` con ``--events`` P0 en conflicto
  registrados (ADV-0011-55).

Uso:
  uv run python tools/perf/projection_load.py --profile live --seconds 60
  uv run python tools/perf/projection_load.py --profile restart --events 20000
  uv run python tools/perf/projection_load.py --profile conflicts --events 5000
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import GuardianEvent, validate_event
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge.projection import EdgeIdentity, LiveProjection, format_utc

PAGE = 4096
T0 = datetime(2026, 1, 1, tzinfo=UTC)
BOOT = UUID("00000000-0000-4000-8000-0000000000e1")
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", "sim-edge-01", BOOT)
OPR = "opr-" + "e" * 32
RATE = 50
_MIX: list[tuple[str, dict[str, object]]] = [
    ("motion.changed", {"moving": True, "speed_kph": 60}),
    ("door.opened", {"door": "cargo", "sensor_id": "door-1"}),
    ("connectivity.gnss_lost", {"link": "gnss", "signal_dbm": None}),
    ("door.closed", {"door": "cargo", "sensor_id": "door-1"}),
    ("connectivity.restored", {"link": "gnss", "signal_dbm": -100}),
    ("motion.changed", {"moving": False, "speed_kph": 0}),
    ("tamper.detected", {"sensor_id": "enc-1", "kind": "enclosure_open"}),
    ("ignition.changed", {"ignition_on": True}),
    ("power.main_lost", {"main_voltage_mv": 0, "backup_soc_pct": 90}),
    ("power.main_restored", {"main_voltage_mv": 12000, "backup_soc_pct": 90}),
]


class _Clock:
    """Reloj del store en la hora de la simulación (las ventanas de inundación la siguen)."""

    def __init__(self) -> None:
        self.at = T0

    def now(self) -> datetime:
        return self.at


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


def _event(n: int, event_type: str, payload: dict[str, object], **extra: Any) -> GuardianEvent:
    envelope: dict[str, Any] = {
        "schema_version": "1.0",
        "event_id": str(UUID(int=n + 1, version=4)),
        "tenant_id": "sim-tenant",
        "device_id": "sim-device-01",
        "vehicle_id": "sim-vehicle-01",
        "boot_id": str(BOOT),
        "sequence": n,
        "occurred_at": format_utc(T0 + timedelta(seconds=n / RATE)),
        "clock_uncertainty_ms": 0,
        "event_type": event_type,
        "source": "simulation",
        "payload": payload,
    }
    envelope.update(extra)
    return validate_event(envelope)


def _events(count: int) -> Iterator[GuardianEvent]:
    for n in range(count):
        event_type, body = _MIX[n % len(_MIX)]
        yield _event(n, event_type, body)


def _batches(count: int) -> Iterator[list[GuardianEvent]]:
    batch: list[GuardianEvent] = []
    for event in _events(count):
        batch.append(event)
        if len(batch) == RATE:
            yield batch
            batch = []
    if batch:
        yield batch


def _feed(store: SqliteEventStore, live: LiveProjection, clock: _Clock, count: int) -> list[float]:
    latencies: list[float] = []
    for batch in _batches(count):
        clock.at = datetime.fromisoformat(batch[-1].occurred_at.replace("Z", "+00:00"))
        started = time.perf_counter()
        store.receive_many(batch)
        store.process_inbox()
        live.catch_up()
        due = live.next_deadline()
        while due is not None and due <= clock.at and live.tick(due):
            due = live.next_deadline()
        latencies.append(time.perf_counter() - started)
    return latencies


def run_live(seconds: float) -> dict[str, Any]:
    events = int(seconds * RATE)
    warm = min(events // 5, 30 * RATE)
    with tempfile.TemporaryDirectory() as tmp:
        clock = _Clock()
        with SqliteEventStore.open(Path(tmp) / "j.db", boot_id=BOOT, clock=clock) as store:
            live = LiveProjection(store, initial=_initial(), edge=EDGE)
            _feed(store, live, clock, warm)
            rss_warm = rss_bytes()
            latencies = _feed(store, live, clock, events)
            rss_after = rss_bytes()
            return {
                "profile": "live",
                "events": events,
                "batches": len(latencies),
                "p95_s": percentile(latencies, 0.95),
                "p99_s": percentile(latencies, 0.99),
                "max_s": max(latencies),
                "rss_warm_bytes": rss_warm,
                "rss_after_bytes": rss_after,
                "journal_rows": store.journal_count(),
                "steps_kept": len(live.steps),
                "health": str(live.health),
            }


def run_restart(events: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        clock = _Clock()
        path = Path(tmp) / "j.db"
        with SqliteEventStore.open(path, boot_id=BOOT, clock=clock) as store:
            live = LiveProjection(store, initial=_initial(), edge=EDGE)
            _feed(store, live, clock, events)
            before = store.journal_count()
            expected = live.committed_state
        reboot = UUID("00000000-0000-4000-8000-0000000000e2")
        with SqliteEventStore.open(path, boot_id=reboot) as store:
            started = time.perf_counter()
            again = LiveProjection(store, initial=_initial(), edge=EDGE)
            elapsed = time.perf_counter() - started
            return {
                "profile": "restart",
                "events": events,
                "journal_rows": before,
                "rewritten": store.journal_count() - before,
                "same_state": again.committed_state == expected,
                "elapsed_s": elapsed,
                "rows_per_s": before / elapsed,
            }


def run_conflicts(count: int) -> dict[str, Any]:
    with (
        tempfile.TemporaryDirectory() as tmp,
        SqliteEventStore.open(Path(tmp) / "j.db", boot_id=BOOT) as store,
    ):
        store.receive(_event(0, "panic.pressed", {"input_id": "panic-1", "mode": "silent"}))
        store.process_inbox()
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        flood = [
            _event(
                0,
                "panic.pressed",
                {"input_id": f"p{i}", "mode": "silent"},
                device_id=f"d{i % 30}",
                sequence=1000 + i,
            )
            for i in range(count)
        ]
        for start in range(0, count, 250):
            store.receive_many(flood[start : start + 250])
            store.process_inbox()
        live.catch_up()
        started = time.perf_counter()
        live.catch_up()
        _ = live.health
        elapsed = time.perf_counter() - started
        return {
            "profile": "conflicts",
            "anomalies": len(store.anomalies()),
            "idle_catch_up_and_health_s": elapsed,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("live", "restart", "conflicts"), required=True)
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--events", type=int, default=20_000)
    args = parser.parse_args(argv)
    if args.profile == "live":
        result = run_live(args.seconds)
    elif args.profile == "restart":
        result = run_restart(args.events)
    else:
        result = run_conflicts(args.events)
    json.dump(result, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
