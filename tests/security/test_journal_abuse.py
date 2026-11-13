"""L6: abuso de persistencia del journal (ROADMAP Sprint 2, QUALITY_GATES §4).

Tamaños, rutas, inyección SQL vía datos del evento, permisos y anomalías que un atacante
puede repetir. Todo con SQLite real en un directorio temporal.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import (
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
    UnsafePath,
)
from guardian_contracts import MAX_EVENT_BYTES, ContractViolation, serialize_event, validate_event

ROOT = Path(__file__).resolve().parents[2]
VALID = [
    json.loads(p.read_text("utf-8"))
    for p in sorted((ROOT / "packages/contracts/examples/valid").glob("*.json"))
]
# Un ``payload.aggregate`` solo lo emite el store al cerrar una ventana (ADR-0012): si llega
# de una fuente es un resumen falsificado y no entra al journal (ADV-0005-57).
SUMMARIES = [e for e in VALID if "aggregate" in e["payload"]]
VALID = [e for e in VALID if "aggregate" not in e["payload"]]


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT) as s:
        yield s


@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    index=st.integers(min_value=0, max_value=len(VALID) - 1),
    sequence=st.integers(min_value=0, max_value=2**53 - 1),
)
def test_any_valid_event_round_trips_byte_for_byte(
    store: SqliteEventStore, index: int, sequence: int
) -> None:
    raw = dict(VALID[index])
    raw["sequence"] = sequence
    raw["event_id"] = str(UUID(int=sequence + 1, version=4))
    event = validate_event(raw)
    receipt = store.receive(event)
    store.process_inbox()
    replayed = [e for e in store.replay() if e.event_id == event.event_id]
    assert len(replayed) == 1
    if receipt.status is ReceiptStatus.CONFLICT:
        # Otro ejemplo ya usó ese ``event_id`` o esa secuencia: el journal no cambia.
        assert serialize_event(replayed[0]) != serialize_event(event)
    else:
        assert serialize_event(replayed[0]) == serialize_event(event)


@pytest.mark.parametrize("index", range(len(SUMMARIES)))
def test_a_summary_from_a_source_never_reaches_the_journal(
    store: SqliteEventStore, index: int
) -> None:
    assert SUMMARIES, "los ejemplos válidos tienen que incluir resúmenes"
    event = validate_event(SUMMARIES[index])
    assert store.receive(event).status is ReceiptStatus.CONFLICT
    store.process_inbox()
    assert list(store.replay()) == []


@pytest.mark.parametrize(
    "hostile",
    [
        "x'); DROP TABLE journal; --",
        '" OR 1=1 --',
        "'; ATTACH DATABASE '/dev/null' AS pwn; --",
    ],
)
def test_sql_text_cannot_reach_the_store_through_ids(hostile: str) -> None:
    # Los ``id`` tienen patrón ``^[a-z0-9][a-z0-9-]{0,62}$``: el contrato frena la cadena
    # antes del store, y el store igual usa parámetros (ver test siguiente).
    with pytest.raises(ContractViolation):
        make_event(0, device_id=hostile)


def test_sql_looking_ids_are_stored_as_data(store: SqliteEventStore) -> None:
    # Lo más parecido a SQL que admite el patrón: guiones dobles de comentario.
    event = make_event(0, device_id="drop-table-journal--")
    store.receive(event)
    store.process_inbox()
    assert list(store.replay("drop-table-journal--")) == [event]
    names = {r[0] for r in store._rows("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"journal", "inbox", "devices", "anomalies", "boots"} <= names


def test_largest_event_is_stored_and_larger_is_impossible(store: SqliteEventStore) -> None:
    base = serialize_event(make_event(0))
    assert len(base) < MAX_EVENT_BYTES
    # Un evento que pase 16 KiB no se puede construir: el contrato lo frena (PROTOCOLO §1).
    with pytest.raises(ContractViolation):
        validate_event(
            json.loads(base) | {"payload": {"link": "gnss", "signal_dbm": None, "x": "a" * 17000}}
        )
    receipts = store.receive_many([make_event(s) for s in range(1000)])
    assert all(r.status is ReceiptStatus.ACCEPTED for r in receipts)


def test_repeated_conflicts_do_not_grow_without_bound(store: SqliteEventStore) -> None:
    store.receive(make_event(0, eid=1))
    hostile = make_event(0, eid=2)
    for _ in range(500):
        assert store.receive(hostile).status is ReceiptStatus.CONFLICT
    assert len(store.anomalies()) == 1


@pytest.mark.parametrize(
    "target",
    ["/dev/null", "/dev/zero", "/proc/self/status", "/"],
)
def test_store_never_opens_non_regular_files(target: str) -> None:
    with pytest.raises((UnsafePath, StoreError)):
        SqliteEventStore.open(Path(target), boot_id=BOOT)


def test_dot_dot_path_is_rejected(tmp_path: Path) -> None:
    # Un ``..`` detrás de un symlink saldría por el padre del destino del enlace: no se
    # acepta ninguno (ADV-0003-55).
    (tmp_path / "a").mkdir()
    db = tmp_path / "a" / ".." / "j.sqlite3"
    with pytest.raises(UnsafePath, match="no nombra un archivo"):
        SqliteEventStore.open(db, boot_id=BOOT)
    assert not (tmp_path / "j.sqlite3").exists()


def test_attach_through_the_store_connection_is_denied(store: SqliteEventStore) -> None:
    with pytest.raises(sqlite3.DatabaseError):
        store._live().execute("ATTACH DATABASE '/dev/null' AS x")


def test_load_extension_is_not_enabled(store: SqliteEventStore) -> None:
    with pytest.raises(sqlite3.OperationalError):
        store._live().execute("SELECT load_extension('/nonexistent/x')")


def test_error_messages_do_not_leak_event_values(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    db.write_bytes(b"secreto-1234" * 400)
    with pytest.raises(StoreError) as info:
        SqliteEventStore.open(db, boot_id=BOOT)
    assert "secreto" not in str(info.value)
