"""L1: prioridades de retención (ADR-0012), autor."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from guardian_domain.retention import EVENT_PRIORITY, Priority, priority_of

ROOT = Path(__file__).resolve().parents[3]
ADR = ROOT / "docs" / "arquitectura" / "adr" / "0012-presupuesto-disco-y-retencion.md"
SCHEMA = ROOT / "packages" / "contracts" / "schemas" / "guardian-event.v1.schema.json"


def _schema_types() -> set[str]:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return set(schema["properties"]["event_type"]["enum"])


def _adr_table() -> dict[str, Priority]:
    found: dict[str, Priority] = {}
    for line in ADR.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\| (P[012]) [^|]*\| ([^|]*) \|", line)
        if match:
            for event_type in re.findall(r"`([a-z_]+\.[a-z_]+)`", match.group(2)):
                found[event_type] = Priority(match.group(1))
    return found


def test_every_schema_type_has_exactly_one_priority() -> None:
    assert set(EVENT_PRIORITY) == _schema_types()


def test_table_matches_adr_0012() -> None:
    adr = _adr_table()
    assert len(adr) == len(_schema_types())
    assert dict(EVENT_PRIORITY) == adr


@pytest.mark.parametrize(
    ("event_type", "expected"),
    [
        ("panic.pressed", Priority.P0),
        ("identity.failed", Priority.P0),
        ("door.opened", Priority.P1),
        ("device.sensor_fault", Priority.P1),
        ("device.heartbeat", Priority.P2),
    ],
)
def test_priority_of(event_type: str, expected: Priority) -> None:
    assert priority_of(event_type) is expected


def test_unknown_type_fails_closed() -> None:
    with pytest.raises(KeyError):
        priority_of("door.unlocked")


def test_table_is_read_only() -> None:
    with pytest.raises(TypeError):
        EVENT_PRIORITY["door.opened"] = Priority.P2  # type: ignore[index]


def test_values_are_strings() -> None:
    assert [p.value for p in Priority] == ["P0", "P1", "P2"]
