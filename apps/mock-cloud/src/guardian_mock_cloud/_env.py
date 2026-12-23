"""Lo único que la nube mock lee del entorno: si corre en simulación (PROTOCOLO §1) y, al
arrancar como servidor, dónde están su registro y su base (SPRINT-04-PLAN §7.7).

Es el único módulo que importa ``os`` y solo lee ``os.environ`` (INV-01,
``test_os_is_only_environ``).
"""

from __future__ import annotations

import os


def simulation_enabled() -> bool:
    """``source: simulation`` solo se acepta con ``GUARDIAN_ENV=simulation`` exacto."""
    return _get("GUARDIAN_ENV") == "simulation"


def required(name: str) -> str:
    """El valor de una variable obligatoria: sin ella el servidor no arranca."""
    value = _get(name)
    if not value:
        raise RuntimeError(f"falta la variable de entorno {name}")
    return value


def _get(name: str) -> str:
    return os.environ.get(name, "")
