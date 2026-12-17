"""Lo único que la nube mock lee del entorno: si corre en simulación (PROTOCOLO §1).

Es el único módulo que importa ``os`` y solo lee ``os.environ`` (INV-01,
``test_os_is_only_environ``).
"""

from __future__ import annotations

import os


def simulation_enabled() -> bool:
    """``source: simulation`` solo se acepta con ``GUARDIAN_ENV=simulation`` exacto."""
    return os.environ.get("GUARDIAN_ENV") == "simulation"
