"""L1: clases de retención y política de presupuesto (ADR-0012, T25), autor."""

from __future__ import annotations

import dataclasses
import re

import pytest

from guardian_domain.retention import (
    EVENT_PRIORITY,
    FLOOD_LIMIT_BOUNDS,
    FLOOD_REASON_FIELD,
    RETENTION_CLASS,
    WINDOW_BOUNDS_S,
    Priority,
    RetentionClass,
    RetentionPolicy,
    _class_for,
    retention_class_of,
)

C = RetentionClass


def test_class_values() -> None:
    assert [c.value for c in RetentionClass] == [
        "critical",
        "protected",
        "flood",
        "context",
        "telemetry",
    ]


def test_every_event_type_has_exactly_one_class() -> None:
    assert set(RETENTION_CLASS) == set(EVENT_PRIORITY)


@pytest.mark.parametrize(
    ("event_type", "expected"),
    [
        ("panic.pressed", C.CRITICAL),
        ("incident.created", C.CRITICAL),
        ("incident.updated", C.CRITICAL),
        ("incident.action", C.CRITICAL),
        ("identity.failed", C.FLOOD),
        ("tamper.detected", C.FLOOD),
        ("config.applied", C.PROTECTED),
        ("maintenance.window_opened", C.PROTECTED),
        ("security.state_changed", C.PROTECTED),
        ("door.opened", C.CONTEXT),
        ("device.heartbeat", C.TELEMETRY),
    ],
)
def test_class_of(event_type: str, expected: RetentionClass) -> None:
    assert retention_class_of(event_type) is expected


def test_classes_follow_priority() -> None:
    for event_type, cls in RETENTION_CLASS.items():
        priority = EVENT_PRIORITY[event_type]
        if cls in (C.CRITICAL, C.PROTECTED, C.FLOOD):
            assert priority is Priority.P0
        elif cls is C.CONTEXT:
            assert priority is Priority.P1
        else:
            assert priority is Priority.P2


def test_unknown_type_is_key_error() -> None:
    with pytest.raises(KeyError):
        retention_class_of("door.kicked")


def test_class_table_is_read_only() -> None:
    with pytest.raises(TypeError):
        RETENTION_CLASS["door.opened"] = C.CRITICAL  # type: ignore[index]
    with pytest.raises(TypeError):
        FLOOD_REASON_FIELD["door.opened"] = "door"  # type: ignore[index]


def test_flood_reason_fields() -> None:
    assert dict(FLOOD_REASON_FIELD) == {"identity.failed": "reason", "tamper.detected": "kind"}


def test_hard_bounds() -> None:
    assert FLOOD_LIMIT_BOUNDS == (1, 1000)
    assert WINDOW_BOUNDS_S == (60, 86400)


def test_defaults() -> None:
    policy = RetentionPolicy()
    assert (
        policy.total_bytes,
        policy.p0_reserve_bytes,
        policy.critical_reserve_bytes,
        policy.flood_individual_limit,
        policy.flood_window_s,
        policy.heartbeat_window_s,
    ) == (None, 0, 0, 20, 600, 3600)
    assert all(policy.limit(c) is None for c in RetentionClass)


def test_limits_are_nested() -> None:
    policy = RetentionPolicy(1000, 100, 40)
    assert policy.limit(C.CRITICAL) == 1000
    assert policy.limit(C.PROTECTED) == 960
    for cls in (C.FLOOD, C.CONTEXT, C.TELEMETRY):
        assert policy.limit(cls) == 900


def test_reserves_equal_to_total_are_allowed() -> None:
    policy = RetentionPolicy(10, 10, 10)
    assert policy.limit(C.CONTEXT) == 0
    assert policy.limit(C.PROTECTED) == 0
    assert policy.limit(C.CRITICAL) == 10


def test_minimum_total() -> None:
    assert RetentionPolicy(1).limit(C.CONTEXT) == 1
    with pytest.raises(ValueError, match="total_bytes debe ser >= 1"):
        RetentionPolicy(0)


@pytest.mark.parametrize(
    ("total", "p0", "critical"),
    [(100, 101, 0), (100, 50, 51), (100, -1, 0), (100, 0, -1)],
)
def test_reserves_must_nest(total: int, p0: int, critical: int) -> None:
    with pytest.raises(ValueError, match="critical_reserve_bytes <= p0_reserve_bytes"):
        RetentionPolicy(total, p0, critical)


@pytest.mark.parametrize(("p0", "critical"), [(1, 0), (0, 1)])
def test_no_reserves_without_budget(p0: int, critical: int) -> None:
    with pytest.raises(ValueError, match="sin presupuesto"):
        RetentionPolicy(None, p0, critical)


@pytest.mark.parametrize(
    "field",
    [
        "total_bytes",
        "p0_reserve_bytes",
        "critical_reserve_bytes",
        "flood_individual_limit",
        "flood_window_s",
        "heartbeat_window_s",
    ],
)
@pytest.mark.parametrize("bad", [True, 1.0, "1"])
def test_fields_must_be_int(field: str, bad: object) -> None:
    with pytest.raises(TypeError, match=f"{field} debe ser int"):
        RetentionPolicy(**{"total_bytes": 100, field: bad})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("field", "bounds"),
    [
        ("flood_individual_limit", FLOOD_LIMIT_BOUNDS),
        ("flood_window_s", WINDOW_BOUNDS_S),
        ("heartbeat_window_s", WINDOW_BOUNDS_S),
    ],
)
def test_hard_limits(field: str, bounds: tuple[int, int]) -> None:
    low, high = bounds
    assert getattr(RetentionPolicy(**{field: low}), field) == low
    assert getattr(RetentionPolicy(**{field: high}), field) == high
    for bad in (low - 1, high + 1):
        with pytest.raises(ValueError, match=f"{field} debe estar entre {low} y {high}"):
            RetentionPolicy(**{field: bad})


def test_policy_is_immutable() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        RetentionPolicy().total_bytes = 5  # type: ignore[misc]


@pytest.mark.parametrize(
    ("event_type", "priority", "expected"),
    [
        ("panic.pressed", Priority.P0, C.CRITICAL),
        ("identity.failed", Priority.P0, C.FLOOD),
        ("tamper.detected", Priority.P0, C.FLOOD),
        ("config.applied", Priority.P0, C.PROTECTED),
        ("door.opened", Priority.P1, C.CONTEXT),
        ("device.heartbeat", Priority.P2, C.TELEMETRY),
    ],
)
def test_class_for_directly(event_type: str, priority: Priority, expected: C) -> None:
    # La tabla se arma al importar; se llama a la función para que su lógica se pruebe.
    assert _class_for(event_type, priority) is expected


def _exactly(message: str) -> str:
    return f"^{re.escape(message)}$"


@pytest.mark.parametrize(
    ("args", "error", "message"),
    [
        ((0,), ValueError, "total_bytes debe ser >= 1 o None"),
        (
            (100, 50, 51),
            ValueError,
            "se exige 0 <= critical_reserve_bytes <= p0_reserve_bytes <= total_bytes",
        ),
        ((None, 1, 0), ValueError, "sin presupuesto (total_bytes=None) las reservas deben ser 0"),
        ((100, "1"), TypeError, "p0_reserve_bytes debe ser int, no str"),
    ],
)
def test_error_messages_are_exact(
    args: tuple[object, ...], error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=_exactly(message)):
        RetentionPolicy(*args)  # type: ignore[arg-type]
