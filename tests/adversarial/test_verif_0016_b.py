"""Hallazgos del verificador B del PR #16 (V-0016-52 y -53).

El `xfail(strict=True)` falla hoy por el defecto que nombra. Los demás tests pasan: cubren dos
líneas de `tools/ci/dast.py` que ningún test ejercía. V-0016-51 (gitleaks) se reproduce con el
propio comando de G14, que necesita Docker y el historial completo.
"""

from __future__ import annotations

import importlib.util
import socket
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from guardian_adapters import cloud

ROOT = Path(__file__).resolve().parents[2]
DRIP_S = 4.0


@pytest.mark.xfail(strict=True, reason="V-0016-52: el plazo total no cubre las cabeceras")
@pytest.mark.parametrize(
    ("first", "drop"),
    [
        (b"HTTP/1.1 200 OK\r\n", b"X-A: b\r\n"),
        (b"", b"HTTP/1.1 102 Processing\r\n\r\n"),
        (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1;", b"a"),
    ],
    ids=["cabeceras", "respuestas 1xx", "extensión de chunk"],
)
def test_v_52_a_dripped_head_respects_the_deadline(
    monkeypatch: pytest.MonkeyPatch, first: bytes, drop: bytes
) -> None:
    """SPRINT-04-PLAN §7.3: toda respuesta de la nube tiene un tope de 60 s (aquí, de 1 s)."""
    monkeypatch.setattr(cloud, "RESPONSE_DEADLINE", timedelta(seconds=1))
    monkeypatch.setattr(cloud, "HTTP_TIMEOUT_S", 0.5)
    credential = cloud.DeviceCredential(
        "sim-edge-01", Ed25519PrivateKey.generate().private_bytes_raw()
    )
    with socket.create_server(("127.0.0.1", 0)) as listener:

        def drip() -> None:
            conn, _ = listener.accept()
            with conn:
                conn.recv(65536)
                end = time.monotonic() + DRIP_S
                try:
                    conn.sendall(first)
                    while time.monotonic() < end:
                        conn.sendall(drop)
                        time.sleep(0.1)
                except OSError:
                    return

        thread = threading.Thread(target=drip, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        start = time.monotonic()
        with (
            cloud.open_transport(base, credential) as transport,
            pytest.raises(cloud.TransportError),
        ):
            transport.fetch_config()
        elapsed = time.monotonic() - start
        thread.join(10)
    assert elapsed < DRIP_S - 1


def _dast() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_verif16b_dast", ROOT / "tools/ci/dast.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(("alive", "accepted", "code"), [(True, 1, 0), (False, 1, 1), (True, 0, 1)])
def test_v_53_dast_fails_if_the_cloud_is_gone_or_took_no_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, alive: bool, accepted: int, code: int
) -> None:
    dast = _dast()
    real_serve = dast.serve
    proxies = []

    def serve(signer: Ed25519PrivateKey | None, port: int) -> tuple[object, str]:
        proxy, base = real_serve(signer, port)
        proxies.append(proxy)
        proxy.accepted = accepted
        for method, path in dast.ROUTES:
            proxy.seen[method, path, 200] = 1
        return proxy, base

    monkeypatch.setattr(dast, "serve", serve)
    monkeypatch.setattr(dast, "start_cloud", lambda *_: (SimpleNamespace(should_exit=False), 1))
    monkeypatch.setattr(dast, "zap", lambda *_: {"site": []})
    monkeypatch.setattr(dast, "still_alive", lambda _: alive)
    monkeypatch.setattr(sys, "argv", ["dast.py", "--out", str(tmp_path / "out")])
    try:
        assert dast.main() == code
    finally:
        for proxy in proxies:
            proxy.server_close()
