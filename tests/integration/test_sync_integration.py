"""L2: journal en disco → outbox → `SyncClient` → `HttpCloudTransport` (httpx real, firmado)
→ nube mock servida por uvicorn con su store SQLite en disco (SPRINT-04-PLAN §4.3 a §4.5)."""

from __future__ import annotations

import random
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from _support.cloud_server import Server, WallClock, keypair
from _support.events import make_event
from guardian_adapters.cloud import DeviceCredential, HttpCloudTransport, OutboundPort
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_edge.sync import SyncClient, SyncPolicy
from guardian_mock_cloud import CloudStore, DeviceRecord, create_app

EDGE = "sim-edge-01"
BOOT = UUID("00000000-0000-4000-8000-0000000000b1")


def _record(public: bytes) -> DeviceRecord:
    return DeviceRecord(
        EDGE, "sim-tenant", "sim-vehicle-01", public, frozenset({EDGE, "sim-device-01"})
    )


def _drain(base: str, private: bytes, store: SqliteEventStore, *, batch: int = 50) -> int:
    with httpx.Client(timeout=30) as client:
        transport = HttpCloudTransport(base, DeviceCredential(EDGE, private), OutboundPort(client))
        sync = SyncClient(store, transport, SyncPolicy(batch_limit=batch), random.Random(5))  # noqa: S311 - determinista
        sends = 0
        while store.outbox_state().pending:
            result = sync.run_once(datetime.now(UTC))
            assert not result.protocol_error
            sends += 1
            assert sends < 1000
        return sends


def _events(count: int, *, source: str = "teltonika") -> list[object]:
    return [
        make_event(
            n, event_type="ignition.changed", payload={"ignition_on": n % 2 == 0}, source=source
        )
        for n in range(count)
    ]


def test_offline_backlog_drains_in_bounded_batches_and_survives_a_cloud_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    private, public = keypair()
    cloud_db = tmp_path / "cloud" / "cloud.db"
    cloud_db.parent.mkdir()
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as edge:
        edge.receive_many(_events(300))
        while edge.process_inbox():
            pass
        with CloudStore.open(cloud_db) as cloud_store:
            app = create_app(registry=[_record(public)], store=cloud_store, clock=WallClock())
            # Una parte sube, y la nube se cae (el servidor se apaga).
            with Server(app) as base, httpx.Client(timeout=30) as client:
                transport = HttpCloudTransport(
                    base, DeviceCredential(EDGE, private), OutboundPort(client)
                )
                rng = random.Random(1)  # noqa: S311 - determinista
                SyncClient(edge, transport, SyncPolicy(batch_limit=40), rng).run_once(
                    datetime.now(UTC)
                )
            assert edge.outbox_state().synced == 40
        # Otra nube con el mismo store en disco.
        with CloudStore.open(cloud_db) as cloud_store:
            app = create_app(registry=[_record(public)], store=cloud_store, clock=WallClock())
            with Server(app) as base:
                sends = _drain(base, private, edge, batch=50)
            stored = [e.event_id for e in cloud_store.events()]
        state = edge.outbox_state()
    assert sends == 6  # 260 pendientes en lotes de 50
    assert (state.pending, state.synced) == (0, 300)
    assert len(stored) == len(set(stored)) == 300


def test_cloud_rejection_holds_the_event_and_the_rest_syncs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`source: simulation` en una nube de producción: `rejected`/`invalid` → `held_invalid`,
    que nunca se reintenta; el resto del lote queda `synced`."""
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    private, public = keypair()
    good = _events(3)
    bad = make_event(9, event_type="ignition.changed", payload={"ignition_on": True})
    with (
        SqliteEventStore.open(tmp_path / "edge.db", boot_id=BOOT) as edge,
        CloudStore.open(tmp_path / "cloud.db") as cloud_store,
    ):
        edge.receive_many([*good, bad])
        while edge.process_inbox():
            pass
        app = create_app(registry=[_record(public)], store=cloud_store, clock=WallClock())
        with Server(app) as base:
            _drain(base, private, edge)
            # Un segundo drenaje no manda nada: lo retenido no vuelve a salir.
            assert edge.outbox_batch() == []
        state = edge.outbox_state()
        assert (state.synced, state.held_invalid) == (3, 1)
        assert bad.event_id not in {e.event_id for e in cloud_store.events()}


def test_a_derived_whose_id_a_conflict_mark_holds_reaches_the_cloud_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V7-0013-01 en L2: una fuente planta un P0 en conflicto con el ``event_id`` del primer
    derivado de un pánico. El edge toma otro id, todo drena por HTTP y la nube recibe un solo
    ``incident.created`` del pánico."""
    from uuid import uuid5

    from guardian_domain.state import (
        ConnectivityState,
        Context,
        GuardianState,
        HealthState,
        PowerState,
        SecurityState,
    )
    from guardian_edge.projection import NS_DERIVED, EdgeIdentity, LiveProjection

    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    private, public = keypair()
    initial = GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    panic_payload = {"input_id": "panic-1", "mode": "silent"}
    with (
        SqliteEventStore.open(tmp_path / "edge.db", boot_id=BOOT) as edge,
        CloudStore.open(tmp_path / "cloud.db") as cloud_store,
    ):
        live = LiveProjection(
            edge, initial=initial, edge=EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE, BOOT)
        )
        edge.receive(make_event(0, source="teltonika"))
        edge.process_inbox()
        live.catch_up()
        panic = make_event(
            1, eid=0xA, event_type="panic.pressed", payload=panic_payload, source="sensor_board"
        )
        edge.receive(panic)
        planted = make_event(
            0, event_type="panic.pressed", payload=panic_payload, source="sensor_board"
        ).model_copy(update={"event_id": uuid5(NS_DERIVED, f"{panic.event_id}:0")})
        assert edge.receive(planted).status.value == "conflict"
        edge.process_inbox()
        live.catch_up()
        app = create_app(registry=[_record(public)], store=cloud_store, clock=WallClock())
        with Server(app) as base:
            _drain(base, private, edge)
        state = edge.outbox_state()
        created = [
            e
            for e in cloud_store.events()
            if e.event_type == "incident.created" and e.causation_id == panic.event_id
        ]
    assert (state.pending, state.held_invalid) == (0, 0)
    assert len(created) == 1
