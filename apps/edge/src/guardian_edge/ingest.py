"""Pipeline de ingesta: cola acotada entre el adaptador y el store, con un escritor único.

La cola nunca descarta en silencio: si está llena, ``offer`` devuelve ``False`` y el
evento sigue siendo de la fuente, que no recibió ACK (PROTOCOLO §3, QUALITY_GATES P2).
El hilo escritor junta hasta ``batch_size`` eventos por transacción (un ``fsync`` por
lote con ``synchronous=FULL``), los pasa al journal y recién entonces avisa a cada
evento con su ``Receipt``.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass

from guardian_adapters.sqlite_store import Receipt, SqliteEventStore
from guardian_contracts import GuardianEvent

__all__ = ["IngestPipeline", "OnPersisted"]

OnPersisted = Callable[[Receipt], None]


@dataclass(frozen=True, slots=True)
class _Item:
    event: GuardianEvent
    on_persisted: OnPersisted | None


_STOP = object()


class IngestPipeline:
    """Cola acotada con un hilo escritor único sobre ``SqliteEventStore``."""

    def __init__(self, store: SqliteEventStore, *, capacity: int, batch_size: int) -> None:
        for name, value in (("capacity", capacity), ("batch_size", batch_size)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} debe ser un entero >= 1")
        self._store = store
        self._batch_size = batch_size
        self._queue: queue.Queue[_Item | object] = queue.Queue(maxsize=capacity)
        self._thread: threading.Thread | None = None
        self._counters = threading.Lock()
        self._rejected_full = 0
        self._persisted = 0
        self._error: BaseException | None = None

    @property
    def rejected_full(self) -> int:
        """Ofertas rechazadas por cola llena (la fuente conserva esos eventos)."""
        with self._counters:
            return self._rejected_full

    @property
    def persisted(self) -> int:
        """Eventos con commit y ACK entregado."""
        with self._counters:
            return self._persisted

    @property
    def error(self) -> BaseException | None:
        """Error que detuvo al escritor, si lo hubo (los eventos en cola no tienen ACK)."""
        return self._error

    def start(self) -> None:
        """Arranca el hilo escritor."""
        if self._thread is not None:
            raise RuntimeError("el pipeline ya arrancó")
        self._thread = threading.Thread(target=self._write_loop, name="guardian-writer")
        self._thread.start()

    def stop(self) -> None:
        """Drena lo que ya está en cola y detiene el escritor."""
        if self._thread is None:
            return
        # Si el escritor murió con la cola llena, ``put`` bloquearía para siempre.
        while self._thread.is_alive():
            try:
                self._queue.put(_STOP, timeout=0.05)
                break
            except queue.Full:
                continue
        self._thread.join()
        self._thread = None

    def offer(self, event: GuardianEvent, on_persisted: OnPersisted | None = None) -> bool:
        """Encola ``event``; ``False`` si la cola está llena o el escritor se detuvo."""
        if self._thread is None or self._error is not None:
            with self._counters:
                self._rejected_full += 1
            return False
        try:
            self._queue.put_nowait(_Item(event, on_persisted))
        except queue.Full:
            with self._counters:
                self._rejected_full += 1
            return False
        return True

    def _take_batch(self) -> tuple[list[_Item], bool]:
        first = self._queue.get()
        if first is _STOP:
            return [], True
        batch = [first]
        stop = False
        while len(batch) < self._batch_size:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is _STOP:
                stop = True
                break
            batch.append(item)
        return [i for i in batch if isinstance(i, _Item)], stop

    def _write_loop(self) -> None:
        stop = False
        while not stop:
            batch, stop = self._take_batch()
            if not batch:
                continue
            try:
                receipts = self._store.receive_many([i.event for i in batch])
                self._store.process_inbox()
            except BaseException as exc:  # noqa: BLE001 - el error se expone en ``error``
                self._error = exc
                return
            with self._counters:
                self._persisted += len(receipts)
            for item, receipt in zip(batch, receipts, strict=True):
                if item.on_persisted is not None:
                    item.on_persisted(receipt)
