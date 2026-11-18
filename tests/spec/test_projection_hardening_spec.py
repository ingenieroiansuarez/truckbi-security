"""Especificación de la proyección viva después de la revisión adversarial del PR-0011.

Fuente: SPRINT-03-PLAN §6.4 y §6.5 (versión posterior a 9e98c9d) y ADR-0017 (decisiones 1
y 3, Consecuencias):

- Las marcas de conflicto se reducen después de `reduce_after`, la última fila que llegó
  antes que ellas; con `reduce_after = None` todavía no se reducen (ADV-0011-01). Las de
  antes de la migración 6 van al final del orden (ADV-0011-12).
- Derivados: uno ya está si la fila con su `event_id` es ese mismo derivado; si es otro
  evento se prueba `uuid5(NS_DERIVED, f"{id}:{k}")` (hasta 8) y `reasons` lo informa:
  `derived_id_taken` (`DEGRADED`) o `derived_id_exhausted` (`FAULT`); la reducción sigue
  (ADV-0011-04, -52).
- `sequence` de los derivados: la siguiente de lo que el edge escribió, no `next_sequence`;
  una ocupada se salta (ADV-0011-03, -51).
- `tick`: `False` también si el store rechaza el tic (ADV-0011-05); `event_id =
  uuid5(NS_TICK, f"{device}:{boot}:{sequence}")` o el siguiente candidato (ADV-0011-53).
- `steps`: los últimos `STEPS_KEPT` = 256 (ADV-0011-58). `health`: el peor entre
  `state.health`, `store_health` y `reasons`. Con la base vuelta atrás la proyección sigue
  reduciendo (`journal_rows`) y la salud es `FAULT` (ADV-0011-02).
- `IngestPipeline(..., edge=...)`: rechaza (`rejected_foreign`) un evento con el
  `device_id` del edge o de otro vehículo (ADV-0011-51, -59).
- `flood_evidence(store, owner)`: solo las ventanas cuyo primer evento agregado es del
  vehículo (`FloodWindow.vehicle`) (ADV-0011-59).
- ADR-0017, Consecuencias: el estado vivo es igual al de reducir `reduction_stream` del
  mismo store también con una ventana de inundación abierta; sus decisiones son
  provisionales y no se escriben (ADV-0011-10).
- §6.3: un P0 en conflicto que no es pánico no mueve el reloj de reglas (ADV-0011-09); un
  incidente nuevo no reusa un `incident_id` recordado (ADV-0011-57).

Las ambigüedades se marcan con `AMBIGÜEDAD S3B-NN` (lista en el informe del especificador).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid5

import pytest

from guardian_contracts import validate_event

pytestmark = pytest.mark.spec

FIXTURE_V5 = Path(__file__).resolve().parent / "fixtures" / "store_v5"
OWN = ("sim-tenant", "sim-vehicle-01")


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


@pytest.fixture
def store(lk: SimpleNamespace, db: Path) -> Iterator[Any]:
    with lk.open_store(db) as opened:
        yield opened


def _ids(events: Any) -> list[UUID]:
    return [e.event_id for e in events]


def _assert_valid_and_unique(lk: SimpleNamespace, store: Any) -> None:
    derived = lk.derived(store)
    assert len({e.event_id for e in derived}) == len(derived), "derivado repetido"
    for event in [*derived, *lk.ticks(store)]:
        assert validate_event(event.model_dump(mode="json")) == event


# ---------------------------------------------------------------------------
# reduce_after en el orden de reducción
# ---------------------------------------------------------------------------


def test_mark_waits_while_the_row_before_is_in_the_inbox(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store)
    feed = lk.feed()
    first = feed.ev("ignition.changed", 0, sequence=0)
    store.receive(first)
    panic = feed.ev("panic.pressed", 5, sequence=0)
    assert store.receive(panic).status == lk.store_module.ReceiptStatus.CONFLICT
    assert list(lk.projection.reduction_stream(store)) == []
    assert live.catch_up() == 0
    assert live.state.security == lk.rk.S.NORMAL
    lk.deliver(store)
    assert _ids(lk.projection.reduction_stream(store)) == [first.event_id, panic.event_id]
    assert live.catch_up() == 2
    assert live.state.security == lk.rk.S.INCIDENT
    assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store))


def test_panic_in_conflict_after_a_close_in_the_same_batch(lk: SimpleNamespace, store: Any) -> None:
    """ADV-0011-01: un pánico en conflicto que llega en el mismo lote después de un `close`
    se reduce después del `close`: abre `INCIDENT` y no queda absorbido por el cierre."""
    live = lk.project(store)
    feed = lk.feed()
    lk.deliver(store, feed.ev("panic.pressed", 5, sequence=0))
    live.catch_up()
    (incident,) = live.state.incidents
    close = feed.close(10, incident.incident_id)  # secuencia 1
    again = feed.ev("panic.pressed", 12, sequence=0, input_id="panic-b")
    receipts = store.receive_many([close, again])
    assert receipts[1].status == lk.store_module.ReceiptStatus.CONFLICT
    lk.deliver(store)
    live.catch_up()
    stream = _ids(lk.projection.reduction_stream(store))
    assert stream.index(close.event_id) < stream.index(again.event_id)
    assert live.state.security == lk.rk.S.INCIDENT
    assert live.state.health == lk.rk.H.DEGRADED
    assert any(e.causation_id == again.event_id for e in lk.derived(store))
    assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store))
    _assert_valid_and_unique(lk, store)


def test_mark_is_placed_when_the_row_before_goes_to_quarantine(
    lk: SimpleNamespace, db: Path, store: Any
) -> None:
    """§6.4: la fila que llegó antes va a la cuarentena; la marca se coloca igual."""
    live = lk.project(store)
    feed = lk.feed()
    a = feed.ev("ignition.changed", 0, sequence=0)
    lk.deliver(store, a)
    b = feed.ev("ignition.changed", 1, sequence=1)
    store.receive(b)
    panic = feed.ev("panic.pressed", 5, sequence=0)
    assert store.receive(panic).status == lk.store_module.ReceiptStatus.CONFLICT
    with sqlite3.connect(db) as con:
        con.execute(
            "UPDATE inbox SET raw_sha256 = ? WHERE event_id = ?", ("0" * 64, str(b.event_id))
        )
    lk.deliver(store)
    assert len(store.quarantined()) == 1
    assert _ids(lk.projection.reduction_stream(store)) == [a.event_id, panic.event_id]
    c = feed.ev("ignition.changed", 20, sequence=2)
    lk.deliver(store, c)
    assert _ids(lk.projection.reduction_stream(store)) == [a.event_id, panic.event_id, c.event_id]
    live.catch_up()
    assert live.state.security == lk.rk.S.INCIDENT
    assert live.health == lk.rk.H.DEGRADED  # cuarentena y R-042
    assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store))


def _copy_v5(target: Path) -> Path:
    target.mkdir(parents=True, mode=0o700)
    for name in ("journal.db", "journal.db.writer"):
        shutil.copyfile(FIXTURE_V5 / name, target / name)
        os.chmod(target / name, 0o600)
    return target / "journal.db"


def test_marks_from_before_migration_6_go_last_and_open_an_incident(
    lk: SimpleNamespace, tmp_path: Path
) -> None:
    """ADR-0017, Consecuencias (ADV-0011-12): un pánico en conflicto anterior a la
    migración 6 va al final del orden y abre un incidente al primer arranque."""
    path = _copy_v5(tmp_path / "data")
    with lk.open_store(path, 9) as migrated:
        stream = list(lk.projection.reduction_stream(migrated))
        rows = [e.event.event_id for e in migrated.journal_since()]
        marks = [m.event.event_id for m in migrated.p0_conflict_marks()]
        assert _ids(stream) == [*rows, *marks]
        assert [e.conflict for e in stream[-2:]] == [True, True]
        live = lk.project(migrated)
        assert live.state.security == lk.rk.S.INCIDENT
        assert live.state.health == lk.rk.H.DEGRADED
        assert [i.kind for i in live.state.incidents] == ["panic"]


# ---------------------------------------------------------------------------
# Derivados con el ID ocupado por otro evento
# ---------------------------------------------------------------------------


def _door_with_taken_ids(lk: SimpleNamespace, store: Any, taken: int) -> tuple[Any, UUID]:
    """Un `door.opened` cuyo derivado de índice 0 tiene el ID ocupado por eventos de otra
    fuente: el ID original y `taken - 1` candidatos `{id}:{k}` con `k` desde 0. El plan no
    fija qué decisión es la de índice 0, así que los tests no suponen su tipo."""
    door = lk.feed(5).ev("door.opened", 10)
    original = uuid5(lk.projection.NS_DERIVED, f"{door.event_id}:0")
    names = [original, *(uuid5(lk.projection.NS_DERIVED, f"{original}:{k}") for k in range(9))]
    squatter = lk.feed(6, device_id="sim-device-66")  # otra fuente, sin chocar secuencias
    squatters = [
        squatter.ev("connectivity.restored", 0, link="gnss", signal_dbm=-90, event_id=str(event_id))
        for event_id in names[:taken]
    ]
    lk.deliver(store, *squatters, door)
    return door, original


def test_derived_id_taken_uses_the_next_candidate(lk: SimpleNamespace, db: Path) -> None:
    """ADV-0011-04, -52: un evento ajeno con el `event_id` de un derivado no lo suprime: se
    usa el candidato siguiente y `reasons` da `derived_id_taken` (`DEGRADED`). AMBIGÜEDAD
    S3B-48: no se fija si `k` empieza en 0 o en 1."""
    start = lk.rk.initial(parked=True)
    with lk.open_store(db) as store:
        live = lk.project(store, start)
        door, original = _door_with_taken_ids(lk, store, 1)
        live.catch_up()
        assert live.state.security == lk.rk.S.ALERT
        assert live.state.health == lk.rk.H.HEALTHY
        assert "derived_id_taken" in live.reasons
        assert live.health == lk.rk.H.DEGRADED
        ns = lk.projection.NS_DERIVED
        candidates = {uuid5(ns, f"{original}:{k}") for k in range(9)}
        mine = [e for e in lk.derived(store) if e.causation_id == door.event_id]
        assert {e.event_type for e in mine} == {"security.state_changed", "incident.created"}
        assert original not in {e.event_id for e in mine}
        moved = [e for e in mine if e.event_id in candidates]
        assert len(moved) == 1
        assert moved[0].device_id == lk.edge_device
        plain = {uuid5(ns, f"{door.event_id}:{i}") for i in range(1, len(mine))}
        assert {e.event_id for e in mine if e not in moved} == plain
        _assert_valid_and_unique(lk, store)
        before = lk.wire(lk.journal(store))
    with lk.open_store(db, 2) as store:
        again = lk.project(store, start)
        again.catch_up()
        assert lk.wire(lk.journal(store)) == before  # el reinicio no reescribe nada
        assert again.state.security == lk.rk.S.ALERT


def test_derived_id_exhausted_is_fault_and_reduction_goes_on(
    lk: SimpleNamespace, store: Any
) -> None:
    """Con el ID original y todos los candidatos ocupados el derivado no se puede escribir:
    `derived_id_exhausted` (`FAULT`) y la reducción sigue."""
    live = lk.project(store, lk.rk.initial(parked=True))
    door, _ = _door_with_taken_ids(lk, store, 10)
    live.catch_up()
    assert live.state.security == lk.rk.S.ALERT
    assert "derived_id_exhausted" in live.reasons
    assert live.health == lk.rk.H.FAULT
    lk.deliver(store, lk.feed(7).ev("panic.pressed", 30))
    assert live.catch_up() == 1
    assert live.state.security == lk.rk.S.INCIDENT
    assert live.health == lk.rk.H.FAULT
    mine = [e for e in lk.derived(store) if e.causation_id == door.event_id]
    assert len(mine) == 1  # de los dos derivados de la puerta, uno no se pudo escribir


def test_reasons_are_own_reasons_only(lk: SimpleNamespace, db: Path) -> None:
    """`reasons` son los motivos propios: vacío sin problemas; el presupuesto del store no
    entra en `reasons` aunque sí en `health`."""
    from guardian_contracts import serialize_event
    from guardian_domain.retention import RetentionPolicy

    fill = lk.feed(9).ev("ignition.changed", 0)
    policy = RetentionPolicy(
        total_bytes=len(serialize_event(fill)) + 20_000,
        p0_reserve_bytes=20_000,
        critical_reserve_bytes=0,
    )
    with lk.open_store(db, policy=policy) as store:
        live = lk.project(store)
        assert tuple(live.reasons) == ()
        lk.deliver(store, fill)
        live.catch_up()
        assert isinstance(live.reasons, tuple)
        assert live.reasons == ()
        assert live.health == lk.rk.H.DEGRADED


# ---------------------------------------------------------------------------
# Secuencia de los derivados
# ---------------------------------------------------------------------------


def test_another_source_with_the_edge_device_and_max_sequence(
    lk: SimpleNamespace, store: Any
) -> None:
    """ADV-0011-03, -51: otra fuente declara el `device_id` del edge con la secuencia
    máxima; la secuencia de los derivados sale de lo que escribió el edge."""
    intruder = lk.feed(3, device_id=lk.edge_device)
    lk.deliver(store, intruder.ev("ignition.changed", 0, sequence=2**53 - 1))
    live = lk.project(store, lk.rk.initial(parked=True))
    door = lk.feed().ev("door.opened", 10)
    lk.deliver(store, door)
    live.catch_up()
    assert live.state.security == lk.rk.S.ALERT
    derived = lk.derived(store)
    assert {e.causation_id for e in derived} == {door.event_id}
    assert [e.sequence for e in derived] == list(range(len(derived)))
    assert "edge_sequence_exhausted" not in live.reasons
    assert live.health != lk.rk.H.FAULT
    _assert_valid_and_unique(lk, store)


def test_a_sequence_taken_by_another_source_is_skipped(lk: SimpleNamespace, store: Any) -> None:
    """Una secuencia del edge ocupada por otra fuente (`CONFLICT`) se salta."""
    intruder = lk.feed(3, device_id=lk.edge_device)
    lk.deliver(store, intruder.ev("ignition.changed", 0, sequence=0))
    live = lk.project(store, lk.rk.initial(parked=True))
    door = lk.feed().ev("door.opened", 10)
    lk.deliver(store, door)
    live.catch_up()
    derived = [e for e in lk.derived(store) if e.causation_id == door.event_id]
    assert {e.event_type for e in derived} == {"security.state_changed", "incident.created"}
    sequences = [e.sequence for e in derived]
    assert 0 not in sequences
    assert len(set(sequences)) == len(sequences)
    assert max(sequences) <= len(sequences)


# ---------------------------------------------------------------------------
# tick
# ---------------------------------------------------------------------------


def _suspicious(lk: SimpleNamespace, store: Any) -> Any:
    live = lk.project(store)
    lk.deliver(store, lk.feed().ev("tamper.detected", 100))
    live.catch_up()
    assert live.next_deadline() == lk.at(700)
    return live


def test_tick_event_id_formula(lk: SimpleNamespace, store: Any) -> None:
    """§6.5: `event_id = uuid5(NS_TICK, f"{device}:{boot}:{sequence}")`. AMBIGÜEDAD S3B-49:
    `NS_TICK` se importa de `guardian_edge.projection` (como S3B-12) y `boot` es el
    `boot_id` del edge en su forma canónica."""
    live = _suspicious(lk, store)
    assert live.tick(lk.at(700)) is True
    (tick,) = lk.ticks(store)
    ns = lk.projection.NS_TICK
    assert isinstance(ns, UUID)
    assert ns != lk.projection.NS_DERIVED
    assert tick.event_id == uuid5(ns, f"{lk.edge_device}:{lk.edge_boot}:{tick.sequence}")
    assert live.reasons == ()


def test_tick_id_taken_uses_another_candidate(lk: SimpleNamespace, store: Any) -> None:
    """ADV-0011-53: el ID del tic se puede calcular desde afuera; ocupado por otro evento,
    el tic sale con otro ID, vence el plazo y `reasons` da `derived_id_taken`."""
    live = _suspicious(lk, store)
    sequence = store.next_sequence(lk.edge_device)
    taken = uuid5(lk.projection.NS_TICK, f"{lk.edge_device}:{lk.edge_boot}:{sequence}")
    squatter = lk.feed(4, device_id="sim-device-66")
    lk.deliver(store, squatter.ev("ignition.changed", 200, event_id=str(taken)))
    assert store.event(taken) is not None
    live.catch_up()
    assert live.tick(lk.at(700)) is True
    (tick,) = lk.ticks(store)
    assert tick.event_id != taken
    assert tick.device_id == lk.edge_device
    assert live.state.security == lk.rk.S.NORMAL
    assert "derived_id_taken" in live.reasons
    assert live.health == lk.rk.H.DEGRADED
    assert live.next_deadline() is None
    _assert_valid_and_unique(lk, store)


def test_tick_is_false_when_the_store_refuses_it(lk: SimpleNamespace, db: Path) -> None:
    """ADV-0011-05: con el espacio de contexto (P1) lleno el store rechaza el `clock.tick`
    (`REFUSED`) y `tick` devuelve `False`; el plazo sigue pendiente."""
    from guardian_domain.retention import RetentionPolicy

    policy = RetentionPolicy(total_bytes=20_000, p0_reserve_bytes=10_000, critical_reserve_bytes=0)
    with lk.open_store(db, policy=policy) as store:
        live = _suspicious(lk, store)
        filler = lk.feed(8)
        refused = False
        for i in range(400):
            receipt = store.receive(filler.ev("ignition.changed", 101 + i / 1000))
            if receipt.status == lk.store_module.ReceiptStatus.REFUSED:
                refused = True
                break
        assert refused, "la política no llegó a rechazar un P1"
        lk.deliver(store)
        live.catch_up()
        assert live.next_deadline() == lk.at(700)
        before = store.journal_count()
        assert live.tick(lk.at(700)) is False
        assert lk.ticks(store) == []
        assert store.journal_count() == before
        assert live.state.security == lk.rk.S.SUSPICIOUS
        assert live.next_deadline() == lk.at(700)


# ---------------------------------------------------------------------------
# §6.3 en vivo: reloj de un P0 en conflicto e incident_id
# ---------------------------------------------------------------------------


def test_other_p0_in_conflict_keeps_the_clock_of_its_derived(
    lk: SimpleNamespace, store: Any
) -> None:
    """ADV-0011-09: el derivado de R-042 de un `tamper.detected` en conflicto fechado a los
    5000 s sale con el reloj de reglas anterior (100 s) y no vence la evidencia."""
    live = _suspicious(lk, store)
    late = lk.feed(2).ev("tamper.detected", 5000, sequence=0, sensor_id="tamper-z")
    assert store.receive(late).status == lk.store_module.ReceiptStatus.CONFLICT
    live.catch_up()
    assert live.state.security == lk.rk.S.SUSPICIOUS
    assert live.state.health == lk.rk.H.DEGRADED
    assert live.next_deadline() == lk.at(700)
    (health,) = [e for e in lk.derived(store) if e.causation_id == late.event_id]
    assert health.payload["rule_id"] == "R-042"
    assert lk.parse_utc(health.occurred_at) == lk.at(100)


def test_reused_event_id_of_a_closed_panic_opens_a_new_incident_live(
    lk: SimpleNamespace, store: Any
) -> None:
    """ADV-0011-57 en vivo: el pánico ya cerrado y un pánico en conflicto con su mismo
    `event_id` dan dos `incident.created` con `incident_id` distintos."""
    live = lk.project(store)
    feed = lk.feed()
    panic = feed.ev("panic.pressed", 10)
    lk.deliver(store, panic)
    live.catch_up()
    (incident,) = live.state.incidents
    lk.deliver(store, feed.close(20, incident.incident_id))
    lk.deliver(store, feed.ev("ignition.changed", 2000))
    live.catch_up()
    assert live.state.security == lk.rk.S.NORMAL
    reused = feed.ev("panic.pressed", 3600, sequence=99, event_id=str(panic.event_id))
    assert store.receive(reused).status == lk.store_module.ReceiptStatus.CONFLICT
    live.catch_up()
    assert live.state.security == lk.rk.S.INCIDENT
    created = [e for e in lk.derived(store) if e.event_type == "incident.created"]
    incident_ids = [e.payload["incident_id"] for e in created]
    assert len(incident_ids) == 2
    assert len(set(incident_ids)) == 2
    assert [str(i.incident_id) for i in live.state.incidents] == [incident_ids[1]]
    assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store))
    _assert_valid_and_unique(lk, store)


# ---------------------------------------------------------------------------
# steps acotado
# ---------------------------------------------------------------------------


def test_steps_keeps_the_last_256(lk: SimpleNamespace, store: Any) -> None:
    """ADV-0011-58: `steps` guarda los últimos `STEPS_KEPT` = 256; el replay da todos."""
    assert lk.projection.STEPS_KEPT == 256
    live = lk.project(store)
    feed = lk.feed()
    total = 300
    lk.deliver(store, *[feed.ev("ignition.changed", t) for t in range(total)])
    assert live.catch_up() == total
    assert len(live.steps) == 256
    stream = tuple(lk.projection.reduction_stream(store))
    _, replay_steps = lk.rk.run(stream)
    assert len(replay_steps) == total
    assert [lk.state_hash(s.state) for s in live.steps] == [
        lk.state_hash(s.state) for s in replay_steps[-256:]
    ]


# ---------------------------------------------------------------------------
# Base vuelta atrás
# ---------------------------------------------------------------------------


def _roll_back(lk: SimpleNamespace, db: Path, tmp_path: Path, start: Any) -> list[Any]:
    feed = lk.feed()
    kept = [feed.ev("ignition.changed", 0)]
    with lk.open_store(db) as first:
        lk.project(first, start)
        lk.deliver(first, *kept)
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    files = [p for p in db.parent.iterdir() if p.name.startswith(db.name) and p.suffix != ".writer"]
    saved = {p.name: shutil.copy2(p, snapshot / p.name) for p in files}
    with lk.open_store(db, 2) as second:
        lk.deliver(second, feed.ev("ignition.changed", 1))
    for p in db.parent.iterdir():
        if p.name.startswith(db.name) and p.suffix != ".writer":
            p.unlink()
    for name, copy in saved.items():
        shutil.copy2(copy, db.parent / name)
    return kept


def test_rolled_back_store_still_projects_with_fault(
    lk: SimpleNamespace, db: Path, tmp_path: Path
) -> None:
    """ADV-0011-02: con la base vuelta atrás la proyección arranca, reduce lo que hay y lo
    nuevo, y la salud es `FAULT`; un pánico nunca queda sin reducir."""
    start = lk.rk.initial()
    _roll_back(lk, db, tmp_path, start)
    with lk.open_store(db, 3) as store:
        assert store.rolled_back is True
        live = lk.project(store, start)
        assert len(live.steps) == 1
        assert live.health == lk.rk.H.FAULT
        lk.deliver(store, lk.feed(1).ev("panic.pressed", 50))
        assert live.catch_up() == 1
        assert live.state.security == lk.rk.S.INCIDENT
        assert live.health == lk.rk.H.FAULT
        created = [e for e in store.journal_rows() if e.event.event_type == "incident.created"]
        assert len(created) == 1


# ---------------------------------------------------------------------------
# Identidad: IngestPipeline con edge y flood_evidence con owner
# ---------------------------------------------------------------------------


def _wait_persisted(pipeline: Any, count: int) -> None:
    deadline = time.monotonic() + 20
    while pipeline.persisted < count and time.monotonic() < deadline:
        time.sleep(0.01)


def test_ingest_with_edge_rejects_foreign_events(lk: SimpleNamespace, store: Any) -> None:
    """ADV-0011-51, -59: con `edge`, un evento con el `device_id` del edge o de otro vehículo
    se rechaza (`rejected_foreign`) y no se persiste. AMBIGÜEDAD S3B-55: se fija que `offer`
    devuelve `False`, como con la cola llena, y que otro `tenant_id` también es otro
    vehículo."""
    from guardian_edge.ingest import IngestPipeline

    pipeline = IngestPipeline(store, capacity=10, batch_size=2, edge=lk.edge())
    pipeline.start()
    try:
        foreign = [
            lk.feed(1, device_id=lk.edge_device).ev("panic.pressed", 0),
            lk.feed(2, device_id="sim-device-02", vehicle_id="sim-vehicle-99").ev(
                "panic.pressed", 1
            ),
            lk.feed(3, device_id="sim-device-03", tenant_id="sim-tenant-99").ev("panic.pressed", 2),
        ]
        assert [pipeline.offer(e) for e in foreign] == [False, False, False]
        own = lk.feed().ev("panic.pressed", 3)
        assert pipeline.offer(own) is True
        _wait_persisted(pipeline, 1)
    finally:
        pipeline.stop()
    assert pipeline.rejected_foreign == 3
    assert pipeline.persisted == 1
    assert pipeline.rejected_full == 0
    assert store.inbox_pending() + store.journal_count() == 1
    for event in foreign:
        assert store.has_event(event.event_id) is False


def test_ingest_without_edge_keeps_accepting_any_device(lk: SimpleNamespace, store: Any) -> None:
    from guardian_edge.ingest import IngestPipeline

    pipeline = IngestPipeline(store, capacity=10, batch_size=2)
    pipeline.start()
    try:
        assert pipeline.offer(lk.feed(1, device_id=lk.edge_device).ev("panic.pressed", 0))
        _wait_persisted(pipeline, 1)
    finally:
        pipeline.stop()
    assert pipeline.rejected_foreign == 0
    assert pipeline.persisted == 1


def _full_policy(lk: SimpleNamespace) -> tuple[Any, Any]:
    """Política sin espacio general después del primer P1 (`fill`, del vehículo propio):
    un `tamper.detected` queda `AGGREGATED` sin fila (ADR-0012), como en
    `test_projection_spec.py`."""
    from guardian_contracts import serialize_event
    from guardian_domain.retention import RetentionPolicy

    fill = lk.feed(9).ev("ignition.changed", 0)
    policy = RetentionPolicy(
        total_bytes=len(serialize_event(fill)) + 20_000,
        p0_reserve_bytes=20_000,
        critical_reserve_bytes=0,
    )
    return policy, fill


def _flood(lk: SimpleNamespace, db: Path, feed: Any, sensors: int = 3) -> Any:
    policy, fill = _full_policy(lk)
    store = lk.open_store(db, policy=policy)
    lk.deliver(store, fill)  # fija el vehículo
    if feed.device_id == fill.device_id:
        feed.sequence = max(feed.sequence, fill.sequence + 1)
    for i in range(sensors):
        receipt = store.receive(feed.ev("tamper.detected", 5 + i, sensor_id=f"tamper-{i}"))
        assert receipt.status == lk.store_module.ReceiptStatus.AGGREGATED
    return store


def test_flood_evidence_of_another_vehicle_is_not_evidence(lk: SimpleNamespace, db: Path) -> None:
    """ADV-0011-59: una inundación de `tamper.detected` de otro vehículo no pone en alerta
    al del edge. AMBIGÜEDAD S3B-50: `owner` y `FloodWindow.vehicle` son
    `(tenant_id, vehicle_id)`."""
    other = ("sim-tenant-77", "sim-vehicle-77")
    # Mismo `device_id` que el relleno: un dispositivo nuevo sin espacio recibe `REFUSED`.
    feed = lk.feed(1, tenant_id=other[0], vehicle_id=other[1])
    with _flood(lk, db, feed) as store:
        (window,) = store.open_flood_windows()
        assert window.vehicle == other
        assert window.sensor_ids
        assert lk.projection.flood_evidence(store, OWN) == ()
        assert len(lk.projection.flood_evidence(store, other)) == len(window.sensor_ids)
        live = lk.project(store)
        assert live.state.security == lk.rk.S.NORMAL
        assert live.state.incidents == ()
        assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store))


def test_flood_evidence_of_the_own_vehicle(lk: SimpleNamespace, db: Path) -> None:
    with _flood(lk, db, lk.feed(1)) as store:
        (window,) = store.open_flood_windows()
        assert window.vehicle == OWN
        evidence = lk.projection.flood_evidence(store, OWN)
        assert sorted(dict(e.payload)["sensor_id"] for e in evidence) == sorted(window.sensor_ids)
        assert all(e.occurred_at == window.started_at for e in evidence)
        assert lk.projection.flood_evidence(store, ("sim-tenant-77", "sim-vehicle-77")) == ()


def test_live_equals_replay_with_an_open_flood_window_and_later_rows(
    lk: SimpleNamespace, tmp_path: Path
) -> None:
    """ADR-0017, Consecuencias (ADV-0011-10): con la ventana abierta y filas que llegan
    después, el estado vivo es igual al de reducir `reduction_stream` del mismo store, en
    cada lectura y tras un reinicio. Las decisiones de la evidencia provisional no se
    escriben."""
    db = tmp_path / "data" / "journal.db"
    start = lk.rk.initial(parked=True)
    feed = lk.feed(1)
    feed.sequence = 1  # después de la secuencia del relleno
    policy, fill = _full_policy(lk)
    with lk.open_store(db, policy=policy) as store:
        live = lk.project(store, start)
        lk.deliver(store, fill)
        live.catch_up()
        for i in range(3):
            receipt = store.receive(feed.ev("tamper.detected", 5 + i, sensor_id=f"tamper-{i}"))
            assert receipt.status == lk.store_module.ReceiptStatus.AGGREGATED
        assert store.open_flood_windows()
        live.catch_up()
        assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store, start))
        # Lo que no entra por el presupuesto también vale: se compara lo que hay.
        for event in (
            feed.ev("door.opened", 30),
            feed.ev("power.main_lost", 40),
            feed.ev("panic.pressed", 50),
        ):
            lk.deliver(store, event)
            live.catch_up()
            assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store, start))
        live.tick(lk.at(100_000))
        assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store, start))
        synthetic = {e.event_id for e in lk.projection.flood_evidence(store, OWN)}
        assert synthetic
        assert not {e.causation_id for e in lk.derived(store)} & synthetic
        live_hash = lk.state_hash(live.state)
        journal = lk.wire(lk.journal(store))
    with lk.open_store(db, 2, policy=policy) as store:
        again = lk.project(store, start)
        again.catch_up()
        assert lk.state_hash(again.state) == live_hash
        assert lk.wire(lk.journal(store)) == journal
