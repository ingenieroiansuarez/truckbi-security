"""L5 (G12): E2E de sistema sobre Docker Compose (SPRINT-04-PLAN §7.7).

Levanta `deploy/compose.yaml` con las imágenes ya construidas y comprueba, por la red real: cada
endpoint firmado desde el contenedor del edge, S13 y S18 completos, la persistencia de la nube
tras un reinicio y el aislamiento de los contenedores. Necesita Docker; corre en su propio job:

    docker compose -f deploy/compose.yaml build
    uv run pytest tests/system
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
PROBE = Path(__file__).with_name("probe.py")
KEY = "/run/guardian/edge/device.key"


class Compose:
    def __init__(self, port: int) -> None:
        self.base = f"http://127.0.0.1:{port}"
        self._env = {**os.environ, "GUARDIAN_CLOUD_PORT": str(port)}
        self._command = ["docker", "compose", "-p", f"guardian-l5-{port}"]
        self._command += ["-f", str(ROOT / "deploy" / "compose.yaml")]

    def __call__(
        self, *args: str, stdin: str = "", check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [*self._command, *args],
            env=self._env,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
            timeout=240,
        )
        assert not check or result.returncode == 0, result.stdout + result.stderr
        return result

    def edge(self, *args: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return self("run", "--rm", "--no-TTY", "--pull", "never", "edge", *args, **kwargs)


@pytest.fixture(scope="module")
def compose() -> Iterator[Compose]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        made = Compose(probe.getsockname()[1])
    try:
        made("up", "--detach", "--wait", "--no-build", "--pull", "never", "cloud")
        yield made
    finally:
        made("down", "--volumes", "--timeout", "5", check=False)


def _probe(compose: Compose) -> dict[str, Any]:
    result = compose(
        "run",
        "--rm",
        "--no-TTY",
        "--entrypoint",
        "python",
        "edge",
        "-",
        stdin=PROBE.read_text("utf-8"),
    )
    out: dict[str, Any] = json.loads(result.stdout.strip().splitlines()[-1])
    return out


def test_every_endpoint_from_the_edge_container(compose: Compose) -> None:
    seen = _probe(compose)
    assert seen["config"] == [200, {"config_version": 1, "max_schema_version": "1.2"}]
    assert seen["before"][0] == 200
    assert seen["before"][1]["connectivity"]["state"] == "UNKNOWN"
    assert (seen["batch"][0], seen["batch"][1]["acks"][0]["status"]) == (200, "accepted")
    assert seen["after"][1]["connectivity"]["state"] == "ONLINE"
    assert seen["after"][1]["reported"]["security_state"] == "NORMAL"
    assert seen["after"][1]["incidents"] == seen["before"][1]["incidents"]
    assert seen["foreign_config"] == seen["foreign_status"] == [403, {"error": "forbidden"}]
    assert seen["denied"] is True, "INV-01 c: el puerto de salida frena la ruta"
    assert seen["internet"] is False, "el edge solo llega a la nube mock"


@pytest.mark.parametrize("scenario", ["S13", "S18"])
def test_the_scenario_reaches_the_cloud_once(compose: Compose, scenario: str) -> None:
    where = ("--cloud-url", "http://cloud:8080", "--device-key", KEY)
    result = compose.edge("scenario", "run", scenario, "--json", *where)
    report = json.loads(result.stdout)
    assert (report["cloud"]["lost"], report["cloud"]["duplicated"]) == (0, 0)
    assert report["cloud"]["synced"] == len(report["journal"]) > 0
    assert all(e["ok"] for e in report["expectations"])
    # La nube se reinicia y conserva todo: otra corrida del mismo recorrido solo repite. Una nube
    # vacía también daría 0 perdidos y 0 duplicados; `nuevos=0` solo lo da una que se acuerda.
    compose("restart", "cloud")
    compose("up", "--detach", "--wait", "--no-build", "cloud")
    again = compose.edge("scenario", "run", scenario, *where).stdout
    (line,) = [x for x in again.splitlines() if x.startswith("nube: ")]
    assert "perdidos=0, duplicados=0" in line
    assert line.endswith("nuevos=0"), line


def test_from_the_host_nothing_answers_without_a_credential(compose: Compose) -> None:
    for path in (
        "/v1/devices/sim-edge-01/config",
        "/v1/vehicles/sim-vehicle-01/guardian/status",
    ):
        reply = httpx.get(compose.base + path, timeout=10, trust_env=False)
        assert (reply.status_code, reply.json()) == (401, {"error": "unauthorized"})
        assert "server" not in reply.headers
    for path in ("/", "/docs", "/openapi.json"):
        assert httpx.get(compose.base + path, timeout=10, trust_env=False).status_code == 404


def test_the_containers_are_isolated(compose: Compose) -> None:
    script = (
        "import json, os, pathlib;"
        "caps = [l.split()[1] for l in open('/proc/self/status') if l.startswith('Cap')];"
        "print(json.dumps({'uid': os.getuid(), 'caps': caps,"
        " 'edge': os.listdir('/run/guardian/edge'),"
        " 'devices': sorted(p.name for p in pathlib.Path('/dev').iterdir()),"
        " 'writable': os.access('/opt', os.W_OK)}))"
    )
    seen = json.loads(compose("exec", "--no-TTY", "cloud", "python", "-c", script).stdout)
    assert seen["uid"] == 10001
    assert {int(c, 16) for c in seen["caps"]} == {0}
    assert seen["edge"] == [], "la nube no ve la llave privada"
    assert seen["writable"] is False
    assert not [
        d for d in seen["devices"] if d.startswith(("can", "tty0", "ttyS", "ttyUSB", "i2c"))
    ]


def test_the_cloud_neither_resolves_names_nor_reaches_the_internet(compose: Compose) -> None:
    script = (
        "import json, socket\n"
        "def fails(call):\n"
        "    try: call()\n"
        "    except OSError: return True\n"
        "    return False\n"
        "print(json.dumps([fails(lambda: socket.gethostbyname('pypi.org')),"
        " fails(lambda: socket.create_connection(('1.1.1.1', 443), 3))]))"
    )
    assert json.loads(compose("exec", "--no-TTY", "cloud", "python", "-c", script).stdout) == [
        True,
        True,
    ]


def test_no_log_shows_a_key(compose: Compose) -> None:
    key = compose("run", "--rm", "--no-TTY", "--entrypoint", "cat", "edge", KEY).stdout.strip()
    assert len(key) == 43
    assert key not in compose("logs", "--no-color").stdout
