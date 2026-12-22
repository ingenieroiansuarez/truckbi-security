"""L1 (autor): `fetch_config` y `open_transport` de `guardian_adapters.cloud`."""

from __future__ import annotations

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
    ],
)
def test_open_transport_rejects_what_is_not_a_plain_origin(url: str) -> None:
    with pytest.raises(ValueError, match="la dirección de la nube") as info:
        cloud.open_transport(url, CREDENTIAL)
    assert "pass" not in str(info.value)


@pytest.mark.parametrize("url", ["http://127.0.0.1:8080", "https://cloud.test", "http://c.test/"])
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
