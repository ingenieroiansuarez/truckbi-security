"""Tests adversariales del PR #13 (Sprint 4, PR A: outbox, sincronización y nube mock),
enfoques C (invariantes de seguridad física), E (seguridad) y G (contratos).

Cada test fija el comportamiento que la documentación o una invariante exige y hoy falla:
``xfail(strict=True)``. La aserción no se cambia; solo ian puede declarar inválido un test
(PRUEBAS_ADVERSARIALES §4). Hallazgos ADV-0013-50 en adelante.

Todo es sintético: identificadores ``sim-*``, UUID con ceros y llaves Ed25519 generadas en la
corrida (ADR-0018).
"""

from __future__ import annotations

import contextlib
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from _support import cloud_spec_kit as kit
from _support.cloud_server import Server, WallClock, keypair
from _support.events import BOOT, make_event
from guardian_adapters.cloud import (
    DeviceCredential,
    HttpCloudTransport,
    OutboundPort,
    RouteDenied,
)
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_domain.clock import VirtualClock
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge.projection import EdgeIdentity, LiveProjection
from guardian_edge.sync import SyncClient, SyncPolicy
from guardian_mock_cloud import CloudStore, DeviceRecord, create_app

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE_DEVICE = "sim-edge-01"
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", EDGE_DEVICE, BOOT)
PANIC = {"input_id": "panic-1", "mode": "silent"}


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------


@pytest.fixture
def clock() -> VirtualClock[Any]:
    return VirtualClock(kit.T0)


@pytest.fixture
def cloud(tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch) -> kit.Cloud:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    return kit.Cloud(tmp_path / "cloud", clock)


@pytest.fixture
def fa(cloud: kit.Cloud) -> kit.EventFactory:
    return kit.EventFactory(cloud.creds["a"], base=1)


def _edge_event(f: kit.EventFactory, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Un evento del edge de ``f`` con un tipo que la fábrica del kit no trae."""
    event = f.ev("ignition.changed", device_id=f.cred.device_id)
    event.update({"event_type": event_type, "source": "edge", "payload": payload})
    return event


def _statuses(reply: kit.Reply) -> list[tuple[str, str | None, str | None]]:
    assert reply.status == 200, (reply.status, reply.body)
    return [(a["status"], a.get("code"), a.get("reason")) for a in reply.acks]


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


@pytest.fixture
def sim_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Los eventos de ``make_event`` son ``source: simulation`` (como el E2E del PR).
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")


def _sync_all(store: SqliteEventStore, tmp_path: Path) -> list[Any]:
    """Sube todo el outbox a una nube mock real por HTTP y devuelve lo que la nube guardó."""
    private, public = keypair()
    record = DeviceRecord(
        device_id=EDGE_DEVICE,
        tenant_id="sim-tenant",
        vehicle_id="sim-vehicle-01",
        public_key=public,
        authorized_device_ids=frozenset({EDGE_DEVICE, "sim-device-01"}),
    )
    with CloudStore.open(tmp_path / "cloud.db") as cloud_store:
        app = create_app(registry=[record], store=cloud_store, clock=WallClock())
        with Server(app) as base_url, httpx.Client(timeout=10) as client:
            transport = HttpCloudTransport(
                base_url, DeviceCredential(EDGE_DEVICE, private), OutboundPort(client)
            )
            sync = SyncClient(store, transport, SyncPolicy(), random.Random(1))  # noqa: S311
            for _ in range(20):
                if store.outbox_state().pending == 0:
                    break
                sync.run_once(datetime.now(UTC))
        return cloud_store.events()


def _panic_in_conflict(tmp_path: Path, first_type: str, first_payload: dict[str, Any]) -> Any:
    """Un evento ``first_type`` y después un pánico que reusa su ``event_id`` (S3B-17)."""
    store = SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT)
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive_many([make_event(0, eid=100, event_type=first_type, payload=first_payload)])
    while store.process_inbox():
        pass
    live.catch_up()
    panic = make_event(1, eid=100, event_type="panic.pressed", payload=PANIC)
    store.receive(panic)
    live.catch_up()
    assert live.state.security is SecurityState.INCIDENT  # el edge sí abrió el incidente
    return store


# ---------------------------------------------------------------------------
# ADV-0013-51: INV-02 en la nube usa una lista negativa abierta, no la lista cerrada
# ---------------------------------------------------------------------------

SENSOR_MISSING = {"sensor_id": "door-driver", "fault": "missing"}
CONNECTIVITY_CHANGE = {
    "dimension": "connectivity",
    "from_state": "ONLINE",
    "to_state": "OFFLINE",
    "rule_id": "R-020",
    "rule_version": 1,
    "cause_event_ids": [kit.synth_uuid(0xC0FFEE)],
}


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-51: INV-02 en la nube acepta incidentes sostenidos solo por consecuencias "
    "de la pérdida de enlace (sensor_fault missing, clock.tick, cambio de conectividad)",
)
@pytest.mark.parametrize(
    "weak",
    ["sensor_fault_missing", "lost_plus_sensor_missing", "lost_plus_tick", "lost_plus_change"],
)
def test_incident_backed_only_by_signal_loss_consequences_is_rejected(
    cloud: kit.Cloud, fa: kit.EventFactory, weak: str
) -> None:
    lost = fa.ev("connectivity.cellular_lost")
    missing = _edge_event(fa, "device.sensor_fault", SENSOR_MISSING)
    tick = fa.ev("clock.tick")
    change = fa.ev("security.state_changed", CONNECTIVITY_CHANGE)
    sources = {
        "sensor_fault_missing": [missing],
        "lost_plus_sensor_missing": [lost, missing],
        "lost_plus_tick": [lost, tick],
        "lost_plus_change": [lost, change],
    }[weak]
    incident = fa.incident(sources, kind="unauthorized_entry", security_state="ALERT")
    acks = _statuses(cloud.send([*sources, incident]))
    assert all(s == "accepted" for s, _, _ in acks[:-1]), acks
    assert acks[-1][0] == "rejected", acks


# ---------------------------------------------------------------------------
# ADV-0013-52: la nube acepta security.state_changed a ALERT o INCIDENT solo por señal,
# y con causas que no existen
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-52: la nube acepta security.state_changed a ALERT/INCIDENT causado solo "
    "por conectividad (INV-02 'ni en la nube')",
)
@pytest.mark.parametrize("to_state", ["ALERT", "INCIDENT"])
def test_security_escalation_caused_only_by_signal_loss_is_rejected(
    cloud: kit.Cloud, fa: kit.EventFactory, to_state: str
) -> None:
    lost = fa.ev("connectivity.cellular_lost")
    change = fa.ev(
        "security.state_changed",
        {
            "dimension": "security",
            "from_state": "NORMAL",
            "to_state": to_state,
            "rule_id": "R-001",
            "rule_version": 1,
            "cause_event_ids": [lost["event_id"]],
        },
    )
    acks = _statuses(cloud.send([lost, change]))
    assert acks[1][0] == "rejected", acks


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-52: la nube acepta security.state_changed con cause_event_ids que no "
    "existen (traza rota, INV-03 en la nube)",
)
def test_state_change_with_unknown_causes_is_rejected(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    change = fa.ev(
        "security.state_changed",
        {
            "dimension": "security",
            "from_state": "NORMAL",
            "to_state": "INCIDENT",
            "rule_id": "R-001",
            "rule_version": 1,
            "cause_event_ids": [kit.synth_uuid(0xDEAD)],
        },
    )
    acks = _statuses(cloud.send([change]))
    assert acks == [("rejected", "invalid", "missing_source")], acks


# ---------------------------------------------------------------------------
# ADV-0013-53: la nube rechaza status closed pero acepta el primer paso del cierre
# (status recovery) sin acción firmada
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-53: la nube acepta incident.updated a recovery (el cierre R-007) sin "
    "acción de operador verificada",
)
@pytest.mark.parametrize("by", ["rule", "unknown_action"])
def test_incident_moved_to_recovery_without_verified_operator_action_is_rejected(
    cloud: kit.Cloud, fa: kit.EventFactory, by: str
) -> None:
    panic = fa.ev("panic.pressed")
    created = fa.incident([panic])
    overrides: dict[str, Any] = {"status": "recovery", "security_state": "RECOVERY"}
    if by == "unknown_action":
        overrides["action_event_id"] = kit.synth_uuid(0xAC7)
    updated = fa.incident([panic], updated=True, **overrides)
    if by == "unknown_action":
        del updated["payload"]["rule_id"]
        del updated["payload"]["rule_version"]
    updated["payload"]["incident_id"] = created["payload"]["incident_id"]
    acks = _statuses(cloud.send([panic, created, updated]))
    assert acks[:2] == [("accepted", None, None)] * 2, acks
    assert acks[2][0] == "rejected", acks


# ---------------------------------------------------------------------------
# ADV-0013-54: un pánico en conflicto (S3B-17) nunca llega a la nube y su incidente se
# retiene o llega con una traza que apunta a otro evento
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-54: el incident.created de un pánico en conflicto se retiene para siempre "
    "como inv02_weak_sources: la nube nunca ve el incidente",
)
def test_panic_incident_in_conflict_reaches_the_cloud(tmp_path: Path, sim_env: None) -> None:
    store = _panic_in_conflict(tmp_path, "connectivity.gnss_lost", {"link": "gnss"})
    with store:
        events = _sync_all(store, tmp_path)
        state = store.outbox_state()
    kinds = [e.payload["kind"] for e in events if e.event_type == "incident.created"]
    assert state.held_invalid == 0, state
    assert kinds == ["panic"], kinds


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-54: el panic.pressed en conflicto no está en el journal ni en el outbox: "
    "la nube tiene un incidente de pánico cuya única fuente es un door.closed",
)
def test_panic_in_conflict_is_traceable_in_the_cloud(tmp_path: Path, sim_env: None) -> None:
    store = _panic_in_conflict(
        tmp_path, "door.closed", {"door": "driver", "sensor_id": "door-driver"}
    )
    with store:
        events = _sync_all(store, tmp_path)
    by_id = {e.event_id: e for e in events}
    (created,) = [e for e in events if e.event_type == "incident.created"]
    assert created.payload["kind"] == "panic"
    source_types = [by_id[s].event_type for s in map(_uuid, created.payload["source_event_ids"])]
    assert "panic.pressed" in source_types, source_types


def _uuid(text: str) -> Any:
    from uuid import UUID

    return UUID(text)


# ---------------------------------------------------------------------------
# ADV-0013-55: las fuentes de un incidente se buscan en todo el tenant, no en el vehículo
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-55: un incidente del vehículo 01 se sostiene con un evento del vehículo 03 "
    "y pasa INV-02 en la nube",
)
def test_incident_sources_must_belong_to_the_same_vehicle(cloud: kit.Cloud) -> None:
    f1 = kit.EventFactory(cloud.creds["a"], base=1)
    f3 = kit.EventFactory(cloud.creds["a3"], base=3)
    other_vehicle_door = f3.ev("door.opened")
    assert _statuses(cloud.send([other_vehicle_door], cred="a3")) == [("accepted", None, None)]
    lost = f1.ev("connectivity.cellular_lost")
    incident = f1.incident(
        [lost, other_vehicle_door], kind="unauthorized_entry", security_state="ALERT"
    )
    acks = _statuses(cloud.send([lost, incident], cred="a"))
    assert acks[1][0] == "rejected", acks


# ---------------------------------------------------------------------------
# ADV-0013-56: el puerto de salida no controla redirecciones ni host
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-56: con un httpx.Client que sigue redirecciones, una 307 de la nube saca "
    "una petición a una ruta de la lista negativa sin pasar por el puerto",
)
def test_outbound_port_never_follows_a_redirect_to_a_denied_route() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.raw_path.decode('ascii')}")
        if request.url.path.endswith("events:batch"):
            return httpx.Response(307, headers={"Location": "/v1/vehicles/v1/immobilize"})
        return httpx.Response(200, json={"acks": []})

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    port = OutboundPort(client)
    with contextlib.suppress(RouteDenied):
        port.request(
            "POST",
            "https://mock-cloud.test/v1/devices/sim-edge-01/events:batch",
            headers={},
            content=b'{"events":[]}',
        )
    assert all("immobiliz" not in s for s in seen), seen


# ---------------------------------------------------------------------------
# ADV-0013-57: RouteDenied escapa de SyncClient.run_once
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    raises=RouteDenied,
    reason="ADV-0013-57: un device_id válido con 'lock' (R27) hace que run_once lance "
    "RouteDenied en vez de devolver un resultado con espera y salud",
)
def test_sync_client_reports_a_denied_route_instead_of_raising(tmp_path: Path) -> None:
    device = "sim-clock-01"  # válido según el patrón ``id`` del schema
    private, _ = keypair()
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    transport = HttpCloudTransport(
        "https://mock-cloud.test", DeviceCredential(device, private), OutboundPort(client)
    )
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as store:
        store.receive_many([make_event(0)])
        while store.process_inbox():
            pass
        sync = SyncClient(store, transport, SyncPolicy(), random.Random(1))  # noqa: S311
        result = sync.run_once(T0)
        assert result.next_attempt_at > T0
        assert store.outbox_state().pending == 1


# ---------------------------------------------------------------------------
# ADV-0013-58: la autorización lee el lote en modo permisivo (última clave gana)
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0013-58: un evento con tenant_id duplicado (uno ajeno) no da 403 de lote "
    "entero: la lectura permisiva se queda con la última clave",
)
def test_event_naming_a_foreign_tenant_in_a_duplicate_key_rejects_the_batch(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    good = kit.compact(fa.ev())
    forged = good.replace(b'"tenant_id":', b'"tenant_id":"sim-tenant-b","tenant_id":', 1)
    reply = cloud.send([forged])
    assert reply.status == 403, (reply.status, reply.body)
