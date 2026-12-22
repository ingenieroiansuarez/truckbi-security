"""L2: `ConfigClient` sobre el journal en disco y por HTTP firmado contra la nube mock, y la nube
mock arrancada como en producción (`app_from_env`) con su registro y su base en disco
(SPRINT-04-PLAN §7.1 a §7.3 y §7.7)."""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from _support.cloud_server import Server, WallClock, keypair
from _support.cloud_spec_kit import b64url
from _support.events import make_event
from guardian_adapters.cloud import DeviceCredential, open_transport
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_edge.sync import ConfigClient, SyncClient, SyncPolicy
from guardian_mock_cloud import CloudStore, DeviceRecord, create_app
from guardian_mock_cloud.server import app_from_env

EDGE = "sim-edge-01"
BOOT = UUID("00000000-0000-4000-8000-0000000000b2")
POLICY = SyncPolicy()


def _rng() -> random.Random:
    return random.Random(5)  # noqa: S311 - determinista


def test_an_upgraded_cloud_releases_what_it_did_not_understand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La nube vieja (1.0) retiene un evento 1.1; al actualizarse, la configuración lo suelta y
    llega una sola vez, sin reiniciar el edge ni tocar el journal."""
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    private, public = keypair()
    record = DeviceRecord(
        EDGE, "sim-tenant", "sim-vehicle-01", public, frozenset({EDGE, "sim-device-01"})
    )
    events = [
        make_event(n, event_type="ignition.changed", payload={"ignition_on": True}) for n in (0, 1)
    ]
    events[1] = events[1].model_copy(update={"schema_version": "1.1"})
    with (
        SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as edge,
        CloudStore.open(tmp_path / "cloud.db") as cloud,
    ):
        edge.receive_many(events)
        while edge.process_inbox():
            pass
        states = []
        for version in ("1.0", "1.2"):
            app = create_app(
                registry=[record], store=cloud, clock=WallClock(), max_schema_version=version
            )
            with (
                Server(app) as base,
                open_transport(base, DeviceCredential(EDGE, private)) as transport,
            ):
                config = ConfigClient(edge, transport, POLICY, _rng()).run_once(datetime.now(UTC))
                assert (config.fetched, config.max_schema_version) == (True, version)
                SyncClient(edge, transport, POLICY, _rng()).run_once(datetime.now(UTC))
                states.append(edge.outbox_state())
        assert [(s.synced, s.held_version) for s in states] == [(1, 1), (2, 0)]
        assert sorted(e.event_id for e in cloud.events()) == sorted(e.event_id for e in events)
        assert [e.event for e in edge.journal_since()] == events


def test_the_server_from_the_environment_keeps_its_data_across_restarts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    private, public = keypair()
    registry = tmp_path / "registry.json"
    record = {
        "device_id": EDGE,
        "tenant_id": "sim-tenant",
        "vehicle_id": "sim-vehicle-01",
        "public_key": b64url(public),
        "authorized_device_ids": [EDGE, "sim-device-01"],
    }
    registry.write_text(json.dumps([record]), encoding="utf-8")
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    monkeypatch.setenv("GUARDIAN_REGISTRY", str(registry))
    monkeypatch.setenv("GUARDIAN_CLOUD_DB", str(tmp_path / "cloud.db"))
    raw = make_event(0, event_type="ignition.changed", payload={"ignition_on": True})
    data = raw.model_dump_json(exclude_none=True).encode()
    seen = []
    for _ in range(2):
        with (
            Server(app_from_env()) as base,
            open_transport(base, DeviceCredential(EDGE, private)) as transport,
        ):
            seen.append(transport.send_batch([data]).acks[0].status)
            assert httpx.get(f"{base}/v1/devices/{EDGE}/config", timeout=10).status_code == 401
    assert seen == ["accepted", "duplicate"]
