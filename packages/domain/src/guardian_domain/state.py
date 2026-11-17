"""Estado del vehículo en cuatro dimensiones ortogonales (ADR-0010).

El estado es un valor inmutable: el reducer (``guardian_domain.reducer``) devuelve uno
nuevo por cada evento. Todo lo que influye en una decisión futura (contexto, ventanas,
evidencia vigente, incidentes) vive aquí, así el replay del journal reconstruye el mismo
estado (INV-04) y ``state_hash`` lo resume en una huella comparable entre replays (G10).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID

__all__ = [
    "MAINTENANCE_HARD_LIMIT",
    "ConnectivityState",
    "Context",
    "Dimension",
    "DriverSession",
    "Evidence",
    "GuardianState",
    "HealthState",
    "IdentityFailure",
    "Incident",
    "IncidentStatus",
    "MaintenanceWindow",
    "OpenDoor",
    "PowerState",
    "SecurityState",
    "SensorStatus",
    "require_utc",
    "state_hash",
]

# ADR-0010 regla 7: ninguna ventana de mantenimiento dura más de 12 h (provisional).
MAINTENANCE_HARD_LIMIT = timedelta(hours=12)
# Lo que el estado recuerda de las detecciones de cámara (solo evidencia asociable).
ASSOCIABLE_LIMIT = 64


class SecurityState(StrEnum):
    NORMAL = "NORMAL"
    SUSPICIOUS = "SUSPICIOUS"
    ALERT = "ALERT"
    INCIDENT = "INCIDENT"
    RECOVERY = "RECOVERY"


class ConnectivityState(StrEnum):
    ONLINE = "ONLINE"
    DEGRADED = "DEGRADED"
    OFFLINE = "OFFLINE"


class PowerState(StrEnum):
    MAIN = "MAIN"
    BACKUP = "BACKUP"
    LOW_POWER = "LOW_POWER"


class HealthState(StrEnum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    FAULT = "FAULT"


class SensorStatus(StrEnum):
    OK = "OK"
    STUCK = "STUCK"
    MISSING = "MISSING"
    UNKNOWN = "UNKNOWN"


class Dimension(StrEnum):
    """Valores en minúscula, como ``payload_security_state_changed.dimension``."""

    SECURITY = "security"
    CONNECTIVITY = "connectivity"
    POWER = "power"
    HEALTH = "health"


class IncidentStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RECOVERY = "recovery"
    CLOSED = "closed"


def require_utc(value: datetime, name: str) -> None:
    """``ValueError`` si ``value`` no tiene zona o su offset no es 0."""
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError(f"{name} debe ser UTC con zona")


@dataclass(frozen=True, slots=True)
class Context:
    """Contexto inicial de un escenario (ESCENARIOS §1)."""

    parked: bool
    maintenance_window: bool
    driver_authenticated: bool


@dataclass(frozen=True, slots=True)
class Incident:
    incident_id: UUID
    kind: str
    severity: str
    status: IncidentStatus
    security_state: SecurityState
    source_event_ids: tuple[UUID, ...]
    rule_id: str
    close_action_id: UUID | None = None

    @property
    def is_open(self) -> bool:
        """Abierto para el operador: sin el primer cierre (``open`` o ``acknowledged``)."""
        return self.status in (IncidentStatus.OPEN, IncidentStatus.ACKNOWLEDGED)


@dataclass(frozen=True, slots=True)
class DriverSession:
    """Sesión del conductor. ``session_id`` es ``None`` para la del contexto inicial,
    que ninguna ``incident.action`` puede usar."""

    session_id: UUID | None
    until: datetime


@dataclass(frozen=True, slots=True)
class MaintenanceWindow:
    window_id: UUID | None
    until: datetime


@dataclass(frozen=True, slots=True)
class Evidence:
    """Evidencia independiente vigente (ADR-0010 regla 2). ``key`` decide la
    independencia: dos evidencias con la misma clave cuentan una vez."""

    event_id: UUID
    key: tuple[str, ...]
    kind: str
    at: datetime


@dataclass(frozen=True, slots=True)
class IdentityFailure:
    event_id: UUID
    attempts: int
    at: datetime


@dataclass(frozen=True, slots=True)
class OpenDoor:
    sensor_id: str
    since: datetime
    event_id: UUID


@dataclass(frozen=True, slots=True)
class GuardianState:
    """Estado completo. Los campos después de ``config_version`` son detalle interno del
    reducer, pero entran en el hash."""

    security: SecurityState
    connectivity: ConnectivityState
    power: PowerState
    health: HealthState
    incidents: tuple[Incident, ...]
    sensors: tuple[tuple[str, SensorStatus], ...]
    config_version: int
    clock: datetime
    lost_links: tuple[str, ...] = ()
    parked: bool = False
    moving_since: datetime | None = None
    driver: DriverSession | None = None
    maintenance: tuple[MaintenanceWindow, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    identity_failures: tuple[IdentityFailure, ...] = ()
    doors_open: tuple[OpenDoor, ...] = ()
    recovery_since: datetime | None = None
    associable: tuple[UUID, ...] = ()

    @classmethod
    def initial(  # noqa: PLR0913 - API publicada (SPRINT-03-PLAN §4.1), solo por nombre
        cls,
        *,
        security: SecurityState,
        connectivity: ConnectivityState,
        power: PowerState,
        health: HealthState,
        context: Context,
        at: datetime,
        driver_session_s: int = 28800,
    ) -> GuardianState:
        """Estado de partida de un escenario. Solo acepta estados que se pueden explicar
        sin historia: sin incidente no hay ``ALERT``, y ``DEGRADED`` no dice qué señal
        falta ni qué sensor falló (SPRINT-03-PLAN §4.1)."""
        require_utc(at, "at")
        if SecurityState(security) is not SecurityState.NORMAL:
            raise ValueError("el estado inicial de seguridad solo puede ser NORMAL")
        connectivity = ConnectivityState(connectivity)
        if connectivity is ConnectivityState.DEGRADED:
            raise ValueError("connectivity DEGRADED no dice qué señal falta")
        if HealthState(health) is not HealthState.HEALTHY:
            raise ValueError("la salud inicial solo puede ser HEALTHY")
        lost = ("cellular", "gnss") if connectivity is ConnectivityState.OFFLINE else ()
        driver = (
            DriverSession(None, at + timedelta(seconds=driver_session_s))
            if context.driver_authenticated
            else None
        )
        windows = (
            (MaintenanceWindow(None, at + MAINTENANCE_HARD_LIMIT),)
            if context.maintenance_window
            else ()
        )
        return cls(
            security=SecurityState.NORMAL,
            connectivity=connectivity,
            power=PowerState(power),
            health=HealthState.HEALTHY,
            incidents=(),
            sensors=(),
            config_version=0,
            clock=at,
            lost_links=lost,
            parked=context.parked,
            driver=driver,
            maintenance=windows,
        )

    def incident(self, incident_id: UUID) -> Incident | None:
        return next((i for i in self.incidents if i.incident_id == incident_id), None)

    def sensor(self, sensor_id: str) -> SensorStatus:
        return next((s for k, s in self.sensors if k == sensor_id), SensorStatus.OK)


def _encode(value: object) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(type(value).__name__)


def state_hash(state: GuardianState) -> str:
    """SHA-256 del JSON canónico (claves ordenadas, compacto) del estado completo."""
    plain = asdict(state)
    text = json.dumps(plain, default=_encode, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
