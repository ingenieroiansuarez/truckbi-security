"""Kit de los tests de especificación del PR A del Sprint 4 (outbox, sincronización, transporte
y mock-cloud).

Lo escribe el especificador desde la documentación, sin mirar la implementación
(METODOLOGIA §3.1). El autor no lo modifica: si cree que algo está mal, lo reporta y decide
ian. Vive en `tests/_support/` porque con `--import-mode=importlib` los módulos de test no
pueden importarse entre sí y `tests/spec/conftest.py` es de sprints anteriores.

Todo es sintético: los identificadores son `sim-*`, los UUID tienen ceros y las llaves Ed25519
se generan en cada corrida (ADR-0018: nunca se guarda una llave privada en el repo).

El firmante de aquí es un **oráculo independiente** de ADR-0018: arma la cadena
`GUARDIAN-REQ-V1` a mano desde el documento. Los specs lo usan para hablarle a la nube y para
verificar lo que firma `HttpCloudTransport`.

Nombres que se esperan del código de producción (ver las ambigüedades S4A-NN del informe):

- `guardian_mock_cloud.create_app(*, registry, store, clock, max_schema_version="1.2",
  rate_capacity=..., rate_refill_per_s=..., fault_hook=None)`: la app FastAPI.
- `guardian_mock_cloud.DeviceRecord(device_id, tenant_id, vehicle_id, public_key,
  authorized_device_ids)`: una entrada del registro sintético (`public_key`: los 32 bytes
  crudos de la llave pública Ed25519).
- `guardian_mock_cloud.CloudStore.open(path)`: el store SQLite propio de la nube, con
  `close()`, `events()` (los `GuardianEvent` aceptados, en orden de aceptación) y `anomalies()` (con
  `kind`, `event_id` y `device_id`).
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

# ---------------------------------------------------------------------------
# ADR-0018: firma de peticiones
# ---------------------------------------------------------------------------

SIGNING_PREFIX = "GUARDIAN-REQ-V1"
WINDOW_S = 300
H_DEVICE = "X-Guardian-Device"
H_TIMESTAMP = "X-Guardian-Timestamp"
H_NONCE = "X-Guardian-Nonce"
H_SIGNATURE = "X-Guardian-Signature"
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def fmt_ts(at: datetime) -> str:
    """`AAAA-MM-DDTHH:MM:SSZ`, en segundos (ADR-0018)."""
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def signing_string(method: str, path: str, timestamp: str, nonce: str, body: bytes) -> bytes:
    """La cadena de ADR-0018, separada por `\\n`, sin `\\n` final, en UTF-8."""
    digest = hashlib.sha256(body).hexdigest()
    return "\n".join([SIGNING_PREFIX, method.upper(), path, timestamp, nonce, digest]).encode(
        "utf-8"
    )


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@dataclass(frozen=True)
class Key:
    """Llave Ed25519 sintética, generada en la corrida."""

    private: Ed25519PrivateKey

    @classmethod
    def generate(cls) -> Key:
        return cls(Ed25519PrivateKey.generate())

    @property
    def private_raw(self) -> bytes:
        return self.private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())

    @property
    def public(self) -> Ed25519PublicKey:
        return self.private.public_key()

    @property
    def public_raw(self) -> bytes:
        return self.public.public_bytes(Encoding.Raw, PublicFormat.Raw)

    def sign(self, message: bytes) -> str:
        return b64url(self.private.sign(message))


def verify_signature(public_raw: bytes, message: bytes, signature_b64url: str) -> bool:
    from cryptography.exceptions import InvalidSignature

    public = Ed25519PublicKey.from_public_bytes(public_raw)
    try:
        public.verify(b64url_decode(signature_b64url), message)
    except InvalidSignature:
        return False
    return True


class NonceSource:
    """Nonces válidos y distintos (16 a 64 caracteres `[A-Za-z0-9_-]`)."""

    def __init__(self, prefix: str = "spec") -> None:
        self._prefix = prefix
        self._n = 0

    def __call__(self) -> str:
        self._n += 1
        return f"{self._prefix}-nonce-{self._n:012d}"


def signed_headers(
    key: Key,
    device_id: str,
    method: str,
    path: str,
    body: bytes,
    *,
    at: datetime,
    nonce: str,
) -> dict[str, str]:
    timestamp = fmt_ts(at)
    return {
        H_DEVICE: device_id,
        H_TIMESTAMP: timestamp,
        H_NONCE: nonce,
        H_SIGNATURE: key.sign(signing_string(method, path, timestamp, nonce, body)),
        "Content-Type": "application/json",
    }


def batch_path(device_id: str) -> str:
    return f"/v1/devices/{device_id}/events:batch"


# ---------------------------------------------------------------------------
# Credenciales y registro sintético (ADR-0018, S4-03)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Cred:
    device_id: str
    tenant_id: str
    vehicle_id: str
    sources: tuple[str, ...]
    key: Key = field(default_factory=Key.generate)

    @property
    def authorized(self) -> frozenset[str]:
        return frozenset({self.device_id, *self.sources})


def default_creds() -> dict[str, Cred]:
    """`a`: el edge del vehículo 01 del tenant `sim-tenant`; `a3`: otro vehículo del mismo
    tenant; `b`: un edge de otro tenant."""
    return {
        "a": Cred("sim-edge-01", "sim-tenant", "sim-vehicle-01", ("sim-device-01",)),
        "a3": Cred("sim-edge-03", "sim-tenant", "sim-vehicle-03", ("sim-device-03",)),
        "b": Cred("sim-edge-02", "sim-tenant-b", "sim-vehicle-02", ("sim-device-02",)),
    }


def registry_for(creds: Iterable[Cred]) -> list[Any]:
    from guardian_mock_cloud import DeviceRecord

    return [
        DeviceRecord(
            device_id=c.device_id,
            tenant_id=c.tenant_id,
            vehicle_id=c.vehicle_id,
            public_key=c.key.public_raw,
            authorized_device_ids=c.authorized,
        )
        for c in creds
    ]


# ---------------------------------------------------------------------------
# Eventos sintéticos (dict JSON) con fuentes de producción
# ---------------------------------------------------------------------------


def synth_uuid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012x}"


BOOT = synth_uuid(0xB0C0)
SESSION = synth_uuid(0x5E55)
OPERATOR_REF = "opr-" + "0" * 31 + "2"
HEX64 = "0" * 63 + "1"

# Fuente de producción por tipo (nunca `simulation`: el ingest de producción la rechaza).
PROD_SOURCE: dict[str, str] = {
    "door.opened": "sensor_board",
    "door.closed": "sensor_board",
    "panic.pressed": "sensor_board",
    "tamper.detected": "sensor_board",
    "power.main_lost": "sensor_board",
    "power.main_restored": "sensor_board",
    "power.low_battery": "sensor_board",
    "connectivity.cellular_lost": "edge",
    "connectivity.gnss_lost": "edge",
    "connectivity.restored": "edge",
    "motion.changed": "teltonika",
    "ignition.changed": "teltonika",
    "camera.person_detected": "camera",
    "clock.tick": "edge",
    "device.heartbeat": "edge",
    "incident.created": "edge",
    "incident.updated": "edge",
    "security.state_changed": "edge",
}

PAYLOADS: dict[str, dict[str, Any]] = {
    "door.opened": {"door": "driver", "sensor_id": "door-driver"},
    "door.closed": {"door": "driver", "sensor_id": "door-driver"},
    "panic.pressed": {"input_id": "panic-under-dash", "mode": "silent"},
    "tamper.detected": {"sensor_id": "enclosure-1", "kind": "enclosure_open"},
    "power.main_lost": {"main_voltage_mv": 0, "backup_soc_pct": 90},
    "power.main_restored": {"main_voltage_mv": 24000, "backup_soc_pct": 90},
    "power.low_battery": {"main_voltage_mv": None, "backup_soc_pct": 5},
    "connectivity.cellular_lost": {"link": "cellular", "signal_dbm": None},
    "connectivity.gnss_lost": {"link": "gnss", "signal_dbm": None},
    "connectivity.restored": {"link": "cellular", "signal_dbm": -80},
    "motion.changed": {"moving": True, "speed_kph": 42.5},
    "ignition.changed": {"ignition_on": True},
    "camera.person_detected": {
        "camera_id": "cam-cabin",
        "confidence": 0.8,
        "bbox": [0.1, 0.1, 0.5, 0.9],
        "model_id": "person-det@0123456789ab",
    },
    "clock.tick": {"due_at": "2026-01-01T00:10:00Z"},
    "device.heartbeat": {
        "uptime_s": 3600,
        "security_state": "NORMAL",
        "connectivity_state": "ONLINE",
        "power_state": "MAIN",
        "health_state": "HEALTHY",
        "config_version": 1,
        "outbox_backlog": 0,
    },
    "security.state_changed": {
        "dimension": "connectivity",
        "from_state": "ONLINE",
        "to_state": "DEGRADED",
        "rule_id": "R-020",
        "rule_version": 1,
        "cause_event_ids": [synth_uuid(0xC0FFEE)],
    },
}

CONNECTIVITY_OR_HEARTBEAT = frozenset(
    {
        "connectivity.cellular_lost",
        "connectivity.gnss_lost",
        "connectivity.restored",
        "device.heartbeat",
    }
)

# ADR-0010 regla 2, lista cerrada de evidencia; METODOLOGIA §9 INV-02: "Solo cuenta como
# 'otra evidencia' la de la lista cerrada de ADR-0010 (regla 2)". Copiada de la ADR, no del
# código; el spec comprueba que el dominio usa la misma lista.
EVIDENCE_TYPES = frozenset(
    {
        "door.opened",
        "tamper.detected",
        "power.main_lost",
        "identity.failed",
        "panic.pressed",
    }
)


class EventFactory:
    """Eventos JSON (dict) válidos para la credencial `cred`, con `event_id` y secuencia
    propios por dispositivo. `base` separa los `event_id` de dos fábricas."""

    def __init__(self, cred: Cred, base: int = 0) -> None:
        self.cred = cred
        self.base = base
        self._n = 0
        self._sequence: dict[str, int] = {}

    def ev(
        self,
        event_type: str = "ignition.changed",
        payload: Mapping[str, Any] | None = None,
        *,
        device_id: str | None = None,
        **envelope: Any,
    ) -> dict[str, Any]:
        device = device_id or (
            self.cred.device_id if event_type in _EDGE_TYPES else self.cred.sources[0]
        )
        number = self._n
        self._n += 1
        sequence = self._sequence.get(device, 0)
        self._sequence[device] = sequence + 1
        event: dict[str, Any] = {
            "schema_version": "1.2" if event_type == "clock.tick" else "1.0",
            "event_id": synth_uuid(0xC000_0000 + self.base * 0x10_0000 + number),
            "tenant_id": self.cred.tenant_id,
            "device_id": device,
            "vehicle_id": self.cred.vehicle_id,
            "boot_id": BOOT,
            "sequence": sequence,
            "occurred_at": "2026-01-01T00:00:00Z",
            "clock_uncertainty_ms": 0,
            "event_type": event_type,
            "source": PROD_SOURCE[event_type],
            "payload": copy.deepcopy(
                dict(payload) if payload is not None else PAYLOADS[event_type]
            ),
        }
        event.update(envelope)
        return event

    def incident(
        self,
        sources: Sequence[Mapping[str, Any] | str],
        *,
        updated: bool = False,
        causation: str | None = None,
        **overrides: Any,
    ) -> dict[str, Any]:
        """`incident.created` (o `incident.updated` sin cierre) con esas fuentes. Por defecto
        `causation_id` es la primera fuente (PROTOCOLO §1: `causation_id` ∈ fuentes)."""
        ids = [s if isinstance(s, str) else s["event_id"] for s in sources]
        payload: dict[str, Any] = {
            "incident_id": synth_uuid(0x1C1D_0000 + self._n),
            "kind": "panic",
            "severity": "critical",
            "status": "acknowledged" if updated else "open",
            "security_state": "INCIDENT",
            "rule_id": "R-001",
            "rule_version": 1,
            "source_event_ids": ids,
        }
        payload.update(overrides)
        event_type = "incident.updated" if updated else "incident.created"
        envelope: dict[str, Any] = {}
        cause = causation if causation is not None else (ids[0] if ids else None)
        if cause is not None:
            envelope["causation_id"] = cause
        return self.ev(event_type, payload, **envelope)


_EDGE_TYPES = frozenset(
    {
        "clock.tick",
        "device.heartbeat",
        "incident.created",
        "incident.updated",
        "security.state_changed",
        "connectivity.cellular_lost",
        "connectivity.gnss_lost",
        "connectivity.restored",
    }
)


def compact(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def batch_body(events: Sequence[Mapping[str, Any] | bytes]) -> bytes:
    parts = [e if isinstance(e, bytes) else compact(e) for e in events]
    return b'{"events":[' + b",".join(parts) + b"]}"


# ---------------------------------------------------------------------------
# La nube por HTTP (httpx sobre ASGI, sin red)
# ---------------------------------------------------------------------------


@dataclass
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body)

    @property
    def acks(self) -> list[dict[str, Any]]:
        data = self.json()
        assert isinstance(data, dict)
        assert set(data) == {"acks"}, data
        return list(data["acks"])


def asgi_request(
    app: Any, method: str, path: str, *, headers: Mapping[str, str], body: bytes
) -> Reply:
    import httpx

    async def run() -> Reply:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://mock-cloud.test") as c:
            response = await c.request(method, path, headers=dict(headers), content=body)
            return Reply(
                response.status_code,
                {k.lower(): v for k, v in response.headers.items()},
                response.content,
            )

    return asyncio.run(run())


class Cloud:
    """Una mock-cloud nueva con su store en `directory` y el reloj virtual `clock`."""

    def __init__(
        self,
        directory: Path,
        clock: Any,
        creds: Mapping[str, Cred] | None = None,
        **app_kwargs: Any,
    ) -> None:
        from guardian_mock_cloud import CloudStore, create_app

        self.creds = dict(creds or default_creds())
        self.clock = clock
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.store = CloudStore.open(directory / "cloud.db")
        app_kwargs.setdefault("rate_capacity", 1_000_000)
        app_kwargs.setdefault("rate_refill_per_s", 1_000.0)
        self.app = create_app(
            registry=registry_for(self.creds.values()),
            store=self.store,
            clock=clock,
            **app_kwargs,
        )
        self.nonce = NonceSource()

    def post(
        self,
        body: bytes,
        *,
        cred: str = "a",
        path_device: str | None = None,
        at: datetime | None = None,
        nonce: str | None = None,
        sign_with: Key | None = None,
        header_overrides: Mapping[str, str | None] | None = None,
        method: str = "POST",
        signed_path: str | None = None,
    ) -> Reply:
        """Firma y envía un lote como lo haría el edge de `cred`."""
        c = self.creds[cred]
        path = batch_path(path_device or c.device_id)
        headers = signed_headers(
            sign_with or c.key,
            c.device_id,
            method,
            signed_path or path,
            body,
            at=at if at is not None else self.clock.now(),
            nonce=nonce or self.nonce(),
        )
        for name, value in (header_overrides or {}).items():
            if value is None:
                headers.pop(name, None)
            else:
                headers[name] = value
        return asgi_request(self.app, method, path, headers=headers, body=body)

    def send(self, events: Sequence[Mapping[str, Any] | bytes], **kwargs: Any) -> Reply:
        return self.post(batch_body(events), **kwargs)

    def stored_ids(self) -> list[str]:
        return [str(e.event_id) for e in self.store.events()]


def advance(clock: Any, seconds: float) -> None:
    clock.advance(timedelta(seconds=seconds))
