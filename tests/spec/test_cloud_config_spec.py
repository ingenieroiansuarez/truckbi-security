"""Especificación de `GET /v1/devices/{device_id}/config` en la nube mock.

Fuente: SPRINT-04-PLAN §7.1, ADR-0018 (firma, 401 y 403 sin enumeración), PROTOCOLO §4 y
METODOLOGIA §9 (INV-01). API esperada: `create_app(..., config_version=1)`.

Cubre: respuesta exacta; versión anunciada; 401 idéntico para cada falla de credencial e igual al
de `events:batch`; 403 idéntico exista o no el otro dispositivo; nonce y cupo compartidos entre
rutas; `fault_hook` solo de `events:batch`; que consultar no escribe nada; y que la nube solo
expone las tres rutas del plan (INV-01).

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from guardian_domain.clock import VirtualClock

pytestmark = pytest.mark.spec

NEGATIVE = ("immobiliz", "inmoviliz", "engine", "ignition", "lock", "command", "actuat")
NEGATIVE += ("relay", "output")


@pytest.fixture
def clock() -> VirtualClock[Any]:
    return VirtualClock(kit.T0)


@pytest.fixture
def cloud(tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch) -> kit.Cloud:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    return kit.Cloud(tmp_path / "cloud", clock)


@pytest.fixture
def fa(cloud: kit.Cloud) -> kit.EventFactory:
    return kit.EventFactory(cloud.creds["a"], base=50)


def test_default_config(cloud: kit.Cloud) -> None:
    reply = kb.request(cloud, kb.config_path())
    assert reply.status == 200
    assert reply.headers["content-type"].startswith("application/json")
    assert reply.json() == {"config_version": 1, "max_schema_version": "1.2"}


@pytest.mark.parametrize(("version", "announced"), [(0, "1.0"), (7, "1.1"), (2**31, "1.10")])
def test_config_values_come_from_create_app(
    tmp_path: Path, clock: VirtualClock[Any], version: int, announced: str
) -> None:
    cloud = kit.Cloud(tmp_path / "c", clock, config_version=version, max_schema_version=announced)
    reply = kb.request(cloud, kb.config_path())
    assert reply.json() == {"config_version": version, "max_schema_version": announced}
    assert type(reply.json()["config_version"]) is int


def test_announced_version_is_the_one_the_batch_enforces(
    tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La negociación sirve solo si `/config` y el ingest dicen lo mismo."""
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    cloud = kit.Cloud(tmp_path / "c", clock, max_schema_version="1.1")
    fa = kit.EventFactory(cloud.creds["a"], base=51)
    announced = kb.request(cloud, kb.config_path()).json()["max_schema_version"]
    reply = cloud.send([fa.ev(schema_version=announced), fa.ev(schema_version="1.2")])
    assert [(a["status"], a.get("code")) for a in reply.acks] == [
        ("accepted", None),
        ("rejected", "unsupported_version"),
    ]


def test_each_device_reads_its_own_config(cloud: kit.Cloud) -> None:
    for name, cred in cloud.creds.items():
        assert kb.request(cloud, kb.config_path(cred.device_id), cred=name).status == 200


# ---------------------------------------------------------------------------
# 401 y 403
# ---------------------------------------------------------------------------


def test_every_credential_failure_is_the_same_401_as_the_batch(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    replies = kb.unauthorized_replies(cloud, kb.config_path())
    assert {name: r.status for name, r in replies.items()} == dict.fromkeys(replies, 401)
    batch = cloud.send([fa.ev()], sign_with=kit.Key.generate())
    assert batch.status == 401
    assert {r.body for r in replies.values()} == {batch.body}


@pytest.mark.parametrize("cred", ["a", "b"])
def test_config_of_another_device_is_the_same_403_exists_or_not(
    cloud: kit.Cloud, fa: kit.EventFactory, cred: str
) -> None:
    own = cloud.creds[cred].device_id
    others = {"sim-edge-01", "sim-edge-02", "sim-edge-03", "sim-device-01", "sim-edge-99"} - {own}
    replies = {d: kb.request(cloud, kb.config_path(d), cred=cred) for d in sorted(others)}
    assert {d: r.status for d, r in replies.items()} == dict.fromkeys(replies, 403)
    batch = cloud.send([fa.ev()], path_device="sim-edge-03")
    assert {r.body for r in replies.values()} == {batch.body}
    for device in others:
        assert device.encode() not in batch.body


def test_bad_signature_on_a_foreign_route_is_401_not_403(cloud: kit.Cloud) -> None:
    """ADR-0018: la ruta (paso 5) se mira después de autenticar (pasos 1 a 4)."""
    reply = kb.request(cloud, kb.config_path("sim-edge-02"), sign_with=kit.Key.generate())
    assert reply.status == 401


def test_nonces_are_shared_by_all_the_routes_of_a_device(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    """ADR-0018 guarda el nonce por dispositivo, no por ruta."""
    nonce = cloud.nonce()
    assert cloud.send([fa.ev()], nonce=nonce).status == 200
    assert kb.request(cloud, kb.config_path(), nonce=nonce).status == 401
    nonce = cloud.nonce()
    assert kb.request(cloud, kb.config_path(), nonce=nonce).status == 200
    assert cloud.send([fa.ev()], nonce=nonce).status == 401


# ---------------------------------------------------------------------------
# Límite de tasa y hook de fallas
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("last", ["config", "status", "batch"])
def test_all_the_routes_share_one_bucket_per_device(
    tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch, last: str
) -> None:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    cloud = kit.Cloud(tmp_path / "c", clock, rate_capacity=3, rate_refill_per_s=1.0)
    fa = kit.EventFactory(cloud.creds["a"], base=52)

    def call(route: str) -> kit.Reply:
        if route == "batch":
            return cloud.send([fa.ev()])
        return kb.request(cloud, kb.config_path() if route == "config" else kb.status_path())

    for route in ("config", "status", "batch"):
        assert call(route).status == 200
    limited = call(last)
    assert limited.status == 429
    retry = limited.headers["retry-after"]
    assert retry.isdigit()
    assert int(retry) >= 1
    assert kb.request(cloud, kb.config_path("sim-edge-02"), cred="b").status == 200
    kit.advance(clock, int(retry))
    assert call(last).status == 200


def test_unauthenticated_reads_do_not_drain_the_bucket(
    tmp_path: Path, clock: VirtualClock[Any]
) -> None:
    cloud = kit.Cloud(tmp_path / "c", clock, rate_capacity=1, rate_refill_per_s=1.0)
    for _ in range(4):
        reply = kb.request(cloud, kb.config_path(), sign_with=kit.Key.generate())
        assert reply.status == 401
    assert kb.request(cloud, kb.config_path()).status == 200


def test_fault_hook_only_touches_the_batch(tmp_path: Path, clock: VirtualClock[Any]) -> None:
    seen: list[str] = []

    def hook(device_id: str) -> int | None:
        seen.append(device_id)
        return 500

    cloud = kit.Cloud(tmp_path / "c", clock, fault_hook=hook)
    fa = kit.EventFactory(cloud.creds["a"], base=53)
    assert kb.request(cloud, kb.config_path()).status == 200
    assert kb.request(cloud, kb.status_path()).status == 200
    assert seen == []
    assert cloud.send([fa.ev()]).status == 500


# ---------------------------------------------------------------------------
# Solo lectura e INV-01
# ---------------------------------------------------------------------------


def test_reading_the_config_writes_nothing(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    cloud.send([fa.ev()])
    before = cloud.stored_ids()
    for _ in range(3):
        kb.request(cloud, kb.config_path())
    assert cloud.stored_ids() == before
    assert list(cloud.store.anomalies()) == []


@pytest.mark.parametrize("path", [kb.config_path(), kb.status_path()])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_the_new_routes_are_read_only(cloud: kit.Cloud, method: str, path: str) -> None:
    reply = kb.request(cloud, path, method=method, body=b'{"config_version": 2}')
    assert reply.status in {401, 403, 404, 405}
    assert kb.request(cloud, kb.config_path()).json()["config_version"] == 1


def test_inv01_the_cloud_exposes_only_the_routes_of_the_plan(cloud: kit.Cloud) -> None:
    """INV-01: ninguna ruta de actuación. En el PR B hay tres rutas `/v1` y ninguna contiene
    una palabra de la lista negativa de §4.4."""
    routes = {(m, r.path) for r in cloud.app.routes for m in (getattr(r, "methods", None) or ())}
    v1 = {(m, p) for m, p in routes if p.startswith("/v1") and m not in {"HEAD", "OPTIONS"}}
    assert v1 == {
        ("POST", "/v1/devices/{device_id}/events:batch"),
        ("GET", "/v1/devices/{device_id}/config"),
        ("GET", "/v1/vehicles/{vehicle_id}/guardian/status"),
    }
    assert not [p for _, p in routes if any(word in p.lower() for word in NEGATIVE)]
