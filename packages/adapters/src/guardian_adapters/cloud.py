"""Salida del edge a la nube (SPRINT-04-PLAN §4.4, ADR-0018).

Toda petición pasa por :class:`OutboundPort`, que solo deja salir la lista permitida y
rechaza, antes de abrir conexión, cualquier ruta con una palabra de la lista negativa
(INV-01 b y c). :class:`HttpCloudTransport` firma cada lote con la llave Ed25519 del
dispositivo. Nunca hay aquí una orden al vehículo (CLAUDE.md regla 1, ADR-0007).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote
from uuid import UUID

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

__all__ = [
    "ACK_CODES",
    "ACK_STATUSES",
    "Ack",
    "BatchResponse",
    "DeviceCredential",
    "HttpCloudTransport",
    "OutboundPort",
    "RouteDenied",
    "TransportError",
    "signing_string",
]

_log = logging.getLogger(__name__)

SIGNING_PREFIX = "GUARDIAN-REQ-V1"
H_DEVICE = "X-Guardian-Device"
H_TIMESTAMP = "X-Guardian-Timestamp"
H_NONCE = "X-Guardian-Nonce"
H_SIGNATURE = "X-Guardian-Signature"

# Lista permitida del PR A: solo el lote de eventos. La ruta se compara cruda, sin decodificar.
_ALLOWED = (("POST", re.compile(r"/v1/devices/[a-z0-9][a-z0-9-]{0,62}/events:batch")),)
# Lista negativa (INV-01 c): ninguna ruta ni query que las contenga sale, sea cual sea la forma.
NEGATIVE_WORDS = (
    "immobiliz",
    "inmoviliz",
    "engine",
    "ignition",
    "lock",
    "command",
    "actuat",
    "relay",
    "output",
)

ACK_STATUSES = frozenset({"accepted", "duplicate", "rejected"})
ACK_CODES = frozenset({"invalid", "unsupported_version"})


class TransportError(Exception):
    """La petición no llegó o la respuesta no se pudo leer: no confirma nada."""


class RouteDenied(Exception):  # noqa: N818 - nombre del contrato (SPRINT-04-PLAN §4.4)
    """El puerto de salida no deja pasar ese método y ruta."""


@dataclass(frozen=True, slots=True)
class DeviceCredential:
    """La identidad del dispositivo: su ``device_id`` y los 32 bytes de su llave privada."""

    device_id: str
    private_key: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if len(self.private_key) != 32:
            raise ValueError("la llave privada Ed25519 son 32 bytes")


@dataclass(frozen=True, slots=True)
class Ack:
    event_id: UUID
    status: str
    code: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class BatchResponse:
    status: int
    acks: tuple[Ack, ...] = ()
    retry_after_s: int | None = None


def signing_string(method: str, path: str, timestamp: str, nonce: str, body: bytes) -> bytes:
    """La cadena que se firma (ADR-0018)."""
    digest = hashlib.sha256(body).hexdigest()
    return "\n".join((SIGNING_PREFIX, method, path, timestamp, nonce, digest)).encode("ascii")


def _denied(method: str, url: httpx.URL) -> str | None:
    raw = url.raw_path.decode("ascii", "replace")
    path, _, query = raw.partition("?")
    text = (raw + "\n" + unquote(raw)).lower()
    if any(word in text for word in NEGATIVE_WORDS):
        return "lista negativa"
    if query or not any(m == method and p.fullmatch(path) for m, p in _ALLOWED):
        return "fuera de la lista permitida"
    return None


class OutboundPort:
    """El único camino de salida del edge (INV-01 b y c). Nunca sigue una redirección,
    aunque el cliente lo tenga activado: la ruta a la que apunta no pasó por la lista
    permitida (ADV-0013-56). Un 3xx vuelve como respuesta, que el cliente trata como fallo."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def request(
        self, method: str, url: str, *, headers: Mapping[str, str], content: bytes
    ) -> httpx.Response:
        target = httpx.URL(url)
        reason = _denied(method, target)
        if reason is not None:
            _log.warning("salida denegada (%s): %s %s", reason, method, target.path)
            raise RouteDenied(reason)
        return self._client.request(
            method, target, headers=dict(headers), content=content, follow_redirects=False
        )


class HttpCloudTransport:
    """Sube un lote firmado y lee los ACK (PROTOCOLO_EVENTOS §3)."""

    def __init__(self, base_url: str, credential: DeviceCredential, outbound: OutboundPort) -> None:
        self._base = base_url.rstrip("/")
        self._credential = credential
        self._key = Ed25519PrivateKey.from_private_bytes(credential.private_key)
        self._outbound = outbound

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        body = b'{"events":[' + b",".join(events) + b"]}"
        path = f"/v1/devices/{self._credential.device_id}/events:batch"
        timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        nonce = secrets.token_urlsafe(24)
        signature = self._key.sign(signing_string("POST", path, timestamp, nonce, body))
        headers = {
            "Content-Type": "application/json",
            H_DEVICE: self._credential.device_id,
            H_TIMESTAMP: timestamp,
            H_NONCE: nonce,
            H_SIGNATURE: base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii"),
        }
        try:
            response = self._outbound.request(
                "POST", self._base + path, headers=headers, content=body
            )
        except httpx.HTTPError as exc:
            raise TransportError(type(exc).__name__) from None
        if response.status_code == 429:
            return BatchResponse(429, retry_after_s=_retry_after(response.headers))
        if response.status_code != 200:
            return BatchResponse(response.status_code)
        return BatchResponse(200, _parse_acks(response.content))


def _retry_after(headers: httpx.Headers) -> int | None:
    value = headers.get("retry-after", "")
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 6 else None


def _parse_acks(content: bytes) -> tuple[Ack, ...]:
    try:
        return tuple(_ack(item) for item in _ack_list(json.loads(content)))
    except (ValueError, TypeError, KeyError, AttributeError):
        raise TransportError("respuesta 200 ilegible") from None


def _ack_list(data: Any) -> list[Any]:
    items = data["acks"]
    if not isinstance(items, list):
        raise TypeError
    return items


def _ack(item: Any) -> Ack:
    status, code, reason = item["status"], item.get("code"), item.get("reason")
    if not isinstance(status, str) or not isinstance(item["event_id"], str):
        raise TypeError
    if not (code is None or isinstance(code, str)) or not (
        reason is None or isinstance(reason, str)
    ):
        raise TypeError
    return Ack(UUID(item["event_id"]), status, code, reason)
