"""L2: fuente simulada → ``IngestPipeline`` → journal SQLite real → ``LiveProjection``
→ derivados en el journal; reinicio y replay → mismo estado (ADR-0017)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from guardian_adapters.simulated import SIMULATION_IDENTITY, SimulatedSensorSource
from guardian_adapters.sqlite_store import Receipt, SqliteEventStore
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_domain.reducer import fold
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
    state_hash,
)
from guardian_edge.ingest import IngestPipeline
from guardian_edge.projection import EdgeIdentity, LiveProjection, reduction_stream

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def test_pipeline_projection_restart_and_replay(tmp_path: Path) -> None:
    db = tmp_path / "edge" / "journal.sqlite3"
    clock: VirtualClock[int] = VirtualClock(T0)
    sensors = SimulatedSensorSource(SIMULATION_IDENTITY, clock, DeterministicIdGenerator(7))
    edge = EdgeIdentity(
        SIMULATION_IDENTITY.tenant_id,
        SIMULATION_IDENTITY.vehicle_id,
        "sim-edge-01",
        sensors.boot_id,
    )
    with SqliteEventStore.open(db, boot_id=sensors.boot_id, clock=clock) as store:
        live = LiveProjection(store, initial=_initial(), edge=edge)
        pipeline = IngestPipeline(store, capacity=8, batch_size=2)
        done = threading.Semaphore(0)

        def acked(_: Receipt) -> None:
            done.release()

        pipeline.start()
        clock.advance(timedelta(seconds=5))
        tamper = sensors.emit("tamper.detected", {"sensor_id": "enc-1", "kind": "enclosure_open"})
        clock.advance(timedelta(seconds=5))
        lost = sensors.emit("connectivity.gnss_lost", {"link": "gnss", "signal_dbm": None})
        for event in (tamper, lost):
            assert pipeline.offer(event, acked)
        for _ in range(2):
            assert done.acquire(timeout=10)
        pipeline.stop()
        store.process_inbox()
        assert live.catch_up() == 2
        assert live.state.security is SecurityState.SUSPICIOUS
        assert live.state.connectivity is ConnectivityState.DEGRADED
        # El tic vence la sospecha sin eventos nuevos.
        due = live.next_deadline()
        assert due is not None
        assert live.tick(due)
        assert live.state.security is SecurityState.NORMAL
        written = [e.event.event_type for e in store.journal_since()]
        assert written.count("security.state_changed") == 3
        assert written.count("clock.tick") == 1
        before = state_hash(live.state)
    # Reinicio del edge: la proyección nueva no reescribe nada y llega al mismo estado.
    with SqliteEventStore.open(db, boot_id=DeterministicIdGenerator(8).next_uuid()) as store:
        rows = store.journal_count()
        again = LiveProjection(store, initial=_initial(), edge=edge)
        assert store.journal_count() == rows
        assert state_hash(again.state) == before
        final, _ = fold(_initial(), reduction_stream(store, edge.vehicle))
        assert state_hash(final) == before
