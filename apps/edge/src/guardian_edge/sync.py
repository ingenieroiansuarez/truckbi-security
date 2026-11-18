"""Cliente de sincronización del edge (SPRINT-04-PLAN §4.3, PROTOCOLO_EVENTOS §3).

Cada :meth:`SyncClient.run_once` hace como mucho un envío: lee los pendientes del outbox, los
sube por el transporte y marca cada evento según su ACK. No guarda estado fuera del store
salvo la espera del próximo intento: tras un reinicio reenvía lo ``pending`` y la nube
responde ``duplicate`` (INV-05). Ninguna decisión de seguridad depende de esto (regla 5).
"""

from __future__ import annotations

import random  # solo el jitter del backoff (§4.3)
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from guardian_adapters.cloud import ACK_CODES, Ack, BatchResponse, RouteDenied, TransportError
from guardian_adapters.sqlite_store import (
    OUTBOX_BATCH_BYTES,
    OUTBOX_BATCH_LIMIT,
    JournalCorrupted,
    OutboxItem,
    StoreError,
)

__all__ = ["SyncClient", "SyncPolicy", "SyncResult"]

MAX_BACKOFF_S = 900.0
_UNAUTHORIZED = frozenset({401, 403})


class Transport(Protocol):
    def send_batch(self, events: Sequence[bytes]) -> BatchResponse: ...


class Outbox(Protocol):
    def outbox_batch(self, limit: int = ..., max_bytes: int = ...) -> list[OutboxItem]: ...
    def mark_synced(self, event_ids: Sequence[UUID]) -> None: ...
    def hold(self, event_id: UUID, reason: str, code: str) -> None: ...


@dataclass(frozen=True, slots=True)
class SyncPolicy:
    """Límites duros del cliente: fuera de ellos es ``ValueError``, nunca un recorte."""

    base_backoff_s: float = 1.0
    max_backoff_s: float = MAX_BACKOFF_S
    batch_limit: int = OUTBOX_BATCH_LIMIT
    max_batch_bytes: int = OUTBOX_BATCH_BYTES

    def __post_init__(self) -> None:
        if not 1 <= self.batch_limit <= OUTBOX_BATCH_LIMIT:
            raise ValueError("batch_limit va de 1 a 500")
        if not 1 <= self.max_batch_bytes <= OUTBOX_BATCH_BYTES:
            raise ValueError("max_batch_bytes va de 1 a 1 MiB")
        if not 0 < self.base_backoff_s <= self.max_backoff_s <= MAX_BACKOFF_S:
            raise ValueError("hace falta 0 < base_backoff_s <= max_backoff_s <= 900")


@dataclass(frozen=True, slots=True)
class SyncResult:
    sent: tuple[UUID, ...]
    acks: tuple[Ack, ...]
    next_attempt_at: datetime
    sync_unauthorized: bool = False
    protocol_error: bool = False
    route_denied: bool = False


class SyncClient:
    def __init__(
        self, store: Outbox, transport: Transport, policy: SyncPolicy, rng: random.Random
    ) -> None:
        self._store = store
        self._transport = transport
        self._policy = policy
        self._rng = rng
        self._failures = 0
        self._next: datetime | None = None
        self._unauthorized = False
        self._route_denied = False

    def run_once(self, now: datetime) -> SyncResult:
        if self._next is not None and self._waiting(now, self._next):
            return SyncResult((), (), self._next, self._unauthorized, False, self._route_denied)
        try:
            items = self._store.outbox_batch(self._policy.batch_limit, self._policy.max_batch_bytes)
        except JournalCorrupted:
            # Las filas dañadas ya quedaron retenidas para revisión humana (ADV-0013-03): no es
            # una falla de la nube, así que no cuenta para el backoff (V2-0013-01).
            wait = self._rng.uniform(0, self._policy.base_backoff_s)
            return self._done(now, (), (), wait, protocol_error=False)
        except StoreError:
            # Otra falla del store tampoco llega a quien llama: backoff (V-0013-01).
            return self._done(now, (), (), self._backoff(), protocol_error=False)
        if not items:
            return self._done(now, (), (), None, protocol_error=False)
        return self._transmit(now, items)

    def _transmit(self, now: datetime, items: Sequence[OutboxItem]) -> SyncResult:
        sent = tuple(event_id for _, event_id, _ in items)
        try:
            response = self._transport.send_batch([data for _, _, data in items])
        except TransportError:
            return self._done(now, sent, (), self._backoff(), protocol_error=False)
        except RouteDenied:
            # La lista negativa frenó la ruta antes de conectar (R27): no se arregla
            # reintentando; queda pending y se avisa en la salud (ADV-0013-57).
            self._failures += 1
            self._route_denied = True
            return self._done(now, sent, (), self._policy.max_backoff_s, protocol_error=False)
        if response.status != 200:
            return self._done(now, sent, (), self._wait_after(response), protocol_error=False)
        acks = tuple(response.acks)
        complete = self._apply(sent, acks)
        return self._done(now, sent, acks, None if complete else self._backoff(), not complete)

    def _waiting(self, now: datetime, next_at: datetime) -> bool:
        """Si todavía no toca intentar. Nunca más que ``max_backoff_s``: si el reloj se
        corrige hacia atrás, la espera calculada con la hora vieja no vale (ADV-0013-05)."""
        return now < next_at and next_at - now <= timedelta(seconds=self._policy.max_backoff_s)

    def _wait_after(self, response: BatchResponse) -> float:
        """La espera tras una respuesta que no es 200 (§4.3)."""
        if response.status in _UNAUTHORIZED:
            # Nunca en bucle cerrado: el reloj desfasado o la llave revocada no se arreglan
            # reintentando (ADR-0018).
            self._failures += 1
            self._unauthorized = True
            return self._policy.max_backoff_s
        if response.status == 429 and response.retry_after_s is not None:
            self._failures += 1
            return min(float(response.retry_after_s), self._policy.max_backoff_s)
        return self._backoff()

    def _apply(self, sent: Sequence[UUID], acks: Sequence[Ack]) -> bool:
        """Marca cada evento del lote según su ACK. Devuelve si la respuesta fue completa."""
        expected = set(sent)
        seen = [a.event_id for a in acks]
        repeated = {e for e in seen if seen.count(e) > 1}
        synced: list[UUID] = []
        handled: set[UUID] = set()
        for a in acks:
            if a.event_id not in expected or a.event_id in repeated:
                continue
            if a.status in {"accepted", "duplicate"}:
                synced.append(a.event_id)
            elif a.status == "rejected" and a.code in ACK_CODES:
                self._store.hold(a.event_id, a.reason or a.code, a.code)
            else:
                continue
            handled.add(a.event_id)
        if synced:
            self._store.mark_synced(synced)
        return handled == expected and len(seen) == len(expected)

    def _backoff(self) -> float:
        self._failures += 1
        bound = min(
            self._policy.max_backoff_s,
            self._policy.base_backoff_s * 2 ** min(self._failures - 1, 64),
        )
        return self._rng.uniform(0, bound)

    def _done(
        self,
        now: datetime,
        sent: tuple[UUID, ...],
        acks: tuple[Ack, ...],
        wait_s: float | None,
        protocol_error: bool,
    ) -> SyncResult:
        if wait_s is None:
            self._failures = 0
            self._unauthorized = False
            self._route_denied = False
            self._next = now
        else:
            self._next = now + timedelta(seconds=wait_s)
        return SyncResult(
            sent, acks, self._next, self._unauthorized, protocol_error, self._route_denied
        )
