"""L1 (autor): `guardian_adapters.cloud`, los bordes que los specs no tocan."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

import httpx
import pytest

from guardian_adapters import cloud

EID = "00000000-0000-4000-8000-000000000001"


def _transport(reply: httpx.Response, seen: list[httpx.Request] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return reply

    client = httpx.Client(transport=httpx.MockTransport(handler))
    credential = cloud.DeviceCredential("sim-edge-01", bytes(32))
    return cloud.HttpCloudTransport("https://cloud.test/", credential, cloud.OutboundPort(client))


@pytest.mark.parametrize("size", [0, 31, 33, 64])
def test_private_key_must_be_32_bytes(size: int) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
        cloud.DeviceCredential("sim-edge-01", bytes(size))


def test_private_key_is_not_in_the_repr() -> None:
    assert "private_key" not in repr(cloud.DeviceCredential("sim-edge-01", b"\x07" * 32))


def test_signing_string_is_the_adr_0018_text() -> None:
    message = cloud.signing_string("POST", "/p", "2026-01-01T00:00:00Z", "n" * 16, b"{}")
    digest = hashlib.sha256(b"{}").hexdigest()
    assert (
        message == f"GUARDIAN-REQ-V1\nPOST\n/p\n2026-01-01T00:00:00Z\n{'n' * 16}\n{digest}".encode()
    )


def test_base_url_with_a_trailing_slash_keeps_the_path() -> None:
    seen: list[httpx.Request] = []
    _transport(httpx.Response(200, json={"acks": []}), seen).send_batch([])
    assert seen[0].url.raw_path == b"/v1/devices/sim-edge-01/events:batch"
    assert seen[0].content == b'{"events":[]}'


@pytest.mark.parametrize("value", ["abc", "1.5", "-1", "1234567", ""])
def test_retry_after_that_is_not_a_small_integer_is_none(value: str) -> None:
    response = _transport(httpx.Response(429, headers={"Retry-After": value})).send_batch([])
    assert (response.status, response.retry_after_s) == (429, None)


@pytest.mark.parametrize(
    "ack",
    [
        {"event_id": EID, "status": 3},
        {"event_id": 5, "status": "accepted"},
        {"event_id": EID, "status": "rejected", "code": 1},
        {"event_id": EID, "status": "rejected", "reason": ["x"]},
        {"event_id": "not-a-uuid", "status": "accepted"},
        "accepted",
    ],
)
def test_badly_typed_ack_makes_the_whole_200_unreadable(ack: Any) -> None:
    reply = httpx.Response(200, content=json.dumps({"acks": [ack]}).encode())
    with pytest.raises(cloud.TransportError):
        _transport(reply).send_batch([])


def test_ack_with_null_code_and_reason_is_read() -> None:
    body = {"acks": [{"event_id": EID, "status": "accepted", "code": None, "reason": None}]}
    response = _transport(httpx.Response(200, json=body)).send_batch([])
    assert response.acks == (cloud.Ack(UUID(EID), "accepted"),)


def test_unknown_status_string_reaches_the_client_untouched() -> None:
    """El transporte no decide qué es un ACK válido: eso lo hace el cliente (S4A-12)."""
    body = {"acks": [{"event_id": EID, "status": "stored"}]}
    assert _transport(httpx.Response(200, json=body)).send_batch([]).acks[0].status == "stored"


def test_percent_encoded_negative_word_is_denied() -> None:
    port = cloud.OutboundPort(
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    )
    with pytest.raises(cloud.RouteDenied):
        port.request(
            "POST",
            "https://cloud.test/v1/devices/sim-%65ngine-01/events:batch",
            headers={},
            content=b"",
        )
