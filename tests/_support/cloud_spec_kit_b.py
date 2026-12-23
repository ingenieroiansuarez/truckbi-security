"""Kit de los tests de especificación del PR B del Sprint 4 (la nube como sistema).

Lo escribe el especificador desde la documentación, sin mirar la implementación (METODOLOGIA
§3.1). El autor no lo modifica: si cree que algo está mal, lo reporta y decide ian. Extiende
`cloud_spec_kit.py` (el del PR A), que no cambia: peticiones firmadas a cualquier ruta, un reloj
que puede retroceder, los dos transportes de prueba del runner y un armador de escenarios con
fallas de nube.

Todo es sintético: identificadores `sim-*`, llaves Ed25519 generadas en cada corrida.
"""

from __future__ import annotations

import contextlib
import copy
import json
import random
import signal
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from _support import cloud_spec_kit as kit

EDGE = "sim-edge-01"
VEHICLE = "sim-vehicle-01"


def config_path(device_id: str = EDGE) -> str:
    return f"/v1/devices/{device_id}/config"


def status_path(vehicle_id: str = VEHICLE) -> str:
    return f"/v1/vehicles/{vehicle_id}/guardian/status"


class MovableClock:
    """Reloj de la nube que se puede mover en los dos sentidos (NTP corrige hacia atrás)."""

    def __init__(self, at: datetime = kit.T0) -> None:
        self.at = at

    def now(self) -> datetime:
        return self.at

    def advance(self, delta: timedelta) -> None:
        self.at += delta


def request(
    cloud: kit.Cloud,
    path: str,
    *,
    method: str = "GET",
    cred: str = "a",
    body: bytes = b"",
    at: datetime | None = None,
    nonce: str | None = None,
    sign_with: kit.Key | None = None,
    signed_method: str | None = None,
    signed_path: str | None = None,
    signed_body: bytes | None = None,
    header_overrides: Mapping[str, str | None] | None = None,
) -> kit.Reply:
    """Una petición firmada (ADR-0018) a cualquier ruta, como la haría el edge de `cred`."""
    c = cloud.creds[cred]
    headers = kit.signed_headers(
        sign_with or c.key,
        c.device_id,
        signed_method or method,
        signed_path or path,
        body if signed_body is None else signed_body,
        at=at if at is not None else cloud.clock.now(),
        nonce=nonce or cloud.nonce(),
    )
    for name, value in (header_overrides or {}).items():
        if value is None:
            headers.pop(name, None)
        else:
            headers[name] = value
    return kit.asgi_request(cloud.app, method, path, headers=headers, body=body)


def unauthorized_replies(cloud: kit.Cloud, path: str) -> dict[str, kit.Reply]:
    """La misma petición `GET path` con cada falla de credencial de ADR-0018."""
    now = cloud.clock.now()
    used = cloud.nonce()
    assert request(cloud, path, nonce=used).status == 200, "la petición sana tiene que valer"
    overrides: dict[str, dict[str, str | None]] = {
        "unknown_device": {kit.H_DEVICE: "sim-edge-99"},
        "garbage_signature": {kit.H_SIGNATURE: "!!!"},
        "short_nonce": {kit.H_NONCE: "corto"},
        "no_device": {kit.H_DEVICE: None},
        "no_timestamp": {kit.H_TIMESTAMP: None},
        "no_nonce": {kit.H_NONCE: None},
        "no_signature": {kit.H_SIGNATURE: None},
    }
    replies = {
        name: request(cloud, path, header_overrides=value) for name, value in overrides.items()
    }
    replies["other_key"] = request(cloud, path, sign_with=kit.Key.generate())
    replies["key_of_another_device"] = request(cloud, path, sign_with=cloud.creds["b"].key)
    replies["stale"] = request(cloud, path, at=now - timedelta(seconds=301))
    replies["future"] = request(cloud, path, at=now + timedelta(seconds=301))
    replies["reused_nonce"] = request(cloud, path, nonce=used)
    replies["other_method_signed"] = request(cloud, path, signed_method="POST")
    replies["other_body_signed"] = request(cloud, path, signed_body=b"{}")
    replies["other_path_signed"] = request(cloud, path, signed_path=kit.batch_path(EDGE))
    return replies


def statuses(reply: kit.Reply) -> list[str]:
    assert reply.status == 200, (reply.status, reply.body)
    return [a["status"] for a in reply.acks]


# ---------------------------------------------------------------------------
# Transportes del runner: `send_batch(events) -> BatchResponse`
# ---------------------------------------------------------------------------


class RecordingTransport:
    """Anota lo que de verdad llegó a la nube y cómo respondió, antes de cualquier falla que
    inyecte el runner entre el cliente y la nube. Es el oráculo de `CloudReport`."""

    def __init__(self) -> None:
        self.batches: list[list[str]] = []
        self.accepted: Counter[str] = Counter()
        self.duplicates: Counter[str] = Counter()

    @property
    def calls(self) -> int:
        return len(self.batches)

    @property
    def accepted_more_than_once(self) -> int:
        return sum(1 for n in self.accepted.values() if n > 1)

    def answer(self, events: Sequence[bytes]) -> Any:
        raise NotImplementedError

    def send_batch(self, events: Sequence[bytes]) -> Any:
        events = list(events)
        assert events, "nunca se manda un lote vacío"
        self.batches.append([json.loads(raw)["event_id"] for raw in events])
        response = self.answer(events)
        for ack in response.acks:
            if ack.status == "accepted":
                self.accepted[str(ack.event_id)] += 1
            elif ack.status == "duplicate":
                self.duplicates[str(ack.event_id)] += 1
        return response


class CloudLink(RecordingTransport):
    """Firma con el oráculo de ADR-0018 y habla con la nube mock real por ASGI."""

    def __init__(self, cloud: kit.Cloud) -> None:
        super().__init__()
        self.cloud = cloud

    def answer(self, events: Sequence[bytes]) -> Any:
        from guardian_adapters.cloud import Ack, BatchResponse

        reply = self.cloud.send(list(events))
        acks: tuple[Any, ...] = ()
        if reply.status == 200:
            acks = tuple(
                Ack(
                    event_id=UUID(a["event_id"]),
                    status=a["status"],
                    code=a.get("code"),
                    reason=a.get("reason"),
                )
                for a in reply.acks
            )
        retry = reply.headers.get("retry-after")
        return BatchResponse(
            status=reply.status, acks=acks, retry_after_s=None if retry is None else int(retry)
        )


class FakeCloud(RecordingTransport):
    """Nube de mentira: idempotente (`honest`) o que acepta siempre, con `script` al frente."""

    def __init__(self, *, honest: bool = True) -> None:
        super().__init__()
        self.honest = honest
        self.script: list[Callable[[Sequence[bytes]], Any]] = []
        self.always: Callable[[Sequence[bytes]], Any] | None = None

    def answer(self, events: Sequence[bytes]) -> Any:
        from guardian_adapters.cloud import Ack, BatchResponse

        if self.script:
            return self.script.pop(0)(events)
        if self.always is not None:
            return self.always(events)
        acks = []
        for raw in events:
            event_id = json.loads(raw)["event_id"]
            again = self.honest and self.accepted[event_id] > 0
            acks.append(Ack(event_id=UUID(event_id), status="duplicate" if again else "accepted"))
        return BatchResponse(status=200, acks=tuple(acks), retry_after_s=None)


def respond(status: int, retry_after_s: int | None = None) -> Callable[[Sequence[bytes]], Any]:
    def step(_events: Sequence[bytes]) -> Any:
        from guardian_adapters.cloud import BatchResponse

        return BatchResponse(status=status, acks=(), retry_after_s=retry_after_s)

    return step


def raise_transport_error(_events: Sequence[bytes]) -> Any:
    from guardian_adapters.cloud import TransportError

    raise TransportError("sin red")


def raise_route_denied(_events: Sequence[bytes]) -> Any:
    from guardian_adapters.cloud import RouteDenied

    raise RouteDenied("ruta denegada")


def bridge(app: Any, seen: list[str] | None = None) -> Any:
    """`httpx.Client` síncrono que entrega cada petición a la app ASGI, sin red."""
    import httpx

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.raw_path.decode("ascii")
        if seen is not None:
            seen.append(f"{req.method} {path}")
        reply = kit.asgi_request(app, req.method, path, headers=dict(req.headers), body=req.content)
        return httpx.Response(reply.status, headers=reply.headers, content=reply.body)

    return httpx.Client(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------------------
# Escenarios con fallas de nube
# ---------------------------------------------------------------------------

IGNITION = ("ignition.changed", {"ignition_on": True})
PANIC = ("panic.pressed", {"input_id": "panic-under-dash", "mode": "silent"})
DOOR = ("door.opened", {"door": "driver", "sensor_id": "door-driver"})
CLOUD_OK: dict[str, Any] = {"lost": 0, "duplicated": 0}


def fault(
    kind: str, start: float, end: float, retry_after_s: float | None = None
) -> dict[str, Any]:
    item: dict[str, Any] = {"kind": kind, "from_seconds": start, "to_seconds": end}
    if retry_after_s is not None:
        item["retry_after_s"] = retry_after_s
    return item


def scenario_dict(
    events: Sequence[tuple[float, tuple[str, dict[str, Any]]]],
    faults: Sequence[Mapping[str, Any]] | None = None,
    *,
    expect_cloud: Mapping[str, Any] | None = None,
    seed: int = 1,
    final: str = "NORMAL",
    incidents: int = 0,
) -> dict[str, Any]:
    """Escenario mínimo. Con `faults` lleva `cloud` y `expect.cloud`. Usa la versión 1.1 del
    schema: no se sabe si `cloud` exigirá una versión mayor que 1.0 (AMBIGÜEDAD S4B-13)."""
    data: dict[str, Any] = {
        "scenario_version": "1.0" if faults is None else "1.1",
        "id": "S01",
        "name": "spec_cloud_faults",
        "description": "Escenario sintético de los tests de especificación.",
        "seed": seed,
        "invariants": ["INV-05"],
        "initial": {
            "security": "NORMAL",
            "connectivity": "ONLINE",
            "power": "MAIN",
            "health": "HEALTHY",
        },
        "context": {"parked": True, "maintenance_window": False, "driver_authenticated": False},
        "events": [
            {"at_seconds": at, "event_type": kind, "payload": copy.deepcopy(payload)}
            for at, (kind, payload) in events
        ],
        "expect": {
            "final": {"security": final},
            "security_never": ["RECOVERY"],
            "incidents": {"count": incidents},
            "vehicle_actuator_commands": 0,
        },
    }
    if faults is not None:
        data["cloud"] = {"faults": [dict(f) for f in faults]}
        data["expect"]["cloud"] = dict(expect_cloud if expect_cloud is not None else CLOUD_OK)
    return data


def backoff_attempts(seed: int, start_s: float, until_s: float) -> int:
    """Oráculo: cuántos intentos fallan si la nube falla desde el primer intento (`start_s`)
    hasta `until_s`, con `rng = random.Random(seed)` y el jitter completo de §4.3."""
    rng = random.Random(seed)  # noqa: S311 - rng determinista de §7.5
    epoch = datetime(2026, 1, 1, tzinfo=UTC)
    at = epoch + timedelta(seconds=start_s)
    failed = 0
    while at < epoch + timedelta(seconds=until_s):
        at += timedelta(seconds=rng.uniform(0, min(900, 2**failed)))
        failed += 1
    return failed


@contextlib.contextmanager
def time_limit(seconds: int) -> Iterator[None]:
    """Convierte un bucle infinito en un test rojo en vez de colgar la suite."""

    def expire(_signum: int, _frame: Any) -> None:
        raise AssertionError(f"no terminó en {seconds} s: bucle sin fin")

    previous = signal.signal(signal.SIGALRM, expire)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
