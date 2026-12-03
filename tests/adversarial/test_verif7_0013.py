"""Verificador 7 del PR #13 (Sprint 4, PR A): la corrección de V6-0013-01 a -04 (9b07eb7).

Los tests que pasan confirman el cierre de un hallazgo en una forma que los tests del
verificador 6 ya no alcanzan (V6-0013-02: la precondición de esos tests dejó de cumplirse).
Los que fallan contra la rama están ``xfail(strict=True)`` con su motivo.

Todo es sintético: identificadores ``sim-*``, UUID con ceros y llaves generadas en la corrida.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support.events import make_event
from guardian_adapters import _outbox, sqlite_store
from guardian_adapters.sqlite_store import ReceiptStatus, SqliteEventStore
from guardian_edge.projection import NS_DERIVED, LiveProjection


def _load_verif6() -> Any:
    # ``--import-mode=importlib``: los módulos de test no se importan por nombre.
    path = Path(__file__).with_name("test_verif6_0013.py")
    spec = importlib.util.spec_from_file_location("_verif7_verif6", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_v6 = _load_verif6()
BOOT, DOOR, EDGE, PANIC = _v6.BOOT, _v6.DOOR, _v6.EDGE, _v6.PANIC
_as_v6, _drain, _initial = _v6._as_v6, _v6._drain, _v6._initial
_network_call, _outbox_ids, _reopen_v6 = _v6._network_call, _v6._outbox_ids, _v6._reopen_v6
_sync, _v6_store_with_projected_conflict = _v6._sync, _v6._v6_store_with_projected_conflict


@pytest.fixture(autouse=True)
def sim_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")


def _ignition(sequence: int, eid: int) -> Any:
    return make_event(
        sequence, eid=eid, event_type="ignition.changed", payload={"ignition_on": True}
    )


# ---------------------------------------------------------------------------
# V6-0013-02: el mismo escenario, con lo que la corrección hace ahora (pasan)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [("panic.pressed", PANIC), ("door.closed", DOOR), ("ignition.changed", {"ignition_on": False})],
)
def test_v7_reused_mark_id_is_rejected_and_the_outbox_drains(
    tmp_path: Path, event_type: str, payload: dict[str, Any]
) -> None:
    """Un P0 en conflicto sale con su propio ``event_id`` X; después llega otro evento con X y
    secuencia libre. Ya no entra al journal (``event_id_reused``), el lote no repite X, el
    outbox se vacía sin error de protocolo y la nube guarda X una sola vez (el pánico)."""
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as store:
        store.receive(_ignition(0, 1))
        _drain(store)
        panic = make_event(0, eid=2, event_type="panic.pressed", payload=PANIC)
        assert store.receive(panic).status is ReceiptStatus.CONFLICT
        again = make_event(7, eid=2, event_type=event_type, payload=payload)
        assert store.receive(again).status is ReceiptStatus.CONFLICT
        _drain(store)
        assert [a.kind for a in store.anomalies()] == ["sequence_reused", "event_id_reused"]
        ids = _outbox_ids(store)
        assert len(ids) == len(set(ids)), ids
        events, last = _sync(store, tmp_path / "cloud.db")
        state = store.outbox_state()
    assert state.pending == 0, state
    assert state.held_invalid == 0, state
    assert not last.protocol_error
    by_id = [e for e in events if e.event_id == panic.event_id]
    assert [e.event_type for e in by_id] == ["panic.pressed"]


def test_v7_reused_mark_id_with_projection_syncs_without_protocol_error(tmp_path: Path) -> None:
    """Lo mismo con la proyección viva: los derivados del pánico salen y el outbox se vacía."""
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        store.receive(_ignition(0, 1))
        _drain(store)
        live.catch_up()
        assert (
            store.receive(make_event(0, eid=2, event_type="panic.pressed", payload=PANIC)).status
            is ReceiptStatus.CONFLICT
        )
        live.catch_up()
        assert (
            store.receive(make_event(7, eid=2, event_type="door.closed", payload=DOOR)).status
            is ReceiptStatus.CONFLICT
        )
        _drain(store)
        live.catch_up()
        ids = _outbox_ids(store)
        assert len(ids) == len(set(ids)), ids
        events, last = _sync(store, tmp_path / "cloud.db")
        state = store.outbox_state()
    assert state.pending == 0, state
    assert state.held_invalid == 0, state
    assert not last.protocol_error
    assert [e.event_type for e in events].count("incident.created") == 1


def test_v7_an_event_with_a_derived_sync_id_is_event_id_reused(store_path: Path) -> None:
    """La marca que sale con ``uuid5(NS_CONFLICT_SYNC, ...)``: otro evento que llegue con ese
    id (se puede calcular) también es ``event_id_reused``."""
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        store.receive(make_event(0, eid=0x64, event_type="door.closed", payload=DOOR))
        _drain(store)
        panic = make_event(1, eid=0x64, event_type="panic.pressed", payload=PANIC)
        assert store.receive(panic).status is ReceiptStatus.CONFLICT
        (sync_id,) = store._live().execute("SELECT event_id FROM outbox_marks").fetchone()
        assert sync_id != str(panic.event_id)
        forged = make_event(9, event_type="door.opened", payload=DOOR).model_copy(
            update={"event_id": UUID(sync_id)}
        )
        assert store.receive(forged).status is ReceiptStatus.CONFLICT
        _drain(store)
        ids = _outbox_ids(store)
    assert len(ids) == len(set(ids)), ids


@pytest.fixture
def store_path(tmp_path: Path) -> Path:
    return tmp_path / "edge" / "journal.db"


# ---------------------------------------------------------------------------
# V6-0013-01: ningún derivado del edge entra a outbox_marks (pasa)
# ---------------------------------------------------------------------------


def test_v7_own_id_is_free_needs_sequence_reused(store_path: Path) -> None:
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        conn = store._live()
        eid = make_event(0, eid=0x77).event_id
        assert _outbox.own_id_is_free(conn, eid, "sequence_reused")
        assert not _outbox.own_id_is_free(conn, eid, "event_id_reused")


# ---------------------------------------------------------------------------
# V7-0013-01: un derivado del edge cuyo event_id ya es el de una marca
# ---------------------------------------------------------------------------


def _derived_id_taken_by_a_mark(store: SqliteEventStore) -> LiveProjection:
    """Una fuente planta un P0 en conflicto (secuencia reusada) con el ``event_id`` del primer
    derivado de un pánico que manda después: ``uuid5(NS_DERIVED, f"{causa}:0")`` se calcula
    con el código público. La marca sale con ese id; el derivado choca con ella."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive(_ignition(0, 1))
    _drain(store)
    live.catch_up()
    panic = make_event(1, eid=0xA, event_type="panic.pressed", payload=PANIC)
    derived_id = uuid5(NS_DERIVED, f"{panic.event_id}:0")
    store.receive(panic)
    planted = make_event(0, event_type="panic.pressed", payload=PANIC).model_copy(
        update={"event_id": derived_id}
    )
    assert store.receive(planted).status is ReceiptStatus.CONFLICT
    _drain(store)
    live.catch_up()
    return live


def test_v7_0013_01_precondition_the_mark_holds_the_derived_id(store_path: Path) -> None:
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        _derived_id_taken_by_a_mark(store)
        marks = store._live().execute("SELECT count(*) FROM outbox_marks").fetchone()[0]
        reused = [a for a in store.anomalies() if a.kind == "event_id_reused"]
        assert marks == 1
        assert reused
        assert all(a.device_id == EDGE.device_id for a in reused)


@pytest.mark.xfail(
    strict=True,
    reason="V7-0013-01: _resolve no ve los event_id de outbox_marks (present/event_json solo "
    "miran journal e inbox); reintenta el mismo id 64 veces, el incident.created nunca se "
    "escribe y la salud queda edge_sequence_exhausted",
)
def test_v7_0013_01_the_incident_is_written_when_a_mark_holds_its_id(store_path: Path) -> None:
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        live = _derived_id_taken_by_a_mark(store)
        created = [
            e.event
            for e in store.journal_since()
            if e.event.event_type == "incident.created"
            and str(e.event.causation_id) == "00000000-0000-4000-8000-00000000000a"
        ]
        assert len(created) == 1
        assert "edge_sequence_exhausted" not in live.reasons


@pytest.mark.xfail(
    strict=True,
    reason="V7-0013-01: cada catch_up vuelve a intentar el derivado pendiente y escribe 64 "
    "anomalías event_id_reused nuevas (P0, sin tope por tipo): la tabla crece sin límite",
)
def test_v7_0013_01_anomalies_do_not_grow_with_each_catch_up(store_path: Path) -> None:
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        live = _derived_id_taken_by_a_mark(store)
        conn = store._live()
        before = conn.execute("SELECT count(*) FROM anomalies").fetchone()[0]
        for _ in range(3):
            live.catch_up()
        after = conn.execute("SELECT count(*) FROM anomalies").fetchone()[0]
    assert after == before, (before, after)


# ---------------------------------------------------------------------------
# V6-0013-03 / R29: lo que de verdad queda tras la migración (pasan; describen el residual)
# ---------------------------------------------------------------------------


def test_v7_r29_event_id_reused_upgrade_leaves_two_held_and_no_panic_in_the_cloud(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El residual exacto del caso de R29: no hay marca, el pánico no sale, quedan
    ``held_invalid`` el ``incident.created`` **y** el ``security.state_changed`` a
    ``INCIDENT`` (``inv02_weak_sources``), y la nube acepta el cambio de salud que cita el
    ``event_id`` del ``door.closed``."""
    db = _v6_store_with_projected_conflict(tmp_path, monkeypatch)
    with _reopen_v6(db) as store:
        assert store._live().execute("SELECT count(*) FROM outbox_marks").fetchone()[0] == 0
        events, last = _sync(store, tmp_path / "cloud.db")
        state = store.outbox_state()
        held = (
            store._live()
            .execute("SELECT reason FROM outbox WHERE state = 'held_invalid'")
            .fetchall()
        )
    assert not last.protocol_error
    assert state.pending == 0
    assert state.held_invalid == 2
    assert [r[0] for r in held] == ["inv02_weak_sources", "inv02_weak_sources"]
    types = [e.event_type for e in events]
    assert "panic.pressed" not in types
    assert "incident.created" not in types


def test_v7_r29_also_covers_a_sequence_reused_p0_whose_id_was_taken_later(
    tmp_path: Path,
) -> None:
    """Caso que R29 no nombra: en v6 un pánico en conflicto ``sequence_reused`` y después otro
    evento con su ``event_id`` y secuencia libre (v6 lo aceptaba: no miraba las anomalías). La
    migración 7 tampoco lo carga, el pánico no sale y su incidente queda ``held_invalid``
    (``missing_source``)."""
    db = tmp_path / "edge" / "journal.db"
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        s._seen_sql = sqlite_store._SQL_SEEN_EVENT_ID  # como v6: no mira outbox_marks
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        s.receive(_ignition(0, 1))
        _drain(s)
        live.catch_up()
        panic = make_event(0, eid=2, event_type="panic.pressed", payload=PANIC)
        assert s.receive(panic).status is ReceiptStatus.CONFLICT
        live.catch_up()
        door = make_event(5, eid=2, event_type="door.closed", payload=DOOR)
        assert s.receive(door).status is ReceiptStatus.ACCEPTED
        _drain(s)
        live.catch_up()
    _as_v6(db)
    with _reopen_v6(db) as store:
        assert store._live().execute("SELECT count(*) FROM outbox_marks").fetchone()[0] == 0
        events, _ = _sync(store, tmp_path / "cloud.db")
        state = store.outbox_state()
    assert state.held_invalid == 2
    types = [e.event_type for e in events]
    assert "panic.pressed" not in types
    assert "incident.created" not in types


# ---------------------------------------------------------------------------
# V7-0013-02: huecos que quedan en el chequeo de red del sitio estático
# ---------------------------------------------------------------------------


def _allowed() -> Any:
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "invariants" / "test_inv01_no_actuation.py"
    spec = importlib.util.spec_from_file_location("_verif7_inv01", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ALLOWED_SITE_LOADS


def _flags(text: str) -> bool:
    """Como ``test_static_site_makes_no_network_calls``: línea a línea, sin las fuentes."""
    network, allowed = _network_call(), _allowed()
    return any(network.search(allowed.sub("", line)) for line in text.splitlines())


@pytest.mark.xfail(
    strict=True,
    reason="V7-0013-02: el chequeo lee línea a línea; un <link> en varias líneas (la forma "
    "que ya usan Base.astro y DocLayout.astro) con href absoluto no se detecta",
)
def test_v7_0013_02_multiline_link_is_seen() -> None:
    assert _flags('<link\n  rel="stylesheet"\n  href="https://example.invalid/s.css"\n/>')


@pytest.mark.xfail(
    strict=True,
    reason="V7-0013-02: ALLOWED_SITE_LOADS borra el prefijo de Google sin anclar el host: "
    "fonts.googleapis.com.example.invalid o fonts.gstatic.com@example.invalid pasan",
)
@pytest.mark.parametrize(
    "line",
    [
        '<script src="https://fonts.googleapis.com.example.invalid/t.js"></script>',
        '<img src="https://fonts.gstatic.com@example.invalid/p.gif">',
    ],
)
def test_v7_0013_02_allowed_host_prefix_does_not_hide_another_host(line: str) -> None:
    assert _flags(line)


@pytest.mark.xfail(
    strict=True,
    reason="V7-0013-02: cargas que el navegador hace solo y que NETWORK_CALL no ve",
)
@pytest.mark.parametrize(
    "line",
    [
        "background: url(https://example.invalid/p.png);",
        '@import url("https://example.invalid/s.css");',
        'img.setAttribute("src", "https://example.invalid/p.gif")',
        '<meta http-equiv="refresh" content="0; url=https://example.invalid/">',
    ],
)
def test_v7_0013_02_other_automatic_loads_are_seen(line: str) -> None:
    assert _flags(line)
