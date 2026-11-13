"""Errores de contrato.

Los mensajes nunca incluyen el valor rechazado: un PIN o un UID crudo que llegue por
error en un evento no debe terminar copiado en un log a través del mensaje de error
(INV-07). Solo se informan la ruta y la regla que no se cumplió.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

__all__ = ["ContractViolation", "Issue", "render_path"]

_SAFE_KEY = re.compile(r"^[a-z0-9_]{1,64}$")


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


def render_path(parts: Iterable[str | int]) -> str:
    """Ruta JSON segura para logs.

    Las claves que no parecen nombres de campo del schema se muestran como ``[?]``,
    porque una clave arbitraria del atacante podría contener un dato sensible.
    """
    out = "$"
    for part in parts:
        if isinstance(part, int):
            out += f"[{part}]"
        elif _SAFE_KEY.match(part):
            out += f".{part}"
        else:
            out += "[?]"
    return out
