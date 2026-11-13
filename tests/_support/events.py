"""Fábrica de eventos válidos y sintéticos para los tests del journal."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from guardian_contracts import GuardianEvent, validate_event

BOOT = UUID("00000000-0000-4000-8000-0000000000b0")


def event_id(n: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{n:012x}")


def make_event(
    sequence: int,
    *,
    eid: int | None = None,
    device_id: str = "sim-device-01",
    event_type: str = "connectivity.gnss_lost",
    payload: dict[str, Any] | None = None,
    source: str = "simulation",
) -> GuardianEvent:
    """Evento válido con ``event_id`` derivado de ``eid`` (por defecto, de la secuencia)."""
    return validate_event(
        {
            "schema_version": "1.0",
            "event_id": str(event_id(sequence + 1 if eid is None else eid)),
            "tenant_id": "sim-tenant",
            "device_id": device_id,
            "vehicle_id": "sim-vehicle-01",
            "boot_id": str(BOOT),
            "sequence": sequence,
            "occurred_at": "2026-01-01T00:00:00Z",
            "clock_uncertainty_ms": 0,
            "event_type": event_type,
            "source": source,
            "payload": payload if payload is not None else {"link": "gnss"},
        }
    )
