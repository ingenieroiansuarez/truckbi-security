"""Pipeline de ingesta: cola acotada entre el adaptador y el store, con un escritor único.

La cola nunca descarta en silencio: si está llena, ``offer`` devuelve ``False`` y el
evento sigue siendo de la fuente, que no recibió ACK (PROTOCOLO §3, QUALITY_GATES P2).
El hilo escritor junta hasta ``batch_size`` eventos por transacción (un ``fsync`` por
lote con ``synchronous=FULL``), los pasa al journal y recién entonces avisa a cada
evento con su ``Receipt``. Un callback que lanza no detiene al escritor: se cuenta en
``callback_errors`` y los demás eventos del lote reciben su ACK igual.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass

from guardian_adapters.sqlite_store import Receipt, ReceiptStatus, SqliteEventStore
from guardian_contracts import GuardianEvent
from guardian_edge.projection import EdgeIdentity

__all__ = ["IngestPipeline", "OnPersisted"]

OnPersisted = Callable[[Receipt], None]


@dataclass(frozen=True, slots=True)
class _Item:
    event: GuardianEvent
    on_persisted: OnPersisted | None


_STOP = object()


class IngestPipeline:
    """Cola acotada con un hilo escritor único sobre ``SqliteEventStore``."""

    def __init__(
        self,
        store: SqliteEventStore,
        *,
        capacity: int,
        batch_size: int,
        edge: EdgeIdentity | None = None,
    ) -> None:
        for name, value in (("capacity", capacity), ("batch_size", batch_size)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} debe ser un entero >= 1")
        self._store = store
        self._edge = edge
        self._batch_size = batch_size
        self._queue: queue.Queue[_Item | object] = queue.Queue(maxsize=capacity)
        self._thread: threading.Thread | None = None
        self._closed = False
        self._counters = threading.Lock()
        self._rejected_full = 0
        self._rejected_stopped = 0
        self._callback_errors = 0
        self._abandoned = 0
        self._persisted = 0
        self._refused = 0
        self._rejected_foreign = 0
        self._error: BaseException | None = None

    @property
    def rejected_full(self) -> int:
        """Ofertas rechazadas por cola llena (la fuente conserva esos eventos)."""
        with self._counters:
            return self._rejected_full

    @property
    def rejected_stopped(self) -> int:
        """Ofertas rechazadas porque el escritor no arrancó, se detuvo o murió."""
        with self._counters:
            return self._rejected_stopped

    @property
    def callback_errors(self) -> int:
        """Callbacks ``on_persisted`` que lanzaron (el evento sí quedó persistido)."""
        with self._counters:
            return self._callback_errors

    @property
    def abandoned(self) -> int:
        """Eventos aceptados que quedaron en cola sin ACK porque el escritor falló (la
        fuente los conserva y los vuelve a ofrecer, PROTOCOLO §3)."""
        with self._counters:
            return self._abandoned

    @property
    def persisted(self) -> int:
        """Eventos con commit y ACK entregado."""
        with self._counters:
            return self._persisted

    @property
    def refused(self) -> int:
        """Eventos que el store respondió ``REFUSED`` (sin espacio): no tienen ACK y la fuente
        los conserva y los vuelve a ofrecer (ADR-0012)."""
        with self._counters:
            return self._refused

    @property
    def rejected_foreign(self) -> int:
        """Ofertas rechazadas porque declaran el ``device_id`` del propio edge o son de otro
        vehículo (ADV-0011-51, -59): la ingesta no las persiste nunca, así que la fuente
        no debe reintentarlas."""
        with self._counters:
            return self._rejected_foreign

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
        # Desde aquí ``offer`` rechaza; lo que se encole en la carrera lo retira ``offer``
        # o lo persiste el drenaje de abajo (ADV-0003-05).
        self._closed = True
        # Si el escritor murió con la cola llena, ``put`` bloquearía para siempre.
        while self._thread.is_alive():
            try:
                self._queue.put(_STOP, timeout=0.05)
                break
            except queue.Full:
                continue
        self._thread.join()
        self._thread = None
        self._drain()

    def _drain(self) -> None:
        # Lo aceptado que el escritor no alcanzó a tomar se persiste aquí, con su ACK.
        leftover: list[_Item] = []
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, _Item):
                leftover.append(item)
        if leftover and (self._error is not None or not self._persist(leftover)):
            with self._counters:
                self._abandoned += len(leftover)

    def offer(self, event: GuardianEvent, on_persisted: OnPersisted | None = None) -> bool:
        """Encola ``event``; ``False`` si la cola está llena, el escritor se detuvo o el
        evento no es de una fuente del vehículo del edge (``rejected_foreign``)."""
        if self._edge is not None and (
            event.device_id == self._edge.device_id
            or (event.tenant_id, event.vehicle_id) != self._edge.vehicle
        ):
            with self._counters:
                self._rejected_foreign += 1
            return False
        thread = self._thread
        if self._closed or thread is None or not thread.is_alive() or self._error is not None:
            return self._reject_stopped()
        item = _Item(event, on_persisted)
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            with self._counters:
                self._rejected_full += 1
            return False
        if self._stopping() and self._withdraw(item):
            return self._reject_stopped()
        return True

    def _stopping(self) -> bool:
        # Se vuelve a leer después de encolar: ``stop`` puede haber empezado entretanto.
        return self._closed

    def _reject_stopped(self) -> bool:
        with self._counters:
            self._rejected_stopped += 1
        return False

    def _withdraw(self, item: _Item) -> bool:
        # ``stop`` empezó mientras se encolaba: si nadie tomó el ítem, se retira y se
        # rechaza; si ya lo tomó el escritor o el drenaje, se persiste con su ACK.
        with self._queue.mutex:
            try:
                self._queue.queue.remove(item)
            except ValueError:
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
            if not self._persist(batch):
                return

    def _persist(self, batch: list[_Item]) -> bool:
        try:
            receipts = self._store.receive_many([i.event for i in batch])
            self._store.process_inbox()
        except BaseException as exc:  # noqa: BLE001 - el error se expone en ``error``
            self._error = exc
            return False
        with self._counters:
            # Un ``REFUSED`` no es un ACK: no cuenta como persistido (ADV-0005-08).
            refused = sum(r.status is ReceiptStatus.REFUSED for r in receipts)
            self._refused += refused
            self._persisted += len(receipts) - refused
        for item, receipt in zip(batch, receipts, strict=True):
            if item.on_persisted is not None:
                self._notify(item.on_persisted, receipt)
        return True

    def _notify(self, callback: OnPersisted, receipt: Receipt) -> None:
        # El ACK es de la fuente: si su callback falla, el escritor sigue con los demás.
        try:
            callback(receipt)
        except Exception:  # noqa: BLE001 - se cuenta en ``callback_errors``
            with self._counters:
                self._callback_errors += 1
