"""Regenera la base `journal.db` (versión 6, antes de la migración 7 del outbox) de este
directorio.

Solo funciona con el código de `main` anterior al PR A del Sprint 4 (commit 5c18516), donde
`LATEST_VERSION` es 6. Contenido, todo sintético: tres `ignition.changed` en el journal
(secuencias 0, 1 y 2) y un cuarto (secuencia 3) confirmado en el inbox, todavía sin pasar
al journal.

Uso: `uv run python tests/spec/fixtures/store_v6/regenerate.py <directorio vacío>`.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from uuid import UUID

from guardian_adapters.sqlite_store import LATEST_VERSION, SqliteEventStore
from guardian_contracts import GuardianEvent, validate_event


def _uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012x}"


def _event(n: int) -> GuardianEvent:
    return validate_event(
        {
            "schema_version": "1.0",
            "event_id": _uid(0xE600 + n),
            "tenant_id": "sim-tenant",
            "device_id": "sim-device-01",
            "vehicle_id": "sim-vehicle-01",
            "boot_id": _uid(0xB000),
            "sequence": n,
            "occurred_at": f"2026-01-01T00:00:{n:02d}Z",
            "clock_uncertainty_ms": 0,
            "event_type": "ignition.changed",
            "source": "teltonika",
            "payload": {"ignition_on": n % 2 == 0},
        }
    )


def main(out: Path) -> None:
    if LATEST_VERSION != 6:
        raise SystemExit("hace falta el código anterior al PR A del Sprint 4 (LATEST_VERSION == 6)")
    if out.exists():
        shutil.rmtree(out)
    with SqliteEventStore.open(out / "journal.db", boot_id=UUID(_uid(0xB601))) as store:
        store.receive_many([_event(0), _event(1), _event(2)])
        store.process_inbox()
        store.receive(_event(3))  # queda en el inbox


if __name__ == "__main__":
    main(Path(sys.argv[1]))
