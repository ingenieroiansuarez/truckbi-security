"""Especificación del contrato del resumen de agregación (schema 1.1, ADR-0008).

Fuente: SPRINT-02-PLAN §5.4 ("Contrato del resumen") con los cambios de §5.5 (en
`tamper.detected` el resumen exige además `sensor_ids` y `other_sensor_events`),
ADR-0008 (cambio aditivo sube la menor; `schema_version` 1.0 a 1.999), ADR-0012
(agregación de `identity.failed` y `tamper.detected`), PROTOCOLO_EVENTOS §1 y el schema
`packages/contracts/schemas/guardian-event.v1.schema.json`.

Cubre: `payload.aggregate` opcional en `payload_identity_failed` y `payload_tamper`,
objeto cerrado con cinco campos obligatorios (`count` 1..1e9, tres `utc`, `window_s`
60..86400), más `sensor_ids` (1 a 32 `id` distintos) y `other_sensor_events` (0..1e9)
en `tamper.detected`; inválido con `schema_version` "1.0" y válido sin él en 1.0; no admitido en
otros tipos; bordes exactos; ejemplos nuevos del repo con su `.expect`. Cada caso se
contrasta con la API (`validate_event`) y con un oráculo independiente (jsonschema con
aserción de `format`) cuando el caso es expresable en el schema.

Las ambigüedades se marcan con `AMBIGÜEDAD R-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import ContractViolation, parse_event, serialize_event, validate_event

pytestmark = pytest.mark.spec

FLOOD_PAYLOADS: dict[str, dict[str, Any]] = {
    "identity.failed": {"method": "nfc_pin", "reason": "locked_out", "attempt_count": 5},
    "tamper.detected": {"sensor_id": "enclosure-1", "kind": "enclosure_open"},
}
AGGREGATE: dict[str, Any] = {
    "count": 7,
    "first_occurred_at": "2026-01-01T00:00:01Z",
    "last_occurred_at": "2026-01-01T00:09:59.5Z",
    "window_started_at": "2026-01-01T00:00:00Z",
    "window_s": 600,
}
AGGREGATE_FIELDS = (
    "count",
    "first_occurred_at",
    "last_occurred_at",
    "window_started_at",
    "window_s",
)
# §5.5 (ADV-0005-55 y ADV-0005-10): en `tamper.detected` el resumen lleva además los
# sensores de los agregados (de 1 a 32, distintos) y cuántos vinieron de otros sensores.
TAMPER_EXTRA: dict[str, Any] = {"sensor_ids": ["enclosure-1"], "other_sensor_events": 0}
TAMPER_FIELDS = (*AGGREGATE_FIELDS, *TAMPER_EXTRA)


def _base_aggregate(event_type: str) -> dict[str, Any]:
    if event_type == "tamper.detected":
        return {**AGGREGATE, **TAMPER_EXTRA}
    return dict(AGGREGATE)


_UNSET: Any = object()


def _summary(
    spec: SimpleNamespace,
    event_type: str,
    *,
    version: str = "1.1",
    aggregate: Any = _UNSET,
    **changes: Any,
) -> dict[str, Any]:
    agg = _base_aggregate(event_type) if aggregate is _UNSET else aggregate
    agg = {**agg, **changes} if isinstance(agg, dict) else agg
    return spec.make_event(
        event_type,
        payload_overrides={**FLOOD_PAYLOADS[event_type], "aggregate": agg},
        schema_version=version,
    )


def _assert_valid(spec: SimpleNamespace, data: dict[str, Any]) -> None:
    assert spec.oracle_event_valid(data), "el schema debe aceptarlo"
    event = validate_event(data)
    assert parse_event(serialize_event(event)) == event
    assert spec.to_plain(event.payload) == data["payload"]


def _assert_invalid(spec: SimpleNamespace, data: dict[str, Any], *, oracle: bool = True) -> None:
    if oracle:
        assert not spec.oracle_event_valid(data), "el schema debe rechazarlo"
    with pytest.raises(ContractViolation):
        validate_event(data)


@pytest.fixture(params=sorted(FLOOD_PAYLOADS))
def flood_type(request: pytest.FixtureRequest) -> str:
    return str(request.param)


# ---------------------------------------------------------------------------
# Camino feliz
# ---------------------------------------------------------------------------


def test_summary_with_aggregate_in_1_1_is_valid(spec: SimpleNamespace, flood_type: str) -> None:
    _assert_valid(spec, _summary(spec, flood_type))


def test_aggregate_is_optional_in_1_1(spec: SimpleNamespace, flood_type: str) -> None:
    data = spec.make_event(flood_type, FLOOD_PAYLOADS[flood_type], schema_version="1.1")
    _assert_valid(spec, data)


def test_event_1_0_without_aggregate_is_still_valid(spec: SimpleNamespace, flood_type: str) -> None:
    """ADR-0008: el cambio es aditivo; lo que ya era válido sigue siéndolo."""
    _assert_valid(spec, spec.make_event(flood_type, FLOOD_PAYLOADS[flood_type]))


@pytest.mark.parametrize(
    "reason",
    ["bad_pin", "unknown_credential", "challenge_failed", "replay_detected", "locked_out"],
)
def test_aggregate_for_every_identity_reason(spec: SimpleNamespace, reason: str) -> None:
    data = spec.make_event(
        "identity.failed",
        payload_overrides={"reason": reason, "aggregate": dict(AGGREGATE)},
        schema_version="1.1",
    )
    _assert_valid(spec, data)


@pytest.mark.parametrize(
    "kind", ["enclosure_open", "wire_cut", "camera_occluded", "device_moved", "other"]
)
def test_aggregate_for_every_tamper_kind(spec: SimpleNamespace, kind: str) -> None:
    data = spec.make_event(
        "tamper.detected",
        payload_overrides={"kind": kind, "aggregate": _base_aggregate("tamper.detected")},
        schema_version="1.1",
    )
    _assert_valid(spec, data)


def test_schema_version_pattern_still_accepts_1_1(spec: SimpleNamespace) -> None:
    pattern = spec.event_schema["properties"]["schema_version"]["pattern"]
    assert pattern == r"^1\.(0|[1-9][0-9]{0,2})$"


# ---------------------------------------------------------------------------
# Versión: `aggregate` exige 1.1 o más
# ---------------------------------------------------------------------------


def test_aggregate_with_schema_1_0_is_invalid(spec: SimpleNamespace, flood_type: str) -> None:
    _assert_invalid(spec, _summary(spec, flood_type, version="1.0"))


def test_aggregate_in_newer_minor_versions(spec: SimpleNamespace, flood_type: str) -> None:
    """AMBIGÜEDAD R-02: el plan solo prohíbe "1.0". Se lee que cualquier menor ≥ 1
    (1.2, 1.999) también admite `aggregate`, porque los cambios son aditivos."""
    for version in ("1.2", "1.999"):
        _assert_valid(spec, _summary(spec, flood_type, version=version))


# ---------------------------------------------------------------------------
# Objeto cerrado y campos obligatorios
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("missing", AGGREGATE_FIELDS)
def test_every_aggregate_field_is_required(
    spec: SimpleNamespace, flood_type: str, missing: str
) -> None:
    agg = {k: v for k, v in _base_aggregate(flood_type).items() if k != missing}
    _assert_invalid(spec, _summary(spec, flood_type, aggregate=agg))


def test_aggregate_is_closed(spec: SimpleNamespace, flood_type: str) -> None:
    _assert_invalid(spec, _summary(spec, flood_type, extra=1))
    _assert_invalid(spec, _summary(spec, flood_type, device_ids=["sim-device-02"]))


@pytest.mark.parametrize("value", [None, [], 7, "7", True])
def test_aggregate_must_be_an_object(spec: SimpleNamespace, flood_type: str, value: Any) -> None:
    _assert_invalid(spec, _summary(spec, flood_type, aggregate=value))


def test_empty_aggregate_is_invalid(spec: SimpleNamespace, flood_type: str) -> None:
    _assert_invalid(spec, _summary(spec, flood_type, aggregate={}))


# ---------------------------------------------------------------------------
# count
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("count", [1, 2, 999_999_999, 1_000_000_000])
def test_count_inside_bounds(spec: SimpleNamespace, flood_type: str, count: int) -> None:
    _assert_valid(spec, _summary(spec, flood_type, count=count))


@pytest.mark.parametrize("count", [0, -1, 1_000_000_001, 2**53 - 1])
def test_count_outside_bounds(spec: SimpleNamespace, flood_type: str, count: int) -> None:
    _assert_invalid(spec, _summary(spec, flood_type, count=count))


@pytest.mark.parametrize("count", [True, "5", 5.5, None])
def test_count_must_be_integer(spec: SimpleNamespace, flood_type: str, count: Any) -> None:
    _assert_invalid(spec, _summary(spec, flood_type, count=count))


# ---------------------------------------------------------------------------
# window_s
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("window_s", [60, 61, 600, 86_399, 86_400])
def test_window_s_inside_bounds(spec: SimpleNamespace, flood_type: str, window_s: int) -> None:
    _assert_valid(spec, _summary(spec, flood_type, window_s=window_s))


@pytest.mark.parametrize("window_s", [0, 59, 86_401, -600])
def test_window_s_outside_bounds(spec: SimpleNamespace, flood_type: str, window_s: int) -> None:
    _assert_invalid(spec, _summary(spec, flood_type, window_s=window_s))


@pytest.mark.parametrize("window_s", [True, "600", 600.5, None])
def test_window_s_must_be_integer(spec: SimpleNamespace, flood_type: str, window_s: Any) -> None:
    _assert_invalid(spec, _summary(spec, flood_type, window_s=window_s))


# ---------------------------------------------------------------------------
# Instantes `utc`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["first_occurred_at", "last_occurred_at", "window_started_at"])
@pytest.mark.parametrize(
    "value",
    [
        "2026-01-01T00:00:00",  # sin Z
        "2026-01-01T00:00:00+00:00",
        "2026-01-01 00:00:00Z",
        "2026-01-01T00:00:00Z\n",
        "2026-13-01T00:00:00Z",
        "2026-01-01T00:00:00.1234567Z",
        "",
        None,
        0,
    ],
    ids=repr,
)
def test_instants_must_be_utc(
    spec: SimpleNamespace, flood_type: str, field: str, value: Any
) -> None:
    # `\n` final: el oráculo de Python acepta lo que ECMA-262 rechaza; solo se pide a la API.
    oracle = not (isinstance(value, str) and value.endswith("\n"))
    _assert_invalid(spec, _summary(spec, flood_type, **{field: value}), oracle=oracle)


@pytest.mark.parametrize("field", ["first_occurred_at", "last_occurred_at", "window_started_at"])
def test_instants_are_checked_with_format(
    spec: SimpleNamespace, flood_type: str, field: str
) -> None:
    """PROTOCOLO_EVENTOS §1: el 30 de febrero solo lo rechaza `format`."""
    _assert_invalid(spec, _summary(spec, flood_type, **{field: "2026-02-30T00:00:00Z"}))


def test_schema_does_not_order_first_and_last(spec: SimpleNamespace, flood_type: str) -> None:
    """§5.4: el schema no puede expresar `first ≤ last`; lo garantiza el store (se prueba
    en `test_retention_flood_spec.py`). Aquí solo se fija que el schema no lo intenta."""
    data = _summary(
        spec,
        flood_type,
        first_occurred_at="2026-01-01T00:10:00Z",
        last_occurred_at="2026-01-01T00:00:00Z",
    )
    assert spec.oracle_event_valid(data)


# ---------------------------------------------------------------------------
# §5.5: campos propios del resumen de `tamper.detected`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("missing", list(TAMPER_EXTRA))
def test_tamper_aggregate_requires_sensor_fields(spec: SimpleNamespace, missing: str) -> None:
    agg = {k: v for k, v in _base_aggregate("tamper.detected").items() if k != missing}
    _assert_invalid(spec, _summary(spec, "tamper.detected", aggregate=agg))


def test_tamper_aggregate_without_extras_is_invalid(spec: SimpleNamespace) -> None:
    """Los cinco campos de §5.4 ya no bastan en `tamper.detected`."""
    _assert_invalid(spec, _summary(spec, "tamper.detected", aggregate=dict(AGGREGATE)))


@pytest.mark.parametrize("key", list(TAMPER_EXTRA))
def test_identity_aggregate_keeps_only_the_five_fields(spec: SimpleNamespace, key: str) -> None:
    """§5.5: en `identity.failed` el objeto sigue con los cinco campos de §5.4."""
    _assert_invalid(spec, _summary(spec, "identity.failed", **{key: TAMPER_EXTRA[key]}))


@pytest.mark.parametrize(
    "sensor_ids",
    [
        ["enclosure-1"],
        ["cam-cabin", "enclosure-1"],
        [f"sensor-{i:02d}" for i in range(32)],
    ],
    ids=["one", "two", "thirty-two"],
)
def test_sensor_ids_inside_bounds(spec: SimpleNamespace, sensor_ids: list[str]) -> None:
    _assert_valid(spec, _summary(spec, "tamper.detected", sensor_ids=sensor_ids))


@pytest.mark.parametrize(
    "sensor_ids",
    [
        [],
        [f"sensor-{i:02d}" for i in range(33)],
        ["enclosure-1", "enclosure-1"],
        ["Enclosure-1"],
        ["-bad"],
        [""],
        [1],
        "enclosure-1",
        None,
    ],
    ids=["empty", "thirty-three", "repeated", "upper", "dash", "blank", "int", "str", "none"],
)
def test_sensor_ids_outside_bounds(spec: SimpleNamespace, sensor_ids: Any) -> None:
    _assert_invalid(spec, _summary(spec, "tamper.detected", sensor_ids=sensor_ids))


@pytest.mark.parametrize("other", [0, 1, 1_000_000_000])
def test_other_sensor_events_inside_bounds(spec: SimpleNamespace, other: int) -> None:
    _assert_valid(spec, _summary(spec, "tamper.detected", other_sensor_events=other))


@pytest.mark.parametrize("other", [-1, 1_000_000_001, True, "0", 0.5, None])
def test_other_sensor_events_outside_bounds(spec: SimpleNamespace, other: Any) -> None:
    _assert_invalid(spec, _summary(spec, "tamper.detected", other_sensor_events=other))


def test_schema_cannot_order_sensor_ids(spec: SimpleNamespace) -> None:
    """§5.5 dice "ordenados"; el schema no puede expresarlo (lo garantiza el store, ver
    `test_retention_flood_spec.py`). Aquí solo se fija que el schema no lo intenta."""
    data = _summary(spec, "tamper.detected", sensor_ids=["zz-sensor", "aa-sensor"])
    assert spec.oracle_event_valid(data)


# ---------------------------------------------------------------------------
# Solo en los dos tipos de inundación
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "event_type",
    [
        "panic.pressed",
        "door.opened",
        "identity.authenticated",
        "device.heartbeat",
        "config.applied",
    ],
)
def test_aggregate_is_not_allowed_in_other_payloads(spec: SimpleNamespace, event_type: str) -> None:
    data = spec.make_event(
        event_type, payload_overrides={"aggregate": dict(AGGREGATE)}, schema_version="1.1"
    )
    _assert_invalid(spec, data)


def test_aggregate_is_not_allowed_in_the_envelope(spec: SimpleNamespace, flood_type: str) -> None:
    data = spec.make_event(flood_type, FLOOD_PAYLOADS[flood_type], schema_version="1.1")
    data["aggregate"] = _base_aggregate(flood_type)
    _assert_invalid(spec, data)


def test_schema_defines_aggregate_in_both_payloads(spec: SimpleNamespace) -> None:
    defs = spec.event_schema["$defs"]
    for name in ("payload_identity_failed", "payload_tamper"):
        node = defs[name]
        assert node["additionalProperties"] is False
        assert "aggregate" in node["properties"]
        assert "aggregate" not in node.get("required", [])


# ---------------------------------------------------------------------------
# INV-07: el resumen no abre un hueco para datos sensibles
# ---------------------------------------------------------------------------


def test_aggregate_does_not_accept_free_text_fields(spec: SimpleNamespace) -> None:
    """Un PIN o UID sintético colado como campo del resumen se rechaza."""
    for key, value in (
        ("pin", spec.synthetic_pin()),
        ("nfc_uid", spec.synthetic_nfc_uids()[0]),
        ("driver_name", "sim-name"),
    ):
        data = _summary(spec, "identity.failed", **{key: value})
        _assert_invalid(spec, data)
        with pytest.raises(ContractViolation) as info:
            validate_event(data)
        assert value not in str(info.value)


# ---------------------------------------------------------------------------
# Ejemplos nuevos del repo
# ---------------------------------------------------------------------------


def _example_has_aggregate(spec: SimpleNamespace, path: Any) -> tuple[str, str, Any] | None:
    data = spec.load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("payload"), dict):
        return None
    if "aggregate" not in data["payload"]:
        return None
    return (
        str(data.get("event_type")),
        str(data.get("schema_version")),
        data["payload"]["aggregate"],
    )


@pytest.mark.parametrize("event_type", sorted(FLOOD_PAYLOADS))
def test_repo_has_a_valid_aggregate_example_per_type(
    spec: SimpleNamespace, event_type: str
) -> None:
    found = [
        path
        for path in spec.valid_examples
        if (info := _example_has_aggregate(spec, path)) is not None and info[0] == event_type
    ]
    assert found, f"falta un ejemplo válido de {event_type} con `aggregate`"
    for path in found:
        _assert_valid(spec, spec.load_json(path))


def test_repo_has_invalid_example_aggregate_in_1_0(spec: SimpleNamespace) -> None:
    found = [
        path
        for path in spec.invalid_examples
        if (info := _example_has_aggregate(spec, path)) is not None and info[1] == "1.0"
    ]
    assert found, "falta un ejemplo inválido con `aggregate` en 1.0"
    for path in found:
        assert path.with_suffix(".expect").is_file()
        _assert_invalid(spec, spec.load_json(path))


def test_repo_has_invalid_example_count_zero(spec: SimpleNamespace) -> None:
    found = [
        path
        for path in spec.invalid_examples
        if (info := _example_has_aggregate(spec, path)) is not None
        and isinstance(info[2], dict)
        and info[2].get("count") == 0
    ]
    assert found, "falta un ejemplo inválido con `count: 0`"
    for path in found:
        expected_path, message = spec.expect_for(path)
        assert expected_path.startswith("$.payload.aggregate"), expected_path
        assert message
        with pytest.raises(ContractViolation) as info:
            validate_event(spec.load_json(path))
        assert expected_path in {i.path for i in info.value.issues}
