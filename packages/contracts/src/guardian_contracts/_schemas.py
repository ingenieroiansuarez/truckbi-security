"""Carga de los schemas JSON y construcción de los validadores.

Los schemas de ``packages/contracts/schemas/`` son la fuente de verdad. Este módulo
los carga una sola vez, comprueba que son schemas 2020-12 válidos y arma los
validadores con la aserción de ``format`` activa (PROTOCOLO_EVENTOS §1).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any, cast

from jsonschema import Draft202012Validator, FormatChecker, validators
from jsonschema.exceptions import ValidationError
from referencing import Registry
from referencing.jsonschema import DRAFT202012

__all__ = [
    "EVENT_SCHEMA_FILE",
    "SCENARIO_SCHEMA_FILE",
    "SCHEMA_DIR",
    "assert_format_enforced",
    "event_validator",
    "load_schema",
    "scenario_validator",
]

SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"
EVENT_SCHEMA_FILE = "guardian-event.v1.schema.json"
SCENARIO_SCHEMA_FILE = "scenario.v1.schema.json"


def load_schema(name: str) -> dict[str, Any]:
    """Lee un schema del directorio de contratos y verifica el metaschema."""
    schema = cast(dict[str, Any], json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8")))
    Draft202012Validator.check_schema(schema)
    return schema


def ecma_regex(pattern: str) -> re.Pattern[str]:
    r"""Compila ``pattern`` con la semántica de ECMA-262 para ``$`` final.

    En ECMA-262 (la que exige JSON Schema) ``$`` sin la bandera ``m`` solo coincide al
    final de la cadena; en Python también coincide antes de un ``\n`` final, y
    ``"sim-tenant\n"`` pasaría el patrón de ``id``. Se reemplaza el ``$`` final no
    escapado por ``\Z``.
    """
    body = pattern[:-1]
    backslashes = len(body) - len(body.rstrip("\\"))
    if pattern.endswith("$") and backslashes % 2 == 0:
        pattern = body + r"\Z"
    return _compile(pattern)


@cache
def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


def _ecma_pattern(
    validator: Draft202012Validator, pattern: str, instance: object, _schema: object
) -> Iterator[ValidationError]:
    if validator.is_type(instance, "string") and not ecma_regex(pattern).search(
        cast(str, instance)
    ):
        yield ValidationError(f"no coincide con el patrón {pattern!r}")


def _is_strict_integer(_checker: object, instance: object) -> bool:
    # JSON Schema 2020-12 cuenta ``1.0`` como ``integer``; aquí no (ADV-0002-55). Los
    # eventos llegan ya normalizados (``normalize_integral_floats``); en un escenario,
    # ``"seed": 1.0`` es un error del autor y se rechaza.
    return isinstance(instance, int) and not isinstance(instance, bool)


# ``validators.extend`` no tiene anotaciones de tipo en jsonschema 4.25.
_Validator = validators.extend(  # type: ignore[no-untyped-call]
    Draft202012Validator,
    {"pattern": _ecma_pattern},
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", _is_strict_integer),
)


def assert_format_enforced(checker: FormatChecker) -> None:
    """Falla si el verificador de ``format`` no rechaza fechas ni UUID imposibles.

    ``jsonschema`` ignora en silencio un ``format`` si falta la librería que lo
    implementa (``rfc3339-validator`` para ``date-time``). Sin esta autoprueba, el
    30 de febrero pasaría la validación sin que nadie se entere.
    """
    if checker.conforms("2026-02-30T00:00:00Z", "date-time") or checker.conforms(
        "no-es-un-uuid", "uuid"
    ):
        raise RuntimeError("la aserción de format no está activa (falta rfc3339-validator?)")


@cache
def _registry() -> Registry[Any]:
    resources = [
        (name, DRAFT202012.create_resource(load_schema(name)))
        for name in (EVENT_SCHEMA_FILE, SCENARIO_SCHEMA_FILE)
    ]
    return Registry().with_resources(resources)


def _build(name: str) -> Draft202012Validator:
    checker = FormatChecker()
    assert_format_enforced(checker)
    contents = cast(dict[str, Any], _registry()[name].contents)
    return cast(
        Draft202012Validator,
        _Validator(contents, registry=_registry(), format_checker=checker),
    )


@cache
def event_validator() -> Draft202012Validator:
    """Validador del schema de eventos v1."""
    return _build(EVENT_SCHEMA_FILE)


@cache
def scenario_validator() -> Draft202012Validator:
    """Validador del schema de escenarios v1."""
    return _build(SCENARIO_SCHEMA_FILE)
