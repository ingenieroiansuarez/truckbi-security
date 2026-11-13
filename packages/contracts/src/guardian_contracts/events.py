"""Eventos normalizados v1: validación, modelo del sobre y serialización canónica.

Orden de validación (el schema manda):

1. ``check_json_value``: valor JSON puro y acotado.
2. ``guardian-event.v1.schema.json`` con aserción de ``format``.
3. Tamaño de la forma canónica ≤ ``MAX_EVENT_BYTES``.
4. Modelo Pydantic ``GuardianEvent`` (inmutable) construido sobre el valor ya válido.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import cache
from typing import Annotated, Any, Self, cast
from uuid import UUID

from jsonschema.exceptions import ValidationError as _SchemaError
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    JsonValue,
    PlainSerializer,
    ValidationInfo,
    model_validator,
)
from pydantic import ValidationError as _ModelError

from guardian_contracts._json import (
    canonical_bytes,
    check_json_value,
    decode_strict,
    freeze_json,
    normalize_integral_floats,
    to_plain_json,
)
from guardian_contracts._schemas import (
    EVENT_SCHEMA_FILE,
    SCENARIO_SCHEMA_FILE,
    event_validator,
    load_schema,
)
from guardian_contracts.errors import ContractViolation, Issue, render_path

__all__ = [
    "DERIVED_EVENT_TYPES",
    "INPUT_EVENT_TYPES",
    "MAX_EVENT_BYTES",
    "GuardianEvent",
    "allowed_sources",
    "event_types",
    "parse_event",
    "schema_issues",
    "serialize_event",
    "validate_event",
]

MAX_EVENT_BYTES = 16384


# El payload queda congelado en profundidad (mapeos de solo lectura y tuplas): un evento
# validado no se puede alterar por ninguna vía (INV-03/INV-04 dependen de eso).
def _freeze_payload(value: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    return cast(Mapping[str, JsonValue], freeze_json(dict(value)))


FrozenPayload = Annotated[
    Mapping[str, JsonValue],
    AfterValidator(_freeze_payload),
    PlainSerializer(to_plain_json, return_type=dict[str, Any]),
]


# Marca privada con la que ``validate_event`` avisa al modelo que el valor ya pasó la
# frontera y el schema. Cualquier otra construcción (constructor, ``model_validate`` sin
# esta marca, ``model_copy``) vuelve a pasar por el schema (ADV-0002-05).
_TRUSTED = object()


_OPTIONAL_LINKS = frozenset({"correlation_id", "causation_id"})


def _plain_envelope(data: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in data.items():
        if value is None and key in _OPTIONAL_LINKS:
            continue
        out[key] = str(value) if isinstance(value, UUID) else to_plain_json(value)
    return out


class GuardianEvent(BaseModel):
    """Sobre de un evento v1, siempre validado contra el schema.

    Se obtiene con ``validate_event`` o ``parse_event``. El constructor y ``model_copy``
    también validan contra el schema, y ``model_construct`` (que en Pydantic salta la
    validación) está deshabilitado. Como defensa en profundidad frente a lo que sí puede
    saltarse Python (``object.__setattr__``), ``serialize_event`` revalida: nunca emite
    un sobre que el schema rechace (ADV-0002-05).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _through_the_schema(cls, data: Any, info: ValidationInfo) -> Any:
        if info.context is _TRUSTED:
            return data
        if not isinstance(data, Mapping):
            raise ContractViolation.single("$", "el evento debe ser un objeto JSON")
        return _check_wire(_plain_envelope(data))

    @classmethod
    def model_construct(cls, _fields_set: set[str] | None = None, **values: Any) -> Self:
        """Deshabilitado: construiría un evento sin pasar por el schema."""
        del _fields_set, values
        raise TypeError("GuardianEvent.model_construct no valida: usa validate_event")

    def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
        """Copia validada: ``update`` pasa por el schema como cualquier entrada."""
        del deep  # el evento es inmutable en profundidad: no hay nada que copiar
        data = _to_json_dict(self)
        update = update or {}
        # Un ``None`` explícito en un vínculo opcional lo quita (revisión de Codex en el PR #2).
        for key in _OPTIONAL_LINKS:
            if key in update and update[key] is None:
                data.pop(key, None)
        data.update(_plain_envelope(update))
        return cast(Self, validate_event(data))

    schema_version: str
    event_id: UUID
    tenant_id: str
    device_id: str
    vehicle_id: str
    boot_id: UUID
    sequence: int
    occurred_at: str
    clock_uncertainty_ms: int
    event_type: str
    source: str
    payload: FrozenPayload
    correlation_id: UUID | None = None
    causation_id: UUID | None = None


def schema_issues(errors: Iterable[_SchemaError]) -> list[Issue]:
    """Convierte errores de ``jsonschema`` en ``Issue`` sin copiar el valor rechazado."""
    return [
        Issue(render_path(e.absolute_path), f"no cumple la regla `{e.validator}` del schema")
        for e in errors
    ]


def _validate_schema(value: object) -> None:
    issues = schema_issues(event_validator().iter_errors(value))
    if issues:
        raise ContractViolation(issues)


def _check_wire(obj: object) -> Any:
    """Frontera JSON, normalización, schema y tamaño. Devuelve el valor normalizado."""
    check_json_value(obj)
    obj = normalize_integral_floats(obj)
    _validate_schema(obj)
    if len(canonical_bytes(obj)) > MAX_EVENT_BYTES:
        raise ContractViolation.single("$", f"el evento supera {MAX_EVENT_BYTES} bytes")
    return obj


def validate_event(obj: object) -> GuardianEvent:
    """Valida un objeto ya decodificado y devuelve el evento inmutable."""
    obj = _check_wire(obj)
    try:
        return GuardianEvent.model_validate(obj, context=_TRUSTED)
    except _ModelError as exc:
        # Defensa en profundidad: si el modelo y el schema divergieran, el error sigue
        # siendo de contrato y no se filtra el valor (``include_input=False``).
        raise ContractViolation(
            Issue(render_path(err["loc"]), f"no cumple el modelo: {err['type']}")
            for err in exc.errors(include_input=False, include_url=False)
        ) from None


def parse_event(raw: bytes | str) -> GuardianEvent:
    """Decodifica JSON con las reglas de la frontera y valida el evento."""
    return validate_event(decode_strict(raw, MAX_EVENT_BYTES))


def _to_json_dict(event: GuardianEvent) -> dict[str, Any]:
    data = event.model_dump(mode="json")
    for optional in ("correlation_id", "causation_id"):
        if data[optional] is None:
            del data[optional]
    return data


def serialize_event(event: GuardianEvent) -> bytes:
    """JSON canónico del evento. ``parse_event(serialize_event(e)) == e``.

    Revalida contra el schema antes de emitir: un evento alterado por fuera de la API
    lanza ``ContractViolation`` en vez de salir del proceso.
    """
    return canonical_bytes(_check_wire(_to_json_dict(event)))


@cache
def event_types() -> tuple[frozenset[str], frozenset[str]]:
    """``(entrada, derivados)`` leídos de los schemas; la unión es el enum del schema."""
    every = frozenset(load_schema(EVENT_SCHEMA_FILE)["properties"]["event_type"]["enum"])
    scenario = load_schema(SCENARIO_SCHEMA_FILE)
    inputs = frozenset(
        scenario["properties"]["events"]["items"]["properties"]["event_type"]["enum"]
    )
    if not inputs <= every:
        raise RuntimeError("el schema de escenarios admite tipos que el de eventos no conoce")
    return inputs, every - inputs


@cache
def _sources_by_type() -> dict[str, frozenset[str]]:
    schema = load_schema(EVENT_SCHEMA_FILE)
    rules: dict[str, frozenset[str]] = {}
    for rule in schema["allOf"]:
        event_type = cast(str, rule["if"]["properties"]["event_type"]["const"])
        rules[event_type] = frozenset(rule["then"]["properties"]["source"]["enum"])
    missing = set(schema["properties"]["event_type"]["enum"]) - rules.keys()
    if missing:
        raise RuntimeError(f"tipos de evento sin regla de fuente en el schema: {sorted(missing)}")
    return rules


def allowed_sources(event_type: str) -> frozenset[str]:
    """Fuentes que el schema admite para ``event_type``. Tipo desconocido: ``KeyError``."""
    return _sources_by_type()[event_type]


INPUT_EVENT_TYPES, DERIVED_EVENT_TYPES = event_types()
