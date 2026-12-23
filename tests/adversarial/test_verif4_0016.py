"""Pruebas del verificador de las correcciones V3-0016-NN del PR #16. No hay hallazgos nuevos.

Fijan con TLS de verdad las dos variantes que V3-0016-01 dejó sin reproducir o sin test.
"""

from __future__ import annotations

import socket
import ssl
import time
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import pytest
from tests.adversarial.test_verif3_0016 import _credential, _peer, server_tls

from guardian_adapters import cloud

__all__ = ["server_tls"]

CONFIG = b'{"max_schema_version":"1.0","config_version":7}'


@pytest.mark.parametrize(
    "step",
    [
        "send_request_headers.started",
        "send_request_body.complete",
        "receive_response_headers.started",
    ],
)
def test_a_cut_before_the_first_read_does_not_accept_a_plaintext_config(
    step: str, server_tls: ssl.SSLContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El corte cae entre el saludo TLS y la primera lectura, con un 200 sin cifrar en la cola.
    Lo pone un intermediario que solo reenvió el saludo."""
    fake = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%b" % (len(CONFIG), CONFIG)
    trace = cloud._Wire.trace
    cuts: list[bool] = []

    def cut_at_step(self: cloud._Wire, event: str, info: Mapping[str, Any]) -> None:
        trace(self, event, info)
        if event == f"http11.{step}":
            time.sleep(0.3)  # lo falso ya llegó al socket
            self._cut()
            cuts.append(True)

    def real_cloud(conn: socket.socket) -> None:
        with server_tls.wrap_socket(conn, server_side=True) as tls:
            tls.recv(1)

    def relay(edge: socket.socket) -> None:
        host, _, port = real.partition(":")
        with socket.create_connection((host, int(port))) as upstream:
            upstream.sendall(edge.recv(65536))
            time.sleep(0.05)
            edge.sendall(upstream.recv(65536))
            edge.recv(4096)
            edge.sendall(fake)
            time.sleep(1)

    monkeypatch.setattr(cloud._Wire, "trace", cut_at_step)
    with (
        _peer(real_cloud) as real,
        _peer(relay) as middle,
        cloud.open_transport(f"https://{middle}", _credential()) as link,
        pytest.raises(cloud.TransportError, match="respuesta demasiado lenta"),
    ):
        link.fetch_config()
    assert cuts == [True]


def test_the_cut_is_not_the_end_of_a_body_without_length(
    server_tls: ssl.SSLContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un 200 sin longitud termina al cerrarse la conexión: el corte propio no cuenta."""
    monkeypatch.setattr(cloud, "RESPONSE_DEADLINE", timedelta(seconds=0.6))

    def script(conn: socket.socket) -> None:
        with server_tls.wrap_socket(conn, server_side=True) as tls:
            tls.recv(65536)
            tls.sendall(b"HTTP/1.1 200 OK\r\n\r\n" + CONFIG)
            for _ in range(60):
                time.sleep(0.05)
                tls.sendall(b" ")

    with (
        _peer(script) as at,
        cloud.open_transport(f"https://{at}", _credential()) as link,
        pytest.raises(cloud.TransportError, match="respuesta demasiado lenta"),
    ):
        link.fetch_config()
