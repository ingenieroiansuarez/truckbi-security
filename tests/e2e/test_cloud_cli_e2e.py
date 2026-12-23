"""L3/E2E del PR B del Sprint 4 sin contenedores: las llaves que genera `deploy/provision.py`,
la nube mock en su propio proceso (`uvicorn --factory`, como en la imagen) y la CLI instalada
corriendo S13 y S18 contra ella. Solo se mira lo observable desde fuera de cada proceso."""

from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from _support.cloud_server import WallClock

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def cloud(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    root = tmp_path_factory.mktemp("cloud-cli")
    edge, registry = root / "edge", root / "registry"
    for folder in (edge, registry):
        folder.mkdir(mode=0o700)
    script = (
        "import sys, pathlib; sys.path.insert(0, 'deploy'); import provision;"
        "sys.exit(provision.main(*map(pathlib.Path, sys.argv[1:])))"
    )
    out = subprocess.run(
        [sys.executable, "-c", script, str(edge), str(registry)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    key = (edge / "device.key").read_text("ascii").strip()
    assert key not in out.stdout + out.stderr
    assert key not in (registry / "registry.json").read_text("utf-8")
    assert (edge / "device.key").stat().st_mode & 0o777 == 0o400
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {
        **os.environ,
        "GUARDIAN_ENV": "simulation",
        "GUARDIAN_REGISTRY": str(registry / "registry.json"),
        "GUARDIAN_CLOUD_DB": str(root / "cloud.db"),
    }
    command = ["uvicorn", "--factory", "guardian_mock_cloud.server:app_from_env"]
    with (root / "server.log").open("wb") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", *command, "--port", str(port), "--no-server-header"],
            env=env,
            stdout=log,
            stderr=log,
        )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(200):
            try:
                assert httpx.get(base, timeout=1).status_code == 404
                break
            except httpx.TransportError:
                assert server.poll() is None, (root / "server.log").read_text()
                time.sleep(0.05)
        yield base, edge / "device.key"
    finally:
        server.send_signal(signal.SIGTERM)
        server.wait(timeout=10)


def _guardian(*args: str) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("guardian")
    command = [exe] if exe else [sys.executable, "-m", "guardian_edge"]
    return subprocess.run([*command, *args], capture_output=True, text=True, cwd=ROOT, check=False)


def _status(base: str, key_file: Path) -> dict[str, Any]:
    raw = base64.urlsafe_b64decode(key_file.read_text("ascii").strip() + "=")
    at, nonce, path = kit.fmt_ts(WallClock().now()), os.urandom(16).hex(), kb.status_path()
    message = kit.signing_string("GET", path, at, nonce, b"")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    headers = {
        kit.H_DEVICE: kb.EDGE,
        kit.H_TIMESTAMP: at,
        kit.H_NONCE: nonce,
        kit.H_SIGNATURE: kit.b64url(Ed25519PrivateKey.from_private_bytes(raw).sign(message)),
    }
    reply = httpx.get(base + path, headers=headers, timeout=10)
    assert reply.status_code == 200
    body: dict[str, Any] = reply.json()
    return body


@pytest.mark.parametrize(("scenario", "kind"), [("S13", "unauthorized_entry"), ("S18", "panic")])
def test_the_cli_syncs_the_scenario_and_the_vehicle_status_shows_it(
    cloud: tuple[str, Path], scenario: str, kind: str
) -> None:
    base, key_file = cloud
    where = ("--cloud-url", base, "--device-key", str(key_file))
    result = _guardian("scenario", "run", scenario, "--json", *where)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert (report["cloud"]["lost"], report["cloud"]["duplicated"]) == (0, 0)
    assert report["cloud"]["synced"] == len(report["journal"])
    (incident,) = report["incidents"]
    status = _status(base, key_file)
    assert {"incident_id": incident["incident_id"], "kind": kind}.items() <= next(
        i for i in status["incidents"] if i["incident_id"] == incident["incident_id"]
    ).items()
    assert status["connectivity"]["state"] == "UNKNOWN"


def test_provision_keeps_existing_keys(cloud: tuple[str, Path], tmp_path: Path) -> None:
    del cloud
    folders = [tmp_path / "a", tmp_path / "b"]
    for f in folders:
        f.mkdir()
    script = (
        "import sys, pathlib; sys.path.insert(0, 'deploy'); import provision;"
        "provision.main(*map(pathlib.Path, sys.argv[1:]))"
    )
    seen = []
    for _ in range(2):
        subprocess.run([sys.executable, "-c", script, *map(str, folders)], cwd=ROOT, check=True)
        seen.append([p.read_bytes() for f in folders for p in sorted(f.iterdir())])
    assert seen[0] == seen[1]
    assert len(seen[0]) == 2
