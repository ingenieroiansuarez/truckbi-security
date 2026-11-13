"""L1: mensajes de error exactos del dominio (G08: matan mutantes de texto).

Los mensajes son parte del contrato con quien opera el sistema: dicen qué argumento falló
y por qué, sin copiar valores de eventos (INV-07).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator

T0 = datetime(2026, 1, 1, tzinfo=UTC)
NAIVE = datetime(2026, 1, 1)
# Sin tipos a propósito: los tests pasan argumentos inválidos.
CLOCK: Any = VirtualClock
PLUS5 = datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=5)))


def _exact(message: str) -> str:
    return f"^{re.escape(message)}$"


@pytest.mark.parametrize(
    ("call", "exc", "message"),
    [
        (lambda: CLOCK("x"), TypeError, "start debe ser datetime, no str"),
        (lambda: CLOCK(NAIVE), ValueError, "start no tiene zona horaria; se exige UTC"),
        (lambda: CLOCK(PLUS5), ValueError, "start no está en UTC (offset 5:00:00)"),
        (
            lambda: CLOCK(T0).schedule_at(NAIVE, 1),
            ValueError,
            "at no tiene zona horaria; se exige UTC",
        ),
        (lambda: CLOCK(T0).advance_to(1), TypeError, "t debe ser datetime, no int"),
        (lambda: CLOCK(T0).advance(1), TypeError, "delta debe ser timedelta, no int"),
    ],
)
def test_argument_errors_name_the_argument(
    call: object, exc: type[Exception], message: str
) -> None:
    with pytest.raises(exc, match=_exact(message)):
        call()  # type: ignore[operator]


def test_clock_value_errors_are_exact() -> None:
    clock: VirtualClock[int] = VirtualClock(T0 + timedelta(seconds=10))
    past = "no se puede agendar en el pasado del reloj virtual"
    with pytest.raises(ValueError, match=_exact(past)):
        clock.schedule_at(T0, 1)
    with pytest.raises(ValueError, match=_exact("el reloj virtual no retrocede (delta negativo)")):
        clock.advance(timedelta(seconds=-1))
    with pytest.raises(ValueError, match=_exact("el reloj virtual no retrocede")):
        clock.advance_to(T0)
    with pytest.raises(ValueError, match=_exact("el avance excede el rango de fechas soportado")):
        clock.advance(timedelta.max)


def test_seed_errors_are_exact() -> None:
    with pytest.raises(TypeError, match=_exact("seed debe ser int, no str")):
        DeterministicIdGenerator("1")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=_exact("seed debe ser >= 0")):
        DeterministicIdGenerator(-1)


def test_format_utc_names_its_argument() -> None:
    from guardian_domain.clock import format_utc

    with pytest.raises(TypeError, match=_exact("dt debe ser datetime, no str")):
        format_utc("x")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=_exact("dt no tiene zona horaria; se exige UTC")):
        format_utc(NAIVE)
