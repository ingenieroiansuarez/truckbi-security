"""E2E de especificación de los escenarios del Sprint 3 con sus expectativas de estado.

Fuente: ESCENARIOS §2 (S01 a S07, S10, S11, S12, S21), SPRINT-03-PLAN §4.5 (evaluación de
`expect`, `state_hashes`, `deterministic`, CLI) y §5, METODOLOGIA §9 (INV-01 a 06).

Cada escenario del repo con expectativas de estado:

- pasa (`passed`), es determinista y tiene el mismo hash de estado en los 3 replays;
- su estado final, sus transiciones y sus incidentes coinciden con los del archivo y con
  un `fold` independiente del journal reproducido (oráculo armado en el test);
- pasa también por la CLI en un proceso aparte.

S11 tiene, además, el mismo estado que su secuencia limpia; S12, el mismo recorrido que la
suya (los IDs cambian con los arranques).

Actualizado por el especificador del Sprint 3 PR B (segunda pasada), según SPRINT-03-PLAN
§6.3, §6.5 y §6.7 (b3cd985): la reducción va en orden de commit, no de secuencia; los
derivados del journal no se reducen; los tics del edge sí. El oráculo ya no pliega
`report.journal` en orden de secuencia: arma el orden de commit con `report.delivered`
(orden de entrega, la primera vez de cada `event_id`) y mete cada `clock.tick` del edge
antes de la primera entrada posterior a su instante (AMBIGÜEDAD S3B-39). Los archivos S10 y
S11 cambiaron sus transiciones esperadas (S10: t=130; S11: sin la caída celular vieja).

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import load_scenario, validate_scenario
from guardian_edge.runner import EPOCH, run_scenario

pytestmark = pytest.mark.spec

SCENARIOS = {
    "S01": "S01_normal_driving.json",
    "S02": "S02_authorized_driver_opens_door.json",
    "S03": "S03_unauthorized_entry_parked.json",
    "S04": "S04_cellular_loss_only.json",
    "S05": "S05_gnss_loss_only.json",
    "S06": "S06_dual_signal_loss_not_theft.json",
    "S07": "S07_main_power_cut_backup.json",
    "S10": "S10_door_sensor_stuck_open.json",
    "S11": "S11_duplicated_and_out_of_order_events.json",
    "S12": "S12_crash_during_sqlite_write.json",
    "S21": "S21_person_detected_only.json",
}
FOCUS = {
    "S01": ["INV-01", "INV-04"],
    "S02": ["INV-01", "INV-07"],
    "S03": ["INV-01", "INV-03"],
    "S04": ["INV-01", "INV-02"],
    "S05": ["INV-01", "INV-02"],
    "S06": ["INV-01", "INV-02", "INV-04"],
    "S07": ["INV-01", "INV-03"],
    "S10": ["INV-01"],
    "S11": ["INV-01", "INV-04", "INV-05"],
    "S12": ["INV-01", "INV-04"],
    "S21": ["INV-01", "INV-06"],
}


def _path(spec: SimpleNamespace, sid: str) -> Path:
    path: Path = spec.scenarios_dir / SCENARIOS[sid]
    return path


def _raw(spec: SimpleNamespace, sid: str) -> dict[str, Any]:
    data: dict[str, Any] = spec.load_json(_path(spec, sid))
    return data


@pytest.fixture(scope="module")
def reports(spec: SimpleNamespace) -> dict[str, Any]:
    return {sid: run_scenario(load_scenario(_path(spec, sid))) for sid in SCENARIOS}


def guardian(spec: SimpleNamespace, *args: str) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("guardian")
    cmd = [exe] if exe else [sys.executable, "-m", "guardian_edge"]
    return subprocess.run(
        [*cmd, *args],
        capture_output=True,
        text=True,
        cwd=spec.repo_root,
        timeout=120,
        check=False,
    )


def _commit_order(spec: SimpleNamespace, report: Any) -> list[Any]:
    """Orden de reducción reconstruido sin la proyección (ver el docstring del módulo).

    Entradas: `report.delivered` sin repetir `event_id` (un duplicado o una re-entrega tras
    un crash no se vuelve a escribir). Cada una tiene que estar en el journal. Tics: los
    `clock.tick` de la parte del edge, cada uno antes de la primera entrada con
    `occurred_at` mayor que el suyo. Los derivados no entran (el reducer no se alimenta de
    sus salidas)."""
    journal_ids = {e.event_id for e in report.journal}
    seen: set[Any] = set()
    inputs = []
    for event in report.delivered:
        if event.event_id not in seen:
            assert event.event_id in journal_ids, event
            seen.add(event.event_id)
            inputs.append(event)
    edge = spec.journal_edge_part(report.journal)
    ticks = sorted((e for e in edge if e.event_type == "clock.tick"), key=_seconds)
    order: list[Any] = []
    for event in inputs:
        while ticks and _seconds(ticks[0]) < _seconds(event):
            order.append(ticks.pop(0))
        order.append(event)
    assert ticks == [], "§6.7: después del último evento del escenario no se escriben tics"
    return order


def _oracle(spec: SimpleNamespace, rk: SimpleNamespace, sid: str, report: Any) -> tuple[Any, Any]:
    """`fold` independiente: `initial` y `context` del archivo, orden de commit como
    `InputEvent`.

    AMBIGÜEDAD S3-19: no se dice qué tipos lleva `InputEvent.payload` (los del JSON o
    `UUID`/`datetime`); el oráculo pasa los del JSON y no compara hashes, solo lo
    observable.
    """
    raw = _raw(spec, sid)
    initial = raw["initial"]
    context = raw["context"]
    start = rk.state.GuardianState.initial(
        security=rk.S(initial["security"]),
        connectivity=rk.C(initial["connectivity"]),
        power=rk.P(initial["power"]),
        health=rk.H(initial["health"]),
        context=rk.state.Context(
            parked=context["parked"],
            maintenance_window=context["maintenance_window"],
            driver_authenticated=context["driver_authenticated"],
        ),
        at=EPOCH,
    )
    events = tuple(
        rk.reducer.InputEvent(
            event_id=e.event_id,
            event_type=e.event_type,
            sequence=e.sequence,
            occurred_at=datetime.fromisoformat(e.occurred_at),
            source=e.source,
            payload=spec.to_plain(e.payload),
        )
        for e in _commit_order(spec, report)
    )
    return rk.reducer.fold(start, events)


def _seconds(event: Any) -> float:
    return (datetime.fromisoformat(event.occurred_at) - EPOCH).total_seconds()


# ---------------------------------------------------------------------------
# Los archivos
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_scenario_file_follows_the_library(spec: SimpleNamespace, sid: str) -> None:
    raw = _raw(spec, sid)
    assert spec.oracle_scenario_valid(raw)
    assert raw["id"] == sid
    assert raw["invariants"] == FOCUS[sid]
    expect = raw["expect"]
    assert expect["vehicle_actuator_commands"] == 0
    assert "transitions" in expect, "transiciones exactas (SPRINT-03-PLAN §4.5)"
    assert set(expect["final"]) == {"security", "connectivity", "power", "health"} or sid == "S06"
    assert expect["security_never"]
    times = [e["at_seconds"] for e in raw["events"]]
    assert times == sorted(times)


@pytest.mark.parametrize("sid", ["S04", "S05", "S06"])
def test_signal_loss_scenarios_forbid_alert_and_incident(spec: SimpleNamespace, sid: str) -> None:
    expect = _raw(spec, sid)["expect"]
    assert expect["final"]["security"] == "NORMAL"
    assert {"ALERT", "INCIDENT"} <= set(expect["security_never"])
    assert expect["incidents"] == {"count": 0}


def test_library_expectations(spec: SimpleNamespace) -> None:
    """ESCENARIOS §2, columna "Expectativa principal"."""
    final = {sid: _raw(spec, sid)["expect"]["final"] for sid in SCENARIOS}
    incidents = {sid: _raw(spec, sid)["expect"]["incidents"] for sid in SCENARIOS}
    assert final["S01"]["security"] == "NORMAL"
    assert incidents["S01"] == {"count": 0}
    assert final["S02"]["security"] == "NORMAL"
    assert final["S03"]["security"] == "ALERT"
    assert incidents["S03"] == {"count": 1, "kinds": ["unauthorized_entry"]}
    assert final["S04"]["connectivity"] == "DEGRADED"
    assert final["S05"]["connectivity"] == "DEGRADED"
    assert final["S06"]["connectivity"] == "OFFLINE"
    assert final["S07"]["power"] == "BACKUP"
    assert incidents["S07"] == {"count": 1, "kinds": ["power_cut"]}
    assert final["S10"]["health"] == "DEGRADED"
    assert final["S10"]["security"] == "NORMAL"
    assert final["S21"]["security"] == "NORMAL"
    assert incidents["S21"] == {"count": 0}


def test_s02_uses_only_synthetic_pseudonyms(spec: SimpleNamespace) -> None:
    """INV-07: solo `driver_ref` seudónimo y `session_id`; ni PIN ni UID."""
    raw = _raw(spec, "S02")
    login = next(e for e in raw["events"] if e["event_type"] == "identity.authenticated")
    assert set(login["payload"]) == {"driver_ref", "method", "session_id"}
    assert spec.matches_driver_ref(login["payload"]["driver_ref"])
    text = json.dumps(raw)
    for uid in spec.synthetic_nfc_uids():
        assert uid not in text


def test_s10_reopens_the_stuck_door_while_parked_and_unattended(spec: SimpleNamespace) -> None:
    raw = _raw(spec, "S10")
    assert raw["context"]["driver_authenticated"] is False
    doors = [e for e in raw["events"] if e["event_type"] == "door.opened"]
    assert len(doors) == 2
    assert doors[0]["payload"]["sensor_id"] == doors[1]["payload"]["sensor_id"]


def test_s21_has_only_person_detections(spec: SimpleNamespace) -> None:
    raw = _raw(spec, "S21")
    assert {e["event_type"] for e in raw["events"]} == {"camera.person_detected"}
    assert max(e["payload"]["confidence"] for e in raw["events"]) >= 0.95
    assert raw["context"] == {
        "parked": True,
        "maintenance_window": False,
        "driver_authenticated": False,
    }


# ---------------------------------------------------------------------------
# run_scenario: pasa, determinista, mismo hash en 3 replays
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_scenario_passes_and_is_deterministic(reports: dict[str, Any], sid: str) -> None:
    report = reports[sid]
    failed = [(r.name, r.detail) for r in report.expectations if not r.ok]
    assert failed == []
    assert report.passed is True
    assert report.deterministic is True
    assert len(report.state_hashes) == 3
    assert len(set(report.state_hashes)) == 1
    assert report.journal_checks.lost == 0
    assert report.journal_checks.duplicated == 0


@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_final_state_matches_the_file(
    spec: SimpleNamespace, reports: dict[str, Any], sid: str
) -> None:
    final = reports[sid].final_state
    for dimension, value in _raw(spec, sid)["expect"]["final"].items():
        assert getattr(final, dimension) == value, dimension


@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_transitions_match_the_file_exactly(
    spec: SimpleNamespace, reports: dict[str, Any], sid: str
) -> None:
    report = reports[sid]
    expected = _raw(spec, sid)["expect"]["transitions"]
    actual = report.transitions
    assert [(t.dimension, t.to_state) for t in actual] == [
        (e["dimension"], e["to"]) for e in expected
    ]
    for record, wanted in zip(actual, expected, strict=True):
        if "at_seconds" in wanted:
            assert record.at_seconds == wanted["at_seconds"]
    by_id = {e.event_id: e for e in report.journal}
    for record in actual:
        assert record.cause_event_ids
        assert record.at_seconds == _seconds(by_id[record.cause_event_ids[0]])


@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_security_never_holds_from_the_initial_state(
    spec: SimpleNamespace, reports: dict[str, Any], sid: str
) -> None:
    raw = _raw(spec, sid)
    trail = [
        raw["initial"]["security"],
        *(t.to_state for t in reports[sid].transitions if t.dimension == "security"),
    ]
    assert not set(trail) & set(raw["expect"]["security_never"])


@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_incidents_match_the_file(spec: SimpleNamespace, reports: dict[str, Any], sid: str) -> None:
    expect = _raw(spec, sid)["expect"]["incidents"]
    incidents = reports[sid].incidents
    assert len(incidents) == expect["count"]
    assert {i.kind for i in incidents} == set(expect.get("kinds", []))
    journal_ids = {e.event_id for e in reports[sid].journal}
    for incident in incidents:
        assert set(incident.source_event_ids) <= journal_ids


@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_runner_agrees_with_an_independent_fold_of_the_journal(
    spec: SimpleNamespace, rk: SimpleNamespace, reports: dict[str, Any], sid: str
) -> None:
    report = reports[sid]
    final, steps = _oracle(spec, rk, sid, report)
    ours = report.final_state
    assert (final.security, final.connectivity, final.power, final.health) == (
        ours.security,
        ours.connectivity,
        ours.power,
        ours.health,
    )
    assert [(c[0], c[1], c[2], c[3]) for c in rk.changes(steps)] == [
        (t.dimension, t.from_state, t.to_state, t.rule_id) for t in report.transitions
    ]
    assert sorted((i.kind, i.status) for i in rk.latest(steps).values()) == sorted(
        (i.kind, i.status) for i in report.incidents
    )


def test_s03_incident_has_both_door_openings_as_sources(reports: dict[str, Any]) -> None:
    (incident,) = reports["S03"].incidents
    doors = [e.event_id for e in reports["S03"].journal if e.event_type == "door.opened"]
    assert incident.source_event_ids == tuple(doors)
    assert incident.status == "open"


def test_s07_power_cut_incident_traces_to_both_cuts(reports: dict[str, Any]) -> None:
    (incident,) = reports["S07"].incidents
    cuts = [e.event_id for e in reports["S07"].journal if e.event_type == "power.main_lost"]
    assert set(incident.source_event_ids) == set(cuts)
    assert incident.severity == "high"


def test_s10_stuck_sensor_is_reported(reports: dict[str, Any]) -> None:
    final = reports["S10"].final_state
    assert dict(final.sensors)["door-sleeper-1"] == "STUCK"
    faults = [d for d in reports["S10"].decisions if type(d).__name__ == "SensorFaultDetected"]
    assert [(d.sensor_id, d.fault) for d in faults] == [("door-sleeper-1", "stuck")]


def test_s21_detections_produce_no_decision(reports: dict[str, Any]) -> None:
    assert reports["S21"].decisions == ()
    assert reports["S21"].transitions == ()


# ---------------------------------------------------------------------------
# S11 y S12: mismo estado que la secuencia limpia
# ---------------------------------------------------------------------------


def _clean(spec: SimpleNamespace, sid: str) -> Any:
    raw = _raw(spec, sid)
    for event in raw["events"]:
        event.pop("fault", None)
    return run_scenario(validate_scenario(raw))


def test_s11_has_the_same_state_as_its_clean_sequence(
    spec: SimpleNamespace, reports: dict[str, Any]
) -> None:
    clean = _clean(spec, "S11")
    assert reports["S11"].state_hashes == clean.state_hashes
    assert reports["S11"].final_state == clean.final_state


def test_s12_has_the_same_course_as_its_clean_sequence(
    spec: SimpleNamespace, reports: dict[str, Any]
) -> None:
    clean = _clean(spec, "S12")
    faulty = reports["S12"]

    def course(report: Any) -> list[tuple[Any, ...]]:
        return [
            (t.at_seconds, t.dimension, t.from_state, t.to_state, t.rule_id)
            for t in report.transitions
        ]

    assert course(faulty) == course(clean)
    dims = ("security", "connectivity", "power", "health")
    assert [getattr(faulty.final_state, d) for d in dims] == [
        getattr(clean.final_state, d) for d in dims
    ]


# ---------------------------------------------------------------------------
# CLI en procesos aparte
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_cli_run_passes(spec: SimpleNamespace, sid: str) -> None:
    result = guardian(spec, "scenario", "run", sid, "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["scenario_id"] == sid
    assert report["passed"] is True
    assert report["deterministic"] is True
    assert len(report["state_hashes"]) == 3
    assert len(set(report["state_hashes"])) == 1


@pytest.mark.parametrize("sid", ["S03", "S11"])
def test_cli_state_hash_is_the_same_in_separate_processes(spec: SimpleNamespace, sid: str) -> None:
    runs = [guardian(spec, "scenario", "run", sid, "--json") for _ in range(2)]
    assert all(r.returncode == 0 for r in runs), [r.stderr for r in runs]
    first, second = (json.loads(r.stdout) for r in runs)
    assert first["state_hashes"] == second["state_hashes"]


def test_cli_validate_every_scenario(spec: SimpleNamespace) -> None:
    paths = [str(_path(spec, sid)) for sid in sorted(SCENARIOS)]
    result = guardian(spec, "scenario", "validate", *paths)
    assert result.returncode == 0, result.stdout + result.stderr
