"""Especificación de `parse_event` y `serialize_event` (SPRINT-01-PLAN §2 y §4.3).

Cubre: decodificación desde `bytes` y `str`; JSON hostil (tamaño > 16 KiB,
UTF-8 inválido, JSON inválido, claves duplicadas, `NaN`/`Infinity`, anidamiento
excesivo, enteros gigantes) siempre como `ContractViolation` y nunca como otra
excepción; JSON canónico (claves ordenadas, sin espacios, UTF-8); ida y vuelta
`parse_event(serialize_event(e)) == e`.
"""

from __future__ import annotations

import contextlib
import json
from datetime import UTC
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from guardian_contracts import (
    MAX_EVENT_BYTES,
    ContractViolation,
    GuardianEvent,
    parse_event,
    serialize_event,
    validate_event,
)

pytestmark = pytest.mark.spec


def _dumps(obj: Any, **kw: Any) -> str:
    return json.dumps(obj, **kw)


def _reject(raw: bytes | str) -> ContractViolation:
    with pytest.raises(ContractViolation) as info:
        parse_event(raw)
    assert len(info.value.issues) >= 1
    return info.value


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


# ---------------------------------------------------------------------------
# Camino feliz
# ---------------------------------------------------------------------------


def test_max_event_bytes_is_16_kib() -> None:
    assert MAX_EVENT_BYTES == 16384


def test_parse_valid_example_from_bytes_and_str(
    spec: SimpleNamespace, valid_example_path: Any
) -> None:
    data = valid_example_path.read_bytes()
    from_bytes = parse_event(data)
    from_str = parse_event(data.decode("utf-8"))
    assert isinstance(from_bytes, GuardianEvent)
    assert from_bytes == from_str == validate_event(json.loads(data))


def test_parse_every_type(spec: SimpleNamespace, any_event_type: str) -> None:
    obj = spec.make_event(any_event_type)
    assert parse_event(_dumps(obj)) == validate_event(obj)


def test_event_of_exactly_max_bytes_is_accepted(spec: SimpleNamespace) -> None:
    text = _dumps(spec.make_event())
    padded = text + " " * (MAX_EVENT_BYTES - len(text.encode("utf-8")))
    assert len(padded.encode("utf-8")) == MAX_EVENT_BYTES
    assert parse_event(padded.encode("utf-8")) == validate_event(spec.make_event())
    assert parse_event(padded) == validate_event(spec.make_event())


def test_event_of_max_bytes_plus_one_is_rejected(spec: SimpleNamespace) -> None:
    text = _dumps(spec.make_event())
    padded = text + " " * (MAX_EVENT_BYTES + 1 - len(text.encode("utf-8")))
    assert len(padded.encode("utf-8")) == MAX_EVENT_BYTES + 1
    _reject(padded.encode("utf-8"))
    _reject(padded)


def test_size_limit_counts_utf8_bytes_not_characters(spec: SimpleNamespace) -> None:
    """Un `str` con menos de 16384 caracteres pero más de 16384 bytes en UTF-8 se rechaza.

    El carácter multibyte va en una cadena de una clave desconocida; el evento ya
    sería inválido, así que aquí solo se exige que el rechazo sea `ContractViolation`.
    """
    obj = spec.make_event()
    obj["payload"]["x"] = "é" * 9000  # 9000 caracteres, 18000 bytes
    text = _dumps(obj, ensure_ascii=False)
    assert len(text) < MAX_EVENT_BYTES < len(text.encode("utf-8"))
    _reject(text)


def test_huge_input_is_rejected() -> None:
    _reject(b'{"a":"' + b"x" * (10 * 1024 * 1024) + b'"}')
    _reject(b" " * (MAX_EVENT_BYTES * 64))


# ---------------------------------------------------------------------------
# JSON hostil
# ---------------------------------------------------------------------------


def test_duplicate_top_level_key_is_rejected(spec: SimpleNamespace) -> None:
    text = _dumps(spec.make_event())
    for dup in ('"sequence":0,', '"sequence":7,', '"source":"teltonika",'):
        _reject("{" + dup + text[1:])
        _reject(text[:-1] + "," + dup[:-1] + "}")


def test_duplicate_key_with_identical_value_is_rejected(spec: SimpleNamespace) -> None:
    text = _dumps(spec.make_event())
    _reject(text[:-1] + ',"sequence":0}')


def test_duplicate_payload_key_is_rejected(spec: SimpleNamespace) -> None:
    obj = spec.make_event("identity.failed")
    text = _dumps(obj)
    marker = '"reason": "bad_pin"'
    assert marker in text
    _reject(text.replace(marker, marker + ', "reason": "locked_out"'))
    _reject(text.replace(marker, '"reason": "locked_out", ' + marker))


def test_duplicate_key_that_would_hide_a_driver_close(spec: SimpleNamespace) -> None:
    """Un `actor_kind` duplicado no puede decidir quién cerró un incidente (ADR-0010)."""
    obj = spec.make_event("incident.action")
    text = _dumps(obj)
    marker = '"actor_kind": "operator"'
    assert marker in text
    _reject(text.replace(marker, '"actor_kind": "driver", ' + marker))


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize(
    ("event_type", "field"),
    [("camera.person_detected", "confidence"), ("motion.changed", "speed_kph")],
)
def test_non_finite_literals_are_rejected(
    spec: SimpleNamespace, literal: str, event_type: str, field: str
) -> None:
    obj = spec.make_event(event_type)
    obj["payload"][field] = "__X__"
    _reject(_dumps(obj).replace('"__X__"', literal))


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_literal_in_bbox_and_envelope_is_rejected(
    spec: SimpleNamespace, literal: str
) -> None:
    obj = spec.make_event("camera.person_detected")
    obj["payload"]["bbox"][2] = "__X__"
    _reject(_dumps(obj).replace('"__X__"', literal))
    obj = spec.make_event(sequence="__X__")
    _reject(_dumps(obj).replace('"__X__"', literal))


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity", "1e400", "-1e400"])
def test_bare_non_finite_document_is_rejected(literal: str) -> None:
    _reject(literal)


def test_float_overflow_to_infinity_is_rejected(spec: SimpleNamespace) -> None:
    obj = spec.make_event("camera.person_detected")
    obj["payload"]["confidence"] = "__X__"
    _reject(_dumps(obj).replace('"__X__"', "1e400"))


def test_integer_with_thousands_of_digits_is_rejected(spec: SimpleNamespace) -> None:
    """Python limita la conversión de enteros a 4300 dígitos y lanza ValueError."""
    obj = spec.make_event(sequence="__X__")
    text = _dumps(obj).replace('"__X__"', "9" * 5000)
    assert len(text.encode("utf-8")) <= MAX_EVENT_BYTES
    _reject(text)


@pytest.mark.parametrize("opener", ["[", '{"a":'])
def test_deep_nesting_inside_size_limit_is_rejected(spec: SimpleNamespace, opener: str) -> None:
    closer = "]" if opener == "[" else "}"
    obj = spec.make_event()
    obj["payload"]["x"] = "__X__"
    base = _dumps(obj, separators=(",", ":"))
    room = MAX_EVENT_BYTES - len(base.encode("utf-8")) - 4
    depth = room // (len(opener) + len(closer))
    nested = opener * depth + "0" + closer * depth
    text = base.replace('"__X__"', nested)
    assert len(text.encode("utf-8")) <= MAX_EVENT_BYTES
    assert depth > 1500
    _reject(text)


@pytest.mark.parametrize("depth", [3000, 8000])
def test_deep_nesting_at_top_level_is_rejected(depth: int) -> None:
    _reject("[" * depth + "]" * depth)
    _reject('{"a":' * depth + "0" + "}" * depth)


INVALID_UTF8: list[bytes] = [
    b"\xff",
    b"\xfe\xff",
    b"\xc0\xaf",  # codificación demasiado larga de '/'
    b"\xe0\x80\xaf",
    b"\xed\xa0\x80",  # sustituto codificado (CESU-8)
    b"\xf4\x90\x80\x80",  # > U+10FFFF
    b"\x80",
    b"\xc3",  # secuencia truncada
]


@pytest.mark.parametrize("bad", INVALID_UTF8, ids=[b.hex() for b in INVALID_UTF8])
def test_invalid_utf8_is_rejected(spec: SimpleNamespace, bad: bytes) -> None:
    data = _dumps(spec.make_event()).encode("utf-8")
    _reject(bad)
    _reject(data[:-1] + b',"x":"' + bad + b'"}')
    _reject(data.replace(b'"sim-tenant"', b'"sim-' + bad + b'tenant"'))


def test_lone_surrogate_in_str_is_rejected(spec: SimpleNamespace) -> None:
    text = _dumps(spec.make_event())
    _reject(text.replace("sim-tenant", "sim-\ud800tenant"))
    _reject(text[:-1] + ',"x":"\udfff"}')


def test_escaped_surrogate_inside_value_is_rejected(spec: SimpleNamespace) -> None:
    text = _dumps(spec.make_event())
    _reject(text.replace("sim-tenant", "sim-\\ud800tenant"))


MALFORMED: list[str] = [
    "",
    " ",
    "{",
    "}",
    "{}",
    "[]",
    "null",
    "true",
    "0",
    '"evento"',
    "{'schema_version': '1.0'}",
    '{"a":1,}',
    '{"a":1}{"b":2}',
    '{"a":1} x',
    '{"a":1} // comentario',
    '/* c */ {"a":1}',
    '{"a":01}',
    '{"a":.5}',
    '{"a":+1}',
    '{"a":0x10}',
    '{"a":undefined}',
    '{"a":"\x01"}',
    '{"a":"\\x41"}',
    "{a:1}",
    "\x00",
]


@pytest.mark.parametrize("raw", MALFORMED, ids=[repr(m)[:30] for m in MALFORMED])
def test_malformed_json_is_rejected(raw: str) -> None:
    _reject(raw)
    _reject(raw.encode("utf-8"))


def test_trailing_garbage_after_valid_event_is_rejected(spec: SimpleNamespace) -> None:
    text = _dumps(spec.make_event())
    _reject(text + "x")
    _reject(text + text)
    _reject(text + "\x00")


def test_utf8_bom_never_raises_other_exceptions(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD A-09: la API no dice si se acepta un BOM UTF-8 al inicio.

    Se acepta éxito o `ContractViolation`; cualquier otra excepción es un fallo.
    """
    data = _dumps(spec.make_event()).encode("utf-8")
    for raw in (b"\xef\xbb\xbf" + data, "﻿" + data.decode("utf-8")):
        with contextlib.suppress(ContractViolation):
            assert parse_event(raw) == validate_event(spec.make_event())


@pytest.mark.parametrize("raw", [None, 0, [], {}, bytearray(b"{}"), memoryview(b"{}")])
def test_parse_non_text_input_never_raises_unexpected_exception(raw: Any) -> None:
    """AMBIGÜEDAD A-10: tipo distinto de `bytes | str`.

    Se acepta `ContractViolation` o `TypeError`.
    """
    with pytest.raises((ContractViolation, TypeError)):
        parse_event(raw)


@settings(max_examples=500, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(raw=st.one_of(st.binary(max_size=2048), st.text(max_size=2048)))
def test_property_arbitrary_input_only_contract_violation_or_event(raw: bytes | str) -> None:
    try:
        result = parse_event(raw)
    except ContractViolation as exc:
        assert exc.issues  # noqa: PT017 - el fuzzing admite dos resultados
        return
    assert isinstance(result, GuardianEvent)  # pragma: no cover - improbable


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data())
def test_property_byte_mutations_of_valid_event(spec: SimpleNamespace, data: st.DataObject) -> None:
    event_type = data.draw(st.sampled_from(spec.event_types))
    raw = bytearray(_dumps(spec.make_event(event_type), separators=(",", ":")).encode("utf-8"))
    for _ in range(data.draw(st.integers(1, 4))):
        op = data.draw(st.sampled_from(["flip", "insert", "delete"]))
        pos = data.draw(st.integers(0, len(raw) - 1))
        if op == "flip":
            raw[pos] = data.draw(st.integers(0, 255))
        elif op == "insert":
            raw[pos:pos] = data.draw(st.binary(min_size=1, max_size=8))
        elif len(raw) > 1:
            del raw[pos]
    try:
        result = parse_event(bytes(raw))
    except ContractViolation as exc:
        assert exc.issues  # noqa: PT017 - el fuzzing admite dos resultados
        return
    assert isinstance(result, GuardianEvent)
    assert spec.oracle_event_valid(json.loads(bytes(raw)))
    assert parse_event(serialize_event(result)) == result


# ---------------------------------------------------------------------------
# serialize_event: JSON canónico e ida y vuelta
# ---------------------------------------------------------------------------


def test_serialize_returns_canonical_utf8_json(spec: SimpleNamespace, any_event_type: str) -> None:
    event = validate_event(spec.make_event(any_event_type))
    out = serialize_event(event)
    assert isinstance(out, bytes)
    decoded = json.loads(out.decode("utf-8"))
    assert out == _canonical(decoded)
    assert b" " not in out
    assert b"\n" not in out


def test_serialized_content_equals_validated_object(
    spec: SimpleNamespace, valid_example_path: Any
) -> None:
    """AMBIGÜEDAD A-08: un opcional ausente puede serializarse como null u omitirse."""
    raw = spec.load_json(valid_example_path)
    decoded = json.loads(serialize_event(validate_event(raw)))
    for key in ("correlation_id", "causation_id"):
        if raw.get(key) is None:
            raw.pop(key, None)
            assert decoded.pop(key, None) is None
    assert decoded == raw


def test_serialization_keeps_occurred_at_and_integer_types(spec: SimpleNamespace) -> None:
    obj = spec.make_event("camera.person_detected", occurred_at="2026-11-12T20:00:05.250Z")
    obj["sequence"] = 43
    out = serialize_event(validate_event(obj))
    assert b'"occurred_at":"2026-11-12T20:00:05.250Z"' in out
    assert b'"sequence":43' in out
    assert b'"sequence":43.0' not in out
    assert b'"confidence":0.8' in out


def test_serialization_ignores_input_key_order(spec: SimpleNamespace) -> None:
    obj = spec.make_event("incident.created")
    reordered = dict(reversed(list(obj.items())))
    reordered["payload"] = dict(reversed(list(obj["payload"].items())))
    a = serialize_event(parse_event(_dumps(obj)))
    b = serialize_event(parse_event(_dumps(reordered, indent=2)))
    assert a == b


def test_round_trip_every_type(spec: SimpleNamespace, any_event_type: str) -> None:
    event = validate_event(spec.make_event(any_event_type))
    again = parse_event(serialize_event(event))
    assert again == event
    assert serialize_event(again) == serialize_event(event)


def test_round_trip_valid_examples(valid_example_path: Any) -> None:
    event = parse_event(valid_example_path.read_bytes())
    assert parse_event(serialize_event(event)) == event


def test_serialized_valid_event_fits_size_limit(spec: SimpleNamespace, any_event_type: str) -> None:
    assert len(serialize_event(validate_event(spec.make_event(any_event_type)))) <= MAX_EVENT_BYTES


_ids = st.from_regex(r"\A[a-z0-9][a-z0-9-]{0,62}\Z")
_uuid4 = st.uuids(version=4).map(str)


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    data=st.data(),
    sequence=st.integers(0, 2**53 - 1),
    uncertainty=st.integers(0, 31_536_000_000),
    tenant=_ids,
    device=_ids,
    vehicle=_ids,
    event_id=_uuid4,
    boot_id=_uuid4,
    correlation=st.one_of(st.none(), _uuid4),
    confidence=st.floats(0, 1, allow_nan=False),
    speed=st.one_of(st.none(), st.floats(0, 250, allow_nan=False)),
)
def test_property_round_trip_generated_valid_events(  # noqa: PLR0917 - hypothesis
    spec: SimpleNamespace,
    data: st.DataObject,
    sequence: int,
    uncertainty: int,
    tenant: str,
    device: str,
    vehicle: str,
    event_id: str,
    boot_id: str,
    correlation: str | None,
    confidence: float,
    speed: float | None,
) -> None:
    from datetime import datetime

    from guardian_domain.clock import format_utc

    event_type = data.draw(st.sampled_from(spec.event_types))
    dt = data.draw(
        st.datetimes(
            min_value=datetime(1970, 1, 1),
            max_value=datetime(2200, 1, 1),
            timezones=st.just(UTC),
        )
    )
    obj = spec.make_event(
        event_type,
        sequence=sequence,
        clock_uncertainty_ms=uncertainty,
        tenant_id=tenant,
        device_id=device,
        vehicle_id=vehicle,
        event_id=event_id,
        boot_id=boot_id,
        correlation_id=correlation,
        occurred_at=format_utc(dt),
    )
    if event_type == "camera.person_detected":
        obj["payload"]["confidence"] = confidence
    if event_type == "motion.changed":
        obj["payload"]["speed_kph"] = speed
    event = validate_event(obj)
    wire = serialize_event(event)
    assert parse_event(wire) == event
    assert serialize_event(parse_event(wire)) == wire
    assert wire == _canonical(json.loads(wire))
