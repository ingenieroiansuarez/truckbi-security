"""Pruebas del verificador 8 del PR #11 (Sprint 3, PR B), sobre ``be1aec4``.

Dos grupos:

- Evidencia para los veredictos de V7-0011-01 y del desborde de fechas de la revisión
  automática del PR, y para lo revisado sin problema (pasan).
- Problemas nuevos (V8-0011-NN): ``xfail(strict=True)`` con el motivo. Cada uno falla por
  la aserción del defecto con ``--runxfail``. Solo ian puede declarar inválido un test.

La corrupción de una fila se simula escribiendo la tabla con la conexión del propio store
(lo que deja un byte cambiado en disco). Un ``kill -9`` se simula con el ``fault_hook``
real del store en ``after_commit``. Todo es sintético: identificadores, sensores y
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
from guardian_contracts import GuardianEvent
from guardian_domain import reducer
from guardian_domain.reducer import LINK_REORDER_WINDOW, InputEvent, fold, reduce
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
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b8")
EDGE_2 = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, OTHER_BOOT)
THIRD_BOOT = UUID("00000000-0000-4000-8000-0000000000c8")
EDGE_3 = EdgeIdentity(EDGE.tenant_id, EDGE.vehicle_id, EDGE_DEVICE, THIRD_BOOT)


def _initial(at: datetime = T0) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=at,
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


def _nth(panic: GuardianEvent, attempt: int) -> UUID:
    return uuid5(NS_DERIVED, f"{_created_id(panic)}:{attempt}")


def _corrupt(store: SqliteEventStore, table: str, event_id: UUID) -> None:
    """Un byte cambiado en disco en la fila (la huella ya no coincide)."""
    store._live().execute(
        f"UPDATE {table} SET raw_sha256 = ? WHERE event_id = ?",  # noqa: S608 - tabla fija
        ("0" * 64, str(event_id)),
    )


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- evidencia: V7-0011-01


def test_verif8_v7_01_damaged_squatter_on_candidate_0_with_derived_on_1_is_not_rewritten(
    store: SqliteEventStore,
) -> None:
    """La pregunta del encargo: ``continue`` ante ``JournalCorrupted`` en el candidato 0 de
    un derivado ya escrito en el candidato 1. El derivado se reconoce en el 1 y no se
    escribe otra vez; la fila dañada no se toma como libre."""
    panic = _panic(0, 1)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    c0 = _created_id(panic)
    _put(store, _squatter(0, 50, c0))
    _put(store, panic)
    live.catch_up()
    (created,) = _created(store, panic)
    assert created.event_id == _nth(panic, 1)
    rows, sequence = len(_edge_rows(store)), live._sequence
    # El ocupante del 0 pasa a ser una fila dañada del inbox (se borra del journal sin
    # reabrir, se recibe otra vez y se daña): ahora ``event_json(c0)`` lanza.
    store._live().execute("DELETE FROM journal WHERE event_id = ?", (str(c0),))
    store.receive(_squatter(1, 51, c0))
    _corrupt(store, "inbox", c0)
    with pytest.raises(JournalCorrupted):
        store.event_json(c0)
    again = LiveProjection(store, initial=_initial(), edge=EDGE_2)
    assert len(_edge_rows(store)) == rows
    assert len(_created(store, panic)) == 1
    assert again._sequence == sequence
    assert again.reasons == ("derived_id_taken",)


def test_verif8_v7_01_damaged_journal_row_on_candidate_0_writes_nothing(
    store: SqliteEventStore,
) -> None:
    """``continue`` también toma una fila dañada del **journal** (no solo del inbox). En el
    constructor, el derivado propio dañado en el candidato 0 lleva a elegir el candidato 1,
    pero la lectura del journal llega a esa fila y lanza antes de escribir (los derivados
    del reinicio se escriben al final): no queda un segundo ``incident.created``."""
    panic = _panic(0, 1)
    _put(store, panic)
    LiveProjection(store, initial=_initial(), edge=EDGE)
    (created,) = _created(store, panic)
    assert created.event_id == _created_id(panic)
    rows = store._live().execute("SELECT COUNT(*) FROM journal").fetchone()[0]
    _corrupt(store, "journal", created.event_id)
    with pytest.raises(JournalCorrupted):
        LiveProjection(store, initial=_initial(), edge=EDGE_2)
    assert store._live().execute("SELECT COUNT(*) FROM journal").fetchone()[0] == rows
    assert store._live().execute("SELECT COUNT(*) FROM inbox").fetchone()[0] == 0


def test_verif8_v7_01_damaged_squatter_on_candidate_0_live(store: SqliteEventStore) -> None:
    """En vivo, una fila dañada del inbox en el candidato 0: el derivado va al 1, la fila
    a cuarentena y vivo = replay."""
    panic = _panic(0, 1)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive(panic)
    store.receive(_squatter(0, 50, _created_id(panic)))
    store.process_inbox(limit=1)
    _corrupt(store, "inbox", _created_id(panic))
    live.catch_up()
    (created,) = _created(store, panic)
    assert created.event_id == _nth(panic, 1)
    assert len(store.quarantined()) == 1
    assert live.reasons == ("derived_id_taken",)
    assert live.state == _replay(store)


# ---------------------------------------------------------------- evidencia: desborde


_US = timedelta(microseconds=1)


def _old_credible_link(seen: datetime, at: datetime, clock: datetime) -> bool:
    """La versión de ``9e392ff`` (antes de la corrección)."""
    return seen - LINK_REORDER_WINDOW <= at or seen <= clock + LINK_REORDER_WINDOW


@pytest.mark.parametrize(
    "lag", [LINK_REORDER_WINDOW - _US, LINK_REORDER_WINDOW, LINK_REORDER_WINDOW + _US]
)
@pytest.mark.parametrize(
    "ahead",
    [
        -LINK_REORDER_WINDOW,
        -_US,
        timedelta(0),
        LINK_REORDER_WINDOW - _US,
        LINK_REORDER_WINDOW,
        LINK_REORDER_WINDOW + _US,
    ],
)
def test_verif8_credible_link_matches_the_old_one_on_the_window_edges(
    lag: timedelta, ahead: timedelta
) -> None:
    """``seen - at`` contra ``seen - W <= at`` y ``seen - clock`` contra
    ``seen <= clock + W``: el mismo resultado en los bordes exactos (±1 µs), también con
    ``clock > seen`` (``ahead`` negativo)."""
    seen = T0
    at, clock = seen - lag, seen - ahead
    assert reducer._credible_link(seen, at, clock) is _old_credible_link(seen, at, clock)


@pytest.mark.parametrize(
    ("seen", "at", "clock"),
    [
        (datetime(1, 1, 1, 0, 1, tzinfo=UTC), datetime(1, 1, 1, tzinfo=UTC), T0),
        (
            datetime.max.replace(tzinfo=UTC),
            datetime(9999, 12, 31, tzinfo=UTC),
            datetime(9999, 12, 31, 23, 59, tzinfo=UTC),
        ),
        (
            datetime.max.replace(tzinfo=UTC),
            datetime(1, 1, 1, tzinfo=UTC),
            datetime.max.replace(tzinfo=UTC),
        ),
    ],
)
def test_verif8_credible_link_at_the_bounds_does_not_raise(
    seen: datetime, at: datetime, clock: datetime
) -> None:
    """La versión vieja lanza ``OverflowError`` en estos tres; la nueva da un booleano."""
    with pytest.raises(OverflowError):
        _old_credible_link(seen, at, clock)
    assert isinstance(reducer._credible_link(seen, at, clock), bool)


# ---------------------------------------------------------------- V8-0011-01

_Y1 = datetime(1, 1, 1, tzinfo=UTC)


def _window_opened(at: datetime, expires: str) -> InputEvent:
    return InputEvent(
        UUID(int=801),
        "maintenance.window_opened",
        1,
        at,
        "simulation",
        {
            "window_id": "00000000-0000-4000-8000-0000000008ee",
            "authorized_by": "opr-" + "b" * 32,
            "expires_at": expires,
            "reason": "repair",
        },
    )


@pytest.mark.xfail(
    strict=True,
    reason="V8-0011-01: queda aritmética de fechas sin saturar en el reducer. Con el reloj "
    "de reglas antes de 0001-01-02, _recent_grants (reducer.py:808, run.t - _DAY) y _fits "
    "(:784, x - _DAY y t - _DAY) lanzan OverflowError al reducir un "
    "maintenance.window_opened; es el mismo tipo de desborde que corrigió be1aec4 en "
    "_credible_link, en otra regla. No es una regresión de be1aec4",
)
def test_v8_0011_01_maintenance_near_year_1_does_not_overflow() -> None:
    state = _initial(_Y1)
    try:
        step = reduce(state, _window_opened(_Y1 + timedelta(hours=1), "0001-01-01T02:00:00Z"))
    except OverflowError as exc:
        pytest.fail(f"reduce lanzó OverflowError({exc}) con el reloj en 0001-01-01")
    assert len(step.state.maintenance) == 1


# ---------------------------------------------------------------- V8-0011-02


def _crash_after_derived(db: Path) -> GuardianEvent:
    """El ``incident.created`` del pánico queda confirmado en el inbox y no pasa al journal
    (``kill -9`` justo después del commit de ``receive_many`` en ``_store_derived``)."""
    armed = False

    def crash(point: str) -> None:
        if armed and point == "after_commit":
            raise KeyboardInterrupt(point)

    panic = _panic(0, 1)
    store = SqliteEventStore.open(db, boot_id=BOOT, fault_hook=crash)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, panic)
    armed = True
    with pytest.raises(KeyboardInterrupt):
        live.catch_up()
    return panic


@pytest.mark.xfail(
    strict=True,
    reason="V8-0011-02: con be1aec4, un derivado propio que quedó en el inbox tras un kill -9 "
    "y se dañó ya no impide arrancar (con 9e392ff el constructor lanzaba JournalCorrupted): "
    "_resolve lo salta con continue y lo manda en el candidato 1. Su secuencia no se "
    "reconoce (ni inbox_of ni _resolve la leen), así que choca por secuencia contra la fila "
    "dañada que sigue en el inbox: el store registra anomalías sequence_reused del edge "
    "contra sí mismo y guarda esos derivados como P0 en conflicto (p0_conflicts); después "
    "_again lo escribe en el candidato 0, ya libre. Es la variante de V7-0011-02 para "
    "derivados que esta corrección vuelve alcanzable",
)
def test_v8_0011_02_damaged_own_derived_in_inbox_leaves_a_self_anomaly(db: Path) -> None:
    panic = _crash_after_derived(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        inbox = [UUID(r[0]) for r in store._live().execute("SELECT event_id FROM inbox")]
        assert _created_id(panic) in inbox
        for eid in inbox:
            _corrupt(store, "inbox", eid)
    with SqliteEventStore.open(db, boot_id=THIRD_BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE_3)
        assert len(_created(store, panic)) == 1
        assert live.state == _replay(store)
        assert _own_anomalies(store) == [], (
            f"anomalías del edge contra sí mismo: {_own_anomalies(store)}; "
            f"P0 en conflicto del edge: "
            f"{[e.event_type for e in store.p0_conflicts().events if e.device_id == EDGE_DEVICE]}"
        )


def test_verif8_damaged_own_derived_in_inbox_is_written_once(db: Path) -> None:
    """Evidencia de V8-0011-02: el derivado no se duplica ni se pierde. Queda uno solo en
    el journal (en el candidato 0, tras el ``CONFLICT`` en el 1), las copias dañadas en
    cuarentena, la secuencia salta las dos ocupadas y vivo = replay."""
    panic = _crash_after_derived(db)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        inbox = [UUID(r[0]) for r in store._live().execute("SELECT event_id FROM inbox")]
        for eid in inbox:
            _corrupt(store, "inbox", eid)
    with SqliteEventStore.open(db, boot_id=THIRD_BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE_3)
        (created,) = _created(store, panic)
        assert created.event_id == _created_id(panic)
        assert [e.sequence for e in _edge_rows(store)] == [2, 3]
        assert _nth(panic, 1) in {e.event_id for e in store.p0_conflicts().events}
        assert len(store.quarantined()) == len(inbox)
        assert store._live().execute("SELECT COUNT(*) FROM inbox").fetchone()[0] == 0
        assert live.state == _replay(store)
        assert store.receive(created).status is ReceiptStatus.DUPLICATE


# ---------------------------------------------------------------- V8-0011-03


@pytest.mark.xfail(
    strict=True,
    reason="V8-0011-03: el test unitario que be1aec4 agrega para V7-0011-01 "
    "(test_a_damaged_inbox_row_on_a_later_candidate_counts_as_taken, en "
    "tests/unit/edge/test_projection_hardening.py) no llega al except JournalCorrupted de "
    "_resolve: su _put llama a process_inbox, que aparta la fila dañada a cuarentena antes "
    "del catch_up, así que event_json nunca la lee. Pasa igual con el código de 9e392ff, y "
    "la línea del continue (projection.py:723) queda sin cubrir en tests/unit + tests/spec: "
    "el gate de cobertura da 99.98 % y falla",
)
def test_v8_0011_03_unit_test_of_v7_01_reaches_the_damaged_row(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # El mismo escenario del test unitario, línea por línea, con un espía en event_json.
    raised: list[UUID] = []
    real = SqliteEventStore.event_json

    def spy(self: SqliteEventStore, event_id: UUID) -> dict[str, object] | None:
        try:
            return real(self, event_id)
        except JournalCorrupted:
            raised.append(event_id)
            raise

    monkeypatch.setattr(SqliteEventStore, "event_json", spy)
    base = uuid5(NS_DERIVED, f"{make_event(0, eid=1).event_id}:0")
    later = uuid5(NS_DERIVED, f"{base}:1")
    squatter = make_event(
        0,
        eid=50,
        device_id="evil-01",
        event_type="ignition.changed",
        payload={"ignition_on": True},
        source="teltonika",
    )
    store.receive(squatter.model_copy(update={"event_id": later}))
    _corrupt(store, "inbox", later)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(
        store,
        make_event(
            0,
            eid=1,
            event_type="tamper.detected",
            payload={"sensor_id": "s1", "kind": "enclosure_open"},
        ),
    )
    live.catch_up()
    assert raised == [later], (
        f"event_json no lanzó JournalCorrupted en el candidato dañado (lanzó en {raised}); "
        f"filas en cuarentena al terminar: {len(store.quarantined())}"
    )


def test_verif8_spy_sees_a_damaged_row_that_is_still_in_the_inbox(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control del espía de V8-0011-03: con la fila dañada todavía en el inbox al correr
    ``catch_up`` (``process_inbox(limit=1)``), ``event_json`` sí lanza en el candidato 1 y
    ``_resolve`` sigue (el ``continue`` de be1aec4)."""
    raised: list[UUID] = []
    real = SqliteEventStore.event_json

    def spy(self: SqliteEventStore, event_id: UUID) -> dict[str, object] | None:
        try:
            return real(self, event_id)
        except JournalCorrupted:
            raised.append(event_id)
            raise

    monkeypatch.setattr(SqliteEventStore, "event_json", spy)
    panic = _panic(0, 1)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive(panic)
    store.receive(_squatter(0, 50, _nth(panic, 1)))
    store.process_inbox(limit=1)
    _corrupt(store, "inbox", _nth(panic, 1))
    live.catch_up()
    assert raised == [_nth(panic, 1)]
    (created,) = _created(store, panic)
    assert created.event_id == _created_id(panic)
