"""L4: ``kill -9`` del edge vivo en cualquier punto de la proyección (ADR-0017, §6.7).

El hijo (``_support/projection_child.py``) escribe eventos que producen decisiones y sus
derivados, P0 en conflicto (marcas) y ``clock.tick`` (ADV-0011-08); el padre lo mata con
SIGKILL tras una espera aleatoria (semilla fija), también entre el commit de un evento y el
de sus derivados, entre un tic y su ``catch_up`` o en medio de ``catch_up``. Al final:

- cada evento con ACK está en el journal una vez;
- cada paso de la reducción tiene en el journal sus derivados, una sola vez;
- no hay derivados de más (cada uno se explica por un paso);
- una proyección nueva da el mismo estado que reducir el orden único del store.

Iteraciones: ``GUARDIAN_KILL_ITERATIONS`` (100 en CI).
"""

from __future__ import annotations

import os
import random
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import UUID

from _support.projection_child import edge, initial
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_domain.reducer import fold
from guardian_domain.state import state_hash
from guardian_edge.projection import (
    _SKIPPED,
    LiveProjection,
    _ordered,
    derived_events,
    flood_evidence,
    reduction_stream,
)

CHILD = Path(__file__).resolve().parents[1] / "_support" / "projection_child.py"
ITERATIONS = int(os.environ.get("GUARDIAN_KILL_ITERATIONS", "100"))
SEED = 20261118


def _collect(proc: subprocess.Popen[str], acked: set[int], ready: threading.Event) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        if line.startswith("READY"):
            ready.set()
        elif line.startswith("ACK "):
            acked.add(int(line.split()[1]))


def test_kill9_during_projection_leaves_each_derived_once(tmp_path: Path) -> None:
    rng = random.Random(SEED)  # noqa: S311 - azar reproducible para el harness, no cripto
    db = tmp_path / "journal.sqlite3"
    acked: set[int] = set()
    for _ in range(ITERATIONS):
        proc = subprocess.Popen(
            [sys.executable, str(CHILD), str(db)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        ready = threading.Event()
        reader = threading.Thread(target=_collect, args=(proc, acked, ready))
        reader.start()
        assert ready.wait(60), "el hijo no arrancó"
        time.sleep(rng.uniform(0.0, 0.3))
        proc.send_signal(signal.SIGKILL)
        proc.wait(30)
        reader.join(30)
        assert proc.stderr is not None
        err = proc.stderr.read()
        proc.stderr.close()
        assert proc.stdout is not None
        proc.stdout.close()
        assert proc.returncode == -signal.SIGKILL, err[-2000:]
    assert acked, "el hijo nunca confirmó un evento: el test no prueba nada"

    boot = UUID(int=1, version=4)
    with SqliteEventStore.open(db, boot_id=boot) as store:
        store.process_inbox()
        rows = [e.event for e in store.journal_since()]
        inputs = [e for e in rows if e.device_id == "sim-device-01"]
        derived = [e for e in rows if e.device_id == "sim-edge-01" and e.event_type != "clock.tick"]
        ticks = [e for e in rows if e.event_type == "clock.tick"]
        assert ticks, "ningún clock.tick escrito: el test no prueba el tic"
        assert store.p0_conflict_marks(), "ninguna marca de conflicto: el test no las prueba"
        assert acked <= {e.sequence for e in inputs}
        assert derived, "ningún derivado escrito: el test no prueba nada"
        assert len({e.event_id for e in rows}) == len(rows)
        # Cada paso de la reducción del store tiene sus derivados una sola vez; no sobra
        # ninguno. Antes de proyectar de nuevo: lo que dejó el último kill -9 se cuenta.
        owner = edge(boot).vehicle
        final, steps = fold(initial(), reduction_stream(store, owner))
        ordered = [
            (mark, event)
            for _, mark, event in _ordered(store.journal_since(), store.p0_conflict_marks(), owner)
            if event is not _SKIPPED
        ]
        assert not flood_evidence(store, owner)
        assert len(ordered) == len(steps)
        per_step = [
            {d.event_id for d in derived_events(cause, step, edge(boot), 0, mark)}
            for (mark, cause), step in zip(ordered, steps, strict=True)
        ]
        assert any(len(ids) > 1 for ids in per_step), "ningún paso con varios derivados"
        expected = set().union(*per_step)
        written = {e.event_id for e in derived}
        assert written <= expected, "hay derivados que ningún paso explica"
        missing = expected - written
        # A lo sumo falta el último paso (kill -9 entre el evento y sus derivados).
        assert missing <= per_step[-1]
        live = LiveProjection(store, initial=initial(), edge=edge(boot))
        assert state_hash(live.state) == state_hash(final)
        again = {
            e.event.event_id
            for e in store.journal_since()
            if e.event.device_id == "sim-edge-01" and e.event.event_type != "clock.tick"
        }
        assert again == expected
        sequences = sorted(
            e.event.sequence for e in store.journal_since() if e.event.device_id == "sim-edge-01"
        )
        assert sequences == list(range(len(sequences)))
