"""Pruebas del verificador 2 del PR #11 (Sprint 3, PR B), sobre ``3894de5``.

Dos grupos:

- Evidencia para los veredictos de V0011-01 a -04 (pasan).
- Problemas nuevos (V2-0011-NN): ``xfail(strict=True)`` con el motivo. Cada uno falla por
  la aserción del defecto con ``--runxfail``. Solo ian puede declarar inválido un test.

Todo es sintético: identificadores, sensores y dispositivos inventados.
"""

from __future__ import annotations

import gc
import tracemalloc
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import (
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
)
from guardian_contracts import GuardianEvent
from guardian_domain.reducer import InputEvent, fold
from guardian_domain.retention import RetentionPolicy
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge.projection import EdgeIdentity, LiveProjection

T0 = datetime(2026, 1, 1, tzinfo=UTC)
FAR = datetime(9000, 1, 1, tzinfo=UTC)
EDGE_DEVICE = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_DEVICE, BOOT)
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b2")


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


def _at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def _ev(n: int, kind: str, payload: dict[str, Any], at: datetime) -> InputEvent:
    return InputEvent(UUID(int=n), kind, n, at, "teltonika", payload)


def _restored(n: int, at: datetime) -> InputEvent:
    return _ev(n, "connectivity.restored", {"link": "cellular", "signal_dbm": -80}, at)


def _lost(n: int, at: datetime) -> InputEvent:
    return _ev(n, "connectivity.cellular_lost", {"link": "cellular", "signal_dbm": None}, at)


def _still(n: int, at: datetime) -> InputEvent:
    return _ev(n, "motion.changed", {"moving": False, "speed_kph": 0}, at)


def _panic(sequence: int, eid: int) -> GuardianEvent:
    return make_event(
        sequence,
        eid=eid,
        device_id="sim-panic-01",
        event_type="panic.pressed",
        payload={"input_id": f"panic-{sequence % 3}", "mode": "silent"},
    )


def _edge_rows(store: SqliteEventStore) -> list[GuardianEvent]:
    return [e.event for e in store.journal_since() if e.event.device_id == EDGE_DEVICE]


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "data" / "journal.sqlite3", boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- V0011-01 / -04 (evidencia)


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


def test_verif2_0011_restart_after_refused_is_idempotent_and_matches_next_sequence(
    tmp_path: Path,
) -> None:
    """V0011-01 con dos reinicios: el primero escribe el derivado pendiente sin anomalías
    propias; el segundo no escribe nada. Al terminar el ``catch_up`` del arranque, la
    secuencia propia coincide con ``next_sequence`` (§6.5, V0011-04)."""
    db = tmp_path / "data" / "journal.sqlite3"
    reserve = 400_000
    tight = RetentionPolicy(
        total_bytes=reserve + 6000, p0_reserve_bytes=reserve, critical_reserve_bytes=reserve
    )
    with SqliteEventStore.open(db, boot_id=BOOT, policy=tight) as s:
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        _fill_general_space(s)
        live.catch_up()
        for i in range(70):
            assert s.receive(_panic(i, 50_000 + i)).status is ReceiptStatus.ACCEPTED
            s.process_inbox()
            live.catch_up()
        assert live.unwritten == 1
    roomy = RetentionPolicy(
        total_bytes=reserve * 10, p0_reserve_bytes=reserve, critical_reserve_bytes=reserve
    )
    for boot in (OTHER_BOOT, UUID("00000000-0000-4000-8000-0000000000b3")):
        with SqliteEventStore.open(db, boot_id=boot, policy=roomy) as s:
            before_anomalies = len(s.anomalies())
            before_rows = len(_edge_rows(s))
            edge = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, boot)
            restarted = LiveProjection(s, initial=_initial(), edge=edge)
            assert len(s.anomalies()) == before_anomalies
            assert restarted.reasons == ()
            assert restarted.unwritten == 0
            assert restarted._sequence == s.next_sequence(EDGE_DEVICE)
            written = len(_edge_rows(s)) - before_rows
            assert written == (1 if boot == OTHER_BOOT else 0)
    types = [e.event_type for e in _edge_rows_of(db, roomy)]
    assert types.count("security.state_changed") == 1


def _edge_rows_of(db: Path, policy: RetentionPolicy) -> list[GuardianEvent]:
    with SqliteEventStore.open(
        db, boot_id=UUID("00000000-0000-4000-8000-0000000000b4"), policy=policy
    ) as s:
        return _edge_rows(s)


# ---------------------------------------------------------------- INV-02 (evidencia)

_LINK_KINDS = ("connectivity.cellular_lost", "connectivity.gnss_lost", "connectivity.restored")


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(
        st.tuples(
            st.sampled_from((*_LINK_KINDS, "clock.tick")),
            st.sampled_from(("cellular", "gnss")),
            st.one_of(st.integers(-7200, 7200), st.just(10**10)),
        ),
        min_size=1,
        max_size=30,
    ),
    st.booleans(),
)
def test_verif2_0011_inv02_link_events_alone_never_alert(
    plan: list[tuple[str, str, int]], parked: bool
) -> None:
    """INV-02 con la regla nueva de enlace (``_credible_link``): solo eventos de enlace,
    con fechas atrasadas, adelantadas o lejanas en el futuro, y tics, nunca llevan la
    seguridad más allá de NORMAL ni abren incidentes."""
    events: list[InputEvent] = []
    for n, (kind, link, offset) in enumerate(plan, start=1):
        at = FAR if offset == 10**10 else _at(3600 + offset)
        if kind == "clock.tick":
            events.append(
                InputEvent(UUID(int=n), kind, n, at, "edge", {"due_at": "2026-01-01T00:00:00Z"})
            )
            continue
        if kind == "connectivity.restored":
            payload: dict[str, Any] = {"link": link, "signal_dbm": -80}
        else:
            lost = "cellular" if kind.endswith("cellular_lost") else "gnss"
            payload = {"link": lost, "signal_dbm": None}
        events.append(_ev(n, kind, payload, at))
    state, _ = fold(_initial(parked=parked), events)
    assert state.security is SecurityState.NORMAL
    assert state.incidents == ()


# ---------------------------------------------------------------- V2-0011-01


@pytest.mark.xfail(
    strict=True,
    reason="V2-0011-01: _credible_link compara con el reloj de reglas, que un solo evento "
    "que no es de señal fechado en el futuro adelanta; con ese reloj, un "
    "connectivity.restored fechado en el futuro vuelve a congelar el enlace sin plazo "
    "(ADV-0011-54 reabierto; con 42f838f la pérdida sí se aplicaba)",
)
def test_v2_0011_01_future_clock_lets_a_future_restored_freeze_the_link() -> None:
    events = [
        _still(1, FAR),  # adelanta el reloj de reglas
        _restored(2, FAR),  # ``link_seen`` en el futuro, "creíble" frente a ese reloj
        _lost(3, _at(20)),  # la pérdida real
        _still(4, _at(30)),
    ]
    state, _ = fold(_initial(), events)
    assert state.clock == FAR
    assert "cellular" in state.lost_links
    assert state.connectivity is ConnectivityState.DEGRADED


# ---------------------------------------------------------------- V2-0011-02


@pytest.mark.xfail(
    strict=True,
    reason="V2-0011-02: con el vehículo quieto el reloj de reglas no avanza (los eventos de "
    "señal y los latidos no lo mueven); una pérdida real más de 5 min después del último "
    "evento que no es de señal queda 'adelantada' y un restored atrasado más de 5 min la "
    "tapa sin plazo: V0011-02 solo se cierra con el reloj al día",
)
def test_v2_0011_02_parked_clock_lag_lets_a_late_restored_hide_a_loss() -> None:
    events = [
        _still(1, _at(900)),  # último evento que mueve el reloj: estacionado, nada más pasa
        _restored(2, _at(800)),
        _lost(3, _at(1300)),  # pérdida real, 400 s después del último evento del reloj
        _restored(4, _at(950)),  # reintento de la fuente: 350 s más viejo que la pérdida
        _still(5, _at(1300 + 3600)),  # una hora después el reloj ya pasó la pérdida
    ]
    state, _ = fold(_initial(), events)
    assert state.clock == _at(4900)
    assert "cellular" in state.lost_links
    assert state.connectivity is ConnectivityState.DEGRADED


# ---------------------------------------------------------------- V2-0011-03


@pytest.mark.xfail(
    strict=True,
    reason="V2-0011-03: los derivados se juntan en memoria y se escriben al final del "
    "catch_up; un error del store a mitad del recorrido descarta los de los pasos ya "
    "reducidos (el cursor y el estado ya avanzaron), sin unwritten ni motivo de salud: el "
    "incident.created de un pánico no llega al journal hasta un reinicio (con 42f838f sí)",
)
def test_v2_0011_03_store_error_mid_catch_up_loses_earlier_derived(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    door = make_event(
        0,
        eid=2,
        event_type="door.opened",
        payload={"door": "cargo", "sensor_id": "door-cargo-1"},
        source="sensor_board",
    )
    _put(store, _panic(0, 1), door)
    real = SqliteEventStore.event_json
    calls = 0

    def flaky(self: SqliteEventStore, event_id: UUID) -> dict[str, Any] | None:
        # Un error de E/S pasajero en la tercera lectura: la del primer derivado de la
        # puerta, después de resolver los dos del pánico.
        nonlocal calls
        calls += 1
        if calls == 3:
            raise StoreError("error de SQLite: OperationalError")
        return real(self, event_id)

    monkeypatch.setattr(SqliteEventStore, "event_json", flaky)
    with pytest.raises(StoreError):
        live.catch_up()
    monkeypatch.setattr(SqliteEventStore, "event_json", real)
    live.catch_up()  # el siguiente lote: el store ya responde
    assert live.state.security is SecurityState.INCIDENT
    created = [e for e in _edge_rows(store) if e.event_type == "incident.created"]
    lost_silently = live.unwritten == 0 and live.health is HealthState.HEALTHY
    assert created or not lost_silently, "el incidente no está en el journal y la salud es HEALTHY"
    assert created


# ---------------------------------------------------------------- V2-0011-04


def _power(n: int) -> GuardianEvent:
    return make_event(
        n,
        eid=1000 + n,
        device_id="sim-power-01",
        event_type="power.main_lost" if n % 2 == 0 else "power.main_restored",
        payload={"main_voltage_mv": None, "backup_soc_pct": 80},
        source="teltonika",
    )


def _restart_peak(tmp_path: Path, count: int) -> tuple[int, int]:
    # Un journal con entradas cuyos derivados no están (por ejemplo, escrito sin proyección
    # o con los derivados rechazados por espacio) y una proyección nueva sobre él.
    with SqliteEventStore.open(tmp_path / f"d{count}" / "j.sqlite3", boot_id=BOOT) as s:
        events = [_power(n) for n in range(count)]
        for first in range(0, count, 250):
            _put(s, *events[first : first + 250])
        gc.collect()
        tracemalloc.start()
        try:
            LiveProjection(s, initial=_initial(), edge=EDGE)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        return peak, len(_edge_rows(s))


@pytest.mark.xfail(
    strict=True,
    reason="V2-0011-04: el arranque junta todos los derivados que faltan en una lista y los "
    "escribe en una sola transacción; el pico de memoria crece unos 5 KB por derivado "
    "pendiente (con 42f838f era plano)",
)
def test_v2_0011_04_restart_peak_memory_grows_with_missing_derived(tmp_path: Path) -> None:
    # Más de ``STEPS_KEPT`` pasos en los dos: los pasos retenidos y las cachés ya llenaron
    # su tope (con 42f838f, 500 y 1500 entradas dan casi el mismo pico).
    small, small_rows = _restart_peak(tmp_path, 500)
    large, large_rows = _restart_peak(tmp_path, 1500)
    assert large_rows > 2 * small_rows
    assert large < 1.25 * small, f"pico {small} -> {large} bytes"
