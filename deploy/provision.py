"""Genera las llaves sintéticas del Compose (ADR-0018, SPRINT-04-PLAN §7.7).

Servicio de un solo uso: la llave privada va al volumen que solo monta el edge y el registro,
con la pública, al que solo monta la nube. Si ya existen y son pareja, no los
cambia. Nunca imprime una llave. Son llaves de simulación: no sirven fuera de este Compose.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

DEVICE = "sim-edge-01"
SOURCES = ("sim-device-01",)


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _write(path: Path, text: str) -> None:
    """Solo para el dueño y de una vez: un archivo a medias no queda con el nombre final."""
    partial = path.with_name(path.name + ".partial")
    partial.unlink(missing_ok=True)
    with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400), "w") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    partial.replace(path)


def _match(key_file: Path, registry_file: Path) -> bool:
    """Si la llave privada y la pública del registro son pareja."""
    try:
        raw = base64.urlsafe_b64decode(key_file.read_text("ascii").strip() + "=")
        public = Ed25519PrivateKey.from_private_bytes(raw).public_key().public_bytes_raw()
        (record,) = json.loads(registry_file.read_text("utf-8"))
        return bool(record["public_key"] == _b64url(public))
    except (OSError, ValueError, TypeError, KeyError):
        return False


def main(edge: Path, cloud: Path) -> int:
    key_file, registry_file = edge / "device.key", cloud / "registry.json"
    if _match(key_file, registry_file):
        print("provision: las llaves ya existen")
        return 0
    key = Ed25519PrivateKey.generate()
    record = {
        "device_id": DEVICE,
        "tenant_id": "sim-tenant",
        "vehicle_id": "sim-vehicle-01",
        "public_key": _b64url(key.public_key().public_bytes_raw()),
        "authorized_device_ids": [DEVICE, *SOURCES],
    }
    # Un corte entre las dos escrituras deja el registro sin llave, nunca con la de otro.
    key_file.unlink(missing_ok=True)
    _write(registry_file, json.dumps([record], indent=2) + "\n")
    _write(key_file, _b64url(key.private_bytes_raw()) + "\n")
    print(f"provision: llave nueva para {DEVICE}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path("/run/guardian/edge"), Path("/run/guardian/cloud")))
