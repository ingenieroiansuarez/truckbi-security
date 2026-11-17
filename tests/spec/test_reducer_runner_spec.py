"""Especificación del runner del Sprint 3: `initial`, `context`, reducer y evaluación de `expect`.

Fuente: SPRINT-03-PLAN §4.5 (`initial` y `context` con `GuardianState.initial(..., at=EPOCH)`;
`initial` no representable es `ContractViolation` en `$.initial`; `fold` sobre el journal
reproducido; `RunReport.final_state`, `state_hashes`, `transitions`, `incidents`,
`decisions`, `expectations`, `passed`; `deterministic` exige `state_hashes` iguales;
evaluación de `final`, `security_never` (incluido el estado inicial), `transitions`
exactas, `incidents`, `vehicle_actuator_commands` y `outbox_count`; CLI con código 1 si
`passed` es falso) y ESCENARIOS §1.

Los escenarios se arman en memoria a partir de S03 (entrada no autorizada) y se rompe una
sola expectativa por vez: la expectativa rota falla y las demás siguen bien.

Las ambigüedades se marcan con `AMBIGÜEDAD S3-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import ContractViolation, validate_scenario
from guardian_edge.runner import EPOCH, run_scenario

pytestmark = pytest.mark.spec

S03 = "S03_unauthorized_entry_parked.json"
EXPECTATIONS = ("final", "security_never", "transitions", "incidents", "vehicle_actuator_commands")


def _base(spec: SimpleNamespace) -> dict[str, Any]:
    data: dict[str, Any] = spec.load_json(spec.scenarios_dir / S03)
    return data


def _run(data: dict[str, Any], replays: int = 3) -> Any:
    return run_scenario(validate_scenario(copy.deepcopy(data)), replays=replays)


def _results(report: Any) -> dict[str, Any]:
    """AMBIGÜEDAD S3-20: se asume que `ExpectationResult.name` es la clave de `expect`."""
    return {r.name: r for r in report.expectations}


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


# ---------------------------------------------------------------------------
# El caso que pasa
# ---------------------------------------------------------------------------


def test_report_has_the_sprint3_fields(spec: SimpleNamespace) -> None:
    report = _run(_base(spec))
    assert report.passed is True
    assert report.deterministic is True
    assert isinstance(report.state_hashes, tuple)
    assert len(report.state_hashes) == 3
    assert len(set(report.state_hashes)) == 1
    assert all(isinstance(h, str) and len(h) == 64 for h in report.state_hashes)
    assert report.final_state.security == "ALERT"
    assert isinstance(report.transitions, tuple)
    assert isinstance(report.incidents, tuple)
    assert isinstance(report.decisions, tuple)
    assert isinstance(report.expectations, tuple)
    results = _results(report)
    for name in EXPECTATIONS:
        assert name in results, name
        assert results[name].ok is True, (name, results[name].detail)
    assert all(r.ok for r in report.expectations)


def test_state_hash_matches_the_domain_hash(spec: SimpleNamespace) -> None:
    from guardian_domain.state import state_hash

    report = _run(_base(spec), replays=1)
    assert report.state_hashes == (state_hash(report.final_state),)


def test_transition_records_trace_to_the_journal(spec: SimpleNamespace) -> None:
    report = _run(_base(spec))
    (record,) = report.transitions
    assert record.dimension == "security"
    assert (record.from_state, record.to_state, record.rule_id) == ("NORMAL", "ALERT", "R-002")
    assert record.at_seconds == 10
    journal_ids = {e.event_id for e in report.journal}
    assert record.cause_event_ids
    assert set(record.cause_event_ids) <= journal_ids
    (incident,) = report.incidents
    assert incident.kind == "unauthorized_entry"
    assert set(incident.source_event_ids) <= journal_ids
    assert len(incident.source_event_ids) == 2


def test_transitions_count_matches_state_changed_decisions(spec: SimpleNamespace) -> None:
    from guardian_domain.reducer import StateChanged

    report = _run(_base(spec))
    changed = [d for d in report.decisions if isinstance(d, StateChanged)]
    assert len(changed) == len(report.transitions)
    assert [(d.dimension, d.to_state) for d in changed] == [
        (r.dimension, r.to_state) for r in report.transitions
    ]


def test_at_seconds_of_a_transition_is_that_of_the_causing_event(spec: SimpleNamespace) -> None:
    """Los instantes de los eventos no caen en segundos enteros: se comprueba el mapeo."""
    data = _base(spec)
    data["events"] = [
        {"at_seconds": 2.5, "event_type": "ignition.changed", "payload": {"ignition_on": False}},
        {
            "at_seconds": 12.25,
            "event_type": "door.opened",
            "payload": {"door": "cargo", "sensor_id": "door-cargo-1"},
        },
    ]
    data["expect"]["transitions"] = [{"at_seconds": 12.25, "dimension": "security", "to": "ALERT"}]
    data["expect"]["incidents"] = {"count": 1, "kinds": ["unauthorized_entry"]}
    report = _run(data, replays=1)
    assert report.passed is True, [(r.name, r.detail) for r in report.expectations]
    assert [r.at_seconds for r in report.transitions] == [12.25]


def test_transition_without_at_seconds_matches_any_time(spec: SimpleNamespace) -> None:
    data = _base(spec)
    data["expect"]["transitions"] = [{"dimension": "security", "to": "ALERT"}]
    assert _run(data, replays=1).passed is True


def test_absent_transitions_are_not_evaluated(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3-21: `transitions` es opcional en el schema; si falta, no se evalúa (no
    hay resultado con ese nombre, o es `ok`)."""
    data = _base(spec)
    del data["expect"]["transitions"]
    report = _run(data, replays=1)
    assert report.passed is True
    result = _results(report).get("transitions")
    assert result is None or result.ok is True


# ---------------------------------------------------------------------------
# Cada expectativa falla sola
# ---------------------------------------------------------------------------

Mutation = Callable[[dict[str, Any]], None]


def _set(path: tuple[str, ...], value: Any) -> Mutation:
    def apply(expect: dict[str, Any]) -> None:
        target = expect
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value

    return apply


ALERT_10 = {"at_seconds": 10, "dimension": "security", "to": "ALERT"}

MUTATIONS: dict[str, tuple[str, Mutation]] = {
    "final-security": ("final", _set(("final", "security"), "NORMAL")),
    "final-power": ("final", _set(("final", "power"), "BACKUP")),
    "final-health": ("final", _set(("final", "health"), "DEGRADED")),
    "final-connectivity": ("final", _set(("final", "connectivity"), "OFFLINE")),
    "never-visited": ("security_never", _set(("security_never",), ["ALERT"])),
    "never-initial-only": ("security_never", _set(("security_never",), ["NORMAL"])),
    "transitions-empty": ("transitions", _set(("transitions",), [])),
    "transitions-extra": (
        "transitions",
        _set(("transitions",), [ALERT_10, {"dimension": "security", "to": "INCIDENT"}]),
    ),
    "transitions-duplicated": ("transitions", _set(("transitions",), [ALERT_10, ALERT_10])),
    "transitions-wrong-at": (
        "transitions",
        _set(("transitions",), [{**ALERT_10, "at_seconds": 11}]),
    ),
    "transitions-wrong-to": (
        "transitions",
        _set(("transitions",), [{**ALERT_10, "to": "INCIDENT"}]),
    ),
    "transitions-wrong-dimension": (
        "transitions",
        _set(("transitions",), [{"at_seconds": 10, "dimension": "health", "to": "DEGRADED"}]),
    ),
    "incidents-count": ("incidents", _set(("incidents",), {"count": 2})),
    "incidents-zero": ("incidents", _set(("incidents",), {"count": 0})),
    "incidents-kinds": ("incidents", _set(("incidents",), {"count": 1, "kinds": ["tamper"]})),
    "incidents-kinds-superset": (
        "incidents",
        _set(("incidents",), {"count": 2, "kinds": ["tamper", "unauthorized_entry"]}),
    ),
}


@pytest.mark.parametrize("case", list(MUTATIONS))
def test_each_broken_expectation_fails_alone(spec: SimpleNamespace, case: str) -> None:
    name, mutate = MUTATIONS[case]
    data = _base(spec)
    mutate(data["expect"])
    report = _run(data)
    assert report.passed is False
    assert report.deterministic is True
    results = _results(report)
    assert results[name].ok is False
    assert isinstance(results[name].detail, str)
    assert results[name].detail
    for other in EXPECTATIONS:
        if other != name:
            assert results[other].ok is True, (other, results[other].detail)


def test_reordered_transitions_fail(spec: SimpleNamespace) -> None:
    """Exactas y en orden: S07 tiene seguridad y energía en el mismo evento.

    AMBIGÜEDAD S3-22: dentro de un mismo evento, las transiciones salen primero las de los
    vencimientos y después las del evento, y en cada grupo en el orden de `Dimension`
    (security, connectivity, power, health). S07 lo fija; aquí se prueba que invertirlas
    falla.
    """
    data: dict[str, Any] = spec.load_json(spec.scenarios_dir / "S07_main_power_cut_backup.json")
    assert _run(data, replays=1).passed is True
    data["expect"]["transitions"].reverse()
    report = _run(data, replays=1)
    assert report.passed is False
    assert _results(report)["transitions"].ok is False


@pytest.mark.parametrize("case", ["final-security", "never-initial-only", "transitions-extra"])
def test_cli_exits_one_when_an_expectation_fails(
    spec: SimpleNamespace, tmp_path: Path, case: str
) -> None:
    _, mutate = MUTATIONS[case]
    data = _base(spec)
    mutate(data["expect"])
    path = tmp_path / f"S03_{case.replace('-', '_')}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert guardian(spec, "scenario", "validate", str(path)).returncode == 0
    result = guardian(spec, "scenario", "run", str(path), "--json")
    assert result.returncode == 1, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["passed"] is False
    text = guardian(spec, "scenario", "run", str(path))
    assert text.returncode == 1


@pytest.mark.parametrize("case", sorted(MUTATIONS))
def test_cli_exits_one_for_every_broken_expectation(
    spec: SimpleNamespace, tmp_path: Path, case: str
) -> None:
    _, mutate = MUTATIONS[case]
    data = _base(spec)
    mutate(data["expect"])
    path = tmp_path / "S03_broken.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert guardian(spec, "scenario", "run", str(path), "--replays", "1").returncode == 1


def test_cli_exits_zero_when_every_expectation_passes(spec: SimpleNamespace) -> None:
    result = guardian(spec, "scenario", "run", "S03", "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["passed"] is True
    assert len(report["state_hashes"]) == 3
    assert len(set(report["state_hashes"])) == 1


# ---------------------------------------------------------------------------
# initial y context se aplican
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "context",
    [
        {"parked": False, "maintenance_window": False, "driver_authenticated": False},
        {"parked": True, "maintenance_window": True, "driver_authenticated": False},
        {"parked": True, "maintenance_window": False, "driver_authenticated": True},
    ],
    ids=["moving", "maintenance", "driver"],
)
def test_context_is_applied(spec: SimpleNamespace, context: dict[str, bool]) -> None:
    data = _base(spec)
    data["context"] = context
    report = _run(data, replays=1)
    assert report.final_state.security == "NORMAL"
    assert report.passed is False
    assert _results(report)["final"].ok is False


@pytest.mark.parametrize("power", ["BACKUP", "LOW_POWER"])
def test_initial_power_is_applied(spec: SimpleNamespace, power: str) -> None:
    data = _base(spec)
    data["initial"]["power"] = power
    data["expect"]["final"]["power"] = power
    report = _run(data, replays=1)
    assert report.final_state.power == power
    assert report.passed is True, [(r.name, r.detail) for r in report.expectations]


def test_initial_offline_is_applied(spec: SimpleNamespace) -> None:
    data: dict[str, Any] = spec.load_json(spec.s06_path)
    data["initial"]["connectivity"] = "OFFLINE"
    data["events"] = [
        {
            "at_seconds": 5,
            "event_type": "connectivity.restored",
            "payload": {"link": "gnss", "signal_dbm": -100},
        }
    ]
    data["expect"]["final"]["connectivity"] = "DEGRADED"
    data["expect"]["transitions"] = [
        {"at_seconds": 5, "dimension": "connectivity", "to": "DEGRADED"}
    ]
    report = _run(data, replays=1)
    assert report.passed is True, [(r.name, r.detail) for r in report.expectations]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("security", "SUSPICIOUS"),
        ("security", "ALERT"),
        ("security", "INCIDENT"),
        ("security", "RECOVERY"),
        ("connectivity", "DEGRADED"),
        ("health", "DEGRADED"),
        ("health", "FAULT"),
    ],
)
def test_initial_not_representable_is_contract_violation(
    spec: SimpleNamespace, field: str, value: str
) -> None:
    """AMBIGÜEDAD S3-23: "en `$.initial`" se lee como una ruta que empieza por `$.initial`
    (puede ser `$.initial` o `$.initial.<campo>`)."""
    data = _base(spec)
    data["initial"][field] = value
    scenario = validate_scenario(copy.deepcopy(data))  # el schema sí lo admite
    with pytest.raises(ContractViolation) as info:
        run_scenario(scenario, replays=1)
    assert any(i.path.startswith("$.initial") for i in info.value.issues)


def test_cli_initial_not_representable_exits_one(spec: SimpleNamespace, tmp_path: Path) -> None:
    data = _base(spec)
    data["initial"]["security"] = "ALERT"
    path = tmp_path / "S03_bad_initial.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert guardian(spec, "scenario", "validate", str(path)).returncode == 0
    result = guardian(spec, "scenario", "run", str(path), "--json")
    assert result.returncode == 1
    assert "$.initial" in result.stdout + result.stderr


def test_security_never_includes_the_initial_state(spec: SimpleNamespace) -> None:
    data = _base(spec)
    data["expect"]["security_never"] = ["NORMAL"]
    results = _results(_run(data, replays=1))
    assert results["security_never"].ok is False


def test_runner_uses_the_virtual_epoch(spec: SimpleNamespace) -> None:
    """`GuardianState.initial(..., at=EPOCH)`: la sesión del contexto vence a EPOCH + 8 h."""
    data = _base(spec)
    data["context"]["driver_authenticated"] = True
    data["events"] = [
        {
            "at_seconds": 28800 - 1,
            "event_type": "door.opened",
            "payload": {"door": "cargo", "sensor_id": "door-cargo-1"},
        },
        {
            "at_seconds": 28800 + 1,
            "event_type": "door.opened",
            "payload": {"door": "cargo", "sensor_id": "door-cargo-2"},
        },
    ]
    data["expect"]["transitions"] = [{"at_seconds": 28801, "dimension": "security", "to": "ALERT"}]
    report = _run(data, replays=1)
    assert report.passed is True, [(r.name, r.detail) for r in report.expectations]
    assert EPOCH.isoformat() == "2026-01-01T00:00:00+00:00"


# ---------------------------------------------------------------------------
# pending: ya no hay expect, initial ni context
# ---------------------------------------------------------------------------


def test_pending_no_longer_includes_expect_initial_or_context(spec: SimpleNamespace) -> None:
    report = _run(_base(spec), replays=1)
    for item in report.pending:
        assert item.split(":")[0].strip() not in ("expect", "initial", "context"), item
        assert "Sprint 3" not in item, item


def test_actuator_count_is_reported_as_pending_until_sprint_4(spec: SimpleNamespace) -> None:
    """INV-01 b: el conteo instrumentado del puerto de salida llega en el Sprint 4.

    AMBIGÜEDAD S3-24: se fija que hay un `pending` que nombra `vehicle_actuator_commands`
    y el Sprint 4, y que eso no hace fallar `passed` (el reducer da 0 por construcción).
    """
    report = _run(_base(spec), replays=1)
    items = [p for p in report.pending if "vehicle_actuator_commands" in p]
    assert len(items) == 1
    assert "Sprint 4" in items[0]
    assert report.passed is True


def test_outbox_count_is_pending_and_never_given_as_passed(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3-25: `outbox_count` pendiente no hace fallar `passed`, pero tampoco se
    da por cumplido: no hay `ExpectationResult` `ok` con ese nombre."""
    data = _base(spec)
    data["expect"]["outbox_count"] = 3
    report = _run(data, replays=1)
    items = [p for p in report.pending if "outbox_count" in p]
    assert len(items) == 1
    assert "Sprint 4" in items[0]
    result = _results(report).get("outbox_count")
    assert result is None or result.ok is not True
    assert report.passed is True


def test_deterministic_requires_equal_state_hashes(spec: SimpleNamespace) -> None:
    """G10: `deterministic` es `True` solo con los `state_hashes` iguales (aquí lo son)."""
    report = _run(_base(spec), replays=3)
    assert report.deterministic is (len(set(report.state_hashes)) == 1)
    assert len(set(report.journal_hashes)) == 1
