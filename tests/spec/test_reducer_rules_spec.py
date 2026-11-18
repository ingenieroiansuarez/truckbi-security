"""Especificación de `guardian_domain.rules` (Sprint 3, PR A).

Fuente: SPRINT-03-PLAN §4.2 (`Rule`, `RULES`, `SECURITY_TRANSITIONS`, `EVIDENCE_TYPES`,
`RuleConfig` con sus defectos y límites duros, `DEFAULT_CONFIG`), §4.4 (tabla de reglas
versión 1) y ADR-0010 reglas 2 y 7 (lista cerrada de evidencia, límites duros que la
configuración no puede relajar).

La tabla de transiciones se contrasta con el reducer: cada par permitido tiene un testigo
(una secuencia de eventos que lo produce con esa regla) y los prohibidos se prueban con
propiedades en `test_reducer_properties_spec.py`.

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

# isort: split
from guardian_domain.rules import (
    DEFAULT_CONFIG,
    EVIDENCE_TYPES,
    RULES,
    SECURITY_TRANSITIONS,
    Rule,
    RuleConfig,
)
from guardian_domain.state import Dimension, SecurityState

pytestmark = pytest.mark.spec

N, SU, AL, IN, RE = (
    SecurityState.NORMAL,
    SecurityState.SUSPICIOUS,
    SecurityState.ALERT,
    SecurityState.INCIDENT,
    SecurityState.RECOVERY,
)

EXPECTED_RULES: dict[str, Dimension] = {
    **{f"R-{n:03d}": Dimension.security for n in range(1, 11)},
    "R-020": Dimension.connectivity,
    "R-030": Dimension.power,
    "R-040": Dimension.health,
    "R-041": Dimension.health,
    # Sprint 3, PR B (SPRINT-03-PLAN §6.3): pánico/P0 en conflicto y tope de puertas.
    "R-042": Dimension.health,
    "R-043": Dimension.health,
}

# Tabla esperada, derivada de SPRINT-03-PLAN §4.4 (ver el docstring de cada par abajo).
EXPECTED_TRANSITIONS: dict[tuple[SecurityState, SecurityState], frozenset[str]] = {
    (N, SU): frozenset({"R-003"}),
    # AMBIGÜEDAD S3-03: R-004 desde NORMAL (queda evidencia vigente tras R-008/R-009).
    (N, AL): frozenset({"R-002", "R-004", "R-005"}),
    (N, IN): frozenset({"R-001"}),
    (N, RE): frozenset(),
    (SU, N): frozenset({"R-006"}),
    (SU, AL): frozenset({"R-002", "R-004", "R-005"}),
    (SU, IN): frozenset({"R-001"}),
    (SU, RE): frozenset(),
    (AL, N): frozenset(),
    (AL, SU): frozenset(),
    (AL, IN): frozenset({"R-001"}),
    (AL, RE): frozenset({"R-007"}),
    (IN, N): frozenset(),
    (IN, SU): frozenset(),
    (IN, AL): frozenset(),
    (IN, RE): frozenset({"R-007"}),
    (RE, N): frozenset({"R-008", "R-009"}),
    (RE, SU): frozenset(),
    (RE, AL): frozenset({"R-002", "R-004", "R-005"}),
    (RE, IN): frozenset({"R-001"}),
}

CONFIG_TABLE: dict[str, tuple[int, int, int]] = {
    "evidence_window_s": (600, 60, 3600),
    "identity_failed_threshold": (3, 2, 20),
    "driver_session_s": (28800, 60, 43200),
    "recovery_timeout_s": (1800, 300, 86400),
    "door_stuck_after_s": (120, 30, 3600),
    "maintenance_max_s": (43200, 60, 43200),
}


# ---------------------------------------------------------------------------
# RULES y Rule
# ---------------------------------------------------------------------------


def test_rules_are_exactly_the_table_of_version_1() -> None:
    assert set(RULES) == set(EXPECTED_RULES)


@pytest.mark.parametrize("rule_id", sorted(EXPECTED_RULES))
def test_each_rule_is_versioned_and_has_its_dimension(rule_id: str) -> None:
    rule = RULES[rule_id]
    assert isinstance(rule, Rule)
    assert rule.rule_id == rule_id
    assert re.fullmatch(r"R-[0-9]{3}", rule.rule_id)
    assert isinstance(rule.version, int)
    assert not isinstance(rule.version, bool)
    assert rule.version == 1
    assert rule.dimension == EXPECTED_RULES[rule_id]
    assert isinstance(rule.summary, str)
    assert rule.summary.strip()


def test_rule_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        RULES["R-001"].version = 2  # type: ignore[misc]


def test_rule_ids_match_the_schema_pattern(spec: SimpleNamespace) -> None:
    pattern = re.compile(spec.event_schema["$defs"]["rule_id"]["pattern"])
    assert all(pattern.fullmatch(rule_id) for rule_id in RULES)


# ---------------------------------------------------------------------------
# EVIDENCE_TYPES: lista cerrada (ADR-0010 regla 2)
# ---------------------------------------------------------------------------


def test_evidence_types_is_the_closed_list() -> None:
    assert isinstance(EVIDENCE_TYPES, frozenset)
    assert (
        frozenset(
            {
                "door.opened",
                "tamper.detected",
                "power.main_lost",
                "identity.failed",
                "panic.pressed",
            }
        )
        == EVIDENCE_TYPES
    )


def test_no_connectivity_type_is_evidence(spec: SimpleNamespace) -> None:
    assert not {t for t in spec.event_types if t.startswith("connectivity.")} & EVIDENCE_TYPES
    assert "camera.person_detected" not in EVIDENCE_TYPES
    assert "device.heartbeat" not in EVIDENCE_TYPES
    assert "device.sensor_fault" not in EVIDENCE_TYPES


# ---------------------------------------------------------------------------
# RuleConfig: defectos, tipos y límites duros
# ---------------------------------------------------------------------------


def test_rule_config_fields_are_exactly_the_documented_ones() -> None:
    """Límite estructural: no hay campo para desactivar R-001 ni para agregar evidencia."""
    assert {f.name for f in dataclasses.fields(RuleConfig)} == set(CONFIG_TABLE)


def test_defaults_and_default_config() -> None:
    config = RuleConfig()
    for name, (default, _, _) in CONFIG_TABLE.items():
        assert getattr(config, name) == default
    assert config == DEFAULT_CONFIG
    assert isinstance(DEFAULT_CONFIG, RuleConfig)


def test_rule_config_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_CONFIG.evidence_window_s = 1  # type: ignore[misc]


@pytest.mark.parametrize("name", sorted(CONFIG_TABLE))
def test_hard_limits_are_inclusive(name: str) -> None:
    _, low, high = CONFIG_TABLE[name]
    assert getattr(RuleConfig(**{name: low}), name) == low
    assert getattr(RuleConfig(**{name: high}), name) == high


@pytest.mark.parametrize("name", sorted(CONFIG_TABLE))
@pytest.mark.parametrize("side", ["below", "above", "zero", "negative", "huge"])
def test_values_outside_the_hard_limits_are_value_error(name: str, side: str) -> None:
    _, low, high = CONFIG_TABLE[name]
    value = {"below": low - 1, "above": high + 1, "zero": 0, "negative": -1, "huge": 2**63}[side]
    with pytest.raises(ValueError, match=name):
        RuleConfig(**{name: value})


@pytest.mark.parametrize("name", sorted(CONFIG_TABLE))
@pytest.mark.parametrize("value", [True, False, 600.0, "600", None], ids=repr)
def test_non_int_values_are_type_error(name: str, value: object) -> None:
    """`bool` no vale aunque sea `int` en Python; tampoco `float`, `str` ni `None`.

    AMBIGÜEDAD S3-04: el plan solo nombra `bool`; se fija `TypeError` para cualquier
    valor que no sea `int` (incluido `600.0`).
    """
    with pytest.raises(TypeError):
        RuleConfig(**{name: value})


def test_maintenance_cannot_exceed_twelve_hours() -> None:
    """ADR-0010 regla 7: ninguna ventana de mantenimiento dura más de 12 horas."""
    with pytest.raises(ValueError, match="maintenance_max_s"):
        RuleConfig(maintenance_max_s=12 * 3600 + 1)


# ---------------------------------------------------------------------------
# SECURITY_TRANSITIONS: la tabla
# ---------------------------------------------------------------------------


def test_security_transitions_cover_the_twenty_distinct_pairs() -> None:
    pairs = {(a, b) for a in SecurityState for b in SecurityState if a != b}
    assert len(pairs) == 20
    assert set(SECURITY_TRANSITIONS) == pairs


def test_security_transitions_values_are_frozensets_of_security_rules() -> None:
    security_rules = {r for r, d in EXPECTED_RULES.items() if d == Dimension.security}
    for pair, allowed in SECURITY_TRANSITIONS.items():
        assert isinstance(allowed, frozenset), pair
        assert allowed <= security_rules, pair


@pytest.mark.parametrize(
    "pair", sorted(EXPECTED_TRANSITIONS, key=lambda p: (p[0].value, p[1].value)), ids=str
)
def test_security_transitions_table_is_exact(pair: tuple[SecurityState, SecurityState]) -> None:
    assert SECURITY_TRANSITIONS[pair] == EXPECTED_TRANSITIONS[pair]


def test_forbidden_transitions_are_the_documented_ones() -> None:
    forbidden = {p for p, rules in SECURITY_TRANSITIONS.items() if not rules}
    assert forbidden == {
        (N, RE),
        (SU, RE),
        (AL, N),
        (AL, SU),
        (IN, N),
        (IN, SU),
        (IN, AL),
        (RE, SU),
    }


# ---------------------------------------------------------------------------
# SECURITY_TRANSITIONS contra el reducer: un testigo por (par, regla)
# ---------------------------------------------------------------------------
#
# Cada testigo devuelve (estado inicial, eventos, config). El último evento produce la
# transición; se comprueba que el reducer la emite con esa regla y que la tabla la permite.

Witness = Callable[[SimpleNamespace], tuple[Any, list[Any], Any]]


def _panic_incident(rk: SimpleNamespace, events: list[Any], start: Any) -> Any:
    _, steps = rk.run(events, start)
    (incident,) = rk.opened(steps)
    return incident.incident_id


def _w_n_su_r003(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    return rk.initial(), [feed.ev("tamper.detected", 10)], None


def _w_n_al_r002(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    return rk.initial(parked=True), [feed.ev("door.opened", 10)], None


def _w_n_al_r005(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    return rk.initial(parked=True), [feed.ev("power.main_lost", 10)], None


def _w_n_al_r004(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    """NORMAL con una evidencia vigente (llegó sola en RECOVERY) y otra nueva → ALERT.

    AMBIGÜEDAD S3-03: se fija que R-008 deja NORMAL sin aplicar R-003 sobre la evidencia
    vigente, y que la segunda evidencia dispara R-004 desde NORMAL.
    """
    feed = rk.feed()
    start = rk.initial(driver=True)
    events = [feed.ev("tamper.detected", 0, sensor_id="tamper-a")]
    events.append(feed.ev("tamper.detected", 10, sensor_id="tamper-b"))
    _, steps = rk.run(events, start)
    (incident,) = rk.opened(steps)
    events.append(feed.close(20, incident.incident_id))
    events.append(feed.ev("tamper.detected", 700, sensor_id="tamper-c"))
    events.append(feed.close(710, incident.incident_id))
    events.append(feed.ev("power.main_lost", 720))
    return start, events, None


def _w_n_in_r001(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    return rk.initial(), [feed.ev("panic.pressed", 10)], None


def _w_su_n_r006(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    return rk.initial(), [feed.ev("tamper.detected", 10), feed.ev("ignition.changed", 700)], None


def _w_su_in_r001(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    return rk.initial(), [feed.ev("tamper.detected", 10), feed.ev("panic.pressed", 20)], None


def _w_su_al_r004(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    events = [
        feed.ev("tamper.detected", 10, sensor_id="tamper-a"),
        feed.ev("tamper.detected", 20, sensor_id="tamper-b"),
    ]
    return rk.initial(), events, None


def _w_al_in_r001(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    events = [feed.ev("door.opened", 10), feed.ev("panic.pressed", 20)]
    return rk.initial(parked=True), events, None


def _w_al_re_r007(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    start = rk.initial(parked=True)
    events = [feed.ev("door.opened", 10)]
    _, steps = rk.run(events, start)
    (incident,) = rk.opened(steps)
    events.append(feed.close(20, incident.incident_id))
    return start, events, None


def _w_in_re_r007(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    start = rk.initial()
    events = [feed.ev("panic.pressed", 10)]
    events.append(feed.close(20, _panic_incident(rk, events, start)))
    return start, events, None


def _w_re_n_r008(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    start = rk.initial()
    events = [feed.ev("panic.pressed", 10)]
    incident_id = _panic_incident(rk, events, start)
    events += [feed.close(20, incident_id), feed.close(30, incident_id)]
    return start, events, None


def _w_re_n_r009(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    feed = rk.feed()
    start = rk.initial()
    events = [feed.ev("panic.pressed", 10)]
    events += [feed.close(20, _panic_incident(rk, events, start))]
    events.append(feed.ev("ignition.changed", 20 + 1800 + 1))
    return start, events, None


def _recovery_after_panic(rk: SimpleNamespace, start: Any) -> tuple[Any, list[Any]]:
    feed = rk.feed()
    events = [feed.ev("panic.pressed", 0)]
    events.append(feed.close(10, _panic_incident(rk, events, start)))
    return feed, events


def _w_re_al_r002(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    start = rk.initial(parked=True)
    feed, events = _recovery_after_panic(rk, start)
    events.append(feed.ev("door.opened", 700))
    return start, events, None


def _w_re_al_r005(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    start = rk.initial(parked=True)
    feed, events = _recovery_after_panic(rk, start)
    events.append(feed.ev("power.main_lost", 700))
    return start, events, None


def _w_re_al_r004(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    start = rk.initial(driver=True)
    feed, events = _recovery_after_panic(rk, start)
    events.append(feed.ev("tamper.detected", 700, sensor_id="tamper-a"))
    events.append(feed.ev("tamper.detected", 710, sensor_id="tamper-b"))
    return start, events, None


def _w_re_in_r001(rk: SimpleNamespace) -> tuple[Any, list[Any], Any]:
    start = rk.initial()
    feed, events = _recovery_after_panic(rk, start)
    # Después de la ventana del primer pánico: no hay segunda evidencia (sin R-004).
    events.append(feed.ev("panic.pressed", 700, input_id="panic-sleeper"))
    return start, events, None


WITNESSES: dict[tuple[SecurityState, SecurityState, str], Witness] = {
    (N, SU, "R-003"): _w_n_su_r003,
    (N, AL, "R-002"): _w_n_al_r002,
    (N, AL, "R-004"): _w_n_al_r004,
    (N, AL, "R-005"): _w_n_al_r005,
    (N, IN, "R-001"): _w_n_in_r001,
    (SU, N, "R-006"): _w_su_n_r006,
    (SU, AL, "R-004"): _w_su_al_r004,
    (SU, IN, "R-001"): _w_su_in_r001,
    (AL, IN, "R-001"): _w_al_in_r001,
    (AL, RE, "R-007"): _w_al_re_r007,
    (IN, RE, "R-007"): _w_in_re_r007,
    (RE, N, "R-008"): _w_re_n_r008,
    (RE, N, "R-009"): _w_re_n_r009,
    (RE, AL, "R-002"): _w_re_al_r002,
    (RE, AL, "R-004"): _w_re_al_r004,
    (RE, AL, "R-005"): _w_re_al_r005,
    (RE, IN, "R-001"): _w_re_in_r001,
}


def test_every_allowed_pair_and_rule_has_a_witness_or_is_marked_ambiguous() -> None:
    """SUSPICIOUS → ALERT por R-002 y por R-005 no tiene testigo sin ambigüedad.

    AMBIGÜEDAD S3-05: desde SUSPICIOUS hay siempre una evidencia vigente, así que una
    puerta desatendida o un corte desatendido también son la segunda evidencia (R-004).
    No se dice qué regla gana ni si se abren dos incidentes. Ver
    `test_suspicious_to_alert_by_door_or_power_uses_an_allowed_rule`.
    """
    allowed = {(a, b, r) for (a, b), rules in EXPECTED_TRANSITIONS.items() for r in rules}
    assert allowed - set(WITNESSES) == {(SU, AL, "R-002"), (SU, AL, "R-005")}


@pytest.mark.parametrize(
    "key", list(WITNESSES), ids=[f"{a.value}-{b.value}-{r}" for a, b, r in WITNESSES]
)
def test_witness_produces_the_transition_with_its_rule(
    rk: SimpleNamespace, key: tuple[SecurityState, SecurityState, str]
) -> None:
    """AMBIGÜEDAD S3-06: se fija que un evento produce como mucho una transición de
    seguridad propia (paso 3 de `reduce`); R-001 lleva directo a INCIDENT y R-002/R-005
    directo a ALERT, sin pasar por SUSPICIOUS."""
    source, target, rule_id = key
    start, events, config = WITNESSES[key](rk)
    final, steps = rk.run(events, start, config)
    last = [
        d
        for d in steps[-1].decisions
        if isinstance(d, rk.reducer.StateChanged) and d.dimension == Dimension.security
    ]
    assert [(d.from_state, d.to_state, d.rule_id) for d in last] == [(source, target, rule_id)]
    assert last[0].rule_version == RULES[rule_id].version
    assert final.security == target
    assert rule_id in SECURITY_TRANSITIONS[(source, target)]


@pytest.mark.parametrize("event_type", ["door.opened", "power.main_lost"])
def test_suspicious_to_alert_by_door_or_power_uses_an_allowed_rule(
    rk: SimpleNamespace, event_type: str
) -> None:
    """Ver AMBIGÜEDAD S3-05: se exige la transición y una regla permitida, no cuál."""
    feed = rk.feed()
    start = rk.initial(parked=True)
    events = [feed.ev("tamper.detected", 10), feed.ev(event_type, 20)]
    final, steps = rk.run(events, start)
    assert steps[0].state.security == SU
    assert final.security == AL
    (change,) = [c for c in rk.changes(steps[1:]) if c[0] == Dimension.security]
    assert change[1:3] == (SU, AL)
    assert change[3] in SECURITY_TRANSITIONS[(SU, AL)]
