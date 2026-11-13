"""L4 (G11): kill -9 en puntos aleatorios mientras se escribe el journal.

Cada iteración arranca un proceso hijo que continúa desde ``next_sequence``, lo mata con
SIGKILL tras una espera aleatoria (semilla fija) y vuelve a empezar. Al final, todo evento
con ACK está en el journal exactamente una vez, sin huecos ni duplicados, y la base pasa
``integrity_check``. Iteraciones: ``GUARDIAN_KILL_ITERATIONS`` (100 en CI; 1 000 en el
cierre de fase, ROADMAP Sprint 2).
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

from _support.events import make_event
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import serialize_event

CHILD = Path(__file__).resolve().parents[1] / "_support" / "crash_child.py"
ITERATIONS = int(os.environ.get("GUARDIAN_KILL_ITERATIONS", "100"))
TOTAL = 1_000_000  # nunca se alcanza: el hijo siempre muere antes
SEED = 20261113


def _spawn(db: Path, batch: int) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(CHILD), str(db), str(TOTAL), str(batch)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _collect(proc: subprocess.Popen[str], acked: set[int], ready: threading.Event) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        if line.startswith("READY"):
            ready.set()
        elif line.startswith("ACK "):
            acked.add(int(line.split()[1]))


def test_kill9_never_loses_or_duplicates_acked_events(tmp_path: Path) -> None:
    rng = random.Random(SEED)  # noqa: S311 - azar reproducible para el harness, no cripto
    db = tmp_path / "journal.sqlite3"
    acked: set[int] = set()
    kills = 0
    for _ in range(ITERATIONS):
        proc = _spawn(db, batch=rng.choice((1, 1, 4, 16)))
        ready = threading.Event()
        reader = threading.Thread(target=_collect, args=(proc, acked, ready))
        reader.start()
        assert ready.wait(30), "el hijo no arrancó"
        time.sleep(rng.uniform(0.0, 0.08))
        proc.send_signal(signal.SIGKILL)
        proc.wait(30)
        reader.join(30)
        assert proc.stderr is not None
        proc.stderr.close()
        assert proc.stdout is not None
        proc.stdout.close()
        assert proc.returncode == -signal.SIGKILL
        kills += 1
    assert kills == ITERATIONS
    assert acked, "el hijo nunca llegó a confirmar un evento: el test no prueba nada"

    with SqliteEventStore.open(db, boot_id=UUID(int=1, version=4)) as store:
        store.process_inbox()
        journal = list(store.replay())
        boots = store.boots()
    sequences = [e.sequence for e in journal]
    assert len(boots) == ITERATIONS + 1
    assert len(sequences) == len(set(sequences)), "duplicados en el journal"
    assert acked <= set(sequences), f"perdidos: {sorted(acked - set(sequences))[:10]}"
    # Sin huecos: cada arranque sigue desde la secuencia persistida.
    assert sequences == list(range(len(sequences)))
    # Y cada evento es exactamente el que se escribió (sin bytes a medias).
    for event in journal:
        assert serialize_event(event) == serialize_event(make_event(event.sequence))
