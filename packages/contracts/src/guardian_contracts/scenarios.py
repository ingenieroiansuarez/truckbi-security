"""Escenarios v1: validación contra el schema y reglas que el schema no expresa."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

from guardian_contracts._json import (
    MAX_SAFE_INT,
    MAX_SCENARIO_INT,
    check_json_value,
    decode_strict,
)
from guardian_contracts._schemas import SCENARIO_SCHEMA_FILE, load_schema, scenario_validator
from guardian_contracts.errors import ContractViolation, Issue
from guardian_contracts.events import schema_issues

__all__ = [
    "EXPECT_CONSTANTS",
    "MAX_SCENARIO_BYTES",
    "CloudFault",
    "Scenario",
    "ScenarioEvent",
    "load_scenario",
    "validate_scenario",
]

# Un escenario describe eventos a mano; 4 MiB sobra y acota lo que lee el runner.
MAX_SCENARIO_BYTES = 4 * 1024 * 1024
_MICROS = Decimal(1_000_000)
# Expectativas que el propio schema fija con ``const``: se cumplen por construcción y el
# runner las informa leyendo el contrato, sin repetir sus nombres en el código.
EXPECT_CONSTANTS: Mapping[str, Any] = MappingProxyType(
    {
        name: spec["const"]
        for name, spec in load_schema(SCENARIO_SCHEMA_FILE)["properties"]["expect"][
            "properties"
        ].items()
        if "const" in spec
    }
)


@dataclass(frozen=True, slots=True)
class ScenarioEvent:
    """Un evento de entrada del escenario, en el orden del archivo (``index``)."""

    index: int
    at_seconds: float
    event_type: str
    payload: Mapping[str, Any]
    source: str | None
    fault: str | None


@dataclass(frozen=True, slots=True)
class CloudFault:
    """Una falla entre el edge y la nube, activa en ``[from_seconds, to_seconds)``."""

    kind: str
    from_seconds: float
    to_seconds: float
    retry_after_s: int | None


@dataclass(frozen=True, slots=True)
class Scenario:
    """Escenario validado. ``raw`` es el objeto tal como pasó la validación."""

    id: str
    name: str
    seed: int
    invariants: tuple[str, ...]
    events: tuple[ScenarioEvent, ...]
    initial: Mapping[str, Any]
    context: Mapping[str, Any]
    expect: Mapping[str, Any]
    raw: Mapping[str, Any]
    # Las fallas de nube, por hora de inicio. ``None`` si el escenario no declara ``cloud``.
    cloud_faults: tuple[CloudFault, ...] | None = None


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value


def _check_micros(path: str, seconds: float) -> None:
    """El reloj tiene resolución de 1 µs: con menos, dos horas distintas caerían en el mismo
    instante y el orden sería el del archivo, no el del tiempo (ADV-0002-57)."""
    micros = Decimal(repr(seconds)) * _MICROS
    if micros != micros.to_integral_value():
        raise ContractViolation.single(path, "resolución menor que 1 µs (el reloj es de 1 µs)")


def _cloud_faults(cloud: Mapping[str, Any]) -> tuple[CloudFault, ...]:
    """Las fallas de ``cloud``, ordenadas, con lo que el schema no puede comprobar."""
    windows = []
    for i, f in enumerate(cloud["faults"]):
        path = f"$.cloud.faults[{i}]"
        _check_micros(f"{path}.from_seconds", f["from_seconds"])
        _check_micros(f"{path}.to_seconds", f["to_seconds"])
        if f["from_seconds"] >= f["to_seconds"]:
            raise ContractViolation.single(path, "from_seconds debe ser menor que to_seconds")
        fault = CloudFault(
            f["kind"], float(f["from_seconds"]), float(f["to_seconds"]), f.get("retry_after_s")
        )
        windows.append((fault, path))
    windows.sort(key=lambda w: w[0].from_seconds)
    free_from = 0.0
    for fault, path in windows:
        if fault.from_seconds < free_from:
            raise ContractViolation.single(path, "la ventana se solapa con otra falla de nube")
        free_from = fault.to_seconds
    return tuple(fault for fault, _ in windows)


def validate_scenario(obj: object) -> Scenario:
    """Valida un escenario ya decodificado y devuelve su forma inmutable."""
    check_json_value(obj, MAX_SCENARIO_INT)
    issues = schema_issues(scenario_validator().iter_errors(obj))
    if issues:
        raise ContractViolation(issues)
    data = cast(dict[str, Any], obj)
    incidents = data["expect"]["incidents"]
    if incidents["count"] < len(incidents.get("kinds", [])):
        raise ContractViolation.single(
            "$.expect.incidents", "count es menor que la cantidad de kinds declarados"
        )
    for i, e in enumerate(data["events"]):
        # El payload se convertirá en un evento: mismo tope de enteros que los eventos,
        # para que ``validate`` ok implique que ``run`` no lo rechaza (ADV-0002-07).
        try:
            check_json_value(e["payload"], MAX_SAFE_INT)
        except ContractViolation as exc:
            prefix = f"$.events[{i}].payload"
            raise ContractViolation(
                Issue(prefix + issue.path[1:], issue.message) for issue in exc.issues
            ) from None
        _check_micros(f"$.events[{i}].at_seconds", e["at_seconds"])
    events = tuple(
        ScenarioEvent(
            index=i,
            at_seconds=float(e["at_seconds"]),
            event_type=e["event_type"],
            payload=_freeze(e["payload"]),
            source=e.get("source"),
            fault=e.get("fault"),
        )
        for i, e in enumerate(data["events"])
    )
    return Scenario(
        id=data["id"],
        name=data["name"],
        seed=data["seed"],
        invariants=tuple(data["invariants"]),
        events=events,
        initial=_freeze(data["initial"]),
        context=_freeze(data["context"]),
        expect=_freeze(data["expect"]),
        raw=_freeze(data),
        cloud_faults=_cloud_faults(data["cloud"]) if "cloud" in data else None,
    )


def load_scenario(path: Path) -> Scenario:
    """Lee y valida un escenario desde disco.

    Los errores de lectura y de contrato se informan como ``ContractViolation``.
    """
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_SCENARIO_BYTES + 1)
    except OSError as exc:
        raise ContractViolation.single(
            "$", f"no se pudo leer el escenario ({exc.strerror})"
        ) from None
    return validate_scenario(decode_strict(raw, MAX_SCENARIO_BYTES, MAX_SCENARIO_INT))
