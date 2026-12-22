"""Hallazgos del verificador de las correcciones V2-0016-NN del PR #16 (V3-0016-NN).

Con TLS de verdad: un certificado de prueba generado aquí, que el cliente sí valida.
"""

from __future__ import annotations

import contextlib
import json
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import certifi
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

from guardian_adapters import cloud

Script = Callable[[socket.socket], None]


@pytest.fixture
def server_tls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ssl.SSLContext:
    """El TLS de la nube. El cliente confía en su certificado y en ningún otro."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "nube de prueba")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), critical=False
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    monkeypatch.setattr(certifi, "where", lambda: str(cert_file))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    return context


@contextlib.contextmanager
def _peer(script: Script, rcvbuf: int | None = None) -> Iterator[str]:
    """Atiende cada conexión con ``script``; entrega ``host:puerto``."""
    with socket.socket() as listener:
        if rcvbuf is not None:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
            listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 536)
        listener.bind(("127.0.0.1", 0))
        listener.listen()

        def one(conn: socket.socket) -> None:
            with conn, contextlib.suppress(OSError):
                script(conn)

        def serve() -> None:
            with contextlib.suppress(OSError):
                while True:
                    conn, _ = listener.accept()
                    threading.Thread(target=one, args=(conn,), daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()
        yield f"127.0.0.1:{listener.getsockname()[1]}"
        listener.shutdown(socket.SHUT_RDWR)


def _credential() -> cloud.DeviceCredential:
    return cloud.DeviceCredential("sim-edge-01", Ed25519PrivateKey.generate().private_bytes_raw())


@pytest.mark.parametrize("reused", [False, True], ids=["nueva", "reutilizada"])
def test_the_cut_wakes_a_silent_read_over_tls(
    reused: bool, server_tls: ssl.SSLContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V2-0016-02 con TLS y en una conexión que ya sirvió otra petición. El siguiente intento abre
    otra conexión y funciona."""
    monkeypatch.setattr(cloud, "RESPONSE_DEADLINE", timedelta(seconds=1))
    monkeypatch.setattr(cloud, "HTTP_TIMEOUT_S", 6.0)
    content = b'{"max_schema_version":"1.0","config_version":1}'
    answer = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%b" % (len(content), content)
    silent_at = 2 if reused else 1
    connections: list[int] = []
    seen: list[int] = []

    def script(conn: socket.socket) -> None:
        connections.append(1)
        with server_tls.wrap_socket(conn, server_side=True) as tls:
            while tls.recv(65536):
                seen.append(1)
                if len(seen) == silent_at:
                    time.sleep(8)
                    return
                tls.sendall(answer)

    with _peer(script) as at, cloud.open_transport(f"https://{at}", _credential()) as link:
        if reused:
            assert link.fetch_config().status == 200
        start = time.monotonic()
        with pytest.raises(cloud.TransportError, match="respuesta demasiado lenta"):
            link.fetch_config()
        assert time.monotonic() - start < 3
        assert len(connections) == 1
        assert link.fetch_config().status == 200
        assert len(connections) == 2


@pytest.mark.xfail(
    strict=True,
    raises=pytest.fail.Exception,
    reason="V3-0016-01: tras el corte se acepta una respuesta que llegó sin cifrar",
)
def test_v3_0016_01_nothing_unauthenticated_is_accepted_after_the_cut(
    server_tls: ssl.SSLContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un intermediario sin la llave de la nube demora la conexión y el saludo TLS, frena la subida
    hasta que vence el plazo y deja en el socket una respuesta sin cifrar."""
    monkeypatch.setattr(cloud, "HTTP_TIMEOUT_S", 2.0)
    monkeypatch.setattr(cloud, "RESPONSE_DEADLINE", timedelta(seconds=4))  # como 30 s y 60 s
    connect = socket.create_connection

    def slow(*args: Any, **kwargs: Any) -> socket.socket:
        time.sleep(1.5)  # el intermediario demora el SYN
        return connect(*args, **kwargs)

    def real_cloud(conn: socket.socket) -> None:
        with server_tls.wrap_socket(conn, server_side=True) as tls:
            tls.recv(1)

    def relay(edge: socket.socket) -> None:
        host, _, port = real.partition(":")
        with connect((host, int(port))) as upstream:
            upstream.sendall(edge.recv(65536))  # ClientHello
            time.sleep(1.5)
            edge.sendall(upstream.recv(65536))  # ServerHello ... Finished
            edge.recv(4096)  # Finished del cliente: el resto queda sin leer
            edge.sendall(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")
            time.sleep(3)

    monkeypatch.setattr(socket, "create_connection", slow)
    with (
        _peer(real_cloud) as real,
        _peer(relay, rcvbuf=4096) as fake,
        cloud.open_transport(f"https://{fake}", _credential()) as link,
        pytest.raises(cloud.TransportError),
    ):
        link.send_batch([json.dumps("x" * 1000).encode()] * 1000)
