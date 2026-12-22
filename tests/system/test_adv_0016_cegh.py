"""ADV-0016-50 por la red real: el contenedor del edge llega a los servicios del host.

Escucha en el host y prueba, desde el edge, la puerta de enlace de su red interna. Necesita las
imágenes ya construidas, como `test_compose.py`.
"""

from __future__ import annotations

import importlib.util
import socket
from pathlib import Path

import pytest

REACH = """
import socket, struct, sys
rows = [l.split() for l in open('/proc/net/route').read().splitlines()[1:]]
for net in {r[1] for r in rows if r[1] != '00000000'}:
    host = socket.inet_ntoa(struct.pack('<L', int(net, 16) + (1 << 24)))
    try:
        socket.create_connection((host, int(sys.argv[1])), 3).close()
    except OSError:
        pass
"""


@pytest.mark.xfail(strict=True, reason="ADV-0016-50: el edge llega al host por la red interna")
def test_adv_50_the_edge_container_cannot_reach_the_host() -> None:
    path = Path(__file__).with_name("test_compose.py")
    spec = importlib.util.spec_from_file_location("adv0016_compose", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with socket.create_server(("0.0.0.0", 0)) as listener:  # noqa: S104 - es lo que se prueba
        port = listener.getsockname()[1]
        listener.settimeout(1)
        compose = module.Compose(port)
        run = ("run", "--rm", "--no-TTY", "--no-deps", "--entrypoint", "python", "edge")
        try:
            compose(*run, "-", str(port), stdin=REACH)
            try:
                listener.accept()[0].close()
                reached = True
            except TimeoutError:
                reached = False
            assert not reached
        finally:
            compose("down", "--volumes", "--timeout", "5", check=False)
