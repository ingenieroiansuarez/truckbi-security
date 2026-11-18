"""Especificación de `guardian_domain.retention` (SPRINT-02-PLAN §4.1, ADR-0012).

Cubre: el enum `Priority`; que `EVENT_PRIORITY` tiene exactamente un valor por cada
`event_type` del enum del schema v1 y que coincide con la tabla de ADR-0012 (leída del
propio documento y, aparte, copiada a mano para detectar un fallo del lector de la
tabla); `priority_of` para cada tipo y `KeyError` para un tipo desconocido.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import SimpleNamespace

import pytest

from guardian_domain import retention

pytestmark = pytest.mark.spec

# Se importa el módulo (no sus nombres) para que el orden de imports no dependa de que exista.
EVENT_PRIORITY = retention.EVENT_PRIORITY
Priority = retention.Priority
priority_of = retention.priority_of

ADR_0012 = "docs/arquitectura/adr/0012-presupuesto-disco-y-retencion.md"

# Copia a mano de la tabla de ADR-0012 (columna "Tipos de evento").
HAND_TABLE: dict[str, str] = {
    **dict.fromkeys(
        (
            "panic.pressed",
            "incident.created",
            "incident.updated",
            "incident.action",
            "evidence.ready",
            "tamper.detected",
            "identity.authenticated",
            "identity.failed",
            "security.state_changed",
            "maintenance.window_opened",
            "maintenance.window_closed",
            "config.applied",
        ),
        "P0",
    ),
    **dict.fromkeys(
        (
            "door.opened",
            "door.closed",
            "power.main_lost",
            "power.main_restored",
            "power.low_battery",
            "connectivity.cellular_lost",
            "connectivity.gnss_lost",
            "connectivity.restored",
            "motion.changed",
            "ignition.changed",
            "device.sensor_fault",
            "camera.person_detected",
            # Sprint 3, PR B (SPRINT-03-PLAN §6.2): P1, clase `context`. AMBIGÜEDAD S3B-19:
            # el lector de abajo exige que ADR-0012 lo liste en su fila P1.
            "clock.tick",
        ),
        "P1",
    ),
    "device.heartbeat": "P2",
}


def _adr_table(spec: SimpleNamespace) -> dict[str, str]:
    """Lee las filas P0/P1/P2 de la tabla de ADR-0012: cada tipo entre comillas invertidas."""
    text = (spec.repo_root / ADR_0012).read_text(encoding="utf-8")
    known = set(spec.event_types)
    table: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r"^\|\s*(P[0-2])\b[^|]*\|([^|]*)\|", line)
        if match is None:
            continue
        level, cell = match.group(1), match.group(2)
        for token in re.findall(r"`([^`]+)`", cell):
            if token in known:
                assert token not in table, f"{token} aparece en dos filas de ADR-0012"
                table[token] = level
    return table


def test_priority_enum_values() -> None:
    assert [p.value for p in Priority] == ["P0", "P1", "P2"]
    assert Priority.P0 == "P0"
    assert Priority.P1 == "P1"
    assert Priority.P2 == "P2"
    assert isinstance(Priority.P0, str)


def test_hand_copy_matches_the_adr_document(spec: SimpleNamespace) -> None:
    """Guarda contra un error del lector de la tabla o de la copia a mano."""
    assert _adr_table(spec) == HAND_TABLE


def test_adr_table_covers_exactly_the_schema_enum(spec: SimpleNamespace) -> None:
    assert set(_adr_table(spec)) == set(spec.event_types)
    assert len(spec.event_types) == len(HAND_TABLE)


def test_event_priority_has_exactly_one_value_per_schema_event_type(
    spec: SimpleNamespace,
) -> None:
    assert isinstance(EVENT_PRIORITY, Mapping)
    assert set(EVENT_PRIORITY) == set(spec.event_types)
    assert len(EVENT_PRIORITY) == len(spec.event_types)


def test_event_priority_equals_adr_0012(spec: SimpleNamespace) -> None:
    adr = _adr_table(spec)
    assert {k: str(v) for k, v in EVENT_PRIORITY.items()} == adr
    for value in EVENT_PRIORITY.values():
        assert isinstance(value, Priority)


def test_priority_of_every_type(any_event_type: str) -> None:
    expected = Priority(HAND_TABLE[any_event_type])
    assert priority_of(any_event_type) is expected
    assert EVENT_PRIORITY[any_event_type] is expected


@pytest.mark.parametrize(
    "unknown",
    ["", "door", "door.opened ", "DOOR.OPENED", "incident.*", "audit.log", "device.heartbeat\n"],
)
def test_priority_of_unknown_type_is_key_error(unknown: str) -> None:
    with pytest.raises(KeyError):
        priority_of(unknown)


def test_p0_sub_reserve_members_are_p0() -> None:
    """`panic.pressed` e `incident.*` (sub-reserva exclusiva) y los no acotados son P0."""
    for event_type in (
        "panic.pressed",
        "incident.created",
        "incident.updated",
        "incident.action",
        "identity.failed",
        "tamper.detected",
    ):
        assert priority_of(event_type) is Priority.P0


def test_only_heartbeat_is_p2(spec: SimpleNamespace) -> None:
    p2 = {t for t in spec.event_types if priority_of(t) is Priority.P2}
    assert p2 == {"device.heartbeat"}
