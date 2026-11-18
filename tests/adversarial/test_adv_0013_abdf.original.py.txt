"""Pruebas adversariales del PR #13 (Sprint 4, PR A), enfoques A, B, D y F.

Cada test describe el comportamiento que exige la documentación citada (SPRINT-04-PLAN,
PROTOCOLO_EVENTOS §3, ADR-0012, ADR-0018) y falla contra la implementación revisada. Están
marcados ``xfail(strict=True)`` para que la suite siga en verde mientras el hallazgo esté
abierto y avise (XPASS -> falla) cuando se corrija.

Todo es sintético: identificadores ``sim-*``, UUID con ceros y llaves generadas en la corrida.
"""

from __future__ import annotations

import json
import random
import sqlite3
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from _support.cloud_server import Server, WallClock, keypair
from _support.events import BOOT, make_event
from guardian_adapters.cloud import (
    BatchResponse,
    DeviceCredential,
    HttpCloudTransport,
    OutboundPort,
)
from guardian_adapters.sqlite_store import (
    JournalCorrupted,
    OutboxItem,
    ReceiptStatus,
    SqliteEventStore,
)
from guardian_contracts import GuardianEvent, serialize_event, validate_event
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge.projection import EdgeIdentity, LiveProjection, format_utc
from guardian_edge.sync import SyncClient, SyncPolicy
from guardian_mock_cloud import CloudStore, DeviceRecord, create_app

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE_ID = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_ID, BOOT)
PANIC = {"input_id": "panic-1", "mode": "silent"}


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _at(event: GuardianEvent, seconds: float) -> GuardianEvent:
    return event.model_copy(update={"occurred_at": format_utc(T0 + timedelta(seconds=seconds))})


def _record(public: bytes, *extra: str) -> DeviceRecord:
    return DeviceRecord(
        EDGE_ID,
        "sim-tenant",
        "sim-vehicle-01",
        public,
        frozenset({EDGE_ID, "sim-device-01", *extra}),
    )


def _drain(base: str, private: bytes, store: SqliteEventStore) -> None:
    with httpx.Client(timeout=30) as client:
        transport = HttpCloudTransport(
            base, DeviceCredential(EDGE_ID, private), OutboundPort(client)
        )
        sync = SyncClient(store, transport, SyncPolicy(), random.Random(7))  # noqa: S311 - determinista
        for _ in range(50):
            if not store.outbox_state().pending:
                return
            sync.run_once(datetime.now(UTC))


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------- ADV-0013-01


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-01: el incidente de un pánico en conflicto cita una fuente que nunca "
    "entra al outbox; la nube lo rechaza missing_source y queda held_invalid para siempre",
)
def test_adv_0013_01_conflict_panic_incident_reaches_the_cloud(
    store: SqliteEventStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")  # las fuentes sintéticas son simulation
    # Secuencia 0 del botón ya usada por otro evento; el pánico reusa la secuencia: CONFLICT.
    first = _at(
        make_event(0, eid=1, event_type="ignition.changed", payload={"ignition_on": True}), 1
    )
    panic = _at(make_event(0, eid=2, event_type="panic.pressed", payload=PANIC), 2)
    assert [r.status for r in store.receive_many([first])] == [ReceiptStatus.ACCEPTED]
    store.process_inbox()
    assert [r.status for r in store.receive_many([panic])] == [ReceiptStatus.CONFLICT]
    store.process_inbox()
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    live.catch_up()
    # El reducer aplica el pánico en conflicto como pánico (decisión de ian, 2026-11-17).
    assert live.state.security is SecurityState.INCIDENT
    incident_rows = [
        e.event for e in store.journal_since() if e.event.event_type == "incident.created"
    ]
    assert len(incident_rows) == 1
    sources = incident_rows[0].payload["source_event_ids"]
    assert list(sources) == [str(panic.event_id)]
    # La fuente no está en el journal: nunca entra al outbox ni llega a la nube.
    assert panic.event_id not in {e.event.event_id for e in store.journal_since()}

    private, public = keypair()
    with CloudStore.open(tmp_path / "cloud.db") as cloud_store:
        app = create_app(registry=[_record(public)], store=cloud_store, clock=WallClock())
        with Server(app) as base:
            _drain(base, private, store)
        stored = {e.event_type for e in cloud_store.events()}
    state = store.outbox_state()
    with sqlite3.connect(tmp_path / "edge" / "journal.db") as con:
        held = con.execute("SELECT reason FROM outbox WHERE state = 'held_invalid'").fetchall()
    # Lo que exige el objetivo del sprint ("los incidentes llegan a la nube una y solo una vez")
    # y PROTOCOLO §3.5 (`invalid` solo para lo que de verdad no vale).
    assert state.held_invalid == 0, held
    assert "incident.created" in stored


# ---------------------------------------------------------------- ADV-0013-02


def _door(sequence: int, eid: int, version: str) -> GuardianEvent:
    data = json.loads(
        serialize_event(
            make_event(
                sequence,
                eid=eid,
                event_type="door.opened",
                payload={"door": "driver", "sensor_id": "door-driver"},
                source="sensor_board",
            )
        )
    )
    data["schema_version"] = version
    return validate_event(data)


def _incident(sequence: int, eid: int, source: UUID) -> GuardianEvent:
    return validate_event(
        {
            "schema_version": "1.2",
            "event_id": f"00000000-0000-4000-8000-{eid:012x}",
            "tenant_id": "sim-tenant",
            "device_id": EDGE_ID,
            "vehicle_id": "sim-vehicle-01",
            "boot_id": str(BOOT),
            "sequence": sequence,
            "occurred_at": "2026-01-01T00:00:01Z",
            "clock_uncertainty_ms": 0,
            "event_type": "incident.created",
            "source": "edge",
            "causation_id": str(source),
            "payload": {
                "incident_id": "00000000-0000-4000-8000-00000000ccc1",
                "kind": "unauthorized_entry",
                "severity": "high",
                "status": "open",
                "security_state": "ALERT",
                "rule_id": "R-004",
                "rule_version": 1,
                "source_event_ids": [str(source)],
            },
        }
    )


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-02: una fuente held_version deja a su incidente held_invalid "
    "(missing_source) para siempre; release_version no lo recupera",
)
def test_adv_0013_02_held_version_source_does_not_lose_its_incident(
    store: SqliteEventStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    # El edge acepta un 1.3 de una fuente más nueva (ADR-0008); la nube anuncia 1.2.
    door = _door(0, 0xD1, "1.3")
    incident = _incident(0, 0x1C1, door.event_id)
    store.receive_many([door, incident])
    store.process_inbox()
    private, public = keypair()
    with CloudStore.open(tmp_path / "cloud.db") as cloud_store:
        app = create_app(
            registry=[_record(public)],
            store=cloud_store,
            clock=WallClock(),
            max_schema_version="1.2",
        )
        with Server(app) as base:
            _drain(base, private, store)
        first = store.outbox_state()
        assert first.held_version == 1  # la puerta: "no se pierde" (PROTOCOLO §3.5)
        # La nube anuncia 1.3 (PR B): la puerta vuelve a pending y sube.
        store.release_version("1.3")
        app = create_app(
            registry=[_record(public)],
            store=cloud_store,
            clock=WallClock(),
            max_schema_version="1.3",
        )
        with Server(app) as base:
            _drain(base, private, store)
        stored = {e.event_id for e in cloud_store.events()}
    assert door.event_id in stored
    # El incidente tendría que llegar también: su fuente ya está en la nube.
    assert incident.event_id in stored
    assert store.outbox_state().held_invalid == 0


# ---------------------------------------------------------------- ADV-0013-03


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-03: una fila corrupta en el journal bloquea todo el outbox; los "
    "eventos válidos, incluidos los P0 posteriores, nunca vuelven a salir",
)
def test_adv_0013_03_one_corrupt_row_does_not_block_the_outbox(
    store: SqliteEventStore, tmp_path: Path
) -> None:
    events = [
        _at(make_event(n, event_type="ignition.changed", payload={"ignition_on": True}), n)
        for n in range(3)
    ]
    panic = _at(make_event(3, eid=99, event_type="panic.pressed", payload=PANIC), 10)
    store.receive_many([*events, panic])
    store.process_inbox()
    with sqlite3.connect(tmp_path / "edge" / "journal.db") as con:
        con.execute(
            "UPDATE journal SET raw_sha256 = ? WHERE event_id = ?",
            ("0" * 64, str(events[0].event_id)),
        )
    # Lo esperable: la fila dañada queda retenida (como `held_invalid`) y el resto sale.
    try:
        batch = store.outbox_batch()
    except JournalCorrupted:
        batch = []
    assert panic.event_id in {item.event_id for item in batch}


# ---------------------------------------------------------------- ADV-0013-04


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-04: mark_synced pasa un held_invalid a synced y lo saca de revisión humana",
)
def test_adv_0013_04_mark_synced_does_not_clear_held_invalid(store: SqliteEventStore) -> None:
    event = make_event(0, event_type="ignition.changed", payload={"ignition_on": True})
    store.receive(event)
    store.process_inbox()
    store.hold(event.event_id, "contract", "invalid")
    assert store.outbox_state().held_invalid == 1
    # Un ACK tardío (otra instancia del cliente, una respuesta reordenada) no lo libera.
    store.mark_synced([event.event_id])
    assert store.outbox_state().held_invalid == 1


# ---------------------------------------------------------------- ADV-0013-05


class _FakeOutbox:
    def __init__(self) -> None:
        self.items = [OutboxItem(1, UUID(int=1), b"{}")]

    def outbox_batch(self, limit: int = 500, max_bytes: int = 1) -> list[OutboxItem]:
        del limit, max_bytes
        return list(self.items)

    def mark_synced(self, event_ids: Sequence[UUID]) -> None:
        del event_ids

    def hold(self, event_id: UUID, reason: str, code: str) -> None:
        del event_id, reason, code


class _CountingCloud:
    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.calls = 0

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        del events
        self.calls += 1
        return BatchResponse(self.statuses.pop(0))


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-05: tras corregirse un reloj adelantado (el 401 de ADR-0018), "
    "next_attempt_at queda en el futuro viejo y el cliente no reintenta en años",
)
def test_adv_0013_05_clock_correction_does_not_stall_sync() -> None:
    cloud = _CountingCloud(401, 500)
    sync = SyncClient(_FakeOutbox(), cloud, SyncPolicy(), random.Random(1))  # noqa: S311 - determinista
    skewed = datetime(2030, 1, 1, tzinfo=UTC)  # RTC adelantado al arrancar: la nube da 401
    first = sync.run_once(skewed)
    assert first.sync_unauthorized
    # El GNSS o el NTP corrige el reloj a la hora real. Pasa más que max_backoff_s (900 s).
    sync.run_once(datetime(2026, 1, 1, 1, 0, tzinfo=UTC))
    assert cloud.calls == 2, "el cliente nunca debería esperar más que max_backoff_s"


# ---------------------------------------------------------------- ADV-0013-06


def _heartbeat(sequence: int) -> GuardianEvent:
    return validate_event(
        {
            "schema_version": "1.0",
            "event_id": f"00000000-0000-4000-8000-{0xBEA7_0000 + sequence:012x}",
            "tenant_id": "sim-tenant",
            "device_id": EDGE_ID,
            "vehicle_id": "sim-vehicle-01",
            "boot_id": str(BOOT),
            "sequence": sequence,
            "occurred_at": format_utc(T0 + timedelta(seconds=30 * sequence)),
            "clock_uncertainty_ms": 0,
            "event_type": "device.heartbeat",
            "source": "edge",
            "payload": {
                "uptime_s": 30 * sequence,
                "security_state": "NORMAL",
                "connectivity_state": "ONLINE",
                "power_state": "MAIN",
                "health_state": "HEALTHY",
                "config_version": 1,
                "outbox_backlog": 0,
            },
        }
    )


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-06: un latido compactado mientras su lote estaba en vuelo se cuenta "
    "como compactado sin sincronizar aunque la nube lo aceptó",
)
def test_adv_0013_06_in_flight_heartbeat_compaction_is_not_counted_as_lost(
    store: SqliteEventStore,
) -> None:
    beats = [_heartbeat(n) for n in range(4)]
    store.receive_many(beats)
    store.process_inbox()
    batch = store.outbox_batch()  # el cliente lee y manda el lote...
    assert len(batch) == 4
    assert store.compact_heartbeats() == 4  # ...mientras tanto se compacta por espacio
    store.mark_synced([item.event_id for item in batch])  # la nube aceptó los 4
    # La salud dice que se perdieron 4 latidos que sí están en la nube.
    assert store.outbox_state().compacted_unsynced == 0
