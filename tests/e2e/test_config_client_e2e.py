"""L3 del `ConfigClient` (SPRINT-04-PLAN §7.1; ADV-0016-58): el edge, con su journal en disco y su
llave, contra la nube mock en otro proceso que primero solo entiende 1.0 y luego se actualiza.

Ningún programa del repositorio usa todavía `ConfigClient`: lo conectará el ciclo de producción
del edge. Aquí corre como correría ahí, junto al `SyncClient`, sobre la misma base.
"""

from __future__ import annotations

import json
import os
import random
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx

from _support.cloud_server import keypair
from _support.cloud_spec_kit import b64url
from _support.events import make_event
from guardian_adapters.cloud import DeviceCredential, open_transport
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_edge.sync import ConfigClient, SyncClient, SyncPolicy

EDGE = "sim-edge-01"
# La nube se arranca con `app_from_env`; la versión máxima no es configurable desde fuera, así que
# el proceso "viejo" la fija antes de crear la aplicación, como haría un despliegue anterior.
_SERVE = """
import sys, uvicorn
from guardian_mock_cloud import server
real = server.create_app
version = sys.argv[2]
def create(**kwargs):
    return real(**{**kwargs, "max_schema_version": version})
server.create_app = create
uvicorn.run(server.app_from_env(), host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
"""


@contextmanager
def _cloud(root: Path, version: str) -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {
        **os.environ,
        "GUARDIAN_ENV": "simulation",
        "GUARDIAN_REGISTRY": str(root / "registry.json"),
        "GUARDIAN_CLOUD_DB": str(root / "cloud.db"),
    }
    server = subprocess.Popen([sys.executable, "-c", _SERVE, str(port), version], env=env)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(400):
            try:
                assert httpx.get(base, timeout=1).status_code == 404
                break
            except httpx.TransportError:
                assert server.poll() is None
                time.sleep(0.05)
        yield base
    finally:
        server.terminate()
        server.wait(timeout=10)


def test_the_edge_holds_what_an_old_cloud_cannot_read_and_sends_it_after_the_upgrade(
    tmp_path: Path,
) -> None:
    private, public = keypair()
    record = {
        "device_id": EDGE,
        "tenant_id": "sim-tenant",
        "vehicle_id": "sim-vehicle-01",
        "public_key": b64url(public),
        "authorized_device_ids": [EDGE, "sim-device-01"],
    }
    (tmp_path / "registry.json").write_text(json.dumps([record]), encoding="utf-8")
    old, new = (
        make_event(n, event_type="ignition.changed", payload={"ignition_on": True}) for n in (0, 1)
    )
    new = new.model_copy(update={"schema_version": "1.1"})
    boot = UUID("00000000-0000-4000-8000-0000000000b2")
    rng = random.Random(5)  # noqa: S311 - determinista
    states = []
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=boot) as store:
        store.receive_many([old, new])
        while store.process_inbox():
            pass
        for version in ("1.0", "1.2"):
            with (
                _cloud(tmp_path, version) as base,
                open_transport(base, DeviceCredential(EDGE, private)) as transport,
            ):
                now = datetime.now(UTC)
                config = ConfigClient(store, transport, SyncPolicy(), rng).run_once(now)
                assert (config.fetched, config.max_schema_version) == (True, version)
                SyncClient(store, transport, SyncPolicy(), rng).run_once(now)
                state = store.outbox_state()
                states.append((state.pending, state.synced, state.held_version))
    assert states == [(0, 1, 1), (0, 2, 0)]
