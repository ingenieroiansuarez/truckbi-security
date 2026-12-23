"""Corre **dentro** del contenedor del edge (por la entrada estándar): firma con su llave y llama
a la nube por la red interna, por el puerto de salida oficial. Imprime un JSON con lo que vio."""

import base64
import json
import secrets
import socket
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from guardian_adapters.cloud import OutboundPort, RouteDenied, signing_string

BASE = "http://cloud:8080"
KEY = base64.urlsafe_b64decode(Path("/run/guardian/edge/device.key").read_text().strip() + "=")
SIGNER = Ed25519PrivateKey.from_private_bytes(KEY)


def call(port: OutboundPort, method: str, path: str, body: bytes = b"") -> tuple[int, object]:
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    nonce = secrets.token_urlsafe(24)
    signature = SIGNER.sign(signing_string(method, path, at, nonce, body))
    headers = {
        "X-Guardian-Device": "sim-edge-01",
        "X-Guardian-Timestamp": at,
        "X-Guardian-Nonce": nonce,
        "X-Guardian-Signature": base64.urlsafe_b64encode(signature).rstrip(b"=").decode(),
    }
    reply = port.request(method, BASE + path, headers=headers, content=body)
    return reply.status_code, reply.json()


def heartbeat() -> bytes:
    event = {
        "schema_version": "1.0",
        "event_id": str(uuid4()),
        "tenant_id": "sim-tenant",
        "device_id": "sim-edge-01",
        "vehicle_id": "sim-vehicle-01",
        "boot_id": str(uuid4()),
        "sequence": 1_000_000,
        "occurred_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "clock_uncertainty_ms": 0,
        "event_type": "device.heartbeat",
        "source": "edge",
        "payload": {
            "security_state": "NORMAL",
            "connectivity_state": "ONLINE",
            "power_state": "MAIN",
            "health_state": "HEALTHY",
            "config_version": 1,
            "outbox_backlog": 0,
            "uptime_s": 60,
        },
    }
    return json.dumps({"events": [event]}).encode()


def reaches(host: str, port: int) -> bool:
    try:
        socket.create_connection((host, port), timeout=3).close()
    except OSError:
        return False
    return True


def denied(port: OutboundPort, path: str) -> bool:
    try:
        port.request("POST", BASE + path, headers={}, content=b"")
    except RouteDenied:
        return True
    return False


def main() -> None:
    status = "/v1/vehicles/sim-vehicle-01/guardian/status"
    with httpx.Client(timeout=10, trust_env=False) as client:
        port = OutboundPort(client)
        out = {
            "config": call(port, "GET", "/v1/devices/sim-edge-01/config"),
            "before": call(port, "GET", status),
            "batch": call(port, "POST", "/v1/devices/sim-edge-01/events:batch", heartbeat()),
            "after": call(port, "GET", status),
            "foreign_config": call(port, "GET", "/v1/devices/sim-edge-02/config"),
            "foreign_status": call(port, "GET", "/v1/vehicles/sim-vehicle-02/guardian/status"),
            "denied": denied(port, "/v1/vehicles/sim-vehicle-01/immobilize"),
        }
    out["internet"] = reaches("1.1.1.1", 443)
    print(json.dumps(out))


main()
