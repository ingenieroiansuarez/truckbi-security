"""Especificación del runner del Sprint 2: inbox y journal reales y fallas inyectadas.

Fuente: SPRINT-02-PLAN §4.5 (`run_scenario(..., data_dir)`, fallas `duplicate`,
`out_of_order`, `crash_before_commit`, `crash_after_commit`; `clock_jump` pendiente;
`RunReport.journal`, `journal_hashes`, `faults_applied`, `journal_checks`), ESCENARIOS.md
§1 (sobre del runner) y ADR-0011 (secuencia persistida, `boot_id`
nuevo en cada arranque).

Actualizado por el especificador del Sprint 3 (PR-0010): `expect`, `initial` y `context` ya
no son pendientes (SPRINT-03-PLAN §4.5). La versión anterior está en
`docs/revisiones/PR-0010/test_journal_runner_spec.py.antes-sprint3.py.txt`.

Los escenarios se arman en memoria a partir de S06 (solo cambian `id`, `name`,
`invariants` y `events`), así cada falla se prueba aislada y en cada posición.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import ContractViolation, GuardianEvent, Scenario, serialize_event
from guardian_contracts import validate_scenario as _validate
from guardian_edge.runner import EPOCH, run_scenario

pytestmark = pytest.mark.spec

INJECTED = ("duplicate", "out_of_order", "crash_before_commit", "crash_after_commit")

# Seis eventos de entrada, cada uno en un instante distinto (el orden de archivo es el de tiempo).
BASE_EVENTS: tuple[dict[str, Any], ...] = (
    {"at_seconds": 0, "event_type": "ignition.changed", "payload": {"ignition_on": True}},
    {
        "at_seconds": 3,
        "event_type": "motion.changed",
        "payload": {"moving": True, "speed_kph": 25},
    },
    {
        "at_seconds": 7,
        "event_type": "connectivity.gnss_lost",
        "payload": {"link": "gnss", "signal_dbm": None},
    },
    {
        "at_seconds": 9,
        "event_type": "connectivity.restored",
        "payload": {"link": "gnss", "signal_dbm": -110},
    },
    {
        "at_seconds": 15,
        "event_type": "motion.changed",
        "payload": {"moving": False, "speed_kph": 0},
    },
    {"at_seconds": 16, "event_type": "ignition.changed", "payload": {"ignition_on": False}},
)
N = len(BASE_EVENTS)


def _scenario(
    spec: SimpleNamespace, faults: dict[int, str] | None = None, seed: int = 4242
) -> Scenario:
    data: dict[str, Any] = spec.load_json(spec.s06_path)
    data["id"] = "S90"
    data["name"] = "spec_runner_faults"
    data["seed"] = seed
    data["invariants"] = ["INV-01", "INV-04"]
    events = [copy.deepcopy(e) for e in BASE_EVENTS]
    for index, fault in (faults or {}).items():
        events[index]["fault"] = fault
    data["events"] = events
    return _validate(data)


def _wire(events: Sequence[GuardianEvent]) -> list[bytes]:
    return [serialize_event(e) for e in events]


def _content(events: Sequence[GuardianEvent]) -> list[tuple[Any, ...]]:
    """Lo que no depende de los arranques: secuencia, tipo, fuente, instante y payload."""
    return [(e.sequence, e.event_type, e.source, e.occurred_at, _plain(e.payload)) for e in events]


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def _assert_no_reducer_pending(pending: Sequence[str]) -> None:
    """Desde el Sprint 3 (SPRINT-03-PLAN §4.5) `pending` ya no incluye `expect`, `initial`
    ni `context`: solo lo que llega después (conteo instrumentado de actuación y
    `outbox_count`, Sprint 4) y las fallas no inyectadas (`clock_jump`, Sprint 8)."""
    for item in pending:
        assert item.split(":")[0].strip() not in ("expect", "initial", "context"), item
        assert "Sprint 3" not in item, item


def _assert_clean_checks(report: Any) -> None:
    checks = report.journal_checks
    assert checks.lost == 0
    assert checks.duplicated == 0
    assert checks.in_sequence_order is True
    assert checks.integrity_ok is True
    assert isinstance(checks.lost, int)
    assert isinstance(checks.duplicated, int)


def _assert_complete_journal(report: Any) -> None:
    journal = report.journal
    assert isinstance(journal, tuple)
    assert all(isinstance(e, GuardianEvent) for e in journal)
    assert [e.event_type for e in journal] == [e["event_type"] for e in BASE_EVENTS]
    assert [e.sequence for e in journal] == list(range(N))
    assert len({e.event_id for e in journal}) == N
    assert report.deterministic is True
    assert len(set(report.journal_hashes)) == 1


def _assert_fault_reported(report: Any, faults: dict[int, str]) -> None:
    injected = [f for f in faults.values() if f in INJECTED]
    assert len(report.faults_applied) == len(injected)
    for fault in injected:
        assert sum(fault in item for item in report.faults_applied) == injected.count(fault)
    for item in report.pending:
        for fault in injected:
            assert fault not in item, f"`{fault}` se inyecta: no puede seguir como pendiente"


# ---------------------------------------------------------------------------
# Sin fallas
# ---------------------------------------------------------------------------


def test_run_without_faults_journals_every_delivered_event(
    spec: SimpleNamespace, tmp_path: Path
) -> None:
    report = run_scenario(_scenario(spec), replays=3, data_dir=tmp_path)
    _assert_complete_journal(report)
    _assert_clean_checks(report)
    assert _wire(report.journal) == _wire(report.delivered)
    assert report.faults_applied == ()
    assert len(report.journal_hashes) == 3
    assert all(isinstance(h, str) and h for h in report.journal_hashes)
    _assert_no_reducer_pending(report.pending)


def test_defaults_are_three_replays_and_own_temp_dir(spec: SimpleNamespace) -> None:
    report = run_scenario(_scenario(spec))
    assert len(report.journal_hashes) == 3
    assert len(report.sequence_hashes) == 3
    _assert_complete_journal(report)


def test_data_dir_does_not_change_the_journal(spec: SimpleNamespace, tmp_path: Path) -> None:
    scenario = _scenario(spec)
    with_dir = run_scenario(scenario, replays=1, data_dir=tmp_path / "a")
    without = run_scenario(scenario, replays=1, start=EPOCH)
    assert with_dir.journal_hashes == without.journal_hashes
    assert _wire(with_dir.journal) == _wire(without.journal)


def test_each_replay_uses_a_new_database(spec: SimpleNamespace, tmp_path: Path) -> None:
    """Dos corridas sobre el mismo `data_dir` no mezclan eventos: cada replay usa una base nueva."""
    first = run_scenario(_scenario(spec, seed=1), replays=2, data_dir=tmp_path)
    second = run_scenario(_scenario(spec, seed=2), replays=2, data_dir=tmp_path)
    assert len(first.journal) == len(second.journal) == N
    assert {e.event_id for e in first.journal}.isdisjoint({e.event_id for e in second.journal})
    _assert_clean_checks(second)


def test_journal_hash_depends_on_the_content(spec: SimpleNamespace) -> None:
    one = run_scenario(_scenario(spec, seed=1), replays=1)
    two = run_scenario(_scenario(spec, seed=2), replays=1)
    assert one.journal_hashes != two.journal_hashes


def test_single_replay(spec: SimpleNamespace) -> None:
    report = run_scenario(_scenario(spec), replays=1)
    assert len(report.journal_hashes) == 1
    assert report.deterministic is True


# ---------------------------------------------------------------------------
# duplicate y out_of_order: el journal es el de la secuencia limpia
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("index", range(N))
def test_duplicate_is_journaled_once(spec: SimpleNamespace, index: int) -> None:
    faults = {index: "duplicate"}
    clean = run_scenario(_scenario(spec), replays=1)
    report = run_scenario(_scenario(spec, faults))
    _assert_complete_journal(report)
    _assert_clean_checks(report)
    _assert_fault_reported(report, faults)
    assert _wire(report.journal) == _wire(clean.journal)


@pytest.mark.parametrize("index", range(N - 1))
def test_out_of_order_is_replayed_in_sequence_order(spec: SimpleNamespace, index: int) -> None:
    faults = {index: "out_of_order"}
    clean = run_scenario(_scenario(spec), replays=1)
    report = run_scenario(_scenario(spec, faults))
    _assert_complete_journal(report)
    _assert_clean_checks(report)
    _assert_fault_reported(report, faults)
    # La secuencia se asigna al emitir (orden de tiempo); solo la entrega se invierte.
    assert _wire(report.journal) == _wire(clean.journal)


def test_out_of_order_on_the_last_event_is_a_contract_violation(spec: SimpleNamespace) -> None:
    last = N - 1
    with pytest.raises(ContractViolation) as info:
        run_scenario(_scenario(spec, {last: "out_of_order"}), replays=1)
    assert f"$.events[{last}].fault" in {i.path for i in info.value.issues}


def test_duplicate_and_out_of_order_together(spec: SimpleNamespace) -> None:
    faults = {0: "duplicate", 2: "out_of_order", 4: "duplicate"}
    clean = run_scenario(_scenario(spec), replays=1)
    report = run_scenario(_scenario(spec, faults))
    _assert_complete_journal(report)
    _assert_clean_checks(report)
    _assert_fault_reported(report, faults)
    assert _wire(report.journal) == _wire(clean.journal)


# ---------------------------------------------------------------------------
# Crashes: 0 pérdidas, 0 duplicados, arranque nuevo, secuencia que sigue
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["crash_before_commit", "crash_after_commit"])
@pytest.mark.parametrize("index", range(N))
def test_crash_loses_and_duplicates_nothing(
    spec: SimpleNamespace, tmp_path: Path, kind: str, index: int
) -> None:
    faults = {index: kind}
    clean = run_scenario(_scenario(spec), replays=1)
    report = run_scenario(_scenario(spec, faults), data_dir=tmp_path)
    _assert_complete_journal(report)
    _assert_clean_checks(report)
    _assert_fault_reported(report, faults)
    journal = report.journal
    # Mismo contenido que la secuencia limpia; solo cambian los arranques (y los IDs).
    assert _content(journal) == _content(clean.journal)
    # El evento que se volvió a entregar es el mismo (conserva el `boot_id` con que se emitió):
    # todo hasta el crash, incluido, es del primer arranque ...
    assert all(journal[i].boot_id == journal[0].boot_id for i in range(index + 1))
    # ... y lo que sigue al crash sale de un arranque nuevo.
    if index + 1 < N:
        assert journal[index + 1].boot_id != journal[index].boot_id


def test_crash_after_commit_redelivers_the_same_event(spec: SimpleNamespace) -> None:
    clean = run_scenario(_scenario(spec), replays=1)
    report = run_scenario(_scenario(spec, {2: "crash_after_commit"}))
    _assert_clean_checks(report)
    # Hasta el evento del crash (incluido) todo es idéntico a la corrida limpia.
    assert _wire(report.journal[:3]) == _wire(clean.journal[:3])


def test_crash_before_commit_redelivers_the_same_event(spec: SimpleNamespace) -> None:
    clean = run_scenario(_scenario(spec), replays=1)
    report = run_scenario(_scenario(spec, {2: "crash_before_commit"}))
    _assert_clean_checks(report)
    assert _wire(report.journal[:3]) == _wire(clean.journal[:3])


def test_several_crashes_get_a_new_boot_each(spec: SimpleNamespace) -> None:
    faults = {0: "crash_after_commit", 2: "crash_before_commit", 4: "crash_after_commit"}
    report = run_scenario(_scenario(spec, faults))
    _assert_complete_journal(report)
    _assert_clean_checks(report)
    _assert_fault_reported(report, faults)
    boots = [e.boot_id for e in report.journal]
    # Arranques, por posición del journal: 0 | 1 y 2 | 3 y 4 | 5.
    assert boots[0] != boots[1]
    assert boots[1] == boots[2]
    assert boots[2] != boots[3]
    assert boots[3] == boots[4]
    assert boots[4] != boots[5]
    assert len(set(boots)) == 4


def test_every_fault_together_is_deterministic(spec: SimpleNamespace, tmp_path: Path) -> None:
    faults = {
        0: "duplicate",
        1: "crash_before_commit",
        2: "out_of_order",
        3: "crash_after_commit",
        4: "duplicate",
        5: "crash_before_commit",
    }
    report = run_scenario(_scenario(spec, faults), replays=3, data_dir=tmp_path)
    _assert_complete_journal(report)
    _assert_clean_checks(report)
    _assert_fault_reported(report, faults)
    again = run_scenario(_scenario(spec, faults), replays=3)
    assert again.journal_hashes == report.journal_hashes
    assert _wire(again.journal) == _wire(report.journal)


# ---------------------------------------------------------------------------
# clock_jump: no se inyecta, se informa como pendiente (Sprint 8)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("index", [0, 3, N - 1])
def test_clock_jump_is_reported_as_pending(spec: SimpleNamespace, index: int) -> None:
    clean = run_scenario(_scenario(spec), replays=1)
    report = run_scenario(_scenario(spec, {index: "clock_jump"}))
    assert report.faults_applied == ()
    pending = [p for p in report.pending if "clock_jump" in p]
    assert len(pending) == 1
    assert f"events[{index}]" in pending[0]
    assert "Sprint 8" in pending[0]
    _assert_no_reducer_pending(report.pending)
    # Sin inyección, el journal es el de la secuencia limpia.
    assert _wire(report.journal) == _wire(clean.journal)
    _assert_clean_checks(report)


def test_clock_jump_next_to_injected_faults(spec: SimpleNamespace) -> None:
    faults = {1: "clock_jump", 2: "duplicate", 3: "crash_before_commit"}
    report = run_scenario(_scenario(spec, faults))
    _assert_complete_journal(report)
    _assert_clean_checks(report)
    _assert_fault_reported(report, faults)
    assert [p for p in report.pending if "clock_jump" in p]
