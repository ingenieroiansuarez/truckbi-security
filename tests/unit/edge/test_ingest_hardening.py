"""L1: ``IngestPipeline`` tras la revisión adversarial del PR #3 (autor).

Callbacks aislados (ADV-0003-01/53), rechazo por escritor detenido separado de la cola
llena (60), carrera ``offer``/``stop`` (05) y drenaje al detener. SQLite real.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import Receipt, SqliteEventStore
from guardian_edge.ingest import _STOP, IngestPipeline, _Item


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT) as s:
        yield s


class _Alive:
    def is_alive(self) -> bool:
        return True


def _boom(_: Receipt) -> None:
    raise RuntimeError("callback roto")


def test_callback_error_is_counted_and_the_writer_keeps_going(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=4)
    acks: list[Receipt] = []
    pipeline.start()
    try:
        assert pipeline.offer(make_event(0), _boom)
        assert pipeline.offer(make_event(1), acks.append)
        assert pipeline.offer(make_event(2), _boom)
    finally:
        pipeline.stop()
    assert pipeline.callback_errors == 2
    assert pipeline.error is None
    assert pipeline.persisted == 3
    assert [r.event_id for r in acks] == [make_event(1).event_id]
    assert store.journal_count() == 3


def test_base_exception_in_a_callback_is_not_swallowed(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)

    def interrupt(_: Receipt) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        pipeline._notify(interrupt, Receipt(make_event(0).event_id, None))  # type: ignore[arg-type]
    assert pipeline.callback_errors == 0


def test_offer_to_a_dead_writer_is_rejected_as_stopped(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline._thread = threading.Thread()  # type: ignore[assignment]  # nunca arrancó: no está vivo
    assert pipeline.offer(make_event(0)) is False
    assert (pipeline.rejected_stopped, pipeline.rejected_full) == (1, 0)


def test_offer_after_an_error_is_rejected_as_stopped(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline._thread = _Alive()  # type: ignore[assignment]
    pipeline._error = RuntimeError("x")
    assert pipeline.offer(make_event(0)) is False
    assert pipeline.rejected_stopped == 1


def test_offer_after_stop_is_rejected_as_stopped(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline.start()
    pipeline.stop()
    assert pipeline.offer(make_event(0)) is False
    assert (pipeline.rejected_stopped, pipeline.rejected_full) == (1, 0)


def test_closed_flag_rejects_even_with_a_live_thread(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline._thread = _Alive()  # type: ignore[assignment]
    pipeline._closed = True
    assert pipeline.offer(make_event(0)) is False
    assert pipeline._queue.empty()


def test_full_queue_counts_as_full_not_as_stopped(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=1, batch_size=1)
    pipeline._thread = _Alive()  # type: ignore[assignment]
    assert pipeline.offer(make_event(0)) is True
    assert pipeline.offer(make_event(1)) is False
    assert (pipeline.rejected_full, pipeline.rejected_stopped) == (1, 0)


def test_item_enqueued_while_stopping_is_withdrawn_and_rejected(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline._thread = _Alive()  # type: ignore[assignment]
    real_put = pipeline._queue.put_nowait

    def put_then_close(item: object) -> None:
        real_put(item)
        pipeline._closed = True  # ``stop`` empezó justo después de encolar

    pipeline._queue.put_nowait = put_then_close  # type: ignore[method-assign]
    assert pipeline.offer(make_event(0)) is False
    assert pipeline._queue.empty()
    assert pipeline.rejected_stopped == 1


def test_item_already_taken_while_stopping_counts_as_accepted(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline._thread = _Alive()  # type: ignore[assignment]
    real_put = pipeline._queue.put_nowait

    def put_taken_then_close(item: object) -> None:
        real_put(item)
        pipeline._queue.get_nowait()  # el escritor (o el drenaje) ya lo tomó
        pipeline._closed = True

    pipeline._queue.put_nowait = put_taken_then_close  # type: ignore[method-assign]
    assert pipeline.offer(make_event(0)) is True
    assert pipeline.rejected_stopped == 0


def test_withdraw_removes_only_that_item(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    first, second = _Item(make_event(0), None), _Item(make_event(1), None)
    pipeline._queue.put_nowait(first)
    pipeline._queue.put_nowait(second)
    assert pipeline._withdraw(second) is True
    assert pipeline._withdraw(second) is False
    assert list(pipeline._queue.queue) == [first]


def test_stop_persists_what_was_left_behind_the_stop_marker(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    acks: list[Receipt] = []
    pipeline._queue.put_nowait(_STOP)
    pipeline._queue.put_nowait(_Item(make_event(0), acks.append))
    pipeline._queue.put_nowait(_STOP)  # una marca suelta en el resto se ignora
    pipeline.start()
    pipeline.stop()
    assert [r.event_id for r in acks] == [make_event(0).event_id]
    assert store.journal_count() == 1
    assert pipeline.abandoned == 0


def test_stop_after_writer_error_counts_what_it_abandons(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline._error = RuntimeError("el escritor murió")
    finished = threading.Thread(target=int)
    finished.start()
    finished.join()
    pipeline._thread = finished  # el escritor ya terminó
    pipeline._queue.put_nowait(_Item(make_event(0), None))
    pipeline._queue.put_nowait(_Item(make_event(1), None))
    pipeline.stop()
    assert pipeline.abandoned == 2
    assert store.journal_count() == 0


def test_drain_that_fails_to_persist_counts_as_abandoned(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline._queue.put_nowait(_Item(make_event(0), None))

    def broken(_self: object, _events: object) -> object:
        raise OSError("sin disco")

    monkeypatch.setattr(SqliteEventStore, "receive_many", broken)
    pipeline._drain()
    assert pipeline.abandoned == 1
    assert isinstance(pipeline.error, OSError)


def test_counters_start_at_zero(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=1, batch_size=1)
    assert (
        pipeline.rejected_full,
        pipeline.rejected_stopped,
        pipeline.callback_errors,
        pipeline.abandoned,
        pipeline.persisted,
    ) == (0, 0, 0, 0, 0)
