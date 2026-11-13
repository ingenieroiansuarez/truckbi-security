"""L1: pipeline de ingesta con cola acotada (autor). SQLite real en directorio temporal."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import Receipt, ReceiptStatus, SqliteEventStore
from guardian_edge.ingest import _STOP, IngestPipeline


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT) as s:
        yield s


@pytest.mark.parametrize("bad", [0, -1, True, 1.0])
def test_rejects_bad_sizes(store: SqliteEventStore, bad: object) -> None:
    with pytest.raises(ValueError, match="capacity"):
        IngestPipeline(store, capacity=bad, batch_size=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="batch_size"):
        IngestPipeline(store, capacity=1, batch_size=bad)  # type: ignore[arg-type]


def test_persists_in_batches_and_acks_after_commit(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=100, batch_size=8)
    receipts: list[Receipt] = []
    pipeline.start()
    for seq in range(20):
        assert pipeline.offer(make_event(seq), receipts.append)
    assert pipeline.offer(make_event(0))  # re-entrega sin callback
    pipeline.stop()
    assert pipeline.persisted == 21
    assert pipeline.rejected_full == 0
    assert pipeline.error is None
    assert [r.status for r in receipts] == [ReceiptStatus.ACCEPTED] * 20
    assert store.journal_count() == 20
    assert store.inbox_pending() == 0


def test_offer_before_start_is_rejected(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=1, batch_size=1)
    assert pipeline.offer(make_event(0)) is False
    assert pipeline.rejected_stopped == 1  # ADV-0003-60: no es "cola llena"
    assert pipeline.rejected_full == 0
    pipeline.stop()  # sin arrancar: no hace nada


def test_start_twice_fails(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=1, batch_size=1)
    pipeline.start()
    try:
        with pytest.raises(RuntimeError, match="arrancó"):
            pipeline.start()
    finally:
        pipeline.stop()


def test_full_queue_rejects_explicitly(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()
    entered = threading.Event()
    real = SqliteEventStore.receive_many

    def slow(self, events):  # type: ignore[no-untyped-def]
        entered.set()
        gate.wait(5)
        return real(self, events)

    monkeypatch.setattr(SqliteEventStore, "receive_many", slow)
    pipeline = IngestPipeline(store, capacity=2, batch_size=1)
    pipeline.start()
    assert pipeline.offer(make_event(0))
    assert entered.wait(5)
    assert pipeline.offer(make_event(1))
    assert pipeline.offer(make_event(2))
    assert pipeline.offer(make_event(3)) is False
    assert pipeline.rejected_full == 1
    gate.set()
    pipeline.stop()
    assert pipeline.persisted == 3
    assert store.journal_count() == 3


def test_writer_error_is_exposed_and_new_offers_rejected(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_self, _events):  # type: ignore[no-untyped-def]
        raise OSError("disco")

    monkeypatch.setattr(SqliteEventStore, "receive_many", broken)
    pipeline = IngestPipeline(store, capacity=4, batch_size=2)
    pipeline.start()
    assert pipeline.offer(make_event(0))
    pipeline._thread.join(5)  # type: ignore[union-attr]
    assert isinstance(pipeline.error, OSError)
    assert pipeline.offer(make_event(1)) is False
    pipeline.stop()
    assert pipeline.persisted == 0


def test_stop_does_not_hang_when_writer_died_with_full_queue(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()
    entered = threading.Event()

    def broken(_self, _events):  # type: ignore[no-untyped-def]
        entered.set()
        gate.wait(5)
        raise OSError("disco")

    monkeypatch.setattr(SqliteEventStore, "receive_many", broken)
    pipeline = IngestPipeline(store, capacity=1, batch_size=1)
    pipeline.start()
    assert pipeline.offer(make_event(0))
    assert entered.wait(5)
    assert pipeline.offer(make_event(1))  # la cola queda llena
    gate.set()
    pipeline.stop()
    assert isinstance(pipeline.error, OSError)


def test_stop_retries_put_while_queue_is_full(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()
    entered = threading.Event()
    real = SqliteEventStore.receive_many

    def slow(self, events):  # type: ignore[no-untyped-def]
        entered.set()
        gate.wait(5)
        return real(self, events)

    monkeypatch.setattr(SqliteEventStore, "receive_many", slow)
    pipeline = IngestPipeline(store, capacity=1, batch_size=1)
    pipeline.start()
    assert pipeline.offer(make_event(0))
    assert entered.wait(5)
    assert pipeline.offer(make_event(1))
    threading.Timer(0.2, gate.set).start()
    pipeline.stop()  # la cola está llena: reintenta hasta que el escritor libera lugar
    assert pipeline.persisted == 2


class _AliveThread:
    """Finge un escritor vivo para que ``offer`` encole sin arrancar el hilo."""

    def is_alive(self) -> bool:
        return True


def test_stop_marker_in_middle_of_batch_drains_what_came_before(
    store: SqliteEventStore,
) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=10)
    # Se llena la cola antes de arrancar el hilo: el lote ve los eventos y luego la marca.
    pipeline._thread = _AliveThread()  # type: ignore[assignment]  # finge "arrancado"
    assert pipeline.offer(make_event(0))
    assert pipeline.offer(make_event(1))
    pipeline._queue.put(_STOP)
    pipeline._thread = None
    pipeline.start()
    pipeline._thread.join(5)  # type: ignore[union-attr]
    assert pipeline.persisted == 2


def test_refused_is_not_counted_as_persisted(tmp_path: Path) -> None:
    from guardian_contracts import serialize_event
    from guardian_domain.retention import RetentionPolicy

    first = make_event(0)
    policy = RetentionPolicy(total_bytes=len(serialize_event(first)))
    with SqliteEventStore.open(tmp_path / "r.sqlite3", boot_id=BOOT, policy=policy) as store:
        pipeline = IngestPipeline(store, capacity=4, batch_size=4)
        receipts: list[Receipt] = []
        pipeline.start()
        assert pipeline.offer(first, receipts.append)
        assert pipeline.offer(make_event(1), receipts.append)
        pipeline.stop()
        assert [r.status for r in receipts] == [ReceiptStatus.ACCEPTED, ReceiptStatus.REFUSED]
        assert (pipeline.persisted, pipeline.refused) == (1, 1)
