"""Proceso hijo del L4 de la proyección viva (ADR-0017 decisión 3).

Uso: ``python projection_child.py <base>``. Arranca como el edge: abre el store, construye
``LiveProjection`` (que reduce todo y escribe los derivados que falten) y sigue desde
``next_sequence`` con rondas que producen decisiones (``KINDS``): pasos con varios
derivados, P0 en conflicto y ``clock.tick``. Por cada evento hace commit y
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
# Una ronda: tamper (SUSPICIOUS) y el mismo tamper en conflicto (marca, R-042); tic en el
# plazo (R-006); puerta con el vehículo desatendido (ALERT e incidente: un paso con varios
# derivados); cierre del operador (RECOVERY); tic en el plazo de R-009 (NORMAL); puerta
# cerrada. ADV-0011-08: tics, marcas ``sequence_reused`` y pasos con varios derivados.
KINDS = ("tamper.detected", "door.opened", "incident.action", "door.closed")
ROUND_S = 4000
OFFSETS = (0, 700, 710, 2600)
OPERATOR = {
    "action": "close",
    "actor_kind": "operator",
    "actor_ref": "opr-" + "3" * 32,
    "session_id": "00000000-0000-4000-8000-0000000000c1",
    "channel": "remote_signed",
}


def initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _at(sequence: int) -> datetime:
    rnd, step = divmod(sequence, len(KINDS))
    return T0 + timedelta(seconds=rnd * ROUND_S + OFFSETS[step])


def event(sequence: int, incident: UUID | None = None) -> GuardianEvent:
    kind = KINDS[sequence % len(KINDS)]
    payload = dict(PAYLOADS[kind])
    if kind == "incident.action":
        payload = {"incident_id": str(incident or UUID(int=0, version=4)), **OPERATOR}
    if kind.startswith("door."):
        payload = {"door": "cargo", "sensor_id": "door-cargo-1"}
    source = "edge" if kind == "incident.action" else "simulation"
    base = make_event(sequence, event_type=kind, payload=payload, source=source)
    return base.model_copy(update={"occurred_at": format_utc(_at(sequence))})


def conflict(sequence: int) -> GuardianEvent:
    """El tamper de ``sequence`` repetido con otro ``event_id``: ``sequence_reused``."""
    base = make_event(
        sequence,
        eid=1_000_000 + sequence,
        event_type="tamper.detected",
        payload={"sensor_id": "enclosure-2", "kind": "enclosure_open"},
    )
    return base.model_copy(update={"occurred_at": format_utc(_at(sequence))})


def edge(boot: UUID) -> EdgeIdentity:
    return EdgeIdentity("sim-tenant", "sim-vehicle-01", "sim-edge-01", boot)


class _EventClock:
    """Reloj del store en la hora de los eventos: las ventanas de inundación siguen la
    simulación y no la hora real (sin esto, los tamper de varias rondas caerían en una
    sola ventana y quedarían agregados, sin fila)."""

    def __init__(self) -> None:
        self.at = T0

    def now(self) -> datetime:
        return self.at


def _open_incident(live: LiveProjection) -> UUID | None:
    return next((i.incident_id for i in live.committed_state.incidents if i.awaiting_close), None)


def main() -> None:
    db = Path(sys.argv[1])
    boot = UUID(int=(os.getpid() << 64) | 0x4000_8000_0000_0000, version=4)
    clock = _EventClock()
    store = SqliteEventStore.open(db, boot_id=boot, clock=clock)
    sequence = store.next_sequence("sim-device-01")
    clock.at = _at(sequence)
    live = LiveProjection(store, initial=initial(), edge=edge(boot))
    event(sequence)  # compila el validador antes de avisar que está listo
    print("READY", sequence, flush=True)
    while True:
        kind = KINDS[sequence % len(KINDS)]
        clock.at = _at(sequence)
        store.receive(event(sequence, _open_incident(live)))
        print(f"ACK {sequence}", flush=True)
        store.process_inbox()
        live.catch_up()
        if kind == "tamper.detected":
            store.receive(conflict(sequence))
            store.process_inbox()
            live.catch_up()
        if kind in ("tamper.detected", "incident.action"):
            due = live.next_deadline()
            if due is not None:
                live.tick(due)  # kill -9 entre el commit del tic y su catch_up, también
        sequence += 1


if __name__ == "__main__":
    main()
