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

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid5

from guardian_adapters.sqlite_store import (
    ConflictMark,
    JournalCorrupted,
    JournalEntry,
    ReceiptStatus,
    SqliteEventStore,
)
from guardian_contracts import GuardianEvent, validate_event
from guardian_contracts.errors import ContractViolation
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
MAX_SEQUENCE = 9007199254740991  # ``maximum`` de ``sequence`` en el schema
# Un ``event_id`` determinista se puede calcular desde afuera y ocupar antes (ADV-0011-04,
# -52, -53): se prueban candidatos ``uuid5(ns, f"{base}:{k}")`` hasta uno libre.
_ID_ATTEMPTS = 8
# Una secuencia del edge ocupada por otra fuente se salta (ADV-0011-03, -51).
_SEQUENCE_ATTEMPTS = 64
# Pasos que la proyección guarda (los últimos): el replay da todos (ADV-0011-58).
STEPS_KEPT = 256
# Derivados pendientes que un ``catch_up`` junta antes de escribirlos (V2-0011-04).
PENDING_LIMIT = 256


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
    # Se cita con el ``event_id`` con que el P0 sale a la nube: si el suyo ya lo usa otra
    # fila, el incidente y sus derivados citan la copia que sí llega (ADV-0013-01/-54).
    base = to_input_event(mark.event)
    return InputEvent(
        mark.cited_id,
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
    de la primera fila con ``position > reduce_after``; las que quedan, al final. Una marca
    sin lugar todavía (``reduce_after`` es ``None``: lo que llegó antes que ella sigue en el
    inbox) no se reduce hasta tenerlo (ADV-0011-01)."""
    pending = sorted(
        (m for m in marks if m.reduce_after is not None),
        key=lambda m: (m.reduce_after, m.mark_id),
    )
    index = 0
    for entry in entries:
        while index < len(pending) and cast(int, pending[index].reduce_after) < entry.position:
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


def flood_evidence(
    store: SqliteEventStore, owner: tuple[str, str] | None = None
) -> tuple[InputEvent, ...]:
    """Evidencia viva de las ventanas abiertas de ``tamper.detected``: un evento sintético
    por sensor agregado, con ``event_id`` determinista sobre la ventana y el sensor y
    ``occurred_at`` el inicio de la ventana (ADV-0005-56).

    Con ``owner``, solo las ventanas cuyo resumen será de ese vehículo (el del primer evento
    agregado), igual que las filas del journal (ADV-0011-59)."""
    evidence: list[InputEvent] = []
    for window in store.open_flood_windows():
        if window.event_type != _TAMPER:
            continue
        if owner is not None and window.vehicle != owner:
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
        first = next((e.event for e in _journal(store) if _is_input(e.event)), None)
        if first is None:
            first = next((m.event for m in marks), None)
        owner = None if first is None else (first.tenant_id, first.vehicle_id)
    for _, _, event in _ordered(_journal(store), marks, owner):
        if event is not _SKIPPED:
            yield event
    yield from flood_evidence(store, owner)


def _journal(store: SqliteEventStore, position: int = 0) -> Iterator[JournalEntry]:
    # Con la base vuelta atrás se reduce lo que hay y la salud es ``FAULT`` (ADV-0011-02).
    if store.rolled_back:
        return store.journal_rows(position)
    return store.journal_since(position)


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
    return tuple(
        validate_event(e) for e in _derived_envelopes(cause, step, edge, first_sequence, mark_id)
    )


def _derived_envelopes(
    cause: InputEvent,
    step: Step,
    edge: EdgeIdentity,
    first_sequence: int,
    mark_id: int | None,
) -> list[dict[str, Any]]:
    prefix = f"{cause.event_id}:" if mark_id is None else f"{cause.event_id}:conflict:{mark_id}:"
    out: list[dict[str, Any]] = []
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
        out.append(envelope)
    return out


@dataclass(slots=True)
class _Cursor:
    position: int = 0
    marks: set[int] = field(default_factory=set)


_DERIVED_IDENTITY = ("device_id", "source", "event_type", "causation_id", "correlation_id")


def _same_derived(existing: dict[str, Any], expected: dict[str, Any]) -> bool:
    """¿La fila con ese ``event_id`` es el derivado esperado? No se comparan ``boot_id``
    ni ``sequence``: cambian con el arranque que lo escribió (ADV-0011-04). Se compara el
    JSON guardado (con su huella verificada) sin volver a validar el schema: el reinicio
    revisa cada derivado y la validación completa es lo que más cuesta."""
    if any(existing.get(k) != expected.get(k) for k in _DERIVED_IDENTITY):
        return False
    if existing.get("payload") != expected.get("payload"):
        return False
    return _instant(existing.get("occurred_at")) == _instant(expected.get("occurred_at"))


def _instant(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _candidate(namespace: UUID, base: UUID, attempt: int) -> UUID:
    return base if attempt == 0 else uuid5(namespace, f"{base}:{attempt}")


# Motivos de salud propios de la proyección (además de los del store).
_REASON_LEVEL = {
    "derived_id_taken": HealthState.DEGRADED,
    "derived_id_exhausted": HealthState.FAULT,
    "derived_invalid": HealthState.FAULT,
    "edge_sequence_exhausted": HealthState.FAULT,
    "catch_up_failed": HealthState.FAULT,
}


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
        self._steps: deque[Step] = deque(maxlen=STEPS_KEPT)
        self._cursor = _Cursor()
        # Derivados que el store no aceptó (sin espacio): se reintentan en cada ``catch_up``.
        self._unwritten = []
        # ``event_id`` de un candidato > 0 → su ID base (V4-0011-02): para volver a resolver
        # un pendiente desde la misma cadena de candidatos que el reinicio va a recorrer.
        self._bases: dict[UUID, UUID] = {}
        self._last_tick: GuardianEvent | None = None
        # Plazo de un tic ya escrito cuyo ``catch_up`` lanzó (V3-0011-04).
        self._tick_unreduced: datetime | None = None
        # Próxima secuencia del edge. Sale de lo que la proyección escribió o confirmó como
        # suyo, no de ``next_sequence``: otra fuente puede declarar el ``device_id`` del
        # edge (ADV-0011-03, -51).
        self._sequence = 0
        self._reasons: set[str] = set()
        self._initial = initial
        # Reinicio: reduce todo lo que ya hay y escribe solo los derivados que faltan.
        self._restarting = True
        # Un tic propio que quedó confirmado en el inbox antes de un corte ocupa su
        # secuencia, y su plazo no pide otro tic: ``tick()`` lo pasa al journal y lo reduce
        # (V5-0011-02).
        for event in store.inbox_of(edge.device_id):
            if self._note_own_tick(event):
                self._tick_unreduced = _instant(event.payload["due_at"])
        self.catch_up()
        self._restarting = False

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
        """Los últimos ``STEPS_KEPT`` pasos confirmados, en el orden de reducción."""
        return tuple(self._steps)

    @property
    def provisional_steps(self) -> tuple[Step, ...]:
        """Pasos de la evidencia de las ventanas abiertas (no se escriben en el journal)."""
        return self._with_overlay()[1]

    @property
    def _unwritten(self) -> list[GuardianEvent]:
        return self._pending

    @_unwritten.setter
    def _unwritten(self, events: list[GuardianEvent]) -> None:
        # La lista y el conjunto de sus ``event_id`` van juntos: ``_pend`` no recorre la
        # lista (V4-0011-03).
        self._pending = list(events)
        self._pending_ids = {e.event_id for e in self._pending}

    @property
    def unwritten(self) -> int:
        """Derivados pendientes de escribir porque el store no tenía espacio."""
        return len(self._unwritten)

    @property
    def reasons(self) -> tuple[str, ...]:
        """Motivos de salud propios de la proyección, ordenados (``derived_id_taken``,
        ``derived_id_exhausted``, ``derived_invalid``, ``edge_sequence_exhausted``,
        ``catch_up_failed``)."""
        return tuple(sorted(self._reasons))

    @property
    def health(self) -> HealthState:
        """La peor entre la salud del estado vivo, las señales del store y las de la
        proyección (un derivado que no se pudo escribir)."""
        own = (_REASON_LEVEL[r] for r in self._reasons)
        return _worst(self.state.health, store_health(self._store)[0], *own)

    def next_deadline(self) -> datetime | None:
        """Próximo plazo del estado confirmado (los tics se escriben en el journal)."""
        return next_deadline(self._committed, self._config)

    # ---------- reducción ----------

    def catch_up(self) -> int:
        """Reduce lo nuevo del orden de reducción y escribe sus derivados. Devuelve
        cuántos eventos redujo.

        Si algo lanza a mitad de camino (un error del store), el estado, el cursor y los
        pasos vuelven a como estaban, y también los derivados pendientes: el siguiente
        ``catch_up`` reduce el tramo de nuevo y escribe sus derivados, sin perderlos ni
        duplicarlos (V2-0011-03, V3-0011-01, -02). Mientras falle, la salud da ``FAULT``
        (``catch_up_failed``, V3-0011-03)."""
        committed, position, steps = self._committed, self._cursor.position, list(self._steps)
        marks, unwritten = set(self._cursor.marks), list(self._unwritten)
        try:
            self._retry_unwritten()
            reduced = self._reduce_new()
        except BaseException:
            self._committed, self._cursor.position, self._cursor.marks = committed, position, marks
            self._steps = deque(steps, maxlen=STEPS_KEPT)
            self._unwritten = unwritten
            self._reasons.add("catch_up_failed")
            raise
        self._reasons.discard("catch_up_failed")
        return reduced

    def _reduce_new(self) -> int:
        # Primero la última posición y después las marcas: una marca registrada después va
        # detrás de todo lo que se lee ahora, también en el replay (ADV-0011-56).
        last = self._store.last_position()
        marks = [
            m
            for m in self._store.p0_conflict_marks()
            if m.mark_id not in self._cursor.marks
            and m.reduce_after is not None
            and m.reduce_after <= last
        ]
        entries = self._bounded(_journal(self._store, self._cursor.position), last)
        reduced = 0
        # Los derivados que faltan se escriben en tandas de hasta ``PENDING_LIMIT``. Al
        # reiniciar se juntan hasta el final: así ``_sequence`` ya pasó por todos los
        # derivados y tics propios (los de pasos posteriores a uno que quedó sin escribir) y
        # no choca con ellos (V0011-01). Si al reiniciar faltan más, la primera pasada solo
        # reconoce lo propio y una segunda escribe en tandas (V2-0011-04).
        pending: list[GuardianEvent] = []
        overflow = False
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
            derived = self._derived(event, step, mark_id)
            reduced += 1
            if overflow:
                continue
            pending.extend(derived)
            if len(pending) >= PENDING_LIMIT:
                if self._restarting:
                    overflow, pending = True, []
                else:
                    self._store_derived(pending)
                    pending = []
        if overflow:
            self._committed, self._cursor = self._initial, _Cursor()
            self._steps.clear()
            self._restarting = False
            return self._reduce_new()
        self._store_derived(pending)
        return reduced

    def _bounded(self, entries: Iterator[JournalEntry], last: int) -> Iterator[JournalEntry]:
        for entry in entries:
            if entry.position > last:
                return
            self._note_own_tick(entry.event)
            yield entry

    def _note_own_tick(self, event: GuardianEvent) -> bool:
        # Un ``clock.tick`` que escribió el edge (en este arranque o en otro) ocupa su
        # secuencia: se reconoce por su ``event_id``. Devuelve si es uno propio.
        if event.event_type != _TICK or event.device_id != self._edge.device_id:
            return False
        base = _tick_id(event.device_id, event.boot_id, event.sequence)
        if any(event.event_id == _candidate(NS_TICK, base, k) for k in range(_ID_ATTEMPTS)):
            self._sequence = max(self._sequence, event.sequence + 1)
            return True
        return False

    def tick(self, now: datetime) -> bool:
        """Si el próximo plazo ya venció, escribe un ``clock.tick`` y reduce. Devuelve si
        escribió (``False`` también si el store no lo aceptó, ADV-0011-05)."""
        due = self.next_deadline()
        if due is None or due > now:
            return False
        if self._tick_unreduced == due:
            # Ya se escribió un tic por este plazo y lo que siguió lanzó: no se escribe otro,
            # solo se termina de pasar al journal y se reduce (V3-0011-04, V4-0011-01).
            self._store.process_inbox()
            self.catch_up()
            self._tick_unreduced = None
            if self.next_deadline() != due:
                return True
            # El tic que se tomó por propio no cumplió el plazo (uno ajeno con la fórmula del
            # ID, V6-0011-03): se escribe uno.
        for _ in range(_SEQUENCE_ATTEMPTS):
            sequence = self._sequence
            if sequence > MAX_SEQUENCE:
                break
            tick_id = self._free_tick_id(sequence)
            if tick_id is None:
                self._reasons.add("derived_id_exhausted")
                return False
            tick = validate_event(
                {
                    "schema_version": EDGE_SCHEMA_VERSION,
                    "event_id": str(tick_id),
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
            status = self._store.receive(tick).status
            if status is not ReceiptStatus.REFUSED:
                # El tic ya está en el store: lo que sigue puede lanzar (V4-0011-01).
                self._sequence = sequence + 1
                if status is not ReceiptStatus.CONFLICT:
                    self._last_tick = tick
                    self._tick_unreduced = due
            self._store.process_inbox()
            if status is ReceiptStatus.REFUSED:
                return False
            if status is ReceiptStatus.CONFLICT:
                continue  # la secuencia la ocupó otra fuente: se salta
            self.catch_up()
            self._tick_unreduced = None
            return True
        self._reasons.add("edge_sequence_exhausted")
        return False

    def _free_tick_id(self, sequence: int) -> UUID | None:
        base = _tick_id(self._edge.device_id, self._edge.boot_id, sequence)
        for attempt in range(_ID_ATTEMPTS):
            candidate = _candidate(NS_TICK, base, attempt)
            # ``present`` ve también el ID con que sale una marca del outbox (V8-0013-01).
            if not self._store.present([candidate]) and not self._store.is_aggregated(candidate):
                if attempt:
                    self._reasons.add("derived_id_taken")
                return candidate
        return None

    @property
    def last_tick(self) -> GuardianEvent | None:
        """El último ``clock.tick`` que escribió esta proyección."""
        return self._last_tick

    # ---------- escritura de derivados ----------

    def _derived(self, cause: InputEvent, step: Step, mark_id: int | None) -> list[GuardianEvent]:
        """Los derivados del paso que todavía no están en el journal, sin numerar."""
        if not step.decisions:
            return []
        envelopes = _derived_envelopes(cause, step, self._edge, 0, mark_id)
        missing = [e for e in (self._resolve(e) for e in envelopes) if e is not None]
        try:
            return [validate_event(e) for e in missing]
        except ContractViolation:
            # Un derivado que no cumple el contrato no detiene la reducción: la proyección
            # sigue y la salud lo informa (ADV-0011-03).
            self._reasons.add("derived_invalid")
            return []

    def _resolve(self, envelope: dict[str, Any]) -> dict[str, Any] | None:
        """El derivado con un ``event_id`` libre, o ``None`` si ya está escrito (una fila
        con ese ID que es este mismo derivado) o si todos los candidatos están ocupados.

        Se miran todos los candidatos antes de elegir uno libre: si el ocupante de uno
        anterior desapareció (recibo agregado que rotó, fila en cuarentena), el derivado ya
        escrito en uno posterior se reconoce y no se escribe otra vez (V6-0011-02)."""
        base = UUID(envelope["event_id"])
        base = self._bases.get(base, base)
        free: tuple[int, dict[str, Any]] | None = None
        ids = [_candidate(NS_DERIVED, base, attempt) for attempt in range(_ID_ATTEMPTS)]
        # El candidato 0 se lee siempre; los demás, solo si están (una lectura para todos).
        # El ID con que sale una marca del outbox está ocupado aunque no tenga fila
        # (V7-0013-01).
        rows, marks = self._store.occupied(ids)
        present = {ids[0], *rows}
        for attempt, candidate_id in enumerate(ids):
            candidate = {**envelope, "event_id": str(candidate_id)}
            try:
                existing = self._store.event_json(candidate_id) if candidate_id in present else None
            except JournalCorrupted:
                # Una fila dañada del inbox: ocupa el ID y no es este derivado;
                # ``process_inbox`` la aparta (V7-0011-01).
                continue
            if existing is not None and _same_derived(existing, candidate):
                # Es del edge (``_same_derived`` compara el ``device_id``).
                self._sequence = max(self._sequence, int(existing["sequence"]) + 1)
                if attempt:
                    self._reasons.add("derived_id_taken")
                return None
            # Un ID que ocupa un evento agregado no lo ve ``event_json`` (V5-0011-01).
            if (
                existing is None
                and free is None
                and candidate_id not in marks
                and not self._store.is_aggregated(candidate_id)
            ):
                free = (attempt, candidate)
        if free is None:
            self._reasons.add("derived_id_exhausted")
            return None
        attempt, candidate = free
        if attempt:
            self._reasons.add("derived_id_taken")
            self._bases[UUID(candidate["event_id"])] = base
        return candidate

    def _store_derived(self, events: list[GuardianEvent]) -> None:
        queue = list(events)
        attempts = 0
        while queue and attempts < _SEQUENCE_ATTEMPTS:
            attempts += 1
            if self._sequence + len(queue) - 1 > MAX_SEQUENCE:
                break
            numbered = [
                e.model_copy(update={"sequence": self._sequence + n}) for n, e in enumerate(queue)
            ]
            receipts = self._store.receive_many(numbered)
            self._store.process_inbox()
            queue = []
            for event, receipt in zip(numbered, receipts, strict=True):
                if receipt.status is ReceiptStatus.REFUSED:
                    self._pend(event)
                    continue
                # Aceptado, o su secuencia ya estaba ocupada: la siguiente va después.
                self._sequence = max(self._sequence, event.sequence + 1)
                if receipt.status is ReceiptStatus.CONFLICT:
                    again = self._again(event)
                    if again is not None:
                        queue.append(again)
                else:
                    self._bases.pop(event.event_id, None)
        if queue:
            # No se descartan: quedan pendientes como los que el store rechazó (V0011-01).
            self._reasons.add("edge_sequence_exhausted")
            for event in queue:
                self._pend(event)

    def _pend(self, event: GuardianEvent) -> None:
        # Un derivado pendiente una sola vez por ``event_id`` (V3-0011-02).
        if event.event_id not in self._pending_ids:
            self._pending_ids.add(event.event_id)
            self._pending.append(event)

    def _again(self, event: GuardianEvent) -> GuardianEvent | None:
        """Qué reintentar tras un ``CONFLICT``: nada si ese mismo derivado ya está escrito
        (V3-0011-02); con el candidato siguiente si otro evento ocupó su ``event_id``
        (V4-0011-02); igual si solo la secuencia estaba ocupada."""
        resolved = self._resolve(event.model_dump(mode="json", exclude_none=True))
        if resolved is None:
            return None
        return event.model_copy(update={"event_id": UUID(resolved["event_id"])})

    def _retry_unwritten(self) -> None:
        if not self._unwritten:
            return
        pending, self._unwritten = self._unwritten, []
        # Ya tenían un ``event_id`` libre; se vuelve a mirar por si entretanto se escribió.
        # Se reenvía el candidato que da ``_resolve``: si otro evento ocupó el ``event_id``
        # entretanto, el siguiente (V4-0011-02).
        self._store_derived([again for e in pending if (again := self._again(e)) is not None])

    # ---------- evidencia provisional ----------

    def _with_overlay(self) -> tuple[GuardianState, tuple[Step, ...]]:
        # Se recalcula en cada lectura: las ventanas cambian con cada ``receive``.
        state = self._committed
        steps: list[Step] = []
        for event in flood_evidence(self._store, self._edge.vehicle):
            step = reduce(state, event, self._config)
            state = step.state
            steps.append(step)
        return state, tuple(steps)


def _tick_id(device_id: str, boot_id: UUID, sequence: int) -> UUID:
    return uuid5(NS_TICK, f"{device_id}:{boot_id}:{sequence}")
