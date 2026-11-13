"""L1: validación de eventos, modelo y serialización (autor)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from jsonschema import FormatChecker

from guardian_contracts import (
    DERIVED_EVENT_TYPES,
    INPUT_EVENT_TYPES,
    ContractViolation,
    GuardianEvent,
    _schemas,
    allowed_sources,
    events,
    parse_event,
    serialize_event,
    validate_event,
)

EXAMPLES = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "examples"
Factory = Callable[..., dict[str, Any]]


def test_valid_example_becomes_model(valid_event: Factory) -> None:
    event = validate_event(valid_event())
    assert isinstance(event, GuardianEvent)
    assert event.event_id == UUID("a2451842-35d2-4c56-8a9d-bf62c6f6a121")
    assert event.correlation_id is None
    assert event.payload == {"link": "gnss", "signal_dbm": None}


def test_model_is_frozen(valid_event: Factory) -> None:
    event = validate_event(valid_event())
    with pytest.raises(ValueError, match="frozen"):
        event.sequence = 1  # type: ignore[misc]


def test_self_check_fails_when_only_date_time_is_missing() -> None:
    # ADV-0002-04 (m26) también en L1: el caso real es que falte solo rfc3339-validator.
    checker = FormatChecker()
    del checker.checkers["date-time"]
    with pytest.raises(RuntimeError, match="format"):
        _schemas.assert_format_enforced(checker)


def test_constructor_goes_through_the_schema(valid_event: Factory) -> None:
    # ADV-0002-05: no existe un GuardianEvent que el schema rechace.
    good = validate_event(valid_event())
    fields = {k: getattr(good, k) for k in GuardianEvent.model_fields}
    assert GuardianEvent(**fields) == good  # UUID, None opcionales y payload congelado
    with pytest.raises(ContractViolation) as info:
        GuardianEvent(**{**fields, "sequence": -1, "tenant_id": "Nombre Apellido"})
    assert {i.path for i in info.value.issues} == {"$.sequence", "$.tenant_id"}
    with pytest.raises(ContractViolation, match="objeto JSON"):
        GuardianEvent.model_validate(["no", "es", "objeto"])
    with pytest.raises(ContractViolation):
        GuardianEvent.model_validate({**valid_event(), "sequence": -1})


def test_model_construct_is_disabled_and_serialize_revalidates(valid_event: Factory) -> None:
    good = validate_event(valid_event())
    with pytest.raises(TypeError, match="validate_event"):
        GuardianEvent.model_construct(**dict(good))
    forged = validate_event(valid_event())
    object.__setattr__(forged, "sequence", -1)  # salta el ``frozen`` de Pydantic
    with pytest.raises(ContractViolation) as info:
        serialize_event(forged)
    assert info.value.issues[0].path == "$.sequence"
    assert parse_event(serialize_event(good)) == good


def test_model_copy_is_validated(valid_event: Factory) -> None:
    good = validate_event(valid_event())
    copied = good.model_copy(update={"sequence": 9, "correlation_id": UUID(int=5, version=4)})
    assert (copied.sequence, copied.correlation_id) == (9, UUID(int=5, version=4))
    assert good.model_copy() == good
    assert good.model_copy(deep=True) == good
    with pytest.raises(ContractViolation):
        good.model_copy(update={"sequence": -1})
    with pytest.raises(ContractViolation):
        good.model_copy(update={"payload": {"link": "gnss", "pin": "0" * 4}})


@pytest.mark.parametrize("key", ["correlation_id", "causation_id"])
def test_model_copy_with_explicit_none_clears_the_link(valid_event: Factory, key: str) -> None:
    # Revisión de Codex en el PR #2: un ``None`` explícito tiene que quitar el vínculo,
    # no dejar el valor anterior en silencio.
    linked = validate_event(valid_event()).model_copy(update={key: UUID(int=7, version=4)})
    assert getattr(linked, key) == UUID(int=7, version=4)
    cleared = linked.model_copy(update={key: None})
    assert getattr(cleared, key) is None
    assert key not in json.loads(serialize_event(cleared))
    assert linked.model_copy(update={"sequence": 3}).model_dump()[key] == UUID(int=7, version=4)


@pytest.mark.parametrize("path", sorted((EXAMPLES / "valid").glob("*.json")), ids=lambda p: p.name)
def test_every_valid_example_round_trips(path: Path) -> None:
    event = parse_event(path.read_bytes())
    again = parse_event(serialize_event(event))
    assert again == event
    assert serialize_event(again) == serialize_event(event)


@pytest.mark.parametrize(
    "path", sorted((EXAMPLES / "invalid").glob("*.json")), ids=lambda p: p.name
)
def test_every_invalid_example_is_rejected(path: Path) -> None:
    with pytest.raises(ContractViolation):
        parse_event(path.read_bytes())


def test_schema_error_messages_do_not_leak_values(valid_event: Factory) -> None:
    leaked = "drv-NOTAPSEUDONYM-4321"
    bad = valid_event(event_type="identity.authenticated", source="edge")
    bad["payload"] = {"driver_ref": leaked, "method": "nfc_pin", "session_id": str(UUID(int=5))}
    with pytest.raises(ContractViolation) as info:
        validate_event(bad)
    assert leaked not in str(info.value)
    assert any(i.path == "$.payload.driver_ref" for i in info.value.issues)


def test_impossible_date_rejected_by_format(valid_event: Factory) -> None:
    with pytest.raises(ContractViolation) as info:
        validate_event(valid_event(occurred_at="2026-02-30T00:00:00Z"))
    assert [i.message for i in info.value.issues] == ["no cumple la regla `format` del schema"]


def test_canonical_size_limit(valid_event: Factory, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = valid_event()
    size = len(events.canonical_bytes(raw))
    monkeypatch.setattr(events, "MAX_EVENT_BYTES", size)
    validate_event(raw)
    monkeypatch.setattr(events, "MAX_EVENT_BYTES", size - 1)
    with pytest.raises(ContractViolation, match="supera"):
        validate_event(raw)


def test_model_divergence_is_still_contract_violation(
    valid_event: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(events, "_validate_schema", lambda _value: None)
    with pytest.raises(ContractViolation) as info:
        validate_event(valid_event(sequence="no-es-entero-1234"))
    assert "1234" not in str(info.value)
    assert info.value.issues[0].path == "$.sequence"


def test_parse_event_rejects_oversize_before_decoding(valid_event: Factory) -> None:
    raw = json.dumps(valid_event()).encode() + b" " * 16384
    with pytest.raises(ContractViolation, match="supera 16384"):
        parse_event(raw)


def test_serialize_omits_null_optionals_but_keeps_payload_nulls(valid_event: Factory) -> None:
    data = json.loads(serialize_event(validate_event(valid_event())))
    assert "correlation_id" not in data
    assert "causation_id" not in data
    assert data["payload"] == {"link": "gnss", "signal_dbm": None}
    with_corr = validate_event(valid_event(correlation_id=str(UUID(int=7, version=4))))
    assert json.loads(serialize_event(with_corr))["correlation_id"] == str(UUID(int=7, version=4))


def test_event_type_sets_match_schemas() -> None:
    enum = set(_schemas.load_schema(_schemas.EVENT_SCHEMA_FILE)["properties"]["event_type"]["enum"])
    assert enum == INPUT_EVENT_TYPES | DERIVED_EVENT_TYPES
    assert not INPUT_EVENT_TYPES & DERIVED_EVENT_TYPES
    assert {
        "device.sensor_fault",
        "security.state_changed",
        "incident.created",
        "incident.updated",
        "evidence.ready",
        "device.heartbeat",
    } == DERIVED_EVENT_TYPES


def test_allowed_sources() -> None:
    assert allowed_sources("door.opened") == {"sensor_board", "simulation"}
    assert allowed_sources("incident.created") == {"edge"}
    with pytest.raises(KeyError):
        allowed_sources("door.exploded")


def test_event_types_detects_scenario_schema_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    real = _schemas.load_schema

    def fake(name: str) -> dict[str, Any]:
        schema = real(name)
        if name == _schemas.SCENARIO_SCHEMA_FILE:
            schema["properties"]["events"]["items"]["properties"]["event_type"]["enum"].append(
                "x.y"
            )
        return schema

    monkeypatch.setattr(events, "load_schema", fake)
    with pytest.raises(RuntimeError, match="no conoce"):
        events.event_types.__wrapped__()


def test_sources_detects_type_without_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    real = _schemas.load_schema

    def fake(name: str) -> dict[str, Any]:
        schema = real(name)
        schema["allOf"] = schema["allOf"][1:]
        return schema

    monkeypatch.setattr(events, "load_schema", fake)
    with pytest.raises(RuntimeError, match="sin regla de fuente"):
        events._sources_by_type.__wrapped__()


def test_format_self_check() -> None:
    _schemas.assert_format_enforced(FormatChecker())
    with pytest.raises(RuntimeError, match="format"):
        _schemas.assert_format_enforced(FormatChecker(formats=()))
    only_date = FormatChecker(formats=("date-time",))
    with pytest.raises(RuntimeError, match="format"):
        _schemas.assert_format_enforced(only_date)


def test_model_fields_match_schema_envelope() -> None:
    schema = _schemas.load_schema(_schemas.EVENT_SCHEMA_FILE)
    fields = GuardianEvent.model_fields
    assert set(fields) == set(schema["properties"])
    required = {name for name, info in fields.items() if info.is_required()}
    assert required == set(schema["required"])


def test_ecma_regex_end_anchor() -> None:
    assert _schemas.ecma_regex("^a$").search("a")
    assert not _schemas.ecma_regex("^a$").search("a\n")
    assert _schemas.ecma_regex(r"^a\$").search("a$")
    assert _schemas.ecma_regex(r"^a\\$").search("a\\")
    assert not _schemas.ecma_regex(r"^a\\$").search("a\\\n")
    assert _schemas.ecma_regex("^a").search("ab")


@pytest.mark.parametrize("field", ["tenant_id", "schema_version", "occurred_at"])
def test_trailing_newline_rejected(valid_event: Factory, field: str) -> None:
    obj = valid_event()
    obj[field] = obj[field] + "\n"
    with pytest.raises(ContractViolation):
        validate_event(obj)


def test_non_string_instance_is_left_to_type_rule(valid_event: Factory) -> None:
    with pytest.raises(ContractViolation) as info:
        validate_event(valid_event(tenant_id=5))
    assert [i.message for i in info.value.issues] == ["no cumple la regla `type` del schema"]


def test_payload_is_deeply_immutable() -> None:
    event = parse_event((EXAMPLES / "valid" / "incident-created.json").read_bytes())
    before = serialize_event(event)
    with pytest.raises(TypeError):
        event.payload["kind"] = "tamper"  # type: ignore[index]
    with pytest.raises(AttributeError):
        event.payload["source_event_ids"].append("x")  # type: ignore[union-attr]
    assert serialize_event(event) == before


def test_input_mutation_does_not_reach_event(valid_event: Factory) -> None:
    raw = valid_event()
    event = validate_event(raw)
    raw["payload"]["link"] = "cellular"
    assert event.payload["link"] == "gnss"
