"""Seguridad del PR B del Sprint 4: las dos lecturas nuevas y la configuración sin firma.

Por la red real (uvicorn): cruce de tenants y de vehículos, replay de una lectura, firma
trasladada de una ruta a otra, y una nube hostil que anuncia cualquier configuración.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from _support.cloud_server import Server, WallClock
from _support.events import make_event
from guardian_adapters.cloud import DeviceCredential, open_transport
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_edge.sync import CONFIG_INTERVAL_S, ConfigClient, SyncPolicy

BOOT = UUID("00000000-0000-4000-8000-0000000000b3")


@pytest.fixture
def cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, kit.Cloud]]:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    made = kit.Cloud(tmp_path / "cloud", WallClock())
    with Server(made.app) as base:
        yield base, made
    made.store.close()


def _signed(cloud: kit.Cloud, path: str, *, cred: str = "a", method: str = "GET") -> dict[str, str]:
    c = cloud.creds[cred]
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    nonce = cloud.nonce()
    message = kit.signing_string(method, path, at, nonce, b"")
    return {
        kit.H_DEVICE: c.device_id,
        kit.H_TIMESTAMP: at,
        kit.H_NONCE: nonce,
        kit.H_SIGNATURE: c.key.sign(message),
    }


def test_no_credential_reads_another_vehicle(cloud: tuple[str, kit.Cloud]) -> None:
    base, made = cloud
    bodies = set()
    for cred, own in made.creds.items():
        for other in {c.vehicle_id for c in made.creds.values()} | {"sim-vehicle-99"}:
            path = kb.status_path(other)
            reply = httpx.get(base + path, headers=_signed(made, path, cred=cred), timeout=10)
            assert reply.status_code == (200 if other == own.vehicle_id else 403), (cred, other)
            if other != own.vehicle_id:
                bodies.add(reply.content)
    assert len(bodies) == 1, "el 403 no dice si el vehículo existe"


def test_a_read_cannot_be_replayed_or_moved_to_another_route(cloud: tuple[str, kit.Cloud]) -> None:
    base, made = cloud
    headers = _signed(made, kb.status_path())
    assert httpx.get(base + kb.config_path(), headers=headers, timeout=10).status_code == 401
    assert httpx.get(base + kb.status_path(), headers=headers, timeout=10).status_code == 200
    assert httpx.get(base + kb.status_path(), headers=headers, timeout=10).status_code == 401


@pytest.mark.parametrize(
    "path",
    [
        "/v1/vehicles/sim-vehicle-01/guardian/status/",
        "/v1/vehicles/sim-vehicle-01/guardian/status/../status",
        "/v1/vehicles/sim-vehicle-02%2Fguardian%2Fstatus",
        "/v1/vehicles/sim-vehicle-02%00/guardian/status",
        "/docs",
        "/openapi.json",
    ],
)
def test_odd_paths_reveal_nothing(cloud: tuple[str, kit.Cloud], path: str) -> None:
    base, made = cloud
    reply = httpx.get(base + path, headers=_signed(made, path), timeout=10)
    assert reply.status_code in {401, 403, 404}
    assert "location" not in reply.headers
    assert b"incidents" not in reply.content


@pytest.mark.parametrize(
    "body",
    [
        {"config_version": 2**62, "max_schema_version": "1.999"},
        {
            "config_version": 1,
            "max_schema_version": "1.2",
            "evidence_window_s": 0,
            "maintenance_window": True,
            "disabled_rules": ["R-001", "R-002"],
        },
    ],
)
def test_a_hostile_config_only_releases_held_events(tmp_path: Path, body: dict[str, Any]) -> None:
    """T23: la configuración todavía no va firmada. Quien la falsifique logra, como mucho, que
    el edge reenvíe lo que esperaba una versión: ni un evento, ni una regla, ni una ventana."""

    async def hostile(scope: Any, receive: Any, send: Any) -> None:
        del scope, receive
        content = httpx.Response(200, json=body).content
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": content})

    event = make_event(0, event_type="ignition.changed", payload={"ignition_on": True})
    with SqliteEventStore.open(tmp_path / "journal.db", boot_id=BOOT) as store:
        store.receive_many([event])
        while store.process_inbox():
            pass
        store.hold(event.event_id, "schema", "unsupported_version")
        journal = list(store.journal_since())
        with (
            Server(hostile) as base,
            open_transport(base, DeviceCredential(kb.EDGE, bytes(32))) as transport,
        ):
            now = datetime.now(UTC)
            rng = random.Random(1)  # noqa: S311 - determinista
            result = ConfigClient(store, transport, SyncPolicy(), rng).run_once(now)
        assert result.fetched is True
        assert (result.next_attempt_at - now).total_seconds() == CONFIG_INTERVAL_S
        assert list(store.journal_since()) == journal
        assert store.inbox_pending() == 0
        assert list(store.anomalies()) == []
        state = store.outbox_state()
        assert (state.pending, state.held_version) == (1, 0)
