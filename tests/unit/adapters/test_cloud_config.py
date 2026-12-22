"""L1 (autor): `fetch_config` y `open_transport` de `guardian_adapters.cloud`."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from guardian_adapters import cloud

CREDENTIAL = cloud.DeviceCredential("sim-edge-01", bytes(32))


def _fetch(reply: httpx.Response, seen: list[httpx.Request] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return reply

    port = cloud.OutboundPort(httpx.Client(transport=httpx.MockTransport(handler)))
    return cloud.HttpCloudTransport("https://cloud.test", CREDENTIAL, port).fetch_config()


def test_a_get_declares_no_content_type() -> None:
    seen: list[httpx.Request] = []
    body = {"config_version": 0, "max_schema_version": "1.0"}
    assert _fetch(httpx.Response(200, json=body), seen) == cloud.ConfigResponse(200, "1.0", 0)
    assert "content-type" not in seen[0].headers


def test_a_batch_declares_json() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"acks": []})

    port = cloud.OutboundPort(httpx.Client(transport=httpx.MockTransport(handler)))
    cloud.HttpCloudTransport("https://cloud.test", CREDENTIAL, port).send_batch([])
    assert seen[0].headers["content-type"] == "application/json"


def test_deeply_nested_json_is_unreadable_not_a_crash() -> None:
    with pytest.raises(cloud.TransportError, match="respuesta 200 ilegible"):
        _fetch(httpx.Response(200, content=b"[" * 200_000))


def test_retry_after_comes_with_any_failure() -> None:
    reply = httpx.Response(503, headers={"Retry-After": "9"})
    assert _fetch(reply) == cloud.ConfigResponse(503, retry_after_s=9)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "cloud.test",
        "ftp://cloud.test",
        "file:///etc/passwd",
        "http://",
        "http://cloud.test/base",
        "http://cloud.test/?q=1",
        "http://cloud.test/#x",
        "http://user:pass@cloud.test",
        "http://cloud.test:port",
        "http://[::1",
        "http://[:::1::2]",
        "http://h#",
        "http://@h",
        "http://h:0",
        "http://h:65536",
        "http://a..b",
        "http://h:80\n",
        f"http://{'a' * 64}",
        "http://-a",
    ],
)
def test_open_transport_rejects_what_is_not_a_plain_origin(url: str) -> None:
    with pytest.raises(ValueError, match="la dirección de la nube") as info:
        cloud.open_transport(url, CREDENTIAL)
    assert "pass" not in str(info.value)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080",
        "https://cloud.test",
        "http://c.test/",
        "HTTP://my_cloud:65535",
        "http://[::1]:8080",
        "http://h:1",
    ],
)
def test_open_transport_closes_its_client_and_ignores_the_environment(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[httpx.Client] = []
    options: list[dict[str, Any]] = []
    real = httpx.Client

    def client(**kwargs: Any) -> httpx.Client:
        options.append(kwargs)
        made.append(real(**kwargs))
        return made[-1]

    monkeypatch.setattr(cloud.httpx, "Client", client)
    with cloud.open_transport(url, CREDENTIAL) as transport:
        assert isinstance(transport, cloud.HttpCloudTransport)
        assert not made[0].is_closed
    assert made[0].is_closed
    assert options == [{"timeout": 30.0, "trust_env": False}]


class _Slow(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield b"{"
        yield b"}"


def test_the_response_has_a_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADV-0016-56: exactamente el máximo cabe; un byte más, no."""
    body = b'{"config_version":0,"max_schema_version":"1.0"}'
    monkeypatch.setattr(cloud, "MAX_RESPONSE_BYTES", len(body))
    assert _fetch(httpx.Response(200, content=body)).status == 200
    with pytest.raises(cloud.TransportError, match="respuesta demasiado grande"):
        _fetch(httpx.Response(200, content=body + b" "))
    assert cloud.MAX_RESPONSE_BYTES < 2**20 == 1_048_576


@pytest.mark.parametrize(
    ("elapsed", "ok"),
    [
        (timedelta(), True),
        (cloud.RESPONSE_DEADLINE, True),
        (cloud.RESPONSE_DEADLINE + timedelta(microseconds=1), False),
        (-timedelta(microseconds=1), False),
    ],
)
def test_the_response_has_a_deadline(
    monkeypatch: pytest.MonkeyPatch, elapsed: timedelta, ok: bool
) -> None:
    """El plazo exacto vale; si el reloj retrocedió no se sabe cuánto pasó y se reintenta."""
    at = datetime(2026, 1, 1, tzinfo=UTC)
    # La firma, el inicio de la lectura y una vez por cada trozo de la respuesta.
    times = iter([at, at, at, at + elapsed])
    monkeypatch.setattr(cloud, "_now", lambda: next(times))
    reply = httpx.Response(200, stream=_Slow())
    if ok:
        with pytest.raises(cloud.TransportError, match="ilegible"):
            _fetch(reply)
    else:
        with pytest.raises(cloud.TransportError, match="respuesta demasiado lenta"):
            _fetch(reply)
    assert next(times, None) is None
    assert cloud.RESPONSE_DEADLINE.total_seconds() == 60


def test_only_uncompressed_answers_are_asked_for_and_read() -> None:
    seen: list[httpx.Request] = []
    body = b'{"config_version":0,"max_schema_version":"1.0"}'
    plain = httpx.Response(200, content=body, headers={"Content-Encoding": "Identity"})
    assert _fetch(plain, seen).max_schema_version == "1.0"
    assert seen[0].headers["accept-encoding"] == "identity"
    with pytest.raises(cloud.TransportError, match="respuesta comprimida"):
        _fetch(httpx.Response(200, content=b"x", headers={"Content-Encoding": "br"}))


@pytest.mark.parametrize("base", ["http://a..b", "http://[::1"])
def test_an_address_that_cannot_be_dialled_is_a_transport_error(base: str) -> None:
    """ADV-0016-08: quien arma el transporte sin `open_transport` también recibe su error."""
    with httpx.Client(trust_env=False) as client:
        transport = cloud.HttpCloudTransport(base, CREDENTIAL, cloud.OutboundPort(client))
        with pytest.raises(cloud.TransportError):
            transport.fetch_config()
