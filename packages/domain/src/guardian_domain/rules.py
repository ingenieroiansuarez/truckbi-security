"""Reglas declarativas versionadas, transiciones de seguridad y límites duros (ADR-0010).

La tabla de reglas y la de transiciones son datos: el reducer las consulta y un test las
recorre completas, también las transiciones prohibidas (ROADMAP Sprint 3). La
configuración (``RuleConfig``) solo ajusta plazos y umbrales dentro de límites duros que
ninguna configuración puede relajar (ADR-0010 regla 7). No hay campo para desactivar el
pánico (R-001) ni para agregar tipos a la evidencia: la pérdida de señal nunca puede
convertirse en evidencia (INV-02).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from types import MappingProxyType

from guardian_domain.state import Dimension, SecurityState

__all__ = [
    "CONFIG_BOUNDS",
    "DEFAULT_CONFIG",
    "EVIDENCE_TYPES",
    "INCIDENT_KIND_PRIORITY",
    "RULES",
    "SECURITY_TRANSITIONS",
    "Rule",
    "RuleConfig",
]


@dataclass(frozen=True, slots=True)
class Rule:
    rule_id: str
    version: int
    dimension: Dimension
    summary: str


_SEC = Dimension.security
_RULES = (
    Rule("R-001", 1, _SEC, "panic.pressed lleva a INCIDENT (incidente panic, critical)"),
    Rule("R-002", 1, _SEC, "puerta abierta con el vehículo desatendido lleva a ALERT"),
    Rule("R-003", 1, _SEC, "primera evidencia independiente vigente lleva a SUSPICIOUS"),
    Rule("R-004", 1, _SEC, "segunda evidencia independiente en la ventana lleva a ALERT"),
    Rule("R-005", 1, _SEC, "corte de energía principal desatendido lleva a ALERT"),
    Rule("R-006", 1, _SEC, "SUSPICIOUS sin evidencia vigente vuelve a NORMAL"),
    Rule("R-007", 1, _SEC, "cierre del operador por canal firmado: incidente a recovery"),
    Rule("R-008", 1, _SEC, "segundo cierre del operador: incidente cerrado"),
    Rule("R-009", 1, _SEC, "RECOVERY sin evidencia nueva durante el plazo vuelve a NORMAL"),
    Rule("R-010", 1, _SEC, "reconocimiento o pedido de recuperación: el incidente sigue"),
    Rule("R-020", 1, Dimension.connectivity, "señales perdidas: 0 ONLINE, 1 DEGRADED, 2 OFFLINE"),
    Rule("R-030", 1, Dimension.power, "energía principal, respaldo y batería baja"),
    Rule("R-040", 1, Dimension.health, "puerta abierta en movimiento demasiado tiempo: STUCK"),
    Rule("R-041", 1, Dimension.health, "door.closed de un sensor STUCK lo devuelve a OK"),
    Rule("R-042", 1, Dimension.health, "evento P0 en conflicto: evidencia de daño, DEGRADED"),
    Rule("R-043", 1, Dimension.health, "tope de puertas abiertas lleno: DEGRADED"),
)
RULES: Mapping[str, Rule] = MappingProxyType({r.rule_id: r for r in _RULES})

_S = SecurityState
_ESCALATE_ALERT = frozenset({"R-002", "R-004", "R-005"})
_ALLOWED: dict[tuple[SecurityState, SecurityState], frozenset[str]] = {
    (_S.NORMAL, _S.SUSPICIOUS): frozenset({"R-003"}),
    (_S.NORMAL, _S.ALERT): _ESCALATE_ALERT,
    (_S.NORMAL, _S.INCIDENT): frozenset({"R-001"}),
    (_S.SUSPICIOUS, _S.NORMAL): frozenset({"R-006"}),
    (_S.SUSPICIOUS, _S.ALERT): _ESCALATE_ALERT,
    (_S.SUSPICIOUS, _S.INCIDENT): frozenset({"R-001"}),
    (_S.ALERT, _S.INCIDENT): frozenset({"R-001"}),
    (_S.ALERT, _S.RECOVERY): frozenset({"R-007"}),
    (_S.INCIDENT, _S.RECOVERY): frozenset({"R-007"}),
    (_S.RECOVERY, _S.NORMAL): frozenset({"R-008", "R-009"}),
    (_S.RECOVERY, _S.ALERT): _ESCALATE_ALERT,
    (_S.RECOVERY, _S.INCIDENT): frozenset({"R-001"}),
}
# Los 20 pares distintos; los que no están arriba son prohibidos (conjunto vacío).
SECURITY_TRANSITIONS: Mapping[tuple[SecurityState, SecurityState], frozenset[str]] = (
    MappingProxyType(
        {(a, b): _ALLOWED.get((a, b), frozenset()) for a in _S for b in _S if a is not b}
    )
)

# ADR-0010 regla 2, lista cerrada. No es configurable.
EVIDENCE_TYPES = frozenset(
    {"door.opened", "tamper.detected", "power.main_lost", "identity.failed", "panic.pressed"}
)
# R-004: la clase del incidente es la de más prioridad entre las evidencias vigentes.
INCIDENT_KIND_PRIORITY = ("tamper", "power_cut", "unauthorized_entry", "panic")

CONFIG_BOUNDS: Mapping[str, tuple[int, int]] = MappingProxyType(
    {
        "evidence_window_s": (60, 3600),
        "identity_failed_threshold": (2, 20),
        "driver_session_s": (60, 43200),
        "recovery_timeout_s": (300, 86400),
        "door_stuck_after_s": (30, 3600),
        "maintenance_max_s": (60, 43200),
    }
)


@dataclass(frozen=True, slots=True)
class RuleConfig:
    """Plazos (segundos) y umbrales de las reglas, dentro de ``CONFIG_BOUNDS``."""

    evidence_window_s: int = 600
    identity_failed_threshold: int = 3
    driver_session_s: int = 28800
    recovery_timeout_s: int = 1800
    door_stuck_after_s: int = 120
    maintenance_max_s: int = 43200

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} debe ser int")
            low, high = CONFIG_BOUNDS[name]
            if not low <= value <= high:
                raise ValueError(f"{name} fuera del límite duro [{low}, {high}]")


DEFAULT_CONFIG = RuleConfig()
