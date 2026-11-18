"""Pruebas del verificador del PR #11 (Sprint 3, PR B).

Dos grupos:

- Evidencia para los veredictos de ADV-0011-53, -58 y -07 (pasan): comprueban el
  comportamiento corregido sin tocar los tests originales del adversario.
- Problemas nuevos que las correcciones introdujeron (V0011-NN): ``xfail(strict=True)``
  con el motivo. Cada uno describe el comportamiento que exige la documentación citada.

Todo es sintético: identificadores, sesiones y referencias de operador inventados.
"""

from __future__ import annotations

import gc
import tracemalloc
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid5

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import ReceiptStatus, SqliteEventStore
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
    SensorStatus,
)
from guardian_edge.projection import (
    NS_TICK,
    EdgeIdentity,
    LiveProjection,
    format_utc,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE_DEVICE = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_DEVICE, BOOT)
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b1")
OPERATOR_REF = "opr-" + "0" * 31 + "7"


def _initial(*, parked: bool = True) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=parked, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _put(store: SqliteEventStore, *events: GuardianEvent) -> None:
    store.receive_many(list(events))
    store.process_inbox()


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "data" / "journal.sqlite3", boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- ADV-0011-53 (evidencia)


def _door_in_motion(store: SqliteEventStore) -> LiveProjection:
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
    return live


@pytest.mark.parametrize("preempted", [False, True])
def test_verif_0011_53_tick_with_taken_id_still_expires_the_deadline(
    store: SqliteEventStore, preempted: bool
) -> None:
    """Con o sin el ID del tic ocupado, el primer tic vence R-040 y después no queda plazo:
    la respuesta correcta de tres ``tick()`` es ``[True, False, False]``, también sin
    atacante. ``[True, True, True]`` (lo que exige el test del adversario) no lo da una
    implementación correcta."""
    live = _door_in_motion(store)
    due = live.next_deadline()
    assert due == T0 + timedelta(seconds=120)
    tick_id = uuid5(NS_TICK, f"{EDGE_DEVICE}:{BOOT}:{store.next_sequence(EDGE_DEVICE)}")
    if preempted:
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
    wrote = [live.tick(due + timedelta(seconds=n)) for n in range(1, 4)]
    assert wrote == [True, False, False]
    assert live.next_deadline() is None
    assert dict(live.state.sensors).get("door-cargo-1") is SensorStatus.STUCK
    ticks = [e.event for e in store.journal_since() if e.event.event_type == "clock.tick"]
    assert len(ticks) == 1
    assert (ticks[0].event_id == tick_id) is (not preempted)
    assert ("derived_id_taken" in live.reasons) is preempted


# ---------------------------------------------------------------- ADV-0011-58 (evidencia)


def _ignition(n: int) -> GuardianEvent:
    return make_event(
        n, event_type="ignition.changed", payload={"ignition_on": n % 2 == 0}, source="teltonika"
    ).model_copy(update={"occurred_at": format_utc(T0 + timedelta(seconds=n))})


def test_verif_0011_58_memory_is_flat_once_the_bounded_caches_are_warm(
    store: SqliteEventStore,
) -> None:
    """La memoria trazada deja de crecer después de ~2500 eventos (cachés de decodificación
    acotadas): de 2500 a 5000 eventos crece menos del 5 %. La medición del adversario
    (1000 a 2500) cae dentro del calentamiento de esas cachés."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)

    def feed(start: int, count: int) -> None:
        for first in range(start, start + count, 250):
            _put(store, *[_ignition(n) for n in range(first, first + 250)])
            live.catch_up()

    feed(0, 1000)
    gc.collect()
    tracemalloc.start()
    try:
        feed(1000, 1500)
        gc.collect()
        warm, _ = tracemalloc.get_traced_memory()
        feed(2500, 2500)
        gc.collect()
        after, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert after - warm < 0.05 * warm, f"{warm} -> {after} bytes"
    assert len(live.steps) == 256


# ---------------------------------------------------------------- ADV-0011-07 (evidencia)

DAY = timedelta(hours=24)
MAX = timedelta(hours=12)  # ``maintenance_max_s`` por defecto


def _opening(n: int, at: datetime, hours: float) -> InputEvent:
    return InputEvent(
        UUID(int=n),
        "maintenance.window_opened",
        n,
        at,
        "edge",
        {
            "window_id": str(UUID(int=0x1000 + n)),
            "authorized_by": OPERATOR_REF,
            "expires_at": format_utc(at + timedelta(hours=hours)),
            "reason": "repair",
        },
    )


def _worst_period(spans: list[tuple[datetime, datetime]]) -> timedelta:
    # Máximo de lo concedido en un periodo [a, a+24h), en todos los quiebres posibles.
    starts = {x - d for s, u in spans for x in (s, u) for d in (timedelta(0), DAY)}
    return max(
        (
            sum((max(min(u, a + DAY) - max(s, a), timedelta(0)) for s, u in spans), timedelta(0))
            for a in starts
        ),
        default=timedelta(0),
    )


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(
        st.tuples(st.integers(0, 4 * 24 * 60), st.integers(1, 14 * 60)), min_size=1, max_size=8
    )
)
def test_verif_0011_07_cap_holds_in_every_24h_period_and_grants_the_most_that_fits(
    plan: list[tuple[int, int]],
) -> None:
    """§6.3: en cualquier periodo de 24 h lo concedido no pasa de ``maintenance_max_s`` y
    una apertura que cabe recortada se concede recortada (no menos)."""
    state = _initial()
    at = T0
    spans: list[tuple[datetime, datetime]] = []
    for n, (gap_min, hours_min) in enumerate(plan, start=1):
        at += timedelta(minutes=gap_min)
        state = reduce(state, _opening(n, at, hours_min / 60)).state
        grant = next(
            (g for g in state.maintenance_grants if g.window_id == UUID(int=0x1000 + n)), None
        )
        asked = min(at + timedelta(minutes=hours_min), at + MAX)
        if grant is None:
            # No se concedió nada: ni un microsegundo cabía.
            assert _worst_period([*spans, (at, at + timedelta(microseconds=1))]) > MAX
            continue
        spans.append((grant.start, grant.until))
        assert grant.until <= asked
        assert _worst_period(spans) <= MAX
        if grant.until < asked:
            longer = [*spans[:-1], (grant.start, grant.until + timedelta(microseconds=1))]
            assert _worst_period(longer) > MAX, "se recortó más de lo necesario"


# ---------------------------------------------------------------- V0011-01


def _fill_general_space(store: SqliteEventStore) -> None:
    n = 0
    while True:
        receipt = store.receive(
            make_event(
                n,
                eid=10_000 + n,
                event_type="ignition.changed",
                payload={"ignition_on": True},
                source="teltonika",
            )
        )
        store.process_inbox()
        n += 1
        if receipt.status is ReceiptStatus.REFUSED:
            return


@pytest.mark.xfail(
    strict=True,
    reason="V0011-01: al reiniciar, _sequence se reconstruye en el orden de los pasos; un "
    "derivado que quedó REFUSED se reescribe con una secuencia que ya usaron derivados "
    "posteriores del propio edge: cada choque deja una anomalía sequence_reused del edge y "
    "con 64 choques el derivado no se escribe nunca y la salud queda FAULT",
)
def test_v0011_01_restart_rewrites_a_refused_derived_without_colliding_with_its_own(
    tmp_path: Path,
) -> None:
    db = tmp_path / "data" / "journal.sqlite3"
    reserve = 400_000
    tight = RetentionPolicy(
        total_bytes=reserve + 6000, p0_reserve_bytes=reserve, critical_reserve_bytes=reserve
    )
    with SqliteEventStore.open(db, boot_id=BOOT, policy=tight) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        _fill_general_space(store)
        live.catch_up()
        # Pánicos (CRITICAL): el primero abre el incidente; su security.state_changed
        # (PROTECTED) no cabe y queda pendiente. Los siguientes escriben incident.updated.
        for i in range(70):
            panic = make_event(
                i,
                eid=50_000 + i,
                device_id="sim-panic-01",
                event_type="panic.pressed",
                payload={"input_id": f"panic-{i % 3}", "mode": "silent"},
            )
            assert store.receive(panic).status is ReceiptStatus.ACCEPTED
            store.process_inbox()
            live.catch_up()
        assert live.unwritten == 1
    # Reinicio (corte de energía) con espacio liberado: el derivado pendiente se escribe.
    roomy = RetentionPolicy(
        total_bytes=reserve * 10, p0_reserve_bytes=reserve, critical_reserve_bytes=reserve
    )
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT, policy=roomy) as store:
        before = len(store.anomalies())
        edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, OTHER_BOOT)
        restarted = LiveProjection(store, initial=_initial(), edge=edge)
        own = [a for a in store.anomalies()[before:] if a.device_id == EDGE_DEVICE]
        types = [
            e.event.event_type for e in store.journal_since() if e.event.device_id == EDGE_DEVICE
        ]
        assert own == [], f"{len(own)} anomalías sequence_reused de los derivados del edge"
        assert "security.state_changed" in types
        assert restarted.reasons == ()


# ---------------------------------------------------------------- V0011-02


@pytest.mark.xfail(
    strict=True,
    reason="V0011-02: con LINK_REORDER_WINDOW un connectivity.restored que llega más de 5 "
    "min tarde se aplica en orden de llegada y tapa una pérdida real posterior sin plazo "
    "(antes se ignoraba); el residual documentado es 'hasta 5 min'",
)
def test_v0011_02_late_restored_older_than_the_window_does_not_hide_a_newer_loss() -> None:
    def ev(n: int, kind: str, payload: dict[str, object], s: float) -> InputEvent:
        return InputEvent(UUID(int=n), kind, n, T0 + timedelta(seconds=s), "teltonika", payload)

    def still(n: int, s: float) -> InputEvent:
        return ev(n, "motion.changed", {"moving": False, "speed_kph": 0}, s)

    events = [
        still(1, 900),
        ev(2, "connectivity.restored", {"link": "cellular", "signal_dbm": -80}, 950),
        ev(3, "connectivity.cellular_lost", {"link": "cellular", "signal_dbm": None}, 1000),
        still(4, 1001),
        # Llega tarde (reintento de la fuente): ocurrió 400 s antes de la pérdida.
        ev(5, "connectivity.restored", {"link": "cellular", "signal_dbm": -80}, 600),
        still(6, 1001 + 3600),
    ]
    state, _ = fold(_initial(), events)
    # El reloj de reglas está una hora después; la pérdida de t=1000 es lo último que pasó.
    assert state.clock == T0 + timedelta(seconds=4601)
    assert "cellular" in state.lost_links
    assert state.connectivity is ConnectivityState.DEGRADED
