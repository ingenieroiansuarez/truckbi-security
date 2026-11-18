"""Especificación de `validate_event` y del modelo `GuardianEvent` (SPRINT-01-PLAN §4.3).

Fuente: PROTOCOLO_EVENTOS.md, ADR-0008, ADR-0011, METODOLOGIA §9 y el schema
`guardian-event.v1.schema.json` (que manda sobre el documento).

Cubre: cada ejemplo válido pasa y conserva sus valores; cada ejemplo inválido
falla con `ContractViolation` y con la ruta del `.expect`; aserción de `format`
(30 de febrero y otras fechas imposibles que el patrón deja pasar); límites del
sobre; patrones sin `\\n` final; matriz tipo x fuente contra el schema;
`INPUT_EVENT_TYPES`, `DERIVED_EVENT_TYPES` y `allowed_sources`; reglas del contrato
(PROTOCOLO §2) ligadas a INV-01, INV-03 e INV-06; campos del modelo contra el
schema; inmutabilidad.
"""

from __future__ import annotations

import contextlib
import copy
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import (
    DERIVED_EVENT_TYPES,
    INPUT_EVENT_TYPES,
    ContractViolation,
    GuardianEvent,
    Issue,
    allowed_sources,
    serialize_event,
    validate_event,
)
from guardian_domain.clock import format_utc

pytestmark = pytest.mark.spec


def _violation(obj: object) -> ContractViolation:
    with pytest.raises(ContractViolation) as info:
        validate_event(obj)
    return info.value


def _paths(exc: ContractViolation) -> set[str]:
    return {issue.path for issue in exc.issues}


def _assert_well_formed_violation(exc: ContractViolation) -> None:
    assert isinstance(exc.issues, tuple)
    assert len(exc.issues) >= 1
    for issue in exc.issues:
        assert isinstance(issue, Issue)
        assert isinstance(issue.path, str)
        assert issue.path.startswith("$")
        assert isinstance(issue.message, str)
        assert issue.message


# ---------------------------------------------------------------------------
# Ejemplos del repo
# ---------------------------------------------------------------------------


def test_valid_example_passes_and_keeps_values(
    spec: SimpleNamespace, valid_example_path: Any
) -> None:
    raw = spec.load_json(valid_example_path)
    event = validate_event(copy.deepcopy(raw))
    assert isinstance(event, GuardianEvent)
    assert event.schema_version == raw["schema_version"]
    assert event.event_id == uuid.UUID(raw["event_id"])
    assert isinstance(event.event_id, uuid.UUID)
    assert event.boot_id == uuid.UUID(raw["boot_id"])
    assert isinstance(event.boot_id, uuid.UUID)
    assert (event.tenant_id, event.device_id, event.vehicle_id) == (
        raw["tenant_id"],
        raw["device_id"],
        raw["vehicle_id"],
    )
    assert event.sequence == raw["sequence"]
    assert type(event.sequence) is int
    # occurred_at se conserva tal cual: no se normaliza ni se reescribe la fracción.
    assert event.occurred_at == raw["occurred_at"]
    assert event.clock_uncertainty_ms == raw["clock_uncertainty_ms"]
    assert event.event_type == raw["event_type"]
    assert event.source == raw["source"]
    assert spec.to_plain(event.payload) == raw["payload"]
    for key in ("correlation_id", "causation_id"):
        value = raw.get(key)
        assert getattr(event, key) == (uuid.UUID(value) if value is not None else None)


def test_invalid_example_fails_with_expected_path(
    spec: SimpleNamespace, invalid_example_path: Any
) -> None:
    """La ruta de la primera línea del `.expect` está entre los `issues`.

    AMBIGÜEDAD A-05: la segunda línea del `.expect` es el mensaje de jsonschema que
    exige G18 a `check-jsonschema`; la API solo dice `message: str`, así que aquí no
    se compara el texto del mensaje.
    """
    raw = spec.load_json(invalid_example_path)
    expected_path, _ = spec.expect_for(invalid_example_path)
    exc = _violation(raw)
    _assert_well_formed_violation(exc)
    assert expected_path in _paths(exc), (expected_path, exc.issues)


def test_every_invalid_example_has_expect_file(spec: SimpleNamespace) -> None:
    for path in spec.invalid_examples:
        expected_path, message = spec.expect_for(path)
        assert expected_path.startswith("$")
        assert message


# ---------------------------------------------------------------------------
# Aserción de `format` (PROTOCOLO §1): fechas que el patrón deja pasar
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "2026-02-30T00:00:00Z",
        "2026-02-29T00:00:00Z",
        "2100-02-29T00:00:00Z",
        "2026-04-31T12:00:00Z",
        "2026-06-31T12:00:00Z",
        "2026-09-31T12:00:00Z",
        "2026-11-31T12:00:00Z",
    ],
)
def test_impossible_date_matching_pattern_is_rejected_by_format(
    spec: SimpleNamespace, value: str
) -> None:
    assert spec.matches_utc(value), "el caso debe pasar el patrón para probar `format`"
    exc = _violation(spec.make_event(occurred_at=value))
    assert "$.occurred_at" in _paths(exc)


def test_format_is_asserted_inside_payload_too(spec: SimpleNamespace) -> None:
    exc = _violation(
        spec.make_event(
            "maintenance.window_opened", payload_overrides={"expires_at": "2026-02-30T00:00:00Z"}
        )
    )
    assert "$.payload.expires_at" in _paths(exc)


@pytest.mark.parametrize(
    "value",
    [
        "2028-02-29T00:00:00Z",
        "2000-02-29T23:59:59Z",
        "2026-12-31T23:59:59.999999Z",
        "2026-01-01T00:00:00.1Z",
        "2026-01-01T00:00:00.123456Z",
        "0001-01-01T00:00:00Z",
        "9999-12-31T23:59:59Z",
    ],
)
def test_possible_dates_are_accepted(spec: SimpleNamespace, value: str) -> None:
    event = validate_event(spec.make_event(occurred_at=value))
    assert event.occurred_at == value


@pytest.mark.parametrize(
    "value",
    [
        "2026-01-01T00:00:00",
        "2026-01-01T00:00:00z",
        "2026-01-01t00:00:00Z",
        "2026-01-01 00:00:00Z",
        "2026-01-01T00:00:00+00:00",
        "2026-01-01T00:00:00.Z",
        "2026-01-01T00:00:00.1234567Z",
        "2026-01-01T24:00:00Z",
        "2026-12-31T23:59:60Z",
        "2026-1-01T00:00:00Z",
        "26-01-01T00:00:00Z",
        "2026-01-01",
        "",
        "2026-01-01T00:00:00Z\n",
        " 2026-01-01T00:00:00Z",
    ],
)
def test_non_canonical_utc_strings_are_rejected(spec: SimpleNamespace, value: str) -> None:
    exc = _violation(spec.make_event(occurred_at=value))
    assert "$.occurred_at" in _paths(exc)


def test_format_utc_output_is_a_valid_occurred_at(spec: SimpleNamespace) -> None:
    for dt in (
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 11, 12, 20, 0, 5, 250000, tzinfo=UTC),
        datetime(1, 1, 1, tzinfo=UTC),
        datetime(2028, 2, 29, 23, 59, 59, 1, tzinfo=UTC),
    ):
        stamp = format_utc(dt)
        assert validate_event(spec.make_event(occurred_at=stamp)).occurred_at == stamp


# ---------------------------------------------------------------------------
# Límites del sobre
# ---------------------------------------------------------------------------

_V1 = "00000000-0000-1000-8000-000000000001"
_V7 = "00000000-0000-7000-a000-000000000001"
_V8 = "00000000-0000-8000-b000-000000000001"

ENVELOPE_CASES: list[tuple[str, Any, bool]] = [
    ("schema_version", "1.0", True),
    ("schema_version", "1.1", True),
    ("schema_version", "1.999", True),
    ("schema_version", "1.1000", False),
    ("schema_version", "1.01", False),
    ("schema_version", "1.00", False),
    ("schema_version", "1", False),
    ("schema_version", "1.", False),
    ("schema_version", "0.9", False),
    ("schema_version", "2.0", False),
    ("schema_version", " 1.0", False),
    ("schema_version", "1.0\n", False),
    ("schema_version", 1.0, False),
    ("schema_version", None, False),
    ("event_id", _V1, True),
    ("event_id", _V7, True),
    ("event_id", _V8, True),
    ("event_id", "00000000-0000-0000-8000-000000000001", False),  # versión 0, no nil
    ("event_id", "00000000-0000-9000-8000-000000000001", False),  # versión 9
    ("event_id", "00000000-0000-4000-c000-000000000001", False),  # variante Microsoft
    ("event_id", "00000000-0000-4000-7000-000000000001", False),  # variante NCS
    ("event_id", "00000000-0000-4000-8000-00000000000A", False),  # mayúscula
    ("event_id", "{00000000-0000-4000-8000-000000000001}", False),
    ("event_id", "urn:uuid:00000000-0000-4000-8000-000000000001", False),
    ("event_id", "00000000000040008000000000000001", False),
    ("event_id", "00000000-0000-0000-0000-000000000000", False),
    ("event_id", "ffffffff-ffff-ffff-ffff-ffffffffffff", False),
    ("event_id", "00000000-0000-4000-8000-000000000001\n", False),
    ("event_id", 1, False),
    ("boot_id", "00000000-0000-0000-0000-000000000000", False),
    ("boot_id", "not-a-uuid", False),
    ("tenant_id", "a", True),
    ("tenant_id", "a" * 63, True),
    ("tenant_id", "0-" + "a" * 61, True),
    ("tenant_id", "a" * 64, False),
    ("tenant_id", "", False),
    ("tenant_id", "-a", False),
    ("tenant_id", "A", False),
    ("tenant_id", "a_b", False),
    ("tenant_id", "a.b", False),
    ("tenant_id", "a b", False),
    ("tenant_id", "á", False),
    ("tenant_id", "sim-tenant\n", False),
    ("tenant_id", None, False),
    ("device_id", "sim-device-01\n", False),
    ("device_id", "Sim-Device", False),
    ("vehicle_id", "", False),
    ("vehicle_id", "sim-vehicle-01\n", False),
    ("sequence", 0, True),
    ("sequence", 2**53 - 1, True),
    ("sequence", 2**53, False),
    ("sequence", -1, False),
    ("sequence", True, False),
    ("sequence", False, False),
    ("sequence", "1", False),
    ("sequence", 1.5, False),
    ("sequence", None, False),
    ("clock_uncertainty_ms", 0, True),
    ("clock_uncertainty_ms", 31_536_000_000, True),
    ("clock_uncertainty_ms", 31_536_000_001, False),
    ("clock_uncertainty_ms", -1, False),
    ("clock_uncertainty_ms", True, False),
    ("event_type", "engine.stop", False),
    ("event_type", "IGNITION.CHANGED", False),
    ("event_type", "", False),
    ("event_type", None, False),
    ("source", "SIMULATION", False),
    ("source", "cloud", False),
    ("source", None, False),
    ("payload", [], False),
    ("payload", None, False),
    ("payload", "ignition_on", False),
    ("correlation_id", None, True),
    ("correlation_id", _V7, True),
    ("correlation_id", "", False),
    ("correlation_id", "00000000-0000-0000-0000-000000000000", False),
    ("causation_id", None, True),
    ("causation_id", _V1, True),
    ("causation_id", "x", False),
    ("causation_id", 0, False),
]


@pytest.mark.parametrize(
    ("field", "value", "valid"),
    ENVELOPE_CASES,
    ids=[f"{f}={v!r}" for f, v, _ in ENVELOPE_CASES],
)
def test_envelope_field_limits(spec: SimpleNamespace, field: str, value: Any, valid: bool) -> None:
    obj = spec.make_event()
    obj[field] = value
    if valid:
        event = validate_event(obj)
        # `.get`: un opcional en None puede salir como null u omitido (AMBIGÜEDAD A-08).
        assert json.loads(serialize_event(event)).get(field) == value
    else:
        exc = _violation(obj)
        _assert_well_formed_violation(exc)
        assert f"$.{field}" in _paths(exc) or "$" in _paths(exc), exc.issues


@pytest.mark.parametrize(
    "field", ["tenant_id", "device_id", "vehicle_id", "event_id", "boot_id", "schema_version"]
)
def test_trailing_newline_is_never_accepted(spec: SimpleNamespace, field: str) -> None:
    """Los patrones del schema son ECMA-262: `$` no coincide antes de un `\\n` final.

    El `re` de Python sí lo hace con `re.search`, así que un validador ingenuo deja
    pasar `"sim-tenant\\n"`. Un `id` es identificador de aprovisionamiento, nunca
    texto libre (PROTOCOLO §1, INV-07).
    """
    obj = spec.make_event()
    obj[field] = obj[field] + "\n"
    exc = _violation(obj)
    assert f"$.{field}" in _paths(exc)


def test_integral_float_sequence_is_rejected_or_stays_integer(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD A-06: en JSON Schema 2020-12, `42.0` es `integer`.

    Se acepta rechazarlo o aceptarlo, pero si se acepta el modelo guarda `int` y el
    JSON canónico escribe `42`, no `42.0`.
    """
    try:
        event = validate_event(spec.make_event(sequence=42.0))
    except ContractViolation:
        return
    assert type(event.sequence) is int
    assert b'"sequence":42,' in serialize_event(event) or serialize_event(event).endswith(
        b'"sequence":42}'
    )


@pytest.mark.parametrize(
    "field",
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
    ],
)
def test_missing_required_field_is_rejected_at_root(spec: SimpleNamespace, field: str) -> None:
    obj = spec.make_event()
    del obj[field]
    exc = _violation(obj)
    assert "$" in _paths(exc)


def test_correlation_and_causation_are_optional(spec: SimpleNamespace) -> None:
    obj = spec.make_event()
    assert "correlation_id" not in obj
    event = validate_event(obj)
    assert event.correlation_id is None
    assert event.causation_id is None


def test_unknown_top_level_field_is_rejected_at_root(spec: SimpleNamespace) -> None:
    exc = _violation(spec.make_event(device_epoch=0))
    assert "$" in _paths(exc)


@pytest.mark.parametrize("bad", [None, 0, 1.5, "x", b"{}", [], (), set(), True, object()])
def test_non_object_is_rejected_at_root(bad: object) -> None:
    exc = _violation(bad)
    _assert_well_formed_violation(exc)
    assert "$" in _paths(exc)


# ---------------------------------------------------------------------------
# Tipos y fuentes
# ---------------------------------------------------------------------------


def test_input_and_derived_types_partition_schema_enum(spec: SimpleNamespace) -> None:
    assert isinstance(INPUT_EVENT_TYPES, frozenset)
    assert isinstance(DERIVED_EVENT_TYPES, frozenset)
    assert INPUT_EVENT_TYPES.isdisjoint(DERIVED_EVENT_TYPES)
    assert frozenset(spec.event_types) == INPUT_EVENT_TYPES | DERIVED_EVENT_TYPES


def test_input_types_are_exactly_the_scenario_schema_enum(spec: SimpleNamespace) -> None:
    assert frozenset(spec.scenario_input_types) == INPUT_EVENT_TYPES


def test_derived_types_match_protocol_document(spec: SimpleNamespace) -> None:
    assert frozenset(spec.doc_derived_types) == DERIVED_EVENT_TYPES


def test_no_event_type_names_a_vehicle_actuation_inv01(spec: SimpleNamespace) -> None:
    """Sprint 3 PR B: se compara por palabra (partes separadas por `.` o `_`), no por
    subcadena, porque `clock.tick` contiene `lock` sin nombrar un bloqueo. Cada palabra del
    tipo no puede empezar por una raíz prohibida."""
    forbidden = (
        "engine",
        "immobil",
        "inmovil",
        "starter",
        "lock",
        "unlock",
        "jam",
        "can",
        "j1939",
        "command",
        "actuat",
        "relay",
        "cut",
        "stop",
        "block",
    )
    for event_type in spec.event_types:
        words = event_type.replace("_", ".").split(".")
        assert not any(w.startswith(f) for w in words for f in forbidden), event_type
        assert "can." not in event_type, event_type


def test_actuation_word_check_still_catches_real_names() -> None:
    """Control del cambio anterior: la comparación por palabra sigue atrapando nombres de
    actuación, también dentro de una palabra compuesta."""
    forbidden = ("engine", "lock", "can", "cut", "immobil")
    for bad in ("engine.cut", "door.lock", "door.lock_all", "can.write", "vehicle.immobilize"):
        words = bad.replace("_", ".").split(".")
        assert any(w.startswith(f) for w in words for f in forbidden), bad
    words = ["clock", "tick"]
    assert not any(w.startswith(f) for w in words for f in forbidden)


def test_allowed_sources_match_schema(spec: SimpleNamespace, any_event_type: str) -> None:
    got = allowed_sources(any_event_type)
    assert isinstance(got, frozenset)
    assert got == spec.schema_allowed_sources[any_event_type]
    assert got <= frozenset(spec.sources)
    assert got


@pytest.mark.parametrize("bad", ["engine.stop", "", "INCIDENT.CREATED", "door.opened ", "door"])
def test_allowed_sources_unknown_type_is_key_error(bad: str) -> None:
    with pytest.raises(KeyError):
        allowed_sources(bad)


def test_source_matrix_follows_schema(
    spec: SimpleNamespace, any_event_type: str, any_source: str
) -> None:
    obj = spec.make_event(any_event_type, source=any_source)
    if any_source in spec.schema_allowed_sources[any_event_type]:
        assert validate_event(obj).source == any_source
    else:
        exc = _violation(obj)
        assert "$.source" in _paths(exc)


def test_incidents_and_state_changes_only_come_from_edge_inv06(spec: SimpleNamespace) -> None:
    for event_type in ("incident.created", "incident.updated", "security.state_changed"):
        assert allowed_sources(event_type) == frozenset({"edge"})
    assert allowed_sources("camera.person_detected") == frozenset({"camera", "simulation"})


# ---------------------------------------------------------------------------
# Payload por tipo
# ---------------------------------------------------------------------------


def test_every_type_accepts_its_valid_payload(spec: SimpleNamespace, any_event_type: str) -> None:
    event = validate_event(spec.make_event(any_event_type))
    assert event.event_type == any_event_type
    assert spec.to_plain(event.payload) == spec.valid_payloads[any_event_type]


def test_missing_required_payload_key_is_rejected(
    spec: SimpleNamespace, any_event_type: str
) -> None:
    for key in list(spec.valid_payloads[any_event_type]):
        branch = _payload_schema(spec, any_event_type)
        if key not in branch.get("required", []):
            continue
        exc = _violation(spec.make_event(any_event_type, payload_overrides={key: spec.DELETE}))
        assert any(p.startswith("$.payload") for p in _paths(exc)), (key, exc.issues)


def test_empty_payload_is_rejected(spec: SimpleNamespace, any_event_type: str) -> None:
    exc = _violation(spec.make_event(any_event_type, payload={}))
    assert any(p.startswith("$.payload") for p in _paths(exc))


def test_payload_of_another_type_is_rejected(spec: SimpleNamespace) -> None:
    exc = _violation(
        spec.make_event("ignition.changed", payload=spec.valid_payloads["door.opened"])
    )
    assert any(p.startswith("$.payload") for p in _paths(exc))


def _payload_schema(spec: SimpleNamespace, event_type: str) -> dict[str, Any]:
    for branch in spec.event_schema["allOf"]:
        if branch["if"]["properties"]["event_type"]["const"] == event_type:
            ref = branch["then"]["properties"]["payload"]
            if "allOf" in ref:
                ref = ref["allOf"][0]
            name = ref["$ref"].rsplit("/", 1)[-1]
            schema: dict[str, Any] = spec.event_schema["$defs"][name]
            return schema
    raise AssertionError(event_type)


# ---------------------------------------------------------------------------
# Reglas del contrato (PROTOCOLO §2) e invariantes
# ---------------------------------------------------------------------------

D = object()  # marcador local de "quitar clave"; se traduce a spec.DELETE

RULE_CASES: list[tuple[str, str, dict[str, Any], str | None, bool, str | None]] = [
    # (nombre, tipo, cambios al payload, fuente, válido, ruta esperada)
    (
        "cellular-needs-cellular",
        "connectivity.cellular_lost",
        {"link": "gnss"},
        None,
        False,
        "$.payload.link",
    ),
    (
        "gnss-needs-gnss",
        "connectivity.gnss_lost",
        {"link": "cellular"},
        None,
        False,
        "$.payload.link",
    ),
    ("restored-cellular", "connectivity.restored", {"link": "cellular"}, None, True, None),
    ("restored-gnss", "connectivity.restored", {"link": "gnss"}, None, True, None),
    (
        "signal-dbm-positive",
        "connectivity.restored",
        {"signal_dbm": 1},
        None,
        False,
        "$.payload.signal_dbm",
    ),
    ("signal-dbm-floor", "connectivity.restored", {"signal_dbm": -200}, None, True, None),
    ("link-optional-dbm", "connectivity.restored", {"signal_dbm": D}, None, True, None),
    ("created-kind-other", "incident.created", {"kind": "other"}, None, False, "$.payload.kind"),
    ("updated-kind-other", "incident.updated", {"kind": "other"}, None, False, "$.payload.kind"),
    (
        "created-not-open",
        "incident.created",
        {"status": "acknowledged"},
        None,
        False,
        "$.payload.status",
    ),
    (
        "created-suspicious",
        "incident.created",
        {"security_state": "SUSPICIOUS"},
        None,
        False,
        "$.payload.security_state",
    ),
    (
        "created-normal",
        "incident.created",
        {"security_state": "NORMAL"},
        None,
        False,
        "$.payload.security_state",
    ),
    ("created-alert", "incident.created", {"security_state": "ALERT"}, None, True, None),
    (
        "created-no-sources-inv03",
        "incident.created",
        {"source_event_ids": D},
        None,
        False,
        "$.payload",
    ),
    (
        "created-empty-sources-inv03",
        "incident.created",
        {"source_event_ids": []},
        None,
        False,
        "$.payload.source_event_ids",
    ),
    (
        "created-dup-sources",
        "incident.created",
        {"source_event_ids": ["00000000-0000-4000-8000-000000000005"] * 2},
        None,
        False,
        "$.payload.source_event_ids",
    ),
    (
        "created-256-sources",
        "incident.created",
        {"source_event_ids": [f"00000000-0000-4000-8000-{i:012x}" for i in range(1, 257)]},
        None,
        True,
        None,
    ),
    (
        "created-257-sources",
        "incident.created",
        {"source_event_ids": [f"00000000-0000-4000-8000-{i:012x}" for i in range(1, 258)]},
        None,
        False,
        "$.payload.source_event_ids",
    ),
    ("created-no-rule", "incident.created", {"rule_id": D}, None, False, "$.payload"),
    (
        "created-rule-id-short",
        "incident.created",
        {"rule_id": "R-1"},
        None,
        False,
        "$.payload.rule_id",
    ),
    (
        "created-rule-version-0",
        "incident.created",
        {"rule_version": 0},
        None,
        False,
        "$.payload.rule_version",
    ),
    ("created-from-camera-inv06", "incident.created", {}, "camera", False, "$.source"),
    ("created-from-simulation", "incident.created", {}, "simulation", False, "$.source"),
    ("updated-closed-by-action-recovery", "incident.updated", {}, None, True, None),
    (
        "updated-closed-by-action-normal",
        "incident.updated",
        {"security_state": "NORMAL"},
        None,
        True,
        None,
    ),
    (
        "updated-closed-incident",
        "incident.updated",
        {"security_state": "INCIDENT"},
        None,
        False,
        "$.payload.security_state",
    ),
    (
        "updated-closed-alert",
        "incident.updated",
        {"security_state": "ALERT"},
        None,
        False,
        "$.payload.security_state",
    ),
    (
        "updated-closed-by-rule-inv03",
        "incident.updated",
        {"action_event_id": D, "rule_id": "R-001", "rule_version": 1},
        None,
        False,
        "$.payload",
    ),
    (
        "updated-open-by-rule",
        "incident.updated",
        {
            "status": "open",
            "security_state": "INCIDENT",
            "action_event_id": D,
            "rule_id": "R-001",
            "rule_version": 1,
        },
        None,
        True,
        None,
    ),
    (
        "updated-both-rule-and-action",
        "incident.updated",
        {"status": "open", "rule_id": "R-001", "rule_version": 1},
        None,
        False,
        "$.payload",
    ),
    (
        "updated-neither",
        "incident.updated",
        {"status": "open", "action_event_id": D},
        None,
        False,
        "$.payload",
    ),
    (
        "updated-rule-id-only",
        "incident.updated",
        {"status": "open", "action_event_id": D, "rule_id": "R-001"},
        None,
        False,
        "$.payload",
    ),
    (
        "updated-action-plus-rule-version",
        "incident.updated",
        {"status": "acknowledged", "rule_version": 1},
        None,
        False,
        "$.payload",
    ),
    (
        "updated-empty-sources",
        "incident.updated",
        {"source_event_ids": []},
        None,
        False,
        "$.payload.source_event_ids",
    ),
    ("action-operator-close-remote", "incident.action", {}, None, True, None),
    (
        "action-operator-close-local-adr0010",
        "incident.action",
        {"channel": "local"},
        None,
        False,
        "$.payload.channel",
    ),
    (
        "action-driver-close-local",
        "incident.action",
        {"actor_kind": "driver", "actor_ref": "drv-" + "0" * 31 + "1", "channel": "local"},
        None,
        False,
        "$.payload.action",
    ),
    (
        "action-driver-close-remote",
        "incident.action",
        {"actor_kind": "driver", "actor_ref": "drv-" + "0" * 31 + "1"},
        None,
        False,
        "$.payload.action",
    ),
    (
        "action-driver-ack",
        "incident.action",
        {
            "action": "acknowledge",
            "actor_kind": "driver",
            "actor_ref": "drv-" + "0" * 31 + "1",
            "channel": "local",
        },
        None,
        True,
        None,
    ),
    (
        "action-driver-request-recovery",
        "incident.action",
        {
            "action": "request_recovery",
            "actor_kind": "driver",
            "actor_ref": "drv-" + "0" * 31 + "1",
            "channel": "local",
        },
        None,
        True,
        None,
    ),
    (
        "action-driver-with-operator-ref",
        "incident.action",
        {
            "action": "acknowledge",
            "actor_kind": "driver",
            "actor_ref": "opr-" + "0" * 31 + "2",
            "channel": "local",
        },
        None,
        False,
        "$.payload.actor_ref",
    ),
    (
        "action-operator-with-driver-ref",
        "incident.action",
        {"actor_ref": "drv-" + "0" * 31 + "1"},
        None,
        False,
        "$.payload.actor_ref",
    ),
    (
        "action-operator-ack-local",
        "incident.action",
        {"action": "acknowledge", "channel": "local"},
        None,
        True,
        None,
    ),
    ("action-from-simulation", "incident.action", {}, "simulation", False, "$.source"),
    (
        "state-incident-to-recovery",
        "security.state_changed",
        {"dimension": "security", "from_state": "INCIDENT", "to_state": "RECOVERY"},
        None,
        True,
        None,
    ),
    (
        "state-incident-to-normal",
        "security.state_changed",
        {"dimension": "security", "from_state": "INCIDENT", "to_state": "NORMAL"},
        None,
        False,
        "$.payload.to_state",
    ),
    (
        "state-incident-to-alert",
        "security.state_changed",
        {"dimension": "security", "from_state": "INCIDENT", "to_state": "ALERT"},
        None,
        False,
        "$.payload.to_state",
    ),
    (
        "state-connectivity-bad-state",
        "security.state_changed",
        {"to_state": "NORMAL"},
        None,
        False,
        "$.payload.to_state",
    ),
    (
        "state-power-ok",
        "security.state_changed",
        {"dimension": "power", "from_state": "MAIN", "to_state": "BACKUP"},
        None,
        True,
        None,
    ),
    (
        "state-no-cause-inv03",
        "security.state_changed",
        {"cause_event_ids": []},
        None,
        False,
        "$.payload.cause_event_ids",
    ),
    ("evidence-2gib", "evidence.ready", {"size_bytes": 2147483648}, None, True, None),
    (
        "evidence-over-2gib",
        "evidence.ready",
        {"size_bytes": 2147483649},
        None,
        False,
        "$.payload.size_bytes",
    ),
    ("evidence-zero", "evidence.ready", {"size_bytes": 0}, None, False, "$.payload.size_bytes"),
    (
        "evidence-unencrypted",
        "evidence.ready",
        {"encrypted": False},
        None,
        False,
        "$.payload.encrypted",
    ),
    (
        "evidence-bad-key-ref",
        "evidence.ready",
        {"key_ref": "clip-1"},
        None,
        False,
        "$.payload.key_ref",
    ),
    (
        "person-confidence-over-1",
        "camera.person_detected",
        {"confidence": 1.0001},
        None,
        False,
        "$.payload.confidence",
    ),
    ("person-confidence-1", "camera.person_detected", {"confidence": 1}, None, True, None),
    (
        "person-bbox-3",
        "camera.person_detected",
        {"bbox": [0.1, 0.1, 0.5]},
        None,
        False,
        "$.payload.bbox",
    ),
    (
        "person-bbox-out-of-range",
        "camera.person_detected",
        {"bbox": [0.1, 0.1, 0.5, 1.5]},
        None,
        False,
        "$.payload.bbox[3]",
    ),
    (
        "person-free-model-id",
        "camera.person_detected",
        {"model_id": "yolo"},
        None,
        False,
        "$.payload.model_id",
    ),
    ("person-from-edge", "camera.person_detected", {}, "edge", False, "$.source"),
    ("tamper-from-camera", "tamper.detected", {"kind": "camera_occluded"}, "camera", True, None),
    (
        "maintenance-by-driver",
        "maintenance.window_opened",
        {"authorized_by": "drv-" + "0" * 31 + "1"},
        None,
        False,
        "$.payload.authorized_by",
    ),
    (
        "identity-failed-0-attempts",
        "identity.failed",
        {"attempt_count": 0},
        None,
        False,
        "$.payload.attempt_count",
    ),
    (
        "identity-nfc-only",
        "identity.authenticated",
        {"method": "nfc"},
        None,
        False,
        "$.payload.method",
    ),
    (
        "power-null-readings",
        "power.main_lost",
        {"main_voltage_mv": None, "backup_soc_pct": None},
        None,
        True,
        None,
    ),
    (
        "power-soc-101",
        "power.main_lost",
        {"backup_soc_pct": 101},
        None,
        False,
        "$.payload.backup_soc_pct",
    ),
    ("motion-speed-251", "motion.changed", {"speed_kph": 251}, None, False, "$.payload.speed_kph"),
    ("motion-speed-null", "motion.changed", {"speed_kph": None}, None, True, None),
    (
        "heartbeat-negative-backlog",
        "device.heartbeat",
        {"outbox_backlog": -1},
        None,
        False,
        "$.payload.outbox_backlog",
    ),
    ("config-sha-upper", "config.applied", {"sha256": "A" * 64}, None, False, "$.payload.sha256"),
]


@pytest.mark.parametrize(
    ("event_type", "changes", "source", "valid", "path"),
    [c[1:] for c in RULE_CASES],
    ids=[c[0] for c in RULE_CASES],
)
def test_contract_rules(  # noqa: PLR0917 - parámetros de pytest
    spec: SimpleNamespace,
    event_type: str,
    changes: dict[str, Any],
    source: str | None,
    valid: bool,
    path: str | None,
) -> None:
    overrides = {k: (spec.DELETE if v is D else v) for k, v in changes.items()}
    envelope: dict[str, Any] = {"source": source} if source else {}
    obj = spec.make_event(event_type, payload_overrides=overrides, **envelope)
    if valid:
        validate_event(obj)
    else:
        exc = _violation(obj)
        _assert_well_formed_violation(exc)
        assert path in _paths(exc), exc.issues


def test_identity_failed_never_carries_credential_fields(spec: SimpleNamespace) -> None:
    """INV-07: el payload es cerrado y solo tiene los campos del resultado del verificador.

    Desde el schema 1.1 (SPRINT-02-PLAN §5.4, ADR-0008) admite además el resumen opcional
    `aggregate`, que es también un objeto cerrado con solo conteo, instantes y ventana:
    ninguno de los dos niveles puede llevar un PIN, un UID ni un documento.
    """
    schema = _payload_schema(spec, "identity.failed")
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == {"method", "reason", "attempt_count", "aggregate"}
    assert set(schema.get("required", [])) == {"method", "reason", "attempt_count"}
    aggregate = schema["properties"]["aggregate"]
    if "$ref" in aggregate:
        name = aggregate["$ref"].rsplit("/", 1)[-1]
        aggregate = spec.event_schema["$defs"][name]
    assert aggregate["type"] == "object"
    assert aggregate["additionalProperties"] is False
    fields = {"count", "first_occurred_at", "last_occurred_at", "window_started_at", "window_s"}
    assert set(aggregate["properties"]) == fields
    assert set(aggregate["required"]) == fields
    credential_like = ("pin", "uid", "nfc", "driver", "document", "name", "credential")
    for key in (*schema["properties"], *aggregate["properties"]):
        assert not any(word in key.lower() for word in credential_like), key


# ---------------------------------------------------------------------------
# Modelo GuardianEvent
# ---------------------------------------------------------------------------


def test_model_fields_match_schema_properties(spec: SimpleNamespace) -> None:
    """El schema manda (SPRINT-01-PLAN §2): mismos campos y mismos requeridos."""
    fields = GuardianEvent.model_fields
    assert set(fields) == set(spec.event_schema["properties"])
    required = {name for name, info in fields.items() if info.is_required()}
    assert required == set(spec.event_schema["required"])


def test_model_is_immutable(spec: SimpleNamespace) -> None:
    event = validate_event(spec.make_event())
    with pytest.raises((AttributeError, TypeError, ValueError)):
        event.sequence = 99  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError, ValueError)):
        event.event_type = "door.opened"  # type: ignore[misc]
    assert event.sequence == 0


def test_mutating_input_after_validation_does_not_change_event(spec: SimpleNamespace) -> None:
    obj = spec.make_event("camera.person_detected")
    event = validate_event(obj)
    before = serialize_event(event)
    obj["sequence"] = 7
    obj["payload"]["confidence"] = 0.1
    obj["payload"]["bbox"][0] = 0.9
    assert serialize_event(event) == before


def test_payload_cannot_be_mutated_through_the_event(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD A-07: "modelo inmutable" no dice si el `payload` anidado lo es.

    Interpretación asumida: un evento validado no se puede alterar por ninguna vía
    (de lo contrario, lo que se escribe en el journal no es lo que se validó).
    Se acepta que la mutación lance excepción o que no tenga efecto.
    """
    event = validate_event(spec.make_event("camera.person_detected"))
    before = serialize_event(event)
    payload: Any = event.payload
    for attempt in (
        lambda: payload.__setitem__("confidence", 0.0),
        lambda: payload.__setitem__("pin", "x"),
        lambda: payload["bbox"].__setitem__(0, 0.99),
        lambda: payload["bbox"].append(0.5),
    ):
        with contextlib.suppress(TypeError, AttributeError, ValueError):
            attempt()
    assert serialize_event(event) == before


def test_events_compare_by_value(spec: SimpleNamespace) -> None:
    a = validate_event(spec.make_event())
    b = validate_event(spec.make_event())
    c = validate_event(spec.make_event(sequence=1))
    assert a == b
    assert a != c


def test_contract_violation_is_an_exception_with_issues(spec: SimpleNamespace) -> None:
    exc = _violation(spec.make_event(sequence=-1))
    assert isinstance(exc, Exception)
    _assert_well_formed_violation(exc)


def test_issue_is_immutable(spec: SimpleNamespace) -> None:
    exc = _violation(spec.make_event(sequence=-1))
    issue = exc.issues[0]
    with pytest.raises((AttributeError, TypeError, ValueError)):
        issue.path = "$.x"  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError, ValueError)):
        issue.message = "x"  # type: ignore[misc]


def test_occurred_at_is_not_used_to_reorder_or_rewrite(spec: SimpleNamespace) -> None:
    """ADR-0011: el orden lo da `sequence`; `occurred_at` es solo la mejor estimación."""
    early = validate_event(spec.make_event(sequence=2, occurred_at="2026-01-01T00:00:00Z"))
    late = validate_event(spec.make_event(sequence=1, occurred_at="2026-01-01T00:00:01.5Z"))
    assert early.occurred_at == "2026-01-01T00:00:00Z"
    assert late.occurred_at == "2026-01-01T00:00:01.5Z"
    assert early.sequence == 2
    assert late.sequence == 1


def test_clock_uncertainty_is_kept(spec: SimpleNamespace) -> None:
    event = validate_event(
        spec.make_event(clock_uncertainty_ms=int(timedelta(days=1).total_seconds() * 1000))
    )
    assert event.clock_uncertainty_ms == 86_400_000
