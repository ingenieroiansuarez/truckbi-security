"""La nube mock como servidor: ``uvicorn --factory guardian_mock_cloud.server:app_from_env``
(SPRINT-04-PLAN §7.7).

Del entorno salen la ruta del registro (``GUARDIAN_REGISTRY``) y la de la base
(``GUARDIAN_CLOUD_DB``). El registro es una lista JSON con los campos de
:class:`DeviceRecord` y la llave **pública** en base64url sin relleno; nunca lleva una llave
privada. Si falta algo o un registro es inválido, no arranca.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from guardian_mock_cloud._auth import DeviceRecord
from guardian_mock_cloud._env import required
from guardian_mock_cloud._store import CloudStore
from guardian_mock_cloud.app import FastAPI, create_app

__all__ = ["app_from_env", "read_registry"]

_KEY = re.compile(r"[A-Za-z0-9_-]{43}")
# El formato de ``id`` del contrato (PROTOCOLO_EVENTOS §1).
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_TEXT_FIELDS = ("device_id", "tenant_id", "vehicle_id")
_FIELDS = frozenset({*_TEXT_FIELDS, "public_key", "authorized_device_ids"})

# Los puntos de orden pequeño de Ed25519 (y sus formas no canónicas), sin el bit de signo. Con
# una de estas "llaves" cualquiera firma sin tener la privada (ADV-0016-59).
_SMALL_ORDER = frozenset(
    bytes.fromhex(text)
    for text in (
        "00" * 32,
        "01" + "00" * 31,
        "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
        "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
        "ec" + "ff" * 30 + "7f",
        "ed" + "ff" * 30 + "7f",
        "ee" + "ff" * 30 + "7f",
    )
)


class _SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


def app_from_env() -> FastAPI:
    registry = read_registry(Path(required("GUARDIAN_REGISTRY")))
    store = CloudStore.open(Path(required("GUARDIAN_CLOUD_DB")))
    return create_app(registry=registry, store=store, clock=_SystemClock())


def read_registry(path: Path) -> list[DeviceRecord]:
    """Los dispositivos del archivo; ``ValueError`` si algo no es exactamente lo esperado."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("el registro es una lista JSON con al menos un dispositivo")
    records = [_record(item, i) for i, item in enumerate(data)]
    if len({r.device_id for r in records}) != len(records):
        raise ValueError("el registro repite un device_id")
    return records


def _record(item: Any, index: int) -> DeviceRecord:
    # El mensaje nombra la posición, nunca el contenido: podría ser un secreto mal puesto.
    where = f"registro[{index}]"
    if not isinstance(item, dict) or set(item) != _FIELDS:
        raise ValueError(f"{where}: los campos son {sorted(_FIELDS)}")
    if not all(_is_id(item[name]) for name in _TEXT_FIELDS):
        raise ValueError(f"{where}: {', '.join(_TEXT_FIELDS)} son identificadores del contrato")
    authorized = item["authorized_device_ids"]
    if not isinstance(authorized, list) or not all(_is_id(a) for a in authorized):
        raise ValueError(f"{where}: authorized_device_ids es una lista de identificadores")
    if item["device_id"] not in authorized:
        raise ValueError(f"{where}: authorized_device_ids incluye el propio device_id")
    key = item["public_key"]
    if not isinstance(key, str) or _KEY.fullmatch(key) is None:
        raise ValueError(f"{where}: public_key son 32 bytes en base64url sin relleno")
    public = base64.urlsafe_b64decode(key + "=")
    if public[:31] + bytes([public[31] & 0x7F]) in _SMALL_ORDER:
        raise ValueError(f"{where}: public_key no es la llave de nadie")
    return DeviceRecord(
        device_id=item["device_id"],
        tenant_id=item["tenant_id"],
        vehicle_id=item["vehicle_id"],
        public_key=public,
        authorized_device_ids=frozenset(authorized),
    )


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None
