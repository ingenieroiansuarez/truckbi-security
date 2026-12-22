"""Contratos de TruckBI Guardian.

Los schemas JSON de ``packages/contracts/schemas/`` son la fuente de verdad
(PROTOCOLO_EVENTOS). Este paquete los aplica en Python; nunca los reemplaza.
"""

from guardian_contracts._json import to_plain_json
from guardian_contracts.errors import ContractViolation, Issue
from guardian_contracts.events import (
    DERIVED_EVENT_TYPES,
    INPUT_EVENT_TYPES,
    MAX_EVENT_BYTES,
    GuardianEvent,
    allowed_sources,
    parse_event,
    serialize_event,
    validate_event,
)
from guardian_contracts.scenarios import (
    EXPECT_CONSTANTS,
    CloudFault,
    Scenario,
    ScenarioEvent,
    load_scenario,
    validate_scenario,
)

__all__ = [
    "DERIVED_EVENT_TYPES",
    "EXPECT_CONSTANTS",
    "INPUT_EVENT_TYPES",
    "MAX_EVENT_BYTES",
    "CloudFault",
    "ContractViolation",
    "GuardianEvent",
    "Issue",
    "Scenario",
    "ScenarioEvent",
    "allowed_sources",
    "load_scenario",
    "parse_event",
    "serialize_event",
    "to_plain_json",
    "validate_event",
    "validate_scenario",
]
