"""Estado del vehículo en cuatro dimensiones ortogonales (ADR-0010).

El estado es un valor inmutable: el reducer (``guardian_domain.reducer``) devuelve uno
nuevo por cada evento. Todo lo que influye en una decisión futura (contexto, ventanas,
evidencia vigente, incidentes) vive aquí, así el replay del journal reconstruye el mismo
estado (INV-04) y ``state_hash`` lo resume en una huella comparable entre replays (G10).
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID

__all__ = [
    "ASSOCIABLE_LIMIT",
    "CLOSED_LIMIT",
    "DAMAGE_LIMIT",
    "MAINTENANCE_HARD_LIMIT",
    "OPEN_STATUSES",
    "STATE_COLLECTION_LIMIT",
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
    "MaintenanceGrant",
    "MaintenanceWindow",
    "OpenDoor",
    "PowerState",
    "SecurityState",
    "SensorStatus",
    "require_utc",
    "saturating_add",
    "saturating_sub",
    "state_hash",
]

# ADR-0010 regla 7: ninguna ventana de mantenimiento dura más de 12 h (provisional).
MAINTENANCE_HARD_LIMIT = timedelta(hours=12)
# Lo que el estado recuerda de las detecciones de cámara (solo evidencia asociable).
ASSOCIABLE_LIMIT = 64
# Incidentes cerrados que se recuerdan para rechazar acciones tardías con
# ``incident_not_open`` en vez de ``unknown_incident`` (acotado: el estado no crece).
CLOSED_LIMIT = 64
# Puertas abiertas y ventanas de mantenimiento distintas que recuerda el estado: un
# camión tiene pocas, y una fuente que inventa identificadores no hace crecer el estado
# ni el costo por evento (ADR-0016 §4, ADV-0010-52). Se descarta la más vieja.
STATE_COLLECTION_LIMIT = 32
# Eventos P0 en conflicto que el estado recuerda como evidencia de daño (R-042).
DAMAGE_LIMIT = 64
# El instante más tardío representable: una suma que lo pasa se satura (ADV-0010-51).
END_OF_TIME = datetime.max.replace(tzinfo=UTC)
# El instante más temprano representable: una resta que lo pasa se satura (V8-0011-01).
START_OF_TIME = datetime.min.replace(tzinfo=UTC)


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

    security = "security"
    connectivity = "connectivity"
    power = "power"
    health = "health"


# API funcional: el miembro ``open`` del contrato (§4.1) no se escribe como nombre en el
# código, así no se confunde con el ``open`` de archivos que INV-01 prohíbe.
IncidentStatus = StrEnum(
    "IncidentStatus",
    [
        ("open", "open"),
        ("acknowledged", "acknowledged"),
        ("recovery", "recovery"),
        ("closed", "closed"),
    ],
)
# Estados en los que el incidente sigue abierto para el operador (sin el primer cierre).
OPEN_STATUSES = frozenset({IncidentStatus("open"), IncidentStatus("acknowledged")})


def saturating_add(at: datetime, delta: timedelta) -> datetime:
    """``at + delta`` sin ``OverflowError``: un ``occurred_at`` del año 9999 no detiene el
    reducer; la cota de reloj del ingest llega en el Sprint 8 (R25)."""
    try:
        return at + delta
    except OverflowError:
        return END_OF_TIME


def saturating_sub(at: datetime, delta: timedelta) -> datetime:
    """``at - delta`` sin ``OverflowError``: el reloj de reglas del año 1 no detiene el
    reducer (V8-0011-01). Ningún periodo empieza antes de ``START_OF_TIME``."""
    try:
        return at - delta
    except OverflowError:
        return START_OF_TIME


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
    def awaiting_close(self) -> bool:
        """Abierto para el operador: sin el primer cierre (``open`` o ``acknowledged``)."""
        return self.status in OPEN_STATUSES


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
class MaintenanceGrant:
    """Tiempo concedido a una ventana de mantenimiento, para el tope acumulado en 24 h
    (ADR-0017 decisión 6): de ``start`` a ``until``. Un ``window_id`` concedido no se
    vuelve a conceder mientras su concesión cuente."""

    window_id: UUID | None
    start: datetime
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
    # Este fallo formó una evidencia ``identity``: R-007 consume hasta él aunque el tope
    # de evidencia ya la haya sacado del estado (V3-0010-01).
    formed: bool = False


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
    closed_ids: tuple[UUID, ...] = ()
    # Sensores en falla en el orden en que fallaron (el tope descarta el más viejo).
    fault_order: tuple[str, ...] = ()
    # Eventos P0 en conflicto (R-042): mientras haya alguno, la salud no es HEALTHY.
    damage_event_ids: tuple[UUID, ...] = ()
    # ``door.opened`` que no entró porque ``doors_open`` estaba lleno (R-043): la salud
    # queda DEGRADED mientras siga lleno.
    door_overflow: UUID | None = None
    # Lo concedido a ventanas de mantenimiento en las últimas 24 h (tope acumulado).
    maintenance_grants: tuple[MaintenanceGrant, ...] = ()
    # ``occurred_at`` del último evento aplicado de cada enlace: en vivo los eventos se
    # reducen en orden de commit y uno que llega tarde, más viejo, no pisa al nuevo
    # (ADR-0017, S11).
    link_seen: tuple[tuple[str, datetime], ...] = ()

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
            DriverSession(None, saturating_add(at, timedelta(seconds=driver_session_s)))
            if context.driver_authenticated
            else None
        )
        windows = (
            (MaintenanceWindow(None, saturating_add(at, MAINTENANCE_HARD_LIMIT)),)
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
            # En marcha según el contexto: equivale a un ``motion.changed`` en ``at``
            # (R-040 corre desde el inicio, ADV-0010-02).
            moving_since=None if context.parked else at,
            driver=driver,
            maintenance=windows,
            # La ventana del contexto también cuenta para el tope acumulado en 24 h.
            maintenance_grants=tuple(MaintenanceGrant(None, at, w.until) for w in windows),
        )

    def incident(self, incident_id: UUID) -> Incident | None:
        return next((i for i in self.incidents if i.incident_id == incident_id), None)

    def sensor(self, sensor_id: str) -> SensorStatus:
        return next((s for k, s in self.sensors if k == sensor_id), SensorStatus.OK)


_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
    "\b": "\\b",
    "\f": "\\f",
}


def _string(text: str) -> str:
    """Cadena JSON con escapes ASCII, como ``json.dumps`` (``ensure_ascii``)."""
    out = ['"']
    for char in text:
        code = ord(char)
        if char in _ESCAPES:
            out.append(_ESCAPES[char])
        elif 0x20 <= code < 0x7F:
            out.append(char)
        elif code > 0xFFFF:
            high, low = divmod(code - 0x10000, 0x400)
            out.append(f"\\u{0xD800 + high:04x}\\u{0xDC00 + low:04x}")
        else:
            out.append(f"\\u{code:04x}")
    out.append('"')
    return "".join(out)


def _scalar(value: object) -> str:
    if value is None or isinstance(value, bool):
        return {None: "null", True: "true", False: "false"}[value]
    if isinstance(value, int):
        return str(int(value))
    if isinstance(value, datetime):
        value = value.astimezone(UTC).isoformat()
    if isinstance(value, str | UUID):
        return _string(str(value))
    raise TypeError(type(value).__name__)


def _canonical(value: object) -> str:
    """JSON canónico (claves ordenadas, compacto). El dominio no importa ``json``
    (INV-06): el estado solo tiene escalares, listas y diccionarios; otro tipo es
    ``TypeError``."""
    if isinstance(value, dict):
        items = sorted((str(k), v) for k, v in value.items())
        return "{" + ",".join(f"{_string(k)}:{_canonical(v)}" for k, v in items) + "}"
    if isinstance(value, list | tuple):
        return "[" + ",".join(_canonical(v) for v in value) + "]"
    return _scalar(value)


def state_hash(state: GuardianState) -> str:
    """SHA-256 del JSON canónico (claves ordenadas, compacto) del estado completo."""
    text = _canonical(asdict(state))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
