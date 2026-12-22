"""Adversario A, B, D y F del PR #16 (Sprint 4, PR B): la nube como sistema.

Cada `xfail(strict=True)` reproduce un hallazgo ADV-0016-NN que hoy falla. El de ADV-0016-01
pasa hoy: es el test que faltaba, porque sin él quitar el filtro de tenant de la vista de
incidentes no rompe nada. Sin Docker. Todo es sintético.
"""

from __future__ import annotations

import contextlib
import http.client
import importlib.util
import io
import json
import socket
import sqlite3
import sys
import threading
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from guardian_adapters.cloud import DeviceCredential, open_transport
from guardian_contracts import load_scenario
from guardian_edge import cli
from guardian_edge.runner import run_scenario
from guardian_mock_cloud import server

ROOT = Path(__file__).resolve().parents[2]
S13 = ROOT / "scenarios" / "S13_offline_72h_then_sync.json"


def _load(name: str, relative: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_adv_0016_01_same_vehicle_id_in_two_tenants_does_not_leak_incidents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mata el mutante que lee los incidentes solo por `vehicle_id`."""
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    creds = {
        "a": kit.Cred("sim-edge-01", "sim-tenant", "sim-vehicle-01", ("sim-device-01",)),
        "b": kit.Cred("sim-edge-02", "sim-tenant-b", "sim-vehicle-01", ("sim-device-02",)),
    }
    cloud = kit.Cloud(tmp_path / "c", kb.MovableClock(), creds)
    factory = kit.EventFactory(creds["a"])
    panic = factory.ev("panic.pressed")
    assert kb.statuses(cloud.send([panic, factory.incident([panic])])) == ["accepted"] * 2
    seen = {c: kb.request(cloud, kb.status_path(), cred=c).json()["incidents"] for c in creds}
    cloud.store.close()
    assert len(seen["a"]) == 1
    assert seen["b"] == [], "el tenant B ve el incidente del tenant A"


class _AmnesicCompose:
    """Doble del Compose de `tests/system`: la CLI real contra una nube que olvida todo cada vez
    que se reinicia."""

    def __init__(self, key: Path) -> None:
        self.key = key
        self.cloud = kb.FakeCloud()
        self.restarts = 0

    def __call__(self, *args: str, **_kwargs: Any) -> None:
        if args[0] == "restart":
            self.cloud = kb.FakeCloud()
            self.restarts += 1

    def edge(self, *args: str, **_kwargs: Any) -> SimpleNamespace:
        out = io.StringIO()
        fixed = [str(self.key) if a.startswith("/run/guardian/") else a for a in args]
        with contextlib.chdir(ROOT):
            cli.main([*fixed, "--replays", "1"], out)
        return SimpleNamespace(stdout=out.getvalue())


@pytest.mark.xfail(
    strict=True,
    raises=pytest.fail.Exception,
    reason="ADV-0016-02: el E2E de persistencia pasa con una nube que pierde su base al reiniciar",
)
def test_adv_0016_02_the_restart_e2e_notices_a_cloud_that_forgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    system = _load("_adv16_system", "tests/system/test_compose.py")
    key = tmp_path / "device.key"
    key.write_text("A" * 43, encoding="ascii")
    compose = _AmnesicCompose(key)

    @contextlib.contextmanager
    def fake(_url: str, _credential: DeviceCredential) -> Iterator[Any]:
        yield compose.cloud

    monkeypatch.setattr(cli, "open_transport", fake)
    with pytest.raises(AssertionError):
        system.test_the_scenario_reaches_the_cloud_once(compose, "S13")
    assert compose.restarts == 1


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0016-03: S13 da `duplicated: 0` contra una nube que aplica cada evento 3 veces",
)
def test_adv_0016_03_s13_fails_against_a_cloud_without_idempotency() -> None:
    cloud = kb.FakeCloud(honest=False)
    report = run_scenario(load_scenario(S13), cloud=cloud)
    assert cloud.accepted_more_than_once == len(report.journal)
    assert report.passed is False


@pytest.fixture
def hang_up_cloud() -> Iterator[int]:
    """Una nube que lee la petición y corta sin responder, como un proceso que se cae."""
    with socket.create_server(("127.0.0.1", 0)) as listener:

        def serve() -> None:
            with contextlib.suppress(OSError):
                while True:
                    conn, _ = listener.accept()
                    conn.recv(65536)
                    conn.close()

        threading.Thread(target=serve, daemon=True).start()
        yield listener.getsockname()[1]


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0016-04: el DAST no cuenta las peticiones que la nube corta sin responder",
)
def test_adv_0016_04_dast_fails_when_the_cloud_drops_a_request(hang_up_cloud: int) -> None:
    dast = _load("_adv16_dast", "tools/ci/dast.py")
    signer = dast.Signer(kit.Ed25519PrivateKey.generate(), hang_up_cloud)
    threading.Thread(target=signer.serve_forever, daemon=True).start()
    try:
        client = http.client.HTTPConnection("127.0.0.1", signer.server_address[1], timeout=10)
        client.request("GET", dast.ROUTES[1][1])
        client.getresponse().read()
        client.close()
    finally:
        signer.shutdown()
        signer.server_close()
    before = Counter({(method, path, 200): 1 for method, path in dast.ROUTES})
    assert dast.problems([], before + signer.seen) != []


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0016-05: la línea base de P4 es una sola corrida; no admite la regla de regresión",
)
def test_adv_0016_05_the_p4_baseline_supports_the_regression_rule() -> None:
    """QUALITY_GATES §0: mediana de 5 repeticiones e intervalo de confianza del 95 %."""
    path = ROOT / "perf" / "baselines" / "cloud-ingest-p4.json"
    baseline = json.loads(path.read_text("utf-8"))
    assert baseline.get("reps", 1) >= 5
    assert "ci95" in baseline


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0016-06: un corte entre las dos escrituras deja llave vieja y registro nuevo",
)
def test_adv_0016_06_provision_recovers_from_a_crash_between_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provision = _load("_adv16_provision", "deploy/provision.py")
    edge, cloud = tmp_path / "edge", tmp_path / "cloud"
    edge.mkdir()
    cloud.mkdir()
    provision.main(edge, cloud)
    (cloud / "registry.json").unlink()  # el volumen del registro se recreó
    write = provision._write

    def killed(path: Path, text: str) -> None:
        if path.name == "device.key":
            raise KeyboardInterrupt
        write(path, text)

    monkeypatch.setattr(provision, "_write", killed)
    with pytest.raises(KeyboardInterrupt):
        provision.main(edge, cloud)
    monkeypatch.setattr(provision, "_write", write)
    provision.main(edge, cloud)
    raw = kit.b64url_decode((edge / "device.key").read_text("ascii").strip())
    public = kit.Ed25519PrivateKey.from_private_bytes(raw).public_key().public_bytes_raw()
    (record,) = json.loads((cloud / "registry.json").read_text("utf-8"))
    assert record["public_key"] == kit.b64url(public)


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0016-07: tras actualizar una base del PR A, `reported` es null con un latido",
)
def test_adv_0016_07_reported_includes_the_heartbeats_already_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.2: `reported` es el latido de mayor `sequence` del dispositivo, o `null` si no hay."""
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    directory = tmp_path / "pr-a"
    directory.mkdir()
    dump = ROOT / "tests" / "spec" / "fixtures" / "cloud_pr_a" / "cloud.sql"
    with contextlib.closing(sqlite3.connect(directory / "cloud.db")) as conn:
        conn.executescript(dump.read_text("utf-8"))
    cloud = kit.Cloud(directory, kb.MovableClock())
    cloud.nonce = kit.NonceSource("adv-0016")
    beats = [e for e in cloud.store.events() if e.event_type == "device.heartbeat"]
    reported = kb.request(cloud, kb.status_path()).json()["reported"]
    cloud.store.close()
    assert [b.device_id for b in beats] == [kb.EDGE]
    assert reported is not None


@pytest.mark.xfail(
    strict=True,
    raises=pytest.fail.Exception,
    reason="ADV-0016-08: direcciones que no son http(s)://host[:puerto] pasan la validación",
)
@pytest.mark.parametrize(
    "url", ["http://h#", "http://h/#", "http://@h", "http://h:99999", "http://a..b"]
)
def test_adv_0016_08_open_transport_rejects_what_it_says_it_rejects(url: str) -> None:
    with (
        pytest.raises(ValueError, match="nube"),
        open_transport(url, DeviceCredential(kb.EDGE, bytes(32))),
    ):
        pass


@pytest.mark.xfail(
    strict=True,
    raises=pytest.fail.Exception,
    reason="ADV-0016-09: la nube arranca con un registro con el que ningún evento puede entrar",
)
@pytest.mark.parametrize(
    "change",
    [{"tenant_id": "Sim Tenant"}, {"authorized_device_ids": []}, {"vehicle_id": "a/b"}],
    ids=["tenant", "autorizados", "vehiculo"],
)
def test_adv_0016_09_an_unusable_registry_does_not_start(
    tmp_path: Path, change: dict[str, Any]
) -> None:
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
    with pytest.raises(ValueError, match="registro"):
        server.read_registry(path)
