"""Generación de identificadores.

En producción los ``event_id`` son UUID v4 aleatorios; en simulación se derivan de la
semilla del escenario para que el replay sea idéntico (ADR-0011).
"""

from __future__ import annotations

import hashlib
from typing import Protocol
from uuid import UUID

__all__ = ["DeterministicIdGenerator", "IdGenerator"]

# Etiqueta de dominio: si alguna vez cambia el algoritmo, cambia la etiqueta y los
# tests de valores fijos lo delatan.
_DOMAIN_TAG = b"truckbi-guardian/ids/v1"


def _encode(value: int) -> bytes:
    """Codificación sin ambigüedad de un entero no negativo: largo (8 bytes) + big-endian.

    No usa ``str(int)`` porque Python limita los enteros de más de 4 300 dígitos.
    """
    body = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return len(body).to_bytes(8, "big") + body


class IdGenerator(Protocol):
    """Fuente de UUID nuevos."""

    def next_uuid(self) -> UUID:
        """Devuelve un UUID que este generador no ha devuelto antes."""


class DeterministicIdGenerator:
    """UUID v4 derivados de ``SHA-256(etiqueta, semilla, contador)``.

    Misma semilla, misma secuencia, en cualquier proceso o plataforma. No es
    criptográficamente impredecible: es solo para simulación y pruebas.
    """

    __slots__ = ("_counter", "_seed")

    def __init__(self, seed: int) -> None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise TypeError(f"seed debe ser int, no {type(seed).__name__}")
        if seed < 0:
            raise ValueError("seed debe ser >= 0")
        self._seed = seed
        self._counter = 0

    def next_uuid(self) -> UUID:
        """Siguiente UUID de la secuencia de esta semilla."""
        material = b"".join((_DOMAIN_TAG, _encode(self._seed), _encode(self._counter)))
        self._counter += 1
        digest = hashlib.sha256(material).digest()
        # ``version=4`` fija los bits de versión y de variante RFC 9562. Con versión 4
        # el resultado nunca es el UUID nil.
        return UUID(bytes=digest[:16], version=4)
