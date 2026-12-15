"""L7 (G19), perfil P3 de QUALITY_GATES: 72 h sin conectividad y luego sincronización.

El backlog se arma al ritmo nominal más alto de QUALITY_GATES §3 (1 evento/s: un latido cada
30 s y el resto eventos de sensores), con el reloj virtual. Después el edge drena el outbox
por el camino de producción: `SyncClient`, `HttpCloudTransport` firmado, `OutboundPort` y la
app real de la nube mock (ASGI en proceso, sin red). Se exige 0 pérdidas y 0 duplicados en la
nube y se mide el drenaje (el umbral de 15 min es de la máquina de referencia, U-11).
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from _support.cloud_server import WallClock, keypair
from guardian_adapters.cloud import DeviceCredential, HttpCloudTransport, OutboundPort
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import validate_event
from guardian_edge.sync import SyncClient, SyncPolicy
from guardian_mock_cloud import CloudStore, DeviceRecord, create_app

HOURS = 72
RATE_PER_S = 1
EDGE = "sim-edge-01"
BOOT = "00000000-0000-4000-8000-0000000000b3"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
DRAIN_LIMIT_S = 15 * 60


class InProcess(httpx.BaseTransport):
    """`httpx.Client` síncrono sobre la app ASGI: mismo código que por la red."""

    def __init__(self, app: Any) -> None:
        self._asgi = httpx.ASGITransport(app=app)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        async def run() -> httpx.Response:
            response = await self._asgi.handle_async_request(request)
            content = await response.aread()
            return httpx.Response(response.status_code, headers=response.headers, content=content)

        return asyncio.run(run())


def _event(n: int) -> Any:
    at = T0 + timedelta(seconds=n / RATE_PER_S)
    base = {
        "schema_version": "1.0",
        "event_id": f"00000000-0000-4000-8000-{n:012x}",
        "tenant_id": "sim-tenant",
        "vehicle_id": "sim-vehicle-01",
        "boot_id": BOOT,
        "sequence": n,
        "occurred_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "clock_uncertainty_ms": 0,
    }
    if n % 30 == 0:
        payload = {
            "uptime_s": n,
            "security_state": "NORMAL",
            "connectivity_state": "OFFLINE",
            "power_state": "MAIN",
            "health_state": "HEALTHY",
            "config_version": 1,
            "outbox_backlog": n,
        }
        return validate_event(
            {
                **base,
                "device_id": EDGE,
                "event_type": "device.heartbeat",
                "source": "edge",
                "payload": payload,
            }
        )
    return validate_event(
        {
            **base,
            "device_id": "sim-device-01",
            "event_type": "ignition.changed",
            "source": "teltonika",
            "payload": {"ignition_on": n % 2 == 0},
        }
    )


def test_p3_72h_offline_backlog_drains_without_loss_or_duplicates(tmp_path: Path) -> None:
    total = HOURS * 3600 * RATE_PER_S
    private, public = keypair()
    record = DeviceRecord(
        EDGE, "sim-tenant", "sim-vehicle-01", public, frozenset({EDGE, "sim-device-01"})
    )
    with (
        SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=UUID(BOOT)) as edge,
        CloudStore.open(tmp_path / "cloud.db") as cloud_store,
    ):
        started = time.perf_counter()
        for low in range(0, total, 5_000):
            edge.receive_many([_event(n) for n in range(low, min(total, low + 5_000))])
            while edge.process_inbox():
                pass
        build_s = time.perf_counter() - started
        assert edge.outbox_state().pending == total
        app = create_app(
            registry=[record],
            store=cloud_store,
            clock=WallClock(),
            rate_capacity=1_000_000,
            rate_refill_per_s=1_000_000.0,
        )
        with httpx.Client(transport=InProcess(app), base_url="https://cloud.test") as client:
            transport = HttpCloudTransport(
                "https://cloud.test", DeviceCredential(EDGE, private), OutboundPort(client)
            )
            sync = SyncClient(edge, transport, SyncPolicy(), random.Random(3))  # noqa: S311 - determinista
            started = time.perf_counter()
            batches = 0
            # Se corta al pasar el umbral para fallar con la medida y no por el timeout del
            # job (ADV-0013-CI-06); el umbral no cambia.
            while edge.outbox_state().pending and time.perf_counter() - started <= DRAIN_LIMIT_S:
                result = sync.run_once(datetime.now(UTC))
                assert not result.protocol_error
                assert not result.sync_unauthorized
                batches += 1
            drain_s = time.perf_counter() - started
            assert drain_s <= DRAIN_LIMIT_S, (
                f"drenaje de {drain_s:.0f} s > {DRAIN_LIMIT_S} s con "
                f"{edge.outbox_state().pending} eventos pendientes"
            )
        state = edge.outbox_state()
        stored = [e.event_id for e in cloud_store.events()]
    assert (state.pending, state.synced, state.held_invalid, state.held_version) == (0, total, 0, 0)
    assert len(stored) == total, "0 pérdidas"
    assert len(set(stored)) == total, "0 duplicados"
    assert drain_s <= DRAIN_LIMIT_S
    print(  # la medida queda en la salida de CI (G19)
        json.dumps(
            {
                "profile": "P3",
                "events": total,
                "batches": batches,
                "build_s": round(build_s, 1),
                "drain_s": round(drain_s, 1),
                "drain_events_per_s": round(total / drain_s),
            }
        )
    )
