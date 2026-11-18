"""Pruebas del verificador 5 del PR #11 (Sprint 3, PR B), sobre ``377a385``.

Dos grupos:

- Evidencia para los veredictos de V4-0011-01 a -03 y para lo revisado sin problema
  (pasan).
- Problemas nuevos (V5-0011-NN): ``xfail(strict=True)`` con el motivo. Cada uno falla por
  la aserción del defecto con ``--runxfail``. Solo ian puede declarar inválido un test.

Los errores del store se inyectan con dobles (``monkeypatch``) o con el ``fault_hook`` del
store (un kill -9 simulado después del commit). Todo es sintético: identificadores,
sensores y dispositivos inventados.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4, uuid5

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import (
    Receipt,
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
)
from guardian_contracts import GuardianEvent
from guardian_domain.reducer import fold
from guardian_domain.retention import RetentionPolicy
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge.projection import (
    NS_DERIVED,
    EdgeIdentity,
    LiveProjection,
    reduction_stream,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE_DEVICE = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_DEVICE, BOOT)
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b5")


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
    """Un evento ajeno con un ``event_id`` elegido. Es de otro vehículo para que no se
    reduzca: así no cambia los índices de las decisiones ni la secuencia del edge."""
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


def _own_anomalies(store: SqliteEventStore) -> list[str]:
    return [a.kind for a in store.anomalies() if a.device_id == EDGE_DEVICE]


def _replay(store: SqliteEventStore) -> GuardianState:
    state, _ = fold(_initial(), list(reduction_stream(store, (EDGE.tenant_id, EDGE.vehicle_id))))
    return state


def _created_id(panic: GuardianEvent) -> UUID:
    """``event_id`` base del ``incident.created`` de un pánico (índice de su decisión)."""
    return uuid5(NS_DERIVED, f"{panic.event_id}:0")


class _Full:
    """``receive_many`` devuelve ``REFUSED`` para los lotes del edge sin escribir nada."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.on = False
        real = SqliteEventStore.receive_many

        def receive_many(store: SqliteEventStore, events: list[GuardianEvent]) -> list[Receipt]:
            if self.on and all(e.device_id == EDGE_DEVICE for e in events):
                return [Receipt(e.event_id, ReceiptStatus.REFUSED) for e in events]
            return real(store, events)

        monkeypatch.setattr(SqliteEventStore, "receive_many", receive_many)


class _CrashError(Exception):
    """Un kill -9 simulado: el ``fault_hook`` del store lo lanza y el store queda muerto."""


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- evidencia


def test_verif5_created_id_is_the_second_decision(store: SqliteEventStore) -> None:
    """El índice que usan los tests de abajo: el ``incident.created`` de un pánico es la
    decisión 0 del paso."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    panic = _panic(0, 1)
    _put(store, panic)
    live.catch_up()
    created = [e for e in _edge_rows(store) if e.event_type == "incident.created"]
    assert [e.event_id for e in created] == [_created_id(panic)]


def test_verif5_v4_01_tick_with_failed_inbox_step_then_external_catch_up(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V4-0011-01: ``process_inbox`` lanza en ``tick()`` después de aceptar el tic. Un
    ``catch_up`` externo (sin ``process_inbox``) no reduce el tic; el ``tick()`` siguiente
    no escribe otro, lo pasa al journal y lo reduce. Un solo tic, sin anomalías propias ni
    motivos, y vivo = replay."""
    _put(store, _tamper(0, 1))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    due = live.next_deadline()
    assert due is not None
    real = SqliteEventStore.process_inbox
    armed = True

    def process_inbox(s: SqliteEventStore, limit: int | None = None) -> int:
        nonlocal armed
        if armed:
            armed = False
            raise StoreError("error de SQLite: OperationalError")
        return real(s, limit)

    monkeypatch.setattr(SqliteEventStore, "process_inbox", process_inbox)
    sequence = live._sequence
    with pytest.raises(StoreError):
        live.tick(due)
    assert live._sequence == sequence + 1
    unreduced = live._tick_unreduced
    assert unreduced == due
    live.catch_up()
    assert live.next_deadline() == due
    assert live.tick(due + timedelta(seconds=1)) is True
    ticks = [e for e in _edge_rows(store) if e.event_type == "clock.tick"]
    assert len(ticks) == 1
    assert _own_anomalies(store) == []
    assert live.reasons == ()
    assert live._tick_unreduced is None
    assert live.next_deadline() != due
    assert live.committed_state == _replay(store)


def test_verif5_v4_02_foreign_squatter_in_journal_is_skipped(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V4-0011-02 (reproducción del verificador 4 con más aserciones): el pendiente sale con
    el candidato 1, una sola vez, sin anomalías propias, y ``_bases`` queda vacío."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    full = _Full(monkeypatch)
    full.on = True
    panic = _panic(0, 1)
    _put(store, panic)
    live.catch_up()
    assert live.unwritten == 2
    base = _created_id(panic)
    _put(store, _squatter(5, 99, base))
    full.on = False
    before = live._sequence
    live.catch_up()
    live.catch_up()
    created = [
        e
        for e in _edge_rows(store)
        if e.event_type == "incident.created" and e.causation_id == panic.event_id
    ]
    assert [e.event_id for e in created] == [uuid5(NS_DERIVED, f"{base}:1")]
    assert live.unwritten == 0
    assert live._sequence - before == 2
    assert _own_anomalies(store) == []
    assert live.reasons == ("derived_id_taken",)
    assert live._bases == {}
    assert live.committed_state == _replay(store)


def test_verif5_written_candidate_is_recognized_after_restart(db: Path) -> None:
    """Un derivado escrito con el candidato 1 se reconoce al reiniciar con ``_bases``
    vacío: el reinicio no escribe nada, no da anomalías y sigue la secuencia."""
    panic = _panic(0, 1)
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        _put(s, _squatter(5, 99, _created_id(panic)))
        _put(s, panic)
        live.catch_up()
        created = [
            e
            for e in _edge_rows(s)
            if e.event_type == "incident.created" and e.causation_id == panic.event_id
        ]
        assert [e.event_id for e in created] == [uuid5(NS_DERIVED, f"{_created_id(panic)}:1")]
        rows, sequence = _edge_rows(s), live._sequence
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, OTHER_BOOT)
        again = LiveProjection(s, initial=_initial(), edge=edge)
        assert again._bases == {}
        assert _edge_rows(s) == rows
        assert again.unwritten == 0
        assert again._sequence == sequence
        assert _own_anomalies(s) == []
        assert again.reasons == ("derived_id_taken",)


def test_verif5_pending_and_ids_stay_in_sync(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V4-0011-03: la lista de pendientes y su conjunto de IDs coinciden después de
    rechazos, de una vuelta atrás y de un reintento que escribe."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    full = _Full(monkeypatch)
    full.on = True
    _put(store, _panic(0, 1))
    live.catch_up()
    _put(store, _panic(1, 2))
    live.catch_up()
    assert live.unwritten == 3  # incident.created y state_changed; después incident.updated
    assert live._pending_ids == {e.event_id for e in live._pending}
    # Una vuelta atrás: restaura la lista y vuelve a armar el conjunto.
    real = SqliteEventStore.last_position

    def broken(s: SqliteEventStore) -> int:
        raise StoreError("error de SQLite: OperationalError")

    monkeypatch.setattr(SqliteEventStore, "last_position", broken)
    with pytest.raises(StoreError):
        live.catch_up()
    assert live.unwritten == 3  # incident.created y state_changed; después incident.updated
    assert live._pending_ids == {e.event_id for e in live._pending}
    monkeypatch.setattr(SqliteEventStore, "last_position", real)
    full.on = False
    live.catch_up()
    assert live.unwritten == 0
    assert live._pending_ids == set()
    assert live.reasons == ()


def test_verif5_pend_is_linear(store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """V4-0011-03: con 3000 pendientes rechazados, ``_pend`` no compara UUID uno a uno."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _panic(0, 1))
    live.catch_up()
    (row, *_) = _edge_rows(store)
    n = 3000
    events = [row.model_copy(update={"event_id": uuid4()}) for _ in range(n)]
    full = _Full(monkeypatch)
    full.on = True
    compared = 0
    real_eq = UUID.__eq__

    def counting_eq(self: UUID, other: object) -> bool:
        nonlocal compared
        compared += 1
        return real_eq(self, other)

    monkeypatch.setattr(UUID, "__eq__", counting_eq)
    live._store_derived(events)
    live._store_derived(events)
    monkeypatch.setattr(UUID, "__eq__", real_eq)
    assert live.unwritten == n
    assert compared <= 4 * n


# ---------------------------------------------------------------- V5-0011-01


@pytest.mark.xfail(
    strict=True,
    reason="V5-0011-01: la variante de V4-0011-02 con el event_id ocupado por un evento "
    "AGGREGATED (un tamper.detected de una ventana de inundación desbordada) sigue abierta: "
    "_resolve mira event_json, que no ve los recibos agregados, y da el candidato 0 por "
    "libre; el store responde CONFLICT (event_id_reused, porque _receive_one sí consulta "
    "aggregated_receipt), _again vuelve a resolver el mismo candidato 0 y se reintenta 64 "
    "veces con secuencias nuevas en cada catch_up: el incident.created del pánico no se "
    "escribe nunca, 64 anomalías propias por catch_up y FAULT permanente, sin necesidad de "
    "que el store rechace nada",
)
def test_v5_0011_01_derived_id_taken_by_an_aggregated_event_is_never_written(
    db: Path,
) -> None:
    policy = RetentionPolicy(flood_individual_limit=1)
    with SqliteEventStore.open(db, boot_id=BOOT, policy=policy) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        panic = _panic(0, 1)
        # Una fuente del mismo vehículo inunda tamper.detected: el primero se guarda y el
        # segundo, con el event_id del incident.created futuro, se agrega (fórmula pública,
        # ADV-0011-52).
        assert store.receive(_tamper(0, 10, "sim-tamper-01")).status is ReceiptStatus.ACCEPTED
        squat = _tamper(1, 11, "sim-tamper-01").model_copy(update={"event_id": _created_id(panic)})
        assert store.receive(squat).status is ReceiptStatus.AGGREGATED
        assert store.event_json(_created_id(panic)) is None
        store.process_inbox()
        live.catch_up()
        before = live._sequence
        _put(store, panic)
        live.catch_up()
        live.catch_up()
        created = [
            e
            for e in _edge_rows(store)
            if e.event_type == "incident.created" and e.causation_id == panic.event_id
        ]
        own = _own_anomalies(store)
        assert (len(created), live.unwritten) == (1, 0), (
            f"incident.created escrito={len(created)}, unwritten={live.unwritten}, "
            f"secuencias quemadas={live._sequence - before}, anomalías del edge={len(own)}, "
            f"reasons={live.reasons}"
        )
        assert len(own) <= 1
        assert live._sequence - before <= 4


# ---------------------------------------------------------------- V5-0011-02


@pytest.mark.xfail(
    strict=True,
    reason="V5-0011-02: residual de V4-0011-01 por el camino del reinicio. Un kill -9 "
    "después del commit del clock.tick (antes de process_inbox) deja el tic en el inbox; "
    "al arrancar, la proyección toma la secuencia del edge solo de las filas del journal "
    "(_note_own_tick) y _tick_unreduced se perdió con el proceso, así que el primer tick() "
    "reusa la secuencia del tic del inbox (anomalía sequence_reused del propio edge) y "
    "escribe un segundo tic por el mismo plazo",
)
def test_v5_0011_02_tick_committed_before_a_crash_is_written_again_on_restart(
    db: Path,
) -> None:
    armed = False

    def crash(point: str) -> None:
        if armed and point == "after_commit":
            raise _CrashError(point)

    store = SqliteEventStore.open(db, boot_id=BOOT, fault_hook=crash)
    _put(store, _tamper(0, 1))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    due = live.next_deadline()
    assert due is not None
    armed = True
    with pytest.raises(_CrashError):
        live.tick(due)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as reopened:
        assert reopened.inbox_pending() == 1
        edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, OTHER_BOOT)
        again = LiveProjection(reopened, initial=_initial(), edge=edge)
        assert again.next_deadline() == due
        assert again.tick(due + timedelta(seconds=1)) is True
        ticks = [e for e in _edge_rows(reopened) if e.event_type == "clock.tick"]
        own = _own_anomalies(reopened)
        assert (len(ticks), own) == (1, []), (
            f"{len(ticks)} clock.tick para el plazo {due.isoformat()}; anomalías del edge="
            f"{own}, reasons={again.reasons}"
        )
