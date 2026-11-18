"""E2E de especificación de S11 y S12 con sus expectativas del Sprint 2 (nivel journal).

Fuente: ESCENARIOS.md §2 (S11: "el journal guarda una sola vez cada evento y el replay
sale en orden de secuencia"; S12: "tras reinicio, 0 eventos confirmados perdidos y journal
íntegro"), ROADMAP Sprint 2 (E2E), SPRINT-02-PLAN §4.5 (runner, `JournalChecks`, código de
salida de la CLI) e INV-04 (tres replays con hash idéntico).

Se corre el runner en el proceso (`run_scenario`) y la CLI instalada en subprocesos
(`guardian scenario run S11|S12 --json`). Las claves del JSON de la CLI siguen los nombres
de los campos de `RunReport` (ver la ambigüedad registrada en el informe del especificador).

Actualizado por el especificador del Sprint 3 (PR-0010): `expect` ya no es pendiente
(SPRINT-03-PLAN §4.5) y la CLI sale con 0 solo si además pasan las expectativas de estado,
que S11 y S12 cumplen. La versión anterior está en
`docs/revisiones/PR-0010/test_journal_scenarios_spec.py.antes-sprint3.py.txt`.

Actualizado por el especificador del Sprint 3 PR B (segunda pasada): SPRINT-03-PLAN §6.7
(b3cd985) incluye en `RunReport.journal` (y en el `journal` del JSON) los derivados y tics
del edge (`sim-edge-01`); lo entregado por las fuentes es la parte de entrada. Lo que el
Sprint 2 exigía del journal se exige igual sobre esa parte (`spec.journal_inputs`), y la del
edge se comprueba con `spec.journal_edge_part`. En S11 la parte del edge ya no es la de la
secuencia limpia: el `cellular_lost` viejo se ignora (§6.3), ver S3B-38.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import load_scenario, serialize_event, validate_scenario
from guardian_edge.runner import run_scenario

pytestmark = pytest.mark.spec

S11 = "S11_duplicated_and_out_of_order_events.json"
S12 = "S12_crash_during_sqlite_write.json"
DERIVED_OR_TICK = (
    "security.state_changed",
    "incident.created",
    "incident.updated",
    "device.sensor_fault",
    "clock.tick",
)
INJECTED = ("duplicate", "out_of_order", "crash_before_commit", "crash_after_commit")


def _path(spec: SimpleNamespace, name: str) -> Path:
    path: Path = spec.scenarios_dir / name
    return path


def _raw(spec: SimpleNamespace, name: str) -> dict[str, Any]:
    data: dict[str, Any] = spec.load_json(_path(spec, name))
    return data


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


def _assert_no_reducer_pending(pending: Sequence[str]) -> None:
    """Desde el Sprint 3 `pending` no incluye `expect`, `initial` ni `context`."""
    for item in pending:
        assert item.split(":")[0].strip() not in ("expect", "initial", "context"), item
        assert "Sprint 3" not in item, item


# ---------------------------------------------------------------------------
# Los archivos de escenario
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", [S11, S12])
def test_scenario_file_is_valid_and_matches_the_library(spec: SimpleNamespace, name: str) -> None:
    raw = _raw(spec, name)
    assert spec.oracle_scenario_valid(raw)
    scenario = load_scenario(_path(spec, name))
    assert scenario.id == name[:3]
    assert "INV-01" in scenario.invariants
    assert "INV-04" in scenario.invariants
    assert raw["expect"]["vehicle_actuator_commands"] == 0
    times = [e["at_seconds"] for e in raw["events"]]
    assert times == sorted(times)
    assert len(set(times)) == len(times), "instantes distintos: el orden de archivo es el de tiempo"


def test_s11_injects_duplicates_and_out_of_order(spec: SimpleNamespace) -> None:
    raw = _raw(spec, S11)
    faults = [e.get("fault") for e in raw["events"]]
    assert faults.count("duplicate") >= 1
    assert faults.count("out_of_order") >= 1
    assert faults[-1] != "out_of_order"
    assert raw["invariants"] == ["INV-01", "INV-04", "INV-05"]


def test_s12_crashes_before_and_after_commit(spec: SimpleNamespace) -> None:
    raw = _raw(spec, S12)
    faults = [e.get("fault") for e in raw["events"]]
    assert faults.count("crash_before_commit") >= 1
    assert faults.count("crash_after_commit") >= 1
    assert raw["invariants"] == ["INV-01", "INV-04"]


# ---------------------------------------------------------------------------
# run_scenario: nivel journal
# ---------------------------------------------------------------------------


def _assert_journal_level(spec: SimpleNamespace, name: str, report: Any) -> None:
    raw = _raw(spec, name)
    events = raw["events"]
    spec.journal_edge_part(report.journal)
    journal = spec.journal_inputs(report.journal)
    checks = report.journal_checks
    # Sin pérdidas ni duplicados, en orden de secuencia, íntegro.
    assert checks.lost == 0
    assert checks.duplicated == 0
    assert checks.in_sequence_order is True
    assert checks.integrity_ok is True
    assert len(journal) == len(events)
    assert len({e.event_id for e in journal}) == len(events)
    assert [e.sequence for e in journal] == list(range(len(events)))
    # El replay sale en orden de secuencia, que es el orden de emisión (de tiempo).
    assert [e.event_type for e in journal] == [e["event_type"] for e in events]
    assert [e.occurred_at for e in journal] == sorted(e.occurred_at for e in journal)
    # Determinismo en 3 replays (INV-04, nivel journal).
    assert len(report.journal_hashes) == 3
    assert len(set(report.journal_hashes)) == 1
    assert len(set(report.sequence_hashes)) == 1
    assert report.deterministic is True
    # Fallas: todas las inyectables aplicadas; `expect` ya no es pendiente (Sprint 3).
    injected = [e["fault"] for e in events if e.get("fault") in INJECTED]
    assert len(report.faults_applied) == len(injected)
    _assert_no_reducer_pending(report.pending)
    for item in report.pending:
        for fault in INJECTED:
            assert fault not in item


@pytest.mark.parametrize("name", [S11, S12])
def test_scenario_journal_level_expectations(
    spec: SimpleNamespace, tmp_path: Path, name: str
) -> None:
    report = run_scenario(load_scenario(_path(spec, name)), data_dir=tmp_path)
    assert report.scenario_id == name[:3]
    _assert_journal_level(spec, name, report)


def test_s11_journal_equals_the_clean_sequence(spec: SimpleNamespace) -> None:
    """Sin las fallas, el mismo escenario da exactamente la misma parte de entrada del
    journal, byte a byte. La parte del edge difiere y se fija: con las fallas, el
    `cellular_lost` (t=10) llega después del `restored` (t=12) y se ignora, así que solo
    quedan las dos transiciones del GNSS; sin ellas, también las dos celulares.

    Cambio necesario (§6.3 y §6.7): ya no se exige `journal_hashes` igual al de la secuencia
    limpia, porque el hash cubre el journal completo y sus derivados difieren."""
    raw = _raw(spec, S11)
    for event in raw["events"]:
        event.pop("fault", None)
    clean = run_scenario(validate_scenario(raw), replays=1)
    faulty = run_scenario(load_scenario(_path(spec, S11)), replays=1)
    assert [serialize_event(e) for e in spec.journal_inputs(faulty.journal)] == [
        serialize_event(e) for e in spec.journal_inputs(clean.journal)
    ]

    def links(report: Any) -> list[tuple[str, str]]:
        by_id = {e.event_id: e for e in report.journal}
        return [
            (by_id[e.causation_id].payload["link"], e.payload["to_state"])
            for e in spec.journal_edge_part(report.journal)
            if e.event_type == "security.state_changed"
        ]

    assert links(faulty) == [("gnss", "DEGRADED"), ("gnss", "ONLINE")]
    assert links(clean) == [
        ("cellular", "DEGRADED"),
        ("cellular", "ONLINE"),
        ("gnss", "DEGRADED"),
        ("gnss", "ONLINE"),
    ]


def test_s12_restarts_get_new_boots_and_keep_the_sequence(spec: SimpleNamespace) -> None:
    raw = _raw(spec, S12)
    report = run_scenario(load_scenario(_path(spec, S12)))
    journal = spec.journal_inputs(report.journal)
    crashes = [
        i for i, e in enumerate(raw["events"]) if str(e.get("fault", "")).startswith("crash")
    ]
    for i in crashes:
        if i + 1 < len(journal):
            assert journal[i + 1].boot_id != journal[i].boot_id, f"tras el crash de events[{i}]"
    non_crash = [i for i in range(1, len(journal)) if i - 1 not in crashes]
    for i in non_crash:
        assert journal[i].boot_id == journal[i - 1].boot_id
    assert [e.sequence for e in journal] == list(range(len(journal)))


@pytest.mark.parametrize("name", [S11, S12])
def test_scenario_is_deterministic_across_runs(spec: SimpleNamespace, name: str) -> None:
    first = run_scenario(load_scenario(_path(spec, name)))
    second = run_scenario(load_scenario(_path(spec, name)))
    assert first.journal_hashes == second.journal_hashes
    assert [serialize_event(e) for e in first.journal] == [
        serialize_event(e) for e in second.journal
    ]


def test_clock_jump_in_s11_stays_pending(spec: SimpleNamespace) -> None:
    raw = _raw(spec, S11)
    target = next(i for i, e in enumerate(raw["events"]) if "fault" not in e)
    raw["events"][target]["fault"] = "clock_jump"
    report = run_scenario(validate_scenario(raw))
    pending = [p for p in report.pending if "clock_jump" in p]
    assert len(pending) == 1
    assert f"events[{target}]" in pending[0]
    assert all("clock_jump" not in f for f in report.faults_applied)
    assert report.journal_checks.lost == 0
    assert report.journal_checks.duplicated == 0
    assert report.deterministic is True


# ---------------------------------------------------------------------------
# CLI: guardian scenario run S11|S12 --json
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("target", ["S11", "S12"])
def test_cli_json_reports_journal_checks(spec: SimpleNamespace, target: str) -> None:
    result = guardian(spec, "scenario", "run", target, "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["scenario_id"] == target
    assert report["deterministic"] is True
    assert report["journal_checks"] == {
        "lost": 0,
        "duplicated": 0,
        "in_sequence_order": True,
        "integrity_ok": True,
    }
    assert len(report["journal_hashes"]) == 3
    assert len(set(report["journal_hashes"])) == 1
    journal = [e for e in report["journal"] if e["device_id"] != spec.journal_edge_device]
    assert all(e["event_type"] in {*DERIVED_OR_TICK} for e in report["journal"] if e not in journal)
    name = S11 if target == "S11" else S12
    events = _raw(spec, name)["events"]
    assert [e["event_type"] for e in journal] == [e["event_type"] for e in events]
    assert [e["sequence"] for e in journal] == list(range(len(events)))
    assert len({e["event_id"] for e in journal}) == len(events)
    injected = [e["fault"] for e in events if e.get("fault") in INJECTED]
    assert len(report["faults_applied"]) == len(injected)
    _assert_no_reducer_pending(report["pending"])


@pytest.mark.parametrize("target", ["S11", "S12"])
def test_cli_same_journal_in_separate_processes(spec: SimpleNamespace, target: str) -> None:
    runs = [guardian(spec, "scenario", "run", target, "--json") for _ in range(2)]
    assert all(r.returncode == 0 for r in runs), [r.stderr for r in runs]
    first, second = (json.loads(r.stdout) for r in runs)
    assert first["journal_hashes"] == second["journal_hashes"]
    assert first["journal"] == second["journal"]


@pytest.mark.parametrize("target", ["S11", "S12"])
def test_cli_text_run_exits_zero_and_reports_no_sprint3_pending(
    spec: SimpleNamespace, target: str
) -> None:
    result = guardian(spec, "scenario", "run", target)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "(Sprint 3" not in result.stdout


def test_cli_reports_clock_jump_as_pending(spec: SimpleNamespace, tmp_path: Path) -> None:
    raw = _raw(spec, S11)
    target = next(i for i, e in enumerate(raw["events"]) if "fault" not in e)
    raw["events"][target]["fault"] = "clock_jump"
    path = tmp_path / "S11_with_clock_jump.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    result = guardian(spec, "scenario", "run", str(path), "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert [p for p in report["pending"] if "clock_jump" in p and f"events[{target}]" in p]
    assert report["journal_checks"]["lost"] == 0
    assert report["journal_checks"]["duplicated"] == 0


def test_cli_out_of_order_on_last_event_fails(spec: SimpleNamespace, tmp_path: Path) -> None:
    raw = _raw(spec, S11)
    last = len(raw["events"]) - 1
    raw["events"][last]["fault"] = "out_of_order"
    path = tmp_path / "S11_bad_last.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert guardian(spec, "scenario", "validate", str(path)).returncode == 0
    result = guardian(spec, "scenario", "run", str(path), "--json")
    assert result.returncode == 1
    assert f"$.events[{last}].fault" in result.stdout
