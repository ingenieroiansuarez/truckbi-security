"""Verificación de la credencial del dispositivo (ADR-0018).

Orden: el dispositivo existe, el timestamp está en la ventana, la firma vale y el nonce no se
usó. Cualquier falla de esos cuatro pasos es el mismo 401; este módulo solo dice sí o no.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from guardian_mock_cloud._store import CloudStore

__all__ = ["WINDOW", "DeviceRecord", "authenticate"]

SIGNING_PREFIX = "GUARDIAN-REQ-V1"
WINDOW = timedelta(seconds=300)
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_NONCE = re.compile(r"[A-Za-z0-9_-]{16,64}")
_SIGNATURE = re.compile(r"[A-Za-z0-9_-]{86}")


@dataclass(frozen=True, slots=True)
class DeviceRecord:
    """Una entrada del registro: la llave pública (32 bytes crudos) y lo que autoriza."""

    device_id: str
    tenant_id: str
    vehicle_id: str
    public_key: bytes
    authorized_device_ids: frozenset[str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "authorized_device_ids", frozenset(self.authorized_device_ids))
        Ed25519PublicKey.from_public_bytes(self.public_key)


def authenticate(  # noqa: PLR0913 - lo que entra en la verificación (ADR-0018)
    *,
    registry: Mapping[str, DeviceRecord],
    store: CloudStore,
    headers: Mapping[str, str],
    method: str,
    path: str,
    body: bytes,
    now: datetime,
) -> DeviceRecord | None:
    """El registro del dispositivo si la petición está autenticada; si no, ``None``."""
    device = headers.get("x-guardian-device", "")
    timestamp = headers.get("x-guardian-timestamp", "")
    nonce = headers.get("x-guardian-nonce", "")
    signature = headers.get("x-guardian-signature", "")
    record = registry.get(device)
    if record is None:
        return None
    at = _parse_timestamp(timestamp)
    if at is None or abs(now - at) > WINDOW or _NONCE.fullmatch(nonce) is None:
        return None
    if not _verify(record.public_key, signature, method, path, timestamp, nonce, body):
        return None
    if not store.spend_nonce(device, nonce, now, at + 2 * WINDOW):
        return None
    return record


def _parse_timestamp(text: str) -> datetime | None:
    if _TIMESTAMP.fullmatch(text) is None:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def _verify(  # noqa: PLR0913, PLR0917 - los seis campos de la cadena firmada
    public_key: bytes,
    signature: str,
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body: bytes,
) -> bool:
    if _SIGNATURE.fullmatch(signature) is None:
        return False
    # 86 caracteres del alfabeto base64url siempre decodifican a los 64 bytes de la firma.
    raw = base64.urlsafe_b64decode(signature + "==")
    digest = hashlib.sha256(body).hexdigest()
    message = "\n".join((SIGNING_PREFIX, method, path, timestamp, nonce, digest))
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(raw, message.encode("utf-8"))
    except InvalidSignature:
        return False
    return True
