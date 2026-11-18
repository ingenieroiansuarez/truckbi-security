"""Regenera la base `journal.db` (versión 5, antes de la migración 6) de este directorio.

Solo funciona con el código del PR A (commit a5d4744 o anterior), donde `LATEST_VERSION`
es 5. Contenido, todo sintético: tres `ignition.changed` en el journal (secuencias 0, 1 y
2), dos `panic.pressed` en conflicto (`sequence_reused`), uno registrado con el journal
vacío y otro con tres filas, y un `door.opened` en conflicto (no es P0).

Uso: `uv run python tests/spec/fixtures/store_v5/regenerate.py <directorio vacío>`.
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


def _event(n: int, sequence: int, event_type: str, payload: dict[str, object]) -> GuardianEvent:
    return validate_event(
        {
            "schema_version": "1.0",
            "event_id": _uid(0xE000 + n),
            "tenant_id": "sim-tenant",
            "device_id": "sim-device-01",
            "vehicle_id": "sim-vehicle-01",
            "boot_id": _uid(0xB000),
            "sequence": sequence,
            "occurred_at": f"2026-01-01T00:00:{n:02d}Z",
            "clock_uncertainty_ms": 0,
            "event_type": event_type,
            "source": "simulation",
            "payload": payload,
        }
    )


def main(out: Path) -> None:
    if LATEST_VERSION != 5:
        raise SystemExit("hace falta el código del PR A (LATEST_VERSION == 5)")
    if out.exists():
        shutil.rmtree(out)
    ignition = {"ignition_on": True}
    panic = {"input_id": "panic-under-dash", "mode": "silent"}
    door = {"door": "driver", "sensor_id": "door-driver"}
    with SqliteEventStore.open(out / "journal.db", boot_id=UUID(_uid(0xB001))) as store:
        store.receive(_event(0, 0, "ignition.changed", ignition))
        store.receive(_event(1, 0, "panic.pressed", panic))  # conflicto, journal vacío
        store.process_inbox()
        store.receive(_event(2, 1, "ignition.changed", ignition))
        store.receive(_event(3, 2, "ignition.changed", ignition))
        store.process_inbox()
        store.receive(_event(4, 1, "panic.pressed", panic))  # conflicto, 3 filas
        store.receive(_event(5, 2, "door.opened", door))  # conflicto, no es P0


if __name__ == "__main__":
    main(Path(sys.argv[1]))
