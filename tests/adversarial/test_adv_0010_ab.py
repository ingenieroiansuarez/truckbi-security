"""Pruebas adversariales del PR #10 (Sprint 3, PR A), enfoques A, B y H.

Cada test describe el comportamiento que exige la documentación citada y falla contra la
implementación revisada. Están marcados ``xfail(strict=True)`` para que la suite siga en
verde mientras el hallazgo esté abierto y avise (XPASS -> falla) cuando se corrija.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from guardian_domain.reducer import (
    IncidentOpened,
    InputEvent,
    StateChanged,
    fold,
    reduce,
)
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
    SensorStatus,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
OPERATOR_SESSION = "00000000-0000-4000-8000-0000000000aa"


def _uid(n: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{n:012d}")


class _Seq:
    def __init__(self) -> None:
        self.n = 0

    def ev(self, at: float, event_type: str, payload: dict) -> InputEvent:
        self.n += 1
        return InputEvent(
            event_id=_uid(self.n),
            event_type=event_type,
            sequence=self.n,
            occurred_at=T0 + timedelta(seconds=at),
            source="simulation" if not event_type.startswith(("incident", "identity")) else "edge",
            payload=payload,
        )


def _initial(*, parked: bool, driver: bool = False) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=parked, maintenance_window=False, driver_authenticated=driver),
        at=T0,
    )


def _tamper(seq: _Seq, at: float, sensor: str) -> InputEvent:
    return seq.ev(at, "tamper.detected", {"sensor_id": sensor, "kind": "enclosure_open"})


def _close(seq: _Seq, at: float, incident_id: UUID) -> InputEvent:
    return seq.ev(
        at,
        "incident.action",
        {
            "incident_id": str(incident_id),
            "action": "close",
            "actor_kind": "operator",
            "actor_ref": "op-sim-1",
            "session_id": OPERATOR_SESSION,
            "channel": "remote_signed",
        },
    )


def _security_path(steps) -> list[str]:
    return [
        d.to_state
        for s in steps
        for d in s.decisions
        if isinstance(d, StateChanged) and d.dimension == "security"
    ]


# --------------------------------------------------------------------- ADV-0010-01
def test_adv01_single_repeat_evidence_in_recovery_does_not_reopen() -> None:
    """SPRINT-03-PLAN §4.4: 'En RECOVERY, una evidencia sola reinicia el plazo y no cambia
    el estado'. Tamper (s1) + tamper (s2) -> ALERT (R-004). El operador cierra -> RECOVERY.
    Una sola lectura repetida del MISMO sensor s1 no es evidencia nueva independiente,
    pero las evidencias de antes del cierre siguen vigentes y R-004 abre otro incidente."""
    seq = _Seq()
    s = _initial(parked=False, driver=True)
    s, _steps = fold(s, [_tamper(seq, 0, "s1"), _tamper(seq, 10, "s2")])
    assert s.security is SecurityState.ALERT
    (incident,) = s.incidents
    s, _ = fold(s, [_close(seq, 20, incident.incident_id)])
    assert s.security is SecurityState.RECOVERY
    step = reduce(s, _tamper(seq, 30, "s1"))
    assert step.state.security is SecurityState.RECOVERY, _security_path([step])
    assert not any(isinstance(d, IncidentOpened) for d in step.decisions)


# --------------------------------------------------------------------- ADV-0010-02
def test_adv02_initial_context_driving_detects_stuck_door() -> None:
    """ESCENARIOS §1 / SPRINT-03-PLAN §4.4: 'estacionado' sale del último motion.changed
    'o context.parked'. Con context.parked = false el vehículo está en marcha desde el
    inicio, pero R-040 no cuenta el tiempo hasta que llega un motion.changed."""
    seq = _Seq()
    s = _initial(parked=False)
    s, _steps = fold(
        s,
        [
            seq.ev(10, "door.opened", {"door": "sleeper", "sensor_id": "door-1"}),
            seq.ev(600, "ignition.changed", {"ignition_on": True}),
        ],
    )
    assert s.sensor("door-1") is SensorStatus.STUCK
    assert s.health is HealthState.DEGRADED


def test_adv02_unreliable_stuck_door_reading_counts_after_parking() -> None:
    """ADR-0010 regla 4: lecturas de un sensor en falla no cuentan. Como R-040 no
    detectó el STUCK (ADV-0010-02), al estacionar la relectura del sensor pegado abre
    un incidente unauthorized_entry (falsa alarma)."""
    seq = _Seq()
    s = _initial(parked=False)
    s, steps = fold(
        s,
        [
            seq.ev(10, "door.opened", {"door": "sleeper", "sensor_id": "door-1"}),
            seq.ev(600, "motion.changed", {"moving": False, "speed_kph": 0}),
            seq.ev(700, "door.opened", {"door": "sleeper", "sensor_id": "door-1"}),
        ],
    )
    assert s.security is SecurityState.NORMAL, _security_path(steps)
    assert s.incidents == ()


# --------------------------------------------------------------------- ADV-0010-03
def test_adv03_aggregated_tamper_from_two_sensors_is_two_evidences() -> None:
    """ADR-0010 regla 2 / §4.4: la clave de tamper es ('tamper', sensor_id). Un resumen
    agregado (aggregate_tamper, schema 1.1) trae ``sensor_ids`` con varios sensores, pero
    el reducer solo usa ``payload.sensor_id``: los demás sensores del resumen no cuentan
    como evidencia. Impacto acotado: el primer evento de cada sensor entra uno a uno
    (ADV-0005-55), así que solo afecta cuando esa primera evidencia ya venció."""
    seq = _Seq()
    s = _initial(parked=False, driver=True)
    agg = {
        "count": 40,
        "first_occurred_at": "2026-01-01T00:00:00Z",
        "last_occurred_at": "2026-01-01T00:01:00Z",
        "window_started_at": "2026-01-01T00:00:00Z",
        "window_s": 60,
        "sensor_ids": ["s1", "s2"],
        "other_sensor_events": 0,
    }
    s, steps = fold(
        s,
        [
            seq.ev(
                60,
                "tamper.detected",
                {"sensor_id": "s1", "kind": "enclosure_open", "aggregate": agg},
            )
        ],
    )
    assert s.security is SecurityState.ALERT, _security_path(steps)


# --------------------------------------------------------------------- ADV-0010-04
def test_adv04_tamper_from_stuck_sensor_does_not_count() -> None:
    """SPRINT-03-PLAN §4.4: 'No cuentan nunca: ... ni lecturas de un sensor STUCK'.
    _tamper solo excluye camera_occluded de un sensor MISSING."""
    seq = _Seq()
    s = _initial(parked=False)
    s, _ = fold(
        s,
        [
            seq.ev(0, "motion.changed", {"moving": True, "speed_kph": 50}),
            seq.ev(1, "door.opened", {"door": "cargo", "sensor_id": "x-1"}),
            seq.ev(200, "motion.changed", {"moving": True, "speed_kph": 50}),
        ],
    )
    assert s.sensor("x-1") is SensorStatus.STUCK
    step = reduce(s, seq.ev(210, "tamper.detected", {"sensor_id": "x-1", "kind": "other"}))
    assert step.state.security is SecurityState.NORMAL


# --------------------------------------------------------------------- ADV-0010-05
@pytest.mark.xfail(strict=True, reason="ADV-0010-05: el latido no es tic del reducer")
def test_adv05_heartbeat_advances_rule_clock() -> None:
    """ADR-0016 decisión 2 y SPRINT-03-PLAN §2: 'En el edge vivo los latidos harán de tic;
    en replay el resultado es el mismo porque los latidos están en el journal'. Pero
    reduce() devuelve el estado intacto para device.heartbeat: un SUSPICIOUS sin evidencia
    vigente nunca vuelve a NORMAL por latidos, en vivo ni en replay."""
    seq = _Seq()
    s = _initial(parked=False, driver=True)
    s, _ = fold(s, [_tamper(seq, 0, "s1")])
    assert s.security is SecurityState.SUSPICIOUS
    hb = seq.ev(
        5000,
        "device.heartbeat",
        {
            "uptime_s": 5000,
            "security_state": "SUSPICIOUS",
            "connectivity_state": "ONLINE",
            "power_state": "MAIN",
            "health_state": "HEALTHY",
            "config_version": 0,
            "outbox_backlog": 0,
        },
    )
    step = reduce(s, hb)
    assert step.state.security is SecurityState.NORMAL


# --------------------------------------------------------------------- ADV-0010-06
@pytest.mark.xfail(strict=True, reason="ADV-0010-06: security_never no ve estados intermedios")
def test_adv06_security_never_sees_intra_step_states() -> None:
    """SPRINT-03-PLAN §4.5: 'security_never: la seguridad nunca tomó esos valores'. El
    runner (run_scenario) arma ``seen`` con el estado inicial y el estado al FINAL de
    cada paso. Un paso con dos transiciones (RECOVERY -> NORMAL por R-009 y NORMAL ->
    INCIDENT por R-001) pasa por NORMAL sin que security_never lo registre."""
    from guardian_edge import runner as runner_mod

    seq = _Seq()
    s = _initial(parked=False, driver=True)
    s, steps1 = fold(s, [seq.ev(0, "panic.pressed", {"input_id": "p1", "mode": "silent"})])
    (inc,) = s.incidents
    s, steps2 = fold(s, [_close(seq, 10, inc.incident_id)])
    assert s.security is SecurityState.RECOVERY
    s, steps3 = fold(s, [seq.ev(1900, "panic.pressed", {"input_id": "p1", "mode": "silent"})])
    steps = (*steps1, *steps2, *steps3)
    path = [str(x) for x in _security_path(steps)]
    assert path == ["INCIDENT", "RECOVERY", "NORMAL", "INCIDENT"]
    # Mismo cálculo que run_scenario, sin el estado inicial (NORMAL) para aislar el paso.
    seen = tuple(str(st.state.security) for st in steps)
    fake = type("S", (), {})()
    fake.expect = {
        "final": {"security": "INCIDENT"},
        "security_never": ["NORMAL"],
        "incidents": {"count": 2},
        "vehicle_actuator_commands": 0,
    }
    results = runner_mod._expectations(fake, seen, s, (), ())
    never = next(r for r in results if r.name == "security_never")
    assert not never.ok, (path, seen)


# --------------------------------------------------------------------- ADV-0010-07
def test_adv07_new_evidence_during_incident_is_attached_or_opens() -> None:
    """SPRINT-03-PLAN §4.4: 'En ALERT e INCIDENT la evidencia nueva se agrega como fuente
    del incidente abierto de su clase (o abre uno de otra clase)'. Pánico en t=0
    (INCIDENT). En t=700 (la evidencia del pánico ya venció) se corta un cable: el tamper
    no se agrega a ningún incidente ni abre uno; no hay ninguna decisión."""
    seq = _Seq()
    s = _initial(parked=False, driver=True)
    s, _ = fold(s, [seq.ev(0, "panic.pressed", {"input_id": "p1", "mode": "silent"})])
    assert s.security is SecurityState.INCIDENT
    step = reduce(s, seq.ev(700, "tamper.detected", {"sensor_id": "s1", "kind": "wire_cut"}))
    assert step.decisions, "el tamper durante el incidente no produjo ninguna decisión"


# --------------------------------------------------------------------- ADV-0010-08
@pytest.mark.xfail(strict=True, reason="ADV-0010-08: attempt_count se ignora")
def test_adv08_identity_failed_attempt_count_is_used() -> None:
    """ADR-0010 regla 2: 'identity.failed repetido (umbral configurable)'. El payload
    trae ``attempt_count`` obligatorio (1..1e6), pero el reducer cuenta 1 por evento
    sin aggregate: un único evento con attempt_count=5 y reason=locked_out (el propio
    edge bloqueó la credencial) no llega al umbral de 3."""
    seq = _Seq()
    s = _initial(parked=True)
    step = reduce(
        s,
        seq.ev(
            10,
            "identity.failed",
            {"method": "nfc_pin", "reason": "locked_out", "attempt_count": 5},
        ),
    )
    assert step.state.security is SecurityState.SUSPICIOUS


# --------------------------------------------------------------------- ADV-0010-09
def test_adv09_state_bounded_with_many_door_sensors() -> None:
    """ADR-0016 decisión 4: 'el estado está acotado (un replay de 1 millón de eventos no
    crece en memoria)'. ``doors_open`` y ``sensors`` crecen con cada sensor_id distinto,
    sin tope, y cada reduce recorre la tupla entera (costo cuadrático: ~19 s para 8000
    aperturas en este entorno)."""
    seq = _Seq()
    s = _initial(parked=False, driver=True)
    s = reduce(s, seq.ev(0, "motion.changed", {"moving": True, "speed_kph": 50})).state
    for i in range(600):
        s = reduce(
            s, seq.ev(1 + i * 0.01, "door.opened", {"door": "other", "sensor_id": f"d-{i}"})
        ).state
    s = reduce(s, seq.ev(400, "motion.changed", {"moving": True, "speed_kph": 50})).state
    assert len(s.doors_open) <= 256, len(s.doors_open)
    assert len(s.sensors) <= 256, len(s.sensors)


# --------------------------------------------------------------------- ADV-0010-10
def test_adv10_adr0016_matches_closed_incident_rejection() -> None:
    """ADR-0016 decisión 4 dice que una acción sobre un incidente cerrado es
    ``unknown_incident``; SPRINT-03-PLAN §4.4 y el reducer dan ``incident_not_open``
    (últimos 64 cerrados, CLOSED_LIMIT)."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    adr = (root / "docs/arquitectura/adr/0016-reglas-v1-y-tiempo-del-reducer.md").read_text(
        encoding="utf-8"
    )
    assert "una acción sobre un incidente cerrado es `unknown_incident`" not in adr


# --------------------------------------------------------------------- ADV-0010-11
@pytest.mark.xfail(strict=True, reason="ADV-0010-11: la constante del schema se da por cumplida")
def test_adv11_actuator_count_is_never_reported_as_passed() -> None:
    """ESCENARIOS §1: 'outbox_count y el conteo instrumentado de comandos de actuación
    quedan pendientes hasta el Sprint 4 y nunca se dan por cumplidos'. El runner emite un
    ExpectationResult ok=True para cada clave const del schema (comparación tautológica:
    el schema ya obliga a ese valor), y la CLI imprime 'ok'."""
    from pathlib import Path

    from guardian_contracts import EXPECT_CONSTANTS, load_scenario
    from guardian_edge.runner import run_scenario

    root = Path(__file__).resolve().parents[2]
    report = run_scenario(load_scenario(root / "scenarios/S01_normal_driving.json"), replays=1)
    given_as_ok = [e.name for e in report.expectations if e.name in EXPECT_CONSTANTS and e.ok]
    assert given_as_ok == []
