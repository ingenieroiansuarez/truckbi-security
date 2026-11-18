"""L1 (autor): `guardian_mock_cloud`, los bordes que los specs no tocan."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from guardian_mock_cloud import CloudStore, DeviceRecord, _auth, _ingest, create_app
from guardian_mock_cloud.app import MAX_BODY_BYTES, _Buckets, _raw_path

T0 = datetime(2026, 1, 1, tzinfo=UTC)


class Clock:
    def now(self) -> datetime:
        return T0


@pytest.fixture
def store(tmp_path: Path) -> Iterator[CloudStore]:
    with CloudStore.open(tmp_path / "cloud.db") as opened:
        yield opened


def _record() -> DeviceRecord:
    public = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return DeviceRecord(
        "sim-edge-01", "sim-tenant", "sim-vehicle-01", public, {"sim-edge-01", "sim-device-01"}
    )  # type: ignore[arg-type]


# ---------------------------------------------------------------- registro y app


def test_device_record_freezes_the_authorized_list() -> None:
    assert _record().authorized_device_ids == frozenset({"sim-edge-01", "sim-device-01"})


def test_device_record_rejects_a_bad_public_key() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - lo lanza cryptography
        DeviceRecord("d", "t", "v", b"short", frozenset())


@pytest.mark.parametrize("version", ["1.01", "2.0", "1", "1.1000"])
def test_create_app_rejects_a_bad_announced_version(store: CloudStore, version: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
        create_app(registry=[], store=store, clock=Clock(), max_schema_version=version)


@pytest.mark.parametrize(("capacity", "refill"), [(0, 1.0), (1, 0.0), (1, -1.0)])
def test_rate_limit_needs_capacity_and_refill(capacity: float, refill: float) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
        _Buckets(capacity, refill)


def test_bucket_ignores_a_clock_that_goes_back() -> None:
    buckets = _Buckets(1, 1.0)
    later = T0.replace(minute=1)
    assert buckets.take("d", later) is None
    assert buckets.take("d", T0) == 1


def test_raw_path_falls_back_to_the_decoded_path() -> None:
    assert _raw_path({"path": "/v1/x"}) == "/v1/x"
    assert _raw_path({"raw_path": b"/v1/y?q=1", "path": "/v1/x"}) == "/v1/y"


def _asgi(app: Any, content: Any, headers: dict[str, str]) -> httpx.Response:
    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://cloud.test") as c:
            return await c.post(
                "/v1/devices/sim-edge-01/events:batch", headers=headers, content=content
            )

    return asyncio.run(run())


def test_streamed_body_over_8_mib_is_413_without_content_length(store: CloudStore) -> None:
    app = create_app(registry=[_record()], store=store, clock=Clock())

    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(9):
            yield b" " * (1024 * 1024)

    reply = _asgi(app, chunks(), {})
    assert reply.status_code == 413
    assert MAX_BODY_BYTES == 8 * 1024 * 1024


def test_declared_content_length_over_8_mib_is_413(store: CloudStore) -> None:
    app = create_app(registry=[_record()], store=store, clock=Clock())
    reply = _asgi(app, b"{}", {"Content-Length": str(MAX_BODY_BYTES + 1)})
    assert reply.status_code == 413


# ---------------------------------------------------------------- autenticación


@pytest.mark.parametrize("text", ["2026-02-30T00:00:00Z", "2026-13-01T00:00:00Z"])
def test_timestamp_with_the_right_shape_but_no_date_is_rejected(text: str) -> None:
    assert _auth._parse_timestamp(text) is None


def test_signature_of_the_wrong_length_is_rejected() -> None:
    assert not _auth._verify(_record().public_key, "A" * 85, "POST", "/", "t", "n", b"")


# ---------------------------------------------------------------- sobre del lote


@pytest.mark.parametrize(
    "body",
    [
        b'{"events":[{}],"other":1}',
        b'{"events":[{}]} x',
        b'{"events":[{}] ',
        b'{"events":[{} {}]}',
        b'{"events" [{}]}',
        b'{"events":{}}',
        b"{3:[{}]}",
        b"\xff",
        b'{"events":[' + b"[" * 100_000 + b"]}",
        b'{"events":[' + b"{}," * 500 + b"{}]}",
    ],
    ids=[
        "extra-key",
        "trailing",
        "unclosed",
        "no-comma",
        "no-colon",
        "object",
        "number-key",
        "utf8",
        "deep",
        "501",
    ],
)
def test_envelope_errors(body: bytes) -> None:
    with pytest.raises(_ingest.BadEnvelopeError):
        _ingest.split_envelope(body)


def test_envelope_accepts_json_whitespace_and_keeps_each_slice() -> None:
    items = _ingest.split_envelope(b' \t{\r\n"events" : [ {"a":1} ,\n{"b" : 2} ] }\n')
    assert [i.data for i in items] == [b'{"a":1}', b'{"b" : 2}']


def test_authorize_skips_what_is_not_an_object() -> None:
    _ingest.authorize(_ingest.split_envelope(b'{"events":[3,"x",[]]}'), _record())


@pytest.mark.parametrize(
    ("loose", "expected"),
    [
        ({"event_id": "not-a-uuid"}, "00000000-0000-0000-0000-000000000000"),
        ({"event_id": 3}, "00000000-0000-0000-0000-000000000000"),
        ([], "00000000-0000-0000-0000-000000000000"),
        (
            {"event_id": "00000000-0000-4000-8000-00000000000A"},
            "00000000-0000-4000-8000-00000000000a",
        ),
    ],
)
def test_ack_of_an_unreadable_event_names_the_nil_uuid(loose: Any, expected: str) -> None:
    assert _ingest._loose_id(loose) == expected


def test_version_that_is_not_text_goes_to_the_contract() -> None:
    _ingest._check_version({"schema_version": 1.3}, 0)
    _ingest._check_version([], 0)


# ---------------------------------------------------------------- store


def test_batch_rolls_back_on_error(store: CloudStore) -> None:
    from guardian_contracts import validate_event

    event = validate_event(_event())

    def body() -> None:
        with store.batch("sim-tenant") as batch:
            batch.add(event)
            raise RuntimeError

    with pytest.raises(RuntimeError):
        body()
    assert store.events() == []


def test_nonce_transaction_rolls_back_on_error(store: CloudStore) -> None:
    with pytest.raises(AttributeError):
        store.spend_nonce("d", "n" * 16, T0, None)  # type: ignore[arg-type]
    assert store.spend_nonce("d", "n" * 16, T0, T0)


def test_expired_nonces_are_purged(store: CloudStore) -> None:
    assert store.spend_nonce("d", "n" * 16, T0, T0)
    assert not store.spend_nonce("d", "n" * 16, T0, T0)
    assert store.spend_nonce("d", "n" * 16, T0.replace(second=1), T0.replace(second=2))


def _event(**override: Any) -> dict[str, Any]:
    event = {
        "schema_version": "1.0",
        "event_id": "00000000-0000-4000-8000-000000000001",
        "tenant_id": "sim-tenant",
        "device_id": "sim-device-01",
        "vehicle_id": "sim-vehicle-01",
        "boot_id": "00000000-0000-4000-8000-00000000b001",
        "sequence": 0,
        "occurred_at": "2026-01-01T00:00:00Z",
        "clock_uncertainty_ms": 0,
        "event_type": "ignition.changed",
        "source": "teltonika",
        "payload": {"ignition_on": True},
    }
    event.update(override)
    return event


def test_closing_an_incident_is_left_for_the_signed_operator_action(store: CloudStore) -> None:
    """ADR-0010: el cierre exige la acción firmada del operador, que llega en el PR C; hasta
    entonces la nube no acepta ningún cierre."""
    from guardian_contracts import validate_event

    panic = _event(
        event_type="panic.pressed",
        source="sensor_board",
        payload={"input_id": "panic-1", "mode": "silent"},
    )
    closed = _event(
        event_id="00000000-0000-4000-8000-000000000002",
        event_type="incident.updated",
        source="edge",
        device_id="sim-edge-01",
        causation_id=panic["event_id"],
        payload={
            "incident_id": "00000000-0000-4000-8000-0000000001c1",
            "kind": "panic",
            "severity": "critical",
            "status": "closed",
            "security_state": "NORMAL",
            "source_event_ids": [panic["event_id"]],
            "action_event_id": "00000000-0000-4000-8000-0000000000ac",
        },
    )
    validate_event(closed)  # el contrato lo admite; lo frena el ingest
    body = json.dumps({"events": [panic, closed]}).encode()
    items = _ingest.split_envelope(body)
    with store.batch("sim-tenant") as batch:
        acks = _ingest.ingest(items, _record(), batch, max_minor=2, simulation=False)
    assert [a.to_json() for a in acks][1] == {
        "event_id": closed["event_id"],
        "status": "rejected",
        "code": "invalid",
        "reason": "close_not_supported",
    }
