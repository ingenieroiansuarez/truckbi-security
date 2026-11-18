"""Pruebas adversariales del PR #11 (Sprint 3, PR B), enfoques A, B y H.

Cada test describe el comportamiento que exige la documentación citada (ADR-0017,
SPRINT-03-PLAN §6) o una invariante de METODOLOGIA §9 y falla contra la implementación
revisada. Están marcados ``xfail(strict=True)`` para que la suite siga en verde mientras el
hallazgo esté abierto y avise (XPASS -> falla) cuando se corrija.

Todo es sintético: identificadores, sesiones y referencias de operador inventados.
"""

from __future__ import annotations

import inspect
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support import projection_child
from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import JournalCorrupted, ReceiptStatus, SqliteEventStore
from guardian_contracts import GuardianEvent
from guardian_domain.reducer import InputEvent, fold, reduce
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
    format_utc,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", "sim-edge-01", BOOT)
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b1")
PANIC = {"input_id": "panic-1", "mode": "silent"}
OPERATOR_REF = "opr-" + "0" * 31 + "2"
SESSION = "00000000-0000-4000-8000-0000000000aa"


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _at(event: GuardianEvent, seconds: float) -> GuardianEvent:
    return event.model_copy(update={"occurred_at": format_utc(T0 + timedelta(seconds=seconds))})


def _uid(n: int) -> UUID:
    return UUID(int=n)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        yield s


def _close_action(incident_id: UUID, eid: int) -> GuardianEvent:
    return make_event(
        0,
        eid=eid,
        device_id="sim-operator-01",
        event_type="incident.action",
        source="edge",
        payload={
            "incident_id": str(incident_id),
            "action": "close",
            "actor_kind": "operator",
            "actor_ref": OPERATOR_REF,
            "session_id": SESSION,
            "channel": "remote_signed",
        },
    )


# ---------------------------------------------------------------- ADV-0011-01


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-01: un P0 en conflicto se reduce antes que filas que llegaron antes "
    "(pendientes en el inbox del mismo lote); un pánico posterior a un cierre queda absorbido",
)
def test_adv_0011_01_conflict_panic_after_close_in_same_batch_opens_incident(
    store: SqliteEventStore,
) -> None:
    store.receive(_at(make_event(0, eid=1, event_type="panic.pressed", payload=PANIC), 1))
    store.process_inbox()
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert live.state.security is SecurityState.INCIDENT
    incident = live.state.incidents[0].incident_id
    # Un lote del ingest (receive_many + process_inbox): primero el cierre del operador y
    # después un pánico nuevo cuya secuencia ya está usada (reinicio del botón): CONFLICT.
    close = _at(_close_action(incident, 2), 5)
    panic_again = _at(make_event(0, eid=3, event_type="panic.pressed", payload=PANIC), 6)
    receipts = store.receive_many([close, panic_again])
    assert [r.status for r in receipts] == [ReceiptStatus.ACCEPTED, ReceiptStatus.CONFLICT]
    store.process_inbox()
    live.catch_up()
    # En orden de llegada: cierre -> RECOVERY y luego el pánico abre un incidente nuevo.
    # Es lo que pasa si el pánico NO está en conflicto (control al final).
    assert live.state.security is SecurityState.INCIDENT


def test_adv_0011_01_control_same_batch_without_conflict(store: SqliteEventStore) -> None:
    store.receive(_at(make_event(0, eid=1, event_type="panic.pressed", payload=PANIC), 1))
    store.process_inbox()
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    incident = live.state.incidents[0].incident_id
    close = _at(_close_action(incident, 2), 5)
    panic_again = _at(make_event(1, eid=3, event_type="panic.pressed", payload=PANIC), 6)
    store.receive_many([close, panic_again])
    store.process_inbox()
    live.catch_up()
    assert live.state.security is SecurityState.INCIDENT


# ---------------------------------------------------------------- ADV-0011-02


@pytest.mark.xfail(
    strict=True,
    raises=JournalCorrupted,
    reason="ADV-0011-02: con la base vuelta atrás la proyección viva no se puede construir "
    "(journal_since lanza): el reducer del edge queda detenido y FAULT nunca se informa",
)
def test_adv_0011_02_rolled_back_store_still_projects_and_reports_fault(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        s.receive(make_event(0))
        s.process_inbox()
    old = db.read_bytes()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        s.receive(make_event(1))
        s.process_inbox()
    db.write_bytes(old)
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        assert live.health is HealthState.FAULT  # ADR-0017 decisión 5
        s.receive(
            make_event(0, eid=50, device_id="panic-dev", event_type="panic.pressed", payload=PANIC)
        )
        s.process_inbox()
        live.catch_up()
        assert live.state.security is SecurityState.INCIDENT


# ---------------------------------------------------------------- ADV-0011-03


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-03: un evento con el device_id del edge y la secuencia máxima del schema "
    "hace que cada derivado posterior viole el contrato: catch_up y el reinicio lanzan",
)
def test_adv_0011_03_spoofed_edge_sequence_does_not_stop_the_reducer(
    store: SqliteEventStore,
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    spoof = make_event(
        9007199254740991,
        eid=77,
        device_id=EDGE.device_id,
        event_type="ignition.changed",
        payload={"ignition_on": True},
    )
    assert store.receive(spoof).status is ReceiptStatus.ACCEPTED
    store.process_inbox()
    live.catch_up()
    store.receive(make_event(0, eid=78, event_type="panic.pressed", payload=PANIC))
    store.process_inbox()
    live.catch_up()  # hoy: ContractViolation ($.sequence fuera de rango)
    assert live.state.security is SecurityState.INCIDENT
    restarted = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert restarted.state.security is SecurityState.INCIDENT


# ---------------------------------------------------------------- ADV-0011-04


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-04: has_event toma cualquier evento con el event_id del derivado como "
    "'ya escrito'; un evento de otra fuente con ese ID suprime el incident.created",
)
def test_adv_0011_04_foreign_event_with_derived_id_does_not_suppress_derived(
    store: SqliteEventStore,
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    cause = UUID("00000000-0000-4000-8000-000000000001")  # event_id del pánico de abajo
    planted = [
        make_event(i, device_id="attacker-01").model_copy(
            update={"event_id": uuid5(NS_DERIVED, f"{cause}:{i}")}
        )
        for i in range(4)
    ]
    assert all(r.status is ReceiptStatus.ACCEPTED for r in store.receive_many(planted))
    store.process_inbox()
    store.receive(make_event(0, eid=1, event_type="panic.pressed", payload=PANIC))
    store.process_inbox()
    live.catch_up()
    assert live.state.security is SecurityState.INCIDENT
    edge_types = [
        e.event.event_type for e in store.journal_since() if e.event.device_id == EDGE.device_id
    ]
    # INV-03 / §6.1: el incidente abierto tiene su incident.created en el journal.
    assert "incident.created" in edge_types


# ---------------------------------------------------------------- ADV-0011-05


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-05: tick() devuelve True aunque el store rechazó el clock.tick (REFUSED); "
    "el plazo nunca vence y el runner termina en 'demasiados tics'",
)
def test_adv_0011_05_tick_reports_false_when_the_store_refuses_it(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT, policy=RetentionPolicy(total_bytes=8000)) as s:
        s.receive(
            make_event(
                0,
                eid=1,
                event_type="tamper.detected",
                payload={"sensor_id": "s1", "kind": "enclosure_open"},
            )
        )
        s.process_inbox()
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        n = 1
        while True:  # llena el espacio de contexto (P1), la clase de clock.tick
            receipt = s.receive(
                make_event(
                    n, eid=100 + n, event_type="ignition.changed", payload={"ignition_on": True}
                )
            )
            s.process_inbox()
            n += 1
            if receipt.status is ReceiptStatus.REFUSED:
                break
        live.catch_up()
        due = live.next_deadline()
        assert due is not None
        wrote = live.tick(due)
        ticks = sum(e.event.event_type == "clock.tick" for e in s.journal_since())
        # §6.5: "Devuelve si escribió".
        assert wrote == (ticks > 0)


# ---------------------------------------------------------------- ADV-0011-06


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-06: link_seen guarda el occurred_at del evento de señal; uno fechado en "
    "el futuro congela el enlace: toda pérdida real posterior se ignora",
)
def test_adv_0011_06_future_signal_does_not_freeze_the_link() -> None:
    poisoned = InputEvent(
        _uid(1),
        "connectivity.restored",
        0,
        datetime(9000, 1, 1, tzinfo=UTC),
        "simulation",
        {"link": "cellular", "signal_dbm": -80},
    )
    lost = InputEvent(
        _uid(2),
        "connectivity.cellular_lost",
        1,
        T0 + timedelta(seconds=10),
        "simulation",
        {"link": "cellular", "signal_dbm": None},
    )
    state, _ = fold(_initial(), [poisoned, lost])
    # Un evento de señal no mueve el reloj (ADV-0010-57): el reloj sigue en T0, y la
    # pérdida de t=10 es la más nueva en ese reloj.
    assert state.clock == T0
    assert "cellular" in state.lost_links


# ---------------------------------------------------------------- ADV-0011-07


def _window(eid: int, window: int, at: datetime, hours: float) -> InputEvent:
    return InputEvent(
        _uid(eid),
        "maintenance.window_opened",
        eid,
        at,
        "edge",
        {
            "window_id": str(_uid(0x1000 + window)),
            "authorized_by": OPERATOR_REF,
            "expires_at": format_utc(at + timedelta(hours=hours)),
            "reason": "repair",
        },
    )


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-07: el tope acumulado suma lo concedido en las 24 h hacia atrás más la "
    "concesión nueva hacia adelante; recorta ventanas que caben en todo periodo de 24 h",
)
def test_adv_0011_07_daily_maintenance_that_fits_every_24h_period_is_granted() -> None:
    # Día 1: 00:00-12:00. Día 2: 00:00-12:00. Ningún periodo de 24 h suma más de 12 h.
    first = _window(1, 1, T0, 12)
    second = _window(2, 2, T0 + timedelta(hours=24), 12)
    state = reduce(reduce(_initial(), first).state, second).state
    granted = {w.window_id: w.until for w in state.maintenance}
    assert granted.get(_uid(0x1002)) == T0 + timedelta(hours=36)


# ---------------------------------------------------------------- ADV-0011-08


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-08: el L4 de kill -9 solo produce pasos de un derivado sin tics ni "
    "marcas de conflicto; no prueba la escritura parcial, el tic ni la fórmula con mark_id",
)
def test_adv_0011_08_l4_child_exercises_ticks_conflicts_and_multi_derived_steps() -> None:
    source = inspect.getsource(projection_child)
    kinds: tuple[Any, ...] = projection_child.KINDS
    assert ".tick(" in source  # §6.7: kill -9 entre el tic y su catch_up
    assert "panic.pressed" in kinds or "sequence_reused" in source  # marcas (mark_id)
    assert "tamper.detected" in kinds or "panic.pressed" in kinds  # pasos con >1 derivado


# ---------------------------------------------------------------- ADV-0011-09


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-09: un P0 en conflicto no es confiable (§6.3) pero su occurred_at mueve "
    "el reloj de reglas y aplica vencimientos (SUSPICIOUS -> NORMAL)",
)
def test_adv_0011_09_untrusted_conflict_event_does_not_move_the_rule_clock() -> None:
    tamper = InputEvent(
        _uid(1),
        "tamper.detected",
        0,
        T0,
        "simulation",
        {"sensor_id": "s1", "kind": "enclosure_open"},
    )
    state = reduce(_initial(), tamper).state
    assert state.security is SecurityState.SUSPICIOUS
    forged = InputEvent(
        _uid(2),
        "identity.authenticated",
        0,
        T0 + timedelta(hours=2),
        "simulation",
        {"session_id": SESSION},
        conflict=True,
    )
    after = reduce(state, forged).state
    assert after.health is HealthState.DEGRADED  # R-042 sí se aplica
    assert after.security is SecurityState.SUSPICIOUS
