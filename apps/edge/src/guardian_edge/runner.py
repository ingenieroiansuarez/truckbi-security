"""Runner de escenarios (Sprints 1 a 3).

Carga un escenario validado, agenda sus eventos en un ``VirtualClock`` y los entrega
por la ``SimulatedSensorSource`` (acciones, configuración, mantenimiento e identidad,
por ``SimulatedPortInputs``, que comparte su sobre). Desde el Sprint 2 cada entrega pasa
por el journal real (``SqliteEventStore``: inbox y journal en SQLite WAL) y el runner
inyecta las fallas ``duplicate``, ``out_of_order``, ``crash_before_commit`` y
``crash_after_commit``. Repite el recorrido ``replays`` veces con estado y base nuevos y
compara el hash de la secuencia entregada y el del journal reproducido (G10).

Desde el Sprint 3 el journal reproducido pasa por el reducer desde ``initial`` y
``context`` y se evalúan las expectativas (``expect``, SPRINT-03-PLAN §4.5). G10 exige
además el mismo hash de estado final en todos los replays. Las expectativas que el schema
fija con ``const`` (cero órdenes al vehículo) se dan por cumplidas por construcción: el
reducer no tiene decisiones de actuación (INV-01 a). Siguen pendientes, y **nunca** se dan
por cumplidos, ``outbox_count`` y el conteo instrumentado del puerto de salida (Sprint 4)
y la falla ``clock_jump`` (Sprint 8). Con una nube (``cloud``), el recorrido además
sincroniza su outbox en el reloj virtual (SPRINT-04-PLAN §7.5); sin ella, ``expect.cloud``
queda pendiente. También se verifica el nivel journal de
S11 y S12: sin pérdidas, sin duplicados, replay en orden de secuencia e integridad.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import cast
from uuid import UUID

from guardian_adapters.simulated import (
    PORT_EVENT_TYPES,
    SIMULATION_IDENTITY,
    SimulatedPortInputs,
    SimulatedSensorSource,
)
from guardian_adapters.sqlite_store import (
    OutboxState,
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
    UnsafePath,
)
from guardian_contracts import (
    EXPECT_CONSTANTS,
    ContractViolation,
    GuardianEvent,
    Issue,
    Scenario,
    ScenarioEvent,
    serialize_event,
)
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_domain.reducer import (
    Decision,
    IncidentOpened,
    IncidentUpdated,
    StateChanged,
    Step,
    fold,
)
from guardian_domain.retention import RetentionPolicy
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    Incident,
    PowerState,
    SecurityState,
    state_hash,
)
from guardian_edge.cloud_link import DRAIN_LIMIT, CloudLink, CloudReport, FaultWindow
from guardian_edge.projection import EdgeIdentity, LiveProjection, reduction_stream
from guardian_edge.sync import Transport

__all__ = [
    "EDGE_DEVICE_ID",
    "EPOCH",
    "MAX_CLOUD_SECONDS",
    "PENDING_CLOUD",
    "PENDING_CONSTANTS",
    "PENDING_OUTBOX",
    "ExpectationResult",
    "JournalChecks",
    "RunReport",
    "TransitionRecord",
    "initial_state",
    "run_scenario",
    "sequence_hash",
]

EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
PENDING_OUTBOX = "expect.outbox_count: pendiente (Sprint 4, outbox)"
PENDING_CLOUD = "expect.cloud: pendiente (el recorrido no tiene nube)"
# Con nube, cada espera del cliente es un paso del reloj virtual: el recorrido se acota a los
# mismos 30 días que las ventanas de falla del schema.
MAX_CLOUD_SECONDS = 2_592_000
# Las expectativas que el contrato fija con ``const`` (hoy, 0 órdenes al vehículo) se
# cumplen por construcción: el reducer no tiene decisiones de actuación (INV-01 a). El
# conteo del puerto de salida instrumentado llega en el Sprint 4 (INV-01 b).
_CONSTANT_PENDING = (
    "por construcción (INV-01 a); el conteo del puerto de salida instrumentado queda "
    "pendiente (Sprint 4, INV-01 b)"
)
PENDING_CONSTANTS = tuple(
    f"expect.{name}: {value!r} {_CONSTANT_PENDING}" for name, value in EXPECT_CONSTANTS.items()
)
_FAULT_PENDING = "pendiente (Sprint 8, deriva de reloj)"
_PENDING_FAULTS = frozenset({"clock_jump"})
_MICROS = Decimal(1_000_000)
# El edge escribe sus derivados y sus tics con su propio dispositivo: su secuencia no se
# mezcla con la de los sensores simulados (ADR-0017).
EDGE_DEVICE_ID = "sim-edge-01"
# Tope de tics por hueco entre dos eventos del escenario: cada tic produce una decisión
# que quita su plazo, así que no se llega; si se llegara, es un error del reducer.
_MAX_TICKS_PER_GAP = 1024
_DB_NAME = "journal.sqlite3"


@dataclass(frozen=True, slots=True)
class JournalChecks:
    """Verificación del journal al final de un recorrido (S11 y S12, nivel journal)."""

    lost: int
    duplicated: int
    in_sequence_order: bool
    integrity_ok: bool
    conflicts: int = 0  # entregas con secuencia o ``event_id`` en conflicto (anomalías)

    @property
    def ok(self) -> bool:
        """Sin pérdidas, sin duplicados, sin conflictos, en orden e íntegro."""
        return (
            self.lost == 0
            and self.duplicated == 0
            and self.conflicts == 0
            and self.in_sequence_order
            and self.integrity_ok
        )


def _clean_checks() -> JournalChecks:
    return JournalChecks(0, 0, in_sequence_order=True, integrity_ok=True)


@dataclass(frozen=True, slots=True)
class TransitionRecord:
    """Un cambio de dimensión, con el ``at_seconds`` del evento del escenario que lo causó."""

    at_seconds: float | None
    dimension: str
    from_state: str
    to_state: str
    rule_id: str
    cause_event_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class ExpectationResult:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True, slots=True)
class RunReport:
    """Resultado de correr un escenario ``len(sequence_hashes)`` veces."""

    scenario_id: str
    delivered: tuple[GuardianEvent, ...]
    sequence_hashes: tuple[str, ...]
    deterministic: bool
    pending: tuple[str, ...]
    journal: tuple[GuardianEvent, ...] = ()
    journal_hashes: tuple[str, ...] = ()
    faults_applied: tuple[str, ...] = ()
    journal_checks: JournalChecks = field(default_factory=_clean_checks)
    final_state: GuardianState | None = None
    state_hashes: tuple[str, ...] = ()
    transitions: tuple[TransitionRecord, ...] = ()
    incidents: tuple[Incident, ...] = ()
    decisions: tuple[Decision, ...] = ()
    expectations: tuple[ExpectationResult, ...] = ()
    # Hash del estado vivo del primer recorrido (``LiveProjection``) y su salud con las
    # señales del store (ADR-0017). ``deterministic`` exige que cada estado vivo sea el de
    # su replay.
    live_state_hash: str = ""
    live_health: HealthState | None = None
    # La sincronización con la nube; ``None`` si el recorrido no tuvo nube.
    cloud: CloudReport | None = None

    @property
    def passed(self) -> bool:
        """Todas las expectativas evaluadas se cumplen."""
        return all(e.ok for e in self.expectations)


def sequence_hash(events: tuple[GuardianEvent, ...]) -> str:
    """SHA-256 de la secuencia entregada: JSON canónico de cada evento, uno por línea."""
    digest = hashlib.sha256()
    for event in events:
        digest.update(serialize_event(event))
        digest.update(b"\n")
    return digest.hexdigest()


def _offset(at_seconds: float) -> timedelta:
    # ``repr`` da el decimal más corto que reproduce el float: 0.1 -> 0.1 exacto.
    micros = int((Decimal(repr(at_seconds)) * _MICROS).to_integral_value())
    return timedelta(microseconds=micros)


class _SimulatedCrashError(Exception):
    """El proceso del edge "muere" en un punto de la transacción."""


@dataclass(slots=True)
class _CrashSwitch:
    """``fault_hook`` del store: mata la transacción una vez en el punto armado."""

    armed: str | None = None

    def __call__(self, point: str) -> None:
        if point == self.armed:
            self.armed = None
            raise _SimulatedCrashError(point)


@dataclass(slots=True)
class _Run:
    """Estado de un recorrido: store, fuentes y lo que la fuente recibió como ACK."""

    scenario: Scenario
    clock: VirtualClock[int]
    ids: DeterministicIdGenerator
    db: Path
    sensors: SimulatedSensorSource
    ports: SimulatedPortInputs
    store: SqliteEventStore
    crash: _CrashSwitch
    initial: GuardianState
    start: datetime
    projection: LiveProjection | None = None
    delivered: list[GuardianEvent] = field(default_factory=list)
    acked: set[UUID] = field(default_factory=set)
    # ACK de un evento contado en su ventana (ADR-0012): no está en el journal uno a uno.
    aggregated: set[UUID] = field(default_factory=set)
    conflicts: int = 0
    applied: list[str] = field(default_factory=list)
    # ``at_seconds`` del evento del escenario que produjo cada ``event_id``.
    at_seconds: dict[UUID, float] = field(default_factory=dict)
    live_state: GuardianState | None = None
    live_health: HealthState | None = None
    link: CloudLink | None = None

    def reboot(self) -> None:
        """Arranque nuevo del edge tras un crash, con ``boot_id`` nuevo. La proyección viva
        se reconstruye del store (ADR-0017 decisión 3)."""
        self.store = SqliteEventStore.open(
            self.db, boot_id=self.ids.next_uuid(), fault_hook=self.crash, clock=self.clock
        )
        if self.link is not None:
            self.link.attach(self.store)
        self.project()

    def sync_until(self, until: datetime) -> None:
        """Los intentos de subir el outbox que tocan hasta ``until`` (sin nube, ninguno)."""
        if self.link is not None:
            self.link.run_until(until)

    def project(self) -> None:
        """Proyección viva nueva sobre el store actual (arranque del edge)."""
        edge = EdgeIdentity(
            SIMULATION_IDENTITY.tenant_id,
            SIMULATION_IDENTITY.vehicle_id,
            EDGE_DEVICE_ID,
            self.store.boots()[-1],
        )
        self.projection = LiveProjection(self.store, initial=self.initial, edge=edge)

    def live(self) -> LiveProjection:
        if self.projection is None:  # pragma: no cover - ``_replay`` siempre proyecta
            raise RuntimeError("el edge no arrancó")
        return self.projection

    def tick_until(self, before: datetime) -> None:
        """Escribe un ``clock.tick`` en cada plazo vencido antes de ``before`` (ADR-0017
        decisión 2): sin eventos también vence lo que tiene plazo."""
        live = self.live()
        for _ in range(_MAX_TICKS_PER_GAP):
            due = live.next_deadline()
            if due is None or due >= before:
                return
            self.sync_until(due)
            if not live.tick(due):
                # El plazo ya venció: solo falla si el store no aceptó el tic (V0011-03).
                raise RuntimeError(f"el store no aceptó el clock.tick de {due.isoformat()}")
            tick = cast(GuardianEvent, live.last_tick)
            self.at_seconds[tick.event_id] = (due - self.start).total_seconds()
        raise RuntimeError("demasiados tics en un hueco: el reducer no quita sus plazos")

    def resume_source(self) -> None:
        """La fuente del arranque nuevo sigue la secuencia persistida. Se crea después de
        la re-entrega: el evento sin ACK conserva la secuencia que se le asignó."""
        boot_id = self.store.boots()[-1]
        self.sensors = SimulatedSensorSource(
            SIMULATION_IDENTITY,
            self.clock,
            self.ids,
            boot_id=boot_id,
            first_sequence=self.store.next_sequence(SIMULATION_IDENTITY.device_id),
        )
        self.ports = SimulatedPortInputs(self.sensors)

    def send(self, event: GuardianEvent) -> bool:
        """Una entrega a la fuente de verdad. ``False`` si el edge murió antes del ACK."""
        self.delivered.append(event)
        try:
            receipt = self.store.receive(event)
        except _SimulatedCrashError:
            self.reboot()
            return False
        self.store.process_inbox()
        self.live().catch_up()
        if receipt.status is ReceiptStatus.CONFLICT:
            self.conflicts += 1
        elif receipt.status is ReceiptStatus.AGGREGATED or (
            # La re-entrega de un agregado cuyo ACK se perdió (crash después del commit) es
            # ``DUPLICATE``: sigue contado en su resumen, no en el journal (ADV-0005-58).
            receipt.status is ReceiptStatus.DUPLICATE and self.store.is_aggregated(event.event_id)
        ):
            self.aggregated.add(receipt.event_id)
        elif receipt.status is not ReceiptStatus.REFUSED:
            self.acked.add(receipt.event_id)
        return True

    def deliver(self, event: GuardianEvent, spec: ScenarioEvent) -> None:
        if spec.fault in ("crash_before_commit", "crash_after_commit"):
            self.crash.armed = (
                "before_commit" if spec.fault == "crash_before_commit" else "after_commit"
            )
            self.applied.append(f"{spec.fault} en events[{spec.index}]")
            # La fuente no recibió ACK: vuelve a entregar el mismo evento al edge nuevo.
            while not self.send(event):
                pass
            self.resume_source()
            return
        self.send(event)
        if spec.fault == "duplicate":
            self.applied.append(f"duplicate en events[{spec.index}]")
            self.send(event)


def _emit(run: _Run, spec: ScenarioEvent) -> GuardianEvent:
    port = run.ports if spec.event_type in PORT_EVENT_TYPES else run.sensors
    try:
        return port.emit(spec.event_type, spec.payload, spec.source)
    except ContractViolation as exc:
        raise ContractViolation.single(
            f"$.events[{spec.index}]",
            "el evento armado no cumple el contrato: "
            + "; ".join(f"{i.path} {i.message}" for i in exc.issues),
        ) from None


def _schedule(scenario: Scenario, start: datetime) -> VirtualClock[int]:
    clock: VirtualClock[int] = VirtualClock(start)
    for event in scenario.events:
        try:
            clock.schedule_at(start + _offset(event.at_seconds), event.index)
        except OverflowError:
            raise ContractViolation.single(
                f"$.events[{event.index}].at_seconds", "fuera del rango de fechas soportado"
            ) from None
    return clock


def _deliver_all(run: _Run) -> None:
    held: list[tuple[GuardianEvent, ScenarioEvent]] = []
    while (due := run.clock.step()) is not None:
        run.tick_until(due.at)
        run.sync_until(due.at)
        spec = run.scenario.events[due.item]
        event = _emit(run, spec)
        run.at_seconds[event.event_id] = spec.at_seconds
        if spec.fault == "out_of_order":
            run.applied.append(f"out_of_order en events[{spec.index}]")
            held.append((event, spec))
            continue
        run.deliver(event, spec)
        # Cada evento retenido sale justo después del siguiente (SPRINT-02-PLAN §4.5): con
        # fallas seguidas en 0 y 1 el orden es [2, 1, 0] (ADV-0003-04).
        for late, late_spec in reversed(held):
            run.deliver(late, late_spec)
        held.clear()
    if held:
        raise ContractViolation(
            Issue(
                f"$.events[{spec.index}].fault",
                "out_of_order necesita un evento siguiente con el que intercambiarse",
            )
            for _, spec in held
        )


def _checks(run: _Run, journal: tuple[GuardianEvent, ...], integrity_ok: bool) -> JournalChecks:
    ids = [e.event_id for e in journal]
    keys = [(e.device_id, e.sequence) for e in journal]
    # Un ``AGGREGATED`` es un ACK: tiene que estar contado en algún resumen (ADV-0005-54).
    summarized = sum(_summary_count(e) for e in journal)
    return JournalChecks(
        lost=len(run.acked - run.aggregated - set(ids)) + max(0, len(run.aggregated) - summarized),
        duplicated=len(ids) - len(set(ids)),
        in_sequence_order=keys == sorted(keys) and len(keys) == len(set(keys)),
        integrity_ok=integrity_ok,
        conflicts=run.conflicts,
    )


def _summary_count(event: GuardianEvent) -> int:
    aggregate = event.payload.get("aggregate")
    return int(str(aggregate["count"])) if isinstance(aggregate, Mapping) else 0


@contextmanager
def _replay_dir(data_dir: Path | None, number: int) -> Iterator[Path]:
    if data_dir is None:
        with tempfile.TemporaryDirectory(prefix="guardian-run-") as tmp:
            yield Path(tmp)
        return
    # Siempre una base nueva, aunque se reutilice ``data_dir``: un directorio propio por
    # replay que no existía antes.
    root = Path(data_dir)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Con permisos para otros, alguien podría renombrar o reemplazar el directorio del
    # replay aunque este sea 0700 (ADV-0003-55).
    if root.stat().st_mode & 0o077:
        raise UnsafePath("el directorio de datos da acceso a grupo u otros (debe ser 0700)")
    yield Path(tempfile.mkdtemp(prefix=f"replay-{number}-", dir=root))


@dataclass(frozen=True, slots=True)
class _Replayed:
    """Lo que deja un recorrido: el journal reabierto y su reducción en el orden único."""

    run: _Run
    journal: tuple[GuardianEvent, ...]
    intact: bool
    final: GuardianState
    steps: tuple[Step, ...]
    cloud: CloudReport | None


_VEHICLE = (SIMULATION_IDENTITY.tenant_id, SIMULATION_IDENTITY.vehicle_id)


@dataclass(frozen=True, slots=True)
class _Cloud:
    """La nube de una corrida y lo que aceptó en todos sus recorridos."""

    transport: Transport
    accepted: Counter[UUID] = field(default_factory=Counter)


def _link(scenario: Scenario, start: datetime, store: SqliteEventStore, cloud: _Cloud) -> CloudLink:
    windows = [
        FaultWindow(
            f.kind, start + _offset(f.from_seconds), start + _offset(f.to_seconds), f.retry_after_s
        )
        for f in scenario.cloud_faults or ()
    ]
    return CloudLink(
        cloud.transport,
        windows,
        seed=scenario.seed,
        start=start,
        store=store,
        accepted=cloud.accepted,
    )


def _drain_deadline(scenario: Scenario, start: datetime) -> datetime:
    """Hasta cuándo se espera a que el outbox se vacíe: un tope tras el último evento o la
    última falla, para que una nube muerta se informe como ``lost`` y no como bucle."""
    ends = [e.at_seconds for e in scenario.events]
    ends.extend(f.to_seconds for f in scenario.cloud_faults or ())
    return start + _offset(max(ends)) + DRAIN_LIMIT


def _check_cloud_span(scenario: Scenario) -> None:
    for e in scenario.events:
        if e.at_seconds > MAX_CLOUD_SECONDS:
            raise ContractViolation.single(
                f"$.events[{e.index}].at_seconds", "con nube, el recorrido llega hasta 30 días"
            )


def _replay(scenario: Scenario, start: datetime, workdir: Path, cloud: _Cloud | None) -> _Replayed:
    clock = _schedule(scenario, start)
    ids = DeterministicIdGenerator(scenario.seed)
    sensors = SimulatedSensorSource(SIMULATION_IDENTITY, clock, ids)
    db = workdir / _DB_NAME
    crash = _CrashSwitch()
    store = SqliteEventStore.open(db, boot_id=sensors.boot_id, fault_hook=crash, clock=clock)
    run = _Run(
        scenario,
        clock,
        ids,
        db,
        sensors,
        SimulatedPortInputs(sensors),
        store,
        crash,
        initial_state(scenario, start),
        start,
        link=None if cloud is None else _link(scenario, start, store, cloud),
    )
    try:
        run.project()
        _deliver_all(run)
        # Las ventanas de inundación que siguen abiertas se cierran por vencimiento, como
        # en el edge vivo: su resumen entra al journal y el estado vivo ya no tiene
        # evidencia provisional (ADR-0017). Sin tics: el escenario termina en su último
        # evento.
        window = timedelta(seconds=RetentionPolicy().flood_window_s)
        run.sync_until(clock.now() + window)
        clock.advance(window)
        run.store.process_inbox()
        live = run.live()
        live.catch_up()
        run.live_state = live.state
        run.live_health = live.health
        if run.link is not None:
            run.link.run_until(_drain_deadline(scenario, start))
        outbox = run.store.outbox_state()
    finally:
        run.store.close()
    # Reabrir corre ``integrity_check`` y las migraciones: el journal que queda es el que
    # vería el edge al arrancar de nuevo.
    try:
        with SqliteEventStore.open(db, boot_id=ids.next_uuid(), clock=clock) as reopened:
            # Al arrancar, el store cierra las ventanas abiertas: sus resúmenes llegan al
            # journal como lo haría el edge (ADV-0005-54).
            reopened.process_inbox()
            journal = tuple(reopened.replay())
            # Un evento con ACK que fue a cuarentena no está en el journal: no es íntegro.
            intact = not reopened.quarantined()
            outbox = reopened.outbox_state()
            # El replay reduce el mismo orden que el edge vivo (ADR-0017 decisión 1).
            final, steps = fold(run.initial, reduction_stream(reopened, _VEHICLE))
    except StoreError:
        return _Replayed(run, (), False, run.initial, (), _cloud_report(run, outbox))
    return _Replayed(run, journal, intact, final, steps, _cloud_report(run, outbox))


def _cloud_report(run: _Run, outbox: OutboxState) -> CloudReport | None:
    return None if run.link is None else run.link.report(outbox)


def _pending(scenario: Scenario, cloud: CloudReport | None) -> tuple[str, ...]:
    faults = tuple(
        f"fault `{e.fault}` en events[{e.index}]: no inyectada, " + _FAULT_PENDING
        for e in scenario.events
        if e.fault in _PENDING_FAULTS
    )
    outbox = (PENDING_OUTBOX,) if "outbox_count" in scenario.expect else ()
    synced = (PENDING_CLOUD,) if "cloud" in scenario.expect and cloud is None else ()
    return (*outbox, *synced, *PENDING_CONSTANTS, *faults)


def initial_state(scenario: Scenario, start: datetime = EPOCH) -> GuardianState:
    """``initial`` y ``context`` del escenario como estado del dominio. Un estado que el
    reducer no puede representar es ``ContractViolation`` en ``$.initial``."""
    initial = scenario.initial
    context = scenario.context
    try:
        return GuardianState.initial(
            security=SecurityState(initial["security"]),
            connectivity=ConnectivityState(initial["connectivity"]),
            power=PowerState(initial["power"]),
            health=HealthState(initial["health"]),
            context=Context(
                parked=context["parked"],
                maintenance_window=context["maintenance_window"],
                driver_authenticated=context["driver_authenticated"],
            ),
            at=start,
        )
    except ValueError as exc:
        raise ContractViolation.single("$.initial", str(exc)) from None


def _transitions(run: _Run, steps: tuple[Step, ...]) -> tuple[TransitionRecord, ...]:
    records = []
    for step in steps:
        for d in step.decisions:
            if isinstance(d, StateChanged):
                # La primera causa es el evento reducido o la fuente que lo explica; el
                # ``at_seconds`` es el del último evento de entrada que lo disparó.
                at = run.at_seconds.get(d.cause_event_ids[-1])
                records.append(
                    TransitionRecord(
                        at, str(d.dimension), d.from_state, d.to_state, d.rule_id, d.cause_event_ids
                    )
                )
    return tuple(records)


def _incidents(steps: tuple[Step, ...]) -> tuple[Incident, ...]:
    """Cada incidente abierto en el recorrido, en su último estado (un ``closed`` ya no
    está en el estado final: sale de las decisiones)."""
    latest: dict[UUID, Incident] = {}
    for step in steps:
        for d in step.decisions:
            if isinstance(d, IncidentOpened | IncidentUpdated):
                latest[d.incident.incident_id] = d.incident
    return tuple(latest.values())


def _security_values(initial: GuardianState, steps: Sequence[Step]) -> tuple[str, ...]:
    """Todos los valores que tomó la seguridad, también los intermedios de un paso (R-009
    y luego R-001 en el mismo evento, ADV-0010-06)."""
    return (
        str(initial.security),
        *(
            str(d.to_state)
            for s in steps
            for d in s.decisions
            if isinstance(d, StateChanged) and d.dimension == "security"
        ),
    )


def _expectations(
    scenario: Scenario,
    seen: tuple[str, ...],
    final: GuardianState,
    transitions: tuple[TransitionRecord, ...],
    incidents: tuple[Incident, ...],
) -> tuple[ExpectationResult, ...]:
    expect = scenario.expect
    results = []
    actual_final = {
        "security": str(final.security),
        "connectivity": str(final.connectivity),
        "power": str(final.power),
        "health": str(final.health),
    }
    wrong = {k: actual_final[k] for k, v in expect["final"].items() if actual_final[k] != v}
    results.append(
        ExpectationResult("final", not wrong, f"distinto: {wrong}" if wrong else "igual")
    )
    hit = sorted(set(expect["security_never"]) & set(seen))
    results.append(
        ExpectationResult("security_never", not hit, f"pasó por {hit}" if hit else "nunca")
    )
    if "transitions" in expect:
        got = [
            {"dimension": t.dimension, "to": t.to_state, "at_seconds": t.at_seconds}
            for t in transitions
        ]
        want = [dict(t) for t in expect["transitions"]]
        ok = len(got) == len(want) and all(
            g["dimension"] == w["dimension"]
            and g["to"] == w["to"]
            and ("at_seconds" not in w or g["at_seconds"] == w["at_seconds"])
            for g, w in zip(got, want, strict=False)
        )
        results.append(ExpectationResult("transitions", ok, "iguales" if ok else f"reales: {got}"))
    expected = expect["incidents"]
    kinds = sorted({i.kind for i in incidents})
    ok = len(incidents) == expected["count"] and (
        "kinds" not in expected or kinds == sorted(expected["kinds"])
    )
    results.append(ExpectationResult("incidents", ok, f"{len(incidents)} abiertos, clases {kinds}"))
    # Fijadas por el contrato (``const``): se comparan con el valor del schema.
    results.extend(
        ExpectationResult(name, expect[name] == value, repr(value))
        for name, value in EXPECT_CONSTANTS.items()
    )
    return tuple(results)


def _cloud_expectation(
    scenario: Scenario, cloud: CloudReport | None
) -> tuple[ExpectationResult, ...]:
    """``expect.cloud``, solo si el recorrido tuvo nube: sin ella queda pendiente."""
    if cloud is None or "cloud" not in scenario.expect:
        return ()
    minimum = scenario.expect["cloud"].get("min_failed_attempts", 0)
    detail = (
        f"perdidos={cloud.lost}, duplicados={cloud.duplicated}, "
        f"intentos fallidos={cloud.failed_attempts} (mínimo {minimum})"
    )
    ok = cloud.clean and cloud.failed_attempts >= minimum
    return (ExpectationResult("cloud", ok, detail),)


def run_scenario(
    scenario: Scenario,
    replays: int = 3,
    start: datetime = EPOCH,
    data_dir: Path | None = None,
    cloud: Transport | None = None,
) -> RunReport:
    """Reproduce ``scenario`` ``replays`` veces, cada vez sobre una base nueva.

    Con ``cloud``, cada recorrido sube su outbox por ese transporte en el reloj virtual. El
    reporte trae un solo recorrido: el primero que perdió o duplicó algo o, si ninguno, el
    primero.
    """
    if isinstance(replays, bool) or not isinstance(replays, int) or replays < 1:
        raise ValueError("replays debe ser un entero >= 1")
    if cloud is not None:
        _check_cloud_span(scenario)
    initial = initial_state(scenario, start)
    shared = None if cloud is None else _Cloud(cloud)
    results = []
    for number in range(1, replays + 1):
        with _replay_dir(data_dir, number) as workdir:
            results.append(_replay(scenario, start, workdir, shared))
    head = results[0]
    first, journal, final, steps = head.run, head.journal, head.final, head.steps
    hashes = tuple(sequence_hash(tuple(r.run.delivered)) for r in results)
    journal_hashes = tuple(sequence_hash(r.journal) for r in results)
    checks = [_checks(r.run, r.journal, r.intact) for r in results]
    worst = next((c for c in checks if not c.ok), checks[0])
    links = [r.cloud for r in results]
    synced = next((c for c in links if c is not None and not c.clean), links[0])
    state_hashes = tuple(state_hash(r.final) for r in results)
    # El estado vivo de cada recorrido tiene que ser el de su replay (ADR-0017, INV-04).
    live_hashes = tuple(
        state_hash(r.run.live_state) if r.run.live_state is not None else "" for r in results
    )
    transitions = _transitions(first, steps)
    incidents = _incidents(steps)
    return RunReport(
        scenario_id=scenario.id,
        delivered=tuple(first.delivered),
        sequence_hashes=hashes,
        deterministic=len(set(hashes)) == 1
        and len(set(journal_hashes)) == 1
        and len(set(state_hashes)) == 1
        and live_hashes == state_hashes,
        pending=_pending(scenario, synced),
        journal=journal,
        journal_hashes=journal_hashes,
        faults_applied=tuple(first.applied),
        journal_checks=worst,
        final_state=final,
        state_hashes=state_hashes,
        transitions=transitions,
        incidents=incidents,
        decisions=tuple(d for s in steps for d in s.decisions),
        live_state_hash=live_hashes[0],
        live_health=first.live_health,
        cloud=synced,
        expectations=(
            *_expectations(
                scenario,
                _security_values(initial, steps),
                final,
                transitions,
                incidents,
            ),
            *_cloud_expectation(scenario, synced),
        ),
    )
