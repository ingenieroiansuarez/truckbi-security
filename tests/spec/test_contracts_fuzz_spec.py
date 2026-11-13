"""Fuzzing de `validate_event` y `validate_scenario` con hypothesis (ROADMAP Sprint 1, Seguridad).

Propiedad común: para cualquier entrada, el resultado es un modelo validado o una
`ContractViolation` con `issues` bien formados; nunca otra excepción.

Además, prueba diferencial en una sola dirección contra un oráculo independiente
(jsonschema 2020-12 con aserción de `format`): si la implementación acepta, el
oráculo también. La implementación puede ser más estricta (tamaño, `NaN`, `\\n`
final), nunca más permisiva que el schema.
"""

from __future__ import annotations

import copy
import json
import math
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from guardian_contracts import (
    ContractViolation,
    GuardianEvent,
    Issue,
    Scenario,
    parse_event,
    serialize_event,
    validate_event,
    validate_scenario,
)

pytestmark = pytest.mark.spec

FUZZ = settings(
    max_examples=400,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)

_scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(2**70), max_value=2**70),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=40),
)
json_values = st.recursive(
    _scalars,
    lambda children: st.one_of(
        st.lists(children, max_size=6),
        st.dictionaries(st.text(max_size=20), children, max_size=6),
    ),
    max_leaves=30,
)

_python_oddities = st.one_of(
    st.just(float("nan")),
    st.just(float("inf")),
    st.just(-float("inf")),
    st.just(Decimal("1.5")),
    st.just(complex(1, 1)),
    st.just(b"bytes"),
    st.just(object()),
    st.just(datetime(2026, 1, 1, tzinfo=UTC)),
    st.frozensets(st.integers(), max_size=3),
    st.tuples(st.integers(), st.integers()),
)
python_values = st.recursive(
    st.one_of(_scalars, _python_oddities),
    lambda children: st.one_of(
        st.lists(children, max_size=5),
        st.tuples(children, children),
        st.dictionaries(
            st.one_of(st.text(max_size=10), st.integers(), st.none()), children, max_size=5
        ),
    ),
    max_leaves=25,
)


def _check_violation(exc: ContractViolation) -> None:
    assert isinstance(exc.issues, tuple)
    assert exc.issues
    for issue in exc.issues:
        assert isinstance(issue, Issue)
        assert isinstance(issue.path, str)
        assert issue.path.startswith("$")
        assert isinstance(issue.message, str)


def _event_outcome(obj: object) -> GuardianEvent | None:
    try:
        event = validate_event(obj)
    except ContractViolation as exc:
        _check_violation(exc)
        return None
    assert isinstance(event, GuardianEvent)
    return event


def _scenario_outcome(obj: object) -> Scenario | None:
    try:
        scenario = validate_scenario(obj)
    except ContractViolation as exc:
        _check_violation(exc)
        return None
    assert isinstance(scenario, Scenario)
    return scenario


def _set_path(obj: Any, path: list[Any], value: Any) -> None:
    target = obj
    for key in path[:-1]:
        target = target[key]
    if value is _DELETE:
        del target[path[-1]]
    else:
        target[path[-1]] = value


_DELETE = object()


def _paths_of(obj: Any, prefix: list[Any] | None = None) -> list[list[Any]]:
    prefix = prefix or []
    out: list[list[Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.append([*prefix, k])
            out.extend(_paths_of(v, [*prefix, k]))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.append([*prefix, i])
            out.extend(_paths_of(v, [*prefix, i]))
    return out


# ---------------------------------------------------------------------------
# validate_event
# ---------------------------------------------------------------------------


@FUZZ
@given(obj=json_values)
def test_fuzz_arbitrary_json_values(obj: Any) -> None:
    assert _event_outcome(obj) is None


@FUZZ
@given(
    obj=st.dictionaries(
        st.sampled_from(
            [
                "schema_version",
                "event_id",
                "tenant_id",
                "device_id",
                "vehicle_id",
                "boot_id",
                "sequence",
                "occurred_at",
                "clock_uncertainty_ms",
                "event_type",
                "source",
                "payload",
                "correlation_id",
                "causation_id",
            ]
        ),
        json_values,
    )
)
def test_fuzz_envelope_shaped_objects(obj: dict[str, Any]) -> None:
    _event_outcome(obj)


@FUZZ
@given(obj=python_values)
def test_fuzz_arbitrary_python_objects(obj: Any) -> None:
    assert _event_outcome(obj) is None


@FUZZ
@given(data=st.data())
def test_fuzz_mutations_of_valid_events_differential(
    spec: SimpleNamespace, data: st.DataObject
) -> None:
    event_type = data.draw(st.sampled_from(spec.event_types))
    obj = spec.make_event(event_type)
    for _ in range(data.draw(st.integers(1, 3))):
        paths = _paths_of(obj)
        if not paths:
            break
        path = data.draw(st.sampled_from(paths))
        value = data.draw(st.one_of(json_values, st.just(_DELETE)))
        _set_path(obj, path, value)
    snapshot = copy.deepcopy(obj)
    event = _event_outcome(obj)
    if event is not None:
        assert spec.oracle_event_valid(snapshot), snapshot
        assert parse_event(serialize_event(event)) == event
    assert obj == snapshot  # validar no modifica la entrada


@FUZZ
@given(data=st.data())
def test_fuzz_python_oddities_inside_valid_events(
    spec: SimpleNamespace, data: st.DataObject
) -> None:
    """Tipos de Python que no son JSON dentro de un evento: rechazo, o éxito serializable."""
    event_type = data.draw(st.sampled_from(spec.event_types))
    obj = spec.make_event(event_type)
    path = data.draw(st.sampled_from(_paths_of(obj)))
    _set_path(obj, path, data.draw(_python_oddities))
    event = _event_outcome(obj)
    if event is not None:
        assert parse_event(serialize_event(event)) == event


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("confidence", float("nan")),
        ("confidence", float("inf")),
        ("speed_kph", float("nan")),
        ("speed_kph", float("inf")),
    ],
)
def test_non_finite_python_floats_are_rejected(
    spec: SimpleNamespace, field: str, value: float
) -> None:
    """AMBIGÜEDAD A-11: `NaN` como objeto de Python (no JSON) en `validate_event`.

    jsonschema deja pasar `NaN` en `minimum`/`maximum` (toda comparación es falsa).
    Interpretación asumida: se rechaza, porque `serialize_event` no podría producir
    JSON válido y `parse_event` rechaza `NaN` (la ida y vuelta se rompería).
    """
    event_type = "camera.person_detected" if field == "confidence" else "motion.changed"
    obj = spec.make_event(event_type, payload_overrides={field: value})
    assert math.isnan(value) or math.isinf(value)
    with pytest.raises(ContractViolation):
        validate_event(obj)


def test_cyclic_structures_are_rejected(spec: SimpleNamespace) -> None:
    obj = spec.make_event()
    obj["payload"]["self"] = obj
    with pytest.raises(ContractViolation):
        validate_event(obj)
    loop: list[Any] = []
    loop.append(loop)
    obj = spec.make_event("camera.person_detected", payload_overrides={"bbox": loop})
    with pytest.raises(ContractViolation):
        validate_event(obj)
    top: dict[str, Any] = {}
    top["payload"] = top
    with pytest.raises(ContractViolation):
        validate_event(top)


@pytest.mark.parametrize("depth", [2_000, 100_000])
def test_deep_python_nesting_is_rejected(spec: SimpleNamespace, depth: int) -> None:
    nested: Any = 0
    for _ in range(depth):
        nested = [nested]
    with pytest.raises(ContractViolation):
        validate_event(spec.make_event(payload_overrides={"x": nested}))
    with pytest.raises(ContractViolation):
        validate_event(
            spec.make_event("camera.person_detected", payload_overrides={"bbox": nested})
        )


def test_non_string_keys_are_rejected(spec: SimpleNamespace) -> None:
    obj: dict[Any, Any] = spec.make_event()
    obj[1] = "x"
    with pytest.raises(ContractViolation):
        validate_event(obj)
    obj = spec.make_event()
    obj["payload"][None] = True
    with pytest.raises(ContractViolation):
        validate_event(obj)


def test_oversized_python_object_is_rejected(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD A-12: el límite de 16 KiB se exige en `parse_event`; para `validate_event`
    no se dice. Un evento válido no puede exceder el tamaño (todo campo está acotado),
    así que aquí basta con que un objeto enorme se rechace como `ContractViolation`.
    """
    obj = spec.make_event(payload_overrides={"x": "y" * 100_000})
    with pytest.raises(ContractViolation):
        validate_event(obj)


def test_oracle_has_format_assertion(spec: SimpleNamespace) -> None:
    """Autoprueba del oráculo: si no aplicara `format`, la prueba diferencial no valdría."""
    assert not spec.oracle_event_valid(spec.make_event(occurred_at="2026-02-30T00:00:00Z"))
    assert spec.oracle_event_valid(spec.make_event())


# ---------------------------------------------------------------------------
# validate_scenario
# ---------------------------------------------------------------------------


@FUZZ
@given(obj=json_values)
def test_fuzz_scenario_arbitrary_json(obj: Any) -> None:
    assert _scenario_outcome(obj) is None


@FUZZ
@given(obj=python_values)
def test_fuzz_scenario_arbitrary_python(obj: Any) -> None:
    assert _scenario_outcome(obj) is None


@FUZZ
@given(data=st.data())
def test_fuzz_scenario_mutations_differential(spec: SimpleNamespace, data: st.DataObject) -> None:
    obj = spec.load_json(spec.s06_path)
    for _ in range(data.draw(st.integers(1, 3))):
        paths = _paths_of(obj)
        path = data.draw(st.sampled_from(paths))
        _set_path(obj, path, data.draw(st.one_of(json_values, st.just(_DELETE))))
    snapshot = copy.deepcopy(obj)
    scenario = _scenario_outcome(obj)
    if scenario is not None:
        assert spec.oracle_scenario_valid(snapshot), snapshot
        incidents = snapshot["expect"]["incidents"]
        assert incidents["count"] >= len(incidents.get("kinds", []))
    assert obj == snapshot


def test_cyclic_scenario_is_rejected(spec: SimpleNamespace) -> None:
    obj = spec.load_json(spec.s06_path)
    obj["events"][0]["payload"]["loop"] = obj
    with pytest.raises(ContractViolation):
        validate_scenario(obj)


def test_scenario_round_trips_through_json(spec: SimpleNamespace) -> None:
    obj = spec.load_json(spec.s06_path)
    scenario = validate_scenario(obj)
    assert json.loads(json.dumps(spec.to_plain(scenario.raw))) == obj
