"""L1: runner de escenarios (autor)."""

from __future__ import annotations

import copy
import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_adapters.sqlite_store import Receipt, ReceiptStatus
from guardian_contracts import ContractViolation, validate_scenario
from guardian_edge import runner
from guardian_edge.runner import (
    EPOCH,
    PENDING_CONSTANTS,
    run_scenario,
    sequence_hash,
)


def _inputs(journal: Any) -> tuple[Any, ...]:
    """La parte de entrada del journal: sin los derivados ni los tics del edge (ADR-0017)."""
    return tuple(e for e in journal if e.device_id != runner.EDGE_DEVICE_ID)


class _Live:
    """Proyección de prueba para ``_Run.send``: no reduce nada."""

    def catch_up(self) -> int:
        return 0


def test_epoch() -> None:
    assert datetime(2026, 1, 1, tzinfo=UTC) == EPOCH


def test_s06_runs_deterministically(s06: dict[str, Any]) -> None:
    report = run_scenario(validate_scenario(s06))
    assert report.scenario_id == "S06"
    assert report.deterministic is True
    assert len(report.sequence_hashes) == 3
    assert len(set(report.sequence_hashes)) == 1
    assert [e.sequence for e in report.delivered] == [0, 1]
    assert [e.occurred_at for e in report.delivered] == [
        "2026-01-01T00:00:10Z",
        "2026-01-01T00:00:12Z",
    ]
    assert report.pending == PENDING_CONSTANTS
    assert report.sequence_hashes[0] == sequence_hash(report.delivered)


def test_order_is_by_time_then_file_order(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["events"] = [
        {
            "at_seconds": 5,
            "event_type": "connectivity.cellular_lost",
            "payload": {"link": "cellular"},
        },
        {"at_seconds": 1, "event_type": "connectivity.gnss_lost", "payload": {"link": "gnss"}},
        {"at_seconds": 5, "event_type": "connectivity.restored", "payload": {"link": "gnss"}},
    ]
    report = run_scenario(validate_scenario(data), replays=1)
    assert [e.event_type for e in report.delivered] == [
        "connectivity.gnss_lost",
        "connectivity.cellular_lost",
        "connectivity.restored",
    ]


def test_fractional_seconds_are_exact(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["events"][0]["at_seconds"] = 0.1
    data["events"][1]["at_seconds"] = 12.000001
    report = run_scenario(validate_scenario(data), replays=1)
    assert [e.occurred_at for e in report.delivered] == [
        "2026-01-01T00:00:00.100000Z",
        "2026-01-01T00:00:12.000001Z",
    ]


def test_seed_changes_ids_but_not_shape(s06: dict[str, Any]) -> None:
    other = copy.deepcopy(s06)
    other["seed"] = 124
    a = run_scenario(validate_scenario(s06), replays=1)
    b = run_scenario(validate_scenario(other), replays=1)
    assert a.sequence_hashes != b.sequence_hashes
    assert [e.event_type for e in a.delivered] == [e.event_type for e in b.delivered]


def test_custom_start(s06: dict[str, Any]) -> None:
    start = datetime(2030, 6, 1, tzinfo=UTC)
    report = run_scenario(validate_scenario(s06), replays=1, start=start)
    assert report.delivered[0].occurred_at == "2030-06-01T00:00:10Z"


def test_duplicate_fault_is_applied_and_journal_keeps_one(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["events"][1]["fault"] = "duplicate"
    report = run_scenario(validate_scenario(data), replays=1)
    assert len(report.delivered) == 3
    assert report.delivered[1] == report.delivered[2]
    assert report.faults_applied == ("duplicate en events[1]",)
    assert len(_inputs(report.journal)) == 2
    assert report.journal_checks.ok
    assert report.pending == PENDING_CONSTANTS


def test_clock_jump_stays_pending_and_is_not_applied(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["events"][1]["fault"] = "clock_jump"
    report = run_scenario(validate_scenario(data), replays=1)
    assert len(report.delivered) == 2
    assert report.faults_applied == ()
    assert report.pending[: len(PENDING_CONSTANTS)] == PENDING_CONSTANTS
    assert "fault `clock_jump` en events[1]" in report.pending[1]
    assert "Sprint 8" in report.pending[1]


def test_port_inputs_go_through_the_port_double_and_share_sequence(
    s06: dict[str, Any],
) -> None:
    data = copy.deepcopy(s06)
    data["events"].append(
        {
            "at_seconds": 20,
            "event_type": "config.applied",
            "payload": {"config_version": 1, "sha256": "a" * 64, "signed_by": "key-sim"},
        }
    )
    report = run_scenario(validate_scenario(data), replays=1)
    assert [e.event_type for e in report.delivered][-1] == "config.applied"
    assert report.delivered[-1].source == "edge"
    assert [e.sequence for e in report.delivered] == [0, 1, 2]


@pytest.mark.parametrize("replays", [0, -1, True, 1.5, "3"])
def test_invalid_replays(s06: dict[str, Any], replays: object) -> None:
    with pytest.raises(ValueError, match="replays"):
        run_scenario(validate_scenario(s06), replays=replays)  # type: ignore[arg-type]


@pytest.mark.parametrize("at", [2**53 - 1, 8000 * 365 * 86400.0])
def test_out_of_range_time_is_contract_violation(s06: dict[str, Any], at: float) -> None:
    data = copy.deepcopy(s06)
    data["events"][1]["at_seconds"] = at
    with pytest.raises(ContractViolation) as info:
        run_scenario(validate_scenario(data), replays=1)
    assert info.value.issues[0].path == "$.events[1].at_seconds"


def test_nondeterminism_is_detected(s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    real = runner._replay
    calls = {"n": 0}

    def flaky(scenario: Any, start: datetime, workdir: Any, cloud: Any) -> Any:
        calls["n"] += 1
        return real(scenario, start + timedelta(seconds=calls["n"]), workdir, cloud)

    monkeypatch.setattr(runner, "_replay", flaky)
    report = run_scenario(validate_scenario(s06))
    assert report.deterministic is False
    assert len(set(report.sequence_hashes)) == 3


def test_emit_failure_is_wrapped_with_event_path(
    s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise ContractViolation.single("$.payload", "roto")

    monkeypatch.setattr(runner.SimulatedSensorSource, "emit", broken)
    with pytest.raises(ContractViolation) as info:
        run_scenario(validate_scenario(s06), replays=1)
    assert info.value.issues[0].path == "$.events[0]"
    assert "$.payload roto" in info.value.issues[0].message


def test_sequence_hash_of_empty_is_sha256_of_nothing() -> None:
    assert sequence_hash(()) == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_s06_golden_sequence_hash(s06: dict[str, Any]) -> None:
    # ADV-0002-10 (m33): hash fijado. Si cambia el formato del hash, los IDs por semilla o la
    # forma canónica, este valor cambia y el cambio tiene que justificarse en el PR.
    report = run_scenario(validate_scenario(s06), replays=1)
    assert report.sequence_hashes[0] == (
        "144ada4210af8c0f85b7612f9e670676c02de2e53987b1315584d6eee6e72852"
    )


@pytest.mark.parametrize(("at", "expected"), [(2.01, "02.010000"), (4.35, "04.350000")])
def test_decimal_seconds_are_exact_not_float_scaled(
    s06: dict[str, Any], at: float, expected: str
) -> None:
    # ADV-0002-03 (m34) también en L1: ``int(at * 1_000_000)`` daría 02.009999.
    data = copy.deepcopy(s06)
    data["events"] = [{**data["events"][0], "at_seconds": at}]
    report = run_scenario(validate_scenario(data), replays=1)
    assert report.delivered[0].occurred_at == f"2026-01-01T00:00:{expected}Z"


# ---------- Sprint 2: journal y fallas inyectadas ----------


def _with_faults(s06: dict[str, Any], *faults: str | None) -> Any:
    data = copy.deepcopy(s06)
    data["events"] = [
        {"at_seconds": i + 1, "event_type": "connectivity.gnss_lost", "payload": {"link": "gnss"}}
        for i in range(len(faults))
    ]
    for spec, fault in zip(data["events"], faults, strict=True):
        if fault is not None:
            spec["fault"] = fault
    return validate_scenario(data)


def test_clean_run_journal_equals_delivered(s06: dict[str, Any]) -> None:
    report = run_scenario(validate_scenario(s06), replays=2)
    assert _inputs(report.journal) == report.delivered
    # Los derivados del edge van después, con su propio dispositivo (ADR-0017).
    edge = report.journal[len(report.delivered) :]
    assert edge
    assert {e.device_id for e in edge} == {runner.EDGE_DEVICE_ID}
    assert report.journal_hashes == (sequence_hash(report.journal),) * 2
    assert report.faults_applied == ()
    assert report.journal_checks == runner.JournalChecks(0, 0, True, True)
    assert report.journal_checks.ok


def test_out_of_order_is_delivered_after_the_next_and_replayed_in_order(
    s06: dict[str, Any],
) -> None:
    report = run_scenario(_with_faults(s06, "out_of_order", None, None), replays=1)
    assert [e.sequence for e in report.delivered] == [1, 0, 2]
    assert [e.sequence for e in _inputs(report.journal)] == [0, 1, 2]
    assert report.faults_applied == ("out_of_order en events[0]",)
    assert report.journal_checks.ok


def test_consecutive_out_of_order_each_goes_right_after_its_successor(
    s06: dict[str, Any],
) -> None:
    report = run_scenario(_with_faults(s06, "out_of_order", "out_of_order", None), replays=1)
    assert [e.sequence for e in report.delivered] == [2, 1, 0]
    assert [e.sequence for e in _inputs(report.journal)] == [0, 1, 2]


def test_out_of_order_on_last_event_is_a_contract_violation(s06: dict[str, Any]) -> None:
    with pytest.raises(ContractViolation) as info:
        run_scenario(_with_faults(s06, None, "out_of_order"), replays=1)
    assert info.value.issues[0].path == "$.events[1].fault"


def test_crash_before_commit_redelivers_to_a_new_boot(s06: dict[str, Any]) -> None:
    report = run_scenario(_with_faults(s06, None, "crash_before_commit", None), replays=1)
    assert report.faults_applied == ("crash_before_commit en events[1]",)
    # La entrega que murió y la re-entrega son el mismo evento.
    assert report.delivered[1] == report.delivered[2]
    assert [e.sequence for e in _inputs(report.journal)] == [0, 1, 2]
    # Tras el reinicio la fuente tiene otro ``boot_id`` y sigue la secuencia persistida.
    inputs = _inputs(report.journal)
    assert inputs[2].boot_id != inputs[0].boot_id
    assert report.journal_checks.ok


def test_crash_after_commit_redelivery_is_a_duplicate(s06: dict[str, Any]) -> None:
    report = run_scenario(_with_faults(s06, "crash_after_commit", None), replays=1)
    assert report.delivered[0] == report.delivered[1]
    assert [e.sequence for e in _inputs(report.journal)] == [0, 1]
    inputs = _inputs(report.journal)
    assert inputs[1].boot_id != inputs[0].boot_id
    assert report.journal_checks.ok


def test_faults_are_deterministic_across_replays(s06: dict[str, Any]) -> None:
    scenario = _with_faults(s06, "crash_before_commit", "duplicate", "out_of_order", None)
    report = run_scenario(scenario)
    assert report.deterministic
    assert len(set(report.journal_hashes)) == 1


def test_journal_divergence_breaks_determinism(
    s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner._replay
    calls = {"n": 0}

    def drop_journal(scenario: Any, start: datetime, workdir: Any, cloud: Any) -> Any:
        calls["n"] += 1
        result = real(scenario, start, workdir, cloud)
        return dataclasses.replace(result, journal=result.journal[: calls["n"] % 2])

    monkeypatch.setattr(runner, "_replay", drop_journal)
    report = run_scenario(validate_scenario(s06))
    assert len(set(report.sequence_hashes)) == 1
    assert report.deterministic is False


def test_checks_report_lost_duplicated_and_disorder(s06: dict[str, Any]) -> None:
    report = run_scenario(validate_scenario(s06), replays=1)
    a, b = _inputs(report.journal)

    class FakeRun:
        acked = frozenset({a.event_id, b.event_id})
        aggregated: frozenset[object] = frozenset()
        conflicts = 0

    lost = runner._checks(FakeRun(), (a,), True)  # type: ignore[arg-type]
    assert (lost.lost, lost.ok) == (1, False)
    dup = runner._checks(FakeRun(), (a, a, b), True)  # type: ignore[arg-type]
    assert dup.duplicated == 1
    assert dup.in_sequence_order is False  # la misma secuencia dos veces
    disorder = runner._checks(FakeRun(), (b, a), True)  # type: ignore[arg-type]
    assert disorder.in_sequence_order is False
    corrupt = runner._checks(FakeRun(), (a, b), False)  # type: ignore[arg-type]
    assert corrupt.ok is False
    FakeRun.conflicts = 1
    conflicted = runner._checks(FakeRun(), (a, b), True)  # type: ignore[arg-type]
    assert (conflicted.conflicts, conflicted.ok) == (1, False)


def test_worst_replay_checks_are_reported(
    s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner._replay
    calls = {"n": 0}

    def corrupt_second(scenario: Any, start: datetime, workdir: Any, cloud: Any) -> Any:
        calls["n"] += 1
        result = real(scenario, start, workdir, cloud)
        return dataclasses.replace(result, intact=result.intact and calls["n"] != 2)

    monkeypatch.setattr(runner, "_replay", corrupt_second)
    report = run_scenario(validate_scenario(s06))
    assert report.journal_checks.integrity_ok is False


def test_unreadable_journal_reports_integrity_failure(
    s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    real_open = runner.SqliteEventStore.open
    opens = {"n": 0}

    def open_then_fail(path: Any, **kwargs: Any) -> Any:
        opens["n"] += 1
        if opens["n"] == 2:  # la reapertura de verificación
            raise runner.StoreError("corrupta")
        return real_open(path, **kwargs)

    monkeypatch.setattr(runner.SqliteEventStore, "open", open_then_fail)
    report = run_scenario(validate_scenario(s06), replays=1)
    assert report.journal == ()
    assert report.journal_checks.integrity_ok is False
    assert report.journal_checks.lost == 2


def test_conflicting_delivery_is_counted(s06: dict[str, Any]) -> None:
    report = run_scenario(validate_scenario(s06), replays=1)
    first, _ = _inputs(report.journal)
    # Otra entrega con la misma secuencia y otro ``event_id`` es un conflicto, no un ACK.
    run_state = runner._Run.__new__(runner._Run)
    run_state.delivered = []
    run_state.acked = set()
    run_state.conflicts = 0
    run_state.projection = _Live()  # type: ignore[assignment]

    class Store:
        def receive(self, _event: Any) -> Any:
            return Receipt(first.event_id, ReceiptStatus.CONFLICT)

        def process_inbox(self) -> int:
            return 0

        def is_aggregated(self, event_id: object) -> bool:
            return False

    run_state.store = Store()  # type: ignore[assignment]
    assert run_state.send(first) is True
    assert (run_state.conflicts, run_state.acked) == (1, set())


def test_data_dir_keeps_one_base_per_replay(s06: dict[str, Any], tmp_path: Path) -> None:
    report = run_scenario(validate_scenario(s06), replays=2, data_dir=tmp_path)
    assert report.deterministic
    for n in (1, 2):
        (base,) = tmp_path.glob(f"replay-{n}-*/journal.sqlite3")
        assert base.is_file()
    # Reutilizar ``data_dir`` crea otra base: nunca mezcla corridas.
    again = run_scenario(validate_scenario(s06), replays=1, data_dir=tmp_path)
    assert again.journal == report.journal
    assert len(list(tmp_path.glob("replay-1-*"))) == 2


def test_data_dir_open_to_others_is_unsafe(s06: dict[str, Any], tmp_path: Path) -> None:
    # ADV-0003-55: el directorio de datos tiene que ser 0700 como el de cada replay.
    from guardian_adapters.sqlite_store import UnsafePath

    data = tmp_path / "datos"
    data.mkdir()
    data.chmod(0o755)
    with pytest.raises(UnsafePath, match=r"^el directorio de datos da acceso a grupo u otros"):
        run_scenario(validate_scenario(s06), replays=1, data_dir=data)
    assert list(data.iterdir()) == []


def test_quarantined_rows_make_the_journal_not_intact(
    s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from guardian_adapters.sqlite_store import Quarantined, SqliteEventStore

    monkeypatch.setattr(
        SqliteEventStore, "quarantined", lambda _self: [Quarantined("motivo", b"x")]
    )
    report = run_scenario(validate_scenario(s06), replays=1)
    assert report.journal_checks.integrity_ok is False
    assert not report.journal_checks.ok


@pytest.mark.parametrize(
    ("status", "acked", "aggregated"),
    [
        (ReceiptStatus.ACCEPTED, True, False),
        (ReceiptStatus.DUPLICATE, True, False),
        (ReceiptStatus.AGGREGATED, False, True),
        (ReceiptStatus.REFUSED, False, False),
    ],
)
def test_send_tracks_acks_by_status(
    s06: dict[str, Any], status: ReceiptStatus, acked: bool, aggregated: bool
) -> None:
    event = _inputs(run_scenario(validate_scenario(s06), replays=1).journal)[0]

    class FakeStore:
        def receive(self, e: object) -> Receipt:
            return Receipt(event.event_id, status)

        def process_inbox(self) -> int:
            return 0

        def is_aggregated(self, event_id: object) -> bool:
            return False

    run = SimpleNamespace(
        delivered=[],
        store=FakeStore(),
        acked=set(),
        aggregated=set(),
        conflicts=0,
        live=_Live,
    )
    assert runner._Run.send(run, event) is True  # type: ignore[arg-type]
    assert (event.event_id in run.acked, event.event_id in run.aggregated) == (acked, aggregated)
    assert run.conflicts == 0


def test_aggregated_acks_count_through_their_summary(s06: dict[str, Any]) -> None:
    a, b = _inputs(run_scenario(validate_scenario(s06), replays=1).journal)

    class FakeRun:
        acked = frozenset({a.event_id, b.event_id})
        aggregated = frozenset({b.event_id})
        conflicts = 0

    # Sin resumen que lo cuente, el agregado es un ACK perdido (ADV-0005-54).
    assert runner._checks(FakeRun(), (a,), True).lost == 1  # type: ignore[arg-type]
    payload = {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1}
    aggregate = {
        "count": 1,
        "first_occurred_at": a.occurred_at,
        "last_occurred_at": a.occurred_at,
        "window_started_at": a.occurred_at,
        "window_s": 600,
    }
    summary = a.model_copy(
        update={
            "schema_version": "1.1",
            "event_type": "identity.failed",
            "source": "edge",
            "payload": {**payload, "aggregate": aggregate},
        }
    )
    assert runner._checks(FakeRun(), (summary,), True).lost == 0  # type: ignore[arg-type]
    assert runner._summary_count(a) == 0


def test_duplicate_of_an_aggregate_counts_as_aggregated(s06: dict[str, Any]) -> None:
    event = _inputs(run_scenario(validate_scenario(s06), replays=1).journal)[0]

    class FakeStore:
        def receive(self, e: object) -> Receipt:
            return Receipt(event.event_id, ReceiptStatus.DUPLICATE)

        def process_inbox(self) -> int:
            return 0

        def is_aggregated(self, event_id: object) -> bool:
            return event_id == event.event_id

    run = SimpleNamespace(
        delivered=[],
        store=FakeStore(),
        acked=set(),
        aggregated=set(),
        conflicts=0,
        live=_Live,
    )
    assert runner._Run.send(run, event) is True  # type: ignore[arg-type]
    assert (run.acked, run.aggregated) == (set(), {event.event_id})


def test_too_many_ticks_in_a_gap_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    # Cada tic quita su plazo; si no lo hiciera, el runner no se queda en un bucle.
    from guardian_contracts import load_scenario

    monkeypatch.setattr(runner, "_MAX_TICKS_PER_GAP", 0)
    s10 = Path(__file__).resolve().parents[3] / "scenarios" / "S10_door_sensor_stuck_open.json"
    with pytest.raises(RuntimeError, match=r"^demasiados tics en un hueco"):
        run_scenario(load_scenario(s10), replays=1)


def test_a_tick_the_store_does_not_accept_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    # V0011-03: si ``tick`` no escribe, el runner no atribuye el tic anterior a este plazo.
    from guardian_contracts import load_scenario
    from guardian_edge.projection import LiveProjection

    monkeypatch.setattr(LiveProjection, "tick", lambda self, now: False)
    s10 = Path(__file__).resolve().parents[3] / "scenarios" / "S10_door_sensor_stuck_open.json"
    with pytest.raises(RuntimeError, match=r"^el store no aceptó el clock\.tick de 20"):
        run_scenario(load_scenario(s10), replays=1)
