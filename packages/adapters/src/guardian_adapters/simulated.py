"""Fuente de sensores simulada.

Produce exactamente los mismos eventos normalizados (schema v1) que producirán los
adaptadores físicos (MVP_Y_FASES: "pasar de fase es cambiar adaptadores"). Solo
emite eventos de **entrada**: los derivados los produce el edge y una fuente nunca
puede inyectarlos (PROTOCOLO_EVENTOS §2).

Cada puerto emite solo sus tipos (ARQUITECTURA, tabla de puertos; ADV-0002-53): la
fuente de sensores nunca produce acciones de operador, configuración, ventanas de
mantenimiento ni identidad. Esos llegan por ``SimulatedPortInputs``, el doble de
``OperatorActionSource``, ``ConfigurationProvider`` e ``IdentityVerifier``, que comparte
el sobre (``boot_id`` y secuencia) con la fuente de sensores del mismo equipo.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from guardian_contracts import (
    DERIVED_EVENT_TYPES,
    INPUT_EVENT_TYPES,
    ContractViolation,
    GuardianEvent,
    allowed_sources,
    to_plain_json,
    validate_event,
)
from guardian_domain.clock import Clock, format_utc
from guardian_domain.ids import IdGenerator

__all__ = [
    "PORT_EVENT_TYPES",
    "SENSOR_EVENT_TYPES",
    "SIMULATION_IDENTITY",
    "DeviceIdentity",
    "SensorSource",
    "SimulatedPortInputs",
    "SimulatedSensorSource",
]

SCHEMA_VERSION = "1.0"
# Tipos que exigen una versión menor posterior (ADR-0008): el tic del reloj es de 1.2.
SCHEMA_VERSION_BY_TYPE = {"clock.tick": "1.2"}

# Entradas que solo llegan por puertos autenticados (firma, reto-respuesta), nunca por
# la placa de sensores (PROTOCOLO_EVENTOS §4, ADR-0010).
PORT_EVENT_TYPES = frozenset(
    {
        "clock.tick",
        "config.applied",
        "identity.authenticated",
        "identity.failed",
        "incident.action",
        "maintenance.window_closed",
        "maintenance.window_opened",
    }
)
# Lista cerrada: un tipo de entrada nuevo en el schema no cae por defecto en el puerto de
# sensores (falla cerrada); ningún puerto lo emite hasta que se lo asigne aquí.
SENSOR_EVENT_TYPES = frozenset(
    {
        "camera.person_detected",
        "connectivity.cellular_lost",
        "connectivity.gnss_lost",
        "connectivity.restored",
        "door.closed",
        "door.opened",
        "ignition.changed",
        "motion.changed",
        "panic.pressed",
        "power.low_battery",
        "power.main_lost",
        "power.main_restored",
        "tamper.detected",
    }
)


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


@dataclass(frozen=True, slots=True)
class _Port:
    name: str
    types: frozenset[str]


_SENSOR_PORT = _Port("de sensores", SENSOR_EVENT_TYPES)
_AUTH_PORT = _Port("autenticado", PORT_EVENT_TYPES)


class _EnvelopeStamper:
    """Arma el sobre de cada evento con reloj, IDs y secuencia, y lo valida."""

    __slots__ = ("_boot_id", "_clock", "_identity", "_ids", "_next_sequence")

    def __init__(
        self,
        identity: DeviceIdentity,
        clock: Clock,
        ids: IdGenerator,
        boot_id: UUID | None,
        first_sequence: int,
    ) -> None:
        if (
            isinstance(first_sequence, bool)
            or not isinstance(first_sequence, int)
            or first_sequence < 0
        ):
            raise ValueError("first_sequence debe ser un entero >= 0")
        self._identity = identity
        self._clock = clock
        self._ids = ids
        self._boot_id = boot_id if boot_id is not None else ids.next_uuid()
        self._next_sequence = first_sequence

    @property
    def boot_id(self) -> UUID:
        return self._boot_id

    def stamp(
        self,
        port: _Port,
        event_type: str,
        payload: Mapping[str, object],
        source: str | None,
        correlation_id: UUID | None,
    ) -> GuardianEvent:
        if event_type in DERIVED_EVENT_TYPES:
            raise ContractViolation.single(
                "$.event_type", "un evento derivado no puede venir de una fuente de entrada"
            )
        if event_type not in INPUT_EVENT_TYPES:
            raise ContractViolation.single("$.event_type", "tipo de evento desconocido")
        if event_type not in port.types:
            raise ContractViolation.single(
                "$.event_type", f"este tipo no puede venir del puerto {port.name}"
            )
        chosen = source if source is not None else _default_source(event_type)
        candidate: dict[str, object] = {
            "schema_version": SCHEMA_VERSION_BY_TYPE.get(event_type, SCHEMA_VERSION),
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


class SimulatedSensorSource:
    """Fuente de sensores simulada: solo emite ``SENSOR_EVENT_TYPES``."""

    __slots__ = ("_stamper",)

    def __init__(
        self,
        identity: DeviceIdentity,
        clock: Clock,
        ids: IdGenerator,
        boot_id: UUID | None = None,
        first_sequence: int = 0,
    ) -> None:
        # ``first_sequence`` continúa la secuencia persistida tras un reinicio (ADR-0011).
        self._stamper = _EnvelopeStamper(identity, clock, ids, boot_id, first_sequence)

    @property
    def boot_id(self) -> UUID:
        """``boot_id`` de este arranque simulado (ADR-0011)."""
        return self._stamper.boot_id

    def emit(
        self,
        event_type: str,
        payload: Mapping[str, object],
        source: str | None = None,
        correlation_id: UUID | None = None,
    ) -> GuardianEvent:
        """Emite un evento de sensor validado.

        Un tipo derivado, desconocido o de otro puerto, o un evento inválido, lanza
        ``ContractViolation`` y no consume número de secuencia (el ``event_id`` sí se
        consume cuando el sobre llega a armarse).
        """
        return self._stamper.stamp(_SENSOR_PORT, event_type, payload, source, correlation_id)


class SimulatedPortInputs:
    """Doble de los puertos autenticados; comparte sobre y secuencia con ``sensors``."""

    __slots__ = ("_stamper",)

    def __init__(self, sensors: SimulatedSensorSource) -> None:
        self._stamper = sensors._stamper  # mismo equipo, misma secuencia

    def emit(
        self,
        event_type: str,
        payload: Mapping[str, object],
        source: str | None = None,
        correlation_id: UUID | None = None,
    ) -> GuardianEvent:
        """Emite una entrada de puerto autenticado (``PORT_EVENT_TYPES``) validada."""
        return self._stamper.stamp(_AUTH_PORT, event_type, payload, source, correlation_id)
