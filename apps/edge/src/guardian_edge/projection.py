"""Proyección viva del reducer sobre el store del edge (ADR-0017, SPRINT-03-PLAN §6.5).

Un solo orden de reducción (``reduction_stream``), igual en vivo y en replay:

1. las filas del journal en orden de commit (``position``);
2. cada P0 en conflicto justo después de la fila ``after_position`` (antes de la primera
   fila con una posición mayor);
3. al final, la evidencia viva de las ventanas de inundación abiertas de
   ``tamper.detected``.

Los derivados del journal no se reducen (el reducer no se alimenta de sus salidas) y un
evento de otro vehículo tampoco (ADV-0010-59).

``LiveProjection`` reduce los dos primeros tramos de forma incremental (el estado
*confirmado*) y escribe los derivados de cada paso en el store, con ``event_id``
determinista: un reinicio vuelve a reducir todo y escribe solo los que faltan. La
evidencia de las ventanas abiertas es provisional: se aplica sobre el estado confirmado
cada vez que se lee y sus decisiones no se escriben. Cuando la ventana se cierra, su
resumen entra al journal y el estado confirmado lo incluye. Así el estado vivo es siempre
el de reducir ``reduction_stream`` del mismo store.

Ningún derivado ni decisión es una orden al vehículo (INV-01): aquí no hay puerto de
salida.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid5

from guardian_adapters.sqlite_store import (
    ConflictMark,
    JournalEntry,
    ReceiptStatus,
    SqliteEventStore,
)
from guardian_contracts import GuardianEvent, validate_event
from guardian_contracts.events import DERIVED_EVENT_TYPES
from guardian_domain.reducer import (
    Decision,
    IncidentOpened,
    IncidentUpdated,
    InputEvent,
    SensorFaultDetected,
    StateChanged,
    Step,
    next_deadline,
    reduce,
)
from guardian_domain.rules import DEFAULT_CONFIG, RuleConfig
from guardian_domain.state import GuardianState, HealthState, SecurityState
from guardian_edge.reduction import to_input_event

__all__ = [
    "EDGE_SCHEMA_VERSION",
    "NS_DERIVED",
    "NS_FLOOD_EVIDENCE",
    "NS_TICK",
    "EdgeIdentity",
    "LiveProjection",
    "derived_events",
    "flood_evidence",
    "format_utc",
    "reduction_stream",
    "store_health",
]

# Namespaces fijos del proyecto (uuid5): mismo evento causa, mismo ID en cualquier replay.
NS_DERIVED = UUID("2b7e4f1c-9a3d-5e8b-a1c6-4d0f7b2e9c35")
NS_FLOOD_EVIDENCE = UUID("8c1a5d3e-2f7b-5a9c-b4e6-1d3f5a7c9e0b")
NS_TICK = UUID("5e9b2c7a-4d1f-5b3e-8a6c-0f2d4b6e8a1c")
# Versión del schema con la que el edge escribe lo suyo (``clock.tick`` exige 1.2).
EDGE_SCHEMA_VERSION = "1.2"
_TAMPER = "tamper.detected"
_TICK = "clock.tick"
_MAX_IDS = 256  # ``maxItems`` de las listas de IDs del schema
_HEALTH_ORDER = (HealthState.HEALTHY, HealthState.DEGRADED, HealthState.FAULT)


@dataclass(frozen=True, slots=True)
class EdgeIdentity:
    """Con qué identidad escribe el edge sus eventos (``source: edge``). ``device_id`` es
    el del propio edge, distinto del de los sensores: su secuencia es propia."""

    tenant_id: str
    vehicle_id: str
    device_id: str
    boot_id: UUID

    @property
    def vehicle(self) -> tuple[str, str]:
        return (self.tenant_id, self.vehicle_id)


def format_utc(at: datetime) -> str:
    """UTC con ``Z`` final, como exige el schema (microsegundos solo si los hay)."""
    return at.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _conflict_input(mark: ConflictMark) -> InputEvent:
    base = to_input_event(mark.event)
    return InputEvent(
        base.event_id,
        base.event_type,
        base.sequence,
        base.occurred_at,
        base.source,
        base.payload,
        conflict=True,
    )


def _reducible(event: GuardianEvent, owner: tuple[str, str] | None) -> bool:
    if event.event_type in DERIVED_EVENT_TYPES:
        return False
    return owner is None or (event.tenant_id, event.vehicle_id) == owner


# Marca interna: la fila se consume (avanza la posición) pero no se reduce.
_SKIPPED = InputEvent(UUID(int=1), "", 0, datetime(1970, 1, 1, tzinfo=UTC), "", {})


def _ordered(
    entries: Iterable[JournalEntry],
    marks: Iterable[ConflictMark],
    owner: tuple[str, str] | None,
) -> Iterator[tuple[int | None, int | None, InputEvent]]:
    """Filas y marcas en el orden único: ``(position, mark_id, evento)``. Una marca va antes
    de la primera fila con ``position > after_position``; las que quedan, al final."""
    pending = sorted(marks, key=lambda m: (m.after_position, m.mark_id))
    index = 0
    for entry in entries:
        while index < len(pending) and pending[index].after_position < entry.position:
            mark = pending[index]
            index += 1
            if _reducible(mark.event, owner):
                yield None, mark.mark_id, _conflict_input(mark)
        if _reducible(entry.event, owner):
            yield entry.position, None, to_input_event(entry.event)
        else:
            yield entry.position, None, _SKIPPED
    for mark in pending[index:]:
        if _reducible(mark.event, owner):
            yield None, mark.mark_id, _conflict_input(mark)


def flood_evidence(store: SqliteEventStore) -> tuple[InputEvent, ...]:
    """Evidencia viva de las ventanas abiertas de ``tamper.detected``: un evento sintético
    por sensor agregado, con ``event_id`` determinista sobre la ventana y el sensor y
    ``occurred_at`` el inicio de la ventana (ADV-0005-56)."""
    evidence: list[InputEvent] = []
    for window in store.open_flood_windows():
        if window.event_type != _TAMPER:
            continue
        started = window.started_at
        for sensor_id in window.sensor_ids:
            name = f"{window.reason}:{format_utc(started)}:{sensor_id}"
            evidence.append(
                InputEvent(
                    uuid5(NS_FLOOD_EVIDENCE, name),
                    _TAMPER,
                    0,
                    started,
                    "edge",
                    {"sensor_id": sensor_id, "kind": window.reason},
                )
            )
    return tuple(evidence)


def reduction_stream(
    store: SqliteEventStore, owner: tuple[str, str] | None = None
) -> Iterator[InputEvent]:
    """El orden único de reducción del store (ADR-0017 decisión 1).

    ``owner`` es el ``(tenant_id, vehicle_id)`` del edge; sin él, el del primer evento
    reducible (como ``reduce_journal``)."""
    marks = store.p0_conflict_marks()
    if owner is None:
        first = next((e.event for e in store.journal_since() if _is_input(e.event)), None)
        if first is None:
            first = next((m.event for m in marks), None)
        owner = None if first is None else (first.tenant_id, first.vehicle_id)
    for _, _, event in _ordered(store.journal_since(), marks, owner):
        if event is not _SKIPPED:
            yield event
    yield from flood_evidence(store)


def _is_input(event: GuardianEvent) -> bool:
    return event.event_type not in DERIVED_EVENT_TYPES


def store_health(store: SqliteEventStore) -> tuple[HealthState, tuple[str, ...]]:
    """Señales de daño del store (ADR-0017 decisión 5): nivel y motivos. No entran al
    estado del reducer ni a ``state_hash``."""
    evidence = store.p0_conflicts()
    reasons: list[str] = []
    if store.quarantined():
        reasons.append("quarantine")
    if evidence.damaged > 0:
        reasons.append("p0_damaged")
    if store.budget().degraded:
        reasons.append("budget")
    if evidence.rolled_back:
        return HealthState.FAULT, (*reasons, "rolled_back")
    return (HealthState.DEGRADED if reasons else HealthState.HEALTHY), tuple(reasons)


def _worst(*levels: HealthState) -> HealthState:
    return max(levels, key=_HEALTH_ORDER.index)


def _ids(ids: Iterable[UUID]) -> list[str]:
    return [str(i) for i in dict.fromkeys(ids)][:_MAX_IDS]


def _payload(decision: Decision, security: SecurityState) -> tuple[str, dict[str, Any]] | None:
    if isinstance(decision, StateChanged):
        return "security.state_changed", {
            "dimension": str(decision.dimension),
            "from_state": decision.from_state,
            "to_state": decision.to_state,
            "rule_id": decision.rule_id,
            "rule_version": decision.rule_version,
            "cause_event_ids": _ids(decision.cause_event_ids),
        }
    if isinstance(decision, IncidentOpened | IncidentUpdated):
        incident = decision.incident
        body: dict[str, Any] = {
            "incident_id": str(incident.incident_id),
            "kind": incident.kind,
            "severity": incident.severity,
            "status": str(incident.status),
            # Al abrirse, el nivel del incidente; en una actualización, el del vehículo
            # después del paso (un cierre deja RECOVERY o NORMAL, S3B-28).
            "security_state": str(
                incident.security_state if isinstance(decision, IncidentOpened) else security
            ),
            "source_event_ids": _ids(incident.source_event_ids),
        }
        if isinstance(decision, IncidentUpdated) and decision.action_event_id is not None:
            body["action_event_id"] = str(decision.action_event_id)
        else:
            body["rule_id"] = decision.rule_id
            body["rule_version"] = decision.rule_version
        kind = "incident.created" if isinstance(decision, IncidentOpened) else "incident.updated"
        return kind, body
    if isinstance(decision, SensorFaultDetected):
        return "device.sensor_fault", {"sensor_id": decision.sensor_id, "fault": decision.fault}
    return None  # ``ActionRejected`` no tiene tipo en el schema: queda solo en ``steps``.


_RESOLVED = (SecurityState.RECOVERY, SecurityState.NORMAL)


def _security_at_each(step: Step) -> list[SecurityState]:
    """Nivel de seguridad del vehículo en cada decisión del paso.

    Se recorre el paso con las transiciones de seguridad. Un cierre (``closed``) se informa
    con el nivel al que sale el vehículo: el de la próxima transición del paso si es
    RECOVERY o NORMAL, o RECOVERY. Así un cierre por R-009 seguido de un pánico en el
    mismo paso no se escribe con ``INCIDENT``, que el schema prohíbe (F-1)."""
    changes = [
        (n, d)
        for n, d in enumerate(step.decisions)
        if isinstance(d, StateChanged) and d.dimension == "security"
    ]
    current = SecurityState(changes[0][1].from_state) if changes else step.state.security
    levels: list[SecurityState] = []
    for index, decision in enumerate(step.decisions):
        if isinstance(decision, StateChanged) and decision.dimension == "security":
            current = SecurityState(decision.to_state)
        level = current
        if (
            isinstance(decision, IncidentUpdated)
            and str(decision.incident.status) == "closed"
            and level not in _RESOLVED
        ):
            later = (SecurityState(d.to_state) for n, d in changes if n > index)
            level = next((s for s in later if s in _RESOLVED), SecurityState.RECOVERY)
        levels.append(level)
    return levels


def derived_events(
    cause: InputEvent,
    step: Step,
    edge: EdgeIdentity,
    first_sequence: int,
    mark_id: int | None = None,
) -> tuple[GuardianEvent, ...]:
    """Los eventos del schema de las decisiones de ``step``, con ``event_id`` =
    ``uuid5(NS_DERIVED, f"{cause}:{i}")`` (``i``, índice de la decisión en el paso).

    Un P0 en conflicto puede reusar el ``event_id`` de una fila ya reducida
    (``event_id_reused``): sus derivados llevan además la marca,
    ``uuid5(NS_DERIVED, f"{cause}:conflict:{mark_id}:{i}")``, y no chocan (S3B-17)."""
    prefix = f"{cause.event_id}:" if mark_id is None else f"{cause.event_id}:conflict:{mark_id}:"
    out: list[GuardianEvent] = []
    security = _security_at_each(step)
    for index, decision in enumerate(step.decisions):
        mapped = _payload(decision, security[index])
        if mapped is None:
            continue
        event_type, payload = mapped
        correlation = (
            decision.incident.incident_id
            if isinstance(decision, IncidentOpened | IncidentUpdated)
            else None
        )
        envelope: dict[str, Any] = {
            "schema_version": EDGE_SCHEMA_VERSION,
            "event_id": str(uuid5(NS_DERIVED, f"{prefix}{index}")),
            "tenant_id": edge.tenant_id,
            "device_id": edge.device_id,
            "vehicle_id": edge.vehicle_id,
            "boot_id": str(edge.boot_id),
            "sequence": first_sequence + len(out),
            "occurred_at": format_utc(step.state.clock),
            "clock_uncertainty_ms": 0,
            "event_type": event_type,
            "source": "edge",
            "payload": payload,
            "causation_id": str(cause.event_id),
        }
        if correlation is not None:
            envelope["correlation_id"] = str(correlation)
        out.append(validate_event(envelope))
    return tuple(out)


@dataclass(slots=True)
class _Cursor:
    position: int = 0
    marks: set[int] = field(default_factory=set)


class LiveProjection:
    """El reducer sobre el store vivo del edge (ADR-0017)."""

    def __init__(
        self,
        store: SqliteEventStore,
        *,
        initial: GuardianState,
        edge: EdgeIdentity,
        config: RuleConfig = DEFAULT_CONFIG,
    ) -> None:
        self._store = store
        self._edge = edge
        self._config = config
        self._committed = initial
        self._steps: list[Step] = []
        self._cursor = _Cursor()
        # Derivados que el store no aceptó (sin espacio): se reintentan en cada ``catch_up``.
        self._unwritten: list[GuardianEvent] = []
        self._last_tick: GuardianEvent | None = None
        # Reinicio: reduce todo lo que ya hay y escribe solo los derivados que faltan.
        self.catch_up()

    # ---------- lectura ----------

    @property
    def committed_state(self) -> GuardianState:
        """Estado de reducir el journal y las marcas de conflicto (sin ventanas abiertas)."""
        return self._committed

    @property
    def state(self) -> GuardianState:
        """Estado vivo: el confirmado más la evidencia de las ventanas abiertas."""
        return self._with_overlay()[0]

    @property
    def steps(self) -> tuple[Step, ...]:
        """Pasos confirmados, en el orden de reducción."""
        return tuple(self._steps)

    @property
    def provisional_steps(self) -> tuple[Step, ...]:
        """Pasos de la evidencia de las ventanas abiertas (no se escriben en el journal)."""
        return self._with_overlay()[1]

    @property
    def unwritten(self) -> int:
        """Derivados pendientes de escribir porque el store no tenía espacio."""
        return len(self._unwritten)

    @property
    def health(self) -> HealthState:
        """La peor entre la salud del estado vivo y las señales del store."""
        return _worst(self.state.health, store_health(self._store)[0])

    def next_deadline(self) -> datetime | None:
        """Próximo plazo del estado confirmado (los tics se escriben en el journal)."""
        return next_deadline(self._committed, self._config)

    # ---------- reducción ----------

    def catch_up(self) -> int:
        """Reduce lo nuevo del orden de reducción y escribe sus derivados. Devuelve
        cuántos eventos redujo."""
        self._retry_unwritten()
        marks = [m for m in self._store.p0_conflict_marks() if m.mark_id not in self._cursor.marks]
        entries = self._store.journal_since(self._cursor.position)
        reduced = 0
        for position, mark_id, event in _ordered(entries, marks, self._edge.vehicle):
            if position is not None:
                self._cursor.position = position
            if mark_id is not None:
                self._cursor.marks.add(mark_id)
            if event is _SKIPPED:
                continue
            step = reduce(self._committed, event, self._config)
            self._committed = step.state
            self._steps.append(step)
            self._write(event, step, mark_id)
            reduced += 1
        return reduced

    def tick(self, now: datetime) -> bool:
        """Si el próximo plazo ya venció, escribe un ``clock.tick`` y reduce. Devuelve si
        escribió."""
        due = self.next_deadline()
        if due is None or due > now:
            return False
        sequence = self._store.next_sequence(self._edge.device_id)
        tick = validate_event(
            {
                "schema_version": EDGE_SCHEMA_VERSION,
                "event_id": str(
                    uuid5(NS_TICK, f"{self._edge.device_id}:{self._edge.boot_id}:{sequence}")
                ),
                "tenant_id": self._edge.tenant_id,
                "device_id": self._edge.device_id,
                "vehicle_id": self._edge.vehicle_id,
                "boot_id": str(self._edge.boot_id),
                "sequence": sequence,
                "occurred_at": format_utc(now),
                "clock_uncertainty_ms": 0,
                "event_type": _TICK,
                "source": "edge",
                "payload": {"due_at": format_utc(due)},
            }
        )
        self._store.receive(tick)
        self._store.process_inbox()
        self._last_tick = tick
        self.catch_up()
        return True

    @property
    def last_tick(self) -> GuardianEvent | None:
        """El último ``clock.tick`` que escribió esta proyección."""
        return self._last_tick

    # ---------- escritura de derivados ----------

    def _write(self, cause: InputEvent, step: Step, mark_id: int | None) -> None:
        events = derived_events(
            cause, step, self._edge, self._store.next_sequence(self._edge.device_id), mark_id
        )
        missing = [e for e in events if not self._store.has_event(e.event_id)]
        if not missing:
            return
        if len(missing) != len(events):
            # Una parte ya está (reintento tras un rechazo por espacio): se renumera lo que
            # falta para que la secuencia del edge siga sin huecos.
            missing = self._renumber(missing)
        self._store_derived(missing)

    def _renumber(self, events: list[GuardianEvent]) -> list[GuardianEvent]:
        first = self._store.next_sequence(self._edge.device_id)
        return [e.model_copy(update={"sequence": first + n}) for n, e in enumerate(events)]

    def _store_derived(self, events: list[GuardianEvent]) -> None:
        receipts = self._store.receive_many(events)
        self._store.process_inbox()
        refused = {r.event_id for r in receipts if r.status is ReceiptStatus.REFUSED}
        self._unwritten.extend(e for e in events if e.event_id in refused)

    def _retry_unwritten(self) -> None:
        if not self._unwritten:
            return
        pending = [e for e in self._unwritten if not self._store.has_event(e.event_id)]
        self._unwritten = []
        if pending:
            self._store_derived(self._renumber(pending))

    # ---------- evidencia provisional ----------

    def _with_overlay(self) -> tuple[GuardianState, tuple[Step, ...]]:
        # Se recalcula en cada lectura: las ventanas cambian con cada ``receive``.
        state = self._committed
        steps: list[Step] = []
        for event in flood_evidence(self._store):
            step = reduce(state, event, self._config)
            state = step.state
            steps.append(step)
        return state, tuple(steps)
