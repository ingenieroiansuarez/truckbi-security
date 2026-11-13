"""Fixtures compartidas. Datos 100 % sintéticos."""

from __future__ import annotations

import copy
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import settings

# Perfiles de hypothesis. ``ci`` es el de cada push; ``fuzz`` es la corrida larga del barrido
# de seguridad de cierre de sprint (QUALITY_GATES §2: fuzzing de parsers ≥ 10 min).
settings.register_profile("ci", max_examples=200, deadline=None, derandomize=False)
settings.register_profile("fuzz", max_examples=1_000_000, deadline=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci"))

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = REPO_ROOT / "packages" / "contracts" / "examples"
SCENARIOS = REPO_ROOT / "scenarios"


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def valid_event() -> Callable[..., dict[str, Any]]:
    """Fábrica de un evento válido (``connectivity.gnss_lost``) con campos reemplazables."""
    base = json.loads((EXAMPLES / "valid" / "connectivity-gnss-lost.json").read_text("utf-8"))

    def make(**overrides: Any) -> dict[str, Any]:
        event = copy.deepcopy(base)
        event.update(overrides)
        return event

    return make


@pytest.fixture
def s06() -> dict[str, Any]:
    return json.loads((SCENARIOS / "S06_dual_signal_loss_not_theft.json").read_text("utf-8"))
