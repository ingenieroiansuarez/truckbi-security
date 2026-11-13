"""Reloj del dominio: puerto ``Clock`` y reloj virtual determinista.

El dominio nunca lee la hora del sistema. Recibe un ``Clock``; en simulación y en
pruebas es un ``VirtualClock``, que solo avanza cuando se le pide y entrega lo
agendado en un orden total y reproducible (ADR-0011: el orden lo da la secuencia,
no el reloj de pared).
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

__all__ = ["Clock", "Scheduled", "VirtualClock", "format_utc"]

_ZERO = timedelta(0)


class Clock(Protocol):
    """Fuente de la hora actual. Siempre devuelve UTC con zona."""

    def now(self) -> datetime:
        """Hora actual en UTC (``tzinfo`` con offset 0)."""


@dataclass(frozen=True, slots=True, order=False)
class Scheduled[T]:
    """Elemento entregado por el reloj virtual."""

    at: datetime
    order: int
    item: T


@dataclass(order=True, slots=True)
class _Entry[T]:
    at: datetime
    order: int
    item: T = field(compare=False)


def _require_utc(value: object, name: str) -> datetime:
    """Devuelve ``value`` si es un ``datetime`` con zona y offset 0; si no, ``ValueError``."""
    if not isinstance(value, datetime):
        raise TypeError(f"{name} debe ser datetime, no {type(value).__name__}")
    offset = value.utcoffset()
    if offset is None:
        raise ValueError(f"{name} no tiene zona horaria; se exige UTC")
    if offset != _ZERO:
        raise ValueError(f"{name} no está en UTC (offset {offset})")
    return value.astimezone(UTC)


def format_utc(dt: datetime) -> str:
    """Formatea ``dt`` como el patrón ``utc`` del schema de eventos.

    Sin fracción si el microsegundo es 0; si no, 6 decimales. Siempre con ``Z``.
    """
    v = _require_utc(dt, "dt")
    # Formato manual: ``strftime("%Y")`` no rellena a 4 dígitos en todas las plataformas.
    base = f"{v.year:04d}-{v.month:02d}-{v.day:02d}T{v.hour:02d}:{v.minute:02d}:{v.second:02d}"
    if v.microsecond == 0:
        return f"{base}Z"
    return f"{base}.{v.microsecond:06d}Z"


class VirtualClock[T]:
    """Reloj virtual determinista con agenda.

    - Nunca retrocede.
    - Entrega lo agendado por ``at`` ascendente; los empates salen en orden de agenda.
    - Resolución de microsegundos (la de ``datetime``).
    """

    __slots__ = ("_heap", "_next_order", "_now")

    def __init__(self, start: datetime) -> None:
        self._now = _require_utc(start, "start")
        self._heap: list[_Entry[T]] = []
        self._next_order = 0

    def now(self) -> datetime:
        """Hora virtual actual."""
        return self._now

    def pending(self) -> int:
        """Cantidad de elementos agendados que aún no se entregaron."""
        return len(self._heap)

    def schedule_at(self, at: datetime, item: T) -> int:
        """Agenda ``item`` para ``at`` y devuelve su número de orden."""
        when = _require_utc(at, "at")
        if when < self._now:
            raise ValueError("no se puede agendar en el pasado del reloj virtual")
        order = self._next_order
        self._next_order += 1
        heapq.heappush(self._heap, _Entry(when, order, item))
        return order

    def advance(self, delta: timedelta) -> list[Scheduled[T]]:
        """Avanza ``delta`` (no negativo) y devuelve lo que vence hasta el nuevo instante."""
        if not isinstance(delta, timedelta):
            raise TypeError(f"delta debe ser timedelta, no {type(delta).__name__}")
        if delta < _ZERO:
            raise ValueError("el reloj virtual no retrocede (delta negativo)")
        try:
            target = self._now + delta
        except OverflowError as exc:
            raise ValueError("el avance excede el rango de fechas soportado") from exc
        return self._drain_until(target)

    def advance_to(self, t: datetime) -> list[Scheduled[T]]:
        """Avanza hasta ``t`` (no anterior a ``now()``) y devuelve lo que vence."""
        target = _require_utc(t, "t")
        if target < self._now:
            raise ValueError("el reloj virtual no retrocede")
        return self._drain_until(target)

    def step(self) -> Scheduled[T] | None:
        """Avanza hasta el siguiente elemento agendado y lo entrega; ``None`` si no hay."""
        if not self._heap:
            return None
        entry = heapq.heappop(self._heap)
        self._now = entry.at
        return Scheduled(entry.at, entry.order, entry.item)

    def _drain_until(self, target: datetime) -> list[Scheduled[T]]:
        due: list[Scheduled[T]] = []
        while self._heap and self._heap[0].at <= target:
            entry = heapq.heappop(self._heap)
            due.append(Scheduled(entry.at, entry.order, entry.item))
        self._now = target
        return due
