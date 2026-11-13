"""Prioridades de retención por tipo de evento (ADR-0012).

El dominio no importa los contratos (INV-06, capas): la tabla se escribe aquí y un test
la compara con el enum del schema y con la tabla de ADR-0012, así un tipo nuevo sin
prioridad hace fallar el CI.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

__all__ = ["EVENT_PRIORITY", "Priority", "priority_of"]


class Priority(StrEnum):
    """P0 nunca se borra sin sincronizar; P1 mientras haya espacio; P2 se compacta."""

    P0 = "P0"
    P1 = "P1"
    P2 = "P2"


_P0 = (
    "panic.pressed",
    "incident.created",
    "incident.updated",
    "incident.action",
    "evidence.ready",
    "tamper.detected",
    "identity.authenticated",
    "identity.failed",
    "security.state_changed",
    "maintenance.window_opened",
    "maintenance.window_closed",
    "config.applied",
)
_P1 = (
    "door.opened",
    "door.closed",
    "power.main_lost",
    "power.main_restored",
    "power.low_battery",
    "connectivity.cellular_lost",
    "connectivity.gnss_lost",
    "connectivity.restored",
    "motion.changed",
    "ignition.changed",
    "device.sensor_fault",
    "camera.person_detected",
)
_P2 = ("device.heartbeat",)

EVENT_PRIORITY: Mapping[str, Priority] = MappingProxyType(
    dict.fromkeys(_P0, Priority.P0)
    | dict.fromkeys(_P1, Priority.P1)
    | dict.fromkeys(_P2, Priority.P2)
)


def priority_of(event_type: str) -> Priority:
    """Prioridad de ``event_type``. Un tipo sin prioridad es ``KeyError`` (falla cerrada)."""
    return EVENT_PRIORITY[event_type]
