"""Proceso hijo del harness L4: escribe eventos en el journal y avisa cada ACK.

Uso: ``python crash_child.py <base> <total> <lote> [--suicide-after N]``. Continúa desde
``next_sequence`` (como el edge al arrancar), escribe hasta ``total`` eventos y por cada
``Receipt`` imprime ``ACK <secuencia>`` **después** del commit. Con ``--suicide-after``
se mata con SIGKILL tras ese número de ACK (deja el WAL sin checkpoint).
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _support.events import make_event
from guardian_adapters.sqlite_store import SqliteEventStore


def main() -> None:
    db, total, batch = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    suicide = int(sys.argv[5]) if len(sys.argv) > 5 and sys.argv[4] == "--suicide-after" else None
    boot = UUID(int=(os.getpid() << 64) | 0x4000_8000_0000_0000, version=4)
    store = SqliteEventStore.open(db, boot_id=boot)
    start = store.next_sequence("sim-device-01")
    make_event(start)  # compila el validador antes de avisar que está listo
    print("READY", start, flush=True)
    acked = 0
    seq = start
    while seq < total:
        events = [make_event(s) for s in range(seq, min(seq + batch, total))]
        receipts = store.receive_many(events)
        for event, _receipt in zip(events, receipts, strict=True):
            print(f"ACK {event.sequence}", flush=True)
            acked += 1
        if seq % (batch * 3) == 0:
            store.process_inbox()
        seq += len(events)
        if suicide is not None and acked >= suicide:
            os.kill(os.getpid(), signal.SIGKILL)
    store.process_inbox()
    store.close()
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
