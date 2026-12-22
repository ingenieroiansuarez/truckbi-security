"""Verificador A del PR #16: ADV-0016-01 a -11 sobre 969d5cd.

El `xfail(strict=True)` reproduce V-0016-01, que hoy falla. Los demás pasan hoy: son los tests que
faltaban, porque sin ellos los mutantes de V-0016-02 y V-0016-03 quedan vivos. Todo es sintético.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import sqlite3
from pathlib import Path
from types import ModuleType

import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from guardian_adapters.cloud import DeviceCredential, open_transport
from guardian_mock_cloud import CloudStore

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.xfail(
    strict=True,
    raises=pytest.fail.Exception,
    reason="V-0016-01: `re.IGNORECASE` sin `re.ASCII` acepta la s larga (U+017F) en el esquema",
)
def test_v_0016_01_the_scheme_is_plain_ascii() -> None:
    """`beaf7ae` la rechazaba. Ahora abre y cada envío termina en `RouteDenied`: un error de uso
    vuelve a informarse como eventos perdidos (ADV-0016-08)."""
    with (
        pytest.raises(ValueError, match="nube"),
        open_transport("http\u017f://cloud.test", DeviceCredential(kb.EDGE, bytes(32))),
    ):
        pass


def test_v_0016_02_the_backfill_keeps_the_last_heartbeat_without_an_arrival_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mata los mutantes `min(sequence)` y "hora inventada" de `_BACKFILL`."""
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    directory = tmp_path / "c"
    directory.mkdir(mode=0o700)
    cloud = kit.Cloud(directory, kb.MovableClock())
    events = kit.EventFactory(cloud.creds["a"])
    beats = [events.ev("device.heartbeat") for _ in range(3)]
    assert kb.statuses(cloud.send(beats)) == ["accepted"] * 3
    cloud.store.close()
    with contextlib.closing(sqlite3.connect(directory / "cloud.db")) as conn:
        conn.execute("DROP TABLE heartbeats")  # como la dejaría el PR A
        conn.commit()
    cred = cloud.creds["a"]
    with CloudStore.open(directory / "cloud.db") as store:
        view = store.vehicle_view(cred.tenant_id, cred.vehicle_id, cred.device_id)
    assert view.reported is not None
    assert str(view.reported.event_id) == beats[-1]["event_id"]
    assert view.last_heartbeat_at is None, "nadie sabe cuándo llegó: sigue UNKNOWN"


def _provision() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "_verif16_provision", ROOT / "deploy/provision.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_v_0016_03_provision_replaces_a_key_and_a_registry_that_are_not_a_pair(
    tmp_path: Path,
) -> None:
    """Mata el mutante que vuelve a mirar solo si los dos archivos existen."""
    provision = _provision()
    for name in ("one", "two"):
        for part in ("edge", "cloud"):
            (tmp_path / name / part).mkdir(parents=True)
        provision.main(tmp_path / name / "edge", tmp_path / name / "cloud")
    edge, cloud = tmp_path / "one" / "edge", tmp_path / "two" / "cloud"
    provision.main(edge, cloud)
    raw = kit.b64url_decode((edge / "device.key").read_text("ascii").strip())
    public = kit.Ed25519PrivateKey.from_private_bytes(raw).public_key().public_bytes_raw()
    (record,) = json.loads((cloud / "registry.json").read_text("utf-8"))
    assert record["public_key"] == kit.b64url(public)
