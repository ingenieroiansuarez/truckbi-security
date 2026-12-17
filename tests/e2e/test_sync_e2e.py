"""E2E del PR A del Sprint 4: el journal de cada escenario sube por la red real (uvicorn en
127.0.0.1) a la nube mock, firmado (ADR-0018) y por el puerto de salida.

Comprueba de punta a punta:

- INV-05: la nube termina con exactamente una copia de cada evento del journal, y el outbox
  queda todo ``synced``; un segundo cliente que reenvía recibe ``duplicate``.
- INV-01 b: en todos los escenarios, cada petición que sale es
  ``POST /v1/devices/{id}/events:batch`` (se registra lo que httpx manda de verdad).
"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from _support.cloud_server import Server, WallClock, keypair
from guardian_adapters.cloud import (
    DeviceCredential,
    HttpCloudTransport,
    OutboundPort,
)
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import GuardianEvent, load_scenario, serialize_event
from guardian_edge.runner import run_scenario
from guardian_edge.sync import SyncClient, SyncPolicy
from guardian_mock_cloud import CloudStore, DeviceRecord, create_app

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = sorted((ROOT / "scenarios").glob("S*.json"))
EDGE = "sim-edge-01"
BOOT = UUID("00000000-0000-4000-8000-00000000e2e0")


@pytest.fixture(scope="module")
def journals() -> dict[str, tuple[GuardianEvent, ...]]:
    out = {}
    for path in SCENARIOS:
        report = run_scenario(load_scenario(path), replays=1)
        out[path.stem] = report.journal
    return out


def _sync(base_url: str, private: bytes, store: SqliteEventStore, sent: list[str]) -> None:
    def record(request: httpx.Request) -> None:
        sent.append(f"{request.method} {request.url.raw_path.decode('ascii')}")

    with httpx.Client(event_hooks={"request": [record]}, timeout=10) as client:
        transport = HttpCloudTransport(
            base_url, DeviceCredential(EDGE, private), OutboundPort(client)
        )
        sync = SyncClient(store, transport, SyncPolicy(batch_limit=7), random.Random(3))  # noqa: S311 - rng determinista
        for _ in range(500):
            if store.outbox_state().pending == 0:
                return
            result = sync.run_once(datetime.now(UTC))
            assert not result.sync_unauthorized
            assert not result.protocol_error
        raise AssertionError("el outbox no se drenó")


@pytest.mark.parametrize("scenario", [p.stem for p in SCENARIOS])
def test_every_scenario_journal_reaches_the_cloud_once_through_the_allow_list(
    scenario: str,
    journals: dict[str, tuple[GuardianEvent, ...]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    journal = journals[scenario]
    assert journal, "cada escenario deja eventos en el journal"
    private, public = keypair()
    (tenant,) = {e.tenant_id for e in journal}
    (vehicle,) = {e.vehicle_id for e in journal}
    record = DeviceRecord(
        device_id=EDGE,
        tenant_id=tenant,
        vehicle_id=vehicle,
        public_key=public,
        authorized_device_ids=frozenset({EDGE, *(e.device_id for e in journal)}),
    )
    sent: list[str] = []
    with CloudStore.open(tmp_path / "cloud.db") as cloud_store:
        app = create_app(registry=[record], store=cloud_store, clock=WallClock())
        with (
            Server(app) as base_url,
            SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as edge,
        ):
            edge.receive_many(list(journal))
            while edge.process_inbox():
                pass
            expected = [str(e.event.event_id) for e in edge.journal_since()]
            _sync(base_url, private, edge, sent)
            state = edge.outbox_state()
            assert (state.pending, state.held_invalid, state.held_version) == (0, 0, 0)
            assert state.synced == len(expected)
            # Un edge reiniciado que reenvía todo recibe duplicate (INV-05).
            with httpx.Client(timeout=10) as client:
                transport = HttpCloudTransport(
                    base_url, DeviceCredential(EDGE, private), OutboundPort(client)
                )
                raws = [serialize_event(e.event) for e in edge.journal_since()]
                reply = transport.send_batch(raws[:500])
            assert reply.status == 200
            assert {a.status for a in reply.acks} == {"duplicate"}
        stored = [str(e.event_id) for e in cloud_store.events()]
    assert sorted(stored) == sorted(expected)
    assert len(stored) == len(set(stored))
    assert sent
    path = f"/v1/devices/{EDGE}/events:batch"
    assert set(sent) == {f"POST {path}"}, "INV-01 b: solo sale el lote de eventos"
