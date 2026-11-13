"""Proceso hijo del L4 de agregación (ADR-0012, T25): inunda ``identity.failed``.

Uso: ``python flood_child.py <base> <motivo>``. Continúa desde ``next_sequence``, recibe
``identity.failed`` del motivo dado uno por uno y por cada ``Receipt`` imprime
``ACK <secuencia> <estado>`` **después** del commit, hasta que lo matan. Usa el reloj del
sistema y la política por defecto (N=20, ventana de 600 s): el kill -9 cae siempre a
mitad de una ventana desbordada.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _support.events import make_event
from guardian_adapters.sqlite_store import SqliteEventStore


def main() -> None:
    db, reason = Path(sys.argv[1]), sys.argv[2]
    boot = UUID(int=(os.getpid() << 64) | 0x4000_8000_0000_0000, version=4)
    store = SqliteEventStore.open(db, boot_id=boot)
    seq = store.next_sequence("sim-device-01")
    payload = {"method": "nfc_pin", "reason": reason, "attempt_count": 1}
    make_event(seq, event_type="identity.failed", payload=payload, source="edge")
    print("READY", seq, flush=True)
    while True:
        event = make_event(seq, event_type="identity.failed", payload=payload, source="edge")
        receipt = store.receive(event)
        print(f"ACK {seq} {receipt.status.value}", flush=True)
        if seq % 50 == 0:
            store.process_inbox()
        seq += 1


if __name__ == "__main__":
    main()
