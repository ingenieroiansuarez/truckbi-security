"""Pruebas del verificador 7 del PR #11 (Sprint 3, PR B), sobre ``e15511d``.

Dos grupos:

- Evidencia para los veredictos de V6-0011-01 a -03 y para lo revisado sin problema
  (pasan).
- Problemas nuevos (V7-0011-NN): ``xfail(strict=True)`` con el motivo. Cada uno falla por
  la aserción del defecto con ``--runxfail``. Solo ian puede declarar inválido un test.

La corrupción de una fila se simula escribiendo la tabla con la conexión del propio store
(lo que deja un byte cambiado en disco). Todo es sintético: identificadores, sensores y
dispositivos inventados.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid5

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import (
    JournalCorrupted,
    ReceiptStatus,
    SqliteEventStore,
)
from guardian_contracts import GuardianEvent, validate_event
from guardian_domain.reducer import fold
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge import projection
from guardian_edge.projection import (
    NS_DERIVED,
    EdgeIdentity,
    LiveProjection,
    format_utc,
    reduction_stream,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE_DEVICE = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_DEVICE, BOOT)
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b7")
EDGE_2 = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, OTHER_BOOT)
THIRD_BOOT = UUID("00000000-0000-4000-8000-0000000000c7")
EDGE_3 = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, THIRD_BOOT)


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _put(store: SqliteEventStore, *events: GuardianEvent) -> None:
    store.receive_many(list(events))
    store.process_inbox()


def _panic(sequence: int, eid: int) -> GuardianEvent:
    return make_event(
        sequence,
        eid=eid,
        device_id="sim-panic-01",
        event_type="panic.pressed",
        payload={"input_id": f"panic-{sequence % 3}", "mode": "silent"},
    )


def _tamper(sequence: int, eid: int, device_id: str = "sim-device-01") -> GuardianEvent:
    return make_event(
        sequence,
        eid=eid,
        device_id=device_id,
        event_type="tamper.detected",
        payload={"sensor_id": "s1", "kind": "enclosure_open"},
    )


def _squatter(sequence: int, eid: int, taken: UUID) -> GuardianEvent:
    """Un evento ajeno con un ``event_id`` elegido, de otro vehículo (no se reduce)."""
    return make_event(
        sequence,
        eid=eid,
        device_id="sim-other-01",
        source="sensor_board",
        event_type="door.opened",
        payload={"door": "cargo", "sensor_id": "door-x"},
    ).model_copy(update={"event_id": taken, "vehicle_id": "sim-vehicle-99"})


def _edge_rows(store: SqliteEventStore) -> list[GuardianEvent]:
    return [e.event for e in store.journal_since() if e.event.device_id == EDGE_DEVICE]


def _ticks(store: SqliteEventStore) -> list[GuardianEvent]:
    return [e for e in _edge_rows(store) if e.event_type == "clock.tick"]


def _created(store: SqliteEventStore, panic: GuardianEvent) -> list[GuardianEvent]:
    return [
        e
        for e in _edge_rows(store)
        if e.event_type == "incident.created" and e.causation_id == panic.event_id
    ]


def _own_anomalies(store: SqliteEventStore) -> list[str]:
    return [a.kind for a in store.anomalies() if a.device_id == EDGE_DEVICE]


def _replay(store: SqliteEventStore) -> GuardianState:
    state, _ = fold(_initial(), list(reduction_stream(store, (EDGE.tenant_id, EDGE.vehicle_id))))
    return state


def _created_id(panic: GuardianEvent) -> UUID:
    """``event_id`` base del ``incident.created`` de un pánico (decisión 0 del paso)."""
    return uuid5(NS_DERIVED, f"{panic.event_id}:0")


def _corrupt_inbox(store: SqliteEventStore, event_id: UUID) -> None:
    """Un byte cambiado en disco en la fila del inbox (la huella ya no coincide)."""
    store._live().execute(
        "UPDATE inbox SET raw_sha256 = ? WHERE event_id = ?", ("0" * 64, str(event_id))
    )


def _crash_after_tick(db: Path) -> datetime:
    armed = False

    def crash(point: str) -> None:
        if armed and point == "after_commit":
            raise KeyboardInterrupt(point)

    store = SqliteEventStore.open(db, boot_id=BOOT, fault_hook=crash)
    _put(store, _tamper(0, 1))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    due = live.next_deadline()
    assert due is not None
    armed = True
    with pytest.raises(KeyboardInterrupt):
        live.tick(due)
    return due


def _forged_tick(due: datetime, occurred_at: datetime, sequence: int = 7) -> GuardianEvent:
    forged_boot = UUID("00000000-0000-4000-8000-0000000000ef")
    return validate_event(
        {
            "schema_version": "1.2",
            "event_id": str(projection._tick_id(EDGE_DEVICE, forged_boot, sequence)),
            "tenant_id": EDGE.tenant_id,
            "device_id": EDGE_DEVICE,
            "vehicle_id": EDGE.vehicle_id,
            "boot_id": str(forged_boot),
            "sequence": sequence,
            "occurred_at": format_utc(occurred_at),
            "clock_uncertainty_ms": 0,
            "event_type": "clock.tick",
            "source": "edge",
            "payload": {"due_at": format_utc(due)},
        }
    )


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- evidencia: V6-0011-01


def test_verif7_v6_01_damaged_own_tick_is_not_written_twice(db: Path) -> None:
    """V6-0011-01 sin reabrir V5-0011-02: el tic propio que quedó en el inbox y se dañó
    se salta en ``inbox_of``; ``process_inbox`` lo aparta y el edge escribe uno solo. En el
    journal queda exactamente un tic, la fila dañada en cuarentena y vivo = replay."""
    due = _crash_after_tick(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        (tick,) = [r[0] for r in store._live().execute("SELECT event_id FROM inbox")]
        _corrupt_inbox(store, UUID(tick))
    with SqliteEventStore.open(db, boot_id=THIRD_BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE_3)
        assert live._tick_unreduced is None
        assert live.tick(due) is True
        assert len(store.quarantined()) == 1
        assert len(_ticks(store)) == 1
        assert live.next_deadline() != due
        assert live.state == _replay(store)


def test_verif7_v6_01_inbox_of_skips_only_the_damaged_row(store: SqliteEventStore) -> None:
    """``inbox_of`` salta la fila dañada y sigue con las de detrás (no corta en la primera)."""
    rows = [make_event(s, eid=500 + s, device_id=EDGE_DEVICE, source="teltonika") for s in range(3)]
    store.receive_many(rows)
    _corrupt_inbox(store, rows[0].event_id)
    assert [e.event_id for e in store.inbox_of(EDGE_DEVICE)] == [
        rows[1].event_id,
        rows[2].event_id,
    ]


# ---------------------------------------------------------------- evidencia: V6-0011-02


def test_verif7_v6_02_forged_copy_from_another_device_is_not_taken(tmp_path: Path) -> None:
    """``_resolve`` ahora mira los 8 candidatos: una copia del derivado en un candidato
    posterior, con otro ``device_id``, no se toma por escrita (``_same_derived`` compara el
    dispositivo). El derivado va al candidato 0."""
    panic = _panic(0, 1)
    with SqliteEventStore.open(tmp_path / "a.sqlite3", boot_id=BOOT) as scratch:
        _put(scratch, panic)
        LiveProjection(scratch, initial=_initial(), edge=EDGE)
        (expected,) = _created(scratch, panic)
    copy = expected.model_dump(mode="json", exclude_none=True)
    copy.update(
        {
            "event_id": str(uuid5(NS_DERIVED, f"{_created_id(panic)}:3")),
            "device_id": "sim-forger-01",
            "vehicle_id": "sim-vehicle-99",
            "sequence": 0,
        }
    )
    with SqliteEventStore.open(tmp_path / "b.sqlite3", boot_id=BOOT) as store:
        _put(store, validate_event(copy))
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        _put(store, panic)
        live.catch_up()
        (created,) = _created(store, panic)
        assert created.event_id == _created_id(panic)
        assert live.reasons == ()
        assert live.state == _replay(store)


def test_verif7_v6_02_restart_does_not_rewrite_any_candidate(store: SqliteEventStore) -> None:
    """Con el derivado en el candidato 2 (0 y 1 ocupados) y los dos ocupantes borrados,
    una proyección nueva lo reconoce: ninguna fila nueva del edge, la misma ``_sequence``.
    (Se borra sin reabrir: al reabrir, el store detecta la cadena rota.)"""
    panic = _panic(0, 1)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    c0 = _created_id(panic)
    c1 = uuid5(NS_DERIVED, f"{c0}:1")
    _put(store, _squatter(0, 50, c0), _squatter(1, 51, c1))
    _put(store, panic)
    live.catch_up()
    (created,) = _created(store, panic)
    assert created.event_id == uuid5(NS_DERIVED, f"{c0}:2")
    rows, sequence = len(_edge_rows(store)), live._sequence
    for gone in (c0, c1):
        store._live().execute("DELETE FROM journal WHERE event_id = ?", (str(gone),))
    again = LiveProjection(store, initial=_initial(), edge=EDGE_2)
    assert len(_edge_rows(store)) == rows
    assert len(_created(store, panic)) == 1
    assert again._sequence == sequence
    assert again.reasons == ("derived_id_taken",)


# ---------------------------------------------------------------- evidencia: V6-0011-03


def test_verif7_v6_03_late_forged_tick_then_one_edge_tick(store: SqliteEventStore) -> None:
    """V6-0011-03: tras el tic ajeno (``occurred_at`` anterior al plazo) el primer
    ``tick()`` escribe uno propio con la secuencia siguiente a la del ajeno; el segundo
    ``tick()`` en el mismo instante no escribe otro (sin bucle ni tic doble)."""
    _put(store, _tamper(0, 1))
    due = LiveProjection(store, initial=_initial(), edge=EDGE).next_deadline()
    assert due is not None
    forged = _forged_tick(due, T0)
    assert store.receive(forged).status is ReceiptStatus.ACCEPTED
    live = LiveProjection(store, initial=_initial(), edge=EDGE_2)
    assert live.tick(due) is True
    ticks = _ticks(store)
    assert ticks[0].event_id == forged.event_id
    assert len(ticks) == 2
    assert ticks[1].sequence == forged.sequence + 1
    assert live.next_deadline() != due
    assert live.tick(due) is False
    assert len(_ticks(store)) == 2
    assert live.state == _replay(store)


def test_verif7_v6_03_legit_restart_branch_writes_one_tick(db: Path) -> None:
    """El camino legítimo de V5-0011-02 con la rama nueva: el tic propio del inbox cumple
    el plazo, ``tick()`` da ``True`` sin escribir otro y un segundo ``tick()`` en el mismo
    instante da ``False``."""
    due = _crash_after_tick(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE_2)
        assert live._tick_unreduced == due
        assert live.tick(due + timedelta(seconds=1)) is True
        assert live.tick(due + timedelta(seconds=1)) is False
        assert len(_ticks(store)) == 1
        assert _own_anomalies(store) == []


# ---------------------------------------------------------------- V7-0011-01


def _panic_with_damaged_later_squatter(db: Path) -> GuardianEvent:
    """El pánico en el journal sin sus derivados (corte entre el commit del pánico y la
    escritura de los derivados, L4), y un ocupante ajeno del candidato 1 de su
    ``incident.created`` que quedó en el inbox y se dañó en disco."""
    panic = _panic(0, 1)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _put(store, panic)
        later = uuid5(NS_DERIVED, f"{_created_id(panic)}:1")
        assert store.receive(_squatter(0, 50, later)).status is ReceiptStatus.ACCEPTED
        _corrupt_inbox(store, later)
    return panic


@pytest.mark.xfail(
    strict=True,
    reason="V7-0011-01: desde e15511d, _resolve lee con event_json todos los candidatos "
    "presentes (no solo hasta el primero libre). Una fila del inbox con el event_id de un "
    "candidato posterior que no coincide con su huella hace que event_json lance "
    "JournalCorrupted aunque el candidato 0 esté libre; en el constructor de "
    "LiveProjection eso impide construir la proyección en cada arranque (la variante de "
    "V6-0011-01 que no pasa por inbox_of). Con 3bc88be el derivado va al candidato 0 y la "
    "fila va a cuarentena",
)
def test_v7_0011_01_damaged_squatter_on_a_later_candidate_stops_the_projection(
    db: Path,
) -> None:
    panic = _panic_with_damaged_later_squatter(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        try:
            live = LiveProjection(store, initial=_initial(), edge=EDGE_2)
        except JournalCorrupted as exc:
            pytest.fail(f"la proyección no se pudo construir: JournalCorrupted({exc})")
        (created,) = _created(store, panic)
        assert created.event_id == _created_id(panic)
        assert len(store.quarantined()) == 1
        assert live.state == _replay(store)


@pytest.mark.xfail(
    strict=True,
    reason="V7-0011-01, en vivo: el mismo ocupante dañado en el inbox hace lanzar el "
    "catch_up (catch_up_failed, FAULT) y el derivado del pánico no se escribe hasta que "
    "otro camino pase el inbox; con 3bc88be se escribe en el candidato 0 en el mismo "
    "catch_up",
)
def test_v7_0011_01_live_catch_up_fails_on_a_damaged_later_candidate(db: Path) -> None:
    panic = _panic(0, 1)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        later = uuid5(NS_DERIVED, f"{_created_id(panic)}:1")
        store.receive(panic)
        store.receive(_squatter(0, 50, later))
        store.process_inbox(limit=1)  # el pánico pasa; el ocupante sigue en el inbox
        _corrupt_inbox(store, later)
        try:
            live.catch_up()
        except JournalCorrupted as exc:
            pytest.fail(f"catch_up lanzó JournalCorrupted({exc}); reasons={live.reasons}")
        (created,) = _created(store, panic)
        assert created.event_id == _created_id(panic)


# ---------------------------------------------------------------- V7-0011-02


@pytest.mark.xfail(
    strict=True,
    reason="V7-0011-02: inbox_of salta en silencio el tic propio dañado (V6-0011-01), así "
    "que su secuencia no se reconoce: el primer tick() tras el arranque reusa esa "
    "secuencia, el store responde CONFLICT contra la fila dañada que sigue en el inbox y "
    "registra una anomalía sequence_reused del edge contra sí mismo, la mitad de "
    "V5-0011-02 (el tic no se duplica: la fila dañada va a cuarentena)",
)
def test_v7_0011_02_damaged_own_tick_leaves_a_self_anomaly(db: Path) -> None:
    due = _crash_after_tick(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        (tick,) = [r[0] for r in store._live().execute("SELECT event_id FROM inbox")]
        _corrupt_inbox(store, UUID(tick))
    with SqliteEventStore.open(db, boot_id=THIRD_BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE_3)
        assert live.tick(due) is True
        assert len(_ticks(store)) == 1
        assert _own_anomalies(store) == [], (
            f"anomalías del edge contra sí mismo: {_own_anomalies(store)}; "
            f"secuencia del tic={_ticks(store)[0].sequence}"
        )
