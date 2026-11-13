"""L7 (humo, G19): P1 y P2 contra el journal (QUALITY_GATES §3, Sprint 2).

En runner alojado los umbrales de tiempo de la §3 van por 2 (QUALITY_GATES §0, decisión 7
del PR #1). Las pérdidas no tienen holgura: 0 es 0. La corrida vinculante es en la máquina
de referencia (U-11, abierta): estas cifras son orientativas.

``GUARDIAN_P1_SECONDS``: duración de P1 (60 s de humo en cada PR; 600 s en la corrida
completa del cierre de sprint, por ``workflow_dispatch``).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOSTED_FACTOR = 2
P1_P95_S = 2.0
P1_P99_S = 3.0
P1_RSS_GROWTH_PCT = 5.0
P2_RECOVERY_S = 30.0
P1_SECONDS = float(os.environ.get("GUARDIAN_P1_SECONDS", "60"))


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "journal_load", ROOT / "tools" / "perf" / "journal_load.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # ``dataclasses`` busca el módulo por nombre
    spec.loader.exec_module(module)
    return module


def test_p1_sustained_ingest() -> None:
    result = _tool().run_p1(P1_SECONDS)
    print(json.dumps(result))
    assert result["offered"] == int(P1_SECONDS * 50)
    assert result["rejected_full"] == 0
    assert result["persisted_acks"] == result["offered"], "eventos sin ACK"
    assert result["accepted"] == result["offered"]
    assert result["journal_count"] == result["offered"], "pérdidas en el journal"
    assert result["inbox_pending"] == 0
    assert result["p95_s"] <= HOSTED_FACTOR * P1_P95_S, result
    assert result["p99_s"] <= HOSTED_FACTOR * P1_P99_S, result
    assert result["rss_growth_pct"] < P1_RSS_GROWTH_PCT, result


@pytest.mark.parametrize(
    ("capacity", "burst_seconds"),
    [
        (1000, 5.0),  # P2 tal como lo define QUALITY_GATES §3
        # Cola de 8 y los 2 000 eventos sin pausa: la cola se llena a propósito en
        # cualquier máquina (a 400 ev/s un runner rápido nunca la llenaba). Los rechazos
        # son explícitos y la fuente reintenta, sin perder nada.
        (8, 0.0),
    ],
)
def test_p2_burst(capacity: int, burst_seconds: float) -> None:
    result = _tool().run_p2(
        burst_seconds=burst_seconds,
        p1_p95_s=HOSTED_FACTOR * P1_P95_S,
        max_recovery_s=HOSTED_FACTOR * P2_RECOVERY_S,
        capacity=capacity,
    )
    print(json.dumps(result))
    assert result["journal_count"] == result["offered"], "pérdidas en la ráfaga"
    assert result["persisted_acks"] == result["offered"]
    assert result["accepted"] == result["offered"]
    # Cada rechazo por cola llena fue explícito y la fuente reintentó: nada en silencio.
    assert result["rejected_full"] == result["source_retries"]
    assert result["recovery_s"] is not None, "no volvió a la latencia nominal"
    assert result["recovery_s"] <= HOSTED_FACTOR * P2_RECOVERY_S, result
    if capacity == 8:
        assert result["rejected_full"] > 0, "la cola chica nunca se llenó: no prueba nada"


def test_percentile_is_nearest_rank() -> None:
    tool = _tool()
    values = [float(v) for v in range(1, 101)]
    assert tool.percentile(values, 95) == 95.0
    assert tool.percentile(values, 50) == 50.0
    assert tool.percentile([3.0], 99) == 3.0


def test_rss_is_positive() -> None:
    assert _tool().rss_bytes() > 0


@pytest.mark.parametrize("profile", ["p1", "p2"])
def test_cli_writes_a_non_binding_result(profile: str, tmp_path: Path) -> None:
    tool = _tool()
    out = tmp_path / "r.json"
    args = ["--profile", profile, "--write", str(out)]
    if profile == "p1":
        args += ["--seconds", "2"]
    assert tool.main(args) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["binding"] is False
    assert data["profile"] == profile.upper()


def test_full_queue_rejects_explicitly_and_loses_nothing(tmp_path: Path) -> None:
    """ADV-0003-09: la condición "cola acotada sin desborde silencioso" de P2 no depende de
    la velocidad de la máquina. El escritor se frena dentro del primer commit, la cola se
    llena exacta y cada oferta de más se rechaza; al soltarlo, todo lo aceptado persiste."""
    import threading

    from _support.events import BOOT, make_event
    from guardian_adapters.sqlite_store import SqliteEventStore
    from guardian_edge.ingest import IngestPipeline

    entered, release = threading.Event(), threading.Event()

    def hold(point: str) -> None:
        if point == "before_commit" and not entered.is_set():
            entered.set()
            assert release.wait(10)

    capacity = 8
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT, fault_hook=hold) as store:
        pipeline = IngestPipeline(store, capacity=capacity, batch_size=1)
        pipeline.start()
        acks: list[object] = []
        try:
            assert pipeline.offer(make_event(0), acks.append)
            assert entered.wait(10)  # el escritor tomó el 0 y quedó frenado en el commit
            accepted = [pipeline.offer(make_event(s), acks.append) for s in range(1, 21)]
        finally:
            release.set()
            pipeline.stop()
        assert accepted == [True] * capacity + [False] * (20 - capacity)
        assert pipeline.rejected_full == 20 - capacity
        assert pipeline.rejected_stopped == 0
        assert len(acks) == pipeline.persisted == 1 + capacity
        assert store.journal_count() == 1 + capacity
