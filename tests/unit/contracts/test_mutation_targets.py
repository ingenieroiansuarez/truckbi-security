"""L1: casos que el mutation testing (G08) mostró sin verificar en ``guardian_contracts``.

Varias funciones corren una sola vez y quedan en caché (validadores, claves seguras); aquí
se llaman directamente para que un cambio en ellas no pase inadvertido.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import FormatChecker

from _support.events import make_event
from guardian_contracts import ContractViolation, GuardianEvent, load_scenario
from guardian_contracts._json import decode_strict
from guardian_contracts._schemas import (
    EVENT_SCHEMA_FILE,
    SCENARIO_SCHEMA_FILE,
    _build,
    assert_format_enforced,
    load_schema,
)
from guardian_contracts.errors import _property_names

FORMAT_OFF = "la aserción de format no está activa (falta rfc3339-validator?)"
SYNTAX_ONLY_DATE_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _issues(exc: pytest.ExceptionInfo[ContractViolation]) -> list[tuple[str, str]]:
    return [(i.path, i.message) for i in exc.value.issues]


def test_nan_is_rejected_at_the_root_with_exact_message() -> None:
    with pytest.raises(ContractViolation) as exc:
        decode_strict('{"a": NaN}', 1024)
    assert _issues(exc) == [("$", "NaN o Infinity no son JSON válido")]


def test_unreadable_scenario_is_reported_at_the_root(tmp_path: Path) -> None:
    with pytest.raises(ContractViolation) as exc:
        load_scenario(tmp_path / "no-existe.json")
    assert _issues(exc) == [("$", "no se pudo leer el escenario (No such file or directory)")]


def test_format_check_without_calendar_validation_is_detected() -> None:
    # Un checker que solo mira la sintaxis acepta el 30 de febrero: la autoprueba lo nota.
    checker = FormatChecker(formats=())
    checker.checks("date-time")(lambda v: bool(SYNTAX_ONLY_DATE_TIME.match(v)))
    checker.checks("uuid")(lambda _v: False)
    with pytest.raises(RuntimeError, match=f"^{re.escape(FORMAT_OFF)}$"):
        assert_format_enforced(checker)


def test_format_check_without_uuid_validation_is_detected() -> None:
    checker = FormatChecker(formats=())
    checker.checks("date-time")(lambda _v: False)
    checker.checks("uuid")(lambda v: v == "no-es-un-uuid")
    with pytest.raises(RuntimeError, match=f"^{re.escape(FORMAT_OFF)}$"):
        assert_format_enforced(checker)


def test_build_returns_a_format_checking_validator_for_each_schema() -> None:
    event = _build(EVENT_SCHEMA_FILE)
    good: dict[str, Any] = make_event(0).model_dump(mode="json")
    assert event.is_valid(good)
    assert not event.is_valid({**good, "occurred_at": "2026-02-30T00:00:00Z"})
    assert not event.is_valid({**good, "event_id": "no-es-un-uuid"})
    scenario = _build(SCENARIO_SCHEMA_FILE)
    assert not scenario.is_valid(good)
    assert scenario.schema == load_schema(SCENARIO_SCHEMA_FILE)
    assert event.schema == load_schema(EVENT_SCHEMA_FILE)


def test_property_names_walks_nested_dicts_and_lists() -> None:
    names: set[str] = set()
    schema = {
        "properties": {"a": {}},
        "allOf": [{"properties": {"b": {}}}, {"then": {"properties": {"c": {}}}}],
        "x": {"properties": "no-es-dict"},
    }
    _property_names(schema, names)
    assert names == {"a", "b", "c"}


def test_model_construct_message_points_to_validate_event() -> None:
    message = "GuardianEvent.model_construct no valida: usa validate_event"
    with pytest.raises(TypeError, match=f"^{re.escape(message)}$"):
        GuardianEvent.model_construct()


def test_model_copy_none_link_absent_keeps_going_and_none_field_is_validated() -> None:
    event = make_event(0)
    assert event.correlation_id is None
    # Quitar un vínculo que no está no falla, y las claves que siguen se aplican.
    copy = event.model_copy(
        update={"correlation_id": None, "source": "simulation", "tenant_id": "otro-tenant"}
    )
    assert copy.correlation_id is None
    assert copy.tenant_id == "otro-tenant"
    # ``None`` en un campo que no es vínculo opcional no se descarta: el schema lo rechaza.
    with pytest.raises(ContractViolation):
        event.model_copy(update={"source": None})
