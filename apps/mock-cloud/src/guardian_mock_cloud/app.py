"""La app FastAPI de la nube mock (SPRINT-04-PLAN §4.5 y §7).

Tres rutas, y ninguna es una orden al vehículo (INV-01):

- ``POST /v1/devices/{device_id}/events:batch``: el lote de eventos;
- ``GET /v1/devices/{device_id}/config``: la configuración que anuncia la nube (§7.1);
- ``GET /v1/vehicles/{vehicle_id}/guardian/status``: el estado del vehículo y el monitor de
  latidos (§7.2). Leerlo no escribe nada: la falta de latidos solo cambia ``connectivity``,
  nunca abre un incidente (INV-02).

Las tres siguen los pasos 1 a 4; los demás son del lote:

1. tamaño del cuerpo (≤ 8 MiB, si no 413), sin interpretarlo;
2. credencial (ADR-0018): 401 idéntico para cualquier falla;
3. ``device_id`` o ``vehicle_id`` de la ruta = el de la credencial, si no 403;
4. límite de tasa por dispositivo autenticado, común a las tres rutas: 429 con ``Retry-After``;
5. hook de fallas (solo en pruebas, nunca por HTTP);
6. sobre del lote (400) y autorización del contenido (403 idéntico para el lote entero);
7. un ACK por evento, en el mismo orden.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from guardian_mock_cloud import _ingest
from guardian_mock_cloud._auth import DeviceRecord, authenticate
from guardian_mock_cloud._env import simulation_enabled
from guardian_mock_cloud._store import CloudStore, VehicleView

# ``FastAPI`` se reexporta: es el único módulo que importa fastapi (INV-01).
__all__ = ["MAX_BODY_BYTES", "FastAPI", "create_app"]

MAX_BODY_BYTES = 8 * 1024 * 1024
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
FaultHook = Callable[[str], int | None]
# Lo que se informa del último latido (§7.2), además de su ``occurred_at``.
_REPORTED = (
    "security_state",
    "connectivity_state",
    "power_state",
    "health_state",
    "config_version",
    "outbox_backlog",
)


class Clock(Protocol):
    def now(self) -> datetime: ...


def _error(status: int, code: str, headers: dict[str, str] | None = None) -> Response:
    return _json({"error": code}, status, headers)


def _json(body: Any, status: int = 200, headers: Mapping[str, str] | None = None) -> Response:
    """Toda respuesta es de un dispositivo: ni se guarda en cachés ni se adivina su tipo."""
    return JSONResponse(body, status_code=status, headers={**_HEADERS, **(headers or {})})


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
    config_version: int = 1,
    heartbeat_timeout_s: float = 90,
    rate_capacity: float = 60,
    rate_refill_per_s: float = 1.0,
    fault_hook: FaultHook | None = None,
) -> FastAPI:
    records = {r.device_id: r for r in registry}
    max_minor = _minor(max_schema_version)
    if config_version < 0 or not heartbeat_timeout_s > 0:
        raise ValueError("config_version >= 0 y heartbeat_timeout_s > 0")
    timeout = timedelta(seconds=heartbeat_timeout_s)
    simulation = simulation_enabled()
    buckets = _Buckets(rate_capacity, rate_refill_per_s)
    # Sin redirecciones por una barra de más: su `Location` copiaría el `Host` de quien llama.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    async def admit(
        request: Request, owns: Callable[[DeviceRecord], bool]
    ) -> Response | tuple[DeviceRecord, bytes, datetime]:
        """Los pasos 1 a 4: la respuesta de error o quién llama, con qué cuerpo y a qué hora."""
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
        if not owns(record):
            return _error(403, "forbidden")
        wait = buckets.take(record.device_id, now)
        if wait is not None:
            return _error(429, "rate_limited", {"Retry-After": str(wait)})
        return record, body, now

    async def events_batch(device_id: str, request: Request) -> Response:
        admitted = await admit(request, lambda r: r.device_id == device_id)
        if isinstance(admitted, Response):
            return admitted
        record, body, now = admitted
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
            acks = _ingest.ingest(
                items, record, batch, now=now, max_minor=max_minor, simulation=simulation
            )
        return _json({"acks": [a.to_json() for a in acks]})

    async def config(device_id: str, request: Request) -> Response:
        admitted = await admit(request, lambda r: r.device_id == device_id)
        if isinstance(admitted, Response):
            return admitted
        return _json({"config_version": config_version, "max_schema_version": max_schema_version})

    async def status(vehicle_id: str, request: Request) -> Response:
        admitted = await admit(request, lambda r: r.vehicle_id == vehicle_id)
        if isinstance(admitted, Response):
            return admitted
        record, _, now = admitted
        view = store.vehicle_view(record.tenant_id, record.vehicle_id, record.device_id)
        return _json(_status_body(record.vehicle_id, view, now, timeout))

    # Registro explícito en lugar del decorador: misma ruta y método, y la función queda usada.
    app.add_api_route("/v1/devices/{device_id}/events:batch", events_batch, methods=["POST"])
    app.add_api_route("/v1/devices/{device_id}/config", config, methods=["GET"])
    app.add_api_route("/v1/vehicles/{vehicle_id}/guardian/status", status, methods=["GET"])
    return app


def _status_body(
    vehicle_id: str, view: VehicleView, now: datetime, timeout: timedelta
) -> dict[str, Any]:
    reported = None
    if view.reported is not None:
        payload = view.reported.payload
        reported = {
            "occurred_at": view.reported.occurred_at,
            **{name: payload[name] for name in _REPORTED},
        }
    return {
        "vehicle_id": vehicle_id,
        "as_of": _ts(now),
        "connectivity": _connectivity(view.last_heartbeat_at, now, timeout),
        "reported": reported,
        "incidents": [
            {
                "incident_id": incident_id,
                "kind": incident.kind,
                "severity": incident.severity,
                "security_state": incident.security_state,
            }
            for incident_id, incident in view.incidents
        ],
    }


def _connectivity(last: datetime | None, now: datetime, timeout: timedelta) -> dict[str, Any]:
    """El monitor de latidos: solo dice si el vehículo se oye, con la hora de la nube. Nunca
    es evidencia de nada (INV-02)."""
    if last is None:
        return {"state": "UNKNOWN", "last_heartbeat_at": None, "heartbeat_age_s": None}
    age = max(timedelta(0), now - last)
    return {
        "state": "ONLINE" if age <= timeout else "OFFLINE",
        "last_heartbeat_at": _ts(last),
        "heartbeat_age_s": age // timedelta(seconds=1),
    }


def _ts(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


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
