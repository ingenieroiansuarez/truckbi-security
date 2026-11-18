"""Pruebas del verificador 3 del PR #11 (Sprint 3, PR B), sobre ``12fe313``.

Dos grupos:

- Evidencia para los veredictos de V2-0011-03 y -04 y para lo revisado sin problema
  (pasan).
- Problemas nuevos (V3-0011-NN): ``xfail(strict=True)`` con el motivo. Cada uno falla por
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
from uuid import UUID, uuid5

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import (
    Receipt,
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
)
from guardian_contracts import GuardianEvent
from guardian_domain.reducer import fold, reduce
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
    reduction_stream,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE_DEVICE = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_DEVICE, BOOT)
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000c1")
THIRD_BOOT = UUID("00000000-0000-4000-8000-0000000000c2")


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


def _power(n: int) -> GuardianEvent:
    return make_event(
        n,
        eid=1000 + n,
        device_id="sim-power-01",
        event_type="power.main_lost" if n % 2 == 0 else "power.main_restored",
        payload={"main_voltage_mv": None, "backup_soc_pct": 80},
        source="teltonika",
    )


def _edge_rows(store: SqliteEventStore) -> list[GuardianEvent]:
    return [e.event for e in store.journal_since() if e.event.device_id == EDGE_DEVICE]


def _replay(store: SqliteEventStore) -> GuardianState:
    state, _ = fold(_initial(), list(reduction_stream(store, (EDGE.tenant_id, EDGE.vehicle_id))))
    return state


class _Full:
    """Doble de un store sin espacio para los derivados del edge: ``receive_many`` devuelve
    ``REFUSED`` para ellos sin escribir nada (lo demás pasa al store real)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.on = False
        real = SqliteEventStore.receive_many

        def receive_many(store: SqliteEventStore, events: list[GuardianEvent]) -> list[Receipt]:
            if self.on and all(e.device_id == EDGE_DEVICE for e in events):
                return [Receipt(e.event_id, ReceiptStatus.REFUSED) for e in events]
            return real(store, events)

        monkeypatch.setattr(SqliteEventStore, "receive_many", receive_many)


class _Flaky:
    """Doble de ``event_json`` que lanza ``StoreError`` (lo que ``_translate`` da para un
    ``SQLITE_IOERR``) cuando ``fail`` dice que sí."""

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


# ---------------------------------------------------------------- evidencia: V2-0011-03


def test_verif3_rollback_after_a_written_batch_writes_each_derived_once(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un error después de una tanda ya escrita en el mismo ``catch_up``: el siguiente
    reconoce lo escrito (no lo repite), escribe el resto y queda igual al replay, con
    secuencias sin repetir y sin motivos propios."""
    monkeypatch.setattr(projection, "PENDING_LIMIT", 2)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _panic(0, 1), _panic(1, 2), _panic(2, 3))
    flaky = _Flaky(monkeypatch)
    # Las dos primeras lecturas resuelven los derivados del primer pánico (tanda escrita),
    # la tercera el del segundo y la cuarta, la del tercer pánico, falla.
    flaky.fail = lambda calls, _: calls == 4
    with pytest.raises(StoreError):
        live.catch_up()
    written_before = len(_edge_rows(store))
    assert written_before >= 2
    flaky.fail = lambda calls, _: False
    assert live.catch_up() == 3
    rows = _edge_rows(store)
    assert len(rows) == len({e.event_id for e in rows})
    assert len({e.sequence for e in rows}) == len(rows)
    assert live._sequence == store.next_sequence(EDGE_DEVICE)
    assert live.reasons == ()
    assert store.anomalies() == []
    assert live.committed_state == _replay(store)
    assert live.catch_up() == 0
    assert _edge_rows(store) == rows


def test_verif3_crash_between_live_batches_restarts_without_duplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulación de ``kill -9`` entre dos tandas en vivo: la segunda ``receive_many`` del
    edge lanza ``SystemExit`` y el proceso se va sin cerrar nada más. Al reiniciar, cada
    derivado está una vez y el estado es el del replay."""
    db = tmp_path / "data" / "journal.sqlite3"
    monkeypatch.setattr(projection, "PENDING_LIMIT", 2)
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        _put(s, _panic(0, 1), _panic(1, 2), _panic(2, 3))
        real = SqliteEventStore.receive_many
        edge_batches = 0

        def crash(store: SqliteEventStore, events: list[GuardianEvent]) -> list[Receipt]:
            nonlocal edge_batches
            if all(e.device_id == EDGE_DEVICE for e in events):
                edge_batches += 1
                if edge_batches == 2:
                    raise SystemExit("kill -9")
            return real(store, events)

        monkeypatch.setattr(SqliteEventStore, "receive_many", crash)
        with pytest.raises(SystemExit):
            live.catch_up()
        partial = len(_edge_rows(s))
        monkeypatch.setattr(SqliteEventStore, "receive_many", real)
    assert partial >= 2
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, OTHER_BOOT)
        restarted = LiveProjection(s, initial=_initial(), edge=edge)
        rows = _edge_rows(s)
        assert len(rows) > partial
        assert len(rows) == len({e.event_id for e in rows})
        assert len({(e.boot_id, e.sequence) for e in rows}) == len(rows)
        assert restarted.reasons == ()
        assert restarted.committed_state == _replay(s)
        kinds = [e.event_type for e in rows]
        assert kinds.count("incident.created") == 1
        assert kinds.count("incident.updated") == 2


# ---------------------------------------------------------------- evidencia: V2-0011-04


def test_verif3_restart_double_pass_matches_replay_and_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Arranque con más de ``PENDING_LIMIT`` derivados faltantes y algunos propios ya
    escritos (de un arranque anterior) en medio: no hay choques de secuencia ni de ID, cada
    pasada reduce todo, el estado es el del replay y un segundo arranque no escribe nada."""
    db = tmp_path / "data" / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        _put(s, *[_power(n) for n in range(40)])
        live.catch_up()  # 40 entradas con sus derivados escritos por el edge
        own = len(_edge_rows(s))
        events = [_power(n) for n in range(40, 700)]
        for first in range(0, len(events), 250):
            _put(s, *events[first : first + 250])  # sin proyección: faltan los derivados
    reduced = 0
    real_reduce = reduce

    def counting(*args: Any, **kwargs: Any) -> Any:
        nonlocal reduced
        reduced += 1
        return real_reduce(*args, **kwargs)

    monkeypatch.setattr(projection, "reduce", counting)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, OTHER_BOOT)
        restarted = LiveProjection(s, initial=_initial(), edge=edge)
        assert reduced == 2 * 700  # primera pasada (solo reconoce) y segunda (escribe)
        rows = _edge_rows(s)
        assert len(rows) > own + 2 * projection.PENDING_LIMIT
        assert len(rows) == len({e.event_id for e in rows})
        assert len({(e.boot_id, e.sequence) for e in rows}) == len(rows)
        assert restarted._sequence == s.next_sequence(EDGE_DEVICE)
        assert restarted.reasons == ()
        assert s.anomalies() == []
        assert restarted.committed_state == _replay(s)
        assert len(restarted.steps) == projection.STEPS_KEPT
    with SqliteEventStore.open(db, boot_id=THIRD_BOOT) as s:
        edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, THIRD_BOOT)
        again = LiveProjection(s, initial=_initial(), edge=edge)
        assert _edge_rows(s) == rows
        assert again.committed_state == restarted.committed_state


# ---------------------------------------------------------------- V3-0011-01


@pytest.mark.xfail(
    strict=True,
    reason="V3-0011-01: _retry_unwritten corre fuera del try de catch_up y vacía "
    "_unwritten antes de resolver; un error del store en ese reintento pierde los derivados "
    "pendientes (el cursor ya pasó por su paso) sin unwritten ni motivo: el incident.created "
    "no llega al journal hasta un reinicio",
)
def test_v3_0011_01_error_while_retrying_unwritten_loses_them(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    full = _Full(monkeypatch)
    full.on = True
    _put(store, _panic(0, 1))
    live.catch_up()
    assert live.unwritten == 2  # incident.created y security.state_changed, REFUSED
    full.on = False
    flaky = _Flaky(monkeypatch)
    flaky.fail = lambda calls, _: calls == 1  # la primera lectura del reintento
    with pytest.raises(StoreError):
        live.catch_up()
    flaky.fail = lambda calls, _: False
    live.catch_up()
    live.catch_up()
    assert live.state.security is SecurityState.INCIDENT
    created = [e for e in _edge_rows(store) if e.event_type == "incident.created"]
    assert created or live.unwritten > 0, (
        "el incident.created no está en el journal ni pendiente "
        f"(unwritten={live.unwritten}, reasons={live.reasons})"
    )


# ---------------------------------------------------------------- V3-0011-02


@pytest.mark.xfail(
    strict=True,
    reason="V3-0011-02: la vuelta atrás de catch_up no restaura _unwritten; los derivados de "
    "una tanda REFUSED antes del error quedan pendientes y el catch_up siguiente los vuelve "
    "a armar (el tramo se reduce de nuevo): el mismo event_id dos veces en _unwritten, y al "
    "liberarse espacio la segunda copia es una anomalía event_id_reused propia, 64 "
    "secuencias quemadas y edge_sequence_exhausted (FAULT)",
)
def test_v3_0011_02_refused_batch_then_error_duplicates_unwritten(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(projection, "PENDING_LIMIT", 2)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    full = _Full(monkeypatch)
    flaky = _Flaky(monkeypatch)
    full.on = True
    _put(store, _panic(0, 1), _door(0, 2))
    # Los dos derivados del pánico llenan una tanda (REFUSED, a _unwritten); la lectura
    # siguiente, ya en la puerta, falla y el catch_up vuelve atrás.
    flaky.fail = lambda calls, _: calls == 3
    with pytest.raises(StoreError):
        live.catch_up()
    flaky.fail = lambda calls, _: False
    live.catch_up()  # el store sigue sin espacio: el tramo se reduce de nuevo
    pending = [e.event_id for e in live._unwritten]
    full.on = False
    live.catch_up()  # hay espacio: se reintentan
    own_anomalies = [a for a in store.anomalies() if a.event_id in set(pending)]
    assert len(pending) == len(set(pending)), (
        f"{len(pending)} pendientes con {len(set(pending))} event_id distintos; "
        f"anomalías propias={len(own_anomalies)}, reasons={live.reasons}"
    )
    assert own_anomalies == []
    assert live.reasons == ()


# ---------------------------------------------------------------- V3-0011-03


@pytest.mark.xfail(
    strict=True,
    reason="V3-0011-03: con la vuelta atrás, un error que se repite en un paso deja la "
    "proyección clavada antes de él: ningún paso posterior se reduce (un pánico posterior no "
    "lleva el estado vivo a INCIDENT) y health sigue HEALTHY; antes de 12fe313 el cursor "
    "pasaba ese paso y la reducción seguía",
)
def test_v3_0011_03_repeating_error_freezes_projection_while_healthy(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    door = _door(0, 1)
    # Los candidatos de ID de los derivados de la puerta (fila ilegible que falla siempre);
    # el resto del store responde.
    poisoned = {
        projection._candidate(NS_DERIVED, uuid5(NS_DERIVED, f"{door.event_id}:{i}"), k)
        for i in range(4)
        for k in range(8)
    }
    flaky = _Flaky(monkeypatch)
    flaky.fail = lambda calls, event_id: event_id in poisoned
    _put(store, door)
    with pytest.raises(StoreError):
        live.catch_up()
    _put(store, _panic(0, 2))
    failures = 0
    for _ in range(3):
        try:
            live.catch_up()
        except StoreError:
            failures += 1
    frozen = live.state.security is not SecurityState.INCIDENT
    assert not (frozen and live.health is HealthState.HEALTHY), (
        f"estado vivo {live.state.security.value} con un pánico en el journal y health "
        f"{live.health.value} ({failures} de 3 catch_up fallaron)"
    )


# ---------------------------------------------------------------- V3-0011-04


@pytest.mark.xfail(
    strict=True,
    reason="V3-0011-04: si el catch_up de tick() lanza, la vuelta atrás deja el plazo "
    "pendiente aunque el clock.tick ya está en el journal; el tick() siguiente escribe otro "
    "tic vacío por el mismo plazo (uno por cada reintento mientras el error siga)",
)
def test_v3_0011_04_error_in_tick_catch_up_writes_another_tick(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    tamper = make_event(
        0,
        eid=1,
        event_type="tamper.detected",
        payload={"sensor_id": "s1", "kind": "enclosure_open"},
    )
    _put(store, tamper)
    live.catch_up()
    due = live.next_deadline()
    assert due is not None
    flaky = _Flaky(monkeypatch)
    flaky.fail = lambda calls, _: calls == 1  # el primer derivado del tic
    with pytest.raises(StoreError):
        live.tick(due)
    flaky.fail = lambda calls, _: False
    live.tick(due + timedelta(seconds=1))
    ticks = [e for e in _edge_rows(store) if e.event_type == "clock.tick"]
    assert len(ticks) == 1, f"{len(ticks)} clock.tick para el plazo {due.isoformat()}"
