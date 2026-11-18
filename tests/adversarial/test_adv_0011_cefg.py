"""Tests adversariales del PR #11 (Sprint 3, PR B: proyección viva), enfoques C, E, F y G.

Cada test fija el comportamiento que la documentación exige (o que una invariante exige) y
hoy falla: ``xfail(strict=True)``. La aserción no se cambia; solo ian puede declarar
inválido un test (PRUEBAS_ADVERSARIALES §4). Hallazgos ADV-0011-51 en adelante.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support.events import BOOT, event_id, make_event
from _support.payloads import PAYLOADS
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import GuardianEvent
from guardian_domain.reducer import InputEvent, fold
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
    SensorStatus,
    state_hash,
)
from guardian_edge.projection import (
    NS_DERIVED,
    NS_TICK,
    EdgeIdentity,
    LiveProjection,
    format_utc,
    reduction_stream,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
FAR = datetime(2099, 1, 1, tzinfo=UTC)
EDGE_DEVICE = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_DEVICE, BOOT)
OWNER = ("sim-tenant", "sim-vehicle-01")
PANIC = {"input_id": "panic-1", "mode": "silent"}
MAX_SEQUENCE = 9007199254740991  # ``maximum`` de ``sequence`` en el schema


def _initial(*, parked: bool = True) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=parked, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _at(event: GuardianEvent, at: datetime) -> GuardianEvent:
    return event.model_copy(update={"occurred_at": format_utc(at)})


def _put(store: SqliteEventStore, *events: GuardianEvent) -> None:
    store.receive_many(list(events))
    store.process_inbox()


def _panic(eid: int, sequence: int = 0) -> GuardianEvent:
    return make_event(  # type: ignore[no-any-return]
        sequence, eid=eid, event_type="panic.pressed", payload=PANIC, source="sensor_board"
    )


def _security(live: LiveProjection) -> SecurityState:
    return live.committed_state.security


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "data" / "journal.sqlite3", boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- ADV-0011-51


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-51: un evento ajeno con device_id del edge y sequence máxima hace que "
    "derived_events lance ContractViolation; la proyección viva deja de reducir (también "
    "un pánico) y no vuelve a arrancar",
)
def test_adv_0011_51_foreign_event_with_edge_device_and_max_sequence_stalls_projection(
    tmp_path: Path,
) -> None:
    db = tmp_path / "data" / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        # Cualquier fuente puede declarar el device_id del edge: el schema dice que
        # ``source``/``device_id`` son coherencia, no autenticación.
        squatter = make_event(MAX_SEQUENCE, eid=50, device_id=EDGE_DEVICE)
        _put(store, squatter)
        live.catch_up()
        _put(store, _panic(60))
        live.catch_up()  # hoy: ContractViolation ($.sequence fuera de rango)
        assert live.state.security is SecurityState.INCIDENT
        assert "incident.created" in [e.event.event_type for e in store.journal_since()]
    # Reinicio del edge con el mismo store: tiene que arrancar.
    with SqliteEventStore.open(db, boot_id=UUID(int=0xB1)) as store:
        restarted = LiveProjection(store, initial=_initial(), edge=EDGE)
        assert restarted.state.security is SecurityState.INCIDENT


# ---------------------------------------------------------------- ADV-0011-52


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-52: has_event solo mira el event_id; un evento ajeno con el ID "
    "determinista de un derivado (uuid5 público) hace que el paso se dé por escrito y el "
    "incident.created del pánico nunca entra al journal (INV-03)",
)
def test_adv_0011_52_preempted_derived_ids_suppress_incident_created(
    store: SqliteEventStore,
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    panic_id = event_id(60)
    # NS_DERIVED es una constante del código: el ID de cada derivado de una causa conocida
    # se puede calcular antes de que exista.
    decoys = [
        make_event(i, eid=1, device_id="evil-01").model_copy(
            update={"event_id": uuid5(NS_DERIVED, f"{panic_id}:{i}")}
        )
        for i in range(6)
    ]
    _put(store, *decoys)
    live.catch_up()
    _put(store, _panic(60))
    live.catch_up()
    assert live.state.security is SecurityState.INCIDENT
    edge_events = [e.event for e in store.journal_since() if e.event.device_id == EDGE_DEVICE]
    created = [e for e in edge_events if e.event_type == "incident.created"]
    assert created, "el incidente abierto en el estado no tiene incident.created en el journal"
    assert str(created[0].causation_id) == str(panic_id)


# ---------------------------------------------------------------- ADV-0011-53


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-53: el ID del clock.tick es predecible (uuid5 sobre device, boot y "
    "secuencia); un evento ajeno con ese ID deja cada tick() en CONFLICT, tick() devuelve "
    "True sin reducir nada y la puerta pegada en marcha no se declara (R-040) nunca",
)
def test_adv_0011_53_preempted_tick_id_blocks_every_deadline(store: SqliteEventStore) -> None:
    live = LiveProjection(store, initial=_initial(parked=False), edge=EDGE)
    door = make_event(
        0,
        eid=10,
        event_type="door.opened",
        payload={"door": "cargo", "sensor_id": "door-cargo-1"},
        source="sensor_board",
    )
    _put(store, door)
    live.catch_up()
    due = live.next_deadline()
    assert due == T0 + timedelta(seconds=120)
    sequence = store.next_sequence(EDGE_DEVICE)
    tick_id = uuid5(NS_TICK, f"{EDGE_DEVICE}:{BOOT}:{sequence}")
    # Un evento sin efecto en las reglas (no produce derivados ni mueve la secuencia).
    decoy = make_event(
        0,
        eid=1,
        device_id="evil-01",
        event_type="ignition.changed",
        payload={"ignition_on": True},
        source="teltonika",
    ).model_copy(update={"event_id": tick_id})
    _put(store, decoy)
    live.catch_up()
    assert store.next_sequence(EDGE_DEVICE) == sequence
    wrote = [live.tick(due + timedelta(seconds=n)) for n in range(1, 4)]
    assert wrote == [True, True, True]  # dice que escribió las tres veces
    assert dict(live.state.sensors).get("door-cargo-1") is SensorStatus.STUCK


# ---------------------------------------------------------------- ADV-0011-54


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-54: un connectivity.* con occurred_at futuro envenena link_seen: "
    "después ninguna pérdida real de ese enlace se aplica (el evento de señal no mueve el "
    "reloj, ADV-0010-57, pero ahora sí ciega el enlace)",
)
def test_adv_0011_54_future_dated_signal_event_blinds_the_link() -> None:
    def ev(n: int, kind: str, payload: dict[str, Any], at: datetime) -> InputEvent:
        return InputEvent(UUID(int=n), kind, n, at, "teltonika", payload)

    restored_far = ev(1, "connectivity.restored", {"link": "cellular", "signal_dbm": -80}, FAR)
    later = T0 + timedelta(seconds=20)
    other = ev(2, "motion.changed", {"moving": False, "speed_kph": 0}, later)
    lost_now = ev(3, "connectivity.cellular_lost", {"link": "cellular", "signal_dbm": None}, later)
    state, _ = fold(_initial(), [restored_far, other, lost_now])
    # El reloj de reglas está en ``later``: la pérdida no llegó tarde, es la más nueva que
    # el edge puede creer. Debe reflejarse.
    assert state.clock == later
    assert state.connectivity is ConnectivityState.DEGRADED


# ---------------------------------------------------------------- ADV-0011-55


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-55: catch_up y health decodifican todas las anomalías en cada llamada; "
    "con miles de P0 en conflicto (no tienen tope) un catch_up sin nada nuevo pasa de los "
    "500 ms de P1 (QUALITY_GATES)",
)
def test_adv_0011_55_conflict_flood_makes_every_catch_up_slow(store: SqliteEventStore) -> None:
    _put(store, _panic(7))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    # Pánicos con el event_id de una fila del journal y contenido distinto: event_id_reused.
    # Los P0 que no son de inundación no tienen ANOMALY_FULL_LIMIT.
    flood = [
        make_event(
            1000 + i,
            eid=7,
            device_id=f"d{i % 30}",
            event_type="panic.pressed",
            payload={"input_id": f"p{i}", "mode": "silent"},
            source="sensor_board",
        )
        for i in range(1500)
    ]
    for start in range(0, len(flood), 250):
        _put(store, *flood[start : start + 250])
    assert len(store.anomalies()) >= 1500
    live.catch_up()
    started = time.perf_counter()
    live.catch_up()  # nada nuevo
    _ = live.health
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5, f"catch_up + health sin eventos nuevos: {elapsed * 1000:.0f} ms"


# ---------------------------------------------------------------- ADV-0011-56


class _ConcurrentWriter:
    """El store visto por la proyección, con el hilo escritor de la ingesta metiendo una
    ráfaga entre las dos lecturas de ``catch_up`` (``p0_conflict_marks`` y
    ``journal_since``): no hay instantánea común."""

    def __init__(self, store: SqliteEventStore) -> None:
        self._store = store
        self.burst: list[GuardianEvent] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def journal_since(self, position: int = 0) -> Iterator[Any]:
        if self.burst:
            burst, self.burst = self.burst, []
            for event in burst:
                _put(self._store, event)
        return self._store.journal_since(position)


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-56: catch_up lee las marcas y el journal en dos lecturas sin "
    "instantánea común; una marca registrada entre ambas se reduce después de filas que en "
    "el replay van detrás de ella: estado vivo != replay (INV-04)",
)
def test_adv_0011_56_mark_registered_between_reads_breaks_live_equals_replay(
    store: SqliteEventStore,
) -> None:
    view = _ConcurrentWriter(store)
    live = LiveProjection(view, initial=_initial(parked=True), edge=EDGE)  # type: ignore[arg-type]
    login = make_event(
        0,
        eid=7,
        event_type="identity.authenticated",
        payload=PAYLOADS["identity.authenticated"],
        source="edge",
    )
    _put(store, _at(login, T0 + timedelta(seconds=1)))
    live.catch_up()
    assert live.committed_state.driver is not None
    # Ráfaga que el escritor confirma mientras catch_up corre: primero un P0 en conflicto
    # (tamper con el event_id de la fila del login, con un instante muy posterior) y
    # después una puerta. En el replay la marca va antes que la puerta.
    tamper_conflict = make_event(
        5,
        eid=7,
        device_id="sim-device-02",
        event_type="tamper.detected",
        payload={"sensor_id": "enc-1", "kind": "enclosure_open"},
        source="sensor_board",
    )
    door = make_event(
        1,
        eid=22,
        event_type="door.opened",
        payload={"door": "cargo", "sensor_id": "door-cargo-1"},
        source="sensor_board",
    )
    view.burst = [
        _at(tamper_conflict, T0 + timedelta(days=30)),
        _at(door, T0 + timedelta(seconds=5)),
    ]
    live.catch_up()
    live.catch_up()
    assert store.p0_conflict_marks(), "el escenario necesita una marca de conflicto"
    replay, _ = fold(_initial(parked=True), reduction_stream(store, OWNER))
    # ADR-0017 decisión 1 e INV-04: el estado vivo es el de reducir reduction_stream del
    # mismo store.
    assert live.committed_state.security is replay.security
    assert state_hash(live.committed_state) == state_hash(replay)


# ---------------------------------------------------------------- ADV-0011-57


def _close_action(incident_id: UUID, eid: int, sequence: int) -> GuardianEvent:
    return make_event(  # type: ignore[no-any-return]
        sequence,
        eid=eid,
        device_id="sim-ops-01",
        event_type="incident.action",
        payload={
            "incident_id": str(incident_id),
            "action": "close",
            "actor_kind": "operator",
            "actor_ref": "opr-" + "2" * 32,
            "session_id": "00000000-0000-4000-8000-000000000003",
            "channel": "remote_signed",
        },
        source="edge",
    )


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-57: un pánico en conflicto (event_id_reused) abre un incidente con el "
    "incident_id uuid5(event_id:R-001) del incidente ya cerrado de la fila original: el "
    "journal tiene dos incident.created con el mismo incident_id, el segundo después del "
    "cierre del operador",
)
def test_adv_0011_57_conflict_panic_reuses_incident_id_of_closed_incident(
    store: SqliteEventStore,
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _at(_panic(7, 0), T0 + timedelta(seconds=1)))
    live.catch_up()
    (first,) = live.committed_state.incidents
    _put(store, _at(_close_action(first.incident_id, 30, 0), T0 + timedelta(seconds=2)))
    _put(store, _at(_close_action(first.incident_id, 31, 1), T0 + timedelta(seconds=3)))
    live.catch_up()
    assert live.committed_state.security is SecurityState.NORMAL
    assert first.incident_id in live.committed_state.closed_ids
    # Un botón que reinicia su generador de IDs (o un atacante) reusa el event_id.
    again = _at(
        _panic(7, 9).model_copy(update={"device_id": "sim-device-09"}), T0 + timedelta(seconds=60)
    )
    _put(store, again)
    live.catch_up()
    assert _security(live) is SecurityState.INCIDENT
    created = [
        e.event.payload for e in store.journal_since() if e.event.event_type == "incident.created"
    ]
    ids = [str(p["incident_id"]) for p in created]
    assert len(ids) == 2
    assert len(set(ids)) == 2, f"incident_id repetido después del cierre: {ids}"


# ---------------------------------------------------------------- ADV-0011-58


def _ignition(n: int) -> GuardianEvent:
    return _at(
        make_event(
            n,
            eid=100_000 + n,
            event_type="ignition.changed",
            payload={"ignition_on": n % 2 == 0},
            source="teltonika",
        ),
        T0 + timedelta(seconds=n),
    )


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-58: LiveProjection guarda cada Step (con su GuardianState) en _steps "
    "para siempre; la memoria del edge vivo crece con cada evento reducido y viola "
    "'RAM estable' de P1 (QUALITY_GATES)",
)
def test_adv_0011_58_live_projection_memory_grows_with_every_event(
    store: SqliteEventStore,
) -> None:
    import gc
    import tracemalloc

    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    batch = 250

    def feed(start: int, count: int) -> None:
        for first in range(start, start + count, batch):
            _put(store, *[_ignition(n) for n in range(first, first + batch)])
            live.catch_up()

    feed(0, 500)  # calentamiento
    gc.collect()
    tracemalloc.start()
    feed(500, 500)
    gc.collect()
    warm, _ = tracemalloc.get_traced_memory()
    feed(1000, 1500)
    gc.collect()
    after, _ = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    # Lo retenido por la proyección no debe crecer con el número de eventos reducidos.
    assert after - warm < 0.05 * max(warm, 1), f"{warm} -> {after} bytes"
    assert len(live.steps) < 1000, f"la proyección retiene {len(live.steps)} pasos"


# ---------------------------------------------------------------- ADV-0011-59


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0011-59: flood_evidence no filtra por identidad: tamper.detected de OTRO "
    "vehículo agregados en una ventana abierta entran como evidencia del vehículo del edge "
    "(cruce de identidad, contra ADV-0010-59)",
)
def test_adv_0011_59_foreign_vehicle_tamper_flood_becomes_local_evidence(
    store: SqliteEventStore,
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    foreign = [
        make_event(
            n,
            eid=5000 + n,
            device_id="other-board-01",
            event_type="tamper.detected",
            payload={"sensor_id": f"enc-{n % 2}", "kind": "enclosure_open"},
            source="sensor_board",
        ).model_copy(update={"vehicle_id": "other-vehicle-99", "tenant_id": "other-tenant"})
        for n in range(40)
    ]
    _put(store, *foreign)
    live.catch_up()
    assert store.open_flood_windows(), "el escenario necesita una ventana abierta"
    # Lo del otro vehículo no cuenta: ni el journal (owner) ni la ventana.
    assert live.committed_state.security is SecurityState.NORMAL
    assert live.state.security is SecurityState.NORMAL, live.state.security
    replay, _ = fold(_initial(), reduction_stream(store, OWNER))
    assert replay.security is SecurityState.NORMAL
