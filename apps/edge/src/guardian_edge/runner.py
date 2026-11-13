"""Runner de escenarios (Sprints 1 y 2).

Carga un escenario validado, agenda sus eventos en un ``VirtualClock`` y los entrega
por la ``SimulatedSensorSource`` (acciones, configuración, mantenimiento e identidad,
por ``SimulatedPortInputs``, que comparte su sobre). Desde el Sprint 2 cada entrega pasa
por el journal real (``SqliteEventStore``: inbox y journal en SQLite WAL) y el runner
inyecta las fallas ``duplicate``, ``out_of_order``, ``crash_before_commit`` y
``crash_after_commit``. Repite el recorrido ``replays`` veces con estado y base nuevos y
compara el hash de la secuencia entregada y el del journal reproducido (G10).

Todavía no hay reducer: las expectativas (``expect``), el estado inicial (``initial``),
el contexto (``context``) y la falla ``clock_jump`` se informan como pendientes y
**nunca** se dan por cumplidas. Lo que sí se verifica es el nivel journal de S11 y S12:
sin pérdidas, sin duplicados, replay en orden de secuencia e integridad.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from guardian_adapters.simulated import (
    PORT_EVENT_TYPES,
    SIMULATION_IDENTITY,
    SimulatedPortInputs,
    SimulatedSensorSource,
)
from guardian_adapters.sqlite_store import (
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
    UnsafePath,
)
from guardian_contracts import (
    ContractViolation,
    GuardianEvent,
    Issue,
    Scenario,
    ScenarioEvent,
    serialize_event,
)
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator

__all__ = [
    "EPOCH",
    "PENDING_CONTEXT",
    "PENDING_EXPECT",
    "PENDING_INITIAL",
    "JournalChecks",
    "RunReport",
    "run_scenario",
    "sequence_hash",
]

EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
PENDING_EXPECT = "expect: aserciones de estado pendientes (Sprint 3, reducer)"
PENDING_INITIAL = "initial: estado inicial no aplicado, pendiente (Sprint 3, reducer)"
PENDING_CONTEXT = "context: contexto no aplicado, pendiente (Sprint 3, reducer)"
_FAULT_PENDING = "pendiente (Sprint 8, deriva de reloj)"
_PENDING_FAULTS = frozenset({"clock_jump"})
_MICROS = Decimal(1_000_000)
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
    delivered: list[GuardianEvent] = field(default_factory=list)
    acked: set[UUID] = field(default_factory=set)
    # ACK de un evento contado en su ventana (ADR-0012): no está en el journal uno a uno.
    aggregated: set[UUID] = field(default_factory=set)
    conflicts: int = 0
    applied: list[str] = field(default_factory=list)

    def reboot(self) -> None:
        """Arranque nuevo del edge tras un crash, con ``boot_id`` nuevo."""
        self.store = SqliteEventStore.open(
            self.db, boot_id=self.ids.next_uuid(), fault_hook=self.crash, clock=self.clock
        )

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
        spec = run.scenario.events[due.item]
        event = _emit(run, spec)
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


def _replay(
    scenario: Scenario, start: datetime, workdir: Path
) -> tuple[_Run, tuple[GuardianEvent, ...], bool]:
    clock = _schedule(scenario, start)
    ids = DeterministicIdGenerator(scenario.seed)
    sensors = SimulatedSensorSource(SIMULATION_IDENTITY, clock, ids)
    db = workdir / _DB_NAME
    crash = _CrashSwitch()
    store = SqliteEventStore.open(db, boot_id=sensors.boot_id, fault_hook=crash, clock=clock)
    run = _Run(scenario, clock, ids, db, sensors, SimulatedPortInputs(sensors), store, crash)
    try:
        _deliver_all(run)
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
    except StoreError:
        return run, (), False
    return run, journal, intact


def _pending(scenario: Scenario) -> tuple[str, ...]:
    faults = tuple(
        f"fault `{e.fault}` en events[{e.index}]: no inyectada, " + _FAULT_PENDING
        for e in scenario.events
        if e.fault in _PENDING_FAULTS
    )
    # ``initial`` y ``context`` son obligatorios en el schema: siempre se informan.
    return (PENDING_EXPECT, PENDING_INITIAL, PENDING_CONTEXT, *faults)


def run_scenario(
    scenario: Scenario,
    replays: int = 3,
    start: datetime = EPOCH,
    data_dir: Path | None = None,
) -> RunReport:
    """Reproduce ``scenario`` ``replays`` veces, cada vez sobre una base nueva."""
    if isinstance(replays, bool) or not isinstance(replays, int) or replays < 1:
        raise ValueError("replays debe ser un entero >= 1")
    results = []
    for number in range(1, replays + 1):
        with _replay_dir(data_dir, number) as workdir:
            results.append(_replay(scenario, start, workdir))
    first, journal, _ = results[0]
    hashes = tuple(sequence_hash(tuple(r.delivered)) for r, _, _ in results)
    journal_hashes = tuple(sequence_hash(j) for _, j, _ in results)
    checks = [_checks(r, j, ok) for r, j, ok in results]
    worst = next((c for c in checks if not c.ok), checks[0])
    return RunReport(
        scenario_id=scenario.id,
        delivered=tuple(first.delivered),
        sequence_hashes=hashes,
        deterministic=len(set(hashes)) == 1 and len(set(journal_hashes)) == 1,
        pending=_pending(scenario),
        journal=journal,
        journal_hashes=journal_hashes,
        faults_applied=tuple(first.applied),
        journal_checks=worst,
    )
