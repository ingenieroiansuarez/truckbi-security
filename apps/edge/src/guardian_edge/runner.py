"""Runner mínimo de escenarios (Sprint 1).

Carga un escenario validado, agenda sus eventos en un ``VirtualClock`` y los entrega
por la ``SimulatedSensorSource`` (acciones, configuración, mantenimiento e identidad,
por ``SimulatedPortInputs``, que comparte su sobre). La fuente completa el sobre (IDs
por semilla, secuencia, ``boot_id``, ``occurred_at``). Repite el recorrido ``replays``
veces con estado nuevo y compara el hash de la secuencia entregada (G10, Sprints 1 y 2).

Todavía no hay reducer: las expectativas (``expect``), el estado inicial (``initial``),
el contexto (``context``) y las fallas inyectadas (``fault``) se informan como pendientes
y **nunca** se dan por cumplidas.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from guardian_adapters.simulated import (
    PORT_EVENT_TYPES,
    SIMULATION_IDENTITY,
    SimulatedPortInputs,
    SimulatedSensorSource,
)
from guardian_contracts import ContractViolation, GuardianEvent, Scenario, serialize_event
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator

__all__ = [
    "EPOCH",
    "PENDING_CONTEXT",
    "PENDING_EXPECT",
    "PENDING_INITIAL",
    "RunReport",
    "run_scenario",
    "sequence_hash",
]

EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
PENDING_EXPECT = "expect: aserciones de estado pendientes (Sprint 3, reducer)"
PENDING_INITIAL = "initial: estado inicial no aplicado, pendiente (Sprint 3, reducer)"
PENDING_CONTEXT = "context: contexto no aplicado, pendiente (Sprint 3, reducer)"
_FAULT_PENDING = "pendiente (Sprint 2, harness de fallas)"
_MICROS = Decimal(1_000_000)


@dataclass(frozen=True, slots=True)
class RunReport:
    """Resultado de correr un escenario ``len(sequence_hashes)`` veces."""

    scenario_id: str
    delivered: tuple[GuardianEvent, ...]
    sequence_hashes: tuple[str, ...]
    deterministic: bool
    pending: tuple[str, ...]


def sequence_hash(events: tuple[GuardianEvent, ...]) -> str:
    """SHA-256 de la secuencia entregada: JSON canónico de cada evento, uno por línea."""
    digest = hashlib.sha256()
    for event in events:
        digest.update(serialize_event(event))
        digest.update(b"\n")
    return digest.hexdigest()


def _offset(at_seconds: float) -> timedelta:
    # ``repr`` da el decimal más corto que reproduce el float: 0.1 -> 0.1 exacto.
    micros = int((Decimal(repr(at_seconds)) * _MICROS).to_integral_value())
    return timedelta(microseconds=micros)


def _replay(scenario: Scenario, start: datetime) -> tuple[GuardianEvent, ...]:
    clock: VirtualClock[int] = VirtualClock(start)
    for event in scenario.events:
        try:
            clock.schedule_at(start + _offset(event.at_seconds), event.index)
        except OverflowError:
            raise ContractViolation.single(
                f"$.events[{event.index}].at_seconds", "fuera del rango de fechas soportado"
            ) from None
    sensors = SimulatedSensorSource(
        SIMULATION_IDENTITY, clock, DeterministicIdGenerator(scenario.seed)
    )
    ports = SimulatedPortInputs(sensors)
    delivered: list[GuardianEvent] = []
    while (due := clock.step()) is not None:
        spec = scenario.events[due.item]
        port = ports if spec.event_type in PORT_EVENT_TYPES else sensors
        try:
            delivered.append(port.emit(spec.event_type, spec.payload, spec.source))
        except ContractViolation as exc:
            raise ContractViolation.single(
                f"$.events[{spec.index}]",
                "el evento armado no cumple el contrato: "
                + "; ".join(f"{i.path} {i.message}" for i in exc.issues),
            ) from None
    return tuple(delivered)


def _pending(scenario: Scenario) -> tuple[str, ...]:
    faults = tuple(
        f"fault `{e.fault}` en events[{e.index}]: no inyectada, " + _FAULT_PENDING
        for e in scenario.events
        if e.fault is not None
    )
    # ``initial`` y ``context`` son obligatorios en el schema: siempre se informan.
    return (PENDING_EXPECT, PENDING_INITIAL, PENDING_CONTEXT, *faults)


def run_scenario(scenario: Scenario, replays: int = 3, start: datetime = EPOCH) -> RunReport:
    """Reproduce ``scenario`` ``replays`` veces y compara las secuencias entregadas."""
    if isinstance(replays, bool) or not isinstance(replays, int) or replays < 1:
        raise ValueError("replays debe ser un entero >= 1")
    runs = [_replay(scenario, start) for _ in range(replays)]
    hashes = tuple(sequence_hash(run) for run in runs)
    return RunReport(
        scenario_id=scenario.id,
        delivered=runs[0],
        sequence_hashes=hashes,
        deterministic=len(set(hashes)) == 1,
        pending=_pending(scenario),
    )
