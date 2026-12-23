"""Clientes de la nube en el edge (SPRINT-04-PLAN §4.3 y §7.3, PROTOCOLO_EVENTOS §3).

Cada :meth:`SyncClient.run_once` hace como mucho un envío: lee los pendientes del outbox, los
sube por el transporte y marca cada evento según su ACK. No guarda estado fuera del store
salvo la espera del próximo intento: tras un reinicio reenvía lo ``pending`` y la nube
responde ``duplicate`` (INV-05). Ninguna decisión de seguridad depende de esto (regla 5).

:class:`ConfigClient` consulta qué versión del contrato acepta la nube y suelta los eventos que
la esperaban (``held_version``). Es lo único que usa de esa respuesta, que todavía no va
firmada: no cambia reglas, umbrales ni ventanas (T23).
"""

from __future__ import annotations

import logging
import random  # solo el jitter del backoff (§4.3)
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from guardian_adapters.cloud import (
    ACK_CODES,
    Ack,
    BatchResponse,
    ConfigResponse,
    RouteDenied,
    TransportError,
)
from guardian_adapters.sqlite_store import (
    OUTBOX_BATCH_BYTES,
    OUTBOX_BATCH_LIMIT,
    JournalRowsHeld,
    OutboxItem,
    StoreError,
)

__all__ = [
    "CONFIG_INTERVAL_S",
    "ConfigClient",
    "ConfigResult",
    "SyncClient",
    "SyncPolicy",
    "SyncResult",
    "Transport",
]

_log = logging.getLogger(__name__)

MAX_BACKOFF_S = 900.0
CONFIG_INTERVAL_S = 900
_UNAUTHORIZED = frozenset({401, 403})


class Transport(Protocol):
    def send_batch(self, events: Sequence[bytes]) -> BatchResponse: ...


class ConfigTransport(Protocol):
    def fetch_config(self) -> ConfigResponse: ...


class VersionHolds(Protocol):
    def release_version(self, max_schema_version: str) -> None: ...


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


@dataclass(frozen=True, slots=True)
class ConfigResult:
    """``fetched``: en esta llamada llegó una configuración y se aplicó."""

    next_attempt_at: datetime
    max_schema_version: str | None
    sync_unauthorized: bool = False
    route_denied: bool = False
    fetched: bool = False


class _Waits:
    """La espera entre intentos, igual para los dos clientes (§4.3)."""

    def __init__(self, policy: SyncPolicy, rng: random.Random) -> None:
        self._policy = policy
        self._rng = rng
        self._failures = 0
        self._next: datetime | None = None
        self._unauthorized = False
        self._route_denied = False

    def _pending_wait(self, now: datetime, longest_s: float) -> datetime | None:
        """Hasta cuándo esperar, si todavía no toca intentar. Nunca más que ``longest_s``: si
        el reloj se corrige hacia atrás, la espera calculada con la hora vieja no vale
        (ADV-0013-05)."""
        if self._next is None or now >= self._next:
            return None
        return self._next if self._next - now <= timedelta(seconds=longest_s) else None

    def _denied_wait(self) -> float:
        """La lista negativa frenó la ruta antes de conectar (R27): no se arregla reintentando;
        se avisa en la salud (ADV-0013-57)."""
        self._failures += 1
        self._route_denied = True
        return self._policy.max_backoff_s

    def _status_wait(self, status: int, retry_after_s: int | None) -> float:
        """La espera tras una respuesta que no es 200 (§4.3)."""
        if status in _UNAUTHORIZED:
            # Nunca en bucle cerrado: el reloj desfasado o la llave revocada no se arreglan
            # reintentando (ADR-0018).
            self._failures += 1
            self._unauthorized = True
            return self._policy.max_backoff_s
        if status == 429 and retry_after_s is not None:
            self._failures += 1
            return min(float(retry_after_s), self._policy.max_backoff_s)
        return self._backoff()

    def _backoff(self) -> float:
        self._failures += 1
        bound = min(
            self._policy.max_backoff_s,
            self._policy.base_backoff_s * 2 ** min(self._failures - 1, 64),
        )
        return self._rng.uniform(0, bound)

    def _succeeded(self) -> None:
        self._failures = 0
        self._unauthorized = False
        self._route_denied = False


class SyncClient(_Waits):
    def __init__(
        self, store: Outbox, transport: Transport, policy: SyncPolicy, rng: random.Random
    ) -> None:
        super().__init__(policy, rng)
        self._store = store
        self._transport = transport

    def run_once(self, now: datetime) -> SyncResult:
        waiting = self._pending_wait(now, self._policy.max_backoff_s)
        if waiting is not None:
            return SyncResult((), (), waiting, self._unauthorized, False, self._route_denied)
        try:
            items = self._store.outbox_batch(self._policy.batch_limit, self._policy.max_batch_bytes)
        except JournalRowsHeld:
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
            return self._done(now, sent, (), self._denied_wait(), protocol_error=False)
        if response.status != 200:
            wait = self._status_wait(response.status, response.retry_after_s)
            return self._done(now, sent, (), wait, protocol_error=False)
        acks = tuple(response.acks)
        complete = self._apply(sent, acks)
        return self._done(now, sent, acks, None if complete else self._backoff(), not complete)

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

    def _done(
        self,
        now: datetime,
        sent: tuple[UUID, ...],
        acks: tuple[Ack, ...],
        wait_s: float | None,
        protocol_error: bool,
    ) -> SyncResult:
        if wait_s is None:
            self._succeeded()
            self._next = now
        else:
            self._next = now + timedelta(seconds=wait_s)
        return SyncResult(
            sent, acks, self._next, self._unauthorized, protocol_error, self._route_denied
        )


class ConfigClient(_Waits):
    """Negocia la versión del contrato con la nube (SPRINT-04-PLAN §7.3).

    Cada :meth:`run_once` consulta como mucho una vez. Con un 200 suelta los eventos que
    esperaban esa versión y vuelve en ``CONFIG_INTERVAL_S``; con cualquier falla espera como
    :class:`SyncClient` y conserva la última versión conocida.
    """

    def __init__(
        self,
        store: VersionHolds,
        transport: ConfigTransport,
        policy: SyncPolicy,
        rng: random.Random,
    ) -> None:
        super().__init__(policy, rng)
        self._store = store
        self._transport = transport
        self._version: str | None = None

    def run_once(self, now: datetime) -> ConfigResult:
        waiting = self._pending_wait(now, CONFIG_INTERVAL_S)
        if waiting is not None:
            return self._result(waiting, fetched=False)
        wait = self._fetch()
        fetched = wait is None
        self._next = now + timedelta(seconds=CONFIG_INTERVAL_S if wait is None else wait)
        return self._result(self._next, fetched=fetched)

    def _fetch(self) -> float | None:
        """Una consulta. ``None`` si se aplicó; si no, los segundos de espera."""
        try:
            response = self._transport.fetch_config()
        except TransportError:
            return self._backoff()
        except RouteDenied:
            return self._denied_wait()
        version = response.max_schema_version
        if response.status != 200 or version is None:
            return self._status_wait(response.status, response.retry_after_s)
        try:
            self._store.release_version(version)
        except Exception as exc:  # noqa: BLE001 - ninguna falla del store llega a quien llama
            # No espera el intervalo entero: los eventos siguen retenidos hasta el próximo
            # intento.
            _log.warning("no se pudo aplicar la configuración de la nube: %s", type(exc).__name__)
            return self._backoff()
        self._version = version
        self._succeeded()
        return None

    def _result(self, next_attempt_at: datetime, *, fetched: bool) -> ConfigResult:
        return ConfigResult(
            next_attempt_at, self._version, self._unauthorized, self._route_denied, fetched
        )
