"""Pruebas del verificador 4 del PR #11 (Sprint 3, PR B), sobre ``46e3ae2``.

Dos grupos:

- Evidencia para los veredictos de V2-0011-03 y V3-0011-01 a -04 y para lo revisado sin
  problema (pasan).
- Problemas nuevos (V4-0011-NN): ``xfail(strict=True)`` con el motivo. Cada uno falla por
  la aserción del defecto con ``--runxfail``. Solo ian puede declarar inválido un test.

Los errores del store se inyectan con dobles (``monkeypatch``) que lanzan ``StoreError``
o devuelven ``REFUSED`` sin escribir. Todo es sintético: identificadores, sensores y
dispositivos inventados.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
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


def _door(sequence: int, eid: int) -> GuardianEvent:
    return make_event(
        sequence,
        eid=eid,
        event_type="door.opened",
        payload={"door": "cargo", "sensor_id": f"door-cargo-{sequence}"},
        source="sensor_board",
    )


def _tamper(sequence: int, eid: int) -> GuardianEvent:
    return make_event(
        sequence,
        eid=eid,
        event_type="tamper.detected",
        payload={"sensor_id": "s1", "kind": "enclosure_open"},
    )


def _edge_rows(store: SqliteEventStore) -> list[GuardianEvent]:
    return [e.event for e in store.journal_since() if e.event.device_id == EDGE_DEVICE]


def _replay(store: SqliteEventStore) -> GuardianState:
    state, _ = fold(_initial(), list(reduction_stream(store, (EDGE.tenant_id, EDGE.vehicle_id))))
    return state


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


class _Flaky:
    """``event_json`` lanza ``StoreError`` cuando ``fail`` dice que sí."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls = 0
        self.fail: Any = lambda calls, event_id: False
        real = SqliteEventStore.event_json

        def event_json(store: SqliteEventStore, event_id: UUID) -> dict[str, Any] | None:
            self.calls += 1
            if self.fail(self.calls, event_id):
                raise StoreError("error de SQLite: OperationalError")
            return real(store, event_id)

        monkeypatch.setattr(SqliteEventStore, "event_json", event_json)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "data" / "journal.sqlite3", boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- evidencia


def test_verif4_error_after_retry_wrote_restores_without_duplicates(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V3-0011-01/-02: el reintento escribe los pendientes y después ``_reduce_new`` lanza.
    La vuelta atrás restaura ``_unwritten`` con derivados que ya están escritos; el
    ``catch_up`` siguiente los reconoce (no los repite, sin anomalías ni secuencias
    quemadas) y el motivo ``catch_up_failed`` aparece y se va."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    full = _Full(monkeypatch)
    full.on = True
    _put(store, _panic(0, 1))
    live.catch_up()
    assert live.unwritten == 2
    full.on = False
    _put(store, _door(0, 2))
    flaky = _Flaky(monkeypatch)
    door_ids = {uuid5(NS_DERIVED, f"{_door(0, 2).event_id}:{i}") for i in range(4)}
    flaky.fail = lambda calls, event_id: event_id in door_ids
    with pytest.raises(StoreError):
        live.catch_up()
    assert live.unwritten == 2
    assert set(live.reasons) == {"catch_up_failed"}
    assert live.health is HealthState.FAULT
    assert len([e for e in _edge_rows(store) if e.event_type == "incident.created"]) == 1
    sequence_before = live._sequence
    flaky.fail = lambda calls, event_id: False
    live.catch_up()
    rows = _edge_rows(store)
    assert len(rows) == len({e.event_id for e in rows})
    assert len({e.sequence for e in rows}) == len(rows)
    keys = [(e.event_type, e.causation_id) for e in rows]
    assert len(keys) == len(set(keys))  # cada derivado una vez (la puerta abre otro, R-002)
    assert live.unwritten == 0
    assert live.reasons == ()
    assert store.anomalies() == []
    assert live._sequence - sequence_before == len(rows) - 2
    assert live.committed_state == _replay(store)


def test_verif4_retry_of_an_already_written_pending_is_silent(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V3-0011-02: un pendiente que entretanto quedó escrito se descarta en el reintento
    (``_resolve`` lo reconoce) y un mismo derivado dos veces en una tanda no quema
    secuencias (``_written``)."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _panic(0, 1))
    live.catch_up()
    rows = _edge_rows(store)
    live._unwritten = list(rows)
    before = live._sequence
    live.catch_up()
    assert live.unwritten == 0
    assert live._sequence == before
    assert _edge_rows(store) == rows
    live._store_derived([rows[0], rows[0]])
    assert live.reasons == ()
    assert live.unwritten == 0
    assert live._sequence - before <= 2


# ---------------------------------------------------------------- V4-0011-01


@pytest.mark.xfail(
    strict=True,
    reason="V4-0011-01: si process_inbox (o receive) lanza en tick() después de que el store "
    "aceptó el clock.tick, _tick_unreduced no se fijó ni _sequence avanzó; el tick() "
    "siguiente ve el ID del tic ocupado (derived_id_taken), choca con su propia secuencia "
    "(anomalía sequence_reused del edge) y escribe un segundo tic por el mismo plazo: "
    "V3-0011-04 sigue abierto por ese camino",
)
def test_v4_0011_01_error_in_tick_process_inbox_writes_another_tick(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(0, 1))
    live.catch_up()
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
    with pytest.raises(StoreError):
        live.tick(due)
    live.tick(due + timedelta(seconds=1))
    ticks = [e for e in _edge_rows(store) if e.event_type == "clock.tick"]
    own = [a for a in store.anomalies() if a.device_id == EDGE_DEVICE]
    assert (len(ticks), own, live.reasons) == (1, [], ()), (
        f"{len(ticks)} clock.tick para el plazo {due.isoformat()}; anomalías del edge="
        f"{[a.kind for a in own]}, reasons={live.reasons}"
    )


# ---------------------------------------------------------------- V4-0011-02


@pytest.mark.xfail(
    strict=True,
    reason="V4-0011-02: _retry_unwritten usa _resolve solo como filtro y reenvía el evento "
    "con su event_id original aunque _resolve encontró ese ID ocupado por un evento ajeno y "
    "eligió otro candidato; el store da CONFLICT (event_id_reused), _written dice que no es "
    "el mismo derivado y se reintenta 64 veces con secuencias nuevas en cada catch_up, sin "
    "escribirlo nunca: anomalías del edge, secuencias quemadas y FAULT permanente",
)
def test_v4_0011_02_pending_whose_id_a_foreign_event_took_is_never_written(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    full = _Full(monkeypatch)
    full.on = True
    _put(store, _panic(0, 1))
    live.catch_up()
    created = next(e for e in live._unwritten if e.event_type == "incident.created")
    # Otra fuente (no el edge) envía un evento con ese event_id mientras el store está lleno
    # para el edge: la fórmula del ID es pública (ADV-0011-52).
    squatter = make_event(
        5,
        eid=99,
        device_id="sim-other-01",
        source="sensor_board",
        event_type="door.opened",
        payload={"door": "cargo", "sensor_id": "door-x"},
    ).model_copy(update={"event_id": created.event_id})
    _put(store, squatter)
    assert store.event(created.event_id) is not None
    full.on = False
    before = live._sequence
    live.catch_up()
    live.catch_up()
    written = [e for e in _edge_rows(store) if e.event_type == "incident.created"]
    own = [a for a in store.anomalies() if a.device_id == EDGE_DEVICE]
    assert (bool(written), live.unwritten) == (True, 0), (
        f"incident.created escrito={len(written)}, unwritten={live.unwritten}, "
        f"secuencias quemadas={live._sequence - before}, anomalías del edge={len(own)}, "
        f"reasons={live.reasons}"
    )
    assert live._sequence - before <= 4
    assert len(own) <= 1


# ---------------------------------------------------------------- V4-0011-03


@pytest.mark.xfail(
    strict=True,
    reason="V4-0011-03: _pend recorre _unwritten entero por cada derivado (all(...)) y "
    "_retry_unwritten vuelve a pasar todos los pendientes por _pend en cada catch_up "
    "mientras el store los rechace: costo cuadrático en el número de pendientes, que no "
    "tiene tope",
)
def test_v4_0011_03_pend_is_quadratic(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    monkeypatch.setattr(UUID, "__eq__", real_eq)
    assert live.unwritten == n
    assert compared <= 20 * n, f"{compared} comparaciones de UUID para {n} pendientes"
