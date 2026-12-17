"""Seguridad del PR A del Sprint 4 contra la nube mock servida por uvicorn (SPRINT-04-PLAN §4.6).

Cada ataque va por la red real, con peticiones hechas a mano: cruce de tenants, replay de una
petición firmada, firma de otro dispositivo, ``device_id`` de la ruta distinto, cuerpo enorme,
lote con un evento de otro vehículo y enumeración por las respuestas. Después de cada ataque
la nube no guardó nada ajeno y el dispositivo legítimo sigue subiendo.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from _support.cloud_server import Server, WallClock, keypair
from guardian_mock_cloud import CloudStore, DeviceRecord, create_app

A, B = "sim-edge-01", "sim-edge-02"


class Device:
    def __init__(self, device_id: str, tenant: str, vehicle: str, source: str) -> None:
        self.device_id, self.tenant, self.vehicle, self.source = device_id, tenant, vehicle, source
        self.private, self.public = keypair()
        self.n = 0

    def record(self) -> DeviceRecord:
        return DeviceRecord(
            device_id=self.device_id,
            tenant_id=self.tenant,
            vehicle_id=self.vehicle,
            public_key=self.public,
            authorized_device_ids=frozenset({self.device_id, self.source}),
        )

    def event(self, **override: Any) -> dict[str, Any]:
        self.n += 1
        event = {
            "schema_version": "1.0",
            "event_id": f"00000000-0000-4000-8000-{secrets.randbits(48):012x}",
            "tenant_id": self.tenant,
            "device_id": self.source,
            "vehicle_id": self.vehicle,
            "boot_id": "00000000-0000-4000-8000-00000000b001",
            "sequence": self.n,
            "occurred_at": "2026-01-01T00:00:00Z",
            "clock_uncertainty_ms": 0,
            "event_type": "ignition.changed",
            "source": "teltonika",
            "payload": {"ignition_on": True},
        }
        event.update(override)
        return event

    def headers(
        self, path: str, body: bytes, *, key: bytes | None = None, at: datetime | None = None
    ) -> dict[str, str]:
        timestamp = (at or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
        nonce = secrets.token_urlsafe(24)
        digest = hashlib.sha256(body).hexdigest()
        message = "\n".join(("GUARDIAN-REQ-V1", "POST", path, timestamp, nonce, digest))
        signer = Ed25519PrivateKey.from_private_bytes(key or self.private)
        signature = base64.urlsafe_b64encode(signer.sign(message.encode())).rstrip(b"=")
        return {
            "Content-Type": "application/json",
            "X-Guardian-Device": self.device_id,
            "X-Guardian-Timestamp": timestamp,
            "X-Guardian-Nonce": nonce,
            "X-Guardian-Signature": signature.decode(),
        }


def _body(events: list[dict[str, Any]]) -> bytes:
    return json.dumps({"events": events}, separators=(",", ":")).encode()


class Net:
    def __init__(self, base: str, store: CloudStore) -> None:
        self.base = base
        self.store = store
        self.client = httpx.Client(timeout=30)

    def post(
        self,
        device: Device,
        body: bytes,
        *,
        path_device: str | None = None,
        **sign: Any,
    ) -> httpx.Response:
        path = f"/v1/devices/{path_device or device.device_id}/events:batch"
        return self.client.post(
            self.base + path, headers=device.headers(path, body, **sign), content=body
        )

    def stored(self) -> list[str]:
        return [str(e.event_id) for e in self.store.events()]


@pytest.fixture
def devices() -> dict[str, Device]:
    return {
        "a": Device(A, "sim-tenant", "sim-vehicle-01", "sim-device-01"),
        "b": Device(B, "sim-tenant-b", "sim-vehicle-02", "sim-device-02"),
    }


@pytest.fixture
def net(
    tmp_path: Path, devices: dict[str, Device], monkeypatch: pytest.MonkeyPatch
) -> Iterator[Net]:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    with CloudStore.open(tmp_path / "cloud.db") as store:
        app = create_app(
            registry=[d.record() for d in devices.values()],
            store=store,
            clock=WallClock(),
            rate_capacity=10_000,
            rate_refill_per_s=1_000.0,
        )
        with Server(app) as base:
            n = Net(base, store)
            yield n
            n.client.close()


def _still_works(net: Net, device: Device) -> None:
    event = device.event()
    reply = net.post(device, _body([event]))
    assert reply.status_code == 200
    assert reply.json()["acks"][0]["status"] == "accepted"


def test_cross_tenant_write_is_403_and_stores_nothing(net: Net, devices: dict[str, Device]) -> None:
    a, b = devices["a"], devices["b"]
    forged = b.event(tenant_id=a.tenant, vehicle_id=a.vehicle, device_id=a.source)
    assert net.post(b, _body([forged])).status_code == 403
    assert net.post(b, _body([forged]), path_device=A).status_code == 403
    assert net.stored() == []
    _still_works(net, a)


def test_replay_of_a_signed_request_is_401(net: Net, devices: dict[str, Device]) -> None:
    a = devices["a"]
    body = _body([a.event()])
    path = f"/v1/devices/{A}/events:batch"
    headers = a.headers(path, body)
    first = net.client.post(net.base + path, headers=headers, content=body)
    again = net.client.post(net.base + path, headers=headers, content=body)
    assert (first.status_code, again.status_code) == (200, 401)
    assert len(net.stored()) == 1


def test_signature_of_another_device_is_401(net: Net, devices: dict[str, Device]) -> None:
    a, b = devices["a"], devices["b"]
    assert net.post(a, _body([a.event()]), key=b.private).status_code == 401
    assert net.stored() == []
    _still_works(net, a)


def test_route_device_of_another_device_is_403(net: Net, devices: dict[str, Device]) -> None:
    a = devices["a"]
    assert net.post(a, _body([a.event()]), path_device=B).status_code == 403
    assert net.stored() == []


def test_huge_body_is_413_before_authentication(net: Net, devices: dict[str, Device]) -> None:
    a = devices["a"]
    body = b'{"events":[' + json.dumps(a.event()).encode() + b"]" + b" " * (9 * 1024 * 1024) + b"}"
    reply = net.post(a, body, key=Ed25519PrivateKey.generate().private_bytes_raw())
    assert reply.status_code == 413
    assert net.stored() == []
    _still_works(net, a)


def test_batch_with_an_event_of_another_vehicle_is_403_whole(
    net: Net, devices: dict[str, Device]
) -> None:
    a = devices["a"]
    good, foreign = a.event(), a.event(vehicle_id="sim-vehicle-02")
    assert net.post(a, _body([good, foreign])).status_code == 403
    assert net.stored() == []


def test_failures_do_not_enumerate(net: Net, devices: dict[str, Device]) -> None:
    """401 y 403 son siempre el mismo cuerpo, sin nombrar datos ni el paso que falló."""
    a, b = devices["a"], devices["b"]
    stale = datetime.now(UTC) - timedelta(seconds=400)
    unauthorized = [
        net.post(a, _body([a.event()]), key=b.private),
        net.post(a, _body([a.event()]), at=stale),
    ]
    ghost = Device("sim-edge-99", "sim-tenant", "sim-vehicle-01", "sim-device-01")
    unauthorized.append(net.post(ghost, _body([ghost.event()])))
    forbidden = [
        net.post(a, _body([a.event(tenant_id=b.tenant)])),
        net.post(a, _body([a.event(device_id=b.source)])),
        net.post(a, _body([a.event()]), path_device=B),
    ]
    assert {r.status_code for r in unauthorized} == {401}
    assert {r.status_code for r in forbidden} == {403}
    assert len({r.content for r in unauthorized}) == 1
    assert len({r.content for r in forbidden}) == 1
    for reply in unauthorized + forbidden:
        for word in (b"sim-", b"tenant", b"nonce", b"signature", b"timestamp"):
            assert word not in reply.content


def test_simulation_source_is_rejected_by_a_production_cloud(
    net: Net, devices: dict[str, Device]
) -> None:
    a = devices["a"]
    reply = net.post(a, _body([a.event(source="simulation")]))
    assert reply.json()["acks"][0]["code"] == "invalid"
    assert net.stored() == []
