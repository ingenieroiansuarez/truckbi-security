"""Prioridades de retención por tipo de evento (ADR-0012).

El dominio no importa los contratos (INV-06, capas): la tabla se escribe aquí y un test
la compara con el enum del schema y con la tabla de ADR-0012, así un tipo nuevo sin
prioridad hace fallar el CI.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

__all__ = [
    "EVENT_PRIORITY",
    "FLOOD_LIMIT_BOUNDS",
    "FLOOD_REASON_FIELD",
    "RETENTION_CLASS",
    "WINDOW_BOUNDS_S",
    "Priority",
    "RetentionClass",
    "RetentionPolicy",
    "priority_of",
    "retention_class_of",
]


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
    # El tic del reloj de reglas no es un latido: no se compacta (ADR-0017).
    "clock.tick",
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


class RetentionClass(StrEnum):
    """Dónde puede guardarse un evento dentro del presupuesto (ADR-0012).

    ``CRITICAL`` usa todo, incluida la sub-reserva exclusiva; ``PROTECTED`` todo menos la
    exclusiva; el resto solo el espacio general (fuera de la reserva P0).
    """

    CRITICAL = "critical"
    PROTECTED = "protected"
    FLOOD = "flood"
    CONTEXT = "context"
    TELEMETRY = "telemetry"


_CRITICAL = ("panic.pressed", "incident.created", "incident.updated", "incident.action")

# Tipos que se pueden disparar desde afuera sin límite (T25): se agregan en la entrada.
FLOOD_REASON_FIELD: Mapping[str, str] = MappingProxyType(
    {"identity.failed": "reason", "tamper.detected": "kind"}
)


def _class_for(event_type: str, priority: Priority) -> RetentionClass:
    if event_type in _CRITICAL:
        return RetentionClass.CRITICAL
    if event_type in FLOOD_REASON_FIELD:
        return RetentionClass.FLOOD
    if priority is Priority.P0:
        return RetentionClass.PROTECTED
    return RetentionClass.CONTEXT if priority is Priority.P1 else RetentionClass.TELEMETRY


RETENTION_CLASS: Mapping[str, RetentionClass] = MappingProxyType(
    {t: _class_for(t, p) for t, p in EVENT_PRIORITY.items()}
)


def retention_class_of(event_type: str) -> RetentionClass:
    """Clase de retención de ``event_type``. Un tipo desconocido es ``KeyError``."""
    return RETENTION_CLASS[event_type]


# Límites duros del edge (ADR-0012, ADR-0010): la configuración no puede salir de aquí.
FLOOD_LIMIT_BOUNDS = (1, 1000)
WINDOW_BOUNDS_S = (60, 86400)


def _require_int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} debe ser int, no {type(value).__name__}")
    return value


def _require_within(name: str, value: int, bounds: tuple[int, int]) -> None:
    low, high = bounds
    if not low <= value <= high:
        raise ValueError(f"{name} debe estar entre {low} y {high}")


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    """Presupuesto en bytes lógicos (JSON canónico de lo guardado) y agregación.

    ``total_bytes=None`` es sin presupuesto. La reserva P0 contiene a la crítica:
    ``0 <= critical_reserve_bytes <= p0_reserve_bytes <= total_bytes``.
    """

    total_bytes: int | None = None
    p0_reserve_bytes: int = 0
    critical_reserve_bytes: int = 0
    flood_individual_limit: int = 20
    flood_window_s: int = 600
    heartbeat_window_s: int = 3600

    def __post_init__(self) -> None:
        if self.total_bytes is not None:
            _require_int("total_bytes", self.total_bytes)
        p0 = _require_int("p0_reserve_bytes", self.p0_reserve_bytes)
        critical = _require_int("critical_reserve_bytes", self.critical_reserve_bytes)
        n = _require_int("flood_individual_limit", self.flood_individual_limit)
        flood_window = _require_int("flood_window_s", self.flood_window_s)
        heartbeat_window = _require_int("heartbeat_window_s", self.heartbeat_window_s)
        if self.total_bytes is None:
            if p0 or critical:
                raise ValueError("sin presupuesto (total_bytes=None) las reservas deben ser 0")
        elif self.total_bytes < 1:
            raise ValueError("total_bytes debe ser >= 1 o None")
        elif not 0 <= critical <= p0 <= self.total_bytes:
            raise ValueError(
                "se exige 0 <= critical_reserve_bytes <= p0_reserve_bytes <= total_bytes"
            )
        _require_within("flood_individual_limit", n, FLOOD_LIMIT_BOUNDS)
        _require_within("flood_window_s", flood_window, WINDOW_BOUNDS_S)
        _require_within("heartbeat_window_s", heartbeat_window, WINDOW_BOUNDS_S)

    def limit(self, cls: RetentionClass) -> int | None:
        """Bytes usados hasta los que puede llegar un evento de ``cls`` (``None``: sin
        presupuesto)."""
        if self.total_bytes is None:
            return None
        if cls is RetentionClass.CRITICAL:
            return self.total_bytes
        if cls is RetentionClass.PROTECTED:
            return self.total_bytes - self.critical_reserve_bytes
        return self.total_bytes - self.p0_reserve_bytes
