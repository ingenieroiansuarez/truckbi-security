"""Especificación del runner con la proyección viva (Sprint 3, PR B).

Fuente: SPRINT-03-PLAN §6.7: la entrega pasa por `LiveProjection` (después de cada lote
persistido, `catch_up`; en el reloj virtual, `tick` en cada instante de un plazo pendiente);
el replay reduce `reduction_stream(store)` en un store nuevo; `RunReport` agrega
`live_state_hash` y `live_health`; `deterministic` exige además `live_state_hash` igual a
los `state_hashes` de replay; S11 y S12 con el estado vivo igual al de replay; L4. También
ESCENARIOS §2 (S11, S12) y §4.5 (evaluación de `expect`).

Las ambigüedades se marcan con `AMBIGÜEDAD S3B-NN` (lista en el informe del especificador).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import copy
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import validate_scenario
from guardian_edge.runner import EPOCH, run_scenario

pytestmark = pytest.mark.spec

S03 = "S03_unauthorized_entry_parked.json"


def _load(spec: SimpleNamespace, name: str) -> dict[str, Any]:
    data: dict[str, Any] = spec.load_json(spec.scenarios_dir / name)
    return data


def _run(data: dict[str, Any], replays: int = 3) -> Any:
    return run_scenario(validate_scenario(copy.deepcopy(data)), replays=replays)


def _suspicious_then_quiet(spec: SimpleNamespace) -> dict[str, Any]:
    """Un tamper a t=10 (SUSPICIOUS) y nada hasta t=2000: el plazo de R-006 vence a t=610."""
    data = _load(spec, S03)
    data["id"] = "S03"
    data["context"] = {"parked": True, "maintenance_window": False, "driver_authenticated": True}
    data["events"] = [
        {
            "at_seconds": 10,
            "event_type": "tamper.detected",
            "payload": {"sensor_id": "enclosure-1", "kind": "enclosure_open"},
        },
        {"at_seconds": 2000, "event_type": "ignition.changed", "payload": {"ignition_on": True}},
    ]
    data["expect"] = {
        "final": {"security": "NORMAL"},
        "security_never": ["ALERT", "INCIDENT", "RECOVERY"],
        "transitions": [
            {"at_seconds": 10, "dimension": "security", "to": "SUSPICIOUS"},
            {"dimension": "security", "to": "NORMAL"},
        ],
        "incidents": {"count": 0},
        "vehicle_actuator_commands": 0,
    }
    return data


# ---------------------------------------------------------------------------
# RunReport: estado vivo
# ---------------------------------------------------------------------------


def test_report_has_live_state_hash_and_health(spec: SimpleNamespace) -> None:
    from guardian_domain.state import HealthState, state_hash

    report = _run(_load(spec, S03))
    assert isinstance(report.live_state_hash, str)
    assert len(report.live_state_hash) == 64
    assert report.live_state_hash == report.state_hashes[0]
    assert report.live_state_hash == state_hash(report.final_state)
    assert isinstance(report.live_health, HealthState)
    assert report.live_health == HealthState.HEALTHY
    assert report.deterministic is True
    assert report.passed is True


def test_every_scenario_has_live_state_equal_to_replay(
    spec: SimpleNamespace, scenario_path: Path
) -> None:
    report = run_scenario(validate_scenario(spec.load_json(scenario_path)), replays=3)
    assert len(set(report.state_hashes)) == 1, scenario_path.name
    assert report.live_state_hash == report.state_hashes[0], scenario_path.name
    assert report.deterministic is True, scenario_path.name
    assert report.passed is True, [(e.name, e.detail) for e in report.expectations if not e.ok]


@pytest.mark.parametrize(
    "name",
    ["S11_duplicated_and_out_of_order_events.json", "S12_crash_during_sqlite_write.json"],
)
def test_s11_and_s12_live_state_equals_replay(spec: SimpleNamespace, name: str) -> None:
    """ESCENARIOS §2: S11 y S12, además, estado vivo igual al de replay (L4 en S12)."""
    report = _run(_load(spec, name))
    assert report.deterministic is True
    assert report.live_state_hash == report.state_hashes[0]
    assert report.journal_checks.ok is True
    assert report.journal_checks.lost == 0
    assert report.journal_checks.duplicated == 0
    assert report.passed is True


def test_live_health_reports_the_store_signals(spec: SimpleNamespace) -> None:
    """`live_health` es la salud del edge (la peor entre reducer y store); en un escenario
    sin fallas de store coincide con la del estado final."""
    report = _run(_load(spec, "S10_door_sensor_stuck_open.json"))
    assert report.live_health == report.final_state.health


# ---------------------------------------------------------------------------
# tick en el reloj virtual
# ---------------------------------------------------------------------------


def test_runner_ticks_at_the_pending_deadline(spec: SimpleNamespace) -> None:
    """SPRINT-03-PLAN §6.7 (b3cd985): un tic sale en el plazo exacto, no en el evento
    siguiente, con la identidad del edge (`sim-edge-01`). La transición que causa lleva el
    instante del tic (antes S3B-21 aceptaba también `None`)."""
    from guardian_domain.reducer import StateChanged

    report = _run(_suspicious_then_quiet(spec))
    assert report.passed is True, [(e.name, e.detail) for e in report.expectations if not e.ok]
    assert report.deterministic is True
    (r006,) = [d for d in report.decisions if isinstance(d, StateChanged) and d.rule_id == "R-006"]
    (cause,) = r006.cause_event_ids
    ticks = {e.event_id: e for e in report.journal if e.event_type == "clock.tick"}
    assert cause in ticks, "R-006 lo causa el tick del plazo, no el evento de t=2000"
    tick = ticks[cause]
    assert tick.source == "edge"
    assert tick.device_id == spec.journal_edge_device
    due = EPOCH + timedelta(seconds=610)
    assert tick.occurred_at == tick.payload["due_at"]
    assert tick.payload["due_at"] == due.strftime("%Y-%m-%dT%H:%M:%SZ")
    (record,) = [t for t in report.transitions if t.rule_id == "R-006"]
    assert record.at_seconds == 610
    assert record.cause_event_ids == (cause,)


def test_runner_writes_no_tick_after_the_last_event(spec: SimpleNamespace) -> None:
    """§6.7: después del último evento del escenario no se escriben tics. Un tamper como
    último evento deja un plazo de R-006 pendiente que no se tica."""
    data = _suspicious_then_quiet(spec)
    data["events"] = data["events"][:1]
    data["expect"] = {
        "final": {"security": "SUSPICIOUS"},
        "security_never": ["ALERT", "INCIDENT", "RECOVERY"],
        "transitions": [{"at_seconds": 10, "dimension": "security", "to": "SUSPICIOUS"}],
        "incidents": {"count": 0},
        "vehicle_actuator_commands": 0,
    }
    report = _run(data)
    assert report.passed is True, [(e.name, e.detail) for e in report.expectations if not e.ok]
    assert [e for e in report.journal if e.event_type == "clock.tick"] == []


def test_runner_writes_no_tick_without_a_deadline(spec: SimpleNamespace) -> None:
    report = _run(_load(spec, S03))
    assert [e for e in report.journal if e.event_type == "clock.tick"] == []


def test_runner_journal_has_the_derived_events(spec: SimpleNamespace) -> None:
    """§6.7 (b3cd985, resuelve S3B-22): `RunReport.journal` es el journal reproducido
    completo, con los derivados que escribió la proyección; se fija que el de S03 tiene su
    `security.state_changed` (R-002) y su `incident.created`."""
    report = _run(_load(spec, S03))
    types = [e.event_type for e in report.journal]
    assert types.count("security.state_changed") == 1
    assert types.count("incident.created") == 1
    created = next(e for e in report.journal if e.event_type == "incident.created")
    (incident,) = report.incidents
    assert created.payload["incident_id"] == str(incident.incident_id)


def test_runner_replays_give_the_same_journal(spec: SimpleNamespace) -> None:
    report = _run(_suspicious_then_quiet(spec))
    assert len(set(report.journal_hashes)) == 1
    assert len(set(report.state_hashes)) == 1


def test_s10_stuck_door_is_detected_by_a_tick(spec: SimpleNamespace) -> None:
    """S10: la puerta abierta a t=10 en marcha se pega al plazo (t=130), sin esperar al
    evento de t=140 (§6.7; el archivo S10 se actualizó a `at_seconds: 130`)."""
    from guardian_domain.reducer import SensorFaultDetected

    report = _run(_load(spec, "S10_door_sensor_stuck_open.json"))
    (fault,) = [d for d in report.decisions if isinstance(d, SensorFaultDetected)]
    (cause,) = fault.cause_event_ids
    ticks = {e.event_id for e in report.journal if e.event_type == "clock.tick"}
    assert cause in ticks
    (tick,) = [e for e in report.journal if e.event_id == cause]
    assert tick.occurred_at == "2026-01-01T00:02:10Z"
    (record,) = [t for t in report.transitions if t.dimension == "health"]
    assert record.at_seconds == 130
