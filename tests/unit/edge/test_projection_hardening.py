"""L1: ``LiveProjection`` tras la revisión adversarial del PR-0011 (autor).

Base vuelta atrás (ADV-0011-02), secuencia propia del edge (-03, -51), IDs de derivados y de
tics ocupados por otra fuente (-04, -52, -53), tic rechazado (-05), la ingesta que rechaza
eventos ajenos (-51, -59) y el ID de un incidente nuevo (-57). SQLite real.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support.events import BOOT, event_id, make_event
from guardian_adapters.sqlite_store import JournalCorrupted, SqliteEventStore
from guardian_contracts import GuardianEvent, serialize_event, validate_event
from guardian_domain.reducer import INCIDENT_NAMESPACE, InputEvent, reduce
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
from guardian_edge.ingest import IngestPipeline
from guardian_edge.projection import (
    MAX_SEQUENCE,
    NS_DERIVED,
    NS_TICK,
    EdgeIdentity,
    LiveProjection,
    format_utc,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", "sim-edge-01", BOOT)
PANIC = {"input_id": "panic-1", "mode": "silent"}
TAMPER = {"sensor_id": "s1", "kind": "enclosure_open"}
OTHER_BOOT = UUID("00000000-0000-4000-8000-0000000000b1")
# Un evento sin efecto en las reglas: ocupa un ID o una secuencia sin producir derivados.
_QUIET: dict[str, Any] = {
    "event_type": "ignition.changed",
    "payload": {"ignition_on": True},
    "source": "teltonika",
}


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        yield s


def _put(store: SqliteEventStore, *events: GuardianEvent) -> None:
    store.receive_many(list(events))
    store.process_inbox()


def _edge_rows(store: SqliteEventStore) -> list[GuardianEvent]:
    return [e.event for e in store.journal_since() if e.event.device_id == EDGE.device_id]


def _tamper(sequence: int = 0, eid: int | None = None) -> GuardianEvent:
    return make_event(sequence, eid=eid, event_type="tamper.detected", payload=TAMPER)


# ---------- base vuelta atrás ----------


def test_rolled_back_store_is_projected_with_fault(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        _put(s, _tamper())
    old = db.read_bytes()
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as s:
        _put(s, make_event(1))
    db.write_bytes(old)
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        assert s.rolled_back is True
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        assert live.committed_state.security is SecurityState.SUSPICIOUS
        assert live.health is HealthState.FAULT
        assert [e.event_type for e in projection.reduction_stream(s)] == ["tamper.detected"]


# ---------- motivos propios ----------


def test_reasons_start_empty(store: SqliteEventStore) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert live.reasons == ()
    assert live.health is HealthState.HEALTHY


def test_a_taken_derived_id_uses_the_next_candidate(store: SqliteEventStore) -> None:
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    _put(
        store,
        make_event(0, eid=50, device_id="evil-01", **_QUIET).model_copy(update={"event_id": base}),
    )
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(eid=1))
    live.catch_up()
    (written,) = _edge_rows(store)
    assert written.event_id == uuid5(NS_DERIVED, f"{base}:1")
    assert live.reasons == ("derived_id_taken",)
    assert live.health is HealthState.DEGRADED
    # Al reiniciar se reconoce el derivado del candidato y no se escribe otra vez.
    again = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert len(_edge_rows(store)) == 1
    assert again.reasons == ("derived_id_taken",)


def test_every_candidate_taken_is_a_fault_and_reduction_goes_on(store: SqliteEventStore) -> None:
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    planted = [
        make_event(n, eid=50 + n, device_id="evil-01", **_QUIET).model_copy(
            update={"event_id": projection._candidate(NS_DERIVED, base, n)}
        )
        for n in range(projection._ID_ATTEMPTS)
    ]
    _put(store, *planted)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(eid=1))
    live.catch_up()
    assert _edge_rows(store) == []
    assert live.committed_state.security is SecurityState.SUSPICIOUS
    assert "derived_id_exhausted" in live.reasons
    assert live.health is HealthState.FAULT


def test_an_invalid_derived_does_not_stop_the_reduction(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any, **__: Any) -> list[dict[str, Any]]:
        return [{"event_id": str(UUID(int=7))}]  # sin el resto del sobre: ContractViolation

    monkeypatch.setattr(projection, "_derived_envelopes", broken)
    _put(store, _tamper())
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert live.committed_state.security is SecurityState.SUSPICIOUS
    assert live.reasons == ("derived_invalid",)
    assert live.health is HealthState.FAULT


# ---------- secuencia propia del edge ----------


def test_a_foreign_row_at_the_edge_sequence_is_skipped(store: SqliteEventStore) -> None:
    _put(store, make_event(0, eid=50, device_id=EDGE.device_id, **_QUIET))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(eid=1))
    live.catch_up()
    rows = [e for e in _edge_rows(store) if e.event_type == "security.state_changed"]
    assert [e.sequence for e in rows] == [1]
    assert live.reasons == ()


def test_a_full_edge_sequence_is_a_fault(store: SqliteEventStore) -> None:
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    live._sequence = MAX_SEQUENCE + 1
    _put(store, _tamper())
    live.catch_up()
    assert _edge_rows(store) == []
    assert live.committed_state.security is SecurityState.SUSPICIOUS
    assert live.reasons == ("edge_sequence_exhausted",)


def test_too_many_taken_sequences_is_a_fault(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(projection, "_SEQUENCE_ATTEMPTS", 2)
    _put(store, *[make_event(n, eid=50 + n, device_id=EDGE.device_id, **_QUIET) for n in range(3)])
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(eid=1))
    live.catch_up()
    assert _edge_rows(store)[-1].event_type != "security.state_changed"
    assert live.reasons == ("edge_sequence_exhausted",)


# ---------- clock.tick ----------


def _suspicious(store: SqliteEventStore) -> LiveProjection:
    _put(store, _tamper())
    return LiveProjection(store, initial=_initial(), edge=EDGE)


def test_tick_skips_a_sequence_taken_by_another_source(store: SqliteEventStore) -> None:
    live = _suspicious(store)
    _put(store, make_event(1, eid=50, device_id=EDGE.device_id, **_QUIET))
    due = live.next_deadline()
    assert due is not None
    assert live.tick(due) is True
    tick = live.last_tick
    assert tick is not None
    assert tick.sequence == 2
    assert tick.event_id == uuid5(NS_TICK, f"{EDGE.device_id}:{BOOT}:2")
    assert live.committed_state.security is SecurityState.NORMAL


def test_tick_with_a_taken_id_uses_the_next_candidate(store: SqliteEventStore) -> None:
    live = _suspicious(store)
    base = uuid5(NS_TICK, f"{EDGE.device_id}:{BOOT}:1")
    _put(
        store,
        make_event(0, eid=50, device_id="evil-01", **_QUIET).model_copy(update={"event_id": base}),
    )
    due = live.next_deadline()
    assert due is not None
    assert live.tick(due) is True
    tick = live.last_tick
    assert tick is not None
    assert tick.event_id == uuid5(NS_TICK, f"{base}:1")
    assert live.committed_state.security is SecurityState.NORMAL
    assert live.reasons == ("derived_id_taken",)


def test_tick_with_every_id_taken_is_a_fault(store: SqliteEventStore) -> None:
    live = _suspicious(store)
    base = uuid5(NS_TICK, f"{EDGE.device_id}:{BOOT}:1")
    _put(
        store,
        *[
            make_event(n, eid=50 + n, device_id="evil-01", **_QUIET).model_copy(
                update={"event_id": projection._candidate(NS_TICK, base, n)}
            )
            for n in range(projection._ID_ATTEMPTS)
        ],
    )
    due = live.next_deadline()
    assert due is not None
    assert live.tick(due) is False
    assert live.last_tick is None
    assert live.reasons == ("derived_id_exhausted",)


def test_tick_with_the_edge_sequence_full_is_a_fault(store: SqliteEventStore) -> None:
    live = _suspicious(store)
    live._sequence = MAX_SEQUENCE + 1
    due = live.next_deadline()
    assert due is not None
    assert live.tick(due) is False
    assert live.reasons == ("edge_sequence_exhausted",)


def test_tick_refused_by_the_store_returns_false(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT, policy=RetentionPolicy(total_bytes=8000)) as s:
        live = _suspicious(s)
        n = 1
        while (
            s.receive(
                make_event(
                    n, eid=100 + n, event_type="ignition.changed", payload={"ignition_on": True}
                )
            ).status.value
            != "refused"
        ):
            s.process_inbox()
            n += 1
        s.process_inbox()
        live.catch_up()
        due = live.next_deadline()
        assert due is not None
        assert live.tick(due) is False
        assert live.last_tick is None
        assert not [e for e in s.journal_since() if e.event.event_type == "clock.tick"]


def test_restart_continues_after_its_own_ticks(store: SqliteEventStore) -> None:
    live = _suspicious(store)
    due = live.next_deadline()
    assert due is not None
    assert live.tick(due) is True
    sequences = [e.sequence for e in _edge_rows(store)]
    again = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert again._sequence == max(sequences) + 1


def test_a_foreign_tick_does_not_move_the_edge_sequence(store: SqliteEventStore) -> None:
    forged = validate_event(
        {
            **json.loads(serialize_event(make_event(40, eid=60, device_id=EDGE.device_id))),
            "schema_version": "1.2",
            "event_type": "clock.tick",
            "source": "edge",
            "payload": {"due_at": format_utc(T0)},
        }
    )
    _put(store, forged)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    assert live._sequence == 0


# ---------- store.event ----------


def test_store_event_returns_the_event_or_none(store: SqliteEventStore) -> None:
    event = make_event(0)
    store.receive(event)
    assert store.event(event.event_id) == event  # en el inbox
    store.process_inbox()
    assert store.event(event.event_id) == event
    assert store.event(event_id(99)) is None
    with pytest.raises(TypeError):
        store.event(str(event.event_id))  # type: ignore[arg-type]


# ---------- ingesta ----------


@pytest.mark.parametrize(
    "event",
    [
        make_event(0, device_id="sim-edge-01"),
        make_event(0).model_copy(update={"vehicle_id": "sim-vehicle-99"}),
        make_event(0).model_copy(update={"tenant_id": "other-tenant"}),
    ],
)
def test_ingest_rejects_events_that_are_not_from_the_vehicle(
    store: SqliteEventStore, event: GuardianEvent
) -> None:
    pipeline = IngestPipeline(store, capacity=4, batch_size=2, edge=EDGE)
    pipeline.start()
    try:
        assert pipeline.offer(event) is False
        assert pipeline.rejected_foreign == 1
        assert pipeline.rejected_stopped == 0
    finally:
        pipeline.stop()
    assert store.journal_count() == 0


def test_ingest_with_edge_accepts_the_vehicle_sources(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=4, batch_size=2, edge=EDGE)
    pipeline.start()
    try:
        assert pipeline.offer(make_event(0)) is True
    finally:
        pipeline.stop()
    assert pipeline.rejected_foreign == 0
    assert store.inbox_pending() + store.journal_count() == 1


# ---------- incident_id ----------


def test_a_new_incident_does_not_reuse_a_remembered_id() -> None:
    panic = InputEvent(event_id(1), "panic.pressed", 0, T0, "simulation", PANIC)
    base = uuid5(INCIDENT_NAMESPACE, f"{event_id(1)}:R-001")
    first = uuid5(INCIDENT_NAMESPACE, f"{event_id(1)}:R-001:1")
    state = GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0 - timedelta(seconds=1),
    )
    remembered = state.__class__(**{**_fields(state), "closed_ids": (base, first)})
    (incident,) = reduce(remembered, panic).state.incidents
    assert incident.incident_id == uuid5(INCIDENT_NAMESPACE, f"{event_id(1)}:R-001:2")
    (fresh,) = reduce(state, panic).state.incidents
    assert fresh.incident_id == base


def _fields(state: GuardianState) -> dict[str, Any]:
    return {name: getattr(state, name) for name in state.__dataclass_fields__}


def test_tick_with_too_many_taken_sequences_is_a_fault(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = _suspicious(store)
    monkeypatch.setattr(projection, "_SEQUENCE_ATTEMPTS", 1)
    _put(store, make_event(1, eid=50, device_id=EDGE.device_id, **_QUIET))
    due = live.next_deadline()
    assert due is not None
    assert live.tick(due) is False
    assert live.reasons == ("edge_sequence_exhausted",)


# ---------- comparación de derivados ----------


def _derived() -> dict[str, Any]:
    return {
        "device_id": EDGE.device_id,
        "source": "edge",
        "event_type": "security.state_changed",
        "causation_id": str(event_id(1)),
        "occurred_at": "2026-01-01T00:00:00Z",
        "payload": {"to_state": "SUSPICIOUS"},
        "sequence": 3,
    }


@pytest.mark.parametrize(
    ("change", "same"),
    [
        ({}, True),
        ({"sequence": 9, "boot_id": "otro"}, True),  # cambian con el arranque
        ({"occurred_at": "2026-01-01T00:00:00.000000+00:00"}, True),
        ({"device_id": "evil-01"}, False),
        ({"source": "simulation"}, False),
        ({"event_type": "incident.created"}, False),
        ({"causation_id": str(event_id(2))}, False),
        ({"correlation_id": str(event_id(3))}, False),
        ({"payload": {"to_state": "ALERT"}}, False),
        ({"occurred_at": "2026-01-01T00:00:01Z"}, False),
        ({"occurred_at": "no es una fecha"}, False),
        ({"occurred_at": 5}, False),
    ],
)
def test_same_derived_compares_what_does_not_change_with_the_boot(
    change: dict[str, Any], same: bool
) -> None:
    assert projection._same_derived({**_derived(), **change}, _derived()) is same


def test_instant_of_a_non_string_or_bad_text_is_none() -> None:
    assert projection._instant(None) is None
    assert projection._instant("mañana") is None
    assert projection._instant("2026-01-01T00:00:00Z") == T0


# ---------- store.event_json ----------


def test_event_json_reads_the_stored_json(store: SqliteEventStore) -> None:
    event = make_event(0)
    _put(store, event)
    stored = store.event_json(event.event_id)
    assert stored is not None
    assert stored["event_id"] == str(event.event_id)
    assert store.event_json(event_id(99)) is None
    with pytest.raises(TypeError):
        store.event_json(str(event.event_id))  # type: ignore[arg-type]


def test_event_json_detects_a_changed_row(store: SqliteEventStore) -> None:
    event = make_event(0)
    _put(store, event)
    store._live().execute("UPDATE journal SET raw_sha256 = 'x'")
    with pytest.raises(JournalCorrupted, match="huella"):
        store.event_json(event.event_id)


def test_event_json_of_a_row_that_is_not_an_object(store: SqliteEventStore) -> None:
    event = make_event(0)
    _put(store, event)
    raw = b"[1]"
    store._live().execute(
        "UPDATE journal SET raw = ?, raw_sha256 = ?", (raw, hashlib.sha256(raw).hexdigest())
    )
    with pytest.raises(JournalCorrupted, match="contrato"):
        store.event_json(event.event_id)


def test_derived_left_by_taken_sequences_stay_unwritten(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V0011-01: lo que no entra por secuencias agotadas no se descarta.
    monkeypatch.setattr(projection, "_SEQUENCE_ATTEMPTS", 1)
    _put(store, make_event(0, eid=50, device_id=EDGE.device_id, **_QUIET))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    live._sequence = 0
    _put(store, _tamper(eid=1))
    live.catch_up()
    assert live.reasons == ("edge_sequence_exhausted",)
    assert live.unwritten == 1
    monkeypatch.setattr(projection, "_SEQUENCE_ATTEMPTS", 64)
    live.catch_up()
    assert live.unwritten == 0
    assert _edge_rows(store)[-1].event_type == "security.state_changed"


def test_catch_up_stops_at_the_position_it_read_first(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ADV-0011-56: una fila que entró después de leer ``last_position`` queda para el
    # siguiente ``catch_up``.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    first = store.last_position()
    _put(store, _tamper(0, eid=1), make_event(1, eid=2, **_QUIET))
    monkeypatch.setattr(SqliteEventStore, "last_position", lambda self: first + 1)
    assert live.catch_up() == 1
    monkeypatch.undo()
    assert live.catch_up() == 1


def test_an_error_mid_catch_up_rolls_back_and_the_next_one_writes_everything(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V2-0011-03: los derivados del tramo no se pierden si algo lanza a mitad de camino.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    before = (live.committed_state, live.steps)
    _put(store, _tamper(0, eid=1), make_event(1, eid=2, event_type="panic.pressed", payload=PANIC))
    real = SqliteEventStore.event_json
    calls = iter(range(1000))

    def flaky(self: SqliteEventStore, event_id: UUID) -> dict[str, Any] | None:
        if next(calls) == 1:
            raise RuntimeError("E/S")
        return real(self, event_id)

    monkeypatch.setattr(SqliteEventStore, "event_json", flaky)
    with pytest.raises(RuntimeError, match="E/S"):
        live.catch_up()
    assert (live.committed_state, live.steps) == before
    assert _edge_rows(store) == []
    assert live.catch_up() == 2
    kinds = {e.event_type for e in _edge_rows(store)}
    assert {"security.state_changed", "incident.created"} <= kinds


def test_live_derived_are_written_in_batches(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V2-0011-04: en vivo, una tanda llena se escribe sin esperar al final.
    monkeypatch.setattr(projection, "PENDING_LIMIT", 1)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(0, eid=1), make_event(1, eid=2, event_type="panic.pressed", payload=PANIC))
    written: list[int] = []
    real = SqliteEventStore.receive_many

    def spy(self: SqliteEventStore, events: list[GuardianEvent]) -> Any:
        written.append(len(events))
        return real(self, events)

    monkeypatch.setattr(SqliteEventStore, "receive_many", spy)
    live.catch_up()
    assert len(written) >= 2
    assert max(written) <= 2  # una tanda llena más lo que agregó el último paso


def test_a_restart_missing_many_derived_reduces_twice_and_writes_once(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V2-0011-04: al reiniciar, si faltan más de PENDING_LIMIT, la primera pasada solo
    # reconoce lo propio y la segunda escribe en tandas, sin chocar con lo propio.
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        _put(
            store,
            _tamper(0, eid=1),
            make_event(1, eid=2, event_type="panic.pressed", payload=PANIC),
        )
    monkeypatch.setattr(projection, "PENDING_LIMIT", 1)
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        rows = _edge_rows(store)
        assert live.reasons == ()
        assert len(rows) == len({e.event_id for e in rows})
        assert [e.sequence for e in rows] == list(range(len(rows)))
        assert len(live.steps) == 2
        again = LiveProjection(store, initial=_initial(), edge=EDGE)
        assert _edge_rows(store) == rows
        assert again.committed_state == live.committed_state


def _failing_event_json(monkeypatch: pytest.MonkeyPatch, failures: set[int]) -> None:
    real = SqliteEventStore.event_json
    calls = iter(range(10_000))

    def flaky(self: SqliteEventStore, event_id: UUID) -> dict[str, Any] | None:
        if next(calls) in failures:
            raise RuntimeError("E/S")
        return real(self, event_id)

    monkeypatch.setattr(SqliteEventStore, "event_json", flaky)


def test_a_failed_catch_up_is_a_fault_until_one_succeeds(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V3-0011-03: mientras el catch_up falle, la salud no dice HEALTHY.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, make_event(0, eid=2, event_type="panic.pressed", payload=PANIC))
    _failing_event_json(monkeypatch, {0})
    with pytest.raises(RuntimeError, match="E/S"):
        live.catch_up()
    assert live.reasons == ("catch_up_failed",)
    assert live.health is HealthState.FAULT
    live.catch_up()
    assert live.reasons == ()


def test_a_failed_retry_keeps_the_unwritten(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V3-0011-01: un error al reintentar no vacía los pendientes.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(0, eid=1))
    (row, *_) = _edge_rows_after_catch_up(store, live)
    live._unwritten = [row]
    _failing_event_json(monkeypatch, {0})
    with pytest.raises(RuntimeError, match="E/S"):
        live.catch_up()
    assert live.unwritten == 1
    monkeypatch.undo()
    live.catch_up()
    assert live.unwritten == 0


def _edge_rows_after_catch_up(store: SqliteEventStore, live: LiveProjection) -> list[GuardianEvent]:
    live.catch_up()
    return _edge_rows(store)


def test_a_pending_derived_is_kept_once(store: SqliteEventStore) -> None:
    # V3-0011-02: el mismo event_id no queda dos veces pendiente.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(0, eid=1))
    (row, *_) = _edge_rows_after_catch_up(store, live)
    live._pend(row)
    live._pend(row)
    assert live.unwritten == 1


def test_a_conflict_with_the_same_derived_already_written_is_not_retried(
    store: SqliteEventStore,
) -> None:
    # V3-0011-02: el mismo derivado con otra secuencia no quema secuencias.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(0, eid=1))
    (row, *_) = _edge_rows_after_catch_up(store, live)
    before = len(store.anomalies())
    live._store_derived([row])
    assert live.reasons == ()
    assert len(store.anomalies()) - before <= 1
    assert live.unwritten == 0


def test_a_tick_whose_catch_up_failed_is_not_written_again(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V3-0011-04: el reintento del mismo plazo solo reduce el tic que ya está escrito.
    live = _suspicious(store)
    due = live.next_deadline()
    assert due is not None
    _failing_event_json(monkeypatch, {0})
    with pytest.raises(RuntimeError, match="E/S"):
        live.tick(due)
    monkeypatch.undo()
    assert live.tick(due + timedelta(seconds=1)) is True
    ticks = [e for e in _edge_rows(store) if e.event_type == "clock.tick"]
    assert len(ticks) == 1
    assert live.next_deadline() != due


def test_a_pending_whose_id_another_event_took_uses_the_next_candidate(
    store: SqliteEventStore,
) -> None:
    # V4-0011-02: el reintento vuelve a resolver el ID desde la misma cadena de candidatos.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(eid=1))
    live.catch_up()
    (row,) = _edge_rows(store)
    base = uuid5(NS_DERIVED, "otro-derivado")
    first = uuid5(NS_DERIVED, f"{base}:1")
    for n, taken in enumerate((base, first)):
        foreign = make_event(n, eid=50 + n, device_id="evil-01", **_QUIET)
        _put(store, foreign.model_copy(update={"event_id": taken}))
    # Un pendiente con el ID del candidato 1, que otro evento ocupó entretanto.
    live._bases[first] = base
    live._unwritten = [row.model_copy(update={"event_id": first, "causation_id": base})]
    live.catch_up()
    assert live.unwritten == 0
    assert live.reasons == ("derived_id_taken",)
    assert _edge_rows(store)[-1].event_id == uuid5(NS_DERIVED, f"{base}:2")
    assert not [a for a in store.anomalies() if a.device_id == EDGE.device_id]


def test_a_tick_whose_inbox_step_failed_is_not_written_again(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V4-0011-01: si lanza ``process_inbox`` tras aceptar el tic, no se escribe otro.
    live = _suspicious(store)
    due = live.next_deadline()
    assert due is not None
    real = SqliteEventStore.process_inbox
    calls = iter(range(100))

    def flaky(self: SqliteEventStore) -> Any:
        if next(calls) == 0:
            raise RuntimeError("E/S")
        return real(self)

    monkeypatch.setattr(SqliteEventStore, "process_inbox", flaky)
    with pytest.raises(RuntimeError, match="E/S"):
        live.tick(due)
    assert live.tick(due + timedelta(seconds=1)) is True
    ticks = [e for e in _edge_rows(store) if e.event_type == "clock.tick"]
    assert len(ticks) == 1
    assert live.reasons == ()
    assert not [a for a in store.anomalies() if a.device_id == EDGE.device_id]


def test_a_derived_id_taken_by_an_aggregated_event_uses_the_next_candidate(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # V5-0011-01: un ID que ocupa un evento agregado (que ``event_json`` no ve) está ocupado.
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    real = SqliteEventStore.is_aggregated
    monkeypatch.setattr(
        SqliteEventStore, "is_aggregated", lambda self, eid: eid == base or real(self, eid)
    )
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(eid=1))
    live.catch_up()
    (written,) = _edge_rows(store)
    assert written.event_id == uuid5(NS_DERIVED, f"{base}:1")
    assert live.reasons == ("derived_id_taken",)


def test_a_tick_id_taken_by_an_aggregated_event_uses_the_next_candidate(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = _suspicious(store)
    due = live.next_deadline()
    assert due is not None
    sequence = live._sequence
    base = projection._tick_id(EDGE.device_id, EDGE.boot_id, sequence)
    real = SqliteEventStore.is_aggregated
    monkeypatch.setattr(
        SqliteEventStore, "is_aggregated", lambda self, eid: eid == base or real(self, eid)
    )
    assert live.tick(due) is True
    assert live.last_tick is not None
    assert live.last_tick.event_id == uuid5(NS_TICK, f"{base}:1")


def test_an_own_tick_left_in_the_inbox_is_reduced_not_written_again(db: Path) -> None:
    # V5-0011-02: tras un corte con el tic confirmado en el inbox, no se escribe otro.
    armed = False

    def crash(point: str) -> None:
        if armed and point == "after_commit":
            raise KeyboardInterrupt(point)

    with SqliteEventStore.open(db, boot_id=BOOT, fault_hook=crash) as store:
        live = _suspicious(store)
        due = live.next_deadline()
        assert due is not None
        tick = live._sequence
        armed = True
        with pytest.raises(KeyboardInterrupt):
            live.tick(due)
        armed = False
    with SqliteEventStore.open(db, boot_id=OTHER_BOOT) as store:
        assert store.inbox_pending() == 1
        again = LiveProjection(store, initial=_initial(), edge=EDGE)
        assert again._sequence == tick + 1
        assert again.tick(due + timedelta(seconds=1)) is True
        ticks = [e for e in _edge_rows(store) if e.event_type == "clock.tick"]
        assert len(ticks) == 1
        assert again.next_deadline() != due


def test_a_foreign_tick_left_in_the_inbox_is_not_taken_as_own(db: Path) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0, eid=60, device_id=EDGE.device_id, **_QUIET))
        live = LiveProjection(store, initial=_initial(), edge=EDGE)
        assert live._tick_unreduced is None
        assert live._sequence == 0


def test_a_derived_written_on_a_later_candidate_is_recognized_when_the_first_frees_up(
    store: SqliteEventStore,
) -> None:
    # V6-0011-02: el ocupante del candidato 0 desapareció; el derivado ya está en el 1.
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    squatter = make_event(0, eid=50, device_id="evil-01", **_QUIET)
    _put(store, squatter.model_copy(update={"event_id": base}))
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(eid=1))
    live.catch_up()
    store._live().execute("DELETE FROM journal WHERE event_id = ?", (str(base),))
    again = LiveProjection(store, initial=_initial(), edge=EDGE)
    (written,) = _edge_rows(store)
    assert written.event_id == uuid5(NS_DERIVED, f"{base}:1")
    assert again.reasons == ("derived_id_taken",)


def test_a_foreign_tick_taken_as_own_that_misses_the_deadline_still_gets_a_tick(
    store: SqliteEventStore,
) -> None:
    # V6-0011-03: si tras reducir el tic "propio" el plazo sigue, se escribe uno.
    live = _suspicious(store)
    due = live.next_deadline()
    assert due is not None
    live._tick_unreduced = due
    assert live.tick(due) is True
    assert [e.event_type for e in _edge_rows(store)].count("clock.tick") == 1
    assert live.next_deadline() != due


def test_a_damaged_inbox_row_on_a_later_candidate_counts_as_taken(
    store: SqliteEventStore,
) -> None:
    # V7-0011-01: una fila dañada en un candidato posterior no hace lanzar ``_resolve``.
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    later = uuid5(NS_DERIVED, f"{base}:1")
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(eid=1))
    # El ocupante queda en el inbox, dañado, cuando se resuelve el derivado.
    squatter = make_event(0, eid=50, device_id="evil-01", **_QUIET)
    store.receive(squatter.model_copy(update={"event_id": later}))
    store._live().execute(
        "UPDATE inbox SET raw_sha256 = ? WHERE event_id = ?", ("0" * 64, str(later))
    )
    live.catch_up()
    assert [e.event_id for e in _edge_rows(store)] == [base]
    assert live.reasons == ()


def test_a_damaged_inbox_row_on_candidate_0_counts_as_taken(store: SqliteEventStore) -> None:
    # V9-0011-01: con la fila dañada en el candidato 0 el ``except`` decide: cuenta como
    # ocupada (no como libre) y el derivado va al candidato 1.
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    later = uuid5(NS_DERIVED, f"{base}:1")
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive(_tamper(eid=1))
    squatter = make_event(0, eid=50, device_id="evil-01", **_QUIET)
    store.receive(squatter.model_copy(update={"event_id": base}))
    store.process_inbox(limit=1)
    store._live().execute(
        "UPDATE inbox SET raw_sha256 = ? WHERE event_id = ?", ("0" * 64, str(base))
    )
    live.catch_up()
    assert [e.event_id for e in _edge_rows(store)] == [later]
    assert live.reasons == ("derived_id_taken",)
    store.process_inbox()
    (quarantined,) = store.quarantined()
    assert str(base).encode() in quarantined.raw


# ---------- IDs que ocupa una marca del outbox ----------


def _plant_mark(store: SqliteEventStore, taken: UUID) -> None:
    """Un P0 de otra fuente con secuencia reusada y ese ``event_id``: sale como marca."""
    planted = make_event(0, event_type="panic.pressed", payload=PANIC).model_copy(
        update={"event_id": taken}
    )
    assert store.receive(planted).status.value == "conflict"


def test_a_derived_skips_the_id_of_a_conflict_mark(store: SqliteEventStore) -> None:
    # V7-0013-01: el derivado toma el candidato siguiente y no choca con la marca.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(0, eid=1))
    live.catch_up()
    panic = make_event(1, eid=0xA, event_type="panic.pressed", payload=PANIC)
    store.receive(panic)
    _plant_mark(store, uuid5(NS_DERIVED, f"{panic.event_id}:0"))
    store.process_inbox()
    live.catch_up()
    created = [e for e in _edge_rows(store) if e.event_type == "incident.created"]
    assert len(created) == 1
    assert [a for a in store.anomalies() if a.device_id == EDGE.device_id] == []
    assert "derived_id_taken" in live.reasons


def test_a_tick_skips_the_id_of_a_conflict_mark(store: SqliteEventStore) -> None:
    # V8-0013-01: el ``clock.tick`` tampoco elige el ``event_id`` de una marca.
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    _put(store, _tamper(0, eid=1))
    live.catch_up()
    due = live.next_deadline()
    assert due is not None
    _plant_mark(store, projection._tick_id(EDGE.device_id, EDGE.boot_id, live._sequence))
    store.process_inbox()
    assert live.tick(due + timedelta(seconds=1)) is True
    assert [a for a in store.anomalies() if a.device_id == EDGE.device_id] == []
