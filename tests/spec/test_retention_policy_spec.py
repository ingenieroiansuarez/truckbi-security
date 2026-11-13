"""Especificación de las clases de retención y de `RetentionPolicy` (PR B del Sprint 2).

Fuente: SPRINT-02-PLAN §5.4 (`guardian_domain.retention`, adiciones), ADR-0012 (tabla de
prioridades, sub-reserva exclusiva para `panic.pressed` e `incident.*`, sub-reserva
protegida para el resto de los P0 salvo `identity.failed` y `tamper.detected`), T25 y
METODOLOGIA §9 (INV-01 (a): el dominio es puro y no importa `sqlite3`; INV-06: el dominio
no importa adaptadores).

Cubre: `RetentionClass` y sus valores; `RETENTION_CLASS` con exactamente un valor por
cada `event_type` del schema, coherente con `EVENT_PRIORITY`; `retention_class_of` y su
`KeyError`; `FLOOD_REASON_FIELD` contra el schema; los límites duros; la validación de
`RetentionPolicy` (tipos, `bool`, orden de las reservas, `None`, límites de N y de las
ventanas, en el borde exacto) y `limit()` por clase.

Las ambigüedades se marcan con `AMBIGÜEDAD R-NN` (lista en la entrega del especificador).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import dataclasses
import subprocess
import sys
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_domain import retention

pytestmark = pytest.mark.spec

# Se importa el módulo (no sus nombres) para que el orden de imports no dependa de que exista.
RetentionClass = retention.RetentionClass
RetentionPolicy = retention.RetentionPolicy
RETENTION_CLASS = retention.RETENTION_CLASS
retention_class_of = retention.retention_class_of
FLOOD_REASON_FIELD = retention.FLOOD_REASON_FIELD
FLOOD_LIMIT_BOUNDS = retention.FLOOD_LIMIT_BOUNDS
WINDOW_BOUNDS_S = retention.WINDOW_BOUNDS_S
Priority = retention.Priority
priority_of = retention.priority_of

CRITICAL_TYPES = frozenset(
    {"panic.pressed", "incident.created", "incident.updated", "incident.action"}
)
FLOOD_TYPES = frozenset({"identity.failed", "tamper.detected"})
INT_FIELDS = (
    "total_bytes",
    "p0_reserve_bytes",
    "critical_reserve_bytes",
    "flood_individual_limit",
    "flood_window_s",
    "heartbeat_window_s",
)


def _expected_class(event_type: str) -> str:
    """Clase esperada, derivada de §5.4 y de la tabla de ADR-0012 (vía `priority_of`)."""
    if event_type in CRITICAL_TYPES:
        return "critical"
    if event_type in FLOOD_TYPES:
        return "flood"
    level = priority_of(event_type)
    return {"P0": "protected", "P1": "context", "P2": "telemetry"}[str(level)]


# ---------------------------------------------------------------------------
# Clases de retención
# ---------------------------------------------------------------------------


def test_retention_class_values() -> None:
    assert [c.value for c in RetentionClass] == [
        "critical",
        "protected",
        "flood",
        "context",
        "telemetry",
    ]
    assert RetentionClass.CRITICAL == "critical"
    assert RetentionClass.PROTECTED == "protected"
    assert RetentionClass.FLOOD == "flood"
    assert RetentionClass.CONTEXT == "context"
    assert RetentionClass.TELEMETRY == "telemetry"
    assert isinstance(RetentionClass.CRITICAL, str)


def test_retention_class_has_exactly_one_value_per_schema_event_type(
    spec: SimpleNamespace,
) -> None:
    assert isinstance(RETENTION_CLASS, Mapping)
    assert set(RETENTION_CLASS) == set(spec.event_types)
    assert len(RETENTION_CLASS) == len(spec.event_types)
    for value in RETENTION_CLASS.values():
        assert isinstance(value, RetentionClass)


def test_retention_class_of_every_type(any_event_type: str) -> None:
    expected = RetentionClass(_expected_class(any_event_type))
    assert retention_class_of(any_event_type) is expected
    assert RETENTION_CLASS[any_event_type] is expected


def test_critical_is_exactly_panic_and_incidents(spec: SimpleNamespace) -> None:
    critical = {t for t in spec.event_types if RETENTION_CLASS[t] is RetentionClass.CRITICAL}
    assert critical == CRITICAL_TYPES
    # `incident.*` del ADR: todo tipo del schema que empieza por `incident.`.
    assert {t for t in spec.event_types if t.startswith("incident.")} <= critical


def test_flood_is_exactly_identity_failed_and_tamper(spec: SimpleNamespace) -> None:
    flood = {t for t in spec.event_types if RETENTION_CLASS[t] is RetentionClass.FLOOD}
    assert flood == FLOOD_TYPES


def test_protected_includes_config_and_maintenance() -> None:
    """ADR-0012 "Cómo se verifica": `config.applied` y `maintenance.*` son protegidos."""
    for event_type in (
        "config.applied",
        "maintenance.window_opened",
        "maintenance.window_closed",
        "identity.authenticated",
        "security.state_changed",
        "evidence.ready",
    ):
        assert retention_class_of(event_type) is RetentionClass.PROTECTED


def test_classes_are_consistent_with_priorities(any_event_type: str) -> None:
    cls = retention_class_of(any_event_type)
    level = priority_of(any_event_type)
    if cls in (RetentionClass.CRITICAL, RetentionClass.PROTECTED, RetentionClass.FLOOD):
        assert level is Priority.P0
    elif cls is RetentionClass.CONTEXT:
        assert level is Priority.P1
    else:
        assert cls is RetentionClass.TELEMETRY
        assert level is Priority.P2


@pytest.mark.parametrize(
    "unknown",
    ["", "panic", "PANIC.PRESSED", "incident.*", "identity.failed ", "audit.log", "x\n"],
)
def test_retention_class_of_unknown_type_is_key_error(unknown: str) -> None:
    with pytest.raises(KeyError):
        retention_class_of(unknown)


def test_flood_reason_field_matches_the_schema(spec: SimpleNamespace) -> None:
    assert dict(FLOOD_REASON_FIELD) == {"identity.failed": "reason", "tamper.detected": "kind"}
    defs = spec.event_schema["$defs"]
    assert "reason" in defs["payload_identity_failed"]["required"]
    assert "kind" in defs["payload_tamper"]["required"]
    assert set(FLOOD_REASON_FIELD) == FLOOD_TYPES


def test_hard_bounds() -> None:
    assert tuple(FLOOD_LIMIT_BOUNDS) == (1, 1000)
    assert tuple(WINDOW_BOUNDS_S) == (60, 86400)


# ---------------------------------------------------------------------------
# RetentionPolicy: valores por defecto, inmutabilidad, igualdad
# ---------------------------------------------------------------------------


def test_policy_defaults() -> None:
    policy = RetentionPolicy()
    assert policy.total_bytes is None
    assert policy.p0_reserve_bytes == 0
    assert policy.critical_reserve_bytes == 0
    assert policy.flood_individual_limit == 20
    assert policy.flood_window_s == 600
    assert policy.heartbeat_window_s == 3600


def test_policy_is_frozen_dataclass_with_value_equality() -> None:
    policy = RetentionPolicy(total_bytes=1000, p0_reserve_bytes=100, critical_reserve_bytes=10)
    assert dataclasses.is_dataclass(policy)
    assert [f.name for f in dataclasses.fields(policy)] == list(INT_FIELDS)
    with pytest.raises(dataclasses.FrozenInstanceError):
        policy.total_bytes = 5  # type: ignore[misc]
    same = RetentionPolicy(total_bytes=1000, p0_reserve_bytes=100, critical_reserve_bytes=10)
    assert policy == same
    assert hash(policy) == hash(same)
    assert policy != RetentionPolicy()


# ---------------------------------------------------------------------------
# Validación de tipos de RetentionPolicy
# ---------------------------------------------------------------------------

_BAD_TYPES: tuple[Any, ...] = (True, False, 1.0, "10", b"10", None, [1], 10.5)


@pytest.mark.parametrize("field", INT_FIELDS)
@pytest.mark.parametrize("value", _BAD_TYPES, ids=repr)
def test_non_int_field_is_type_error(field: str, value: Any) -> None:
    if field == "total_bytes" and value is None:
        pytest.skip("`total_bytes=None` es válido: sin presupuesto")
    base: dict[str, Any] = {
        "total_bytes": 10_000,
        "p0_reserve_bytes": 100,
        "critical_reserve_bytes": 10,
    }
    base[field] = value
    with pytest.raises(TypeError):
        RetentionPolicy(**base)


def test_plain_int_is_accepted() -> None:
    """Un `int` normal vale; lo que no vale es un `bool` ni otro tipo."""
    assert RetentionPolicy(total_bytes=int("10")).total_bytes == 10


# ---------------------------------------------------------------------------
# Validación de valores de RetentionPolicy
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("total", [0, -1, -(2**40)])
def test_total_bytes_below_one_is_value_error(total: int) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el plan no fija el mensaje
        RetentionPolicy(total_bytes=total)


def test_total_bytes_one_is_valid() -> None:
    policy = RetentionPolicy(total_bytes=1)
    assert policy.limit(RetentionClass.CONTEXT) == 1


@pytest.mark.parametrize(
    ("p0", "critical"),
    [(1, 0), (0, 1), (5, 5)],
)
def test_reserves_without_budget_are_value_error(p0: int, critical: int) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el plan no fija el mensaje
        RetentionPolicy(total_bytes=None, p0_reserve_bytes=p0, critical_reserve_bytes=critical)


@pytest.mark.parametrize(
    ("total", "p0", "critical"),
    [
        (100, -1, 0),
        (100, 0, -1),
        (100, 10, 11),  # crítica > P0
        (100, 101, 0),  # P0 > total
        (100, 101, 101),
        (100, 50, -5),
    ],
)
def test_reserve_order_violations_are_value_error(total: int, p0: int, critical: int) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el plan no fija el mensaje
        RetentionPolicy(total_bytes=total, p0_reserve_bytes=p0, critical_reserve_bytes=critical)


@pytest.mark.parametrize(
    ("total", "p0", "critical"),
    [(100, 0, 0), (100, 10, 0), (100, 10, 10), (100, 100, 0), (100, 100, 100), (1, 1, 1)],
)
def test_reserve_order_borders_are_valid(total: int, p0: int, critical: int) -> None:
    policy = RetentionPolicy(
        total_bytes=total, p0_reserve_bytes=p0, critical_reserve_bytes=critical
    )
    assert (policy.total_bytes, policy.p0_reserve_bytes, policy.critical_reserve_bytes) == (
        total,
        p0,
        critical,
    )


@pytest.mark.parametrize("n", [0, -1, 1001, 10**6])
def test_flood_limit_outside_hard_bounds_is_value_error(n: int) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el plan no fija el mensaje
        RetentionPolicy(flood_individual_limit=n)


@pytest.mark.parametrize("n", [1, 2, 999, 1000])
def test_flood_limit_inside_hard_bounds_is_valid(n: int) -> None:
    assert RetentionPolicy(flood_individual_limit=n).flood_individual_limit == n


@pytest.mark.parametrize("field", ["flood_window_s", "heartbeat_window_s"])
@pytest.mark.parametrize("seconds", [0, -60, 59, 86401, 10**7])
def test_window_outside_hard_bounds_is_value_error(field: str, seconds: int) -> None:
    """AMBIGÜEDAD R-01: "N o una ventana" se lee como las dos ventanas, también la de
    latidos, con el mismo `WINDOW_BOUNDS_S`."""
    with pytest.raises(ValueError):  # noqa: PT011 - el plan no fija el mensaje
        RetentionPolicy(**{field: seconds})


@pytest.mark.parametrize("field", ["flood_window_s", "heartbeat_window_s"])
@pytest.mark.parametrize("seconds", [60, 61, 86399, 86400])
def test_window_inside_hard_bounds_is_valid(field: str, seconds: int) -> None:
    assert getattr(RetentionPolicy(**{field: seconds}), field) == seconds


def test_type_error_wins_over_value_error_for_bool() -> None:
    """Un `bool` es `TypeError` aunque como entero (1) estaría en rango."""
    with pytest.raises(TypeError):
        RetentionPolicy(flood_individual_limit=True)


# ---------------------------------------------------------------------------
# El método limit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("cls", list(RetentionClass))
def test_limit_without_budget_is_none(cls: Any) -> None:
    assert RetentionPolicy().limit(cls) is None


def test_limit_per_class() -> None:
    policy = RetentionPolicy(total_bytes=10_000, p0_reserve_bytes=1_500, critical_reserve_bytes=400)
    assert policy.limit(RetentionClass.CRITICAL) == 10_000
    assert policy.limit(RetentionClass.PROTECTED) == 10_000 - 400
    general = 10_000 - 1_500
    assert policy.limit(RetentionClass.FLOOD) == general
    assert policy.limit(RetentionClass.CONTEXT) == general
    assert policy.limit(RetentionClass.TELEMETRY) == general


def test_limits_are_nested() -> None:
    """La sub-reserva exclusiva está dentro de la protegida (ADR-0012)."""
    policy = RetentionPolicy(total_bytes=777, p0_reserve_bytes=333, critical_reserve_bytes=111)
    critical = policy.limit(RetentionClass.CRITICAL)
    protected = policy.limit(RetentionClass.PROTECTED)
    general = policy.limit(RetentionClass.CONTEXT)
    assert critical is not None
    assert protected is not None
    assert general is not None
    assert general <= protected <= critical


def test_limit_with_reserves_equal_to_total() -> None:
    policy = RetentionPolicy(total_bytes=50, p0_reserve_bytes=50, critical_reserve_bytes=50)
    assert policy.limit(RetentionClass.CRITICAL) == 50
    assert policy.limit(RetentionClass.PROTECTED) == 0
    assert policy.limit(RetentionClass.CONTEXT) == 0


def test_limit_accepts_string_value_of_the_class() -> None:
    """`RetentionClass` es `StrEnum`: su valor de texto es la misma clase."""
    policy = RetentionPolicy(total_bytes=100, p0_reserve_bytes=10, critical_reserve_bytes=1)
    assert policy.limit(RetentionClass("protected")) == 99


# ---------------------------------------------------------------------------
# INV-01 (a) e INV-06: el dominio es puro
# ---------------------------------------------------------------------------

_CHILD_IMPORTS = """
import sys
import guardian_domain.retention  # noqa: F401
bad = sorted(
    m for m in sys.modules
    if m == "sqlite3" or m.startswith("sqlite3.") or m == "_sqlite3"
    or m.startswith("guardian_adapters") or m.startswith("guardian_edge")
)
print(",".join(bad))
"""


def test_retention_domain_does_not_import_sqlite_or_adapters() -> None:
    """INV-01 (a): solo `guardian_adapters.sqlite_store` importa `sqlite3`; INV-06: el
    dominio no importa adaptadores."""
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD_IMPORTS],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == ""
