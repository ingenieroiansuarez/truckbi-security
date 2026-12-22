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
_TEXT_FIELDS = ("device_id", "tenant_id", "vehicle_id")
_FIELDS = frozenset({*_TEXT_FIELDS, "public_key", "authorized_device_ids"})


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
    if not all(isinstance(item[name], str) and item[name] for name in _TEXT_FIELDS):
        raise ValueError(f"{where}: {', '.join(_TEXT_FIELDS)} son textos no vacíos")
    authorized = item["authorized_device_ids"]
    if not isinstance(authorized, list) or not all(isinstance(a, str) for a in authorized):
        raise ValueError(f"{where}: authorized_device_ids es una lista de textos")
    key = item["public_key"]
    if not isinstance(key, str) or _KEY.fullmatch(key) is None:
        raise ValueError(f"{where}: public_key son 32 bytes en base64url sin relleno")
    return DeviceRecord(
        device_id=item["device_id"],
        tenant_id=item["tenant_id"],
        vehicle_id=item["vehicle_id"],
        public_key=base64.urlsafe_b64decode(key + "="),
        authorized_device_ids=frozenset(authorized),
    )
