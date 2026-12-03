"""Propiedades de la proyección viva con hypothesis: INV-01, INV-02, INV-03 e INV-04.

Fuente: SPRINT-03-PLAN §6.1 (lo que ve el reducer en vivo es lo mismo que ve el replay del
mismo store, también después de un reinicio; un derivado repetido o perdido rompe la
auditoría), §6.5, §6.8 ("estado vivo igual al de replay (propiedad con hypothesis sobre
secuencias de entrada)"; "INV-01, INV-02, INV-03 e INV-04 sobre la proyección viva"),
ADR-0017 decisiones 1 a 3 y METODOLOGIA §9.

Cada ejemplo usa un store SQLite real en un directorio temporal propio. Las secuencias se
generan paso a paso con `st.data()`: entregas en lotes de tamaño variable con `catch_up`,
`tick` en un instante cualquiera, reinicios (cerrar y volver a abrir el store y construir
otra proyección) y pánicos en conflicto (secuencia ya usada).

Cuarta pasada: ADR-0017, Consecuencias, dice ahora que el estado vivo es igual al de reducir
`reduction_stream` del mismo store también con una ventana de inundación abierta
(ADV-0011-10). La exclusión de ese caso se quitó: `test_property_live_state_equals_replay_
with_open_flood_windows` corre con un presupuesto chico, donde los `tamper.detected` quedan
agregados en una ventana abierta. Solo la copia en un store nuevo se salta con una ventana
abierta, porque un store nuevo no tiene los eventos agregados (no es una cuestión de orden).

Las ambigüedades se marcan con `AMBIGÜEDAD S3B-NN` (lista en el informe del especificador).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import hypothesis
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

pytestmark = pytest.mark.spec

PROPS = settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[
        HealthCheck.too_slow,
        HealthCheck.data_too_large,
        HealthCheck.function_scoped_fixture,
    ],
)
KINDS = (
    "door.opened",
    "door.closed",
    "tamper.detected",
    "power.main_lost",
    "power.main_restored",
    "motion.changed",
    "identity.authenticated",
    "identity.failed",
    "panic.pressed",
    "close",
    "acknowledge",
    "connectivity.cellular_lost",
    "connectivity.gnss_lost",
    "connectivity.restored",
    "camera.person_detected",
    "ignition.changed",
)
OPS = ("event", "event", "event", "event", "flush", "tick", "restart", "conflict")
DELTAS = [0, 1, 5, 30, 121, 400, 601, 1801, -30]
OWN = ("sim-tenant", "sim-vehicle-01")  # AMBIGÜEDAD S3B-50: `(tenant_id, vehicle_id)`
SIGNALS = ("connectivity.cellular_lost", "connectivity.gnss_lost", "connectivity.restored")


class Run:
    """Una corrida viva: store, proyección y feed, con reinicios."""

    def __init__(
        self,
        lk: SimpleNamespace,
        root: Path,
        start_params: dict[str, Any],
        policy: Any = None,
    ) -> None:
        self.lk = lk
        self.db = root / "data" / "journal.db"
        self.params = start_params
        self.policy = policy
        self.boot = 1
        self.store = lk.open_store(self.db, self.boot, policy=policy)
        self.live = lk.project(self.store, self.start())
        self.feed = lk.feed()
        self.clock = 0.0
        self.batch: list[Any] = []

    def start(self) -> Any:
        return self.lk.rk.initial(**self.params)

    def flush(self) -> None:
        if self.batch:
            self.lk.deliver(self.store, *self.batch)
            self.batch = []
        self.live.catch_up()

    def restart(self) -> None:
        self.flush()
        self.store.close()
        self.boot += 1
        self.store = self.lk.open_store(self.db, self.boot, policy=self.policy)
        self.live = self.lk.project(self.store, self.start())
        self.live.catch_up()

    def tick(self) -> None:
        self.flush()
        self.live.tick(self.lk.at(self.clock))

    def conflict(self) -> None:
        if self.feed.sequence == 0:
            return
        self.flush()
        panic = self.feed.ev("panic.pressed", self.clock, sequence=0, input_id="panic-x")
        self.store.receive(panic)
        self.live.catch_up()

    def close(self) -> None:
        self.flush()
        self.store.close()


def _event(run: Run, data: Any, kind: str) -> Any:  # noqa: PLR0911 - un caso por tipo
    draw, feed, t = data.draw, run.feed, run.clock
    if kind in ("door.opened", "door.closed"):
        return feed.ev(kind, t, sensor_id=draw(st.sampled_from(["door-a", "door-b"])))
    if kind == "tamper.detected":
        return feed.ev(kind, t, sensor_id=draw(st.sampled_from(["tamper-a", "tamper-b"])))
    if kind == "motion.changed":
        moving = draw(st.booleans())
        return feed.ev(kind, t, moving=moving, speed_kph=40 if moving else 0)
    if kind == "identity.authenticated":
        return feed.login(t, draw(st.sampled_from([1, 2])))
    if kind == "identity.failed":
        return feed.ev(kind, t, attempt_count=draw(st.integers(1, 4)))
    if kind == "panic.pressed":
        return feed.ev(kind, t, input_id=draw(st.sampled_from(["panic-a", "panic-b"])))
    if kind in ("close", "acknowledge"):
        incidents = run.live.state.incidents
        target = (
            draw(st.sampled_from(incidents)).incident_id
            if incidents
            else UUID("00000000-0000-4000-8000-00000000dead")
        )
        if kind == "close":
            return feed.close(t, target)
        return feed.ev(
            "incident.action",
            t,
            incident_id=str(target),
            action="acknowledge",
            actor_kind="driver",
            actor_ref=run.lk.rk.driver_ref,
            session_id=str(run.lk.rk.session_uuid(draw(st.sampled_from([1, 2])))),
            channel="local",
        )
    if kind == "connectivity.cellular_lost":
        return feed.ev(kind, t, link="cellular", signal_dbm=None)
    if kind == "connectivity.gnss_lost":
        return feed.ev(kind, t, link="gnss", signal_dbm=None)
    if kind == "connectivity.restored":
        return feed.ev(kind, t, link=draw(st.sampled_from(["cellular", "gnss"])), signal_dbm=-90)
    if kind == "camera.person_detected":
        return feed.ev(kind, t, confidence=draw(st.floats(0, 1)))
    return feed.ev(kind, t)


def _play(run: Run, data: Any, steps: int, kinds: tuple[str, ...] = KINDS) -> None:
    for _ in range(steps):
        run.clock = max(0.0, run.clock + data.draw(st.sampled_from(DELTAS)))
        op = data.draw(st.sampled_from(OPS))
        if op == "flush":
            run.flush()
        elif op == "tick":
            run.tick()
        elif op == "restart":
            run.restart()
        elif op == "conflict":
            run.conflict()
        else:
            run.batch.append(_event(run, data, data.draw(st.sampled_from(kinds))))
    run.flush()


def _start_params(data: Any) -> dict[str, Any]:
    return {
        "parked": data.draw(st.booleans()),
        "driver": data.draw(st.booleans()),
        "connectivity": data.draw(st.sampled_from([None, "OFFLINE"])),
    }


def _initial_params(lk: SimpleNamespace, params: dict[str, Any]) -> dict[str, Any]:
    out = dict(params)
    if out.get("connectivity") is not None:
        out["connectivity"] = lk.rk.C(out["connectivity"])
    return out


def _check_inv03(lk: SimpleNamespace, store: Any) -> None:
    """INV-03: toda traza apunta a eventos de entrada que existen (en el journal o como P0
    en conflicto, citado con `ConflictMark.cited_id`, el `event_id` con que sale a la nube:
    decisión de ian del 2026-12-03, ADV-0013-01/-54), nunca a un derivado ni a sí misma;
    todo cierre a un `close` de operador por `remote_signed` del mismo incidente."""
    journal = lk.journal(store)
    by_id = {e.event_id: e for e in journal}
    inputs = {e.event_id for e in journal if e.event_type not in lk.derived_types}
    inputs |= {m.cited_id for m in store.p0_conflict_marks()}
    derived = lk.derived(store)
    assert len({e.event_id for e in derived}) == len(derived), "derivado repetido"
    for event in derived:
        assert event.causation_id in inputs
        assert event.event_id not in inputs
        payload = event.payload
        causes: list[str] = []
        if event.event_type == "security.state_changed":
            causes = list(payload["cause_event_ids"])
        elif event.event_type.startswith("incident."):
            causes = list(payload["source_event_ids"])
        assert {UUID(c) for c in causes} <= inputs
        assert str(event.event_id) not in causes
        if event.event_type == "incident.updated" and payload["status"] == "closed":
            action = by_id[UUID(str(payload["action_event_id"]))]
            assert action.event_type == "incident.action"
            assert action.payload["action"] == "close"
            assert action.payload["actor_kind"] == "operator"
            assert action.payload["channel"] == "remote_signed"
            assert action.payload["incident_id"] == payload["incident_id"]


def _check_inv01(lk: SimpleNamespace, store: Any) -> None:
    written = {e.event_type for e in lk.journal(store) if e.device_id == lk.edge_device}
    assert written <= lk.derived_types | {"clock.tick"}


@PROPS
@given(data=st.data())
def test_property_live_state_equals_replay(lk: SimpleNamespace, data: Any) -> None:
    """INV-04: el estado vivo es igual al de replay del mismo store, al de una proyección
    nueva (reinicio) y al de un store nuevo con el mismo journal; el reinicio no escribe nada."""
    params = _initial_params(lk, _start_params(data))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = Run(lk, root / "live", params)
        try:
            _play(run, data, data.draw(st.integers(0, 18)))
            live_hash = lk.state_hash(run.live.state)
            start = run.start()
            assert live_hash == lk.state_hash(lk.replay_state(run.store, start))
            count = run.store.journal_count()
            again = lk.project(run.store, start)
            again.catch_up()
            assert lk.state_hash(again.state) == live_hash
            assert run.store.journal_count() == count
            journal = lk.journal(run.store)
            _check_inv03(lk, run.store)
            _check_inv01(lk, run.store)
            conflicts = [m.event for m in run.store.p0_conflict_marks()]
        finally:
            run.close()
        if conflicts:
            return  # un store nuevo no reproduce las anomalías con `receive` (otra historia)
        with lk.open_store(root / "copy" / "data" / "journal.db") as copy:
            lk.deliver(copy, *journal)
            assert lk.state_hash(lk.replay_state(copy, start)) == live_hash


class _Recorder:
    """Guarda cada elección de `st.data()` para repetirla igual en otra corrida."""

    def __init__(self, data: Any) -> None:
        self.data = data
        self.values: list[Any] = []

    def draw(self, strategy: Any) -> Any:
        value = self.data.draw(strategy)
        self.values.append(value)
        return value


class _Replayer:
    def __init__(self, values: list[Any]) -> None:
        self._values = iter(values)

    def draw(self, _strategy: Any) -> Any:
        return next(self._values)


@PROPS
@given(data=st.data())
def test_property_same_inputs_same_live_result(lk: SimpleNamespace, data: Any) -> None:
    """INV-04 con dos corridas independientes de la misma secuencia (mismas entregas, ticks,
    reinicios y conflictos): mismo estado y mismos derivados. AMBIGÜEDAD S3B-20: no se exige
    el mismo `event_id` del `clock.tick`; se comparan el estado y los derivados que no causa
    un tick."""
    params = _initial_params(lk, _start_params(data))
    steps = data.draw(st.integers(0, 16))
    recorder = _Recorder(data)
    results = []
    for chooser in (recorder, None):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(lk, Path(tmp), params)
            try:
                _play(run, chooser or _Replayer(recorder.values), steps)
                ticks = {e.event_id for e in lk.ticks(run.store)}
                derived = [
                    lk.wire([e])[0] for e in lk.derived(run.store) if e.causation_id not in ticks
                ]
                results.append((lk.state_hash(run.live.state), derived))
            finally:
                run.close()
    assert results[0] == results[1]


@PROPS
@given(data=st.data())
def test_property_signal_loss_never_alerts_live_inv02(lk: SimpleNamespace, data: Any) -> None:
    """INV-02: desde cualquier estado alcanzable, una secuencia solo de `connectivity.*`
    (en lotes, con reinicios) no cambia la seguridad, no abre incidentes y no escribe
    ningún `security.state_changed` de seguridad."""
    params = _initial_params(lk, _start_params(data))
    with tempfile.TemporaryDirectory() as tmp:
        run = Run(lk, Path(tmp), params)
        try:
            _play(run, data, data.draw(st.integers(0, 8)))
            before_security = run.live.state.security
            before_incidents = run.live.state.incidents
            before_derived = {e.event_id for e in lk.derived(run.store)}
            for _ in range(data.draw(st.integers(1, 12))):
                kind = data.draw(st.sampled_from(SIGNALS))
                run.clock += data.draw(st.sampled_from([0, 30, 700, 5000]))
                run.batch.append(_event(run, data, kind))
                if data.draw(st.booleans()):
                    run.flush()
                if data.draw(st.integers(0, 5)) == 0:
                    run.restart()
            run.flush()
            assert run.live.state.security == before_security
            assert run.live.state.incidents == before_incidents
            new = [e for e in lk.derived(run.store) if e.event_id not in before_derived]
            assert {e.event_type for e in new} <= {"security.state_changed"}
            assert all(e.payload["dimension"] == "connectivity" for e in new)
            assert all(e.payload["rule_id"] == "R-020" for e in new)
        finally:
            run.close()


@PROPS
@given(data=st.data())
def test_property_signal_only_history_never_alerts_live_inv02(
    lk: SimpleNamespace, data: Any
) -> None:
    """INV-02 desde el inicio, con ticks: ni `ALERT` ni `INCIDENT` en ningún paso."""
    params = _initial_params(lk, _start_params(data))
    with tempfile.TemporaryDirectory() as tmp:
        run = Run(lk, Path(tmp), params)
        try:
            for _ in range(data.draw(st.integers(1, 15))):
                run.clock += data.draw(st.sampled_from([0, 1, 600, 3600]))
                run.batch.append(_event(run, data, data.draw(st.sampled_from(SIGNALS))))
                if data.draw(st.booleans()):
                    run.tick()
            run.flush()
            seen = {s.state.security for s in run.live.steps}
            assert not seen & {lk.rk.S.ALERT, lk.rk.S.INCIDENT}
            assert run.live.state.incidents == ()
            assert lk.ticks(run.store) == []  # sin plazo no hay tick
        finally:
            run.close()


@PROPS
@given(data=st.data())
def test_property_ticks_only_when_a_deadline_is_due(lk: SimpleNamespace, data: Any) -> None:
    """§6.1: el journal no crece con ticks vacíos; cada `clock.tick` escrito produjo al menos
    una decisión (su paso tiene decisiones)."""
    params = _initial_params(lk, _start_params(data))
    with tempfile.TemporaryDirectory() as tmp:
        run = Run(lk, Path(tmp), params)
        try:
            _play(run, data, data.draw(st.integers(0, 18)))
            ticks = {e.event_id for e in lk.ticks(run.store)}
            stream = list(lk.projection.reduction_stream(run.store))
            fresh = lk.project(run.store, run.start())
            for event, step in zip(stream, fresh.steps, strict=True):
                if event.event_id in ticks:
                    assert step.decisions, "tick sin decisión"
        finally:
            run.close()


@PROPS
@given(data=st.data())
def test_property_live_state_equals_replay_with_open_flood_windows(
    lk: SimpleNamespace, data: Any
) -> None:
    """ADR-0017, Consecuencias (cuarta pasada, ADV-0011-10): con un presupuesto chico los
    `tamper.detected` quedan agregados en una ventana abierta y su evidencia es
    provisional. El estado vivo es igual al de replay del mismo store y al de una
    proyección nueva; la evidencia provisional no deja derivados (INV-03) y el reinicio no
    escribe nada."""
    from guardian_domain.retention import RetentionPolicy

    general = data.draw(st.sampled_from([0, 1500, 4000]))
    policy = RetentionPolicy(
        total_bytes=general + 20_000, p0_reserve_bytes=20_000, critical_reserve_bytes=0
    )
    params = _initial_params(lk, _start_params(data))
    with tempfile.TemporaryDirectory() as tmp:
        run = Run(lk, Path(tmp), params, policy)
        try:
            _play(run, data, data.draw(st.integers(0, 14)))
            for sensor in ("tamper-a", "tamper-b", "tamper-c"):
                run.clock += data.draw(st.sampled_from([0, 5, 60]))
                run.batch.append(run.feed.ev("tamper.detected", run.clock, sensor_id=sensor))
                if data.draw(st.booleans()):
                    run.flush()
            _play(run, data, data.draw(st.integers(0, 6)))
            start = run.start()
            live_hash = lk.state_hash(run.live.state)
            assert live_hash == lk.state_hash(lk.replay_state(run.store, start))
            count = run.store.journal_count()
            again = lk.project(run.store, start)
            again.catch_up()
            assert lk.state_hash(again.state) == live_hash
            assert run.store.journal_count() == count
            _check_inv03(lk, run.store)
            _check_inv01(lk, run.store)
            synthetic = {e.event_id for e in lk.projection.flood_evidence(run.store, OWN)}
            hypothesis.event(f"evidencia provisional: {bool(synthetic)}")
            assert not {e.causation_id for e in lk.derived(run.store)} & synthetic
            run.restart()
            assert lk.state_hash(run.live.state) == live_hash
            assert run.store.journal_count() == count
        finally:
            run.close()
