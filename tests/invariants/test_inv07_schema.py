"""INV-07 (schema, desde el Sprint 0): el contrato rechaza PIN, UID crudo de NFC o documento en
cualquier payload de entrada y en los seudónimos. El schema solo **mitiga**; el test de
propiedades sobre todo el flujo de identidad llega en el Sprint 6 (METODOLOGIA §9).
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from _support.payloads import PAYLOADS
from guardian_contracts import ContractViolation, validate_event

ENVELOPE: dict[str, Any] = {
    "schema_version": "1.0",
    "event_id": "00000000-0000-4000-8000-0000000000aa",
    "tenant_id": "sim-tenant",
    "device_id": "sim-device-01",
    "vehicle_id": "sim-vehicle-01",
    "boot_id": "00000000-0000-4000-8000-0000000000bb",
    "sequence": 0,
    "occurred_at": "2026-01-01T00:00:00Z",
    "clock_uncertainty_ms": 0,
}
EDGE_ONLY = {
    "identity.authenticated",
    "identity.failed",
    "incident.action",
    "maintenance.window_opened",
    "maintenance.window_closed",
    "config.applied",
    "clock.tick",
}
# Tipos que exigen una versión del schema mayor que la del sobre base.
MIN_VERSION = {"clock.tick": "1.2"}
SENSITIVE_KEYS = [
    "pin",
    "PIN",
    "nfc_uid",
    "uid",
    "card_uid",
    "cedula",
    "document",
    "name",
    "nombre",
]

# Valores obviamente sintéticos con forma de PIN, UID de NFC (4, 7 o 10 bytes) y cédula.
pins = st.from_regex(r"\A[0-9]{4,8}\Z")
uids = st.sampled_from([8, 14, 20]).flatmap(lambda n: st.from_regex(rf"\A[0-9a-fA-F]{{{n}}}\Z"))
cedulas = st.from_regex(r"\A(CC)?[0-9]{6,10}\Z")
sensitive = st.one_of(pins, uids, cedulas)


def event(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    source = "edge" if event_type in EDGE_ONLY else "simulation"
    if event_type == "camera.person_detected":
        source = "camera"
    version = MIN_VERSION.get(event_type, ENVELOPE["schema_version"])
    return {
        **ENVELOPE,
        "schema_version": version,
        "event_type": event_type,
        "source": source,
        "payload": payload,
    }


@pytest.mark.parametrize("event_type", sorted(PAYLOADS))
def test_baseline_payloads_are_valid(event_type: str) -> None:
    validate_event(event(event_type, copy.deepcopy(PAYLOADS[event_type])))


@settings(max_examples=300)
@given(st.sampled_from(sorted(PAYLOADS)), st.sampled_from(SENSITIVE_KEYS), sensitive)
def test_extra_sensitive_field_in_any_payload_is_rejected(
    event_type: str, key: str, value: str
) -> None:
    payload = {**copy.deepcopy(PAYLOADS[event_type]), key: value}
    with pytest.raises(ContractViolation) as info:
        validate_event(event(event_type, payload))
    assert value not in str(info.value)


@settings(max_examples=300)
@given(sensitive, st.sampled_from(["", "drv-", "DRV-", "drv_"]))
def test_driver_ref_cannot_carry_pin_uid_or_document(value: str, prefix: str) -> None:
    payload = {**PAYLOADS["identity.authenticated"], "driver_ref": prefix + value}
    with pytest.raises(ContractViolation) as info:
        validate_event(event("identity.authenticated", payload))
    assert value not in str(info.value)


@settings(max_examples=200)
@given(sensitive)
def test_actor_and_operator_refs_cannot_carry_raw_values(value: str) -> None:
    action = {**PAYLOADS["incident.action"], "actor_ref": value}
    with pytest.raises(ContractViolation):
        validate_event(event("incident.action", action))
    window = {**PAYLOADS["maintenance.window_opened"], "authorized_by": value}
    with pytest.raises(ContractViolation):
        validate_event(event("maintenance.window_opened", window))


def test_extra_envelope_field_is_rejected() -> None:
    bad = {**event("connectivity.gnss_lost", {"link": "gnss"}), "pin": "0" * 4}
    with pytest.raises(ContractViolation):
        validate_event(bad)
