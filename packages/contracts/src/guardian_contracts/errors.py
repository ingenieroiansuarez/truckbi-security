"""Errores de contrato.

Los mensajes nunca incluyen el valor rechazado: un PIN o un UID crudo que llegue por
error en un evento no debe terminar copiado en un log a través del mensaje de error
(INV-07). Solo se informan la ruta y la regla que no se cumplió.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import Any

__all__ = ["ContractViolation", "Issue", "render_path"]

_SAFE_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z")


@dataclass(frozen=True, slots=True, order=True)
class Issue:
    """Un incumplimiento del contrato: ruta JSON (``$`` es la raíz) y regla."""

    path: str
    message: str


class ContractViolation(Exception):  # noqa: N818  (nombre fijado por la API pública del plan)
    """Una entrada no cumple el contrato. ``issues`` nunca está vacío."""

    def __init__(self, issues: Iterable[Issue]) -> None:
        ordered = tuple(sorted(set(issues)))
        if not ordered:
            raise ValueError("ContractViolation exige al menos un Issue")
        self.issues: tuple[Issue, ...] = ordered
        super().__init__("; ".join(f"{i.path}: {i.message}" for i in ordered))

    @classmethod
    def single(cls, path: str, message: str) -> ContractViolation:
        """Atajo para un solo incumplimiento."""
        return cls((Issue(path, message),))


def _property_names(node: Any, out: set[str]) -> None:
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            out.update(props)
        for child in node.values():
            _property_names(child, out)
    elif isinstance(node, list):
        for child in node:
            _property_names(child, out)


@cache
def _schema_keys() -> frozenset[str]:
    # Import diferido: ``_schemas`` no depende de este módulo, pero así ``errors`` se
    # puede importar sin leer los schemas.
    from guardian_contracts._schemas import (  # noqa: PLC0415
        EVENT_SCHEMA_FILE,
        SCENARIO_SCHEMA_FILE,
        load_schema,
    )

    names: set[str] = set()
    for name in (EVENT_SCHEMA_FILE, SCENARIO_SCHEMA_FILE):
        _property_names(load_schema(name), names)
    return frozenset(n for n in names if _SAFE_KEY.match(n))


def render_path(parts: Iterable[str | int]) -> str:
    """Ruta JSON segura para logs.

    Solo se muestran las claves que son nombres de campo de los schemas; cualquier otra
    se muestra como ``[?]``, porque una clave arbitraria podría ser un PIN, un UID o una
    cédula (INV-07, T28, ADV-0002-56).
    """
    out = "$"
    for part in parts:
        if isinstance(part, int):
            out += f"[{part}]"
        elif part in _schema_keys():
            out += f".{part}"
        else:
            out += "[?]"
    return out
