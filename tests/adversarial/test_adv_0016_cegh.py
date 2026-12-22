"""Tests rojos del adversario C, E, G y H del PR #16 (ADV-0016-50 en adelante).

Cada `xfail(strict=True)` falla hoy por el defecto que nombra; al corregirlo se quita la marca
sin tocar la aserción. El de ADV-0016-50 por la red real está en `tests/system/`.
"""

from __future__ import annotations

import gzip
import http.client
import importlib.util
import io
import json
import random
import re
import shutil
import socket
import sqlite3
import sys
import threading
import time
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from _support.cloud_server import Server, WallClock
from guardian_adapters.cloud import (
    BatchResponse,
    DeviceCredential,
    HttpCloudTransport,
    OutboundPort,
    TransportError,
    open_transport,
)
from guardian_adapters.sqlite_store import OutboxItem
from guardian_contracts import ContractViolation, load_scenario, validate_scenario
from guardian_edge import cli
from guardian_edge.runner import run_scenario
from guardian_edge.sync import SyncClient, SyncPolicy
from guardian_mock_cloud import server

ROOT = Path(__file__).resolve().parents[2]


def _module(path: str) -> ModuleType:
    name = f"adv0016_{Path(path).stem}"
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _transport(content: bytes, headers: dict[str, str] | None = None) -> HttpCloudTransport:
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=content, headers=headers)
        )
    )
    return HttpCloudTransport(
        "http://cloud", DeviceCredential(kb.EDGE, b"\x01" * 32), OutboundPort(client)
    )


@pytest.mark.xfail(strict=True, reason="ADV-0016-50: la red interna deja llegar al host")
def test_adv_50_the_internal_network_has_no_gateway_on_the_host() -> None:
    compose = yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text("utf-8"))
    options = compose["networks"]["internal"].get("driver_opts", {})
    assert options.get("com.docker.network.bridge.gateway_mode_ipv4") == "isolated"


@pytest.mark.xfail(strict=True, reason="ADV-0016-52: una nube que corta la conexión no se ve")
def test_adv_52_dast_reports_a_cloud_that_drops_the_connection() -> None:
    """Una nube que muere a mitad de una petición es peor que un 500 y el DAST sale verde."""
    dast = _module("tools/ci/dast.py")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()

        def crash() -> None:
            peer, _ = listener.accept()
            peer.recv(65536)
            peer.close()

        threading.Thread(target=crash, daemon=True).start()
        signer = dast.Signer(Ed25519PrivateKey.generate(), listener.getsockname()[1])
        threading.Thread(target=signer.serve_forever, daemon=True).start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", signer.server_address[1], timeout=10)
            conn.request("GET", kb.config_path())
            conn.getresponse().read()
            conn.close()
        finally:
            signer.shutdown()
            signer.server_close()
    # El resto del escaneo respondió bien: lo único malo es la conexión cortada.
    seen = signer.seen + Counter({(m, p, 200): 1 for m, p in dast.ROUTES})
    assert dast.problems([], seen) != []


@pytest.mark.xfail(strict=True, reason="ADV-0016-54: el E2E no ve que la nube perdió su base")
def test_adv_54_the_compose_e2e_notices_a_cloud_that_forgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El mismo test de `tests/system`, con un Compose de mentira cuyo `restart` borra la base."""
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    module = _module("tests/system/test_compose.py")
    creds = kit.default_creds()
    key = tmp_path / "device.key"
    key.write_text(kit.b64url(creds["a"].key.private_raw) + "\n", encoding="ascii")

    class Amnesiac:
        number = 0

        def edge(self, *args: str) -> SimpleNamespace:
            cloud = kit.Cloud(tmp_path / f"cloud-{self.number}", WallClock(), creds)
            out = io.StringIO()
            with Server(cloud.app) as base:
                argv = [{"http://cloud:8080": base, module.KEY: str(key)}.get(a, a) for a in args]
                code = cli.main([*argv, "--scenarios-dir", str(ROOT / "scenarios")], out)
            cloud.store.close()
            return SimpleNamespace(returncode=code, stdout=out.getvalue())

        def __call__(self, *args: str, **_: Any) -> None:
            if args[0] == "restart":
                shutil.rmtree(tmp_path / f"cloud-{self.number}")
                self.number += 1

    with pytest.raises(AssertionError):
        module.test_the_scenario_reaches_the_cloud_once(Amnesiac(), "S13")


class _OneItem:
    def outbox_batch(self, limit: int = 500, max_bytes: int = 1 << 20) -> list[OutboxItem]:
        del limit, max_bytes
        return [OutboxItem(1, UUID(kit.synth_uuid(1)), b"{}")]

    def mark_synced(self, event_ids: Sequence[Any]) -> None: ...

    def hold(self, event_id: Any, reason: str, code: str) -> None: ...


@pytest.mark.xfail(
    strict=True, raises=RecursionError, reason="ADV-0016-55: un 200 muy anidado tumba el cliente"
)
def test_adv_55_a_deeply_nested_ack_body_is_a_transport_error() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    client = SyncClient(_OneItem(), _transport(b"[" * 200_000), SyncPolicy(), random.Random(1))  # noqa: S311
    assert client.run_once(now).acks == ()


@pytest.mark.xfail(strict=True, reason="ADV-0016-56: la respuesta de la nube no tiene tope")
def test_adv_56_a_compressed_bomb_is_not_expanded_in_memory() -> None:
    bomb = gzip.compress(
        b'{"config_version":1,"max_schema_version":"1.2","x":"' + b"a" * 64_000_000 + b'"}'
    )
    assert len(bomb) < 100_000
    with pytest.raises(TransportError):
        _transport(bomb, {"Content-Encoding": "gzip"}).fetch_config()


@pytest.mark.xfail(strict=True, reason="ADV-0016-57: un 429 real se reintenta sin esperar")
def test_adv_57_a_real_retry_after_is_not_hammered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    cloud = kit.Cloud(tmp_path / "cloud", WallClock(), rate_capacity=5, rate_refill_per_s=1.0)
    limited = 0
    with (
        Server(cloud.app) as base,
        open_transport(
            base, DeviceCredential(kb.EDGE, cloud.creds["a"].key.private_raw)
        ) as transport,
    ):

        class Counting:
            def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
                nonlocal limited
                response = transport.send_batch(events)
                limited += response.status == 429
                return response

        scenario = load_scenario(ROOT / "scenarios" / "S01_normal_driving.json")
        started = time.monotonic()
        run_scenario(scenario, replays=1, cloud=Counting())
        elapsed = time.monotonic() - started
    cloud.store.close()
    # La nube pide esperar 1 s: quien le hace caso recibe como mucho un 429 por segundo.
    assert limited <= elapsed + 2


@pytest.mark.xfail(strict=True, reason="ADV-0016-58: la matriz cita un E2E que no lo ejerce")
def test_adv_58_the_e2e_cited_for_the_config_client_exercises_it() -> None:
    matrix = (ROOT / "docs" / "trazabilidad" / "MATRIZ.md").read_text("utf-8")
    (row,) = [line for line in matrix.splitlines() if line.startswith("| Cliente de configuraci")]
    cited = re.findall(r"`(tests/(?:e2e|system)/[^`]+)`", row)
    assert cited
    texts = [(ROOT / path).read_text("utf-8") for path in cited]
    assert any("ConfigClient" in t or "fetch_config" in t for t in texts)


@pytest.mark.xfail(strict=True, reason="ADV-0016-59: el registro acepta datos que no valen")
@pytest.mark.parametrize(
    "change",
    [
        # El punto identidad: R = identidad y S = 0 es una firma válida de cualquier mensaje.
        {"public_key": kit.b64url(b"\x01" + b"\x00" * 31)},
        {"public_key": "A" * 43},
        {"device_id": "../../ x"},
        {"tenant_id": "ACME\n"},
        {"authorized_device_ids": []},
    ],
    ids=["identity-key", "zero-key", "device-id", "tenant-id", "nothing-authorized"],
)
def test_adv_59_an_invalid_registry_does_not_start(tmp_path: Path, change: dict[str, Any]) -> None:
    entry = {
        "device_id": kb.EDGE,
        "tenant_id": "sim-tenant",
        "vehicle_id": kb.VEHICLE,
        "public_key": kit.b64url(kit.Key.generate().public_raw),
        "authorized_device_ids": [kb.EDGE],
        **change,
    }
    path = tmp_path / "registry.json"
    path.write_text(json.dumps([entry]), encoding="utf-8")
    with pytest.raises(ValueError, match=r"registro\[0\]"):
        server.read_registry(path)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="ADV-0016-60: el latido del PR A no aparece en `reported`",
)
def test_adv_60_a_heartbeat_kept_from_pr_a_is_reported(tmp_path: Path) -> None:
    """§7.2: `reported` es el latido de mayor `sequence`, o `null` si no hay. La base trae uno."""
    dump = ROOT / "tests" / "spec" / "fixtures" / "cloud_pr_a" / "cloud.sql"
    folder = tmp_path / "pr-a"
    folder.mkdir(mode=0o700)
    con = sqlite3.connect(folder / "cloud.db")
    con.executescript(dump.read_text("utf-8"))
    con.close()
    cloud = kit.Cloud(folder, kb.MovableClock())
    cloud.nonce = kit.NonceSource("adv-0016")
    kept = [e for e in cloud.store.events() if e.event_type == "device.heartbeat"]
    reported = kb.request(cloud, kb.status_path()).json()["reported"]
    cloud.store.close()
    assert len(kept) == 1
    assert reported is not None


@pytest.mark.xfail(strict=True, reason="ADV-0016-62: un escenario 1.0 puede traer `cloud`")
def test_adv_62_cloud_needs_scenario_version_1_1() -> None:
    data = kb.scenario_dict([(10, kb.IGNITION)], [kb.fault("offline", 0, 60)])
    validate_scenario(data)
    data["scenario_version"] = "1.0"
    with pytest.raises(ContractViolation):
        validate_scenario(data)
