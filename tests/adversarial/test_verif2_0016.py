"""Hallazgos del verificador de las correcciones V-0016-NN del PR #16 (V2-0016-01 a -03).

Los dos primeros: `_deadline` corta una sola vez y cerrando el pool. Eso no alcanza a una conexión
que todavía se está abriendo ni despierta una lectura que ya espera.
"""

from __future__ import annotations

import contextlib
import socket
import subprocess
import sys
import threading
import time
import tomllib
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from guardian_adapters import cloud

ROOT = Path(__file__).resolve().parents[2]
HEAD, DROP = b"HTTP/1.1 200 OK\r\n", b"X-A: b\r\n"


def _elapsed(listener: socket.socket, script: Callable[[socket.socket], None]) -> float:
    """Cuánto retiene al cliente una nube que responde con ``script``."""

    def serve() -> None:
        conn, _ = listener.accept()
        with conn, contextlib.suppress(OSError):
            conn.recv(65536)
            script(conn)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    credential = cloud.DeviceCredential(
        "sim-edge-01", Ed25519PrivateKey.generate().private_bytes_raw()
    )
    start = time.monotonic()
    with (
        cloud.open_transport(f"http://127.0.0.1:{listener.getsockname()[1]}", credential) as link,
        pytest.raises(cloud.TransportError),
    ):
        link.fetch_config()
    elapsed = time.monotonic() - start
    thread.join(15)
    return elapsed


def _drip(conn: socket.socket, seconds: float) -> None:
    conn.sendall(HEAD)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        conn.sendall(DROP)
        time.sleep(0.05)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="V2-0016-01: si el plazo vence mientras se abre la conexión, el corte se pierde",
)
def test_v2_0016_01_the_deadline_also_covers_a_slow_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La conexión tarda más que el plazo (varias direcciones, DNS o TLS lentos) y luego gotea."""
    monkeypatch.setattr(cloud, "RESPONSE_DEADLINE", timedelta(seconds=0.5))
    real = socket.create_connection

    def slow(*args: Any, **kwargs: Any) -> socket.socket:
        time.sleep(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", slow)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        # Sin el defecto el cliente queda libre al segundo; con él, cuando la nube quiera.
        assert _elapsed(listener, lambda conn: _drip(conn, 5)) < 3


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="V2-0016-02: cerrar el socket no despierta la lectura que ya espera en otro hilo",
)
def test_v2_0016_02_the_deadline_wakes_a_silent_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Goteo hasta casi el plazo y luego silencio: el cliente espera además HTTP_TIMEOUT_S."""
    monkeypatch.setattr(cloud, "RESPONSE_DEADLINE", timedelta(seconds=1))
    monkeypatch.setattr(cloud, "HTTP_TIMEOUT_S", 4.0)

    def script(conn: socket.socket) -> None:
        _drip(conn, 0.7)
        time.sleep(6)

    with socket.create_server(("127.0.0.1", 0)) as listener:
        assert _elapsed(listener, script) < 3


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="V2-0016-03: con las opciones de mutmut, pytest no recoge los casos con bytes",
)
def test_v2_0016_03_mutmut_options_can_collect_the_unit_tests() -> None:
    """G08 empieza corriendo L1 con estas opciones. Este archivo tiene parámetros `bytes`."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    result = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "--collect-only"),
            *config["tool"]["mutmut"]["pytest_add_cli_args"],
            "tests/unit/contracts/test_errors_and_json.py",
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout[-2000:]
