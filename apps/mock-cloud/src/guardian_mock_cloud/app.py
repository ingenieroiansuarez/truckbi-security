"""La app FastAPI de la nube mock (SPRINT-04-PLAN §4.5).

``POST /v1/devices/{device_id}/events:batch``, en este orden:

1. tamaño del cuerpo (≤ 8 MiB, si no 413), sin interpretarlo;
2. credencial (ADR-0018): 401 idéntico para cualquier falla;
3. ``device_id`` de la ruta = el de la credencial, si no 403;
4. límite de tasa por dispositivo autenticado: 429 con ``Retry-After``;
5. hook de fallas (solo en pruebas, nunca por HTTP);
6. sobre del lote (400) y autorización del contenido (403 idéntico para el lote entero);
7. un ACK por evento, en el mismo orden.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, MutableMapping
from datetime import datetime
from typing import Any, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from guardian_mock_cloud import _ingest
from guardian_mock_cloud._auth import DeviceRecord, authenticate
from guardian_mock_cloud._env import simulation_enabled
from guardian_mock_cloud._store import CloudStore

__all__ = ["MAX_BODY_BYTES", "create_app"]

MAX_BODY_BYTES = 8 * 1024 * 1024
FaultHook = Callable[[str], int | None]


class Clock(Protocol):
    def now(self) -> datetime: ...


def _error(status: int, code: str, headers: dict[str, str] | None = None) -> Response:
    return JSONResponse({"error": code}, status_code=status, headers=headers)


class _Buckets:
    """Token bucket por dispositivo, con el reloj de la app."""

    def __init__(self, capacity: float, refill_per_s: float) -> None:
        if capacity < 1 or refill_per_s <= 0:
            raise ValueError("rate_capacity >= 1 y rate_refill_per_s > 0")
        self._capacity = float(capacity)
        self._refill = float(refill_per_s)
        self._state: dict[str, tuple[float, datetime]] = {}

    def take(self, device_id: str, now: datetime) -> int | None:
        """``None`` si hay cupo; si no, los segundos enteros que conviene esperar (≥ 1)."""
        tokens, last = self._state.get(device_id, (self._capacity, now))
        elapsed = max(0.0, (now - last).total_seconds())
        tokens = min(self._capacity, tokens + elapsed * self._refill)
        if tokens >= 1:
            self._state[device_id] = (tokens - 1, now)
            return None
        self._state[device_id] = (tokens, now)
        return max(1, math.ceil((1 - tokens) / self._refill))


def create_app(  # noqa: PLR0913 - la configuración completa del doble
    *,
    registry: Iterable[DeviceRecord],
    store: CloudStore,
    clock: Clock,
    max_schema_version: str = "1.2",
    rate_capacity: float = 60,
    rate_refill_per_s: float = 1.0,
    fault_hook: FaultHook | None = None,
) -> FastAPI:
    records = {r.device_id: r for r in registry}
    max_minor = _minor(max_schema_version)
    simulation = simulation_enabled()
    buckets = _Buckets(rate_capacity, rate_refill_per_s)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    async def events_batch(device_id: str, request: Request) -> Response:  # noqa: PLR0911 - un return por paso del orden documentado
        body = await _read_body(request)
        if body is None:
            return _error(413, "too_large")
        now = clock.now()
        record = authenticate(
            registry=records,
            store=store,
            headers=request.headers,
            method=request.method,
            path=_raw_path(request.scope),
            body=body,
            now=now,
        )
        if record is None:
            return _error(401, "unauthorized")
        if device_id != record.device_id:
            return _error(403, "forbidden")
        wait = buckets.take(record.device_id, now)
        if wait is not None:
            return _error(429, "rate_limited", {"Retry-After": str(wait)})
        forced = fault_hook(record.device_id) if fault_hook is not None else None
        if forced is not None:
            return _error(forced, "fault", {"Retry-After": "1"} if forced == 429 else None)
        try:
            items = _ingest.split_envelope(body)
            _ingest.authorize(items, record)
        except _ingest.BadEnvelopeError:
            return _error(400, "bad_request")
        except _ingest.ForbiddenError:
            return _error(403, "forbidden")
        with store.batch(record.tenant_id) as batch:
            acks = _ingest.ingest(items, record, batch, max_minor=max_minor, simulation=simulation)
        return JSONResponse({"acks": [a.to_json() for a in acks]})

    # Registro explícito en lugar del decorador: misma ruta y método, y la función queda usada.
    app.add_api_route("/v1/devices/{device_id}/events:batch", events_batch, methods=["POST"])
    return app


def _minor(version: str) -> int:
    match = _ingest.VERSION.fullmatch(version)
    if match is None:
        raise ValueError("max_schema_version debe ser 1.N")
    return int(match.group(1))


def _raw_path(scope: MutableMapping[str, Any]) -> str:
    raw = scope.get("raw_path")
    if isinstance(raw, bytes):
        return raw.decode("latin-1").partition("?")[0]
    return str(scope["path"])


async def _read_body(request: Request) -> bytes | None:
    """El cuerpo completo, o ``None`` si pasa de 8 MiB (sin leer más de la cuenta)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            return None
        chunks.append(chunk)
    return b"".join(chunks)
