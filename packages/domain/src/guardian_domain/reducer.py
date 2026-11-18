"""Reducer puro: ``(estado, evento) -> (estado nuevo, decisiones)`` (ADR-0010).

No lee reloj, red ni disco. El tiempo de las reglas sale del propio evento
(``t = max(t_anterior, occurred_at)``), así el replay del journal da exactamente el mismo
estado (INV-04). Los plazos se evalúan al llegar el siguiente evento.

Cada decisión lleva la regla que la causó y los eventos fuente (INV-03). Las decisiones
son datos: el edge las convierte en eventos derivados del schema. El reducer no tiene
ninguna decisión de actuación sobre el vehículo (INV-01) y ninguna regla depende de la
nube ni de un modelo (INV-06): ``camera.person_detected`` solo queda como evidencia
asociable.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from uuid import UUID, uuid5

from guardian_domain.rules import (
    DEFAULT_CONFIG,
    INCIDENT_KIND_PRIORITY,
    RULES,
    SECURITY_TRANSITIONS,
    RuleConfig,
)
from guardian_domain.state import (
    ASSOCIABLE_LIMIT,
    CLOSED_LIMIT,
    DAMAGE_LIMIT,
    STATE_COLLECTION_LIMIT,
    ConnectivityState,
    Dimension,
    DriverSession,
    Evidence,
    GuardianState,
    HealthState,
    IdentityFailure,
    Incident,
    IncidentStatus,
    MaintenanceGrant,
    MaintenanceWindow,
    OpenDoor,
    PowerState,
    SecurityState,
    SensorStatus,
    require_utc,
    saturating_add,
    saturating_sub,
)

__all__ = [
    "DERIVED_TYPES",
    "INCIDENT_NAMESPACE",
    "INPUT_TYPES",
    "SIGNAL_TYPES",
    "ActionRejected",
    "Decision",
    "IncidentOpened",
    "IncidentUpdated",
    "InputEvent",
    "SensorFaultDetected",
    "StateChanged",
    "Step",
    "TransitionForbiddenError",
    "fold",
    "next_deadline",
    "reduce",
]

# Namespace fijo del proyecto para los ``incident_id`` (uuid5): mismo evento y regla,
# mismo incidente, en cualquier replay.
INCIDENT_NAMESPACE = UUID("6f1d3b2a-8c4e-5a7b-9d0f-2e4c6a8b0d1f")
SOURCE_LIMIT = 256  # maxItems de source_event_ids y cause_event_ids en el schema

# El reducer no se alimenta de sus propias salidas.
# Eventos de señal: cambian solo la conectividad (ADR-0010 regla 2, INV-02).
SIGNAL_TYPES = frozenset(
    {"connectivity.cellular_lost", "connectivity.gnss_lost", "connectivity.restored"}
)
DERIVED_TYPES = frozenset(
    {
        "device.sensor_fault",
        "security.state_changed",
        "incident.created",
        "incident.updated",
        "evidence.ready",
        "device.heartbeat",
    }
)
_RANK = {
    SecurityState.NORMAL: 0,
    SecurityState.RECOVERY: 0,
    SecurityState.SUSPICIOUS: 1,
    SecurityState.ALERT: 2,
    SecurityState.INCIDENT: 3,
}
_SEVERITY = {"panic": "critical"}


class TransitionForbiddenError(RuntimeError):
    """El reducer intentó una transición de seguridad que la tabla no permite."""


@dataclass(frozen=True, slots=True)
class InputEvent:
    """Evento de entrada ya validado por el contrato, en tipos del dominio."""

    event_id: UUID
    event_type: str
    sequence: int
    occurred_at: datetime
    source: str
    payload: Mapping[str, object]
    # Llegó como evidencia P0 en conflicto (``store.p0_conflicts``), no como fila del
    # journal (ADR-0017 decisión 4, R-042).
    conflict: bool = False

    def __post_init__(self) -> None:
        require_utc(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class StateChanged:
    dimension: Dimension
    from_state: str
    to_state: str
    rule_id: str
    rule_version: int
    cause_event_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class IncidentOpened:
    incident: Incident
    rule_id: str
    rule_version: int
    cause_event_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class IncidentUpdated:
    incident: Incident
    action_event_id: UUID | None
    rule_id: str
    rule_version: int
    cause_event_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class SensorFaultDetected:
    sensor_id: str
    fault: str
    rule_id: str
    rule_version: int
    cause_event_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class ActionRejected:
    action_event_id: UUID
    reason: str
    rule_id: str
    rule_version: int
    cause_event_ids: tuple[UUID, ...]


type Decision = (
    StateChanged | IncidentOpened | IncidentUpdated | SensorFaultDetected | ActionRejected
)


@dataclass(frozen=True, slots=True)
class Step:
    state: GuardianState
    decisions: tuple[Decision, ...]


def _version(rule_id: str) -> int:
    return RULES[rule_id].version


def _str(payload: Mapping[str, object], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str):
        raise TypeError(f"payload.{key} debe ser texto")
    return value


def _uuid(payload: Mapping[str, object], key: str) -> UUID:
    return UUID(_str(payload, key))


def _attempts(payload: Mapping[str, object]) -> int:
    aggregate = payload.get("aggregate")
    if isinstance(aggregate, Mapping):
        count = aggregate.get("count")
        if isinstance(count, int) and not isinstance(count, bool) and count >= 1:
            return count
        raise ValueError("payload.aggregate.count debe ser un entero >= 1")
    return 1


def _utc(text: str) -> datetime:
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    require_utc(value, "expires_at")
    return value


@dataclass(slots=True)
class _Run:
    """Lo que cambia mientras se reduce un evento."""

    state: GuardianState
    event: InputEvent
    config: RuleConfig
    decisions: list[Decision] = field(default_factory=list)

    @property
    def t(self) -> datetime:
        return self.state.clock

    def emit(self, decision: Decision) -> None:
        self.decisions.append(decision)

    def set_dimension(
        self, dimension: Dimension, to: str, rule_id: str, causes: Iterable[UUID]
    ) -> None:
        current = {
            Dimension.security: self.state.security,
            Dimension.connectivity: self.state.connectivity,
            Dimension.power: self.state.power,
            Dimension.health: self.state.health,
        }[dimension]
        if current == to:
            return
        if dimension is Dimension.security:
            allowed = SECURITY_TRANSITIONS[(SecurityState(current), SecurityState(to))]
            if rule_id not in allowed:
                raise TransitionForbiddenError(f"{current} -> {to} por {rule_id}")
            self.state = replace(self.state, security=SecurityState(to))
        elif dimension is Dimension.connectivity:
            self.state = replace(self.state, connectivity=ConnectivityState(to))
        elif dimension is Dimension.power:
            self.state = replace(self.state, power=PowerState(to))
        else:
            self.state = replace(self.state, health=HealthState(to))
        self.emit(StateChanged(dimension, current, to, rule_id, _version(rule_id), _causes(causes)))

    def put_incident(self, incident: Incident) -> None:
        """Guarda el incidente; uno ``closed`` sale del estado (queda en el journal por su
        ``incident.updated``), así el estado no crece con la historia."""
        others = tuple(i for i in self.state.incidents if i.incident_id != incident.incident_id)
        if incident.status is IncidentStatus.closed:
            closed = (*self.state.closed_ids[-(CLOSED_LIMIT - 1) :], incident.incident_id)
            self.state = replace(self.state, incidents=others, closed_ids=closed)
        else:
            self.state = replace(self.state, incidents=(*others, incident))

    def reject(self, reason: str, rule_id: str) -> None:
        event_id = self.event.event_id
        self.emit(ActionRejected(event_id, reason, rule_id, _version(rule_id), (event_id,)))

    @property
    def unattended(self) -> bool:
        s = self.state
        return s.parked and s.driver is None and not s.maintenance


def _causes(ids: Iterable[UUID]) -> tuple[UUID, ...]:
    """Sin repetidos, en orden, hasta el máximo del schema (se quedan los primeros)."""
    return tuple(dict.fromkeys(ids))[:SOURCE_LIMIT]


# ---------------------------------------------------------------- vencimientos


def _expire(run: _Run) -> None:
    s = run.state
    t = run.t
    window = timedelta(seconds=run.config.evidence_window_s)
    run.state = replace(
        s,
        maintenance=tuple(w for w in s.maintenance if w.until > t),
        driver=s.driver if s.driver is not None and s.driver.until > t else None,
        evidence=tuple(e for e in s.evidence if t - e.at < window),
        identity_failures=tuple(f for f in s.identity_failures if t - f.at < window),
    )
    # Orden de las transiciones: seguridad, conectividad, energía, salud.
    if run.state.security is SecurityState.SUSPICIOUS and not run.state.evidence:
        run.set_dimension(Dimension.security, SecurityState.NORMAL, "R-006", [run.event.event_id])
    _recovery_timeout(run)
    _detect_stuck_doors(run)


def _detect_stuck_doors(run: _Run) -> None:
    moving_since = run.state.moving_since
    if moving_since is None:
        return
    limit = timedelta(seconds=run.config.door_stuck_after_s)
    # Las fallas se acumulan en ``faults`` y el estado se reemplaza una vez al final: con
    # 32 puertas que vencen juntas, un ``replace`` por puerta domina el costo del evento.
    faults = _Faults(run.state)
    for door in run.state.doors_open:
        if faults.status(door.sensor_id) is not SensorStatus.OK:
            continue
        if run.t - max(door.since, moving_since) >= limit:
            faults.mark(door.sensor_id, SensorStatus.STUCK)
            # Un vencimiento tiene como causa el evento que lo descubre (§4.3 paso 2).
            causes = (run.event.event_id,)
            run.emit(
                SensorFaultDetected(door.sensor_id, "stuck", "R-040", _version("R-040"), causes)
            )
            # Acaba de fallar un sensor: la salud es DEGRADED (lo que daría ``_update_health``).
            run.set_dimension(Dimension.health, HealthState.DEGRADED, "R-040", causes)
    if faults.changed:
        faults.commit(run)
        _settle_door_overflow(run)


def _recovery_timeout(run: _Run) -> None:
    s = run.state
    if s.security is not SecurityState.RECOVERY or s.recovery_since is None:
        return
    if run.t - s.recovery_since < timedelta(seconds=run.config.recovery_timeout_s):
        return
    # En RECOVERY todos los incidentes del estado están en ``recovery`` (R-007).
    for incident in s.incidents:
        # El cierre por plazo se rastrea hasta el ``close`` del operador (INV-03).
        action_id = incident.close_action_id or run.event.event_id
        closed = replace(incident, status=IncidentStatus.closed)
        run.put_incident(closed)
        # La causa es el evento que venció el plazo; el ``close`` queda en
        # ``action_event_id`` (INV-03).
        causes = (run.event.event_id,)
        run.emit(IncidentUpdated(closed, action_id, "R-009", _version("R-009"), causes))
    run.state = replace(run.state, recovery_since=None)
    run.set_dimension(Dimension.security, SecurityState.NORMAL, "R-009", [run.event.event_id])


# ---------------------------------------------------------------- salud


class _Faults:
    """Sensores en falla, su orden y las puertas abiertas, editables antes de un solo
    ``replace`` del estado."""

    def __init__(self, state: GuardianState) -> None:
        self.sensors = dict(state.sensors)
        self.order = list(state.fault_order)
        self.doors = state.doors_open
        self.changed = False

    def status(self, sensor_id: str) -> SensorStatus:
        return self.sensors.get(sensor_id, SensorStatus.OK)

    def mark(self, sensor_id: str, status: SensorStatus) -> None:
        self.changed = True
        self.sensors.pop(sensor_id, None)
        if sensor_id in self.order:
            self.order.remove(sensor_id)
        if status is SensorStatus.OK:
            return
        while len(self.order) >= STATE_COLLECTION_LIMIT:
            # Tope: sale el sensor que falló primero, y también su puerta abierta, así
            # R-040 no lo vuelve a declarar en cada evento (V0010-02).
            oldest = self.order.pop(0)
            del self.sensors[oldest]
            self.doors = tuple(d for d in self.doors if d.sensor_id != oldest)
        self.sensors[sensor_id] = status
        self.order.append(sensor_id)

    def commit(self, run: _Run) -> None:
        run.state = replace(
            run.state,
            sensors=tuple(sorted(self.sensors.items())),
            fault_order=tuple(self.order),
            doors_open=self.doors,
        )


def _set_sensor(run: _Run, sensor_id: str, status: SensorStatus) -> None:
    faults = _Faults(run.state)
    faults.mark(sensor_id, status)
    faults.commit(run)


def _update_health(run: _Run, rule_id: str, causes: Iterable[UUID]) -> None:
    s = run.state
    # Un sensor en falla, evidencia de daño (R-042) o el tope de puertas lleno (R-043).
    faulted = (
        any(status is not SensorStatus.OK for _, status in s.sensors)
        or bool(s.damage_event_ids)
        or s.door_overflow is not None
    )
    to = HealthState.DEGRADED if faulted else HealthState.HEALTHY
    run.set_dimension(Dimension.health, to, rule_id, causes)


# ---------------------------------------------------------------- seguridad


def _add_evidence(run: _Run, key: tuple[str, ...], kind: str) -> None:
    evidence = Evidence(run.event.event_id, key, kind, run.t)
    kept = run.state.evidence[-(SOURCE_LIMIT - 1) :]
    run.state = replace(run.state, evidence=(*kept, evidence))
    if run.state.security is SecurityState.RECOVERY:
        # ADR-0010 regla 5: el plazo corre solo sin evidencia nueva.
        run.state = replace(run.state, recovery_since=run.t)


def _distinct_keys(run: _Run) -> int:
    return len({e.key for e in run.state.evidence})


def _priority_kind(run: _Run) -> str:
    kinds = {e.kind for e in run.state.evidence}
    return next(k for k in INCIDENT_KIND_PRIORITY if k in kinds)


def _escalate(run: _Run, direct: tuple[str, str] | None) -> None:
    """Aplica R-001/R-002/R-005 (``direct`` = regla y clase) o, si no, R-003/R-004."""
    event_id = run.event.event_id
    if direct is not None:
        rule_id, kind = direct
        target = SecurityState.INCIDENT if rule_id == "R-001" else SecurityState.ALERT
        _open_or_update(run, kind, rule_id, target, (event_id,))
        return
    if _distinct_keys(run) >= 2:
        sources = tuple(e.event_id for e in run.state.evidence)
        _open_or_update(run, _priority_kind(run), "R-004", SecurityState.ALERT, sources)
        return
    if run.state.security is SecurityState.NORMAL:
        run.set_dimension(Dimension.security, SecurityState.SUSPICIOUS, "R-003", [event_id])
    elif run.state.security in (SecurityState.ALERT, SecurityState.INCIDENT):
        # Una sola clave vigente: la evidencia se suma al incidente abierto de su clase.
        kind = run.state.evidence[-1].kind
        current = next(
            (i for i in run.state.incidents if i.kind == kind and i.awaiting_close), None
        )
        if current is None:
            # Sin incidente abierto de su clase, la evidencia se suma al último abierto:
            # en el estado más grave nunca se pierde sin decisión (ADV-0010-54).
            current = next(i for i in reversed(run.state.incidents) if i.awaiting_close)
        _add_source(run, current, current.rule_id)


def _new_incident_id(run: _Run, rule_id: str) -> UUID:
    """``uuid5(evento:regla)``. Si ese ID ya es de un incidente que el estado recuerda
    (otro evento con el mismo ``event_id``, como un pánico en conflicto
    ``event_id_reused``), se toma el siguiente candidato ``evento:regla:k`` libre: un
    incidente nuevo nunca reusa el ID de uno cerrado (ADV-0011-57)."""
    base = f"{run.event.event_id}:{rule_id}"
    known = {i.incident_id for i in run.state.incidents} | set(run.state.closed_ids)
    candidate = uuid5(INCIDENT_NAMESPACE, base)
    attempt = 0
    while candidate in known:
        attempt += 1
        candidate = uuid5(INCIDENT_NAMESPACE, f"{base}:{attempt}")
    return candidate


def _open_or_update(
    run: _Run, kind: str, rule_id: str, target: SecurityState, sources: tuple[UUID, ...]
) -> None:
    current = next((i for i in run.state.incidents if i.kind == kind and i.awaiting_close), None)
    if current is None:
        incident = Incident(
            incident_id=_new_incident_id(run, rule_id),
            kind=kind,
            severity=_SEVERITY.get(kind, "high"),
            status=IncidentStatus("open"),
            security_state=target,
            source_event_ids=_causes(sources),
            rule_id=rule_id,
        )
        run.put_incident(incident)
        run.emit(IncidentOpened(incident, rule_id, _version(rule_id), incident.source_event_ids))
    else:
        # Las fuentes vigentes (R-004) y el evento se suman a las que ya tenía (CDX-0010-01).
        _add_source(run, current, rule_id, sources)
    if _RANK[target] > _RANK[run.state.security]:
        if run.state.security is SecurityState.RECOVERY:
            run.state = replace(run.state, recovery_since=None)
        run.set_dimension(Dimension.security, target, rule_id, [run.event.event_id])


def _add_source(
    run: _Run, incident: Incident, rule_id: str, sources: tuple[UUID, ...] = ()
) -> None:
    merged = _causes([*incident.source_event_ids, *sources, run.event.event_id])
    if merged == incident.source_event_ids:
        return
    updated = replace(incident, source_event_ids=merged)
    run.put_incident(updated)
    run.emit(IncidentUpdated(updated, None, rule_id, _version(rule_id), (run.event.event_id,)))


# ---------------------------------------------------------------- acciones


def _action(run: _Run) -> None:
    payload = run.event.payload
    event_id = run.event.event_id
    incident = run.state.incident(_uuid(payload, "incident_id"))
    action = _str(payload, "action")
    actor = _str(payload, "actor_kind")
    rule_id = _action_rule(action, incident)
    if incident is None:
        closed = UUID(_str(payload, "incident_id")) in run.state.closed_ids
        run.reject("incident_not_open" if closed else "unknown_incident", rule_id)
        return
    if actor == "driver":
        driver = run.state.driver
        if driver is None or driver.session_id != _uuid(payload, "session_id"):
            run.reject("driver_session_mismatch", rule_id)
            return
    if action == "close":
        if actor != "operator" or _str(payload, "channel") != "remote_signed":
            # El schema ya lo impide; el dominio no confía en eso (ADR-0010 regla 5).
            run.reject("not_authorized", rule_id)
            return
        _close(run, incident)
        return
    if not incident.awaiting_close:
        run.reject("incident_not_open", rule_id)
        return
    updated = replace(incident, status=IncidentStatus.acknowledged)
    run.put_incident(updated)
    run.emit(IncidentUpdated(updated, event_id, "R-010", _version("R-010"), (event_id,)))


def _action_rule(action: str, incident: Incident | None) -> str:
    """La regla que la acción habría aplicado (traza del rechazo, INV-03)."""
    if action != "close":
        return "R-010"
    if incident is not None and incident.status is IncidentStatus.recovery:
        return "R-008"
    return "R-007"


def _close(run: _Run, incident: Incident) -> None:
    event_id = run.event.event_id
    if incident.awaiting_close:
        updated = replace(incident, status=IncidentStatus.recovery, close_action_id=event_id)
        run.put_incident(updated)
        run.emit(IncidentUpdated(updated, event_id, "R-007", _version("R-007"), (event_id,)))
        if not any(i.awaiting_close for i in run.state.incidents):
            run.set_dimension(Dimension.security, SecurityState.RECOVERY, "R-007", [event_id])
            # La evidencia que llevó a los incidentes ya cerrados se consume: una relectura
            # de esas claves es "una evidencia sola" en RECOVERY (§4.4, ADV-0010-01). De
            # los fallos de identidad se consumen solo los que ya formaron evidencia; los
            # que quedaron bajo el umbral siguen contando (V0010-03, V2-0010-01).
            run.state = replace(
                run.state,
                recovery_since=run.t,
                evidence=(),
                identity_failures=_unconsumed_failures(run.state),
            )
        return
    # Aquí el incidente está en ``recovery``: los ``closed`` ya no están en el estado.
    if incident.close_action_id == event_id:
        # La misma acción entregada dos veces no es el segundo cierre (R-008).
        run.reject("duplicate_action", "R-008")
        return
    updated = replace(incident, status=IncidentStatus.closed)
    run.put_incident(updated)
    run.emit(IncidentUpdated(updated, event_id, "R-008", _version("R-008"), (event_id,)))
    # Sin incidentes abiertos la seguridad ya es RECOVERY (R-007).
    if not run.state.incidents:
        run.state = replace(run.state, recovery_since=None)
        run.set_dimension(Dimension.security, SecurityState.NORMAL, "R-008", [event_id])


# ---------------------------------------------------------------- eventos


def _settle_door_overflow(run: _Run) -> None:
    """El tope de puertas dejó de estar lleno: R-043 deja de pesar en la salud."""
    if run.state.door_overflow is None or len(run.state.doors_open) >= STATE_COLLECTION_LIMIT:
        return
    run.state = replace(run.state, door_overflow=None)
    _update_health(run, "R-043", [run.event.event_id])


# Hasta cuánto más viejo que el último de su enlace se ignora un evento de enlace que
# llega tarde. Más allá se aplica en orden de llegada: la hora de la fuente no puede fijar
# el enlace más que este tiempo (ADV-0011-06).
LINK_REORDER_WINDOW = timedelta(minutes=5)


def _credible_link(seen: datetime, at: datetime, clock: datetime) -> bool:
    """Si el último evento de un enlace (``seen``) manda sobre uno más viejo (``at``).

    Manda si el atraso cabe en ``LINK_REORDER_WINDOW`` o si ``seen`` no está adelantado al
    reloj de reglas por más de esa ventana. Uno fechado en el futuro no congela el enlace
    (ADV-0011-06, -54), y uno real no lo tapa un reintento muy atrasado (V0011-02). Se
    comparan diferencias, no instantes corridos: cerca del año 1 o del 9999 sumar o restar
    la ventana desborda (revisión automática del PR #11).
    """
    return seen - at <= LINK_REORDER_WINDOW or seen - clock <= LINK_REORDER_WINDOW


def _connectivity(run: _Run) -> None:
    link = _str(run.event.payload, "link")
    seen = dict(run.state.link_seen)
    at = run.event.occurred_at
    if link in seen and at < seen[link] and _credible_link(seen[link], at, run.state.clock):
        # Llegó tarde y es más viejo que el último del mismo enlace (fuera de orden en
        # vivo, ADR-0017): no cambia nada.
        return
    seen.pop(link, None)
    kept = list(seen.items())[-(STATE_COLLECTION_LIMIT - 1) :]
    run.state = replace(run.state, link_seen=(*kept, (link, at)))
    lost = set(run.state.lost_links)
    if run.event.event_type == "connectivity.restored":
        lost.discard(link)
    else:
        lost.add(link)
    run.state = replace(run.state, lost_links=tuple(sorted(lost)))
    to = (ConnectivityState.ONLINE, ConnectivityState.DEGRADED, ConnectivityState.OFFLINE)[
        len(lost)
    ]
    run.set_dimension(Dimension.connectivity, to, "R-020", [run.event.event_id])


def _power(run: _Run) -> None:
    kind = run.event.event_type
    causes = [run.event.event_id]
    if kind == "power.main_restored":
        run.set_dimension(Dimension.power, PowerState.MAIN, "R-030", causes)
    elif kind == "power.low_battery":
        if run.state.power is PowerState.BACKUP:
            run.set_dimension(Dimension.power, PowerState.LOW_POWER, "R-030", causes)
    else:
        # La seguridad va antes que la energía en el orden de transiciones.
        _add_evidence(run, ("power",), "power_cut")
        _escalate(run, ("R-005", "power_cut") if run.unattended else None)
        if run.state.power is PowerState.MAIN:
            run.set_dimension(Dimension.power, PowerState.BACKUP, "R-030", causes)


def _door(run: _Run) -> None:
    sensor_id = _str(run.event.payload, "sensor_id")
    others = tuple(d for d in run.state.doors_open if d.sensor_id != sensor_id)
    stuck = run.state.sensor(sensor_id) is SensorStatus.STUCK
    if run.event.event_type == "door.closed":
        run.state = replace(run.state, doors_open=others)
        if stuck:
            _set_sensor(run, sensor_id, SensorStatus.OK)
            _update_health(run, "R-041", [run.event.event_id])
        _settle_door_overflow(run)
        return
    if stuck:
        return  # ADR-0010 regla 4: lecturas de un sensor en falla no cuentan.
    # Una apertura repetida no reinicia el tiempo abierto (R-040).
    opened = next(
        (d for d in run.state.doors_open if d.sensor_id == sensor_id),
        OpenDoor(sensor_id, run.t, run.event.event_id),
    )
    evicts = len(others) >= STATE_COLLECTION_LIMIT
    run.state = replace(run.state, doors_open=(*others[-(STATE_COLLECTION_LIMIT - 1) :], opened))
    if run.unattended:
        _add_evidence(run, ("door", sensor_id), "unauthorized_entry")
        _escalate(run, ("R-002", "unauthorized_entry"))
    if evicts and run.state.door_overflow is None:
        # Tope lleno: sale la puerta más vieja y la salud lo dice mientras siga lleno
        # (R-043). Una puerta que sale y vuelve entra con ``since`` nuevo (V2-0010-03).
        # Va después de la seguridad: orden de transiciones del plan §4.
        run.state = replace(run.state, door_overflow=run.event.event_id)
        _update_health(run, "R-043", [run.event.event_id])


def _tamper(run: _Run) -> None:
    payload = run.event.payload
    sensor_id = _str(payload, "sensor_id")
    if _str(payload, "kind") == "camera_occluded" and (
        run.state.sensor(sensor_id) is SensorStatus.MISSING
    ):
        return  # ADR-0010 regla 2: consecuencia de la pérdida de enlace de la cámara.
    # Un tamper agregado por el store resume a varios sensores: una clave por cada uno
    # (ADR-0010 regla 2, ADV-0010-55).
    aggregate = payload.get("aggregate")
    listed = aggregate.get("sensor_ids", ()) if isinstance(aggregate, Mapping) else ()
    if not isinstance(listed, list | tuple) or not all(isinstance(x, str) for x in listed):
        raise TypeError("payload.aggregate.sensor_ids debe ser una lista de textos")
    # Las lecturas de un sensor STUCK no cuentan (§4.4, ADR-0010 regla 4, ADV-0010-04).
    fresh = [
        s
        for s in dict.fromkeys([sensor_id, *listed])
        if run.state.sensor(s) is not SensorStatus.STUCK
    ]
    for sensor in fresh:
        _add_evidence(run, ("tamper", sensor), "tamper")
    if fresh:
        _escalate(run, None)


def _unconsumed_failures(state: GuardianState) -> tuple[IdentityFailure, ...]:
    """Fallos de identidad posteriores al que formó la última evidencia ``identity``."""
    failures = state.identity_failures
    last = max((n for n, f in enumerate(failures) if f.formed), default=-1)
    return failures[last + 1 :]


def _identity_failed(run: _Run) -> None:
    failure = IdentityFailure(run.event.event_id, _attempts(run.event.payload), run.t)
    failures = (*run.state.identity_failures[-(SOURCE_LIMIT - 1) :], failure)
    run.state = replace(run.state, identity_failures=failures)
    if sum(f.attempts for f in failures) >= run.config.identity_failed_threshold:
        failures = (*failures[:-1], replace(failure, formed=True))
        run.state = replace(run.state, identity_failures=failures)
        _add_evidence(run, ("identity",), "unauthorized_entry")
        _escalate(run, None)


def _panic(run: _Run) -> None:
    _add_evidence(run, ("panic", _str(run.event.payload, "input_id")), "panic")
    _escalate(run, ("R-001", "panic"))


def _motion(run: _Run) -> None:
    moving = run.event.payload.get("moving")
    if not isinstance(moving, bool):
        raise TypeError("payload.moving debe ser booleano")
    since = (run.state.moving_since or run.t) if moving else None
    run.state = replace(run.state, parked=not moving, moving_since=since)


def _identity_authenticated(run: _Run) -> None:
    until = saturating_add(run.t, timedelta(seconds=run.config.driver_session_s))
    session = DriverSession(_uuid(run.event.payload, "session_id"), until)
    run.state = replace(run.state, driver=session)


def _maintenance(run: _Run) -> None:
    payload = run.event.payload
    window_id = _uuid(payload, "window_id")
    others = tuple(w for w in run.state.maintenance if w.window_id != window_id)
    if run.event.event_type == "maintenance.window_closed":
        run.state = replace(run.state, maintenance=others)
        return
    hard = saturating_add(run.t, timedelta(seconds=run.config.maintenance_max_s))
    until = min(_utc(_str(payload, "expires_at")), hard)
    existing = next((w for w in run.state.maintenance if w.window_id == window_id), None)
    grants = _recent_grants(run)
    if existing is not None:
        # Reabrir la misma ventana no la alarga: el límite de 12 h se mide desde la
        # primera apertura (ADR-0010 regla 7, ADV-0010-53). Ya está contada en el tope.
        until = min(until, existing.until)
    elif (granted := next((g for g in grants if g.window_id == window_id), None)) is not None:
        # Ya se concedió y venció o salió por el tope: no se renueva (ADV-0010-53).
        until = min(until, granted.until)
    elif len(grants) < STATE_COLLECTION_LIMIT:
        # Tope acumulado: lo concedido en 24 h no pasa de ``maintenance_max_s``, también
        # para un ``window_id`` que el tope de 32 sacó del estado (V0010-04). Con 32
        # concesiones en 24 h no se concede otra (contar de más es la dirección segura).
        until = _cap_grant(grants, run.t, until, timedelta(seconds=run.config.maintenance_max_s))
        if until > run.t:
            grants = (*grants, MaintenanceGrant(window_id, run.t, until))
    else:
        until = run.t
    if until > run.t:
        others = (*others[-(STATE_COLLECTION_LIMIT - 1) :], MaintenanceWindow(window_id, until))
    run.state = replace(run.state, maintenance=others, maintenance_grants=grants)


_DAY = timedelta(hours=24)


def _overlap(start: datetime, until: datetime, a: datetime) -> timedelta:
    """Lo que ``[start, until)`` cae dentro del periodo ``[a, a + 24 h)``."""
    return max(min(until, saturating_add(a, _DAY)) - max(start, a), timedelta(0))


def _fits(
    grants: tuple[MaintenanceGrant, ...], t: datetime, until: datetime, limit: timedelta
) -> bool:
    # La suma de lo concedido en un periodo de 24 h es lineal por tramos en el inicio del
    # periodo: su máximo está en un quiebre (un extremo de una concesión, o ese extremo
    # menos 24 h). Solo cuentan los periodos que tocan la concesión nueva.
    spans = [(g.start, g.until) for g in grants] + [(t, until)]
    edges = {x for span in spans for x in span}
    # Antes de ``START_OF_TIME`` no hay instantes: un periodo que empezaría ahí cubre lo
    # mismo que el que empieza en ``START_OF_TIME``, así que saturar no pierde el máximo.
    floor = saturating_sub(t, _DAY)
    starts = {a for x in edges for a in (x, saturating_sub(x, _DAY)) if floor <= a < until}
    return all(sum((_overlap(s, u, a) for s, u in spans), timedelta(0)) <= limit for a in starts)


def _cap_grant(
    grants: tuple[MaintenanceGrant, ...], t: datetime, until: datetime, limit: timedelta
) -> datetime:
    """El mayor ``until`` (hasta el pedido) tal que en ningún periodo de 24 h la suma de lo
    concedido pasa de ``limit`` (SPRINT-03-PLAN §6.3, ADV-0011-07). Búsqueda binaria en
    microsegundos: la suma crece con ``until``."""
    if until <= t:
        return t
    low, high = 0, (until - t) // timedelta(microseconds=1)
    while low < high:
        mid = (low + high + 1) // 2
        if _fits(grants, t, t + timedelta(microseconds=mid), limit):
            low = mid
        else:
            high = mid - 1
    return t + timedelta(microseconds=low)


def _recent_grants(run: _Run) -> tuple[MaintenanceGrant, ...]:
    """Lo concedido que todavía cuenta: lo que termina después de ``t - 24 h``."""
    horizon = saturating_sub(run.t, _DAY)
    return tuple(g for g in run.state.maintenance_grants if g.until > horizon)


def _config(run: _Run) -> None:
    version = run.event.payload.get("config_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise TypeError("payload.config_version debe ser entero")
    run.state = replace(run.state, config_version=version)


def _camera(run: _Run) -> None:
    kept = run.state.associable[-(ASSOCIABLE_LIMIT - 1) :]
    run.state = replace(run.state, associable=(*kept, run.event.event_id))


def _tick(run: _Run) -> None:
    """``clock.tick``: solo mueve el reloj y aplica los vencimientos (ADR-0017)."""


def _damage(run: _Run) -> None:
    """R-042: un evento P0 en conflicto es evidencia de daño (ADR-0017 decisión 4)."""
    event_id = run.event.event_id
    kept = tuple(i for i in run.state.damage_event_ids if i != event_id)
    run.state = replace(run.state, damage_event_ids=(*kept[-(DAMAGE_LIMIT - 1) :], event_id))
    _update_health(run, "R-042", [event_id])


def _ignition(run: _Run) -> None:
    """Sin efecto en las reglas v1: "estacionado" sale del movimiento (SPRINT-03-PLAN §4.4)."""


_HANDLERS = {
    "door.opened": _door,
    "door.closed": _door,
    "identity.authenticated": _identity_authenticated,
    "identity.failed": _identity_failed,
    "panic.pressed": _panic,
    "tamper.detected": _tamper,
    "power.main_lost": _power,
    "power.main_restored": _power,
    "power.low_battery": _power,
    "connectivity.cellular_lost": _connectivity,
    "connectivity.gnss_lost": _connectivity,
    "connectivity.restored": _connectivity,
    "motion.changed": _motion,
    "ignition.changed": _ignition,
    "camera.person_detected": _camera,
    "incident.action": _action,
    "maintenance.window_opened": _maintenance,
    "maintenance.window_closed": _maintenance,
    "config.applied": _config,
    "clock.tick": _tick,
}


# Los tipos de entrada del schema (``INPUT_EVENT_TYPES`` de los contratos; un test los
# compara, el dominio no importa contratos).
INPUT_TYPES = frozenset(_HANDLERS)


def reduce(state: GuardianState, event: InputEvent, config: RuleConfig = DEFAULT_CONFIG) -> Step:
    """Un paso del reducer. Un tipo derivado no cambia nada; uno desconocido es
    ``ValueError`` (falla cerrada)."""
    if event.event_type in DERIVED_TYPES:
        return Step(state, ())
    handler = _HANDLERS.get(event.event_type)
    if handler is None:
        raise ValueError(f"tipo de evento desconocido: {event.event_type}")
    untrusted = event.conflict and event.event_type != "panic.pressed"
    if event.event_type in SIGNAL_TYPES or untrusted:
        # ADR-0010 regla 2: un evento de señal cambia solo la conectividad. No mueve el
        # reloj de reglas ni aplica vencimientos; los aplica el siguiente evento con su
        # propio instante (ADV-0010-57). Un P0 en conflicto que no es pánico tampoco: su
        # contenido, también su instante, no es confiable (ADV-0011-09).
        run = _Run(state, event, config)
    else:
        run = _Run(replace(state, clock=max(state.clock, event.occurred_at)), event, config)
        _expire(run)
    if event.conflict:
        # Un pánico en conflicto se aplica como pánico (decisión de ian, 2026-11-17); otro
        # P0 en conflicto no es confiable y solo cuenta como daño. Seguridad antes que salud.
        if event.event_type == "panic.pressed":
            handler(run)
        _damage(run)
    else:
        handler(run)
    return Step(run.state, tuple(run.decisions))


def next_deadline(state: GuardianState, config: RuleConfig = DEFAULT_CONFIG) -> datetime | None:
    """Primer instante en que un vencimiento produciría una decisión, o ``None``.

    Lo usa el edge vivo para escribir un ``clock.tick`` solo cuando hace falta (ADR-0017
    decisión 2): R-006 (``SUSPICIOUS`` cuando vence la última evidencia), R-040 (puerta
    abierta de un sensor ``OK`` con el vehículo en marcha) y R-009 (plazo de
    ``RECOVERY``)."""
    due: list[datetime] = []
    if state.security is SecurityState.SUSPICIOUS and state.evidence:
        window = timedelta(seconds=config.evidence_window_s)
        due.append(saturating_add(max(e.at for e in state.evidence), window))
    if state.moving_since is not None:
        limit = timedelta(seconds=config.door_stuck_after_s)
        due.extend(
            saturating_add(max(d.since, state.moving_since), limit)
            for d in state.doors_open
            if state.sensor(d.sensor_id) is SensorStatus.OK
        )
    if state.security is SecurityState.RECOVERY and state.recovery_since is not None:
        due.append(
            saturating_add(state.recovery_since, timedelta(seconds=config.recovery_timeout_s))
        )
    return min(due, default=None)


def fold(
    initial: GuardianState, events: Iterable[InputEvent], config: RuleConfig = DEFAULT_CONFIG
) -> tuple[GuardianState, tuple[Step, ...]]:
    """Reduce ``events`` en orden desde ``initial``."""
    state = initial
    steps: list[Step] = []
    for event in events:
        step = reduce(state, event, config)
        steps.append(step)
        state = step.state
    return state, tuple(steps)
