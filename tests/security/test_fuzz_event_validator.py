"""L6: fuzzing del validador de eventos (ROADMAP Sprint 1, QUALITY_GATES §4).

Propiedad: para cualquier entrada, ``validate_event`` / ``parse_event`` devuelven un evento
o lanzan ``ContractViolation``; nunca otra excepción, y nunca copian el valor rechazado en
el mensaje. Duración: perfil ``ci`` por defecto; ``HYPOTHESIS_PROFILE=fuzz`` para la corrida
larga de cierre de sprint (≥ 10 min, QUALITY_GATES §2).
"""

from __future__ import annotations

import copy
import json
import string
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from guardian_contracts import ContractViolation, parse_event, serialize_event, validate_event

ROOT = Path(__file__).resolve().parents[2]
VALID = [
    json.loads(p.read_text("utf-8"))
    for p in sorted((ROOT / "packages/contracts/examples/valid").glob("*.json"))
]
MARK = "ZZ-canary-7731"

scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(2**70), max_value=2**70),
    st.floats(allow_nan=True, allow_infinity=True),
    st.text(max_size=40),
)
json_values = st.recursive(
    scalars,
    lambda inner: st.one_of(
        st.lists(inner, max_size=6), st.dictionaries(st.text(max_size=12), inner, max_size=6)
    ),
    max_leaves=40,
)
keys = st.sampled_from(sorted({k for e in VALID for k in e} | {"payload"}))
hostile_text = st.one_of(
    st.text(alphabet=string.printable, max_size=60),
    st.sampled_from(
        [
            "\u202e",  # override de dirección
            "\u200b",  # espacio de ancho cero
            "\ud800",  # sustituto suelto
            "\x00",
            "../../etc/passwd",
            "' OR 1=1 --",
            "A" * 20000,
            "2026-02-30T00:00:00Z",
            "2026-01-01T00:00:00+00:00",
            "00000000-0000-0000-0000-000000000000",
        ]
    ),
)


def _accepts_or_contract_violation(obj: object) -> None:
    try:
        validate_event(obj)
    except ContractViolation as exc:
        assert exc.issues


@given(json_values)
def test_arbitrary_json_values(obj: object) -> None:
    _accepts_or_contract_violation(obj)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(st.sampled_from(VALID), keys, st.one_of(json_values, hostile_text))
def test_valid_event_with_one_field_mutated(base: dict[str, Any], key: str, value: object) -> None:
    obj = copy.deepcopy(base)
    obj[key] = value
    _accepts_or_contract_violation(obj)


@given(st.sampled_from(VALID), st.text(min_size=1, max_size=12), json_values)
def test_payload_with_extra_or_mutated_field(base: dict[str, Any], key: str, value: object) -> None:
    obj = copy.deepcopy(base)
    obj["payload"] = {**obj["payload"], key: value}
    _accepts_or_contract_violation(obj)


@given(st.binary(max_size=2048))
def test_arbitrary_bytes(raw: bytes) -> None:
    try:
        parse_event(raw)
    except ContractViolation as exc:
        assert exc.issues


@given(st.sampled_from(VALID), st.integers(min_value=0, max_value=400), st.binary(max_size=8))
def test_byte_flips_on_valid_json(base: dict[str, Any], pos: int, junk: bytes) -> None:
    raw = json.dumps(base).encode()
    pos = min(pos, len(raw))
    try:
        event = parse_event(raw[:pos] + junk + raw[pos + len(junk) :])
    except ContractViolation as exc:
        assert exc.issues
    else:
        assert parse_event(serialize_event(event)) == event


@given(st.sampled_from(VALID), st.sampled_from(["tenant_id", "device_id", "vehicle_id"]))
def test_rejected_values_are_not_echoed(base: dict[str, Any], key: str) -> None:
    obj = copy.deepcopy(base)
    obj[key] = MARK + "-Mayúsculas no permitidas"
    with pytest.raises(ContractViolation) as info:
        validate_event(obj)
    assert MARK not in str(info.value)
    assert all(MARK not in i.path + i.message for i in info.value.issues)


@given(st.integers())
def test_sequence_bounds(sequence: int) -> None:
    obj = {**copy.deepcopy(VALID[0]), "sequence": sequence}
    if 0 <= sequence <= 2**53 - 1:
        assert validate_event(obj).sequence == sequence
    else:
        with pytest.raises(ContractViolation):
            validate_event(obj)


@given(st.sampled_from(VALID))
def test_valid_survive_round_trip(base: dict[str, Any]) -> None:
    event = validate_event(base)
    assume(event is not None)
    assert parse_event(serialize_event(event)) == event
