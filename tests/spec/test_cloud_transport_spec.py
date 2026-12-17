"""Especificación del adaptador de salida a la nube (`guardian_adapters.cloud`).

Fuente: SPRINT-04-PLAN §4.1 y §4.4 (`HttpCloudTransport`, `OutboundPort`, lista permitida y
lista negativa), §4.6 ("INV-01 b y c"), ADR-0018 (cadena firmada, cabeceras, base64url sin
relleno), ADR-0007 y CLAUDE.md regla 1 (nunca una orden de inmovilización) y PROTOCOLO §4.

API que se espera (los nombres que el plan no fija están marcados con su ambigüedad):

- `cloud.DeviceCredential(device_id, private_key)`, con `private_key` los 32 bytes crudos
  de la llave privada Ed25519 (AMBIGÜEDAD S4A-14).
- `cloud.OutboundPort(client)`, con `client` un `httpx.Client`, y
  `port.request(method, url, *, headers, content) -> httpx.Response`. Antes de abrir
  conexión lanza `cloud.RouteDenied` si el método y la ruta no están en la lista permitida
  o si la ruta (o la query) contiene una palabra de la lista negativa, y lo registra con
  `logging` en el nivel WARNING o mayor (AMBIGÜEDAD S4A-13).
- `cloud.HttpCloudTransport(base_url, credential, outbound)` y
  `send_batch(events: Sequence[bytes]) -> BatchResponse`; un timeout o un error de red es
  `cloud.TransportError` (AMBIGÜEDAD S4A-10).
- `cloud.BatchResponse(status, acks, retry_after_s)` y `cloud.Ack(event_id, status, code,
  reason)` (AMBIGÜEDAD S4A-01).

La red se reemplaza por `httpx.MockTransport` (el doble oficial de httpx): si el handler no
se llama, no se abrió conexión. El handler también verifica INV-01 b: todo lo que llega a
"la red" es `POST /v1/devices/{id}/events:batch`. La firma se verifica con la llave pública
y un oráculo de ADR-0018 escrito a mano (`tests/_support/cloud_spec_kit.py`).

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest

from _support import cloud_spec_kit as kit
from guardian_adapters import cloud
from guardian_contracts import serialize_event

pytestmark = pytest.mark.spec

BASE = "https://mock-cloud.test"
ALLOWED_PATH = re.compile(r"^/v1/devices/[a-z0-9][a-z0-9-]{0,62}/events:batch$")
NEGATIVE = ("immobiliz", "inmoviliz", "engine", "ignition", "lock", "command", "actuat")
NEGATIVE += ("relay", "output")
TS_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
B64URL_NO_PAD = re.compile(r"^[A-Za-z0-9_-]+$")


class Network:
    """`httpx.MockTransport` que registra cada petición y responde con `reply`."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.violations: list[str] = []
        self.reply: Callable[[httpx.Request], httpx.Response] = self.default

    @staticmethod
    def default(request: httpx.Request) -> httpx.Response:
        events = json.loads(request.content)["events"]
        acks = [{"event_id": e["event_id"], "status": "accepted"} for e in events]
        return httpx.Response(200, json={"acks": acks})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        # INV-01 b: lo único que llega a la red está en la lista permitida. Se anota aparte
        # (y se revisa al final de cada test) para que ningún `except` del código lo tape.
        allowed = (
            request.method == "POST"
            and ALLOWED_PATH.fullmatch(request.url.path) is not None
            and not request.url.query
        )
        if not allowed:
            self.violations.append(f"{request.method} {request.url}")
        return self.reply(request)


@pytest.fixture
def network() -> Iterator[Network]:
    net = Network()
    yield net
    assert net.violations == [], "INV-01 b: salió un mensaje fuera de la lista permitida"


@pytest.fixture
def client(network: Network) -> Iterator[httpx.Client]:
    with httpx.Client(transport=httpx.MockTransport(network)) as c:
        yield c


@pytest.fixture
def port(client: httpx.Client) -> Any:
    return cloud.OutboundPort(client)


@pytest.fixture
def key() -> kit.Key:
    return kit.Key.generate()


def _transport(port: Any, key: kit.Key, device_id: str = "sim-edge-01") -> Any:
    credential = cloud.DeviceCredential(device_id=device_id, private_key=key.private_raw)
    return cloud.HttpCloudTransport(BASE, credential, port)


def _raws(spec: SimpleNamespace, count: int) -> list[bytes]:
    return [serialize_event(spec.journal_event(n)) for n in range(count)]


# ---------------------------------------------------------------------------
# OutboundPort: lista permitida y lista negativa (INV-01 b y c)
# ---------------------------------------------------------------------------


def test_allowed_route_reaches_the_network(port: Any, network: Network) -> None:
    network.reply = lambda _r: httpx.Response(200, json={"acks": []})
    response = port.request(
        "POST", BASE + kit.batch_path("sim-edge-01"), headers={}, content=b'{"events":[]}'
    )
    assert response.status_code == 200
    assert len(network.requests) == 1
    assert network.requests[0].content == b'{"events":[]}'


FORBIDDEN_PATHS = [
    "/v1/vehicles/sim-vehicle-01/immobilize",
    "/v1/vehicles/sim-vehicle-01/immobilization",
    "/v1/vehiculos/sim-vehicle-01/inmovilizar",
    "/v1/devices/sim-edge-01/engine",
    "/v1/devices/sim-edge-01/engine-stop",
    "/v1/devices/sim-edge-01/ignition",
    "/v1/devices/sim-edge-01/lock",
    "/v1/devices/sim-edge-01/unlock",
    "/v1/devices/sim-edge-01/doors/lock",
    "/v1/devices/sim-edge-01/commands",
    "/v1/devices/sim-edge-01/command",
    "/v1/devices/sim-edge-01/actuator",
    "/v1/devices/sim-edge-01/actuate",
    "/v1/devices/sim-edge-01/relay",
    "/v1/devices/sim-edge-01/output",
    "/v1/devices/sim-edge-01/outputs/1",
    "/v1/devices/sim-edge-01/ENGINE",
    "/v1/Immobilize",
]


@pytest.mark.parametrize("path", FORBIDDEN_PATHS)
@pytest.mark.parametrize("method", ["POST", "GET", "PUT"])
def test_negative_list_is_denied_before_any_connection(
    port: Any, network: Network, caplog: pytest.LogCaptureFixture, method: str, path: str
) -> None:
    """AMBIGÜEDAD S4A-17: la lista negativa se compara sin distinguir mayúsculas."""
    assert any(word in path.lower() for word in NEGATIVE)
    with caplog.at_level(logging.WARNING), pytest.raises(cloud.RouteDenied):
        port.request(method, BASE + path, headers={}, content=b"{}")
    assert network.requests == []
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


@pytest.mark.parametrize("device_id", ["sim-relay-01", "sim-engine-01", "sim-block-01"])
def test_negative_list_wins_over_the_allowed_shape(
    port: Any, network: Network, device_id: str
) -> None:
    """§4.4: "cualquier ruta que contenga" una palabra negativa, aunque tenga la forma de la
    ruta permitida. AMBIGÜEDAD S4A-15: un `device_id` aprovisionado que contenga `lock`
    (por ejemplo `sim-block-01` o `sim-clock-01`) o `output` nunca podría sincronizar."""
    with pytest.raises(cloud.RouteDenied):
        port.request("POST", BASE + kit.batch_path(device_id), headers={}, content=b"{}")
    assert network.requests == []


@pytest.mark.parametrize("word", NEGATIVE)
def test_negative_word_in_the_query_is_denied(port: Any, network: Network, word: str) -> None:
    url = BASE + kit.batch_path("sim-edge-01") + f"?then={word}"
    with pytest.raises(cloud.RouteDenied):
        port.request("POST", url, headers={}, content=b"{}")
    assert network.requests == []


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/devices/sim-edge-01/events:batch"),
        ("PUT", "/v1/devices/sim-edge-01/events:batch"),
        ("DELETE", "/v1/devices/sim-edge-01/events:batch"),
        ("PATCH", "/v1/devices/sim-edge-01/events:batch"),
        ("POST", "/v1/devices/sim-edge-01/events:batch/"),
        ("POST", "/v1/devices/sim-edge-01/events"),
        ("POST", "/v1/devices/sim-edge-01/events:batch2"),
        ("POST", "/v1/devices//events:batch"),
        ("POST", "/v1/devices/Sim-Edge-01/events:batch"),
        ("POST", "/v1/devices/../admin/events:batch"),
        ("POST", "/v1/devices/sim-edge-01/../../admin"),
        ("POST", "/v1/devices/sim-edge-01%2F..%2Fadmin/events:batch"),
        ("POST", "/v2/devices/sim-edge-01/events:batch"),
        ("POST", "/v1/admin"),
        ("POST", "/"),
        ("POST", "/v1/incidents/00000000-0000-4000-8000-000000000001/evidence:init"),
    ],
)
def test_routes_outside_the_allow_list_are_denied(
    port: Any, network: Network, method: str, path: str
) -> None:
    """§4.4: en el PR A la lista permitida es solo `POST /v1/devices/{id}/events:batch`."""
    with pytest.raises(cloud.RouteDenied):
        port.request(method, BASE + path, headers={}, content=b"{}")
    assert network.requests == []


# ---------------------------------------------------------------------------
# HttpCloudTransport: firma (ADR-0018) y lote
# ---------------------------------------------------------------------------


def test_send_batch_posts_compact_json_once(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace
) -> None:
    raws = _raws(spec, 3)
    _transport(port, key).send_batch(raws)
    assert len(network.requests) == 1
    request = network.requests[0]
    assert request.method == "POST"
    assert request.url.path == kit.batch_path("sim-edge-01")
    assert str(request.url).startswith(BASE)
    body = request.content
    data = json.loads(body)
    assert data == {"events": [json.loads(r) for r in raws]}
    # JSON compacto (§4.4): sin espacios ni saltos fuera de las cadenas.
    assert json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode() == body
    assert request.headers["content-type"].startswith("application/json")


def test_request_is_signed_as_adr_0018_says(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace
) -> None:
    before = datetime.now(UTC).replace(microsecond=0)
    _transport(port, key).send_batch(_raws(spec, 2))
    after = datetime.now(UTC)
    request = network.requests[0]
    headers = request.headers
    assert headers[kit.H_DEVICE] == "sim-edge-01"
    timestamp = headers[kit.H_TIMESTAMP]
    assert TS_PATTERN.fullmatch(timestamp)
    at = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert before - timedelta(seconds=1) <= at <= after
    nonce = headers[kit.H_NONCE]
    assert NONCE_PATTERN.fullmatch(nonce)
    signature = headers[kit.H_SIGNATURE]
    assert B64URL_NO_PAD.fullmatch(signature)
    assert "=" not in signature
    path = request.url.raw_path.decode("ascii")
    message = kit.signing_string("POST", path, timestamp, nonce, request.content)
    assert kit.verify_signature(key.public_raw, message, signature)
    # El oráculo distingue: otro cuerpo u otra ruta ya no verifican.
    tampered = kit.signing_string("POST", path, timestamp, nonce, request.content + b" ")
    assert not kit.verify_signature(key.public_raw, tampered, signature)
    other = kit.signing_string("POST", kit.batch_path("sim-edge-02"), timestamp, nonce, b"")
    assert not kit.verify_signature(key.public_raw, other, signature)


def test_signature_does_not_verify_with_another_key(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace
) -> None:
    _transport(port, key).send_batch(_raws(spec, 1))
    request = network.requests[0]
    h = request.headers
    message = kit.signing_string(
        "POST",
        request.url.raw_path.decode("ascii"),
        h[kit.H_TIMESTAMP],
        h[kit.H_NONCE],
        request.content,
    )
    assert not kit.verify_signature(kit.Key.generate().public_raw, message, h[kit.H_SIGNATURE])


def test_each_request_has_a_fresh_nonce(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace
) -> None:
    transport = _transport(port, key)
    raws = _raws(spec, 1)
    for _ in range(20):
        transport.send_batch(raws)
    nonces = [r.headers[kit.H_NONCE] for r in network.requests]
    assert len(set(nonces)) == 20


def test_private_key_never_travels(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace
) -> None:
    """ADR-0018: la nube guarda solo la llave pública; la privada nunca sale del edge."""
    _transport(port, key).send_batch(_raws(spec, 1))
    request = network.requests[0]
    wire = request.content + b"".join(k.encode() + v.encode() for k, v in request.headers.items())
    for form in (
        key.private_raw,
        kit.b64url(key.private_raw).encode(),
        key.private_raw.hex().encode(),
    ):
        assert form not in wire


# ---------------------------------------------------------------------------
# Respuestas que lee HttpCloudTransport
# ---------------------------------------------------------------------------


def test_200_is_parsed_into_acks(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace
) -> None:
    raws = _raws(spec, 3)
    ids = [json.loads(r)["event_id"] for r in raws]
    network.reply = lambda _r: httpx.Response(
        200,
        json={
            "acks": [
                {"event_id": ids[0], "status": "accepted"},
                {"event_id": ids[1], "status": "duplicate"},
                {
                    "event_id": ids[2],
                    "status": "rejected",
                    "code": "invalid",
                    "reason": "event_id_reused",
                },
            ]
        },
    )
    response = _transport(port, key).send_batch(raws)
    assert response.status == 200
    assert [a.event_id for a in response.acks] == [UUID(i) for i in ids]
    assert [a.status for a in response.acks] == ["accepted", "duplicate", "rejected"]
    assert response.acks[2].code == "invalid"
    assert response.acks[2].reason == "event_id_reused"
    assert response.acks[0].code is None


@pytest.mark.parametrize(("header", "expected"), [("17", 17), ("0", 0), (None, None)])
def test_429_carries_retry_after(  # noqa: PLR0917 - parámetros de pytest
    port: Any,
    network: Network,
    key: kit.Key,
    spec: SimpleNamespace,
    header: str | None,
    expected: float | None,
) -> None:
    headers = {} if header is None else {"Retry-After": header}
    network.reply = lambda _r: httpx.Response(429, headers=headers)
    response = _transport(port, key).send_batch(_raws(spec, 1))
    assert response.status == 429
    assert tuple(response.acks) == ()
    assert response.retry_after_s == expected


@pytest.mark.parametrize("code", [400, 401, 403, 413, 500, 503])
def test_error_statuses_are_returned_without_acks(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace, code: int
) -> None:
    network.reply = lambda _r: httpx.Response(code, json={"error": "x"})
    response = _transport(port, key).send_batch(_raws(spec, 1))
    assert response.status == code
    assert tuple(response.acks) == ()


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ConnectError("x"),
        httpx.ReadTimeout("x"),
        httpx.ConnectTimeout("x"),
        httpx.RemoteProtocolError("x"),
    ],
    ids=["connect", "read-timeout", "connect-timeout", "protocol"],
)
def test_network_failures_are_transport_errors(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace, exc: Exception
) -> None:
    def fail(_r: httpx.Request) -> httpx.Response:
        raise exc

    network.reply = fail
    with pytest.raises(cloud.TransportError):
        _transport(port, key).send_batch(_raws(spec, 1))


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", b'{"acks": 3}', b'{"acks": [{"status": "accepted"}]}'],
)
def test_malformed_200_never_confirms_anything(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace, body: bytes
) -> None:
    """AMBIGÜEDAD S4A-16: un 200 que no se puede leer es `TransportError` o una respuesta
    sin ACK; nunca otra excepción ni un ACK inventado."""
    network.reply = lambda _r: httpx.Response(200, content=body)
    try:
        response = _transport(port, key).send_batch(_raws(spec, 1))
    except cloud.TransportError:
        return
    assert tuple(response.acks) == ()


def test_transport_goes_through_the_port(
    port: Any, network: Network, key: kit.Key, spec: SimpleNamespace
) -> None:
    """Toda salida pasa por el puerto: una credencial cuyo `device_id` cae en la lista
    negativa no llega a la red."""
    with pytest.raises(cloud.RouteDenied):
        _transport(port, key, device_id="sim-lock-01").send_batch(_raws(spec, 1))
    assert network.requests == []
