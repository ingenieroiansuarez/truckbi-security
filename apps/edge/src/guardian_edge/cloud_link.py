"""La nube en un recorrido del runner (SPRINT-04-PLAN §7.5).

:class:`CloudLink` corre el :class:`~guardian_edge.sync.SyncClient` real en el reloj virtual del
escenario e inyecta entre él y la nube las fallas de ``cloud.faults``. Solo mira el outbox: no
toca el journal, la proyección ni el reducer, así que el estado del camión es el mismo con
nube, sin nube y con cualquier falla (INV-06).
"""

from __future__ import annotations

import random  # solo el jitter del cliente, con la semilla del escenario
import threading
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from guardian_adapters.cloud import BatchResponse, TransportError
from guardian_adapters.sqlite_store import OutboxState, SqliteEventStore
from guardian_edge.sync import SyncClient, SyncPolicy, Transport

__all__ = ["DRAIN_LIMIT", "REAL_WAIT_LIMIT_S", "CloudLink", "CloudReport", "FaultWindow"]

# Tras el último evento o la última falla, cuánto se espera a que el outbox se vacíe.
DRAIN_LIMIT = timedelta(hours=24)
# Un ``Retry-After: 0`` deja reintentar "enseguida", pero en el reloj virtual la hora no
# avanzaría y la ventana de la falla no terminaría nunca (S4B-15).
_MIN_RETRY = timedelta(seconds=1)
# Tras tantas fallas seguidas, la espera mínima sube: una ventana de 30 días con
# ``Retry-After: 0`` no puede costar un intento por segundo virtual (ADV-0016-10).
_PATIENCE = 100
_SLOW_RETRY = timedelta(seconds=60)
# Un 429 que manda la nube de verdad se mide con su reloj, no con el virtual: se espera también
# en tiempo real (ADV-0016-57), hasta este total por recorrido.
REAL_WAIT_LIMIT_S = 120.0


def _real_sleep(seconds: float) -> None:
    # ``time`` no está en la lista positiva de módulos de INV-01 y no hace falta ampliarla.
    threading.Event().wait(seconds)


@dataclass(frozen=True, slots=True)
class CloudReport:
    """La sincronización de un recorrido.

    ``lost`` son las filas del journal que no quedaron ``synced``; ``duplicated``, los eventos
    que la nube respondió ``accepted`` más de una vez, aunque esa respuesta se haya perdido y
    aunque la otra fuera en un recorrido anterior contra la misma nube (ADV-0016-03).
    ``new`` son los que aceptó en este recorrido: 0 si ya los tenía todos.
    """

    attempts: int
    failed_attempts: int
    synced: int
    lost: int
    duplicated: int
    new: int = 0

    @property
    def clean(self) -> bool:
        return self.lost == 0 and self.duplicated == 0


@dataclass(frozen=True, slots=True)
class FaultWindow:
    """Una falla activa en ``[start, end)`` del reloj virtual."""

    kind: str
    start: datetime
    end: datetime
    retry_after_s: int | None


class _FaultyTransport:
    """El transporte real con las fallas de la hora virtual del intento (``at``)."""

    def __init__(
        self,
        inner: Transport,
        windows: Sequence[FaultWindow],
        at: datetime,
        accepted: Counter[UUID],
        sleep: Callable[[float], object],
    ) -> None:
        self._inner = inner
        self._windows = tuple(windows)
        self.at = at
        self.accepted = accepted
        self.new: set[UUID] = set()
        self._sleep = sleep
        self._real_wait = REAL_WAIT_LIMIT_S

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        fault = next((w for w in self._windows if w.start <= self.at < w.end), None)
        kind = None if fault is None else fault.kind
        if fault is not None and kind == "http_429":
            return BatchResponse(429, retry_after_s=fault.retry_after_s)
        if kind == "http_500":
            return BatchResponse(500)
        if kind == "offline":
            raise TransportError("offline")
        response = self._inner.send_batch(events)
        taken = [a.event_id for a in response.acks if a.status == "accepted"]
        self.accepted.update(taken)
        self.new.update(taken)
        if response.status == 429:
            wait = min(float(response.retry_after_s or 0), self._real_wait)
            self._real_wait -= wait
            self._sleep(wait)
        if kind == "ack_lost":
            raise TransportError("ack_lost")
        return response


class CloudLink:
    def __init__(  # noqa: PLR0913 - la configuración completa del enlace
        self,
        transport: Transport,
        windows: Sequence[FaultWindow],
        *,
        seed: int,
        start: datetime,
        store: SqliteEventStore,
        accepted: Counter[UUID] | None = None,
        sleep: Callable[[float], object] = _real_sleep,
    ) -> None:
        # ``accepted`` lo comparten los recorridos que hablan con la misma nube.
        counts = Counter[UUID]() if accepted is None else accepted
        self._faulty = _FaultyTransport(transport, windows, start, counts, sleep)
        self._rng = random.Random(seed)  # noqa: S311 - jitter determinista, no criptografía
        self._now = start
        self._attempts = 0
        self._failed = 0
        self._failed_in_a_row = 0
        self.attach(store)

    def attach(self, store: SqliteEventStore) -> None:
        """Arranque del edge: cliente nuevo sobre el store abierto, sin espera heredada."""
        self._store = store
        self._client = SyncClient(store, self._faulty, SyncPolicy(), self._rng)
        self._next = self._now

    def run_until(self, until: datetime) -> None:
        """Corre los intentos que tocan hasta ``until``, incluido. Un outbox vacío no intenta."""
        while self._store.outbox_state().pending > 0:
            at = max(self._now, self._next)
            if at > until:
                break
            self._attempt(at)
        self._now = max(self._now, until)

    def report(self, outbox: OutboxState) -> CloudReport:
        return CloudReport(
            attempts=self._attempts,
            failed_attempts=self._failed,
            synced=outbox.synced,
            lost=outbox.pending + outbox.held_invalid + outbox.held_version,
            duplicated=sum(n > 1 for n in self._faulty.accepted.values()),
            new=len(self._faulty.new),
        )

    def _attempt(self, at: datetime) -> None:
        self._now = self._faulty.at = at
        result = self._client.run_once(at)
        ok = bool(result.acks) and not result.protocol_error
        if result.sent:
            self._attempts += 1
            self._failed += not ok
        self._failed_in_a_row = 0 if ok else self._failed_in_a_row + 1
        self._next = result.next_attempt_at
        if not ok:
            slow = self._failed_in_a_row > _PATIENCE
            self._next = max(self._next, at + _SLOW_RETRY) if slow else self._next
            if self._next <= at:
                self._next = at + _MIN_RETRY
