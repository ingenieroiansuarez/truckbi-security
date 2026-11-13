"""L1: errores de contrato y frontera JSON (autor)."""

from __future__ import annotations

import json

import pytest

from guardian_contracts import ContractViolation, Issue, to_plain_json
from guardian_contracts._json import (
    MAX_DEPTH,
    MAX_SAFE_INT,
    canonical_bytes,
    check_json_value,
    decode_strict,
)
from guardian_contracts.errors import render_path


def test_violation_requires_issues_and_sorts_dedupes() -> None:
    with pytest.raises(ValueError, match="al menos"):
        ContractViolation([])
    exc = ContractViolation([Issue("$.b", "x"), Issue("$.a", "y"), Issue("$.b", "x")])
    assert exc.issues == (Issue("$.a", "y"), Issue("$.b", "x"))
    assert str(exc) == "$.a: y; $.b: x"
    assert ContractViolation.single("$", "m").issues == (Issue("$", "m"),)


def test_render_path_hides_unsafe_keys() -> None:
    assert render_path([]) == "$"
    assert render_path(["payload", "link"]) == "$.payload.link"
    assert render_path(["events", 3, "payload"]) == "$.events[3].payload"
    assert render_path(["pin=" + "1" * 4, "link"]) == "$[?].link"
    assert render_path(["A"]) == "$[?]"
    assert render_path(["x" * 65]) == "$[?]"
    # Solo nombres de campo de los schemas: una clave con forma de PIN, UID o cédula,
    # o cualquier otra desconocida, nunca se copia (ADV-0002-56).
    for key in ("1" * 4, "04a2b3c4d5e6f7", "1" * 10, "cc" + "1" * 10, "vals", "x"):
        assert render_path(["payload", key]) == "$.payload[?]"


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        0,
        -MAX_SAFE_INT,
        MAX_SAFE_INT,
        1.5,
        "texto",
        [],
        {},
        {"a": [1, {"b": None}]},
    ],
)
def test_check_json_value_accepts_plain_json(value: object) -> None:
    check_json_value(value)


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        (MAX_SAFE_INT + 1, "entero"),
        (-(MAX_SAFE_INT + 1), "entero"),
        (float("nan"), "no finito"),
        (float("inf"), "no finito"),
        (1e300, "rango"),
        (-float(2**53), "rango"),
        ("\ud800", "UTF-8"),
        ({"\udfff": 1}, "UTF-8"),
        ({1: "a"}, "no es cadena"),
        ((1, 2), "tuple"),
        ({1, 2}, "set"),
        (b"x", "bytes"),
        (object(), "object"),
        ({"a": [b"x"]}, "bytes"),
    ],
)
def test_check_json_value_rejects(value: object, fragment: str) -> None:
    with pytest.raises(ContractViolation) as info:
        check_json_value(value)
    assert fragment in info.value.issues[0].message


def test_check_json_value_reports_path() -> None:
    with pytest.raises(ContractViolation) as info:
        check_json_value({"payload": {"bbox": [1, float("nan")]}})
    assert info.value.issues[0].path == "$.payload.bbox[1]"


def test_depth_limit_is_exact() -> None:
    ok: object = 0
    for _ in range(MAX_DEPTH):
        ok = [ok]
    check_json_value(ok)
    with pytest.raises(ContractViolation, match="anidamiento"):
        check_json_value([ok])


def test_depth_limit_without_python_recursion() -> None:
    deep: object = 0
    for _ in range(100_000):
        deep = [deep]
    with pytest.raises(ContractViolation, match="anidamiento"):
        check_json_value(deep)


def test_decode_strict_happy_path_and_types() -> None:
    assert decode_strict(b'{"a":1}', 100) == {"a": 1}
    assert decode_strict('{"a":"ñ"}', 100) == {"a": "ñ"}
    with pytest.raises(ContractViolation, match="bytes o str"):
        decode_strict(bytearray(b"{}"), 100)  # type: ignore[arg-type]


def test_decode_strict_size_is_measured_in_utf8_bytes() -> None:
    text = json.dumps({"a": "ñ" * 10}, ensure_ascii=False)
    assert len(text) < len(text.encode("utf-8"))
    decode_strict(text, len(text.encode("utf-8")))
    with pytest.raises(ContractViolation, match="supera"):
        decode_strict(text, len(text.encode("utf-8")) - 1)


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        (b'{"a":1,"a":2}', "duplicada"),
        (b'{"a":NaN}', "NaN"),
        (b'{"a":-Infinity}', "NaN"),
        (b"\xff\xfe", "UTF-8"),
        (b'{"a":', "JSON"),
        (b"\xef\xbb\xbf{}", "JSON"),
        (b"[" * 5000 + b"]" * 5000, "anidamiento"),
        (b'{"a":' + b"9" * 5000 + b"}", "JSON"),
        (b'"\\ud800"', "UTF-8"),
        ("\ud800", "UTF-8"),
    ],
)
def test_decode_strict_rejects_hostile_json(raw: bytes | str, fragment: str) -> None:
    with pytest.raises(ContractViolation) as info:
        decode_strict(raw, 1_000_000)
    assert fragment in info.value.issues[0].message


def test_decode_strict_recursion_error_is_contract_violation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> object:
        raise RecursionError

    monkeypatch.setattr("guardian_contracts._json.json.loads", boom)
    with pytest.raises(ContractViolation, match="anidamiento"):
        decode_strict(b"[]", 10)


def test_normalize_integral_floats() -> None:
    from guardian_contracts._json import normalize_integral_floats

    out = normalize_integral_floats({"a": [3.0, 0.5, -0.0, True, None, "3.0"], "b": 1})
    assert out == {"a": [3, 0.5, 0, True, None, "3.0"], "b": 1}
    assert [type(v) for v in out["a"][:3]] == [int, float, int]


def test_canonical_bytes() -> None:
    assert canonical_bytes({"b": 1, "a": "ñ"}) == '{"a":"ñ","b":1}'.encode()
    with pytest.raises(ValueError, match="JSON compliant"):
        canonical_bytes({"a": float("nan")})


def test_to_plain_json() -> None:
    from types import MappingProxyType

    frozen = MappingProxyType({"a": (1, MappingProxyType({"b": (None,)}))})
    assert to_plain_json(frozen) == {"a": [1, {"b": [None]}]}
    assert to_plain_json("x") == "x"


def test_freeze_json_and_max_int() -> None:
    from guardian_contracts._json import freeze_json

    frozen = freeze_json({"a": [1, {"b": []}]})
    assert frozen == {"a": (1, {"b": ()})}
    with pytest.raises(TypeError):
        frozen["a"] = 1  # type: ignore[index]
    check_json_value(2**60, max_int=2**61)
    with pytest.raises(ContractViolation, match="rango"):
        check_json_value(2**60, max_int=2**59)
    assert decode_strict(b"9007199254740993", 100, max_int=2**60) == 2**53 + 1
