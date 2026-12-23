"""Salida del edge a la nube (SPRINT-04-PLAN §4.4 y §7.3, ADR-0018).

Toda petición pasa por :class:`OutboundPort`, que solo deja salir la lista permitida y
rechaza, antes de abrir conexión, cualquier ruta con una palabra de la lista negativa
(INV-01 b y c). :class:`HttpCloudTransport` firma cada petición con la llave Ed25519 del
dispositivo. Nunca hay aquí una orden al vehículo (CLAUDE.md regla 1, ADR-0007).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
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
    "ConfigResponse",
    "DeviceCredential",
    "HttpCloudTransport",
    "OutboundPort",
    "RouteDenied",
    "TransportError",
    "open_transport",
    "signing_string",
]

_log = logging.getLogger(__name__)

SIGNING_PREFIX = "GUARDIAN-REQ-V1"
H_DEVICE = "X-Guardian-Device"
H_TIMESTAMP = "X-Guardian-Timestamp"
H_NONCE = "X-Guardian-Nonce"
H_SIGNATURE = "X-Guardian-Signature"

# Lista permitida: subir el lote de eventos y dos lecturas (PR B). La ruta se compara cruda,
# sin decodificar.
_ID = r"[a-z0-9][a-z0-9-]{0,62}"
_ALLOWED = (
    ("POST", re.compile(rf"/v1/devices/{_ID}/events:batch")),
    ("GET", re.compile(rf"/v1/devices/{_ID}/config")),
    ("GET", re.compile(rf"/v1/vehicles/{_ID}/guardian/status")),
)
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
_SCHEMA_VERSION = re.compile(r"1\.(0|[1-9][0-9]{0,2})")
HTTP_TIMEOUT_S = 30.0
# Lo más grande que se lee de una respuesta: 500 ACK con código y razón caben de sobra. El plazo
# es para la respuesta entera: el de httpx vale por operación y no frena un goteo.
MAX_RESPONSE_BYTES = 1024 * 1024
RESPONSE_DEADLINE = timedelta(seconds=60)
_TOO_SLOW = "respuesta demasiado lenta"
_BOTH_WAYS = 2  # ``socket.SHUT_RDWR``: ``socket`` no está en la lista positiva de INV-01
# ``http(s)://host[:puerto]``, con una barra final opcional y nada más.
_ORIGIN = re.compile(
    r"https?://(\[[0-9a-f:.]+\]|[a-z0-9_.-]+)(?::([0-9]{1,5}))?/?", re.IGNORECASE | re.ASCII
)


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


@dataclass(frozen=True, slots=True)
class ConfigResponse:
    """Lo que anunció la nube. Fuera de un 200 no hay versión que valga."""

    status: int
    max_schema_version: str | None = None
    config_version: int | None = None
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


class _Wire:
    """El socket de la petición en curso, para cortarla desde otro hilo cuando vence el plazo.

    Cerrar el cliente no alcanza: no despierta una lectura que ya espera ni toca una conexión
    que todavía se está abriendo (V2-0016-01 y -02)."""

    def __init__(self) -> None:
        self._line: Any = None  # sobrevive a la petición: httpx reutiliza la conexión
        self._expired = threading.Event()

    def trace(self, event: str, info: Mapping[str, Any]) -> None:
        """Lo llama httpx en cada paso, desde el hilo de la petición."""
        if event not in {"connection.connect_tcp.complete", "connection.start_tls.complete"}:
            return
        stream = info["return_value"]
        self._line = stream.get_extra_info("socket")
        if self._expired.is_set():
            # Venció mientras se abría la conexión, cuando no había socket que cortar.
            stream.close()
            raise TransportError(_TOO_SLOW)

    @contextmanager
    def deadline(self) -> Iterator[None]:
        """Corta lo que haya dentro si pasa de ``RESPONSE_DEADLINE``."""
        self._expired.clear()
        timer = threading.Timer(RESPONSE_DEADLINE.total_seconds(), self._cut)
        timer.daemon = True
        timer.start()
        try:
            yield
        except Exception:
            # Una conexión cortada a mitad de lectura falla de muchas formas; todas son esta.
            if self._expired.is_set():
                raise TransportError(_TOO_SLOW) from None
            raise
        finally:
            timer.cancel()
        # Lo leído después del corte no vale aunque parezca completo (V3-0016-01).
        if self._expired.is_set():
            raise TransportError(_TOO_SLOW)

    def _cut(self) -> None:
        self._expired.set()
        line = self._line
        with suppress(OSError, AttributeError):  # ya cerrado, o todavía sin conexión
            # El de la clase base: el de ``SSLSocket`` borra antes el estado TLS, y hasta que
            # cierra se leería y escribiría sin cifrar (V3-0016-01).
            base: Any = super(type(line), line)
            base.shutdown(_BOTH_WAYS)


class OutboundPort:
    """El único camino de salida del edge (INV-01 b y c). Nunca sigue una redirección,
    aunque el cliente lo tenga activado: la ruta a la que apunta no pasó por la lista
    permitida (ADV-0013-56). Un 3xx vuelve como respuesta, que el cliente trata como fallo.

    La respuesta se lee con tope de tamaño y de tiempo y sin comprimir (ADV-0016-56): lo que
    responda la nube no puede agotar la memoria del edge ni retenerlo. El plazo cuenta desde que
    empieza la petición y también cubre las cabeceras (V-0016-52)."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client
        self._wire = _Wire()

    def request(
        self, method: str, url: str, *, headers: Mapping[str, str], content: bytes
    ) -> httpx.Response:
        target = httpx.URL(url)
        reason = _denied(method, target)
        if reason is not None:
            _log.warning("salida denegada (%s): %s %s", reason, method, target.path)
            raise RouteDenied(reason)
        with (
            self._wire.deadline(),
            self._client.stream(
                method,
                target,
                headers={**headers, "Accept-Encoding": "identity"},
                content=content,
                follow_redirects=False,
                extensions={"trace": self._wire.trace},
            ) as response,
        ):
            body = _read_limited(response)
        return httpx.Response(response.status_code, headers=response.headers, content=body)


class HttpCloudTransport:
    """Las peticiones firmadas del edge: subir un lote y leer sus ACK (PROTOCOLO_EVENTOS §3),
    y consultar la configuración (SPRINT-04-PLAN §7.3)."""

    def __init__(self, base_url: str, credential: DeviceCredential, outbound: OutboundPort) -> None:
        self._base = base_url.rstrip("/")
        self._credential = credential
        self._key = Ed25519PrivateKey.from_private_bytes(credential.private_key)
        self._outbound = outbound

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        body = b'{"events":[' + b",".join(events) + b"]}"
        response = self._signed("POST", "events:batch", body)
        if response.status_code == 429:
            return BatchResponse(429, retry_after_s=_retry_after(response.headers))
        if response.status_code != 200:
            return BatchResponse(response.status_code)
        return BatchResponse(200, _parse_acks(response.content))

    def fetch_config(self) -> ConfigResponse:
        """La configuración de este dispositivo. Un 200 ilegible es ``TransportError``."""
        response = self._signed("GET", "config", b"")
        if response.status_code != 200:
            return ConfigResponse(
                response.status_code, retry_after_s=_retry_after(response.headers)
            )
        version, config_version = _parse_config(response.content)
        return ConfigResponse(200, version, config_version)

    def _signed(self, method: str, resource: str, body: bytes) -> httpx.Response:
        path = f"/v1/devices/{self._credential.device_id}/{resource}"
        timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        nonce = secrets.token_urlsafe(24)
        signature = self._key.sign(signing_string(method, path, timestamp, nonce, body))
        headers = {
            H_DEVICE: self._credential.device_id,
            H_TIMESTAMP: timestamp,
            H_NONCE: nonce,
            H_SIGNATURE: base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii"),
        }
        if body:
            headers["Content-Type"] = "application/json"
        try:
            return self._outbound.request(method, self._base + path, headers=headers, content=body)
        except (httpx.HTTPError, httpx.InvalidURL, UnicodeError) as exc:
            raise TransportError(type(exc).__name__) from None


def open_transport(
    base_url: str, credential: DeviceCredential
) -> AbstractContextManager[HttpCloudTransport]:
    """Un transporte listo sobre ``base_url`` (``http(s)://host[:puerto]``, nada más), que
    cierra su cliente al salir. ``ValueError`` si la dirección no tiene esa forma.

    No lee el entorno (``trust_env=False``): una variable de proxy no puede desviar la salida.
    """
    if not _is_origin(base_url):
        raise ValueError("la dirección de la nube es http(s)://host[:puerto], sin nada más")
    return _session(base_url, credential)


@contextmanager
def _session(base_url: str, credential: DeviceCredential) -> Iterator[HttpCloudTransport]:
    with httpx.Client(timeout=HTTP_TIMEOUT_S, trust_env=False) as client:
        yield HttpCloudTransport(base_url, credential, OutboundPort(client))


def _is_origin(text: str) -> bool:
    origin = _ORIGIN.fullmatch(text)
    if origin is None or not 0 < int(origin[2] or 1) < 65536:
        return False
    host = str(origin[1])
    labels = [] if host.startswith("[") else host.split(".")
    if not all(0 < len(x) < 64 and x[0] != "-" and x[-1] != "-" for x in labels):
        return False
    try:
        httpx.URL(text)  # una IPv6 mal formada
    except httpx.InvalidURL:
        return False
    return True


def _read_limited(response: httpx.Response) -> bytes:
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise TransportError("respuesta comprimida")
    body = bytearray()
    for chunk in response.iter_bytes():
        body += chunk
        if len(body) > MAX_RESPONSE_BYTES:
            raise TransportError("respuesta demasiado grande")
    return bytes(body)


def _retry_after(headers: httpx.Headers) -> int | None:
    value = headers.get("retry-after", "")
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 6 else None


def _parse_acks(content: bytes) -> tuple[Ack, ...]:
    try:
        return tuple(_ack(item) for item in _ack_list(json.loads(content)))
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise TransportError("respuesta 200 ilegible") from None


def _parse_config(content: bytes) -> tuple[str, int]:
    """``max_schema_version`` y ``config_version``; un campo de más se ignora."""
    try:
        data = json.loads(content)
        version, config_version = data["max_schema_version"], data["config_version"]
        readable = _SCHEMA_VERSION.fullmatch(version) is not None and type(config_version) is int
    except (ValueError, TypeError, KeyError, RecursionError):
        readable = False
    if not readable or config_version < 0:
        raise TransportError("respuesta 200 ilegible")
    return version, config_version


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
