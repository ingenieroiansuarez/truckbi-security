"""Especificación del outbox transaccional del `SqliteEventStore` (migración 7).

Fuente: SPRINT-04-PLAN §4.2 y §4.6 ("Spec del outbox", L4), PROTOCOLO_EVENTOS §3 (puntos 2,
5 y 6), ADR-0012 (los P0 y P1 nunca se borran sin sincronizar; P2 se compacta), ADR-0014
(huella por fila, migraciones que nunca se reescriben) y SPRINT-04-PLAN §2 ("Outbox y
retención": un latido compactado sin sincronizar no llega a la nube y se cuenta).

API que se espera (módulo `guardian_adapters.sqlite_store`; los nombres que el plan no fija
están marcados con su ambigüedad):

- `LATEST_VERSION == 7`; `MIGRATIONS[6]` es la versión 7 y crea la tabla `outbox` con las
  columnas `position`, `event_id`, `state` y `reason` (§4.2).
- `SqliteEventStore.outbox_batch(limit=500, max_bytes=1_048_576) -> list[OutboxItem]`.
- `OutboxItem` con `position: int`, `event_id: UUID` y `raw: bytes` (AMBIGÜEDAD S4A-02: el
  plan dice "con los bytes guardados del evento" sin nombrar los campos).
- `SqliteEventStore.mark_synced(event_ids)` con un iterable de `UUID`.
- `SqliteEventStore.hold(event_id, reason, code)` con `code` ∈ {`"invalid"`,
  `"unsupported_version"`}; otro código es `ValueError` (AMBIGÜEDAD S4A-03).
- `SqliteEventStore.release_version(max_schema_version)` con el texto `"1.N"`; la
  comparación es numérica por la parte menor (AMBIGÜEDAD S4A-04).
- `SqliteEventStore.outbox_state() -> OutboxState` con `pending`, `synced`, `held_invalid`,
  `held_version`, `oldest_pending` (`position` del pendiente más viejo o `None`) y
  `compacted_unsynced` (AMBIGÜEDAD S4A-05: el plan no nombra los dos últimos campos).
- `ConflictMark.cited_id` (`sqlite_store.ConflictMark`, de `p0_conflict_marks()`): el
  `event_id` con que sale a la nube un P0 en conflicto (nombre tomado de la API pública del
  store; el requisito no lo nombra).

Cubre: migración y relleno de lo que ya estaba en el journal (desde las bases de prueba v5 y
v6), una entrada de outbox por fila del journal y en la misma transacción (también los
resúmenes de inundación que emite el store), nunca por el inbox, duplicados ni conflictos
de eventos que no son P0; un P0 en conflicto también entra, una sola vez (decisión de ian
del 2026-12-03 sobre ADV-0013-01/-54, docs/revisiones/PR-0013.md: "se sincroniza el P0 en
conflicto, con un `event_id` derivado si repite uno"), con su `event_id` si no lo usa otra
fila y si no con otro, determinista y que no choca con ninguna fila; orden, `limit` y
`max_bytes` de `outbox_batch`; bytes revalidados con su huella; estados y transiciones;
`release_version`; compactación de latidos; persistencia; y kill -9 a mitad de
`process_inbox` (L4) sin filas del journal sin outbox ni outbox sin fila.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from guardian_adapters import sqlite_store
from guardian_contracts import GuardianEvent, parse_event, serialize_event
from guardian_domain.clock import VirtualClock, format_utc

pytestmark = pytest.mark.spec

SqliteEventStore = sqlite_store.SqliteEventStore
ReceiptStatus = sqlite_store.ReceiptStatus
JournalCorrupted = sqlite_store.JournalCorrupted

FIXTURES = Path(__file__).resolve().parent / "fixtures"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
STATES = {"pending", "synced", "held_invalid", "held_version"}
DEFAULT_LIMIT = 500
DEFAULT_MAX_BYTES = 1_048_576


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


@pytest.fixture
def store(db: Path, spec: SimpleNamespace) -> Iterator[Any]:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as opened:
        yield opened


def _deliver(store: Any, events: list[GuardianEvent]) -> None:
    store.receive_many(events)
    while store.process_inbox():
        pass


def _events(spec: SimpleNamespace, count: int, start: int = 0, **kwargs: Any) -> list[Any]:
    return [spec.journal_event(n, **kwargs) for n in range(start, start + count)]


def _journal(store: Any) -> list[Any]:
    return list(store.journal_since())


def _ids(items: list[Any]) -> list[UUID]:
    return [i.event_id for i in items]


def _outbox_rows(db: Path) -> list[tuple[int, str, str, str | None]]:
    """La tabla `outbox` leída por fuera del store, en solo lectura (§4.2 fija sus columnas)."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return [
            (int(r[0]), str(r[1]), str(r[2]), None if r[3] is None else str(r[3]))
            for r in con.execute(
                "SELECT position, event_id, state, reason FROM outbox ORDER BY position"
            )
        ]
    finally:
        con.close()


def _journal_rows(db: Path) -> list[tuple[int, str]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return [
            (int(r[0]), str(r[1]))
            for r in con.execute("SELECT position, event_id FROM journal ORDER BY position")
        ]
    finally:
        con.close()


def _state(store: Any) -> tuple[int, int, int, int]:
    s = store.outbox_state()
    return (s.pending, s.synced, s.held_invalid, s.held_version)


# ---------------------------------------------------------------------------
# Migración 7
# ---------------------------------------------------------------------------


def test_latest_version_is_7_with_the_outbox_migration() -> None:
    assert sqlite_store.LATEST_VERSION == 7
    migration = sqlite_store.MIGRATIONS[6]
    assert migration.version == 7
    assert "outbox" in migration.sql


def test_new_store_is_at_version_7_with_an_empty_outbox(store: Any) -> None:
    assert store.schema_version() == 7
    state = store.outbox_state()
    assert _state(store) == (0, 0, 0, 0)
    assert state.oldest_pending is None
    assert state.compacted_unsynced == 0
    assert store.outbox_batch() == []


def _copy_fixture(name: str, target: Path) -> Path:
    target.mkdir(parents=True, mode=0o700)
    for file in ("journal.db", "journal.db.writer"):
        shutil.copyfile(FIXTURES / name / file, target / file)
        os.chmod(target / file, 0o600)
    return target / "journal.db"


def test_fixture_v6_is_a_version_6_store() -> None:
    """Sanidad: la base de prueba existe y no se regeneró con código nuevo."""
    con = sqlite3.connect(f"file:{FIXTURES / 'store_v6' / 'journal.db'}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "outbox" not in tables
        assert con.execute("SELECT count(*) FROM journal").fetchone()[0] == 3
        assert con.execute("SELECT count(*) FROM inbox").fetchone()[0] == 1
    finally:
        con.close()


def test_migration_7_backfills_pending_entries_for_the_existing_journal(
    tmp_path: Path, spec: SimpleNamespace
) -> None:
    """§4.2: "La migración crea las entradas `pending` de lo que ya está en el journal". Lo
    que estaba en el inbox entra al outbox cuando pasa al journal, no antes."""
    path = _copy_fixture("store_v6", tmp_path / "data")
    with SqliteEventStore.open(path, boot_id=spec.boot_uuid(9)) as migrated:
        assert migrated.schema_version() == 7
        journal = _journal(migrated)
        assert len(journal) == 3
        assert migrated.inbox_pending() == 1
        assert _state(migrated) == (3, 0, 0, 0)
        batch = migrated.outbox_batch()
        assert [i.position for i in batch] == [e.position for e in journal]
        assert _ids(batch) == [e.event.event_id for e in journal]
        assert [i.raw for i in batch] == [serialize_event(e.event) for e in journal]
        assert migrated.outbox_state().oldest_pending == journal[0].position
        while migrated.process_inbox():
            pass
        assert _state(migrated) == (4, 0, 0, 0)
        assert len(migrated.outbox_batch()) == 4
    assert {r[2] for r in _outbox_rows(path)} == {"pending"}


def test_migration_7_from_a_version_5_store(tmp_path: Path, spec: SimpleNamespace) -> None:
    """La base v5 (tres `ignition.changed` en el journal y, en `anomalies`, dos
    `panic.pressed` y un `door.opened` en conflicto `sequence_reused`) pasa por las
    migraciones 6 y 7. Decisión de ian del 2026-12-03 (ADV-0013-01/-54): los dos pánicos en
    conflicto (P0) también entran al outbox, con su propio `event_id` (ninguna otra fila lo
    usa) y sus bytes sin cambios; el `door.opened` en conflicto (no es P0) nunca entra."""
    path = _copy_fixture("store_v5", tmp_path / "data")
    with SqliteEventStore.open(path, boot_id=spec.boot_uuid(9)) as migrated:
        assert migrated.schema_version() == 7
        journal = _journal(migrated)
        assert [e.event.sequence for e in journal] == [0, 1, 2]
        journal_ids = [e.event.event_id for e in journal]
        marks = migrated.p0_conflict_marks()
        assert [m.event.event_type for m in marks] == ["panic.pressed", "panic.pressed"]
        batch = migrated.outbox_batch()
        batch_ids = _ids(batch)
        assert len(batch_ids) == len(set(batch_ids)) == 5
        # Las filas del journal siguen en el orden del journal.
        assert [i for i in batch_ids if i in journal_ids] == journal_ids
        for mark in marks:
            assert mark.cited_id == mark.event.event_id
            (item,) = [i for i in batch if i.event_id == mark.event.event_id]
            assert parse_event(item.raw) == mark.event
        door = UUID(spec.synth_uuid(0xE005))
        assert door not in batch_ids
        assert set(batch_ids) == {*journal_ids, *(m.event.event_id for m in marks)}
        assert _state(migrated) == (5, 0, 0, 0)


# ---------------------------------------------------------------------------
# Una entrada por fila del journal, en la misma transacción
# ---------------------------------------------------------------------------


def test_each_journal_row_gets_one_pending_entry_in_journal_order(
    db: Path, store: Any, spec: SimpleNamespace
) -> None:
    events = _events(spec, 5)
    _deliver(store, events)
    journal = _journal(store)
    batch = store.outbox_batch()
    assert [(i.position, i.event_id) for i in batch] == [
        (e.position, e.event.event_id) for e in journal
    ]
    assert _state(store) == (5, 0, 0, 0)
    rows = _outbox_rows(db)
    assert [(p, UUID(e)) for p, e, _, _ in rows] == [
        (e.position, e.event.event_id) for e in journal
    ]
    assert {r[2] for r in rows} == {"pending"}


def test_inbox_rows_are_not_in_the_outbox_until_they_reach_the_journal(
    store: Any, spec: SimpleNamespace
) -> None:
    store.receive_many(_events(spec, 3))
    assert store.inbox_pending() == 3
    assert store.outbox_batch() == []
    assert store.outbox_state().pending == 0
    assert store.process_inbox(limit=2) == 2
    assert len(store.outbox_batch()) == 2
    store.process_inbox()
    assert len(store.outbox_batch()) == 3


def test_duplicates_and_non_p0_conflicts_never_create_outbox_entries(
    store: Any, spec: SimpleNamespace
) -> None:
    """Un duplicado nunca crea otra entrada. Un conflicto de un evento que no es P0
    (`ignition.changed` con la secuencia reusada, `door.opened` con el `event_id` reusado)
    nunca entra al outbox: la decisión de ian del 2026-12-03 (ADV-0013-01/-54) solo
    sincroniza el P0 en conflicto."""
    first = spec.journal_event(0)
    _deliver(store, [first])
    assert store.receive(first).status == ReceiptStatus.DUPLICATE
    reused_sequence = spec.journal_event(1, sequence=0)
    assert store.receive(reused_sequence).status == ReceiptStatus.CONFLICT
    reused_id = spec.journal_event(0, event_type="door.opened", sequence=5)
    assert store.receive(reused_id).status == ReceiptStatus.CONFLICT
    while store.process_inbox():
        pass
    assert _ids(store.outbox_batch()) == [first.event_id]
    assert _state(store) == (1, 0, 0, 0)


# ---------------------------------------------------------------------------
# P0 en conflicto (decisión de ian del 2026-12-03, ADV-0013-01/-54)
# ---------------------------------------------------------------------------


def _panic(spec: SimpleNamespace, n: int, **kwargs: Any) -> Any:
    return spec.journal_event(
        n,
        event_type="panic.pressed",
        payload={"input_id": f"panic-{n}", "mode": "silent"},
        **kwargs,
    )


def _items_of(store: Any, event_id: UUID) -> list[Any]:
    return [i for i in store.outbox_batch() if i.event_id == event_id]


def _without_id(event: GuardianEvent) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(serialize_event(event))
    data.pop("event_id")
    return data


def test_p0_in_conflict_enters_the_outbox_once_with_its_own_event_id(
    db: Path, spec: SimpleNamespace
) -> None:
    """Decisión de ian del 2026-12-03 (ADV-0013-01/-54): un P0 (`panic.pressed`) que recibe
    `CONFLICT` por secuencia reusada sale a la nube por el outbox. Su `event_id` no lo usa
    ninguna otra fila, así que sale con el suyo y con sus bytes. Entra una sola vez aunque se
    reentregue, antes y después de sincronizarse, y aunque se reabra el store."""
    first = spec.journal_event(0)
    panic = _panic(spec, 1, sequence=0)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as store:
        _deliver(store, [first])
        assert store.receive(panic).status == ReceiptStatus.CONFLICT
        while store.process_inbox():
            pass
        (mark,) = store.p0_conflict_marks()
        assert mark.cited_id == panic.event_id
        (item,) = _items_of(store, panic.event_id)
        assert parse_event(item.raw) == panic
        assert set(_ids(store.outbox_batch())) == {first.event_id, panic.event_id}
        assert _state(store) == (2, 0, 0, 0)
        store.receive(panic)  # reentrega del mismo P0
        while store.process_inbox():
            pass
        assert len(_items_of(store, panic.event_id)) == 1
        assert _state(store) == (2, 0, 0, 0)
        store.mark_synced([panic.event_id])
        assert _items_of(store, panic.event_id) == []
        assert _state(store) == (1, 1, 0, 0)
        store.receive(panic)  # reentrega después de sincronizarse
        while store.process_inbox():
            pass
        assert _state(store) == (1, 1, 0, 0)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as again:
        assert _state(again) == (1, 1, 0, 0)
        assert _ids(again.outbox_batch()) == [first.event_id]


def _reused_id_store(db: Path, spec: SimpleNamespace, where: str) -> tuple[Any, Any, Any]:
    """Store con un `ignition.changed` (en el journal o todavía en el inbox) y un pánico en
    conflicto que reusa su `event_id` (`event_id_reused`)."""
    first = spec.journal_event(0)
    panic = _panic(spec, 1, sequence=7, event_id=str(first.event_id))
    store = SqliteEventStore.open(db, boot_id=spec.boot_uuid(1))
    if where == "journal":
        _deliver(store, [first])
    else:
        store.receive(first)
    assert store.receive(panic).status == ReceiptStatus.CONFLICT
    while store.process_inbox():
        pass
    return store, first, panic


@pytest.mark.parametrize("where", ["journal", "inbox"])
def test_p0_in_conflict_reusing_an_event_id_goes_out_with_a_derived_one(
    tmp_path: Path, spec: SimpleNamespace, where: str
) -> None:
    """Decisión de ian del 2026-12-03 (ADV-0013-01/-54): un P0 en conflicto que repite el
    `event_id` de otra fila (del journal o que estaba en el inbox) sale con otro `event_id`:
    distinto del suyo, que no choca con ninguna fila, determinista (el mismo en otro store con
    la misma historia y al reabrir) y con el resto del evento igual. Entra una sola vez aunque
    se reentregue y `mark_synced` con ese `event_id` lo saca del lote."""
    db = tmp_path / "a" / "journal.db"
    store, first, panic = _reused_id_store(db, spec, where)
    with store:
        (mark,) = store.p0_conflict_marks()
        sent = mark.cited_id
        assert sent != panic.event_id
        batch = store.outbox_batch()
        assert sorted(map(str, _ids(batch))) == sorted(map(str, [first.event_id, sent]))
        (item,) = _items_of(store, sent)
        out = parse_event(item.raw)
        assert out.event_id == sent
        assert _without_id(out) == _without_id(panic)
        assert sent not in {e.event.event_id for e in _journal(store)}
        assert store.has_event(sent) is False
        assert _state(store) == (2, 0, 0, 0)
        store.receive(panic)
        while store.process_inbox():
            pass
        assert len(_items_of(store, sent)) == 1
        assert _state(store) == (2, 0, 0, 0)
        store.mark_synced([sent])
        assert _items_of(store, sent) == []
        assert _state(store) == (1, 1, 0, 0)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as again:
        assert [m.cited_id for m in again.p0_conflict_marks()] == [sent]
        assert _state(again) == (1, 1, 0, 0)
    twin, _, _ = _reused_id_store(tmp_path / "b" / "journal.db", spec, where)
    with twin:
        assert [m.cited_id for m in twin.p0_conflict_marks()] == [sent]


def test_two_p0_in_conflict_reusing_the_same_event_id_get_distinct_ids(
    store: Any, spec: SimpleNamespace
) -> None:
    """Decisión de ian del 2026-12-03 (ADV-0013-01/-54): dos pánicos distintos en conflicto
    con el mismo `event_id` reusado salen los dos, cada uno con un `event_id` que no choca con
    ninguna fila ni con el otro."""
    first = spec.journal_event(0)
    _deliver(store, [first])
    a = _panic(spec, 1, sequence=7, event_id=str(first.event_id))
    b = _panic(spec, 2, sequence=8, event_id=str(first.event_id))
    assert store.receive(a).status == ReceiptStatus.CONFLICT
    assert store.receive(b).status == ReceiptStatus.CONFLICT
    while store.process_inbox():
        pass
    sent = [m.cited_id for m in store.p0_conflict_marks()]
    assert len(sent) == len(set(sent)) == 2
    assert first.event_id not in sent
    ids = _ids(store.outbox_batch())
    assert len(ids) == len(set(ids)) == 3
    assert set(ids) == {first.event_id, *sent}
    panics = [parse_event(i.raw) for i in store.outbox_batch() if i.event_id in sent]
    assert sorted(str(e.payload["input_id"]) for e in panics) == ["panic-1", "panic-2"]


def test_store_emitted_flood_summary_also_enters_the_outbox(
    db: Path, spec: SimpleNamespace
) -> None:
    """ "Cada fila que entra al journal" (§1, PR A punto 1) incluye el resumen de una ventana
    de inundación que emite el propio store (ADR-0012): sin outbox no llegaría a la nube."""
    clock = VirtualClock(T0)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1), clock=clock) as store:
        flood = [
            spec.journal_event(
                n,
                event_type="identity.failed",
                payload={"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1},
                source="edge",
                occurred_at=format_utc(T0 + timedelta(seconds=n)),
            )
            for n in range(25)
        ]
        receipts = store.receive_many(flood)
        assert ReceiptStatus.AGGREGATED in {r.status for r in receipts}
        clock.advance(timedelta(seconds=601))
        while store.process_inbox():
            pass
        journal = _journal(store)
        summaries = [e for e in journal if "aggregate" in e.event.payload]
        assert len(summaries) == 1
        assert _ids(store.outbox_batch()) == [e.event.event_id for e in journal]
    assert [p for p, *_ in _outbox_rows(db)] == [p for p, _ in _journal_rows(db)]


# ---------------------------------------------------------------------------
# outbox_batch: orden, límites y bytes
# ---------------------------------------------------------------------------


def test_batch_items_carry_the_stored_bytes_revalidated(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 3)
    _deliver(store, events)
    for item, event in zip(store.outbox_batch(), events, strict=True):
        assert isinstance(item.raw, bytes)
        assert item.raw == serialize_event(event)
        assert parse_event(item.raw) == event
        assert isinstance(item.event_id, UUID)


def test_batch_is_read_only(store: Any, spec: SimpleNamespace) -> None:
    _deliver(store, _events(spec, 4))
    first = store.outbox_batch()
    assert store.outbox_batch() == first
    assert _state(store) == (4, 0, 0, 0)


def test_batch_limit_returns_the_oldest_first(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 6)
    _deliver(store, events)
    assert _ids(store.outbox_batch(limit=2)) == [e.event_id for e in events[:2]]
    store.mark_synced([events[0].event_id, events[2].event_id])
    assert _ids(store.outbox_batch(limit=3)) == [e.event_id for e in (events[1], *events[3:5])]


def test_default_limit_is_500(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, DEFAULT_LIMIT + 3)
    _deliver(store, events)
    batch = store.outbox_batch()
    assert len(batch) == DEFAULT_LIMIT
    assert _ids(batch) == [e.event_id for e in events[:DEFAULT_LIMIT]]


def test_default_max_bytes_is_one_mebibyte(store: Any, spec: SimpleNamespace) -> None:
    """Con los valores por defecto, 500 incidentes de ~4 KiB (más de 1 MiB en total) salen en
    un lote de a lo sumo 1 MiB."""

    def big_incident(n: int) -> Any:
        sources = [spec.synth_uuid(0x5000_0000 + n * 1000 + k) for k in range(100)]
        return spec.journal_event(
            n,
            event_type="incident.created",
            payload={**spec.valid_payloads["incident.created"], "source_event_ids": sources},
            source="edge",
        )

    events = [big_incident(n) for n in range(DEFAULT_LIMIT)]
    size = len(serialize_event(events[0]))
    assert size * DEFAULT_LIMIT > DEFAULT_MAX_BYTES
    _deliver(store, events)
    batch = store.outbox_batch()
    assert sum(len(i.raw) for i in batch) <= DEFAULT_MAX_BYTES
    assert 0 < len(batch) < DEFAULT_LIMIT
    # El prefijo más largo que cabe (AMBIGÜEDAD S4A-06: con margen para el sobre del lote).
    assert len(batch) >= (DEFAULT_MAX_BYTES - 64) // size - 1
    assert _ids(batch) == [e.event_id for e in events[: len(batch)]]


def test_max_bytes_takes_the_longest_prefix_that_fits(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S4A-06: el tope se mide sobre la suma de los bytes guardados de los
    eventos. El margen de media fila deja lugar a un sobre de lote si la implementación lo
    cuenta."""
    events = _events(spec, 6)
    _deliver(store, events)
    size = len(serialize_event(events[0]))
    assert all(len(serialize_event(e)) == size for e in events)
    batch = store.outbox_batch(max_bytes=3 * size + size // 2)
    assert _ids(batch) == [e.event_id for e in events[:3]]
    assert sum(len(i.raw) for i in batch) <= 3 * size + size // 2


def test_an_event_bigger_than_max_bytes_goes_alone(store: Any, spec: SimpleNamespace) -> None:
    """§4.2: "Un evento que solo no cabe en `max_bytes` sale solo en su lote"; nunca queda
    atascado en el outbox."""
    events = _events(spec, 3)
    _deliver(store, events)
    size = len(serialize_event(events[0]))
    batch = store.outbox_batch(max_bytes=size // 2)
    assert _ids(batch) == [events[0].event_id]
    store.mark_synced([events[0].event_id])
    assert _ids(store.outbox_batch(max_bytes=size // 2)) == [events[1].event_id]


def test_a_tampered_journal_row_is_journal_corrupted(
    db: Path, store: Any, spec: SimpleNamespace
) -> None:
    """Los bytes se revalidan con su huella (§4.2): un byte cambiado nunca sale a la nube."""
    events = _events(spec, 2)
    _deliver(store, events)
    with sqlite3.connect(db) as con:
        con.execute(
            "UPDATE journal SET raw_sha256 = ? WHERE event_id = ?",
            ("0" * 64, str(events[1].event_id)),
        )
    with pytest.raises(JournalCorrupted):
        store.outbox_batch()


# ---------------------------------------------------------------------------
# Estados y transiciones
# ---------------------------------------------------------------------------


def test_mark_synced_moves_to_synced_and_leaves_the_batch(
    db: Path, store: Any, spec: SimpleNamespace
) -> None:
    events = _events(spec, 4)
    _deliver(store, events)
    store.mark_synced([events[0].event_id, events[1].event_id])
    assert _ids(store.outbox_batch()) == [e.event_id for e in events[2:]]
    assert _state(store) == (2, 2, 0, 0)
    states = {UUID(e): s for _, e, s, _ in _outbox_rows(db)}
    assert states[events[0].event_id] == "synced"
    assert states[events[2].event_id] == "pending"


def test_mark_synced_is_idempotent_and_ignores_unknown_ids(
    store: Any, spec: SimpleNamespace
) -> None:
    events = _events(spec, 2)
    _deliver(store, events)
    store.mark_synced([events[0].event_id])
    store.mark_synced([events[0].event_id])
    store.mark_synced([UUID(spec.synth_uuid(0xDEAD))])
    store.mark_synced([])
    assert _state(store) == (1, 1, 0, 0)
    assert _ids(store.outbox_batch()) == [events[1].event_id]


def test_mark_synced_does_not_touch_the_journal(store: Any, spec: SimpleNamespace) -> None:
    """PROTOCOLO §3.6 y ADR-0012: sincronizar no borra; el journal sigue completo."""
    events = _events(spec, 3)
    _deliver(store, events)
    store.mark_synced([e.event_id for e in events])
    assert [e.event for e in _journal(store)] == events
    assert list(store.replay()) == events


def test_hold_invalid_is_never_retried(db: Path, store: Any, spec: SimpleNamespace) -> None:
    """§4.2: `held_invalid` nunca se reintenta, se cuenta y queda para revisión humana."""
    events = _events(spec, 3)
    _deliver(store, events)
    store.hold(events[1].event_id, "bbox_inverted", "invalid")
    assert _ids(store.outbox_batch()) == [events[0].event_id, events[2].event_id]
    assert _state(store) == (2, 0, 1, 0)
    store.release_version("1.999")
    assert _state(store) == (2, 0, 1, 0)
    row = next(r for r in _outbox_rows(db) if UUID(r[1]) == events[1].event_id)
    assert row[2] == "held_invalid"
    assert row[3] == "bbox_inverted"
    # Retenido, no borrado (PROTOCOLO §3.5): el journal lo conserva.
    assert store.event(events[1].event_id) == events[1]


def test_hold_unsupported_version_waits_for_release(
    db: Path, store: Any, spec: SimpleNamespace
) -> None:
    tick = spec.journal_event(
        1, event_type="clock.tick", payload={"due_at": "2026-01-01T00:10:00Z"}, source="edge"
    )
    assert tick.schema_version == "1.2"
    events = [spec.journal_event(0), tick, spec.journal_event(2)]
    _deliver(store, events)
    store.hold(tick.event_id, "schema 1.2", "unsupported_version")
    assert _state(store) == (2, 0, 0, 1)
    assert tick.event_id not in _ids(store.outbox_batch())
    row = next(r for r in _outbox_rows(db) if UUID(r[1]) == tick.event_id)
    assert row[2] == "held_version"
    store.release_version("1.1")
    assert _state(store) == (2, 0, 0, 1)
    store.release_version("1.2")
    assert _state(store) == (3, 0, 0, 0)
    # Vuelve en su lugar: el orden del outbox es el del journal.
    assert _ids(store.outbox_batch()) == [e.event_id for e in events]


def test_release_version_compares_minor_versions_as_numbers(
    store: Any, spec: SimpleNamespace
) -> None:
    """AMBIGÜEDAD S4A-04: "≤ al anunciado" se lee como número (`1.10` > `1.9`), no como
    texto, igual que el rango `1.0` a `1.999` del schema (ADR-0008)."""
    newer = spec.journal_event(0, schema_version="1.10")
    _deliver(store, [newer])
    store.hold(newer.event_id, "schema 1.10", "unsupported_version")
    store.release_version("1.9")
    assert _state(store) == (0, 0, 0, 1)
    store.release_version("1.10")
    assert _state(store) == (1, 0, 0, 0)


def test_release_version_only_touches_held_version(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 4)
    _deliver(store, events)
    store.mark_synced([events[0].event_id])
    store.hold(events[1].event_id, "x", "invalid")
    store.hold(events[2].event_id, "y", "unsupported_version")
    store.release_version("1.999")
    assert _state(store) == (2, 1, 1, 0)
    assert _ids(store.outbox_batch()) == [events[2].event_id, events[3].event_id]


def test_hold_rejects_an_unknown_code(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S4A-03: el plan da dos códigos; otro es un error de programación."""
    events = _events(spec, 1)
    _deliver(store, events)
    with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
        store.hold(events[0].event_id, "x", "rate_limited")
    assert _state(store) == (1, 0, 0, 0)


def test_oldest_pending_is_the_lowest_pending_position(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 3)
    _deliver(store, events)
    positions = [e.position for e in _journal(store)]
    assert store.outbox_state().oldest_pending == positions[0]
    store.mark_synced([events[0].event_id])
    assert store.outbox_state().oldest_pending == positions[1]
    store.hold(events[1].event_id, "x", "invalid")
    assert store.outbox_state().oldest_pending == positions[2]
    store.mark_synced([events[2].event_id])
    assert store.outbox_state().oldest_pending is None


def test_outbox_state_survives_reopening(db: Path, spec: SimpleNamespace) -> None:
    events = _events(spec, 4)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as store:
        _deliver(store, events)
        store.mark_synced([events[0].event_id])
        store.hold(events[1].event_id, "x", "invalid")
        store.hold(events[2].event_id, "y", "unsupported_version")
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as again:
        assert _state(again) == (1, 1, 1, 1)
        assert _ids(again.outbox_batch()) == [events[3].event_id]


def test_redelivery_of_a_synced_event_keeps_it_synced(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 2)
    _deliver(store, events)
    store.mark_synced([events[0].event_id])
    assert store.receive(events[0]).status == ReceiptStatus.DUPLICATE
    while store.process_inbox():
        pass
    assert _state(store) == (1, 1, 0, 0)


# ---------------------------------------------------------------------------
# Compactación de latidos (§4.2 y §2)
# ---------------------------------------------------------------------------


def _heartbeats(spec: SimpleNamespace, count: int, start: int) -> list[Any]:
    return [
        spec.journal_event(
            n,
            event_type="device.heartbeat",
            payload=spec_payload_heartbeat(),
            source="edge",
            occurred_at=format_utc(T0 + timedelta(minutes=n)),
        )
        for n in range(start, start + count)
    ]


def spec_payload_heartbeat() -> dict[str, Any]:
    return {
        "uptime_s": 3600,
        "security_state": "NORMAL",
        "connectivity_state": "ONLINE",
        "power_state": "MAIN",
        "health_state": "HEALTHY",
        "config_version": 1,
        "outbox_backlog": 0,
    }


def test_compaction_removes_heartbeat_entries_and_counts_the_unsynced(
    db: Path, store: Any, spec: SimpleNamespace
) -> None:
    ignition = _events(spec, 2)
    beats = _heartbeats(spec, 4, start=2)
    _deliver(store, [ignition[0], *beats, ignition[1]])
    store.mark_synced([beats[0].event_id])  # uno ya llegó a la nube
    assert store.compact_heartbeats() == 4
    assert _ids(store.outbox_batch()) == [e.event_id for e in ignition]
    state = store.outbox_state()
    # La entrada del latido ya sincronizado también se borra (§4.2): no queda nada de él.
    assert (state.pending, state.synced) == (2, 0)
    assert state.compacted_unsynced == 3
    # Ninguna entrada del outbox apunta a una fila que ya no está (L4 de §4.2).
    assert {p for p, *_ in _outbox_rows(db)} <= {p for p, _ in _journal_rows(db)}


def test_compaction_never_touches_p0_or_p1_entries(store: Any, spec: SimpleNamespace) -> None:
    """ADR-0012: los P0 y P1 nunca se borran sin sincronizar."""
    panic = spec.journal_event(0, event_type="panic.pressed")
    door = spec.journal_event(1, event_type="door.opened")
    beats = _heartbeats(spec, 3, start=2)
    _deliver(store, [panic, door, *beats])
    store.compact_heartbeats()
    assert _ids(store.outbox_batch()) == [panic.event_id, door.event_id]
    assert store.outbox_state().compacted_unsynced == 3


def test_compacted_unsynced_survives_reopening(db: Path, spec: SimpleNamespace) -> None:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as store:
        _deliver(store, _heartbeats(spec, 2, start=0))
        store.compact_heartbeats()
        assert store.outbox_state().compacted_unsynced == 2
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as again:
        assert again.outbox_state().compacted_unsynced == 2
        assert again.outbox_batch() == []


# ---------------------------------------------------------------------------
# L4: kill -9 a mitad de process_inbox (§4.2 último punto, §4.6)
# ---------------------------------------------------------------------------

_CHILD_INGEST = r"""
import json
import os
import signal
import sys
import threading
from pathlib import Path
from uuid import UUID

from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import validate_event

args = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
template = args["template"]
store = SqliteEventStore.open(Path(args["db"]), boot_id=UUID(args["boot"]))
mode = args["mode"]
if mode == "timer":
    threading.Timer(args["delay"], lambda: os.kill(os.getpid(), signal.SIGKILL)).start()
start = args["start"]
for n in range(start, start + 200_000):
    event = dict(template)
    event["event_id"] = "00000000-0000-4000-8000-%012x" % (0xF0000000 + n)
    event["sequence"] = n
    store.receive_many([validate_event(event)])
    moved = store.process_inbox()
    if mode == "between" and n - start == args["kill_after"]:
        os.kill(os.getpid(), signal.SIGKILL)
    if n % 7 == 3:
        batch = store.outbox_batch(limit=2)
        store.mark_synced([item.event_id for item in batch])
print("not-killed", flush=True)
"""


def _kill_child(tmp_path: Path, db: Path, spec: SimpleNamespace, **args: Any) -> None:
    template = spec.make_event("ignition.changed", source="teltonika")
    payload = {"db": str(db), "boot": str(spec.boot_uuid(1)), "template": template, **args}
    args_path = tmp_path / "child-args.json"
    args_path.write_text(json.dumps(payload), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD_INGEST, str(args_path)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == -signal.SIGKILL, (proc.returncode, proc.stderr)
    assert "not-killed" not in proc.stdout


def _assert_journal_and_outbox_match(db: Path, spec: SimpleNamespace, boot: int) -> None:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(boot)) as store:
        journal = _journal(store)
        state = store.outbox_state()
        total = state.pending + state.synced + state.held_invalid + state.held_version
        assert total == len(journal)
        pending = [e.event.event_id for e in journal]
        batch = store.outbox_batch(limit=DEFAULT_LIMIT)
        assert set(_ids(batch)) <= set(pending)
    rows = _outbox_rows(db)
    assert {r[2] for r in rows} <= STATES
    assert [(p, e) for p, e, _, _ in rows] == _journal_rows(db)


@pytest.mark.parametrize("delay", [0.2, 0.45, 0.8])
def test_kill_9_at_any_time_leaves_no_journal_row_without_outbox(
    tmp_path: Path, db: Path, spec: SimpleNamespace, delay: float
) -> None:
    _kill_child(tmp_path, db, spec, mode="timer", delay=delay, start=0)
    _assert_journal_and_outbox_match(db, spec, 2)


@pytest.mark.parametrize("kill_after", [0, 5, 17])
def test_kill_9_between_transactions_keeps_journal_and_outbox_aligned(
    tmp_path: Path, db: Path, spec: SimpleNamespace, kill_after: int
) -> None:
    _kill_child(tmp_path, db, spec, mode="between", kill_after=kill_after, start=0)
    _assert_journal_and_outbox_match(db, spec, 2)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(3)) as store:
        assert store.journal_count() == kill_after + 1
