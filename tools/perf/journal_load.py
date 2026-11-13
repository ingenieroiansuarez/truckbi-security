"""Carga P1 (ingesta sostenida) y P2 (ráfaga) contra el journal (QUALITY_GATES §3, Sprint 2).

Pipeline medido: adaptador (``SimulatedSensorSource``) → ``IngestPipeline`` (cola acotada,
un escritor) → inbox → journal en SQLite WAL con ``synchronous=FULL``. La latencia de cada
evento va desde ``offer`` hasta el ACK posterior al commit (``on_persisted``). Todavía no
hay reducer: "evaluación de reglas p95" no aplica hasta el Sprint 3.

P2: la fuente que recibe un rechazo por cola llena conserva el evento y lo vuelve a
ofrecer (nunca se descarta en silencio). La recuperación es el tiempo desde el final de la
ráfaga hasta que la cola se vacía y la latencia vuelve al umbral de P1.

Uso:
  uv run python tools/perf/journal_load.py --profile p1 --seconds 600 \
      --write perf/baselines/journal-load-p1.json
  uv run python tools/perf/journal_load.py --profile p2 --write perf/baselines/journal-load-p2.json
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from guardian_adapters.simulated import SIMULATION_IDENTITY, SimulatedSensorSource
from guardian_adapters.sqlite_store import Receipt, ReceiptStatus, SqliteEventStore
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_edge.ingest import IngestPipeline

PAGE = 4096
RETRY_BACKOFF_S = 0.001  # la fuente reintenta tras un rechazo por cola llena


@dataclass
class _Probe:
    """Latencias por evento y RSS muestreado durante la corrida."""

    latencies: list[float] = field(default_factory=list)
    receipts: list[ReceiptStatus] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def ack(self, started: float) -> Callable[[Receipt], None]:
        def done(receipt: Receipt) -> None:
            with self.lock:
                self.latencies.append(time.perf_counter() - started)
                self.receipts.append(receipt.status)

        return done


def rss_bytes() -> int:
    """Memoria residente actual del proceso (Linux, ``/proc/self/statm``)."""
    fields = Path("/proc/self/statm").read_text(encoding="ascii").split()
    return int(fields[1]) * PAGE


def percentile(values: list[float], q: float) -> float:
    """Percentil por rango más cercano (sin interpolar)."""
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil(q / 100 * len(ordered)) - 1))
    return ordered[rank]


def _source(seed: int) -> SimulatedSensorSource:
    clock: VirtualClock[int] = VirtualClock(datetime(2026, 1, 1, tzinfo=UTC))
    return SimulatedSensorSource(SIMULATION_IDENTITY, clock, DeterministicIdGenerator(seed))


def _event(source: SimulatedSensorSource, i: int) -> Any:
    return source.emit("motion.changed", {"moving": i % 2 == 0, "speed_kph": float(i % 120)})


def _open(workdir: Path, capacity: int = 1000) -> tuple[SqliteEventStore, IngestPipeline]:
    store = SqliteEventStore.open(
        workdir / "journal.sqlite3", boot_id=DeterministicIdGenerator(1).next_uuid()
    )
    pipeline = IngestPipeline(store, capacity=capacity, batch_size=64)
    pipeline.start()
    return store, pipeline


def _summary(probe: _Probe, offered: int, store: SqliteEventStore) -> dict[str, Any]:
    return {
        "offered": offered,
        "persisted_acks": len(probe.latencies),
        "accepted": sum(1 for r in probe.receipts if r is ReceiptStatus.ACCEPTED),
        "journal_count": store.journal_count(),
        "inbox_pending": store.inbox_pending(),
        "p50_s": round(percentile(probe.latencies, 50), 4),
        "p95_s": round(percentile(probe.latencies, 95), 4),
        "p99_s": round(percentile(probe.latencies, 99), 4),
        "max_s": round(max(probe.latencies), 4),
    }


def run_p1(seconds: float, rate: float = 50.0, warmup_fraction: float = 0.2) -> dict[str, Any]:
    """Ingesta sostenida a ``rate`` eventos/s durante ``seconds``."""
    with tempfile.TemporaryDirectory(prefix="guardian-load-") as tmp:
        store, pipeline = _open(Path(tmp))
        source = _source(11)
        probe = _Probe()
        total = int(seconds * rate)
        start = time.perf_counter()
        rss_after_warmup = 0
        rss_samples: list[int] = []
        for i in range(total):
            target = start + i / rate
            delay = target - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            event = _event(source, i)
            if not pipeline.offer(event, probe.ack(time.perf_counter())):
                raise AssertionError("P1 no debería llenar la cola a ritmo nominal")
            if i == int(total * warmup_fraction):
                rss_after_warmup = rss_bytes()
            if i % int(rate) == 0:
                rss_samples.append(rss_bytes())
        pipeline.stop()
        elapsed = time.perf_counter() - start
        result = _summary(probe, total, store)
        store.close()
    final_rss = rss_samples[-1] if rss_samples else rss_bytes()
    result.update(
        {
            "profile": "P1",
            "rate_target": rate,
            "seconds": seconds,
            "elapsed_s": round(elapsed, 2),
            "rejected_full": pipeline.rejected_full,
            "rss_after_warmup": rss_after_warmup,
            "rss_final": final_rss,
            "rss_growth_pct": round(100 * (final_rss - rss_after_warmup) / rss_after_warmup, 2)
            if rss_after_warmup
            else 0.0,
        }
    )
    return result


def run_p2(  # noqa: PLR0913, PLR0917 - perfil de carga con sus parámetros de la §3
    burst: int = 2000,
    burst_seconds: float = 5.0,
    nominal_rate: float = 50.0,
    p1_p95_s: float = 2.0,
    max_recovery_s: float = 60.0,
    capacity: int = 1000,
) -> dict[str, Any]:
    """Ráfaga de ``burst`` eventos en ``burst_seconds`` y luego ritmo nominal."""
    with tempfile.TemporaryDirectory(prefix="guardian-load-") as tmp:
        store, pipeline = _open(Path(tmp), capacity)
        source = _source(12)
        probe = _Probe()
        retries = 0
        start = time.perf_counter()
        for i in range(burst):
            target = start + i * burst_seconds / burst
            delay = target - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            event = _event(source, i)
            while not pipeline.offer(event, probe.ack(time.perf_counter())):
                retries += 1  # la fuente conserva el evento sin ACK y reintenta
                time.sleep(RETRY_BACKOFF_S)  # nosemgrep: arbitrary-sleep (reintento)
        burst_end = time.perf_counter()
        # Ritmo nominal hasta que la cola se vacíe y la latencia vuelva al umbral de P1.
        recovered_at = None
        i = burst
        recent: list[float] = []
        while time.perf_counter() - burst_end < max_recovery_s:
            event = _event(source, i)
            sent = time.perf_counter()
            marker = threading.Event()
            box: list[float] = []

            def done(
                receipt: Receipt,
                sent: float = sent,
                box: list[float] = box,
                marker: threading.Event = marker,
            ) -> None:
                probe.ack(sent)(receipt)
                box.append(time.perf_counter() - sent)
                marker.set()

            while not pipeline.offer(event, done):
                retries += 1
                time.sleep(RETRY_BACKOFF_S)  # nosemgrep: arbitrary-sleep (reintento)
            i += 1
            marker.wait(max_recovery_s)
            recent = (recent + box)[-10:]
            if len(recent) == 10 and percentile(recent, 95) <= p1_p95_s:
                recovered_at = time.perf_counter()
                break
            time.sleep(1 / nominal_rate)
        pipeline.stop()
        result = _summary(probe, i, store)
        store.close()
    result.update(
        {
            "profile": "P2",
            "burst": burst,
            "burst_seconds": burst_seconds,
            "burst_elapsed_s": round(burst_end - start, 2),
            "capacity": capacity,
            "rejected_full": pipeline.rejected_full,
            "source_retries": retries,
            "recovery_s": None if recovered_at is None else round(recovered_at - burst_end, 2),
        }
    )
    return result


def _machine() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "processor": platform.machine(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("p1", "p2"), required=True)
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args(argv)
    result = run_p1(args.seconds) if args.profile == "p1" else run_p2()
    result["machine"] = _machine()
    result["binding"] = False
    result["note"] = "Medido fuera de la máquina de referencia (U-11): orientativo, no vinculante."
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.write:
        args.write.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
