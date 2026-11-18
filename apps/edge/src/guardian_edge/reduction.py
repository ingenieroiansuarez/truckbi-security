"""Puente entre el journal (eventos del contrato) y el reducer puro del dominio.

El dominio no importa contratos (INV-06, G04): aquí cada ``GuardianEvent`` ya validado
se convierte a ``InputEvent`` y el journal reproducido, en orden de secuencia, se pasa
por ``fold`` (SPRINT-03-PLAN §4.5).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from guardian_contracts import GuardianEvent
from guardian_domain.reducer import InputEvent, Step, reduce
from guardian_domain.rules import DEFAULT_CONFIG, RuleConfig
from guardian_domain.state import GuardianState

__all__ = ["reduce_journal", "to_input_event"]


def to_input_event(event: GuardianEvent) -> InputEvent:
    """El evento del contrato en tipos del dominio. ``occurred_at`` ya cumple el patrón
    UTC del schema (``Z`` final)."""
    return InputEvent(
        event_id=event.event_id,
        event_type=event.event_type,
        sequence=event.sequence,
        occurred_at=datetime.fromisoformat(event.occurred_at.replace("Z", "+00:00")),
        source=event.source,
        payload=event.payload,
    )


def reduce_journal(
    initial: GuardianState,
    journal: Iterable[GuardianEvent],
    config: RuleConfig = DEFAULT_CONFIG,
) -> tuple[GuardianState, tuple[Step, ...]]:
    """Estado final y pasos de reducir ``journal`` en el orden dado.

    Un journal es de un solo vehículo: el primer evento fija ``tenant_id`` y
    ``vehicle_id``, y un evento de otra identidad no cambia el estado ni produce
    decisiones (su paso queda vacío). Así un ``close`` ajeno no cierra un incidente de
    este vehículo (ADV-0010-59)."""
    state = initial
    steps: list[Step] = []
    owner: tuple[str, str] | None = None
    for event in journal:
        identity = (event.tenant_id, event.vehicle_id)
        owner = owner or identity
        step = (
            Step(state, ()) if identity != owner else reduce(state, to_input_event(event), config)
        )
        steps.append(step)
        state = step.state
    return state, tuple(steps)
