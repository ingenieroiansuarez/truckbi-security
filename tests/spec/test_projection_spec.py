"""Especificación de `guardian_edge.projection`: `reduction_stream`, `LiveProjection`, los
derivados en el journal, `tick` y `store_health`.

Fuente: SPRINT-03-PLAN §6.5 y §6.6 y ADR-0017:

- `EdgeIdentity(tenant_id, vehicle_id, device_id, boot_id)`: identidad de los derivados
  (`source: edge`).
- `reduction_stream(store)`: filas del journal en orden de `position`; cada marca de conflicto
  justo después de la fila `reduce_after` (cuarta pasada: §6.4 y ADR-0017 decisión 1; §6.5
  todavía dice `after_position`, AMBIGÜEDAD S3B-43); una marca con `reduce_after = None`
  todavía no se reduce; al final, un `InputEvent` sintético por sensor de
  las ventanas de inundación abiertas de `tamper.detected` (`event_id` determinista,
  `occurred_at = started_at`); se saltan los derivados y los eventos de otra identidad de
  vehículo (como `reduce_journal`).
- `LiveProjection(store, *, initial, edge, config)`: al construirse reduce lo que ya hay y no
  reescribe derivados; `catch_up()` reduce lo nuevo, escribe los derivados y devuelve cuántos
  eventos redujo; `state`, `steps`, `health` (el peor entre `state.health` y `store_health`),
  `next_deadline()`; `tick(now)` escribe un `clock.tick` solo con plazo vencido.
- Derivados: `StateChanged` → `security.state_changed`, `IncidentOpened` → `incident.created`,
  `IncidentUpdated` → `incident.updated`, `SensorFaultDetected` → `device.sensor_fault`;
  `ActionRejected` no tiene tipo. `event_id = uuid5(NS_DERIVED, f"{cause}:{i}")`; los de un
  P0 en conflicto, `uuid5(NS_DERIVED, f"{cause}:conflict:{mark_id}:{i}")` con
  `mark_id = ConflictMark.mark_id` (53a061c, resuelve S3B-17 y S3B-40). Para un P0 en
  conflicto, `cause` es el `event_id` con que ese P0 sale a la nube
  (`ConflictMark.cited_id`): el suyo, o uno derivado si repite el de otra fila (decisión de
  ian del 2026-12-03 sobre ADV-0013-01/-54); el P0 sale por el outbox antes que los
  derivados que lo citan. En un
  `incident.updated`, `security_state` es el nivel del vehículo en esa decisión; un cierre
  sale con RECOVERY o NORMAL aunque un pánico del mismo paso lleve después a INCIDENT.
  `causation_id = cause`, `correlation_id` el `incident_id` en los de incidente y `null` en
  los demás, `occurred_at` el reloj de reglas tras el paso, `clock_uncertainty_ms = 0`.
  Cuarta pasada: `sequence` es la siguiente de lo que el edge escribió (sin otras fuentes,
  `store.next_sequence(edge.device_id)`; una ocupada se salta); se escriben juntos los que
  faltan de cada paso; uno ya está si la fila con su `event_id` es ese mismo derivado; si
  es otro evento se prueba `uuid5(NS_DERIVED, f"{id}:{k}")` (hasta 8) y `reasons` da
  `derived_id_taken` (`DEGRADED`) o `derived_id_exhausted` (`FAULT`).
- `steps` guarda los últimos `STEPS_KEPT` = 256; `health` es el peor entre `state.health`,
  `store_health` y `reasons`; `tick` da `False` si el store rechaza el tic y su `event_id`
  es `uuid5(NS_TICK, f"{device}:{boot}:{sequence}")` o el siguiente candidato; con la base
  vuelta atrás la proyección sigue reduciendo y la salud es `FAULT`.
- `flood_evidence(store, owner)`: solo las ventanas cuyo primer evento agregado es del
  vehículo (`FloodWindow.vehicle`).
- `store_health(store) -> (HealthState, motivos)`: `DEGRADED` por `quarantine`, `p0_damaged`,
  `budget`; `FAULT` por `rolled_back`; si no, `HEALTHY`. No entra en `state_hash`.
- INV-01: la proyección no tiene puerto de salida.

AMBIGÜEDAD S3B-12: `NS_DERIVED` y `store_health` se importan de `guardian_edge.projection`.
Las ambigüedades se marcan con `AMBIGÜEDAD S3B-NN` (lista en el informe del especificador).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
from collections import Counter
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid5

import pytest

from guardian_contracts import (
    DERIVED_EVENT_TYPES,
    parse_event,
    serialize_event,
    validate_event,
)

pytestmark = pytest.mark.spec

ALLOWED_WRITTEN = frozenset(
    {
        "security.state_changed",
        "incident.created",
        "incident.updated",
        "device.sensor_fault",
        "clock.tick",
    }
)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


@pytest.fixture
def store(lk: SimpleNamespace, db: Path) -> Iterator[Any]:
    with lk.open_store(db) as opened:
        yield opened


def _decision_types(lk: SimpleNamespace) -> SimpleNamespace:
    r = lk.rk.reducer
    return SimpleNamespace(
        changed=r.StateChanged,
        opened=r.IncidentOpened,
        updated=r.IncidentUpdated,
        fault=r.SensorFaultDetected,
        rejected=r.ActionRejected,
    )


def _ids(values: Any) -> list[str]:
    return [str(v) for v in values]


def _expected_derived(lk: SimpleNamespace, decision: Any) -> tuple[str, dict[str, Any]] | None:
    """Tipo y payload esperados (§6.5) para una decisión; `None` para `ActionRejected`."""
    t = _decision_types(lk)
    if isinstance(decision, t.changed):
        return "security.state_changed", {
            "dimension": str(decision.dimension),
            "from_state": str(decision.from_state),
            "to_state": str(decision.to_state),
            "rule_id": decision.rule_id,
            "rule_version": decision.rule_version,
            "cause_event_ids": _ids(decision.cause_event_ids),
        }
    if isinstance(decision, t.opened):
        incident = decision.incident
        return "incident.created", {
            "incident_id": str(incident.incident_id),
            "kind": incident.kind,
            "severity": incident.severity,
            "status": "open",
            "security_state": str(incident.security_state),
            "rule_id": decision.rule_id,
            "rule_version": decision.rule_version,
            "source_event_ids": _ids(incident.source_event_ids),
        }
    if isinstance(decision, t.updated):
        incident = decision.incident
        payload: dict[str, Any] = {
            "incident_id": str(incident.incident_id),
            "kind": incident.kind,
            "severity": incident.severity,
            "status": str(incident.status),
            "source_event_ids": _ids(incident.source_event_ids),
        }
        if decision.action_event_id is not None:
            payload["action_event_id"] = str(decision.action_event_id)
        else:
            payload["rule_id"] = decision.rule_id
            payload["rule_version"] = decision.rule_version
        return "incident.updated", payload
    if isinstance(decision, t.fault):
        return "device.sensor_fault", {"sensor_id": decision.sensor_id, "fault": decision.fault}
    assert isinstance(decision, t.rejected), decision
    return None


def _check_derived(lk: SimpleNamespace, store: Any, live: Any) -> list[Any]:
    """Cada decisión de cada paso tiene su derivado exacto en el journal, una sola vez."""
    ns = lk.projection.NS_DERIVED
    by_id = {e.event_id: e for e in lk.derived(store)}
    counts = Counter(e.event_id for e in lk.derived(store))
    assert all(n == 1 for n in counts.values()), "derivado repetido"
    expected_ids: list[UUID] = []
    edge = lk.edge()
    for step, cause, mark_id in _steps_with_causes(lk, store, live):
        security_moves = [
            d
            for d in step.decisions
            if isinstance(d, _decision_types(lk).changed) and str(d.dimension) == "security"
        ]
        for index, decision in enumerate(step.decisions):
            expected = _expected_derived(lk, decision)
            if expected is None:
                continue
            event_type, payload = expected
            if mark_id is None:
                event_id = uuid5(ns, f"{cause}:{index}")
            else:
                event_id = uuid5(ns, f"{cause}:conflict:{mark_id}:{index}")
            expected_ids.append(event_id)
            assert event_id in by_id, (event_type, cause, index)
            event = by_id[event_id]
            assert event.event_type == event_type
            assert event.source == "edge"
            assert (event.tenant_id, event.vehicle_id, event.device_id, event.boot_id) == (
                edge.tenant_id,
                edge.vehicle_id,
                edge.device_id,
                edge.boot_id,
            )
            assert event.causation_id == cause
            assert event.clock_uncertainty_ms == 0
            plain = dict(lk_plain(event.payload))
            if event_type == "incident.updated":
                security = plain.pop("security_state")
                if plain["status"] == "closed":
                    assert security in ("RECOVERY", "NORMAL")
                if not security_moves:
                    # Sin transición de seguridad en el paso, el nivel es uno solo.
                    assert security == str(step.state.security)
                assert plain == payload
                assert event.correlation_id == decision.incident.incident_id
            elif event_type == "incident.created":
                assert plain == payload
                assert event.correlation_id == decision.incident.incident_id
            else:
                assert plain == payload
                assert event.correlation_id is None
    assert set(by_id) == set(expected_ids), "derivados de más o de menos"
    return expected_ids


def lk_plain(value: Any) -> Any:
    if hasattr(value, "items"):
        return {k: lk_plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [lk_plain(v) for v in value]
    return value


def _steps_with_causes(lk: SimpleNamespace, store: Any, live: Any) -> list[tuple[Any, UUID, Any]]:
    """`(paso, causa, mark_id)`: `mark_id` es el de la marca de conflicto de ese paso o
    `None`. Las marcas se emparejan con los `InputEvent` en conflicto del orden de reducción
    por `event_id` (el del evento o el `cited_id` de la marca), en el orden de
    `p0_conflict_marks()` (§6.4 y §6.5). La causa de un paso en conflicto es
    `ConflictMark.cited_id`, el `event_id` con que el P0 sale a la nube (decisión de ian del
    2026-12-03, ADV-0013-01/-54)."""
    stream = list(lk.projection.reduction_stream(store))
    assert len(stream) == len(live.steps)
    pending = list(store.p0_conflict_marks())
    out: list[tuple[Any, UUID, Any]] = []
    for step, event in zip(live.steps, stream, strict=True):
        mark_id = None
        cause = event.event_id
        if event.conflict:
            mark = next(m for m in pending if event.event_id in (m.event.event_id, m.cited_id))
            pending.remove(mark)
            mark_id = mark.mark_id
            cause = mark.cited_id
        out.append((step, cause, mark_id))
    return out


# ---------------------------------------------------------------------------
# EdgeIdentity
# ---------------------------------------------------------------------------


def test_edge_identity_fields(lk: SimpleNamespace) -> None:
    edge = lk.edge()
    assert (edge.tenant_id, edge.vehicle_id, edge.device_id, edge.boot_id) == (
        "sim-tenant",
        "sim-vehicle-01",
        lk.edge_device,
        lk.edge_boot,
    )
    with pytest.raises((dataclasses.FrozenInstanceError, AttributeError, TypeError)):
        edge.device_id = "other"


def test_ns_derived_is_a_fixed_uuid(lk: SimpleNamespace) -> None:
    assert isinstance(lk.projection.NS_DERIVED, UUID)
    assert lk.projection.NS_DERIVED != lk.rk.reducer.INCIDENT_NAMESPACE


# ---------------------------------------------------------------------------
# reduction_stream
# ---------------------------------------------------------------------------


def test_stream_of_empty_store(lk: SimpleNamespace, store: Any) -> None:
    assert list(lk.projection.reduction_stream(store)) == []


def test_stream_is_journal_commit_order_as_input_events(lk: SimpleNamespace, store: Any) -> None:
    from guardian_edge.reduction import to_input_event

    feed = lk.feed()
    events = [
        feed.ev("ignition.changed", 0, sequence=2),
        feed.ev("motion.changed", 1, sequence=0, moving=False, speed_kph=0),
        feed.ev("door.opened", 2, sequence=1),
    ]
    for event in events:
        lk.deliver(store, event)
    stream = list(lk.projection.reduction_stream(store))
    assert [e.event_id for e in stream] == [e.event_id for e in events]
    for got, event in zip(stream, events, strict=True):
        assert isinstance(got, lk.rk.reducer.InputEvent)
        assert got.conflict is False
        expected = to_input_event(event)
        assert (got.event_type, got.sequence, got.occurred_at, got.source) == (
            expected.event_type,
            expected.sequence,
            expected.occurred_at,
            expected.source,
        )
        assert dict(got.payload) == dict(expected.payload)


def test_stream_is_the_same_on_every_call(lk: SimpleNamespace, store: Any) -> None:
    feed = lk.feed()
    lk.deliver(store, *[feed.ev("ignition.changed", t) for t in range(4)])
    first = list(lk.projection.reduction_stream(store))
    assert list(lk.projection.reduction_stream(store)) == first


def test_stream_skips_every_derived_type(lk: SimpleNamespace, store: Any, spec: Any) -> None:
    feed = lk.feed(device_id=lk.edge_device)
    derived = [
        feed.ev(event_type, i, payload=spec.valid_payloads[event_type], source="edge")
        for i, event_type in enumerate(sorted(DERIVED_EVENT_TYPES))
    ]
    real = lk.feed(1).ev("ignition.changed", 50)
    lk.deliver(store, *derived, real)
    assert [e.event_id for e in lk.projection.reduction_stream(store)] == [real.event_id]


def test_stream_keeps_clock_tick_and_incident_action(lk: SimpleNamespace, store: Any) -> None:
    feed = lk.feed(device_id=lk.edge_device)
    tick = feed.tick(10)
    action = feed.close(20, UUID("00000000-0000-4000-8000-00000000dead"))
    lk.deliver(store, tick, action)
    assert [e.event_id for e in lk.projection.reduction_stream(store)] == [
        tick.event_id,
        action.event_id,
    ]


@pytest.mark.parametrize("field", ["vehicle_id", "tenant_id"])
def test_stream_skips_another_vehicle_identity(lk: SimpleNamespace, store: Any, field: str) -> None:
    """ADV-0010-59: el primer evento fija el vehículo, como `reduce_journal`. AMBIGÜEDAD
    S3B-13: `reduction_stream(store)` no recibe la identidad del edge."""
    own = lk.feed()
    other = lk.feed(1, device_id="sim-device-02", **{field: f"sim-other-{field[:6]}"})
    events = [own.ev("ignition.changed", 0), other.ev("panic.pressed", 1), own.ev("door.opened", 2)]
    lk.deliver(store, *events)
    assert [e.event_id for e in lk.projection.reduction_stream(store)] == [
        events[0].event_id,
        events[2].event_id,
    ]


def test_stream_places_each_conflict_mark_after_its_row(lk: SimpleNamespace, store: Any) -> None:
    feed = lk.feed()
    early_panic = feed.ev("panic.pressed", 0, sequence=0, input_id="panic-a")
    first = feed.ev("ignition.changed", 1, sequence=0)
    store.receive(first)  # en el inbox: la secuencia 0 ya está usada
    assert store.receive(early_panic).status == lk.store_module.ReceiptStatus.CONFLICT
    lk.deliver(store)
    second = feed.ev("ignition.changed", 2, sequence=1)
    third = feed.ev("ignition.changed", 3, sequence=2)
    lk.deliver(store, second)
    late_panic = feed.ev("panic.pressed", 4, sequence=1, input_id="panic-b")
    store.receive(late_panic)
    lk.deliver(store, third)
    stream = list(lk.projection.reduction_stream(store))
    # Cuarta pasada (§6.4, ADV-0011-01; AMBIGÜEDAD S3B-43): la marca va después de
    # `reduce_after`, la última fila que llegó antes que ella. `early_panic` se registró
    # con `first` todavía en el inbox: va después de `first`, no antes de toda fila.
    assert [e.event_id for e in stream] == [
        first.event_id,
        early_panic.event_id,  # reduce_after = position de `first`
        second.event_id,
        late_panic.event_id,  # inbox vacío: reduce_after = after_position = `second`
        third.event_id,
    ]
    assert [e.conflict for e in stream] == [False, True, False, True, False]
    assert stream[3].event_type == "panic.pressed"
    assert dict(stream[3].payload)["input_id"] == "panic-b"


def _full_policy(lk: SimpleNamespace) -> tuple[Any, Any]:
    """Política sin espacio general: el primer evento P1 la llena y un `tamper.detected`
    queda `AGGREGATED` sin fila (ADR-0012: el tamper agregado se ve en la ventana abierta)."""
    from guardian_domain.retention import RetentionPolicy

    fill = lk.feed(9).ev("ignition.changed", 0)  # secuencia 0 de `sim-device-01`
    size = len(serialize_event(fill))
    policy = RetentionPolicy(
        total_bytes=size + 20_000, p0_reserve_bytes=20_000, critical_reserve_bytes=0
    )
    return policy, fill


def _flooded_store(lk: SimpleNamespace, db: Path, sensors: tuple[str, ...]) -> Any:
    policy, fill = _full_policy(lk)
    store = lk.open_store(db, policy=policy)
    lk.deliver(store, fill)
    feed = lk.feed(1)
    feed.sequence = 1  # después de la secuencia del relleno
    for i, sensor in enumerate(sensors):
        receipt = store.receive(feed.ev("tamper.detected", 5 + i, sensor_id=sensor))
        assert receipt.status == lk.store_module.ReceiptStatus.AGGREGATED
    return store, fill


def test_stream_ends_with_live_flood_evidence(lk: SimpleNamespace, db: Path) -> None:
    store, fill = _flooded_store(lk, db, ("tamper-a", "tamper-b"))
    with store:
        (window,) = store.open_flood_windows()
        assert window.sensor_ids == ("tamper-a", "tamper-b")
        stream = list(lk.projection.reduction_stream(store))
        assert stream[0].event_id == fill.event_id
        synthetic = stream[1:]
        assert len(synthetic) == 2
        assert [e.event_type for e in synthetic] == ["tamper.detected"] * 2
        assert sorted(dict(e.payload)["sensor_id"] for e in synthetic) == ["tamper-a", "tamper-b"]
        assert all(e.occurred_at == window.started_at for e in synthetic)
        assert len({e.event_id for e in synthetic}) == 2
        assert not {e.event_id for e in synthetic} & {e.event_id for e in lk.journal(store)}
        assert [e.event_id for e in lk.projection.reduction_stream(store)] == [
            e.event_id for e in stream
        ]


def test_live_flood_evidence_ids_are_deterministic(lk: SimpleNamespace, tmp_path: Path) -> None:
    ids = []
    for name in ("a", "b"):
        store, _ = _flooded_store(lk, tmp_path / name / "journal.db", ("tamper-a",))
        with store:
            ids.append([e.event_id for e in lk.projection.reduction_stream(store)][1:])
    assert ids[0] == ids[1]
    assert len(ids[0]) == 1


def test_live_flood_evidence_kind_is_the_window_reason(lk: SimpleNamespace, db: Path) -> None:
    """AMBIGÜEDAD S3B-15: el payload del sintético no se describe; se fija `sensor_id` del
    sensor y `kind` = el motivo de la ventana."""
    store, _ = _flooded_store(lk, db, ("tamper-a",))
    with store:
        (window,) = store.open_flood_windows()
        (synthetic,) = list(lk.projection.reduction_stream(store))[1:]
        assert dict(synthetic.payload)["kind"] == window.reason


def test_identity_failed_flood_window_is_not_live_evidence(lk: SimpleNamespace, db: Path) -> None:
    from guardian_domain.retention import RetentionPolicy

    feed = lk.feed()
    with lk.open_store(db, policy=RetentionPolicy(flood_individual_limit=1)) as store:
        lk.deliver(store, *[feed.ev("identity.failed", t, attempt_count=1) for t in range(4)])
        assert store.open_flood_windows()
        stream = list(lk.projection.reduction_stream(store))
        assert all(e.event_type == "identity.failed" for e in stream)
        assert len(stream) == 1


def test_window_without_aggregated_sensors_adds_nothing(lk: SimpleNamespace, store: Any) -> None:
    feed = lk.feed()
    tamper = feed.ev("tamper.detected", 0)
    lk.deliver(store, tamper)
    assert store.open_flood_windows()
    assert [e.event_id for e in lk.projection.reduction_stream(store)] == [tamper.event_id]


# ---------------------------------------------------------------------------
# LiveProjection: construcción y catch_up
# ---------------------------------------------------------------------------


def test_projection_on_empty_store(lk: SimpleNamespace, store: Any) -> None:
    start = lk.rk.initial(parked=True)
    live = lk.project(store, start)
    assert lk.state_hash(live.state) == lk.state_hash(start)
    assert tuple(live.steps) == ()
    assert live.next_deadline() is None
    assert live.health == lk.rk.H.HEALTHY
    assert live.catch_up() == 0
    assert store.journal_count() == 0


def test_catch_up_reduces_new_events_and_returns_how_many(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store)
    feed = lk.feed()
    lk.deliver(store, *[feed.ev("ignition.changed", t) for t in range(3)])
    assert live.catch_up() == 3
    assert live.catch_up() == 0
    lk.deliver(store, feed.ev("ignition.changed", 10))
    assert live.catch_up() == 1
    assert len(live.steps) == 4


def test_catch_up_writes_the_derived_of_each_step(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store, lk.rk.initial(parked=True))
    feed = lk.feed()
    door = feed.ev("door.opened", 10)
    lk.deliver(store, door)
    assert live.catch_up() == 1
    assert live.state.security == lk.rk.S.ALERT
    derived = lk.derived(store)
    assert {e.event_type for e in derived} == {"security.state_changed", "incident.created"}
    assert all(e.causation_id == door.event_id for e in derived)
    _check_derived(lk, store, live)
    # Lo que escribe la proyección no se vuelve a reducir.
    assert live.catch_up() == 0
    assert len(live.steps) == 1


def test_derived_envelope_clock_and_sequences(lk: SimpleNamespace, store: Any) -> None:
    """`occurred_at` es el reloj de reglas: un evento de señal no lo mueve (ADR-0016)."""
    live = lk.project(store, lk.rk.initial(parked=True))
    feed = lk.feed()
    door = feed.ev("door.opened", 10)
    lost = feed.ev("connectivity.gnss_lost", 500, link="gnss", signal_dbm=None)
    old = feed.ev("power.main_lost", 3)  # viejo: se evalúa en t=10
    lk.deliver(store, door, lost, old)
    live.catch_up()
    by_cause: dict[UUID, list[Any]] = {}
    for event in lk.derived(store):
        by_cause.setdefault(event.causation_id, []).append(event)
    for cause in (door.event_id, lost.event_id, old.event_id):
        assert by_cause[cause], cause
        assert {lk.parse_utc(e.occurred_at) for e in by_cause[cause]} == {lk.at(10)}
    sequences = [e.sequence for e in lk.derived(store)]
    assert sequences == list(range(len(sequences)))
    assert store.next_sequence(lk.edge_device) == len(sequences)
    for event in lk.derived(store):
        assert validate_event(event.model_dump(mode="json")) == event


@pytest.mark.parametrize("discoverer", ["tick", "panic", "panic_in_conflict"])
def test_r009_close_of_a_panic_writes_a_valid_incident_updated(
    lk: SimpleNamespace, store: Any, discoverer: str
) -> None:
    """Segunda pasada. Un pánico (`INCIDENT`) y su `close` del operador; pasado
    `recovery_timeout_s`, R-009 lo cierra al reducir el evento que descubre el plazo: un tic,
    o un pánico nuevo (normal o en conflicto) que además abre otro `INCIDENT` en el mismo
    paso. El `incident.updated` cerrado tiene que ser válido en el schema
    (`security_state` ∈ {RECOVERY, NORMAL} con `status: closed`) y la proyección no puede
    caerse. Lo encontró la propiedad `test_property_ticks_only_when_a_deadline_is_due`
    contra b3cd985: `ContractViolation` en `$.payload.security_state` al escribir los
    derivados de ese paso (AMBIGÜEDAD S3B-28: qué `security_state` lleva)."""
    live = lk.project(store)
    feed = lk.feed()
    lk.deliver(store, feed.ev("ignition.changed", 0), feed.ev("panic.pressed", 5))
    live.catch_up()
    (incident,) = live.state.incidents
    lk.deliver(store, feed.close(10, incident.incident_id))
    live.catch_up()
    assert live.state.security == lk.rk.S.RECOVERY
    deadline = live.next_deadline()
    assert deadline is not None
    late = (deadline - lk.epoch).total_seconds() + 1
    if discoverer == "tick":
        assert live.tick(deadline) is True
        assert live.state.security == lk.rk.S.NORMAL
    elif discoverer == "panic":
        lk.deliver(store, feed.ev("panic.pressed", late, input_id="panic-b"))
        live.catch_up()
        assert live.state.security == lk.rk.S.INCIDENT
    else:
        panic = feed.ev("panic.pressed", late, sequence=0, input_id="panic-b")
        assert store.receive(panic).status == lk.store_module.ReceiptStatus.CONFLICT
        live.catch_up()
        assert live.state.security == lk.rk.S.INCIDENT
    closed = [
        e
        for e in lk.derived(store)
        if e.event_type == "incident.updated" and e.payload["status"] == "closed"
    ]
    assert [e.payload["incident_id"] for e in closed] == [str(incident.incident_id)]
    # §6.5 (53a061c): un cierre sale con RECOVERY o NORMAL, aunque el pánico del mismo paso
    # lleve después a INCIDENT. AMBIGÜEDAD S3B-42: no se fija cuál de los dos (el nivel en la
    # decisión es RECOVERY; "el nivel al que sale el vehículo" puede leerse NORMAL).
    assert closed[0].payload["security_state"] in ("RECOVERY", "NORMAL")
    for event in lk.derived(store):
        assert validate_event(event.model_dump(mode="json")) == event
    _check_derived(lk, store, live)


def test_derived_mapping_for_every_decision_kind(lk: SimpleNamespace, store: Any) -> None:
    """Un recorrido con R-002, R-005, R-020, R-030, R-040, R-007, R-008, R-010 rechazado y
    R-009 por `clock.tick`: cada decisión tiene su derivado exacto."""
    start = lk.rk.initial(parked=True)
    live = lk.project(store, start)
    feed = lk.feed()
    door = feed.ev("door.opened", 10)
    lk.deliver(store, door)
    live.catch_up()
    (unauthorized,) = [i for i in live.state.incidents if i.kind == "unauthorized_entry"]
    power = feed.ev("power.main_lost", 20)
    lk.deliver(store, power)
    live.catch_up()
    (cut,) = [i for i in live.state.incidents if i.kind == "power_cut"]
    lk.deliver(
        store,
        feed.ev("connectivity.cellular_lost", 30, link="cellular", signal_dbm=None),
        feed.ev(
            "incident.action",
            40,
            incident_id=str(cut.incident_id),
            action="acknowledge",
            actor_kind="driver",
            actor_ref=lk.rk.driver_ref,
            session_id=str(lk.rk.session_uuid(5)),
            channel="local",
        ),
        feed.close(50, unauthorized.incident_id),
        feed.close(60, cut.incident_id),
        feed.close(70, unauthorized.incident_id),
        feed.ev("motion.changed", 80, moving=True, speed_kph=50),
        feed.ev("door.opened", 90, door="sleeper", sensor_id="door-sleeper-1"),
        feed.ev("motion.changed", 90 + 121, moving=True, speed_kph=55),
    )
    live.catch_up()
    assert live.state.security == lk.rk.S.RECOVERY
    deadline = live.next_deadline()
    assert deadline is not None
    assert live.tick(deadline) is True
    assert live.state.security == lk.rk.S.NORMAL
    kinds = {type(d).__name__ for s in live.steps for d in s.decisions}
    assert {"StateChanged", "IncidentOpened", "IncidentUpdated", "SensorFaultDetected"} <= kinds
    assert "ActionRejected" in kinds
    _check_derived(lk, store, live)
    closed = [
        e
        for e in lk.derived(store)
        if e.event_type == "incident.updated" and e.payload["status"] == "closed"
    ]
    assert len(closed) == 2
    journal_ids = {e.event_id: e for e in lk.journal(store)}
    for event in closed:
        action = journal_ids[UUID(str(event.payload["action_event_id"]))]
        assert action.event_type == "incident.action"
        assert action.payload["action"] == "close"
        assert action.payload["actor_kind"] == "operator"
        assert action.payload["channel"] == "remote_signed"
        assert action.payload["incident_id"] == event.payload["incident_id"]


def test_action_rejected_has_no_derived(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store)
    action = lk.feed().close(10, UUID("00000000-0000-4000-8000-00000000dead"))
    lk.deliver(store, action)
    assert live.catch_up() == 1
    (decision,) = live.steps[-1].decisions
    assert isinstance(decision, lk.rk.reducer.ActionRejected)
    assert lk.derived(store) == []


def test_projection_writes_only_allowed_types_inv01(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store, lk.rk.initial(parked=True))
    feed = lk.feed()
    lk.deliver(store, feed.ev("door.opened", 10), feed.ev("panic.pressed", 20))
    live.catch_up()
    written = {e.event_type for e in lk.journal(store) if e.device_id == lk.edge_device}
    assert written
    assert written <= ALLOWED_WRITTEN


def test_projection_does_not_write_with_nothing_to_say(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store)
    feed = lk.feed()
    lk.deliver(store, *[feed.ev("ignition.changed", t) for t in range(5)])
    before = store.journal_count()
    live.catch_up()
    assert store.journal_count() == before
    assert store.next_sequence(lk.edge_device) == 0


def test_foreign_vehicle_events_produce_no_derived(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store, lk.rk.initial(parked=True))
    own = lk.feed()
    other = lk.feed(1, device_id="sim-device-02", vehicle_id="sim-vehicle-99")
    lk.deliver(store, own.ev("ignition.changed", 0), other.ev("panic.pressed", 1))
    live.catch_up()
    assert live.state.security == lk.rk.S.NORMAL
    assert lk.derived(store) == []


# ---------------------------------------------------------------------------
# Reinicio: mismo estado, sin derivados repetidos ni perdidos
# ---------------------------------------------------------------------------


def _scenario(feed: Any) -> list[Any]:
    return [
        feed.ev("door.opened", 10),
        feed.ev("power.main_lost", 20),
        feed.ev("connectivity.gnss_lost", 30, link="gnss", signal_dbm=None),
        feed.ev("tamper.detected", 40),
        feed.ev("panic.pressed", 50),
    ]


def test_restart_reduces_everything_and_rewrites_nothing(lk: SimpleNamespace, db: Path) -> None:
    start = lk.rk.initial(parked=True)
    with lk.open_store(db) as store:
        live = lk.project(store, start)
        lk.deliver(store, *_scenario(lk.feed()))
        live.catch_up()
        before = lk.wire(lk.journal(store))
        state = lk.state_hash(live.state)
        steps = len(live.steps)
    with lk.open_store(db, 2) as store:
        again = lk.project(store, start)
        assert lk.state_hash(again.state) == state
        assert len(again.steps) == steps
        assert again.catch_up() == 0
        assert lk.wire(lk.journal(store)) == before


def test_restart_writes_the_missing_derived_once(lk: SimpleNamespace, db: Path) -> None:
    """Un `kill -9` entre el commit de los eventos y sus derivados: el reinicio los escribe
    una vez. AMBIGÜEDAD S3B-16: no se fija si los escribe el constructor o el primer
    `catch_up`; se exige después de construir y llamar a `catch_up`."""
    start = lk.rk.initial(parked=True)
    events = _scenario(lk.feed())
    with lk.open_store(db) as store:
        live = lk.project(store, start)
        lk.deliver(store, *events[:2])
        live.catch_up()
        lk.deliver(store, *events[2:])  # el proceso muere antes de catch_up
    with lk.open_store(db, 2) as store:
        again = lk.project(store, start)
        again.catch_up()
        _check_derived(lk, store, again)
        assert again.catch_up() == 0
        state = lk.state_hash(again.state)
        assert state == lk.state_hash(lk.replay_state(store, start))


class SimulatedCrash(Exception):  # noqa: N818 (nombre del dominio de la simulación)
    pass


class CrashHook:
    """`fault_hook` que muere en la llamada número `after` a `stage`."""

    def __init__(self) -> None:
        self.stage: str | None = None
        self.after = 0

    def arm(self, stage: str, after: int) -> None:
        self.stage, self.after = stage, after

    def __call__(self, stage: str) -> None:
        if stage == self.stage:
            self.after -= 1
            if self.after == 0:
                raise SimulatedCrash(stage)


@pytest.mark.parametrize("stage", ["before_commit", "after_commit"])
@pytest.mark.parametrize("after", [1, 2, 3, 5])
def test_crash_in_the_middle_of_catch_up(
    lk: SimpleNamespace, tmp_path: Path, stage: str, after: int
) -> None:
    """L4 (§6.7): `kill -9` en medio de `catch_up` deja, al reiniciar, el mismo estado y los
    mismos derivados que una corrida limpia, sin repetidos ni perdidos."""
    start = lk.rk.initial(parked=True)
    events = _scenario(lk.feed())
    with lk.open_store(tmp_path / "clean" / "journal.db") as clean:
        reference = lk.project(clean, start)
        lk.deliver(clean, *events)
        reference.catch_up()
        expected = Counter(e.event_id for e in lk.derived(clean))
        expected_hash = lk.state_hash(reference.state)
    db = tmp_path / "crash" / "journal.db"
    hook = CrashHook()
    store = lk.open_store(db, fault_hook=hook)
    live = lk.project(store, start)
    lk.deliver(store, *events)
    hook.arm(stage, after)
    try:
        live.catch_up()
    except SimulatedCrash:
        pass
    except lk.store_module.StoreError:
        pass
    else:
        store.close()
    with lk.open_store(db, 2) as fresh:
        again = lk.project(fresh, start)
        again.catch_up()
        lk.deliver(fresh)  # lo que quedó en el inbox
        again.catch_up()
        assert Counter(e.event_id for e in lk.derived(fresh)) == expected
        assert lk.state_hash(again.state) == expected_hash
        _check_derived(lk, fresh, again)


def test_live_state_equals_replay_in_a_new_store(lk: SimpleNamespace, tmp_path: Path) -> None:
    """INV-04: el replay del journal (con sus derivados y ticks) en un store nuevo da el
    mismo estado que el vivo."""
    start = lk.rk.initial(parked=True)
    with lk.open_store(tmp_path / "live" / "journal.db") as store:
        live = lk.project(store, start)
        for event in _scenario(lk.feed()):
            lk.deliver(store, event)
            live.catch_up()
        live.tick(lk.at(100_000))
        journal = lk.journal(store)
        live_hash = lk.state_hash(live.state)
    with lk.open_store(tmp_path / "replay" / "journal.db") as copy:
        lk.deliver(copy, *journal)
        assert lk.wire(lk.journal(copy)) == lk.wire(journal)
        assert lk.state_hash(lk.replay_state(copy, start)) == live_hash
        assert lk.state_hash(lk.project(copy, start).state) == live_hash


# ---------------------------------------------------------------------------
# Conflictos P0 en vivo (R-042)
# ---------------------------------------------------------------------------


def test_panic_in_conflict_live_opens_incident_and_degrades(
    lk: SimpleNamespace, store: Any
) -> None:
    live = lk.project(store)
    feed = lk.feed()
    lk.deliver(store, feed.ev("ignition.changed", 0, sequence=0))
    panic = feed.ev("panic.pressed", 5, sequence=0)
    assert store.receive(panic).status == lk.store_module.ReceiptStatus.CONFLICT
    assert live.catch_up() == 2
    assert live.state.security == lk.rk.S.INCIDENT
    assert live.state.health == lk.rk.H.DEGRADED
    assert live.health == lk.rk.H.DEGRADED
    derived = lk.derived(store)
    assert {e.causation_id for e in derived} == {panic.event_id}
    (created,) = [e for e in derived if e.event_type == "incident.created"]
    assert created.payload["kind"] == "panic"
    assert list(created.payload["source_event_ids"]) == [str(panic.event_id)]
    rules = sorted(
        e.payload["rule_id"] for e in derived if e.event_type == "security.state_changed"
    )
    assert rules == ["R-001", "R-042"]
    _check_derived(lk, store, live)


def test_panic_reusing_the_event_id_of_a_reduced_event_still_gets_its_derived(
    lk: SimpleNamespace, store: Any
) -> None:
    """AMBIGÜEDAD S3B-17 (riesgo): un pánico en conflicto `event_id_reused` tiene el mismo
    `event_id` que una fila ya reducida, y los IDs de derivado salen de `cause:i`. El
    `incident.created` del pánico tiene que llegar al journal igual. Decisión de ian del
    2026-12-03 (ADV-0013-01/-54): el pánico sale a la nube con otro `event_id`
    (`ConflictMark.cited_id`, distinto del de la puerta) y su incidente y sus derivados lo
    citan con ese (`causation_id`, `source_event_ids`); la fórmula del ID de derivado usa
    esa causa."""
    live = lk.project(store, lk.rk.initial(parked=True))
    feed = lk.feed()
    door = feed.ev("door.opened", 10, sequence=0)
    lk.deliver(store, door)
    live.catch_up()
    panic = feed.ev("panic.pressed", 20, sequence=7, event_id=str(door.event_id))
    assert store.receive(panic).status == lk.store_module.ReceiptStatus.CONFLICT
    live.catch_up()
    assert live.state.security == lk.rk.S.INCIDENT
    kinds = [e.payload["kind"] for e in lk.derived(store) if e.event_type == "incident.created"]
    assert sorted(kinds) == ["panic", "unauthorized_entry"]
    assert len({e.event_id for e in lk.derived(store)}) == len(lk.derived(store))
    (mark,) = store.p0_conflict_marks()
    cited = mark.cited_id
    assert cited != door.event_id
    created = next(
        e
        for e in lk.derived(store)
        if e.event_type == "incident.created" and e.payload["kind"] == "panic"
    )
    assert created.causation_id == cited
    assert list(created.payload["source_event_ids"]) == [str(cited)]
    # §6.5 (53a061c): los derivados del conflicto llevan la marca en su ID, con la causa con
    # que se cita el pánico.
    ns = lk.projection.NS_DERIVED
    assert created.event_id in {uuid5(ns, f"{cited}:conflict:{mark.mark_id}:{i}") for i in range(8)}
    _check_derived(lk, store, live)


def _cited(event: Any) -> set[UUID]:
    """Los `event_id` que cita un derivado: `causation_id`, `cause_event_ids`,
    `source_event_ids` y `action_event_id`."""
    payload = lk_plain(event.payload)
    ids = {event.causation_id} if event.causation_id is not None else set()
    for key in ("cause_event_ids", "source_event_ids"):
        ids |= {UUID(str(v)) for v in payload.get(key, [])}
    if payload.get("action_event_id") is not None:
        ids.add(UUID(str(payload["action_event_id"])))
    return ids


@pytest.mark.parametrize("kind", ["sequence_reused", "event_id_reused"])
def test_panic_in_conflict_leaves_through_the_outbox_before_what_cites_it(
    lk: SimpleNamespace, store: Any, kind: str
) -> None:
    """Decisión de ian del 2026-12-03 (ADV-0013-01/-54): el pánico en conflicto sale a la nube
    por el outbox con `ConflictMark.cited_id` (el suyo si no lo repite otra fila; otro, si
    repite uno), y antes que los derivados que lo citan. El incidente del pánico lo cita con
    ese `event_id` y todo lo que cita un derivado del outbox también está en el outbox: la
    nube recibe el incidente con su fuente. Una reentrega del pánico no agrega nada."""
    live = lk.project(store)
    feed = lk.feed()
    first = feed.ev("ignition.changed", 0, sequence=0)
    lk.deliver(store, first)
    if kind == "sequence_reused":
        panic = feed.ev("panic.pressed", 5, sequence=0)
    else:
        panic = feed.ev("panic.pressed", 5, sequence=7, event_id=str(first.event_id))
    assert store.receive(panic).status == lk.store_module.ReceiptStatus.CONFLICT
    live.catch_up()
    assert live.state.security == lk.rk.S.INCIDENT
    (mark,) = store.p0_conflict_marks()
    cited = mark.cited_id
    if kind == "sequence_reused":
        assert cited == panic.event_id
    else:
        assert cited != panic.event_id
    out = [parse_event(i.raw) for i in store.outbox_batch(limit=10_000, max_bytes=1 << 30)]
    ids = [e.event_id for e in out]
    assert len(ids) == len(set(ids))
    assert ids.count(cited) == 1
    sent_panic = out[ids.index(cited)]
    assert sent_panic.event_type == "panic.pressed"
    (created,) = [e for e in out if e.event_type == "incident.created"]
    assert created.payload["kind"] == "panic"
    assert lk_plain(created.payload["source_event_ids"]) == [str(cited)]
    citing = [i for i, e in enumerate(out) if cited in _cited(e) and e.event_id != cited]
    assert citing
    assert all(ids.index(cited) < i for i in citing)
    for event in out:
        if event.event_type in DERIVED_EVENT_TYPES:
            assert _cited(event) <= set(ids), event.event_type
    before = len(out)
    store.receive(panic)
    lk.deliver(store)
    live.catch_up()
    assert len(store.outbox_batch(limit=10_000, max_bytes=1 << 30)) == before
    _check_derived(lk, store, live)


def test_conflict_mark_is_reduced_once(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store)
    feed = lk.feed()
    lk.deliver(store, feed.ev("ignition.changed", 0, sequence=0))
    store.receive(feed.ev("tamper.detected", 5, sequence=0))
    live.catch_up()
    lk.deliver(store, feed.ev("ignition.changed", 6, sequence=1))
    assert live.catch_up() == 1
    assert len(live.steps) == 3


# ---------------------------------------------------------------------------
# Evidencia viva de inundación
# ---------------------------------------------------------------------------


def test_live_flood_evidence_counts_and_is_not_reduced_twice(lk: SimpleNamespace, db: Path) -> None:
    store, _ = _flooded_store(lk, db, ("tamper-a", "tamper-b"))
    with store:
        live = lk.project(store)
        live.catch_up()
        assert live.state.security == lk.rk.S.ALERT
        assert [i.kind for i in live.state.incidents] == ["tamper"]
        steps = len(live.steps)
        assert live.catch_up() == 0
        assert len(live.steps) == steps
        assert live.health == lk.rk.H.DEGRADED  # budget().degraded
        assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store))


# ---------------------------------------------------------------------------
# tick
# ---------------------------------------------------------------------------


def test_tick_without_deadline_writes_nothing(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store)
    assert live.next_deadline() is None
    assert live.tick(lk.at(10**6)) is False
    assert store.journal_count() == 0


def test_tick_before_the_deadline_writes_nothing(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store)
    lk.deliver(store, lk.feed().ev("tamper.detected", 100))
    live.catch_up()
    assert live.next_deadline() == lk.at(700)
    before = store.journal_count()
    assert live.tick(lk.at(699)) is False
    assert store.journal_count() == before
    assert live.state.security == lk.rk.S.SUSPICIOUS


@pytest.mark.parametrize("late", [0, 1, 3600])
def test_tick_at_or_after_the_deadline(lk: SimpleNamespace, store: Any, late: int) -> None:
    live = lk.project(store)
    tamper = lk.feed().ev("tamper.detected", 100)
    lk.deliver(store, tamper)
    live.catch_up()
    deadline = live.next_deadline()
    assert deadline is not None
    now = deadline + timedelta(seconds=late)
    assert live.tick(now) is True
    (tick,) = lk.ticks(store)
    assert tick.source == "edge"
    assert (tick.tenant_id, tick.vehicle_id, tick.device_id) == (
        "sim-tenant",
        "sim-vehicle-01",
        lk.edge_device,
    )
    assert lk.parse_utc(tick.occurred_at) == now
    assert lk.parse_utc(str(tick.payload["due_at"])) == deadline
    assert set(tick.payload) == {"due_at"}
    assert tick.schema_version not in ("1.0", "1.1")
    assert live.state.security == lk.rk.S.NORMAL
    (change,) = [e for e in lk.derived(store) if e.causation_id == tick.event_id]
    assert change.payload["rule_id"] == "R-006"
    assert live.next_deadline() is None
    assert live.tick(now + timedelta(days=1)) is False
    assert len(lk.ticks(store)) == 1


def test_tick_uses_the_store_sequence_of_the_edge(lk: SimpleNamespace, store: Any) -> None:
    live = lk.project(store, lk.rk.initial(parked=True))
    feed = lk.feed()
    lk.deliver(store, feed.ev("door.opened", 10))
    live.catch_up()
    assert live.next_deadline() is None  # en ALERT, estacionado: ningún plazo
    lk.deliver(store, feed.ev("motion.changed", 2001, moving=True, speed_kph=40))
    live.catch_up()
    deadline = live.next_deadline()
    # La puerta abierta a t=10 sigue abierta y ahora el vehículo se mueve (R-040).
    assert deadline == lk.at(2001 + 120)
    expected = store.next_sequence(lk.edge_device)
    assert live.tick(deadline) is True
    (tick,) = lk.ticks(store)
    assert tick.sequence == expected


def test_projection_has_no_output_port_inv01(lk: SimpleNamespace) -> None:
    forbidden = (
        "engine",
        "immobil",
        "inmovil",
        "starter",
        "lock_door",
        "jam",
        "can_",
        "j1939",
        "actuat",
        "command",
        "send",
        "outbox",
        "teltonika",
    )
    names = [n.lower() for n in dir(lk.projection.LiveProjection) if not n.startswith("__")]
    names += [n.lower() for n in dir(lk.projection) if not n.startswith("__")]
    assert not [n for n in names for word in forbidden if word in n]


def test_projection_module_imports_no_network_or_bus(lk: SimpleNamespace) -> None:
    """INV-01 (a): la proyección no importa red, serie ni bus del vehículo."""
    source = inspect.getsource(lk.projection)
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    forbidden = {"socket", "http", "urllib", "requests", "httpx", "serial", "can", "ssl", "asyncio"}
    assert not imported & forbidden
    assert "subprocess" not in imported


# ---------------------------------------------------------------------------
# store_health
# ---------------------------------------------------------------------------


class FakeStore:
    """Doble mínimo con las tres señales que lee `store_health` (§6.6)."""

    def __init__(
        self,
        *,
        quarantined: int = 0,
        damaged: int = 0,
        rolled_back: bool = False,
        degraded: bool = False,
        refused: int = 0,
    ) -> None:
        from guardian_adapters import sqlite_store

        self._quarantined = [sqlite_store.Quarantined("spec", b"[]")] * quarantined
        self._evidence = sqlite_store.PriorityEvidence((), damaged, rolled_back)
        self._budget = SimpleNamespace(degraded=degraded, refused=refused)

    def quarantined(self) -> list[Any]:
        return list(self._quarantined)

    def p0_conflicts(self) -> Any:
        return self._evidence

    def budget(self) -> Any:
        return self._budget


def _health(lk: SimpleNamespace, store: Any) -> tuple[Any, tuple[str, ...]]:
    level, reasons = lk.projection.store_health(store)
    assert isinstance(reasons, tuple)
    assert all(isinstance(r, str) for r in reasons)
    assert len(set(reasons)) == len(reasons)
    return level, reasons


def test_store_health_healthy(lk: SimpleNamespace, store: Any) -> None:
    assert _health(lk, store) == (lk.rk.H.HEALTHY, ())
    assert _health(lk, FakeStore()) == (lk.rk.H.HEALTHY, ())


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"quarantined": 1}, "quarantine"),
        ({"quarantined": 3}, "quarantine"),
        ({"damaged": 1}, "p0_damaged"),
        ({"degraded": True}, "budget"),
        ({"degraded": True, "refused": 0}, "budget"),
    ],
)
def test_store_health_degraded_signals(
    lk: SimpleNamespace, kwargs: dict[str, Any], reason: str
) -> None:
    level, reasons = _health(lk, FakeStore(**kwargs))
    assert level == lk.rk.H.DEGRADED
    assert reasons == (reason,)


def test_store_health_rolled_back_is_fault(lk: SimpleNamespace) -> None:
    level, reasons = _health(lk, FakeStore(rolled_back=True))
    assert level == lk.rk.H.FAULT
    assert reasons == ("rolled_back",)


def test_store_health_fault_wins_and_lists_every_reason(lk: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-18: con varias señales se informan todos los motivos (sin orden fijo)."""
    level, reasons = _health(
        lk, FakeStore(quarantined=1, damaged=2, degraded=True, rolled_back=True)
    )
    assert level == lk.rk.H.FAULT
    assert set(reasons) == {"quarantine", "p0_damaged", "budget", "rolled_back"}
    level, reasons = _health(lk, FakeStore(quarantined=1, degraded=True))
    assert level == lk.rk.H.DEGRADED
    assert set(reasons) == {"quarantine", "budget"}


def test_store_health_budget_with_a_real_store(lk: SimpleNamespace, db: Path) -> None:
    policy, fill = _full_policy(lk)
    with lk.open_store(db, policy=policy) as store:
        assert _health(lk, store) == (lk.rk.H.HEALTHY, ())
        lk.deliver(store, fill)
        assert store.budget().degraded is True
        level, reasons = _health(lk, store)
        assert (level, reasons) == (lk.rk.H.DEGRADED, ("budget",))
        live = lk.project(store)
        live.catch_up()
        assert live.state.health == lk.rk.H.HEALTHY
        assert live.health == lk.rk.H.DEGRADED
        assert lk.state_hash(live.state) == lk.state_hash(lk.replay_state(store))


def test_live_health_is_the_worst_of_both(lk: SimpleNamespace, db: Path) -> None:
    policy, fill = _full_policy(lk)
    with lk.open_store(db, policy=policy) as store:
        live = lk.project(store)
        assert live.health == lk.rk.H.HEALTHY
        lk.deliver(store, fill)
        live.catch_up()
        assert live.state.health == lk.rk.H.HEALTHY
        assert live.health == lk.rk.H.DEGRADED


def test_store_health_does_not_enter_the_state_hash(lk: SimpleNamespace, tmp_path: Path) -> None:
    """La misma entrada con y sin presupuesto degradado: mismo `state_hash`."""
    hashes = []
    for name, full in (("ok", False), ("full", True)):
        policy, fill = _full_policy(lk)
        with lk.open_store(tmp_path / name / "journal.db", policy=policy if full else None) as s:
            live = lk.project(s)
            lk.deliver(s, fill)
            live.catch_up()
            hashes.append((lk.state_hash(live.state), live.health))
    assert hashes[0][0] == hashes[1][0]
    assert hashes[0][1] == lk.rk.H.HEALTHY
    assert hashes[1][1] == lk.rk.H.DEGRADED
