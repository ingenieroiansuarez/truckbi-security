"""Verificador 8 del PR #13 (Sprint 4, PR A): la corrección de V7-0013-01 y -02 (4ac004a).

Los tests que pasan confirman el cierre de un hallazgo (con un escenario que sigue
ocurriendo: la marca tiene de verdad el ``event_id`` del derivado). Los que fallan contra la
rama están ``xfail(strict=True)`` con su motivo.

Todo es sintético: identificadores ``sim-*``, UUID con ceros, hosts ``*.invalid`` y llaves
generadas en la corrida.
"""

from __future__ import annotations

import importlib.util
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support.events import make_event
from guardian_adapters.sqlite_store import ReceiptStatus, SqliteEventStore
from guardian_edge import projection
from guardian_edge.projection import NS_DERIVED, LiveProjection


def _load(name: str, relative: str) -> Any:
    # ``--import-mode=importlib``: los módulos de test no se importan por nombre.
    path = Path(__file__).resolve().parents[1] / relative
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_v6 = _load("_verif8_verif6", "adversarial/test_verif6_0013.py")
_inv01 = _load("_verif8_inv01", "invariants/test_inv01_no_actuation.py")
BOOT, EDGE, PANIC = _v6.BOOT, _v6.EDGE, _v6.PANIC
_drain, _initial, _outbox_ids, _sync = _v6._drain, _v6._initial, _v6._outbox_ids, _v6._sync
CAUSE = UUID("00000000-0000-4000-8000-00000000000a")


@pytest.fixture(autouse=True)
def sim_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")


@pytest.fixture
def store_path(tmp_path: Path) -> Path:
    return tmp_path / "edge" / "journal.db"


def _ignition(sequence: int, eid: int) -> Any:
    return make_event(
        sequence, eid=eid, event_type="ignition.changed", payload={"ignition_on": True}
    )


def _plant(store: SqliteEventStore, event_id: UUID) -> None:
    """Un P0 de otra fuente con ``event_id`` elegido y secuencia ya usada: queda una marca
    del outbox que sale con ese id."""
    planted = make_event(0, event_type="panic.pressed", payload=PANIC).model_copy(
        update={"event_id": event_id}
    )
    assert store.receive(planted).status is ReceiptStatus.CONFLICT


def _mark_ids(store: SqliteEventStore) -> set[str]:
    return {r[0] for r in store._live().execute("SELECT event_id FROM outbox_marks")}


def _own_anomalies(store: SqliteEventStore) -> list[str]:
    return [a.kind for a in store.anomalies() if a.device_id == EDGE.device_id]


def _created(store: SqliteEventStore) -> list[Any]:
    return [
        e.event
        for e in store.journal_since()
        if e.event.event_type == "incident.created" and e.event.causation_id == CAUSE
    ]


def _with_marks_on(store: SqliteEventStore, candidates: int) -> LiveProjection:
    """Igual que el escenario del verificador 7, con marcas en los primeros ``candidates``
    candidatos del ``incident.created`` del pánico ``CAUSE``."""
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive(_ignition(0, 1))
    _drain(store)
    live.catch_up()
    panic = make_event(1, eid=0xA, event_type="panic.pressed", payload=PANIC)
    assert panic.event_id == CAUSE
    store.receive(panic)
    base = uuid5(NS_DERIVED, f"{CAUSE}:0")
    for attempt in range(candidates):
        _plant(store, projection._candidate(NS_DERIVED, base, attempt))
    _drain(store)
    live.catch_up()
    return live


# ---------------------------------------------------------------------------
# V7-0013-01: el escenario sigue ocurriendo y el derivado toma el candidato siguiente
# ---------------------------------------------------------------------------


def test_v8_v7_01_the_mark_holds_the_derived_id_and_the_incident_moves_on(
    store_path: Path,
) -> None:
    """Precondición sin síntoma: la marca tiene el id del candidato 0. El ``incident.created``
    se escribe una vez, con el candidato 1, sin anomalías del edge ni ``FAULT``."""
    base = uuid5(NS_DERIVED, f"{CAUSE}:0")
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        live = _with_marks_on(store, 1)
        assert _mark_ids(store) == {str(base)}
        created = _created(store)
        assert [e.event_id for e in created] == [uuid5(NS_DERIVED, f"{base}:1")]
        assert _own_anomalies(store) == []
        assert "edge_sequence_exhausted" not in live.reasons
        assert "derived_id_taken" in live.reasons
        before = store._live().execute("SELECT count(*) FROM anomalies").fetchone()[0]
        for _ in range(3):
            live.catch_up()
        after = store._live().execute("SELECT count(*) FROM anomalies").fetchone()[0]
        assert after == before


def test_v8_v7_01_the_outbox_drains_and_the_cloud_gets_one_incident(tmp_path: Path) -> None:
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as store:
        _with_marks_on(store, 1)
        ids = _outbox_ids(store)
        assert len(ids) == len(set(ids)), ids
        events, last = _sync(store, tmp_path / "cloud.db")
        state = store.outbox_state()
    assert not last.protocol_error
    assert state.pending == 0, state
    assert state.held_invalid == 0, state
    created = [e for e in events if e.event_type == "incident.created"]
    assert len(created) == 1
    assert created[0].causation_id == CAUSE


@pytest.mark.parametrize("candidates", [2, 7])
def test_v8_v7_01_marks_on_several_candidates(store_path: Path, candidates: int) -> None:
    """Con marcas en varios candidatos, el derivado toma el primero libre."""
    base = uuid5(NS_DERIVED, f"{CAUSE}:0")
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        live = _with_marks_on(store, candidates)
        created = _created(store)
        assert [e.event_id for e in created] == [
            projection._candidate(NS_DERIVED, base, candidates)
        ]
        assert _own_anomalies(store) == []
        assert "edge_sequence_exhausted" not in live.reasons


def test_v8_v7_01_all_candidates_marked_is_derived_id_exhausted(store_path: Path) -> None:
    """Con los 8 candidatos ocupados por marcas el derivado no se escribe, como con filas del
    journal (V4-0011-02): ``derived_id_exhausted`` (FAULT), sin bucle ni anomalías del edge."""
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        live = _with_marks_on(store, projection._ID_ATTEMPTS)
        assert _created(store) == []
        assert "derived_id_exhausted" in live.reasons
        assert "edge_sequence_exhausted" not in live.reasons
        assert _own_anomalies(store) == []


# ---------------------------------------------------------------------------
# V8-0013-01: el ``clock.tick`` del edge tampoco mira las marcas
# ---------------------------------------------------------------------------


def _tamper(sequence: int, eid: int) -> Any:
    return make_event(
        sequence,
        eid=eid,
        event_type="tamper.detected",
        payload={"sensor_id": "s1", "kind": "enclosure_open"},
    )


def _tick_after_a_mark_on_its_id(store: SqliteEventStore) -> tuple[LiveProjection, int]:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive(_tamper(0, 1))
    _drain(store)
    live.catch_up()
    due = live.next_deadline()
    assert due is not None
    sequence = live._sequence
    tick_id = projection._tick_id(EDGE.device_id, EDGE.boot_id, sequence)
    _plant(store, tick_id)
    _drain(store)
    assert str(tick_id) in _mark_ids(store)
    assert live.tick(due + timedelta(seconds=1)) is True
    return live, sequence


def test_v8_0013_01_precondition_the_tick_is_written_after_skipping(store_path: Path) -> None:
    """El tic se escribe igual (con la secuencia siguiente): no hay bucle."""
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        _, sequence = _tick_after_a_mark_on_its_id(store)
        ticks = [
            e.event
            for e in store.journal_since()
            if e.event.event_type == "clock.tick" and e.event.device_id == EDGE.device_id
        ]
        assert [t.sequence for t in ticks] == [sequence + 1]


@pytest.mark.xfail(
    strict=True,
    reason="V8-0013-01: _free_tick_id solo mira has_event/is_aggregated, no outbox_marks: el "
    "edge elige para su clock.tick el id de una marca, recibe CONFLICT event_id_reused, deja "
    "una anomalía a su propio nombre y pierde una secuencia (lo que V7-0013-01 corrigió para "
    "los derivados)",
)
def test_v8_0013_01_the_tick_does_not_take_the_id_of_a_mark(store_path: Path) -> None:
    with SqliteEventStore.open(store_path, boot_id=BOOT) as store:
        _tick_after_a_mark_on_its_id(store)
        assert _own_anomalies(store) == []


# ---------------------------------------------------------------------------
# V8-0013-02: cargas automáticas que el chequeo de red del sitio sigue sin ver
# ---------------------------------------------------------------------------


def _flags(text: str) -> bool:
    """Igual que ``test_static_site_makes_no_network_calls``: línea a línea, sin las fuentes."""
    network, allowed = _inv01.NETWORK_CALL, _inv01.ALLOWED_SITE_LOADS
    return any(network.search(allowed.sub("", line)) for line in text.splitlines())


@pytest.mark.parametrize(
    "line",
    [
        '<img src="https://fonts.gstatic.com/x.png"><script src="https://example.invalid/t.js">',
        "background: url(https://example.invalid/p.png);",
        '@import url("https://example.invalid/s.css");',
    ],
)
def test_v8_v7_02_cases_of_verifier_7_and_neighbours_are_seen(line: str) -> None:
    """Casos vecinos de V7-0013-02 que sí se detectan: una carga permitida y otra no en la
    misma línea, ``url()`` sin comillas y ``@import url(...)``."""
    assert _flags(line)


def test_v8_v7_02_current_site_is_clean() -> None:
    _inv01.test_static_site_makes_no_network_calls()


@pytest.mark.xfail(
    strict=True,
    reason="V8-0013-02: NETWORK_CALL sigue siendo una lista negativa; estas cargas automáticas "
    "con URL absoluta de otro host no se detectan",
)
@pytest.mark.parametrize(
    "line",
    [
        # Un <a> antes en la misma línea apaga la regla de href para todo lo que sigue.
        '<a href="/">Inicio</a><link rel="stylesheet" href="https://example.invalid/s.css">',
        # Atributo con expresión de Astro/JSX: `src` no admite `{`.
        '<img src={"https://example.invalid/p.gif"} alt="" />',
        # La URL no es la primera del srcset.
        '<img src="/a.png" srcset="/a.png 1x, https://example.invalid/b.png 2x">',
        # image-set() sin url().
        'div { background-image: image-set("https://example.invalid/a.png" 1x); }',
        # Constructores que cargan.
        'const a = new Audio("https://example.invalid/a.mp3");',
        'const w = new Worker("https://example.invalid/w.js");',
        # Navegación automática por script (equivale al meta refresh que sí se detecta).
        '<script>location.replace("https://example.invalid/")</script>',
        # Atributo heredado que carga una imagen.
        '<body background="https://example.invalid/p.gif">',
    ],
)
def test_v8_0013_02_other_automatic_loads_are_seen(line: str) -> None:
    assert _flags(line)
