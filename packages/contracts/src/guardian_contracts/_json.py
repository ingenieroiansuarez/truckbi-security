"""Frontera JSON: decodificación estricta y comprobación de valores JSON puros.

Todo lo que entra al sistema pasa por aquí antes del schema. Se rechaza como
``ContractViolation`` (nunca como otra excepción) cualquier cosa que el schema no
puede expresar o que haría fallar después a la serialización:

- claves duplicadas, ``NaN``/``Infinity``, UTF-8 inválido, sustitutos sueltos;
- anidamiento de más de ``MAX_DEPTH`` niveles;
- enteros fuera del rango admitido (±(2^53 - 1) en eventos, que no sobreviven a un
  cliente JavaScript; ``MAX_SCENARIO_INT`` en escenarios), también si vienen escritos
  como número con decimales (``1e300``, ADV-0002-54);
- tipos de Python que no son JSON (``tuple``, ``set``, ``bytes``, objetos, claves no ``str``).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, NoReturn

from guardian_contracts.errors import ContractViolation, render_path

__all__ = [
    "MAX_DEPTH",
    "MAX_SAFE_INT",
    "MAX_SCENARIO_INT",
    "canonical_bytes",
    "check_json_value",
    "decode_strict",
    "freeze_json",
    "normalize_integral_floats",
    "to_plain_json",
]

MAX_DEPTH = 32
MAX_SAFE_INT = 2**53 - 1
# Tope de enteros en escenarios: amplio para la semilla, pero convertible a ``float``
# (``at_seconds``) y muy por debajo del límite de 4 300 dígitos de ``int``/``str``.
MAX_SCENARIO_INT = 2**1023


def _reject(path: list[str | int], message: str) -> NoReturn:
    raise ContractViolation.single(render_path(path), message)


def _check_str(value: str, path: list[str | int]) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        _reject(path, "cadena con caracteres no codificables en UTF-8")


def _check_scalar(value: object, path: list[str | int], max_int: int) -> bool:
    """Valida un escalar JSON. Devuelve ``False`` si ``value`` no es escalar."""
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, int):
        if abs(value) > max_int:
            _reject(path, "entero fuera del rango admitido")
        return True
    if isinstance(value, float):
        if not math.isfinite(value):
            _reject(path, "número no finito")
        if value.is_integer() and abs(value) > max_int:
            _reject(path, "entero fuera del rango admitido")
        return True
    if isinstance(value, str):
        _check_str(value, path)
        return True
    return False


def check_json_value(value: object, max_int: int = MAX_SAFE_INT) -> None:
    """Comprueba que ``value`` es un valor JSON puro y acotado (sin recursión de Python).

    ``max_int`` acota el valor absoluto de los enteros: ±(2^53 - 1) en eventos, que
    viajan a clientes JavaScript; más amplio en escenarios (la semilla no tiene tope).
    """
    stack: list[tuple[object, list[str | int], int]] = [(value, [], 0)]
    while stack:
        current, path, depth = stack.pop()
        if depth > MAX_DEPTH:
            _reject(path, f"anidamiento mayor que {MAX_DEPTH} niveles")
        if _check_scalar(current, path, max_int):
            continue
        if isinstance(current, list):
            stack.extend((item, [*path, i], depth + 1) for i, item in enumerate(current))
        elif isinstance(current, dict):
            for key, item in current.items():
                if not isinstance(key, str):
                    _reject(path, "clave de objeto que no es cadena")
                _check_str(key, path)
                stack.append((item, [*path, key], depth + 1))
        else:
            _reject(path, f"tipo no JSON: {type(current).__name__}")


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ContractViolation.single("$", "clave duplicada en un objeto JSON")
        out[key] = value
    return out


def _no_constants(_name: str) -> NoReturn:
    raise ContractViolation.single("$", "NaN o Infinity no son JSON válido")


def decode_strict(raw: bytes | str, max_bytes: int, max_int: int = MAX_SAFE_INT) -> object:
    """Decodifica JSON con las reglas de la frontera; el tamaño se mide en bytes UTF-8."""
    if isinstance(raw, str):
        try:
            data = raw.encode("utf-8")
        except UnicodeEncodeError:
            raise ContractViolation.single("$", "texto no codificable en UTF-8") from None
    elif isinstance(raw, bytes):
        data = raw
    else:
        raise ContractViolation.single("$", f"se esperaba bytes o str, no {type(raw).__name__}")
    if len(data) > max_bytes:
        raise ContractViolation.single("$", f"el evento supera {max_bytes} bytes")
    try:
        text = data.decode("utf-8")
        value: object = json.loads(
            text, object_pairs_hook=_no_duplicates, parse_constant=_no_constants
        )
    except UnicodeDecodeError:
        raise ContractViolation.single("$", "UTF-8 inválido") from None
    except RecursionError:
        raise ContractViolation.single("$", "anidamiento excesivo") from None
    except ValueError:
        # json.JSONDecodeError y el límite de dígitos de enteros heredan de ValueError.
        raise ContractViolation.single("$", "JSON inválido") from None
    check_json_value(value, max_int)
    return value


def normalize_integral_floats(value: Any) -> Any:
    """Copia de ``value`` con cada ``float`` entero (``3.0``) convertido a ``int``.

    JSON no distingue ``3`` de ``3.0``; sin esto un mismo evento lógico tendría dos
    formas canónicas y dos ``sequence_hash`` (ADV-0002-54), y ``JSON.stringify``
    escribiría ``3``. Se llama después de ``check_json_value``, que ya acotó el rango y
    la profundidad (la recursión está limitada a ``MAX_DEPTH``).
    """
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {k: normalize_integral_floats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize_integral_floats(v) for v in value]
    return value


def canonical_bytes(value: object) -> bytes:
    """JSON canónico: claves ordenadas, sin espacios, UTF-8, sin NaN."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def freeze_json(value: object) -> object:
    """Copia profunda inmutable: ``dict`` a ``MappingProxyType`` y ``list`` a ``tuple``."""
    if isinstance(value, dict):
        return MappingProxyType({k: freeze_json(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(freeze_json(v) for v in value)
    return value


def to_plain_json(value: object) -> object:
    """Convierte mapeos y tuplas inmutables (como los de ``Scenario``) en ``dict``/``list``.

    No valida: el resultado pasa después por ``check_json_value`` y el schema.
    """
    if isinstance(value, Mapping):
        return {k: to_plain_json(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [to_plain_json(v) for v in value]
    return value
