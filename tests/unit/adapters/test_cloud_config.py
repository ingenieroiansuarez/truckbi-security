"""L1 (autor): `fetch_config` y `open_transport` de `guardian_adapters.cloud`."""

from __future__ import annotations

import contextlib
import socket
import threading
import time
from datetime import timedelta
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
        "http://a-",
        "http://a.",
        "http://a.-b.c",
        "http\u017f://h",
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
        f"http://{'a' * 63}.b-c.d",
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


def test_the_response_has_a_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADV-0016-56: exactamente el máximo cabe; un byte más, no."""
    body = b'{"config_version":0,"max_schema_version":"1.0"}'
    monkeypatch.setattr(cloud, "MAX_RESPONSE_BYTES", len(body))
    assert _fetch(httpx.Response(200, content=body)).status == 200
    with pytest.raises(cloud.TransportError, match="respuesta demasiado grande"):
        _fetch(httpx.Response(200, content=body + b" "))
    assert cloud.MAX_RESPONSE_BYTES < 2**20 == 1_048_576


def test_the_deadline_cuts_and_the_next_attempt_still_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """V-0016-52: el plazo cubre las cabeceras, y cortar no deja inservible el transporte."""
    assert cloud.RESPONSE_DEADLINE.total_seconds() == 60
    monkeypatch.setattr(cloud, "RESPONSE_DEADLINE", timedelta(seconds=0.3))
    body = b'{"config_version":0,"max_schema_version":"1.0"}'
    good = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)
    with socket.create_server(("127.0.0.1", 0)) as listener:

        def serve() -> None:
            conn, _ = listener.accept()
            with conn, contextlib.suppress(OSError):
                conn.recv(65536)
                conn.sendall(b"HTTP/1.1 200 OK\r\n")
                for _ in range(100):
                    conn.sendall(b"X-A: b\r\n")
                    time.sleep(0.05)
            conn, _ = listener.accept()
            with conn:
                conn.recv(65536)
                conn.sendall(good)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        with cloud.open_transport(
            f"http://127.0.0.1:{listener.getsockname()[1]}", CREDENTIAL
        ) as transport:
            with pytest.raises(cloud.TransportError, match="respuesta demasiado lenta"):
                transport.fetch_config()
            assert transport.fetch_config().max_schema_version == "1.0"
        thread.join(10)


class _Plain:
    shut: list[int]

    def shutdown(self, how: int) -> None:
        self.shut.append(how)
        raise OSError("ya cerrado")


class _Socket(_Plain):
    def __init__(self) -> None:
        self.shut: list[int] = []
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def get_extra_info(self, name: str) -> _Socket:
        assert name == "socket"
        return self

    def shutdown(self, how: int) -> None:
        raise AssertionError("el de SSLSocket borra el estado TLS antes de cerrar")


@pytest.mark.parametrize("step", ["connect_tcp", "start_tls"])
def test_the_cut_reaches_the_last_socket(step: str) -> None:
    """También en la petición siguiente, que reutiliza la conexión y no la anuncia."""
    wire, wrong, right = cloud._Wire(), _Socket(), _Socket()
    wire.trace("connection.connect_tcp.complete", {"return_value": wrong})
    wire.trace(f"connection.{step}.complete", {"return_value": right})
    wire.trace("http11.send_request_headers.complete", {"return_value": None})
    with wire.deadline():
        pass
    wire._cut()
    assert (wrong.shut, right.shut) == ([], [socket.SHUT_RDWR])


def test_an_answer_that_ends_after_the_cut_is_not_accepted() -> None:
    """V3-0016-01: sin excepción de por medio, el plazo vencido también cuenta."""
    wire = cloud._Wire()
    with (
        pytest.raises(cloud.TransportError, match="respuesta demasiado lenta"),
        wire.deadline(),
    ):
        wire._cut()


def test_a_deadline_before_there_is_a_socket_stops_the_next_step() -> None:
    wire, late, good = cloud._Wire(), _Socket(), _Socket()
    wire._cut()
    with pytest.raises(cloud.TransportError, match="respuesta demasiado lenta"):
        wire.trace("connection.connect_tcp.complete", {"return_value": late})
    with wire.deadline():  # la petición siguiente empieza limpia
        wire.trace("connection.connect_tcp.complete", {"return_value": good})
    assert (late.closed, good.closed) == (True, False)


def test_the_timer_does_not_outlive_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    timers: list[threading.Timer] = []
    real = threading.Timer

    def spy(*args: Any) -> threading.Timer:
        timers.append(real(*args))
        return timers[-1]

    monkeypatch.setattr(cloud.threading, "Timer", spy)
    with pytest.raises(cloud.TransportError, match="ilegible"):
        _fetch(httpx.Response(200, content=b"{}"))
    (timer,) = timers
    assert (timer.interval, timer.daemon) == (60, True)
    timer.join(5)
    assert not timer.is_alive()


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
