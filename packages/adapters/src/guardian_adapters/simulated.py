"""Fuente de sensores simulada.

Produce exactamente los mismos eventos normalizados (schema v1) que producirán los
adaptadores físicos (MVP_Y_FASES: "pasar de fase es cambiar adaptadores"). Solo
emite eventos de **entrada**: los derivados los produce el edge y una fuente nunca
puede inyectarlos (PROTOCOLO_EVENTOS §2).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from guardian_contracts import (
    DERIVED_EVENT_TYPES,
    ContractViolation,
    GuardianEvent,
    allowed_sources,
    to_plain_json,
    validate_event,
)
from guardian_domain.clock import Clock, format_utc
from guardian_domain.ids import IdGenerator

__all__ = ["SIMULATION_IDENTITY", "DeviceIdentity", "SensorSource", "SimulatedSensorSource"]

SCHEMA_VERSION = "1.0"


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    """Identificadores asignados por aprovisionamiento (nunca datos personales, INV-07)."""

    tenant_id: str
    device_id: str
    vehicle_id: str


SIMULATION_IDENTITY = DeviceIdentity("sim-tenant", "sim-device-01", "sim-vehicle-01")


class SensorSource(Protocol):
    """Puerto de entrada de eventos de sensores (ARQUITECTURA, tabla de puertos)."""

    def emit(
        self,
        event_type: str,
        payload: Mapping[str, object],
        source: str | None = None,
        correlation_id: UUID | None = None,
    ) -> GuardianEvent:
        """Normaliza y valida un evento de entrada."""


def _default_source(event_type: str) -> str:
    sources = allowed_sources(event_type)
    return "simulation" if "simulation" in sources else "edge"


class SimulatedSensorSource:
    """Arma el sobre de cada evento con reloj, IDs y secuencia, y lo valida."""

    __slots__ = ("_boot_id", "_clock", "_identity", "_ids", "_next_sequence")

    def __init__(
        self,
        identity: DeviceIdentity,
        clock: Clock,
        ids: IdGenerator,
        boot_id: UUID | None = None,
    ) -> None:
        self._identity = identity
        self._clock = clock
        self._ids = ids
        self._boot_id = boot_id if boot_id is not None else ids.next_uuid()
        self._next_sequence = 0

    @property
    def boot_id(self) -> UUID:
        """``boot_id`` de este arranque simulado (ADR-0011)."""
        return self._boot_id

    def emit(
        self,
        event_type: str,
        payload: Mapping[str, object],
        source: str | None = None,
        correlation_id: UUID | None = None,
    ) -> GuardianEvent:
        """Emite un evento de entrada validado.

        Un tipo derivado o un evento inválido lanza ``ContractViolation`` y no
        consume número de secuencia (el ``event_id`` sí se consume).
        """
        if event_type in DERIVED_EVENT_TYPES:
            raise ContractViolation.single(
                "$.event_type", "un evento derivado no puede venir de una fuente de entrada"
            )
        try:
            chosen = source if source is not None else _default_source(event_type)
        except KeyError:
            raise ContractViolation.single("$.event_type", "tipo de evento desconocido") from None
        candidate: dict[str, object] = {
            "schema_version": SCHEMA_VERSION,
            "event_id": str(self._ids.next_uuid()),
            "tenant_id": self._identity.tenant_id,
            "device_id": self._identity.device_id,
            "vehicle_id": self._identity.vehicle_id,
            "boot_id": str(self._boot_id),
            "sequence": self._next_sequence,
            "occurred_at": format_utc(self._clock.now()),
            "clock_uncertainty_ms": 0,
            "event_type": event_type,
            "source": chosen,
            "payload": to_plain_json(payload),
        }
        if correlation_id is not None:
            candidate["correlation_id"] = str(correlation_id)
        event = validate_event(candidate)
        self._next_sequence += 1
        return event
