"""Especificación del `SqliteEventStore`: camino feliz, inbox, journal y replay.

Fuente: SPRINT-02-PLAN §4.2, ADR-0003 (un solo escritor, commit antes del ACK),
ADR-0011 (deduplicación por `event_id`, secuencia persistida, anomalías de integridad,
orden por `(device_id, device_epoch, sequence)`) y PROTOCOLO_EVENTOS §3.

Cubre: abrir y cerrar (context manager, reabrir), `receive` con sus tres resultados,
deduplicación contra inbox y journal, conflictos `sequence_reused` y `event_id_reused`
que no se pierden, `receive_many` (todo o nada y duplicados internos), `process_inbox`
(orden de llegada, `limit`, nunca en ambos ni en ninguno), `replay` ordenado aunque los
eventos lleguen desordenados, `next_sequence` persistido, `boots`, migraciones y
`schema_version`.

Los errores, permisos, `fault_hook` y abuso están en `test_journal_store_errors_spec.py`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from guardian_adapters import sqlite_store
from guardian_contracts import GuardianEvent, parse_event, serialize_event

pytestmark = pytest.mark.spec

# Se importa el módulo (no sus nombres) para que el orden de imports no dependa de que exista.
LATEST_VERSION = sqlite_store.LATEST_VERSION
MIGRATIONS = sqlite_store.MIGRATIONS
Anomaly = sqlite_store.Anomaly
Migration = sqlite_store.Migration
Receipt = sqlite_store.Receipt
ReceiptStatus = sqlite_store.ReceiptStatus
SqliteEventStore = sqlite_store.SqliteEventStore

ACCEPTED = ReceiptStatus.ACCEPTED
DUPLICATE = ReceiptStatus.DUPLICATE
CONFLICT = ReceiptStatus.CONFLICT


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


@pytest.fixture
def store(db: Path, spec: SimpleNamespace) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as opened:
        yield opened


def _wire(events: Any) -> list[bytes]:
    return [serialize_event(e) for e in events]


def _reopen(db: Path, spec: SimpleNamespace, n: int) -> SqliteEventStore:
    return SqliteEventStore.open(db, boot_id=spec.boot_uuid(n))


# ---------------------------------------------------------------------------
# Tipos públicos
# ---------------------------------------------------------------------------


def test_receipt_status_values() -> None:
    """§4.2 fija los tres estados del PR A; §5.4 (PR B) agrega `aggregated` y `refused`."""
    assert ReceiptStatus.ACCEPTED == "accepted"
    assert ReceiptStatus.DUPLICATE == "duplicate"
    assert ReceiptStatus.CONFLICT == "conflict"
    assert ReceiptStatus.AGGREGATED == "aggregated"
    assert ReceiptStatus.REFUSED == "refused"
    assert {s.value for s in ReceiptStatus} == {
        "accepted",
        "duplicate",
        "conflict",
        "aggregated",
        "refused",
    }


def test_receipt_is_immutable(store: SqliteEventStore, spec: SimpleNamespace) -> None:
    receipt = store.receive(spec.journal_event(0))
    assert isinstance(receipt, Receipt)
    with pytest.raises((AttributeError, TypeError, ValueError)):
        receipt.status = DUPLICATE  # type: ignore[misc]


def test_migrations_are_consecutive_from_one_and_immutable() -> None:
    assert isinstance(MIGRATIONS, tuple)
    assert MIGRATIONS, "debe haber al menos una migración"
    assert [m.version for m in MIGRATIONS] == list(range(1, len(MIGRATIONS) + 1))
    assert LATEST_VERSION == MIGRATIONS[-1].version == len(MIGRATIONS)
    for migration in MIGRATIONS:
        assert isinstance(migration, Migration)
        assert isinstance(migration.name, str)
        assert migration.name
        assert isinstance(migration.sql, str)
        assert migration.sql.strip()
    with pytest.raises((AttributeError, TypeError, ValueError)):
        MIGRATIONS[0].version = 99  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Abrir, cerrar y reabrir
# ---------------------------------------------------------------------------


def test_open_creates_empty_store_at_latest_version(db: Path, spec: SimpleNamespace) -> None:
    assert not db.parent.exists()
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as store:
        assert isinstance(store, SqliteEventStore)
        assert db.is_file()
        assert store.schema_version() == LATEST_VERSION
        assert store.inbox_pending() == 0
        assert store.journal_count() == 0
        assert list(store.replay()) == []
        assert store.anomalies() == []
        assert store.next_sequence("sim-device-01") == 0
        assert store.boots() == [spec.boot_uuid(1)]


def test_close_then_reopen_works_and_keeps_data(db: Path, spec: SimpleNamespace) -> None:
    store = SqliteEventStore.open(db, boot_id=spec.boot_uuid(1))
    store.receive(spec.journal_event(0))
    store.process_inbox()
    store.receive(spec.journal_event(1))
    store.close()
    with _reopen(db, spec, 2) as again:
        assert again.journal_count() == 1
        assert again.inbox_pending() == 1
        assert again.schema_version() == LATEST_VERSION
        assert again.process_inbox() == 1
        assert _wire(again.replay()) == _wire([spec.journal_event(0), spec.journal_event(1)])


def test_boots_records_every_open_in_order(db: Path, spec: SimpleNamespace) -> None:
    for n in (1, 2, 3):
        with _reopen(db, spec, n):
            pass
    with _reopen(db, spec, 4) as store:
        boots = store.boots()
    assert boots == [spec.boot_uuid(n) for n in (1, 2, 3, 4)]
    assert all(isinstance(b, UUID) for b in boots)


# ---------------------------------------------------------------------------
# receive: aceptado, duplicado
# ---------------------------------------------------------------------------


def test_receive_new_event_is_accepted_into_inbox(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    event = spec.journal_event(0)
    receipt = store.receive(event)
    assert receipt.status == ACCEPTED
    assert receipt.event_id == event.event_id
    assert isinstance(receipt.event_id, UUID)
    assert store.inbox_pending() == 1
    assert store.journal_count() == 0
    # El replay lee el journal, no el inbox.
    assert list(store.replay()) == []
    assert store.next_sequence("sim-device-01") == 1


def test_receive_same_event_twice_is_duplicate_without_effect(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    event = spec.journal_event(0)
    assert store.receive(event).status == ACCEPTED
    again = store.receive(spec.journal_event(0))  # mismo contenido, otro objeto
    assert again.status == DUPLICATE
    assert again.event_id == event.event_id
    assert store.inbox_pending() == 1
    assert store.anomalies() == []
    assert store.next_sequence("sim-device-01") == 1


def test_duplicate_is_detected_against_the_journal_too(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    event = spec.journal_event(0)
    store.receive(event)
    assert store.process_inbox() == 1
    assert store.receive(event).status == DUPLICATE
    assert store.inbox_pending() == 0
    assert store.journal_count() == 1
    assert _wire(store.replay()) == _wire([event])


def test_duplicate_detection_survives_reopen(db: Path, spec: SimpleNamespace) -> None:
    event = spec.journal_event(0)
    with _reopen(db, spec, 1) as store:
        store.receive(event)
    with _reopen(db, spec, 2) as store:
        assert store.receive(event).status == DUPLICATE
        store.process_inbox()
    with _reopen(db, spec, 3) as store:
        assert store.receive(event).status == DUPLICATE
        assert store.journal_count() == 1
        assert store.inbox_pending() == 0


# ---------------------------------------------------------------------------
# Conflictos: anomalías de integridad que no se pierden (ADR-0011)
# ---------------------------------------------------------------------------


def _assert_anomaly(anomaly: Anomaly, kind: str, event: GuardianEvent) -> None:
    assert isinstance(anomaly, Anomaly)
    assert anomaly.kind == kind
    assert anomaly.event_id == event.event_id
    assert anomaly.device_id == event.device_id
    assert anomaly.sequence == event.sequence
    assert isinstance(anomaly.raw, bytes)
    assert anomaly.raw == serialize_event(event)
    assert serialize_event(parse_event(anomaly.raw)) == serialize_event(event)


@pytest.mark.parametrize("processed", [False, True], ids=["in_inbox", "in_journal"])
def test_sequence_reused_by_other_event_id_is_conflict(
    store: SqliteEventStore, spec: SimpleNamespace, processed: bool
) -> None:
    original = spec.journal_event(0, sequence=7)
    store.receive(original)
    if processed:
        store.process_inbox()
    intruder = spec.journal_event(1, sequence=7, payload={"ignition_on": False})
    receipt = store.receive(intruder)
    assert receipt.status == CONFLICT
    assert receipt.event_id == intruder.event_id
    [anomaly] = store.anomalies()
    _assert_anomaly(anomaly, "sequence_reused", intruder)
    # No entra al inbox ni al journal; el original sigue intacto.
    assert store.inbox_pending() + store.journal_count() == 1
    store.process_inbox()
    assert _wire(store.replay()) == _wire([original])
    assert store.next_sequence("sim-device-01") == 8


@pytest.mark.parametrize("processed", [False, True], ids=["in_inbox", "in_journal"])
def test_event_id_reused_with_other_content_is_conflict(
    store: SqliteEventStore, spec: SimpleNamespace, processed: bool
) -> None:
    original = spec.journal_event(0, sequence=3)
    store.receive(original)
    if processed:
        store.process_inbox()
    same_id = spec.journal_event(
        0, sequence=4, payload={"ignition_on": False}, event_id=str(original.event_id)
    )
    assert same_id.event_id == original.event_id
    receipt = store.receive(same_id)
    assert receipt.status == CONFLICT
    assert receipt.event_id == original.event_id
    [anomaly] = store.anomalies()
    _assert_anomaly(anomaly, "event_id_reused", same_id)
    store.process_inbox()
    assert _wire(store.replay()) == _wire([original])
    assert store.journal_count() == 1


def test_event_id_reused_with_only_envelope_change_is_conflict(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    """El "mismo JSON canónico" incluye el sobre: otro `boot_id` ya es otro contenido."""
    original = spec.journal_event(0, boot=1)
    store.receive(original)
    other_boot = spec.journal_event(0, boot=2)
    assert other_boot.event_id == original.event_id
    assert store.receive(other_boot).status == CONFLICT
    [anomaly] = store.anomalies()
    assert anomaly.kind == "event_id_reused"
    assert anomaly.raw == serialize_event(other_boot)


def test_conflicting_event_does_not_advance_sequence(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    store.receive(spec.journal_event(0, sequence=2))
    # Mismo event_id con otro contenido y una secuencia mucho mayor: no se acepta.
    clash = spec.journal_event(
        0,
        sequence=500,
        payload={"ignition_on": False},
        event_id=str(spec.journal_event(0).event_id),
    )
    assert store.receive(clash).status == CONFLICT
    assert store.next_sequence("sim-device-01") == 3


def test_anomalies_are_kept_in_detection_order_and_survive_reopen(
    db: Path, spec: SimpleNamespace
) -> None:
    first = spec.journal_event(0, sequence=0)
    second = spec.journal_event(1, sequence=1)
    seq_clash = spec.journal_event(2, sequence=0, payload={"ignition_on": False})
    id_clash = spec.journal_event(
        9, sequence=1, payload={"ignition_on": False}, event_id=str(second.event_id)
    )
    with _reopen(db, spec, 1) as store:
        store.receive(first)
        store.receive(second)
        assert store.receive(seq_clash).status == CONFLICT
        assert store.receive(id_clash).status == CONFLICT
        detected = store.anomalies()
    assert [a.kind for a in detected] == ["sequence_reused", "event_id_reused"]
    with _reopen(db, spec, 2) as store:
        kept = store.anomalies()
    assert [(a.kind, a.event_id, a.device_id, a.sequence, a.raw) for a in kept] == [
        (a.kind, a.event_id, a.device_id, a.sequence, a.raw) for a in detected
    ]
    assert kept[0].raw == serialize_event(seq_clash)
    assert kept[1].raw == serialize_event(id_clash)


def test_anomaly_is_immutable(store: SqliteEventStore, spec: SimpleNamespace) -> None:
    store.receive(spec.journal_event(0))
    store.receive(spec.journal_event(1, sequence=0, payload={"ignition_on": False}))
    [anomaly] = store.anomalies()
    with pytest.raises((AttributeError, TypeError, ValueError)):
        anomaly.kind = "other"  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError, ValueError)):
        anomaly.raw = b""  # type: ignore[misc]


def test_same_sequence_on_other_device_is_not_a_conflict(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    a = spec.journal_event(0, sequence=0, device_id="sim-device-01")
    b = spec.journal_event(1, sequence=0, device_id="sim-device-02")
    assert store.receive(a).status == ACCEPTED
    assert store.receive(b).status == ACCEPTED
    assert store.anomalies() == []
    assert store.next_sequence("sim-device-01") == 1
    assert store.next_sequence("sim-device-02") == 1


# ---------------------------------------------------------------------------
# receive_many: una transacción, todo o nada
# ---------------------------------------------------------------------------


def test_receive_many_accepts_batch_in_order(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    batch = [spec.journal_event(n) for n in range(5)]
    receipts = store.receive_many(batch)
    assert isinstance(receipts, list)
    assert [r.event_id for r in receipts] == [e.event_id for e in batch]
    assert [r.status for r in receipts] == [ACCEPTED] * 5
    assert store.inbox_pending() == 5
    assert store.next_sequence("sim-device-01") == 5


def test_receive_many_empty_batch(store: SqliteEventStore) -> None:
    assert store.receive_many([]) == []
    assert store.inbox_pending() == 0


def test_receive_many_duplicates_inside_the_batch_count_from_the_second(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    a, b = spec.journal_event(0), spec.journal_event(1)
    receipts = store.receive_many([a, b, a, spec.journal_event(0), b])
    assert [r.status for r in receipts] == [ACCEPTED, ACCEPTED, DUPLICATE, DUPLICATE, DUPLICATE]
    assert store.inbox_pending() == 2
    assert store.anomalies() == []


def test_receive_many_mixes_prior_duplicates_and_conflicts(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    store.receive(spec.journal_event(0))
    clash = spec.journal_event(5, sequence=0, payload={"ignition_on": False})
    receipts = store.receive_many([spec.journal_event(0), clash, spec.journal_event(1)])
    assert [r.status for r in receipts] == [DUPLICATE, CONFLICT, ACCEPTED]
    [anomaly] = store.anomalies()
    assert anomaly.kind == "sequence_reused"
    assert anomaly.raw == serialize_event(clash)
    assert store.inbox_pending() == 2


def test_receive_many_sequence_clash_inside_the_batch(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    first = spec.journal_event(0, sequence=4)
    clash = spec.journal_event(1, sequence=4, payload={"ignition_on": False})
    receipts = store.receive_many([first, clash])
    assert [r.status for r in receipts] == [ACCEPTED, CONFLICT]
    assert [a.kind for a in store.anomalies()] == ["sequence_reused"]


# ---------------------------------------------------------------------------
# process_inbox
# ---------------------------------------------------------------------------


def test_process_inbox_moves_everything_and_returns_count(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    store.receive_many([spec.journal_event(n) for n in range(4)])
    assert store.process_inbox() == 4
    assert store.inbox_pending() == 0
    assert store.journal_count() == 4
    assert store.process_inbox() == 0
    assert store.journal_count() == 4


def test_process_inbox_limit_moves_in_arrival_order(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    """Llegan 5, 3, 9: el primero en moverse es el primero en llegar, no el de menor secuencia."""
    arrivals = [spec.journal_event(n) for n in (5, 3, 9)]
    for event in arrivals:
        store.receive(event)
    assert store.process_inbox(limit=1) == 1
    assert [e.sequence for e in store.replay()] == [5]
    assert store.inbox_pending() == 2
    assert store.process_inbox(limit=1) == 1
    assert [e.sequence for e in store.replay()] == [3, 5]
    assert store.process_inbox(limit=10) == 1
    assert [e.sequence for e in store.replay()] == [3, 5, 9]


def test_event_is_never_in_both_or_neither(store: SqliteEventStore, spec: SimpleNamespace) -> None:
    store.receive_many([spec.journal_event(n) for n in range(7)])
    total = 7
    for step in (2, 2, 2, 2):
        store.process_inbox(limit=step)
        assert store.inbox_pending() + store.journal_count() == total
    assert store.journal_count() == total
    assert len({e.event_id for e in store.replay()}) == total


# ---------------------------------------------------------------------------
# replay
# ---------------------------------------------------------------------------


def test_replay_is_in_sequence_order_even_if_received_out_of_order(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    order = [4, 0, 3, 1, 2]
    for n in order:
        store.receive(spec.journal_event(n))
    store.process_inbox()
    replayed = list(store.replay())
    assert [e.sequence for e in replayed] == [0, 1, 2, 3, 4]
    assert _wire(replayed) == _wire([spec.journal_event(n) for n in range(5)])
    assert all(isinstance(e, GuardianEvent) for e in replayed)


def test_replay_orders_by_device_then_sequence(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    events = [
        spec.journal_event(10, sequence=1, device_id="sim-device-02"),
        spec.journal_event(11, sequence=0, device_id="sim-device-01"),
        spec.journal_event(12, sequence=0, device_id="sim-device-02"),
        spec.journal_event(13, sequence=1, device_id="sim-device-01"),
    ]
    store.receive_many(events)
    store.process_inbox()
    got = [(e.device_id, e.sequence) for e in store.replay()]
    assert got == [
        ("sim-device-01", 0),
        ("sim-device-01", 1),
        ("sim-device-02", 0),
        ("sim-device-02", 1),
    ]


def test_replay_filters_by_device(store: SqliteEventStore, spec: SimpleNamespace) -> None:
    store.receive_many(
        [
            spec.journal_event(0, sequence=0, device_id="sim-device-01"),
            spec.journal_event(1, sequence=0, device_id="sim-device-02"),
            spec.journal_event(2, sequence=1, device_id="sim-device-01"),
        ]
    )
    store.process_inbox()
    assert [e.event_id for e in store.replay("sim-device-01")] == [
        spec.journal_event(0).event_id,
        spec.journal_event(2, sequence=1).event_id,
    ]
    assert [e.device_id for e in store.replay(device_id="sim-device-02")] == ["sim-device-02"]
    assert list(store.replay("sim-device-99")) == []


def test_replay_round_trips_every_event_type(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    events = [
        spec.journal_event(i, event_type=t, payload=spec.valid_payloads[t])
        for i, t in enumerate(spec.event_types)
    ]
    store.receive_many(events)
    assert store.process_inbox() == len(events)
    assert _wire(store.replay()) == _wire(events)


def test_replay_after_reopen_is_identical(db: Path, spec: SimpleNamespace) -> None:
    with _reopen(db, spec, 1) as store:
        for n in (2, 0, 1):
            store.receive(spec.journal_event(n))
        store.process_inbox()
        before = _wire(store.replay())
    with _reopen(db, spec, 2) as store:
        assert _wire(store.replay()) == before


# ---------------------------------------------------------------------------
# next_sequence (ADR-0011: persistida en la misma transacción)
# ---------------------------------------------------------------------------


def test_next_sequence_is_max_received_plus_one_even_out_of_order(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    assert store.next_sequence("sim-device-01") == 0
    store.receive(spec.journal_event(5))
    assert store.next_sequence("sim-device-01") == 6
    store.receive(spec.journal_event(2))
    assert store.next_sequence("sim-device-01") == 6
    store.receive(spec.journal_event(9))
    assert store.next_sequence("sim-device-01") == 10
    assert store.next_sequence("sim-device-77") == 0


def test_next_sequence_counts_inbox_and_journal(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    store.receive(spec.journal_event(0))
    store.process_inbox()
    store.receive(spec.journal_event(1))
    assert store.next_sequence("sim-device-01") == 2


def test_next_sequence_survives_close_and_reopen(db: Path, spec: SimpleNamespace) -> None:
    with _reopen(db, spec, 1) as store:
        store.receive(spec.journal_event(3))
        store.receive(spec.journal_event(1))
        store.receive(spec.journal_event(2, device_id="sim-device-02", sequence=40))
    with _reopen(db, spec, 2) as store:
        assert store.next_sequence("sim-device-01") == 4
        assert store.next_sequence("sim-device-02") == 41
        store.process_inbox()
    with _reopen(db, spec, 3) as store:
        assert store.next_sequence("sim-device-01") == 4
        assert store.next_sequence("sim-device-02") == 41


def test_next_sequence_at_contract_maximum(store: SqliteEventStore, spec: SimpleNamespace) -> None:
    top = 2**53 - 1
    store.receive(spec.journal_event(0, sequence=top))
    assert store.next_sequence("sim-device-01") == top + 1


# ---------------------------------------------------------------------------
# Migraciones: N -> N+1 conserva datos
# ---------------------------------------------------------------------------


def test_migration_n_to_n_plus_one_keeps_data(
    db: Path, spec: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = [spec.journal_event(n) for n in range(3)]
    with _reopen(db, spec, 1) as store:
        store.receive_many(events)
        store.process_inbox(limit=2)
        assert store.schema_version() == LATEST_VERSION
    extra = Migration(
        version=LATEST_VERSION + 1,
        name="spec_extra_table",
        sql="CREATE TABLE spec_extra_table (x INTEGER);",
    )
    monkeypatch.setattr(sqlite_store, "MIGRATIONS", (*MIGRATIONS, extra))
    monkeypatch.setattr(sqlite_store, "LATEST_VERSION", LATEST_VERSION + 1)
    with _reopen(db, spec, 2) as store:
        assert store.schema_version() == LATEST_VERSION + 1
        assert store.journal_count() == 2
        assert store.inbox_pending() == 1
        assert store.next_sequence("sim-device-01") == 3
        store.process_inbox()
        assert _wire(store.replay()) == _wire(events)
        assert store.boots() == [spec.boot_uuid(1), spec.boot_uuid(2)]
