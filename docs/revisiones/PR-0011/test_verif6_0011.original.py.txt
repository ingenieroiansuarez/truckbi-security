"""Pruebas del verificador 6 del PR #11 (Sprint 3, PR B), sobre ``bfb091c``.

Dos grupos:

- Evidencia para los veredictos de V5-0011-01 y -02 y para lo revisado sin problema
  (pasan).
- Problemas nuevos (V6-0011-NN): ``xfail(strict=True)`` con el motivo. Cada uno falla por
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
from guardian_adapters import _retention
from guardian_adapters.sqlite_store import (
    JournalCorrupted,
    ReceiptStatus,
    SqliteEventStore,
)
from guardian_contracts import GuardianEvent, validate_event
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
from guardian_edge import projection
from guardian_edge.projection import (
    NS_DERIVED,
    NS_TICK,
    EdgeIdentity,
    LiveProjection,
    format_utc,
    reduction_stream,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE_DEVICE = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_DEVICE, BOOT)
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b6")
EDGE_2 = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, OTHER_BOOT)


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


def _far_tamper(sequence: int, eid: int) -> GuardianEvent:
    """Un ``tamper.detected`` de otro vehículo: entra en la misma ventana, no se reduce."""
    return _tamper(sequence, eid, "sim-tamper-99").model_copy(
        update={"vehicle_id": "sim-vehicle-99"}
    )


def _edge_rows(store: SqliteEventStore) -> list[GuardianEvent]:
    return [e.event for e in store.journal_since() if e.event.device_id == EDGE_DEVICE]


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


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- evidencia: V5-0011-01


def test_verif6_v5_01_aggregated_squatter_restart_does_not_rewrite(db: Path) -> None:
    """V5-0011-01 con el store real: el ``incident.created`` va al candidato 1, una sola
    anomalía no, cero; y al reiniciar (el recibo agregado sigue) se reconoce y no se
    vuelve a escribir. Vivo = replay."""
    policy = RetentionPolicy(flood_individual_limit=1)
    panic = _panic(0, 1)
    with SqliteEventStore.open(db, boot_id=BOOT, policy=policy) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        assert store.receive(_tamper(0, 10, "sim-tamper-01")).status is ReceiptStatus.ACCEPTED
        squat = _tamper(1, 11, "sim-tamper-01").model_copy(update={"event_id": _created_id(panic)})
        assert store.receive(squat).status is ReceiptStatus.AGGREGATED
        store.process_inbox()
        live.catch_up()
        before = live._sequence
        _put(store, panic)
        live.catch_up()
        live.catch_up()
        (created,) = _created(store, panic)
        assert created.event_id == uuid5(NS_DERIVED, f"{_created_id(panic)}:1")
        assert live.unwritten == 0
        assert _own_anomalies(store) == []
        assert live.reasons == ("derived_id_taken",)
        assert live._sequence - before == 2  # incident.created y security.state_changed
        rows, sequence = len(_edge_rows(store)), live._sequence
        assert live.state == _replay(store)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, policy=policy) as store:
        again = LiveProjection(store, initial=_initial(), edge=EDGE_2)
        assert len(_edge_rows(store)) == rows
        assert again._sequence == sequence
        assert again.unwritten == 0
        assert _own_anomalies(store) == []
        assert again.state == _replay(store)


def test_verif6_v5_01_aggregated_tick_id_is_skipped_without_conflict(
    store: SqliteEventStore,
) -> None:
    """V5-0011-01, rama de ``_free_tick_id`` con el store real: el ``event_id`` del tic
    ocupado por un ``tamper.detected`` agregado se salta sin anomalía ni secuencia perdida."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(0, 1))
    live.catch_up()
    # Otro vehículo llena la ventana de tamper (una por motivo, S3B-54; límite 20 por
    # defecto): sus eventos no se reducen aquí, así que no cambian el plazo ni la secuencia.
    for n in range(25):
        store.receive(_far_tamper(n, 100 + n))
    store.process_inbox()
    live.catch_up()
    due = live.next_deadline()
    assert due is not None
    sequence = live._sequence
    base = projection._tick_id(EDGE_DEVICE, BOOT, sequence)
    squat = _far_tamper(30, 200).model_copy(update={"event_id": base})
    assert store.receive(squat).status is ReceiptStatus.AGGREGATED
    store.process_inbox()
    live.catch_up()
    assert live.tick(due) is True
    assert live.last_tick is not None
    assert live.last_tick.event_id == uuid5(NS_TICK, f"{base}:1")
    assert live.last_tick.sequence == sequence
    assert _own_anomalies(store) == []


# ---------------------------------------------------------------- evidencia: V5-0011-02


def _crash_after_tick(db: Path) -> tuple[datetime, int]:
    armed = False

    def crash(point: str) -> None:
        if armed and point == "after_commit":
            raise KeyboardInterrupt(point)

    store = SqliteEventStore.open(db, boot_id=BOOT, fault_hook=crash)
    _put(store, _tamper(0, 1))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    due = live.next_deadline()
    assert due is not None
    sequence = live._sequence
    armed = True
    with pytest.raises(KeyboardInterrupt):
        live.tick(due)
    return due, sequence


def test_verif6_v5_02_external_inbox_step_before_first_tick(db: Path) -> None:
    """V5-0011-02 cuando, tras el reinicio, otro camino (la ingesta) pasa el inbox al
    journal y hace ``catch_up`` antes del primer ``tick()``: un solo tic, sin anomalías
    propias, el plazo cambia y el ``tick()`` siguiente no da ``True`` en falso."""
    due, sequence = _crash_after_tick(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        again = LiveProjection(store, initial=_initial(), edge=EDGE_2)
        assert again._tick_unreduced == due
        assert again._sequence == sequence + 1
        store.process_inbox()
        again.catch_up()
        assert again.next_deadline() != due
        assert again.tick(due + timedelta(seconds=1)) is False
        ticks = [e for e in _edge_rows(store) if e.event_type == "clock.tick"]
        assert len(ticks) == 1
        assert _own_anomalies(store) == []
        assert again.state == _replay(store)


def test_verif6_v5_02_two_restarts_in_a_row(db: Path) -> None:
    """Dos reinicios seguidos sin ``tick()`` en el medio: el tic sigue en el inbox y se
    reconoce las dos veces; al final, un solo tic."""
    due, sequence = _crash_after_tick(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        LiveProjection(store, initial=_initial(), edge=EDGE_2)
    third = UUID("00000000-0000-4000-8000-0000000000c6")
    with SqliteEventStore.open(db, boot_id=third) as store:
        edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, third)
        again = LiveProjection(store, initial=_initial(), edge=edge)
        assert again._sequence == sequence + 1
        assert again.tick(due + timedelta(seconds=1)) is True
        ticks = [e for e in _edge_rows(store) if e.event_type == "clock.tick"]
        assert len(ticks) == 1
        assert _own_anomalies(store) == []


def test_verif6_foreign_tick_in_inbox_with_formula_id_is_taken_as_own(
    store: SqliteEventStore,
) -> None:
    """Un ``clock.tick`` ajeno con el ``device_id`` del edge y un ``event_id`` que cumple la
    fórmula (pública) se toma como propio también desde el inbox: fija ``_sequence`` y
    ``_tick_unreduced``. Es el riesgo ya registrado del tic falsificado, ahora también por
    el inbox; con la ingesta del edge ese evento no entra. El efecto medido es acotado: el
    plazo de ese tic no recibe un tic del edge, pero el tic ajeno se reduce."""
    _put(store, _tamper(0, 1))
    probe = LiveProjection(store, initial=_initial(), edge=EDGE)
    due = probe.next_deadline()
    assert due is not None
    forged_boot = UUID("00000000-0000-4000-8000-0000000000ee")
    seq = 7
    forged = validate_event(
        {
            "schema_version": "1.2",
            "event_id": str(projection._tick_id(EDGE_DEVICE, forged_boot, seq)),
            "tenant_id": EDGE.tenant_id,
            "device_id": EDGE_DEVICE,
            "vehicle_id": EDGE.vehicle_id,
            "boot_id": str(forged_boot),
            "sequence": seq,
            "occurred_at": format_utc(due),
            "clock_uncertainty_ms": 0,
            "event_type": "clock.tick",
            "source": "edge",
            "payload": {"due_at": format_utc(due)},
        }
    )
    assert store.receive(forged).status is ReceiptStatus.ACCEPTED
    live = LiveProjection(store, initial=_initial(), edge=EDGE_2)
    assert live._sequence == seq + 1
    assert live._tick_unreduced == due
    assert live.tick(due) is True
    assert [e.event_id for e in _edge_rows(store) if e.event_type == "clock.tick"] == [
        forged.event_id
    ]
    assert live.next_deadline() != due
    assert live.state == _replay(store)


def test_verif6_inbox_of_cost_is_linear_in_edge_rows(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``inbox_of`` decodifica (huella y schema) todas las filas del ``device_id`` del edge,
    no solo los tics: una por fila, sin consultas por fila."""
    n = 300
    store.receive_many(
        [make_event(s, eid=1000 + s, device_id=EDGE_DEVICE, source="teltonika") for s in range(n)]
    )
    calls = 0
    real = SqliteEventStore._rows

    def rows(self: SqliteEventStore, sql: str, params: tuple[object, ...] = ()) -> list:  # type: ignore[type-arg]
        nonlocal calls
        calls += 1
        return real(self, sql, params)

    monkeypatch.setattr(SqliteEventStore, "_rows", rows)
    assert len(store.inbox_of(EDGE_DEVICE)) == n
    assert calls == 1


# ---------------------------------------------------------------- V6-0011-01


@pytest.mark.xfail(
    strict=True,
    reason="V6-0011-01: inbox_of, llamado en el constructor de LiveProjection, decodifica "
    "con huella y schema toda fila del inbox con el device_id del edge y lanza "
    "JournalCorrupted si una no coincide. Antes de bfb091c el constructor solo leía el "
    "journal y process_inbox apartaba esa fila a cuarentena; ahora una sola fila dañada "
    "en el inbox impide construir la proyección viva (el edge no arranca su reducer)",
)
def test_v6_0011_01_a_corrupted_edge_row_in_the_inbox_stops_the_projection(db: Path) -> None:
    # El tic propio que quedó confirmado en el inbox antes de un corte (la fila que
    # ``inbox_of`` vino a leer) se daña en disco.
    due, _ = _crash_after_tick(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        (tick,) = [r[0] for r in store._live().execute("SELECT event_id FROM inbox")]
        _corrupt_inbox(store, UUID(tick))
    third = UUID("00000000-0000-4000-8000-0000000000c6")
    with SqliteEventStore.open(db, boot_id=third) as store:
        edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, third)
        try:
            live = LiveProjection(store, initial=_initial(), edge=edge)
        except JournalCorrupted as exc:
            pytest.fail(f"la proyección no se pudo construir: JournalCorrupted({exc})")
        # Lo que pasaba antes de bfb091c: la fila va a cuarentena y la proyección sigue.
        store.process_inbox()
        assert len(store.quarantined()) == 1
        assert live.tick(due) is True
        assert live.state == _replay(store)


# ---------------------------------------------------------------- V6-0011-03


@pytest.mark.xfail(
    strict=True,
    reason="V6-0011-03: un clock.tick ajeno en el inbox con el device_id del edge y un "
    "event_id que cumple la fórmula pública (de cualquier boot_id) fija _tick_unreduced con "
    "su due_at. Si su occurred_at es anterior al plazo, el primer tick() pasa ese tic al "
    "journal, devuelve True sin escribir nada y el plazo sigue vencido: el tic del edge "
    "llega recién en la llamada siguiente",
)
def test_v6_0011_03_forged_tick_in_the_inbox_delays_the_deadline(
    store: SqliteEventStore,
) -> None:
    _put(store, _tamper(0, 1))
    due = LiveProjection(store, initial=_initial(), edge=EDGE).next_deadline()
    assert due is not None
    forged_boot = UUID("00000000-0000-4000-8000-0000000000ee")
    forged = validate_event(
        {
            "schema_version": "1.2",
            "event_id": str(projection._tick_id(EDGE_DEVICE, forged_boot, 7)),
            "tenant_id": EDGE.tenant_id,
            "device_id": EDGE_DEVICE,
            "vehicle_id": EDGE.vehicle_id,
            "boot_id": str(forged_boot),
            "sequence": 7,
            "occurred_at": format_utc(T0),
            "clock_uncertainty_ms": 0,
            "event_type": "clock.tick",
            "source": "edge",
            "payload": {"due_at": format_utc(due)},
        }
    )
    assert store.receive(forged).status is ReceiptStatus.ACCEPTED
    live = LiveProjection(store, initial=_initial(), edge=EDGE_2)
    assert live._tick_unreduced == due
    assert live.tick(due) is True
    assert live.next_deadline() != due, (
        "tick() devolvió True, el único clock.tick es el ajeno y el plazo "
        f"{due.isoformat()} sigue vencido"
    )


# ---------------------------------------------------------------- V6-0011-02


def _aggregated_squat_then_panic(store: SqliteEventStore, panic: GuardianEvent) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert store.receive(_tamper(0, 10, "sim-tamper-01")).status is ReceiptStatus.ACCEPTED
    squat = _tamper(1, 11, "sim-tamper-01").model_copy(update={"event_id": _created_id(panic)})
    assert store.receive(squat).status is ReceiptStatus.AGGREGATED
    store.process_inbox()
    live.catch_up()
    _put(store, panic)
    live.catch_up()
    (created,) = _created(store, panic)
    assert created.event_id == uuid5(NS_DERIVED, f"{_created_id(panic)}:1")


@pytest.mark.xfail(
    strict=True,
    reason="V6-0011-02: _resolve recorre los candidatos y devuelve el primero libre sin "
    "mirar si un candidato posterior ya es este mismo derivado. Con V5-0011-01 corregido, "
    "el incident.created queda en el candidato 1 porque el 0 lo ocupa un recibo AGGREGATED; "
    "cuando ese recibo sale de los últimos AGGREGATED_RECEIPTS (4096 agregados más de la "
    "misma inundación), el candidato 0 queda libre y el reinicio escribe el incident.created "
    "otra vez, con secuencia nueva: dos incident.created del mismo pánico en el journal",
)
def test_v6_0011_02_derived_rewritten_after_the_aggregated_receipt_rotates(db: Path) -> None:
    policy = RetentionPolicy(flood_individual_limit=1)
    panic = _panic(0, 1)
    with SqliteEventStore.open(db, boot_id=BOOT, policy=policy) as store:
        _aggregated_squat_then_panic(store, panic)
        # La misma inundación sigue: 4096 agregados más sacan el recibo del ocupante.
        flood = [_tamper(n, 100_000 + n, "sim-tamper-01") for n in range(2, 2 + 4096)]
        receipts = store.receive_many(flood)
        assert {r.status for r in receipts} == {ReceiptStatus.AGGREGATED}
        assert not store.is_aggregated(_created_id(panic))
        store.process_inbox()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, policy=policy) as store:
        LiveProjection(store, initial=_initial(), edge=EDGE_2)
        created = _created(store, panic)
        assert len(created) == 1, (
            f"{len(created)} incident.created del mismo pánico: "
            f"{[(str(e.event_id), e.sequence) for e in created]}; "
            f"anomalías del edge={_own_anomalies(store)}"
        )


@pytest.mark.xfail(
    strict=True,
    reason="V6-0011-02, variante de la sospecha del verificador 5: el ocupante del "
    "candidato 0 está en el inbox cuando se resuelve el ID (el edge escribe el candidato 1) "
    "y después va a cuarentena (fila dañada). Ni event_json ni is_aggregated ven la "
    "cuarentena, y el store tampoco (_SQL_SEEN_EVENT_ID): el reinicio da el candidato 0 por "
    "libre y escribe el incident.created otra vez",
)
def test_v6_0011_02_derived_rewritten_after_its_squatter_goes_to_quarantine(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    panic = _panic(0, 1)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        _put(store, panic)
        squatter = _squatter(0, 50, _created_id(panic))
        assert store.receive(squatter).status is ReceiptStatus.ACCEPTED  # queda en el inbox
        real = SqliteEventStore.process_inbox
        armed = True

        def process_inbox(s: SqliteEventStore, limit: int | None = None) -> int:
            nonlocal armed
            if armed:
                # El ocupante se daña en disco después de que el edge resolvió el ID.
                armed = False
                _corrupt_inbox(s, squatter.event_id)
            return real(s, limit)

        monkeypatch.setattr(SqliteEventStore, "process_inbox", process_inbox)
        live.catch_up()
        monkeypatch.undo()
        assert len(store.quarantined()) == 1
        (created,) = _created(store, panic)
        assert created.event_id == uuid5(NS_DERIVED, f"{_created_id(panic)}:1")
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        LiveProjection(store, initial=_initial(), edge=EDGE_2)
        rows = _created(store, panic)
        assert len(rows) == 1, (
            f"{len(rows)} incident.created del mismo pánico: "
            f"{[(str(e.event_id), e.sequence) for e in rows]}"
        )


def test_verif6_rotation_constant_is_the_one_measured() -> None:
    """El test de rotación usa 4096 agregados: el valor real de ``AGGREGATED_RECEIPTS``."""
    assert _retention.AGGREGATED_RECEIPTS == 4096
