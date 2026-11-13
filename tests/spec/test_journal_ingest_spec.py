"""Especificación de `IngestPipeline` y de `first_sequence` en la fuente simulada.

Fuente: SPRINT-02-PLAN §4.3 y §4.4, ADR-0003 (un solo escritor; ACK después del commit),
PROTOCOLO_EVENTOS §3.1 y QUALITY_GATES (cola acotada que nunca descarta en silencio).

Para llenar la cola de forma determinista se detiene el hilo escritor dentro del commit
con el `fault_hook` del store (que se llama en el hilo que hace la transacción); nunca se
depende de tiempos.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from guardian_adapters import sqlite_store
from guardian_adapters.simulated import (
    SIMULATION_IDENTITY,
    SimulatedPortInputs,
    SimulatedSensorSource,
)
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_edge import ingest

pytestmark = pytest.mark.spec

# Se importa el módulo (no sus nombres) para que el orden de imports no dependa de que exista.
Receipt = sqlite_store.Receipt
ReceiptStatus = sqlite_store.ReceiptStatus
SqliteEventStore = sqlite_store.SqliteEventStore
IngestPipeline = ingest.IngestPipeline

WAIT_S = 20.0


# ---------------------------------------------------------------------------
# Fuente simulada: first_sequence
# ---------------------------------------------------------------------------


def _source(**kwargs: Any) -> SimulatedSensorSource:
    clock: VirtualClock[int] = VirtualClock(datetime(2026, 1, 1, tzinfo=UTC))
    return SimulatedSensorSource(SIMULATION_IDENTITY, clock, DeterministicIdGenerator(7), **kwargs)


def test_first_sequence_defaults_to_zero() -> None:
    source = _source()
    assert source.emit("ignition.changed", {"ignition_on": True}).sequence == 0
    assert source.emit("ignition.changed", {"ignition_on": False}).sequence == 1


@pytest.mark.parametrize("first", [0, 1, 41, 2**53 - 2])
def test_first_sequence_sets_the_first_sequence(first: int) -> None:
    source = _source(first_sequence=first)
    assert source.emit("ignition.changed", {"ignition_on": True}).sequence == first
    assert source.emit("motion.changed", {"moving": False, "speed_kph": 0}).sequence == first + 1


def test_first_sequence_is_shared_with_port_inputs() -> None:
    source = _source(first_sequence=10)
    ports = SimulatedPortInputs(source)
    assert source.emit("ignition.changed", {"ignition_on": True}).sequence == 10
    applied = {"config_version": 1, "sha256": "0" * 64, "signed_by": "key-sim-config"}
    assert ports.emit("config.applied", applied).sequence == 11
    assert source.emit("ignition.changed", {"ignition_on": False}).sequence == 12


def test_first_sequence_with_boot_id() -> None:
    boot = UUID("00000000-0000-4000-8000-00000000b001")
    source = _source(boot_id=boot, first_sequence=3)
    event = source.emit("ignition.changed", {"ignition_on": True})
    assert event.boot_id == boot
    assert event.sequence == 3


@pytest.mark.parametrize("bad", [-1, True, False, 1.0, 2.5, "1", None, -(2**60)])
def test_first_sequence_rejects_non_natural_integers(bad: object) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 (el plan solo fija ValueError)
        _source(first_sequence=bad)


# ---------------------------------------------------------------------------
# IngestPipeline
# ---------------------------------------------------------------------------


class Gate:
    """`fault_hook` que retiene el primer commit hasta que el test lo suelte."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.log: list[tuple[str, Any]] = []
        self._lock = threading.Lock()
        self._held = False

    def __call__(self, stage: str) -> None:
        with self._lock:
            self.log.append(("hook", stage))
            hold = stage == "before_commit" and not self._held
            if hold:
                self._held = True
        if hold:
            self.entered.set()
            assert self.release.wait(WAIT_S), "el test no soltó el commit retenido"

    def record(self, item: Any) -> None:
        with self._lock:
            self.log.append(("cb", item))


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


@pytest.fixture
def store(db: Path, spec: SimpleNamespace) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as opened:
        yield opened


def test_offer_persists_and_calls_back_after_commit(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    receipts: list[Receipt] = []
    done = threading.Event()
    lock = threading.Lock()

    def on_persisted(receipt: Receipt) -> None:
        with lock:
            receipts.append(receipt)
            if len(receipts) == 5:
                done.set()

    events = [spec.journal_event(n) for n in range(5)]
    pipeline = IngestPipeline(store, capacity=10, batch_size=2)
    pipeline.start()
    try:
        for event in events:
            assert pipeline.offer(event, on_persisted) is True
        assert done.wait(WAIT_S)
    finally:
        pipeline.stop()
    assert sorted(r.event_id for r in receipts) == sorted(e.event_id for e in events)
    assert all(r.status == ReceiptStatus.ACCEPTED for r in receipts)
    assert pipeline.persisted == 5
    assert pipeline.rejected_full == 0
    assert store.inbox_pending() + store.journal_count() == 5


def test_stop_drains_what_was_already_accepted(
    store: SqliteEventStore, spec: SimpleNamespace
) -> None:
    pipeline = IngestPipeline(store, capacity=200, batch_size=16)
    pipeline.start()
    accepted = sum(pipeline.offer(spec.journal_event(n)) for n in range(150))
    pipeline.stop()
    assert accepted == 150
    assert pipeline.persisted == 150
    assert pipeline.rejected_full == 0
    assert store.inbox_pending() + store.journal_count() == 150
    assert store.next_sequence("sim-device-01") == 150


def test_full_queue_rejects_explicitly_and_the_source_keeps_the_event(
    db: Path, spec: SimpleNamespace
) -> None:
    gate = Gate()
    capacity = 3
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1), fault_hook=gate) as store:
        gate.log.clear()
        pipeline = IngestPipeline(store, capacity=capacity, batch_size=1)
        pipeline.start()
        try:
            events = [spec.journal_event(n) for n in range(capacity + 2)]
            assert pipeline.offer(events[0], gate.record) is True
            assert gate.entered.wait(WAIT_S), "el escritor debía tomar el primer evento"
            # El escritor está retenido dentro del commit: la cola admite `capacity` más.
            for event in events[1 : capacity + 1]:
                assert pipeline.offer(event, gate.record) is True
            rejected = events[capacity + 1]
            assert pipeline.offer(rejected, gate.record) is False
            assert pipeline.rejected_full == 1
            assert pipeline.persisted == 0
            assert not [item for item in gate.log if item[0] == "cb"]
            gate.release.set()
            # La fuente conservó el rechazado y lo vuelve a ofrecer cuando hay lugar.
            for _ in range(10_000):
                if pipeline.offer(rejected, gate.record):
                    break
                threading.Event().wait(0.001)
            else:
                pytest.fail("la cola nunca volvió a tener lugar")
        finally:
            gate.release.set()
            pipeline.stop()
        assert pipeline.persisted == capacity + 2
        assert store.inbox_pending() + store.journal_count() == capacity + 2
        assert store.receive(rejected).status == ReceiptStatus.DUPLICATE
    callbacks = [item[1] for item in gate.log if item[0] == "cb"]
    assert sorted(r.event_id for r in callbacks) == sorted(e.event_id for e in events)
    # Cada callback va después de un commit confirmado.
    first_after = next(i for i, item in enumerate(gate.log) if item == ("hook", "after_commit"))
    first_cb = next(i for i, item in enumerate(gate.log) if item[0] == "cb")
    assert first_after < first_cb
    commits_before_each_cb = [
        sum(1 for item in gate.log[:i] if item == ("hook", "after_commit"))
        for i, item in enumerate(gate.log)
        if item[0] == "cb"
    ]
    assert all(c >= 1 for c in commits_before_each_cb)


def test_rejected_offer_is_counted_and_not_persisted(db: Path, spec: SimpleNamespace) -> None:
    gate = Gate()
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1), fault_hook=gate) as store:
        pipeline = IngestPipeline(store, capacity=1, batch_size=1)
        pipeline.start()
        try:
            assert pipeline.offer(spec.journal_event(0)) is True
            assert gate.entered.wait(WAIT_S)
            assert pipeline.offer(spec.journal_event(1)) is True
            results = [pipeline.offer(spec.journal_event(n)) for n in range(2, 6)]
            assert results == [False] * 4
            assert pipeline.rejected_full == 4
        finally:
            gate.release.set()
            pipeline.stop()
        assert pipeline.persisted == 2
        assert store.inbox_pending() + store.journal_count() == 2
        assert store.next_sequence("sim-device-01") == 2
