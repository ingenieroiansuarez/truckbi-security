"""La nube en un recorrido del runner (SPRINT-04-PLAN §7.5).

:class:`CloudLink` corre el :class:`~guardian_edge.sync.SyncClient` real en el reloj virtual del
escenario e inyecta entre él y la nube las fallas de ``cloud.faults``. Solo mira el outbox: no
toca el journal, la proyección ni el reducer, así que el estado del camión es el mismo con
nube, sin nube y con cualquier falla (INV-06).
"""

from __future__ import annotations

import random  # solo el jitter del cliente, con la semilla del escenario
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from guardian_adapters.cloud import BatchResponse, TransportError
from guardian_adapters.sqlite_store import OutboxState, SqliteEventStore
from guardian_edge.sync import SyncClient, SyncPolicy, Transport

__all__ = ["DRAIN_LIMIT", "CloudLink", "CloudReport", "FaultWindow"]

# Tras el último evento o la última falla, cuánto se espera a que el outbox se vacíe.
DRAIN_LIMIT = timedelta(hours=24)
# Un ``Retry-After: 0`` deja reintentar "enseguida", pero en el reloj virtual la hora no
# avanzaría y la ventana de la falla no terminaría nunca (S4B-15).
_MIN_RETRY = timedelta(seconds=1)


@dataclass(frozen=True, slots=True)
class CloudReport:
    """La sincronización de un recorrido.

    ``lost`` son las filas del journal que no quedaron ``synced``; ``duplicated``, los eventos
    que la nube respondió ``accepted`` más de una vez, aunque esa respuesta se haya perdido.
    """

    attempts: int
    failed_attempts: int
    synced: int
    lost: int
    duplicated: int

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

    def __init__(self, inner: Transport, windows: Sequence[FaultWindow], at: datetime) -> None:
        self._inner = inner
        self._windows = tuple(windows)
        self.at = at
        self.accepted: Counter[UUID] = Counter()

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
        self.accepted.update(a.event_id for a in response.acks if a.status == "accepted")
        if kind == "ack_lost":
            raise TransportError("ack_lost")
        return response


class CloudLink:
    def __init__(
        self,
        transport: Transport,
        windows: Sequence[FaultWindow],
        *,
        seed: int,
        start: datetime,
        store: SqliteEventStore,
    ) -> None:
        self._faulty = _FaultyTransport(transport, windows, start)
        self._rng = random.Random(seed)  # noqa: S311 - jitter determinista, no criptografía
        self._now = start
        self._attempts = 0
        self._failed = 0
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
        )

    def _attempt(self, at: datetime) -> None:
        self._now = self._faulty.at = at
        result = self._client.run_once(at)
        ok = bool(result.acks) and not result.protocol_error
        if result.sent:
            self._attempts += 1
            self._failed += not ok
        self._next = result.next_attempt_at
        if not ok and self._next <= at:
            self._next = at + _MIN_RETRY
