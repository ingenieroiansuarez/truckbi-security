"""L1: casos que el mutation testing (G08) mostró sin verificar en ``guardian_edge``."""

from __future__ import annotations

import copy
import re
import threading
from pathlib import Path
from typing import Any

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import ContractViolation, GuardianEvent, validate_scenario
from guardian_edge import runner
from guardian_edge.ingest import IngestPipeline
from guardian_edge.runner import run_scenario

CONFIG = {"config_version": 1, "sha256": "a" * 64, "signed_by": "key-sim"}


def _scenario(s06: dict[str, Any], events: list[dict[str, Any]]) -> Any:
    data = copy.deepcopy(s06)
    data["events"] = events
    return validate_scenario(data)


def _gnss(at: int, fault: str | None = None) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "at_seconds": at,
        "event_type": "connectivity.gnss_lost",
        "payload": {"link": "gnss"},
    }
    if fault is not None:
        spec["fault"] = fault
    return spec


# --- runner -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fault", "point"),
    [("crash_before_commit", "before_commit"), ("crash_after_commit", "after_commit")],
)
def test_crash_fault_kills_at_its_own_point(
    s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch, fault: str, point: str
) -> None:
    seen: list[str] = []

    class Recorded(runner._SimulatedCrashError):
        def __init__(self, where: str) -> None:
            seen.append(where)
            super().__init__(where)

    monkeypatch.setattr(runner, "_SimulatedCrashError", Recorded)
    run_scenario(_scenario(s06, [_gnss(1, fault), _gnss(2)]), replays=1)
    assert seen == [point]


def test_source_after_crash_uses_the_new_boot_and_keeps_ports(
    s06: dict[str, Any], tmp_path: Path
) -> None:
    events = [
        _gnss(1, "crash_before_commit"),
        _gnss(2),
        {"at_seconds": 3, "event_type": "config.applied", "payload": CONFIG},
    ]
    report = run_scenario(_scenario(s06, events), replays=1, data_dir=tmp_path)
    (db,) = tmp_path.glob("replay-1-*/journal.sqlite3")
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        boots = store.boots()
    first_boot, crash_boot = boots[0], boots[1]
    inputs = [e for e in report.journal if e.device_id != runner.EDGE_DEVICE_ID]
    assert inputs[0].boot_id == first_boot
    # Los eventos emitidos después del reinicio llevan el boot que registró el store.
    assert [e.boot_id for e in inputs[1:]] == [crash_boot, crash_boot]
    assert inputs[-1].event_type == "config.applied"


def test_explicit_source_reaches_the_event(s06: dict[str, Any]) -> None:
    events = [{**_gnss(1), "source": "teltonika"}]
    report = run_scenario(_scenario(s06, events), replays=1)
    assert report.delivered[0].source == "teltonika"


def test_conflicts_accumulate() -> None:
    from guardian_adapters.sqlite_store import Receipt, ReceiptStatus

    event = make_event(0)
    run_state = runner._Run.__new__(runner._Run)
    run_state.delivered = []
    run_state.acked = set()
    run_state.conflicts = 0

    class Live:
        def catch_up(self) -> int:
            return 0

    run_state.projection = Live()  # type: ignore[assignment]

    class Store:
        def receive(self, _event: GuardianEvent) -> Receipt:
            return Receipt(event.event_id, ReceiptStatus.CONFLICT)

        def process_inbox(self) -> int:
            return 0

    run_state.store = Store()  # type: ignore[assignment]
    run_state.send(event)
    run_state.send(event)
    assert run_state.conflicts == 2


def test_runner_messages_are_exact(s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match=r"^replays debe ser un entero >= 1$"):
        run_scenario(_scenario(s06, [_gnss(1)]), replays=0)
    with pytest.raises(ContractViolation) as info:
        run_scenario(_scenario(s06, [_gnss(1), _gnss(2, "out_of_order")]), replays=1)
    assert [(i.path, i.message) for i in info.value.issues] == [
        ("$.events[1].fault", "out_of_order necesita un evento siguiente con el que intercambiarse")
    ]
    with pytest.raises(ContractViolation) as info:
        run_scenario(_scenario(s06, [_gnss(2**53 - 1)]), replays=1)
    assert [(i.path, i.message) for i in info.value.issues] == [
        ("$.events[0].at_seconds", "fuera del rango de fechas soportado")
    ]

    def broken(*_args: object, **_kwargs: object) -> None:
        raise ContractViolation(
            [
                *ContractViolation.single("$.a", "uno").issues,
                *ContractViolation.single("$.b", "dos").issues,
            ]
        )

    monkeypatch.setattr(runner.SimulatedSensorSource, "emit", broken)
    with pytest.raises(ContractViolation) as info:
        run_scenario(_scenario(s06, [_gnss(1)]), replays=1)
    assert (
        info.value.issues[0].message == "el evento armado no cumple el contrato: $.a uno; $.b dos"
    )


def test_store_rejects_a_boot_id_that_is_not_a_uuid(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match=r"^boot_id debe ser UUID, no NoneType$"):
        SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=None)  # type: ignore[arg-type]
    assert not (tmp_path / "j.sqlite3").exists()


# --- ingest -------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path: Path) -> Any:
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT) as s:
        yield s


def test_size_errors_are_exact(store: SqliteEventStore) -> None:
    with pytest.raises(ValueError, match=r"^capacity debe ser un entero >= 1$"):
        IngestPipeline(store, capacity=0, batch_size=1)
    with pytest.raises(ValueError, match=r"^batch_size debe ser un entero >= 1$"):
        IngestPipeline(store, capacity=1, batch_size=0)


def test_start_twice_message_and_writer_thread_name(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=1, batch_size=1)
    pipeline.start()
    try:
        assert "guardian-writer" in {t.name for t in threading.enumerate()}
        with pytest.raises(RuntimeError, match=f"^{re.escape('el pipeline ya arrancó')}$"):
            pipeline.start()
    finally:
        pipeline.stop()
    # Tras ``stop`` se puede volver a arrancar.
    pipeline.start()
    pipeline.stop()


def test_rejections_accumulate(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=1, batch_size=1)
    assert not pipeline.offer(make_event(0))
    assert not pipeline.offer(make_event(1))
    assert pipeline.rejected_stopped == 2
    assert pipeline.rejected_full == 0


def test_queued_events_are_batched_up_to_batch_size_without_loss(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()
    entered = threading.Event()
    sizes: list[int] = []
    real = SqliteEventStore.receive_many

    def gated(self: SqliteEventStore, events: Any) -> Any:
        sizes.append(len(events))
        entered.set()
        gate.wait(5)
        return real(self, events)

    monkeypatch.setattr(SqliteEventStore, "receive_many", gated)
    pipeline = IngestPipeline(store, capacity=100, batch_size=3)
    pipeline.start()
    assert pipeline.offer(make_event(0))
    assert entered.wait(5)
    for seq in range(1, 8):  # quedan en cola mientras el escritor está detenido
        assert pipeline.offer(make_event(seq))
    gate.set()
    pipeline.stop()
    assert sizes == [1, 3, 3, 1]
    assert pipeline.persisted == 8
    assert [e.sequence for e in store.replay()] == list(range(8))


def test_report_defaults_to_clean_journal_checks() -> None:
    report = runner.RunReport("S00", (), (), deterministic=True, pending=())
    assert report.journal_checks == runner.JournalChecks(
        0, 0, in_sequence_order=True, integrity_ok=True, conflicts=0
    )
    assert report.journal_checks.ok
