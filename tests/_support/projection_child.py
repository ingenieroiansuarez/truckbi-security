"""Proceso hijo del L4 de la proyección viva (ADR-0017 decisión 3).

Uso: ``python projection_child.py <base>``. Arranca como el edge: abre el store, construye
``LiveProjection`` (que reduce todo y escribe los derivados que falten) y sigue desde
``next_sequence`` con eventos que producen decisiones en cada paso (corte y vuelta de la
alimentación principal, estacionado y sin conductor). Por cada evento hace commit y
``catch_up``; imprime ``ACK <secuencia>`` después del commit del evento. El padre lo mata
con SIGKILL en cualquier punto, también entre el commit de un evento y el de sus derivados.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _support.events import make_event
from _support.payloads import PAYLOADS
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import GuardianEvent
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge.projection import EdgeIdentity, LiveProjection, format_utc

T0 = datetime(2026, 1, 1, tzinfo=UTC)
KINDS = ("power.main_lost", "power.main_restored")


def initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def event(sequence: int) -> GuardianEvent:
    kind = KINDS[sequence % 2]
    base = make_event(sequence, event_type=kind, payload=dict(PAYLOADS[kind]))
    return base.model_copy(update={"occurred_at": format_utc(T0 + timedelta(seconds=sequence))})


def edge(boot: UUID) -> EdgeIdentity:
    return EdgeIdentity("sim-tenant", "sim-vehicle-01", "sim-edge-01", boot)


def main() -> None:
    db = Path(sys.argv[1])
    boot = UUID(int=(os.getpid() << 64) | 0x4000_8000_0000_0000, version=4)
    store = SqliteEventStore.open(db, boot_id=boot)
    live = LiveProjection(store, initial=initial(), edge=edge(boot))
    sequence = store.next_sequence("sim-device-01")
    event(sequence)  # compila el validador antes de avisar que está listo
    print("READY", sequence, flush=True)
    while True:
        store.receive(event(sequence))
        print(f"ACK {sequence}", flush=True)
        store.process_inbox()
        live.catch_up()
        sequence += 1


if __name__ == "__main__":
    main()
