"""Especificación de `apps/mock-cloud` por HTTP (`httpx` sobre ASGI, sin red).

Fuente: SPRINT-04-PLAN §4.1, §4.5 y §4.6 ("Spec de mock-cloud"), ADR-0018 (credencial,
cadena firmada, ventana de 300 s, nonce de un solo uso, orden de verificación, 401 y 403 sin
enumeración), ADR-0004 (el tenant sale de la credencial, nunca del payload), ADR-0011 y
ADR-0014 §4 (idempotencia por `event_id`, `event_id_reused`, `sequence_reused`),
PROTOCOLO_EVENTOS §1 (validaciones de ingest que el schema no expresa, `source:
simulation`), §3.4 y §4, y S4-03 (lista de `device_id` autorizados por credencial).

API que se espera (ver el kit `tests/_support/cloud_spec_kit.py` y las ambigüedades):

- Paquete `guardian_mock_cloud` (en `apps/mock-cloud`) con `create_app`, `DeviceRecord` y
  `CloudStore` (`open(path)`, `close()`, `events()`, `anomalies()`) (AMBIGÜEDAD S4A-24: el
  plan no nombra el paquete, la fábrica ni el store).
- `create_app(*, registry, store, clock, max_schema_version=..., rate_capacity=...,
  rate_refill_per_s=..., fault_hook=None)`; `clock` tiene `now()` (el `Clock` del dominio).
  El valor por defecto de `max_schema_version` es la última versión del contrato, `"1.2"`
  (AMBIGÜEDAD S4A-20).
- `GUARDIAN_ENV` se lee del entorno al crear la app o después (AMBIGÜEDAD S4A-25).
- Respuesta 200: `{"acks": [{"event_id", "status", "code"?, "reason"?}]}`, uno por evento
  y en el mismo orden; un `rejected` trae `code` ∈ {`invalid`, `unsupported_version`} y un
  `reason` (AMBIGÜEDAD S4A-01: el plan da `{"event_id", "status", "reason"?}` pero también
  "`rejected` con `invalid`, `reason: event_id_reused`").

Cubre: camino feliz; autenticación (cada cabecera, dispositivo, firma, cuerpo, ruta y método
firmados, ventana de ±300 s, formato del timestamp y del nonce, nonce repetido, replay
exacto, nonce que no se gasta con una firma mala, 401 idéntico); 403 (ruta de otro
dispositivo, evento de otro tenant, vehículo o dispositivo no autorizado, lote entero, 403
idéntico y sin datos ajenos); límites del cuerpo; validación por evento (contrato, 16 KiB,
frontera JSON, versión anunciada); idempotencia y anomalías; cada validación de ingest,
INV-02 en la nube y `source: simulation`; aislamiento de tenants en las fuentes; 429 por
dispositivo con `Retry-After`; y el hook de fallas, que no se expone por HTTP.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from _support import cloud_spec_kit as kit
from guardian_contracts import validate_event
from guardian_domain.clock import VirtualClock

pytestmark = pytest.mark.spec

MIB8 = 8 * 1024 * 1024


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


@pytest.fixture
def fb(cloud: kit.Cloud) -> kit.EventFactory:
    return kit.EventFactory(cloud.creds["b"], base=2)


def _acks(reply: kit.Reply) -> list[tuple[str, str | None, str | None]]:
    assert reply.status == 200, (reply.status, reply.body)
    return [(a["status"], a.get("code"), a.get("reason")) for a in reply.acks]


def _statuses(reply: kit.Reply) -> list[str]:
    return [s for s, _, _ in _acks(reply)]


ACCEPTED = ("accepted", None, None)
DUPLICATE = ("duplicate", None, None)


def _is_invalid(ack: tuple[str, str | None, str | None], reason: str | None = None) -> bool:
    status, code, why = ack
    return status == "rejected" and code == "invalid" and (reason is None or why == reason)


# ---------------------------------------------------------------------------
# Camino feliz y forma de la respuesta
# ---------------------------------------------------------------------------


def test_valid_batch_is_accepted_with_one_ack_per_event_in_order(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    events = [fa.ev("ignition.changed"), fa.ev("door.opened"), fa.ev("clock.tick")]
    reply = cloud.send(events)
    assert reply.headers["content-type"].startswith("application/json")
    assert [a["event_id"] for a in reply.acks] == [e["event_id"] for e in events]
    assert _acks(reply) == [ACCEPTED] * 3
    for a in reply.acks:
        assert set(a) <= {"event_id", "status", "code", "reason"}
    assert cloud.stored_ids() == [e["event_id"] for e in events]
    assert list(cloud.store.events()) == [validate_event(e) for e in events]


def test_edge_and_its_provisioned_sources_can_upload(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    """S4-03: la credencial del edge autoriza su `device_id` y los de sus fuentes."""
    own = fa.ev("device.heartbeat")
    source = fa.ev("ignition.changed")
    assert own["device_id"] == "sim-edge-01"
    assert source["device_id"] == "sim-device-01"
    assert _acks(cloud.send([own, source])) == [ACCEPTED, ACCEPTED]


# ---------------------------------------------------------------------------
# Autenticación: 401 (ADR-0018 pasos 1 a 4)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("header", [kit.H_DEVICE, kit.H_TIMESTAMP, kit.H_NONCE, kit.H_SIGNATURE])
def test_missing_header_is_401(cloud: kit.Cloud, fa: kit.EventFactory, header: str) -> None:
    reply = cloud.send([fa.ev()], header_overrides={header: None})
    assert reply.status == 401
    assert cloud.stored_ids() == []


def _unauthorized_replies(cloud: kit.Cloud, fa: kit.EventFactory, clock: Any) -> dict[str, Any]:
    body = kit.batch_body([fa.ev()])
    replies: dict[str, Any] = {}
    replies["unknown_device"] = cloud.post(
        body, header_overrides={kit.H_DEVICE: "sim-edge-99"}, path_device="sim-edge-99"
    )
    replies["other_key"] = cloud.post(body, sign_with=kit.Key.generate())
    replies["stale"] = cloud.post(body, at=clock.now() - timedelta(seconds=301))
    replies["future"] = cloud.post(body, at=clock.now() + timedelta(seconds=301))
    replies["garbage_signature"] = cloud.post(body, header_overrides={kit.H_SIGNATURE: "!!!"})
    replies["no_signature"] = cloud.post(body, header_overrides={kit.H_SIGNATURE: None})
    used = cloud.nonce()
    assert cloud.post(body, nonce=used).status == 200
    replies["reused_nonce"] = cloud.post(kit.batch_body([fa.ev()]), nonce=used)
    return replies


def test_every_authentication_failure_is_the_same_401(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: Any
) -> None:
    """ADR-0018: "Del 1 al 4, el error es 401 y no dice cuál falló" y "la respuesta 401 o
    403 es igual sin importar qué falló"."""
    replies = _unauthorized_replies(cloud, fa, clock)
    assert {name: r.status for name, r in replies.items()} == dict.fromkeys(replies, 401)
    bodies = {r.body for r in replies.values()}
    assert len(bodies) == 1, bodies
    types = {r.headers.get("content-type") for r in replies.values()}
    assert len(types) == 1
    (body,) = bodies
    for word in (b"nonce", b"timestamp", b"signature", b"firma", b"sim-edge-99", b"unknown"):
        assert word not in body.lower()


def test_signature_must_cover_the_body(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    signed = kit.batch_body([fa.ev()])
    other = kit.batch_body([fa.ev("door.opened")])
    c = cloud.creds["a"]
    path = kit.batch_path(c.device_id)
    headers = kit.signed_headers(
        c.key, c.device_id, "POST", path, signed, at=cloud.clock.now(), nonce=cloud.nonce()
    )
    reply = kit.asgi_request(cloud.app, "POST", path, headers=headers, body=other)
    assert reply.status == 401
    assert cloud.stored_ids() == []


def test_signature_must_cover_the_path(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    reply = cloud.send([fa.ev()], signed_path=kit.batch_path("sim-edge-01") + "x")
    assert reply.status == 401


def test_signature_must_cover_the_method(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    body = kit.batch_body([fa.ev()])
    c = cloud.creds["a"]
    path = kit.batch_path(c.device_id)
    headers = kit.signed_headers(
        c.key, c.device_id, "PUT", path, body, at=cloud.clock.now(), nonce=cloud.nonce()
    )
    assert kit.asgi_request(cloud.app, "POST", path, headers=headers, body=body).status == 401


def test_signature_of_another_device_is_401(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    """Suplantación: el edge B firma con su llave diciendo ser A."""
    reply = cloud.send([fa.ev()], sign_with=cloud.creds["b"].key)
    assert reply.status == 401
    assert cloud.stored_ids() == []


@pytest.mark.parametrize("offset", [-300, 300, 0, -1, 299])
def test_timestamp_within_300_seconds_is_accepted(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: Any, offset: int
) -> None:
    reply = cloud.send([fa.ev()], at=clock.now() + timedelta(seconds=offset))
    assert reply.status == 200


@pytest.mark.parametrize("offset", [-301, 301, -86_400, 86_400])
def test_timestamp_outside_the_window_is_401(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: Any, offset: int
) -> None:
    reply = cloud.send([fa.ev()], at=clock.now() + timedelta(seconds=offset))
    assert reply.status == 401


@pytest.mark.parametrize(
    "timestamp",
    ["2026-01-01T00:00:00.000Z", "2026-01-01T00:00:00+00:00", "2026-01-01 00:00:00Z", "1767225600"],
)
def test_timestamp_in_another_format_is_401(
    cloud: kit.Cloud, fa: kit.EventFactory, timestamp: str
) -> None:
    """ADR-0018: `AAAA-MM-DDTHH:MM:SSZ`. Se firma el texto tal como viaja."""
    body = kit.batch_body([fa.ev()])
    c = cloud.creds["a"]
    path = kit.batch_path(c.device_id)
    nonce = cloud.nonce()
    headers = {
        kit.H_DEVICE: c.device_id,
        kit.H_TIMESTAMP: timestamp,
        kit.H_NONCE: nonce,
        kit.H_SIGNATURE: c.key.sign(kit.signing_string("POST", path, timestamp, nonce, body)),
        "Content-Type": "application/json",
    }
    assert kit.asgi_request(cloud.app, "POST", path, headers=headers, body=body).status == 401


@pytest.mark.parametrize("nonce", ["a" * 16, "A_b-" * 16, "0123456789abcdef_-"])
def test_valid_nonces(cloud: kit.Cloud, fa: kit.EventFactory, nonce: str) -> None:
    assert cloud.send([fa.ev()], nonce=nonce).status == 200


@pytest.mark.parametrize(
    "nonce", ["a" * 15, "a" * 65, "a" * 15 + ".", "a" * 15 + "+", "a/" * 8, "a" * 15 + "="]
)
def test_invalid_nonces_are_401(cloud: kit.Cloud, fa: kit.EventFactory, nonce: str) -> None:
    assert cloud.send([fa.ev()], nonce=nonce).status == 401


def test_exact_replay_is_401_and_stores_nothing_twice(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    body = kit.batch_body([fa.ev()])
    c = cloud.creds["a"]
    path = kit.batch_path(c.device_id)
    headers = kit.signed_headers(
        c.key, c.device_id, "POST", path, body, at=cloud.clock.now(), nonce=cloud.nonce()
    )
    assert kit.asgi_request(cloud.app, "POST", path, headers=headers, body=body).status == 200
    kit.advance(cloud.clock, 120)
    assert kit.asgi_request(cloud.app, "POST", path, headers=headers, body=body).status == 401
    assert len(cloud.stored_ids()) == 1


def test_nonce_is_not_spent_by_a_request_with_a_bad_signature(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    """ADR-0018 verifica la firma (paso 3) antes del nonce (paso 4): quien no tiene la llave
    no puede gastar los nonces de otro dispositivo."""
    nonce = cloud.nonce()
    body = kit.batch_body([fa.ev()])
    assert cloud.post(body, nonce=nonce, sign_with=kit.Key.generate()).status == 401
    assert cloud.post(body, nonce=nonce).status == 200


def test_nonces_are_per_device(
    cloud: kit.Cloud, fa: kit.EventFactory, fb: kit.EventFactory
) -> None:
    """ADR-0018: el nonce "se guarda por dispositivo"."""
    nonce = cloud.nonce()
    assert cloud.send([fa.ev()], nonce=nonce).status == 200
    assert cloud.send([fb.ev()], cred="b", nonce=nonce).status == 200


def test_authentication_comes_before_reading_the_body(cloud: kit.Cloud) -> None:
    """ADR-0018: "sin mirar el cuerpo antes de autenticar"."""
    for body in (b"not json", b'{"events": 3}', b"{}"):
        assert cloud.post(body, sign_with=kit.Key.generate()).status == 401
        assert cloud.post(body).status == 400


# ---------------------------------------------------------------------------
# Autorización: 403 (ADR-0018 paso 5 y contenido del lote)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path_device", ["sim-edge-02", "sim-edge-03", "sim-device-01", "sim-x"])
def test_route_of_another_device_is_403(
    cloud: kit.Cloud, fa: kit.EventFactory, path_device: str
) -> None:
    reply = cloud.send([fa.ev()], path_device=path_device)
    assert reply.status == 403
    assert cloud.stored_ids() == []


def _forbidden_batches(fa: kit.EventFactory) -> dict[str, list[dict[str, Any]]]:
    return {
        "other_tenant": [fa.ev(), fa.ev(tenant_id="sim-tenant-b")],
        "other_vehicle": [fa.ev(), fa.ev(vehicle_id="sim-vehicle-03")],
        "other_tenants_vehicle": [fa.ev(vehicle_id="sim-vehicle-02")],
        "unauthorized_device": [fa.ev(), fa.ev(device_id="sim-device-03")],
        "other_tenants_device": [fa.ev(device_id="sim-device-02")],
        "other_edge": [fa.ev(device_id="sim-edge-02")],
    }


@pytest.mark.parametrize(
    "case",
    [
        "other_tenant",
        "other_vehicle",
        "other_tenants_vehicle",
        "unauthorized_device",
        "other_tenants_device",
        "other_edge",
    ],
)
def test_event_outside_the_credential_rejects_the_whole_batch(
    cloud: kit.Cloud, fa: kit.EventFactory, case: str
) -> None:
    """ADR-0018 y S4-03: un evento con otro tenant, vehículo o un `device_id` no autorizado
    rechaza el lote entero con 403; ni los eventos buenos del lote se guardan."""
    reply = cloud.send(_forbidden_batches(fa)[case])
    assert reply.status == 403
    assert cloud.stored_ids() == []


def test_every_403_is_the_same_and_names_no_foreign_data(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    replies = [cloud.send(batch) for batch in _forbidden_batches(fa).values()]
    replies.append(cloud.send([fa.ev()], path_device="sim-edge-02"))
    assert {r.status for r in replies} == {403}
    assert len({r.body for r in replies}) == 1
    body = replies[0].body
    for foreign in (b"sim-tenant-b", b"sim-vehicle-02", b"sim-vehicle-03", b"sim-device-0"):
        assert foreign not in body
    assert b"sim-edge-02" not in body


def test_other_tenant_cannot_write_into_tenant_a(
    cloud: kit.Cloud, fa: kit.EventFactory, fb: kit.EventFactory
) -> None:
    """ADR-0004: el tenant sale de la credencial. B no puede subir datos con el tenant, el
    vehículo o los dispositivos de A, ni por su ruta ni por la de A."""
    forged = fb.ev(tenant_id="sim-tenant", vehicle_id="sim-vehicle-01", device_id="sim-device-01")
    assert cloud.send([forged], cred="b").status == 403
    assert cloud.send([forged], cred="b", path_device="sim-edge-01").status == 403
    assert cloud.stored_ids() == []
    assert _acks(cloud.send([fa.ev()])) == [ACCEPTED]


# ---------------------------------------------------------------------------
# Límites del cuerpo
# ---------------------------------------------------------------------------


def test_exactly_500_events_are_accepted(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    events = [fa.ev() for _ in range(500)]
    reply = cloud.send(events)
    assert _statuses(reply) == ["accepted"] * 500
    assert len(cloud.stored_ids()) == 500


@pytest.mark.parametrize("count", [0, 501])
def test_event_count_out_of_range_is_400(
    cloud: kit.Cloud, fa: kit.EventFactory, count: int
) -> None:
    """AMBIGÜEDAD S4A-18: el plan dice "413 o 400"; se asume 400 para la cantidad y 413
    para el tamaño."""
    reply = cloud.send([fa.ev() for _ in range(count)])
    assert reply.status == 400
    assert cloud.stored_ids() == []


def test_body_over_8_mib_is_413(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    body = b'{"events":[' + kit.compact(fa.ev()) + b"]" + b" " * MIB8 + b"}"
    assert len(body) > MIB8
    reply = cloud.post(body)
    assert reply.status == 413
    assert cloud.stored_ids() == []


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b'{"events": {}}',
        b'{"events": "x"}',
        b'{"batch": []}',
        b"",
    ],
    ids=["not-json", "array", "events-object", "events-string", "no-events", "empty"],
)
def test_malformed_body_is_400(cloud: kit.Cloud, body: bytes) -> None:
    assert cloud.post(body).status == 400


def test_duplicate_events_key_is_400(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    """Frontera JSON (ADR-0013) en el sobre del lote: claves duplicadas no se aceptan, así
    nunca se valida un lote y se guarda otro."""
    one = kit.compact(fa.ev())
    two = kit.compact(fa.ev())
    body = b'{"events":[' + one + b'],"events":[' + two + b"]}"
    assert cloud.post(body).status == 400
    assert cloud.stored_ids() == []


# ---------------------------------------------------------------------------
# Validación por evento
# ---------------------------------------------------------------------------


def test_invalid_event_is_rejected_alone(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    good1, good2 = fa.ev(), fa.ev()
    bad = fa.ev("door.opened", {"door": "roof", "sensor_id": "door-driver"})
    reply = cloud.send([good1, bad, good2])
    acks = _acks(reply)
    assert acks[0] == ACCEPTED
    assert _is_invalid(acks[1])
    assert isinstance(acks[1][2], str)
    assert acks[2] == ACCEPTED
    assert reply.acks[1]["event_id"] == bad["event_id"]
    assert cloud.stored_ids() == [good1["event_id"], good2["event_id"]]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e: e.update(occurred_at="2026-02-30T00:00:00Z"),
        lambda e: e.update(sequence=-1),
        lambda e: e.update(extra="x"),
        lambda e: e["payload"].update(extra="x"),
        lambda e: e.update(sequence=2**53),
        lambda e: e.update(event_type="engine.stop"),
        lambda e: e.update(source="camera"),
    ],
    ids=["feb-30", "negative-seq", "extra-field", "extra-payload", "int-range", "type", "source"],
)
def test_contract_violations_are_rejected_invalid(
    cloud: kit.Cloud, fa: kit.EventFactory, mutate: Any
) -> None:
    event = fa.ev()
    mutate(event)
    assert _is_invalid(_acks(cloud.send([event]))[0])
    assert cloud.stored_ids() == []


def test_event_over_16_kib_is_rejected_invalid(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    """Un evento de más de 16 KiB en el lote es `invalid` solo él; el lote sigue."""
    sources = [kit.synth_uuid(0x7000_0000 + k) for k in range(500)]
    event = fa.incident(sources)
    assert len(kit.compact(event)) > 16_384
    good = fa.ev()
    acks = _acks(cloud.send([good, event]))
    assert acks[0] == ACCEPTED
    assert _is_invalid(acks[1])
    assert cloud.stored_ids() == [good["event_id"]]


def test_duplicate_key_inside_an_event_is_rejected_invalid(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    """§4.5: cada evento se valida con la frontera JSON. AMBIGÜEDAD S4A-19: una clave
    duplicada dentro de un evento rechaza ese evento (`invalid`), no el lote entero."""
    good = fa.ev()
    dup = fa.ev()
    raw = kit.compact(dup)[:-1] + b',"sequence":7}'
    acks = _acks(cloud.send([kit.compact(good), raw]))
    assert acks[0] == ACCEPTED
    assert _is_invalid(acks[1])
    assert cloud.stored_ids() == [good["event_id"]]


def test_nan_inside_an_event_is_rejected_invalid(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    event = fa.ev("motion.changed")
    raw = kit.compact(event).replace(b'"speed_kph":42.5', b'"speed_kph":NaN')
    assert b"NaN" in raw
    acks = _acks(cloud.send([kit.compact(fa.ev()), raw]))
    assert acks[0] == ACCEPTED
    assert _is_invalid(acks[1])


def test_newer_schema_than_announced_is_unsupported_version(
    tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """§4.5 y PROTOCOLO §3.5: `unsupported_version` no se pierde; cuando la nube anuncia la
    versión, el mismo evento se acepta."""
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    old = kit.Cloud(tmp_path / "cloud", clock, max_schema_version="1.1")
    fa = kit.EventFactory(old.creds["a"], base=3)
    tick = fa.ev("clock.tick")
    assert tick["schema_version"] == "1.2"
    plain = fa.ev()
    acks = _acks(old.send([plain, tick]))
    assert acks[0] == ACCEPTED
    assert acks[1][:2] == ("rejected", "unsupported_version")
    assert old.stored_ids() == [plain["event_id"]]
    from guardian_mock_cloud import create_app

    newer = create_app(
        registry=kit.registry_for(old.creds.values()),
        store=old.store,
        clock=clock,
        max_schema_version="1.2",
        rate_capacity=1_000_000,
        rate_refill_per_s=1_000.0,
    )
    old.app = newer
    assert _acks(old.send([tick])) == [ACCEPTED]


def test_default_announced_version_is_1_2(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    """AMBIGÜEDAD S4A-20: sin `max_schema_version`, la nube anuncia la última versión del
    contrato (1.2, `clock.tick`) y rechaza una mayor como `unsupported_version`."""
    assert _acks(cloud.send([fa.ev("clock.tick")])) == [ACCEPTED]
    future = fa.ev(schema_version="1.3")
    assert _acks(cloud.send([future]))[0][:2] == ("rejected", "unsupported_version")


def test_schema_versions_compare_as_numbers(
    tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    c = kit.Cloud(tmp_path / "cloud", clock, max_schema_version="1.10")
    fa = kit.EventFactory(c.creds["a"], base=4)
    assert _acks(c.send([fa.ev(schema_version="1.9")])) == [ACCEPTED]
    assert _acks(c.send([fa.ev(schema_version="1.10")])) == [ACCEPTED]
    assert _acks(c.send([fa.ev(schema_version="1.11")]))[0][:2] == (
        "rejected",
        "unsupported_version",
    )


# ---------------------------------------------------------------------------
# Idempotencia (INV-05)
# ---------------------------------------------------------------------------


def test_same_event_again_is_duplicate_without_effect(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    event = fa.ev()
    assert _acks(cloud.send([event])) == [ACCEPTED]
    for _ in range(3):
        assert _acks(cloud.send([event])) == [DUPLICATE]
    assert cloud.stored_ids() == [event["event_id"]]
    assert list(cloud.store.anomalies()) == []


def test_same_event_twice_in_one_batch(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    event = fa.ev()
    assert _acks(cloud.send([event, event])) == [ACCEPTED, DUPLICATE]
    assert cloud.stored_ids() == [event["event_id"]]


def test_same_content_in_another_key_order_is_duplicate(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    """ "El mismo `event_id` con el mismo contenido": el contenido es el evento lógico, no
    los bytes (forma canónica, ADR-0013)."""
    event = fa.ev()
    assert _acks(cloud.send([event])) == [ACCEPTED]
    reordered = json.dumps(dict(reversed(list(event.items()))), indent=1).encode()
    assert _acks(cloud.send([reordered])) == [DUPLICATE]


def test_event_id_reused_with_other_content_is_rejected_and_recorded(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    original = fa.ev("ignition.changed")
    assert _acks(cloud.send([original])) == [ACCEPTED]
    forged = dict(original, payload={"ignition_on": False})
    acks = _acks(cloud.send([forged]))
    assert _is_invalid(acks[0], "event_id_reused")
    assert list(cloud.store.events()) == [validate_event(original)]
    anomalies = list(cloud.store.anomalies())
    assert [a.kind for a in anomalies] == ["event_id_reused"]
    assert str(anomalies[0].event_id) == original["event_id"]


def test_sequence_reused_with_other_event_id_is_accepted_and_recorded(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    first = fa.ev()
    second = fa.ev(sequence=first["sequence"])
    assert _acks(cloud.send([first])) == [ACCEPTED]
    assert _acks(cloud.send([second])) == [ACCEPTED]
    assert cloud.stored_ids() == [first["event_id"], second["event_id"]]
    anomalies = list(cloud.store.anomalies())
    assert [a.kind for a in anomalies] == ["sequence_reused"]
    assert str(anomalies[0].event_id) == second["event_id"]


def test_store_survives_a_new_app(
    tmp_path: Path, cloud: kit.Cloud, fa: kit.EventFactory, clock: VirtualClock[Any]
) -> None:
    """La idempotencia vive en el store de la nube, no en la memoria de la app."""
    from guardian_mock_cloud import CloudStore, create_app

    event = fa.ev()
    assert _acks(cloud.send([event])) == [ACCEPTED]
    cloud.store.close()
    reopened = CloudStore.open(tmp_path / "cloud" / "cloud.db")
    cloud.store = reopened
    cloud.app = create_app(
        registry=kit.registry_for(cloud.creds.values()),
        store=reopened,
        clock=clock,
        rate_capacity=1_000_000,
        rate_refill_per_s=1_000.0,
    )
    assert _acks(cloud.send([event])) == [DUPLICATE]
    assert cloud.stored_ids() == [event["event_id"]]


# ---------------------------------------------------------------------------
# Validaciones de ingest (PROTOCOLO §1)
# ---------------------------------------------------------------------------


def test_incident_with_existing_sources_is_accepted(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    panic = fa.ev("panic.pressed")
    assert _acks(cloud.send([panic])) == [ACCEPTED]
    assert _acks(cloud.send([fa.incident([panic])])) == [ACCEPTED]


def test_source_earlier_in_the_same_batch_counts(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    panic = fa.ev("panic.pressed")
    assert _acks(cloud.send([panic, fa.incident([panic])])) == [ACCEPTED, ACCEPTED]


def test_source_after_its_derived_is_missing_source(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    """§4.5: "Una fuente que llega después que su derivado queda como `rejected` con
    `invalid` (`missing_source`)". AMBIGÜEDAD S4A-26: "más el propio lote" se lee como lo
    anterior en el lote, en su orden."""
    panic = fa.ev("panic.pressed")
    incident = fa.incident([panic])
    acks = _acks(cloud.send([incident, panic]))
    assert _is_invalid(acks[0], "missing_source")
    assert acks[1] == ACCEPTED
    assert cloud.stored_ids() == [panic["event_id"]]


def test_unknown_source_is_missing_source(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    ghost = kit.synth_uuid(0x6405_7000)
    assert _is_invalid(_acks(cloud.send([fa.incident([ghost])]))[0], "missing_source")


def test_rejected_source_does_not_exist_for_the_cloud(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    bad = fa.ev("panic.pressed", {"input_id": "panic-under-dash", "mode": "loud?"})
    incident = fa.incident([bad])
    acks = _acks(cloud.send([bad, incident]))
    assert _is_invalid(acks[0])
    assert _is_invalid(acks[1], "missing_source")


def test_sources_of_another_tenant_do_not_exist(
    cloud: kit.Cloud, fa: kit.EventFactory, fb: kit.EventFactory
) -> None:
    """Aislamiento de tenants (ADR-0004). AMBIGÜEDAD S4A-21: las fuentes se buscan solo en
    el tenant de la credencial; un `event_id` de otro tenant cuenta como inexistente."""
    panic_a = fa.ev("panic.pressed")
    assert _acks(cloud.send([panic_a])) == [ACCEPTED]
    acks = _acks(cloud.send([fb.incident([panic_a])], cred="b"))
    assert _is_invalid(acks[0], "missing_source")


def test_causation_must_be_one_of_the_sources(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    panic, door = fa.ev("panic.pressed"), fa.ev("door.opened")
    incident = fa.incident([panic], causation=door["event_id"])
    acks = _acks(cloud.send([panic, door, incident]))
    assert acks[:2] == [ACCEPTED, ACCEPTED]
    assert _is_invalid(acks[2])


def test_incident_cannot_be_its_own_source(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    panic = fa.ev("panic.pressed")
    incident = fa.incident([panic])
    incident["payload"]["source_event_ids"] = [panic["event_id"], incident["event_id"]]
    acks = _acks(cloud.send([panic, incident]))
    assert acks[0] == ACCEPTED
    assert _is_invalid(acks[1])


@pytest.mark.parametrize(
    ("bbox", "valid"),
    [
        ([0.1, 0.1, 0.5, 0.9], True),
        ([0.5, 0.1, 0.4, 0.9], False),
        ([0.1, 0.9, 0.5, 0.1], False),
        ([0.3, 0.1, 0.3, 0.9], False),
        ([0.1, 0.4, 0.5, 0.4], False),
    ],
)
def test_bbox_must_be_ordered(
    cloud: kit.Cloud, fa: kit.EventFactory, bbox: list[float], valid: bool
) -> None:
    payload = dict(kit.PAYLOADS["camera.person_detected"], bbox=bbox)
    ack = _acks(cloud.send([fa.ev("camera.person_detected", payload)]))[0]
    assert (ack == ACCEPTED) is valid
    assert valid or _is_invalid(ack)


@pytest.mark.parametrize(
    "kinds",
    [
        ["connectivity.cellular_lost"],
        ["connectivity.gnss_lost", "connectivity.cellular_lost"],
        ["connectivity.restored"],
        ["device.heartbeat"],
        ["device.heartbeat", "connectivity.gnss_lost"],
    ],
)
@pytest.mark.parametrize("updated", [False, True], ids=["created", "updated"])
def test_inv02_incident_from_only_connectivity_or_heartbeats_is_rejected(
    cloud: kit.Cloud, fa: kit.EventFactory, kinds: list[str], updated: bool
) -> None:
    """INV-02 en la nube (§4.5): un incidente cuyas fuentes son solo `connectivity.*` o
    latidos es `rejected` con `invalid`, aunque las fuentes existan."""
    sources = [fa.ev(k) for k in kinds]
    assert _statuses(cloud.send(sources)) == ["accepted"] * len(sources)
    incident = fa.incident(sources, updated=updated)
    assert _is_invalid(_acks(cloud.send([incident]))[0])
    assert incident["event_id"] not in cloud.stored_ids()


def test_inv02_one_real_source_is_enough(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    lost = fa.ev("connectivity.cellular_lost")
    panic = fa.ev("panic.pressed")
    incident = fa.incident([lost, panic], causation=panic["event_id"])
    assert _acks(cloud.send([lost, panic, incident])) == [ACCEPTED] * 3


def test_simulation_source_is_rejected_outside_simulation(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    event = fa.ev(source="simulation")
    assert _is_invalid(_acks(cloud.send([event]))[0])
    assert cloud.stored_ids() == []


@pytest.mark.parametrize("env", ["production", "", "SIMULATION", "simulation "])
def test_simulation_source_needs_exactly_guardian_env_simulation(
    tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    monkeypatch.setenv("GUARDIAN_ENV", env)
    c = kit.Cloud(tmp_path / "cloud", clock)
    fa = kit.EventFactory(c.creds["a"], base=5)
    assert _is_invalid(_acks(c.send([fa.ev(source="simulation")]))[0])


def test_simulation_source_is_accepted_with_guardian_env_simulation(
    tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    c = kit.Cloud(tmp_path / "cloud", clock)
    fa = kit.EventFactory(c.creds["a"], base=6)
    assert _acks(c.send([fa.ev(source="simulation")])) == [ACCEPTED]


# ---------------------------------------------------------------------------
# Límite de tasa por dispositivo (429)
# ---------------------------------------------------------------------------


@pytest.fixture
def limited(tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch) -> kit.Cloud:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    return kit.Cloud(tmp_path / "limited", clock, rate_capacity=2, rate_refill_per_s=1.0)


def test_rate_limit_answers_429_with_retry_after(limited: kit.Cloud) -> None:
    fa = kit.EventFactory(limited.creds["a"], base=7)
    assert limited.send([fa.ev()]).status == 200
    assert limited.send([fa.ev()]).status == 200
    third = fa.ev()
    reply = limited.send([third])
    assert reply.status == 429
    retry = reply.headers["retry-after"]
    assert retry.isdigit()
    assert int(retry) >= 1
    assert third["event_id"] not in limited.stored_ids()
    kit.advance(limited.clock, int(retry))
    assert _acks(limited.send([third])) == [ACCEPTED]


def test_rate_limit_is_per_device(limited: kit.Cloud) -> None:
    fa = kit.EventFactory(limited.creds["a"], base=8)
    fb = kit.EventFactory(limited.creds["b"], base=9)
    for _ in range(2):
        assert limited.send([fa.ev()]).status == 200
    assert limited.send([fa.ev()]).status == 429
    assert limited.send([fb.ev()], cred="b").status == 200


def test_unauthenticated_requests_do_not_drain_a_device_bucket(limited: kit.Cloud) -> None:
    """AMBIGÜEDAD S4A-22: el balde es del dispositivo autenticado; quien solo pone
    `X-Guardian-Device` de otro no puede dejarlo sin cupo."""
    fa = kit.EventFactory(limited.creds["a"], base=10)
    for _ in range(5):
        assert limited.send([fa.ev()], sign_with=kit.Key.generate()).status == 401
    assert limited.send([fa.ev()]).status == 200


# ---------------------------------------------------------------------------
# Hook de fallas (solo en pruebas)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("forced", [500, 503, 429])
def test_fault_hook_forces_a_status_and_stores_nothing(
    tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch, forced: int
) -> None:
    """§4.5: "un hook de fallas solo en pruebas responde 429, 500 o se demora".
    AMBIGÜEDAD S4A-23: `fault_hook(device_id) -> int | None`; `None` es sin falla."""
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    plan = [forced, None]
    seen: list[str] = []

    def hook(device_id: str) -> int | None:
        seen.append(device_id)
        return plan.pop(0) if plan else None

    c = kit.Cloud(tmp_path / "faults", clock, fault_hook=hook)
    fa = kit.EventFactory(c.creds["a"], base=11)
    event = fa.ev()
    assert c.send([event]).status == forced
    assert c.stored_ids() == []
    assert _acks(c.send([event])) == [ACCEPTED]
    assert seen[:2] == ["sim-edge-01", "sim-edge-01"]


@pytest.mark.parametrize(
    "path", ["/v1/faults", "/faults", "/v1/test/faults", "/v1/devices/sim-edge-01/faults"]
)
def test_fault_hook_is_not_exposed_over_http(
    cloud: kit.Cloud, fa: kit.EventFactory, path: str
) -> None:
    body = json.dumps({"status": 500}).encode()
    for method in ("POST", "PUT", "GET"):
        headers: Mapping[str, str] = {"Content-Type": "application/json"}
        reply = kit.asgi_request(cloud.app, method, path, headers=headers, body=body)
        assert reply.status in {401, 403, 404, 405}
    assert _acks(cloud.send([fa.ev()])) == [ACCEPTED]
