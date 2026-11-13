"""L4 (G11, ADR-0012): kill -9 a mitad de una ventana de agregación desbordada.

Un proceso hijo inunda ``identity.failed`` y avisa cada ACK con su estado. Se lo mata con
SIGKILL varias veces, siempre dentro de la ventana de 600 s. Al abrir de nuevo, cada
ventana que quedó abierta deja **un** resumen cuyo ``count`` es exactamente el número de
``AGGREGATED`` confirmados en ese arranque (los avisados, más a lo sumo el que murió entre
el commit y el aviso), y todo ``ACCEPTED`` está en el journal.
"""

from __future__ import annotations

import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import UUID

from guardian_adapters.sqlite_store import SqliteEventStore

CHILD = Path(__file__).resolve().parents[1] / "_support" / "flood_child.py"
KILLS = 3


def _collect(proc: subprocess.Popen[str], acks: list[tuple[int, str]], go: threading.Event) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        if line.startswith("ACK "):
            _, seq, status = line.split()
            acks.append((int(seq), status))
            if len(acks) >= 120:
                go.set()


def test_kill9_mid_window_keeps_the_exact_count(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    per_boot: list[list[tuple[int, str]]] = []
    for _ in range(KILLS):
        proc = subprocess.Popen(
            [sys.executable, str(CHILD), str(db), "locked_out"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        acks: list[tuple[int, str]] = []
        go = threading.Event()
        reader = threading.Thread(target=_collect, args=(proc, acks, go))
        reader.start()
        assert go.wait(60), "el hijo no desbordó la ventana"
        time.sleep(0.02)
        proc.send_signal(signal.SIGKILL)
        proc.wait(30)
        reader.join(30)
        assert proc.returncode == -signal.SIGKILL
        assert proc.stdout is not None
        proc.stdout.close()
        per_boot.append(acks)

    with SqliteEventStore.open(db, boot_id=UUID(int=1, version=4)) as store:
        store.process_inbox()
        journal = list(store.replay())
    summaries = [e for e in journal if "aggregate" in e.payload]
    individual = {e.sequence for e in journal if "aggregate" not in e.payload}
    expected = [sum(1 for _, s in acks if s == "aggregated") for acks in per_boot]
    # Cada arranque cerró la ventana del anterior al abrir: un resumen por arranque. El
    # SIGKILL puede caer entre el commit y el aviso: ese agregado cuenta sin ACK visto
    # (nunca al revés: un ACK visto siempre cuenta).
    counts = [e.payload["aggregate"]["count"] for e in summaries]
    assert len(counts) == KILLS
    for count, seen in zip(counts, expected, strict=True):
        assert seen <= count <= seen + 1
    assert all(count > 0 for count in expected)
    # Los 20 individuales son de la ventana, no del arranque: reiniciar dentro de la misma
    # ventana no regala otros 20 (ADV-0005-52).
    accepted = [[seq for seq, s in acks if s == "accepted"] for acks in per_boot]
    assert [len(a) for a in accepted] == [20] + [0] * (KILLS - 1)
    assert set(accepted[0]) <= individual
    summary_seqs = {e.sequence for e in summaries}
    first_aggregated = {next(seq for seq, s in acks if s == "aggregated") for acks in per_boot}
    assert summary_seqs == first_aggregated
