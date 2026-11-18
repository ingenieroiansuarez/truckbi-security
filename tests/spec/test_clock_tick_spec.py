"""Especificación del evento `clock.tick` (schema 1.2): contrato, prioridad y reducer.

Fuente: SPRINT-03-PLAN §6.2 (tipo de entrada nuevo, fuente solo `edge`, payload
`{"due_at": utc}` sin campos extra, P1 y clase `context`, no es un latido y
`compact_heartbeats` no lo toca, PROTOCOLO_EVENTOS §2 y la tabla de prioridades se
actualizan), §6.3 (`clock.tick` es de entrada: mueve el reloj con
`t = max(t_anterior, occurred_at)`, aplica los vencimientos y no hace nada más; no es
evidencia), §6.1 (no adelanta el reloj más que cualquier otro evento), ADR-0017 decisión 2,
ADR-0008 (tipo nuevo = versión menor) y ADR-0016 decisión 2.

Las ambigüedades se marcan con `AMBIGÜEDAD S3B-NN` (lista en el informe del especificador).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import (
    DERIVED_EVENT_TYPES,
    INPUT_EVENT_TYPES,
    ContractViolation,
    allowed_sources,
    validate_event,
)

pytestmark = pytest.mark.spec

TICK = "clock.tick"


def _tick(spec: SimpleNamespace, **envelope: Any) -> dict[str, Any]:
    payload = envelope.pop("payload", None)
    return spec.make_event(TICK, payload, **envelope)


def _invalid(data: Any) -> ContractViolation:
    with pytest.raises(ContractViolation) as info:
        validate_event(data)
    return info.value


# ---------------------------------------------------------------------------
# Contrato (schema 1.2)
# ---------------------------------------------------------------------------


def test_clock_tick_is_in_the_schema_enum(spec: SimpleNamespace) -> None:
    assert TICK in spec.event_types


def test_clock_tick_is_an_input_type_not_a_derived_one() -> None:
    """§6.2: "tipo de entrada nuevo". AMBIGÜEDAD S3B-02: por eso también lo admite el
    schema de escenarios (el test existente exige que la entrada sea su enum)."""
    assert TICK in INPUT_EVENT_TYPES
    assert TICK not in DERIVED_EVENT_TYPES


def test_clock_tick_is_in_the_scenario_input_enum(spec: SimpleNamespace) -> None:
    assert TICK in spec.scenario_input_types


def test_clock_tick_source_is_only_edge(spec: SimpleNamespace) -> None:
    assert spec.schema_allowed_sources[TICK] == frozenset({"edge"})
    assert allowed_sources(TICK) == frozenset({"edge"})


def test_valid_clock_tick(spec: SimpleNamespace) -> None:
    data = _tick(spec)
    event = validate_event(data)
    assert event.event_type == TICK
    assert event.source == "edge"
    assert dict(event.payload) == {"due_at": "2026-01-01T00:10:00Z"}
    assert spec.oracle_event_valid(data)


@pytest.mark.parametrize("source", ["simulation", "teltonika", "sensor_board", "camera"])
def test_clock_tick_from_another_source_is_invalid(spec: SimpleNamespace, source: str) -> None:
    data = _tick(spec, source=source)
    assert not spec.oracle_event_valid(data)
    _invalid(data)


def test_clock_tick_payload_requires_due_at(spec: SimpleNamespace) -> None:
    data = _tick(spec, payload={})
    assert not spec.oracle_event_valid(data)
    _invalid(data)


def test_clock_tick_payload_has_no_extra_fields(spec: SimpleNamespace) -> None:
    data = _tick(spec, payload={"due_at": "2026-01-01T00:10:00Z", "rule_id": "R-006"})
    assert not spec.oracle_event_valid(data)
    _invalid(data)


@pytest.mark.parametrize(
    "due_at",
    [
        "2026-01-01T00:10:00",  # sin Z
        "2026-01-01T00:10:00+00:00",  # offset en vez de Z
        "2026-02-30T00:00:00Z",  # fecha imposible (solo la rechaza `format`)
        "",
        1767226200,
        None,
    ],
)
def test_clock_tick_due_at_must_be_utc(spec: SimpleNamespace, due_at: Any) -> None:
    data = _tick(spec, payload={"due_at": due_at})
    assert not spec.oracle_event_valid(data)
    _invalid(data)


def test_clock_tick_due_at_rejects_a_trailing_newline(spec: SimpleNamespace) -> None:
    """Sin oráculo: `jsonschema` evalúa `pattern` con `re.search` y su `$` acepta un salto de
    línea final, así que ahí el oráculo no es independiente. Se exige el rechazo del
    validador real en la ruta del campo, como `test_non_canonical_utc_strings_are_rejected`
    del Sprint 1."""
    exc = _invalid(_tick(spec, payload={"due_at": "2026-01-01T00:10:00Z\n"}))
    assert "$.payload.due_at" in str(exc)


def test_clock_tick_due_at_accepts_fractional_seconds(spec: SimpleNamespace) -> None:
    data = _tick(spec, payload={"due_at": "2026-01-01T00:10:00.250Z"})
    assert spec.oracle_event_valid(data)
    validate_event(data)


@pytest.mark.parametrize("version", ["1.0", "1.1"])
def test_clock_tick_before_schema_1_2_is_invalid(spec: SimpleNamespace, version: str) -> None:
    """AMBIGÜEDAD S3B-01: ADR-0008 (un receptor 1.0 o 1.1 no conoce el tipo) y el precedente
    de `aggregate` (exige 1.1): se fija que `clock.tick` exige `schema_version >= 1.2`."""
    data = _tick(spec, schema_version=version)
    assert not spec.oracle_event_valid(data)
    _invalid(data)


@pytest.mark.parametrize("version", ["1.2", "1.3", "1.999"])
def test_clock_tick_in_1_2_and_newer_minor_versions(spec: SimpleNamespace, version: str) -> None:
    data = _tick(spec, schema_version=version)
    assert spec.oracle_event_valid(data)
    assert validate_event(data).schema_version == version


def test_other_types_are_still_valid_in_1_0(spec: SimpleNamespace) -> None:
    """El cambio es aditivo: nada de lo que valía en 1.0 deja de valer."""
    for event_type in spec.event_types:
        if event_type == TICK:
            continue
        data = spec.make_event(event_type, schema_version="1.0")
        assert spec.oracle_event_valid(data), event_type


def test_clock_tick_does_not_name_a_vehicle_actuation_inv01() -> None:
    for word in ("engine", "immobil", "inmovil", "starter", "lock", "jam", "can", "j1939"):
        assert word not in TICK.split(".")


# ---------------------------------------------------------------------------
# Documentación: PROTOCOLO_EVENTOS §2
# ---------------------------------------------------------------------------


def test_protocol_document_lists_clock_tick_as_edge_input(spec: SimpleNamespace) -> None:
    text = (spec.repo_root / "docs/contratos/PROTOCOLO_EVENTOS.md").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.startswith("|") and "`clock.tick`" in line]
    assert len(rows) == 1, "una fila de la tabla de tipos para clock.tick"
    cells = [c.strip() for c in rows[0].strip("|").split("|")]
    assert "`due_at`" in cells[1]
    assert cells[2] == "edge"
    assert cells[3].startswith("Entrada")


# ---------------------------------------------------------------------------
# Prioridad y retención (ADR-0012)
# ---------------------------------------------------------------------------


def test_clock_tick_is_p1_context() -> None:
    from guardian_domain import retention

    assert retention.priority_of(TICK) is retention.Priority.P1
    assert retention.EVENT_PRIORITY[TICK] is retention.Priority.P1
    assert retention.retention_class_of(TICK) is retention.RetentionClass.CONTEXT
    assert TICK not in retention.FLOOD_REASON_FIELD


def test_compact_heartbeats_does_not_touch_clock_tick(lk: SimpleNamespace, tmp_path: Path) -> None:
    """§6.2: no es un latido. Los latidos alrededor se compactan; el tick queda."""
    feed = lk.feed(device_id=lk.edge_device)
    heartbeats = [feed.ev("device.heartbeat", t) for t in (0, 30, 60)]
    tick = feed.tick(45, due=40)
    events = [heartbeats[0], heartbeats[1], tick, heartbeats[2]]
    with lk.open_store(tmp_path / "data" / "journal.db") as store:
        lk.deliver(store, *events)
        assert store.compact_heartbeats() == len(heartbeats)
        remaining = list(store.replay())
        assert [e.event_id for e in remaining] == [tick.event_id]
        assert store.compact_heartbeats() == 0
        assert [e.event_id for e in store.replay()] == [tick.event_id]


# ---------------------------------------------------------------------------
# Reducer: `clock.tick` mueve el reloj y aplica vencimientos, nada más
# ---------------------------------------------------------------------------


def _tick_input(rk: SimpleNamespace, feed: Any, t: float, due: float | None = None) -> Any:
    from guardian_domain.clock import format_utc

    due_at = rk.at(t if due is None else due)
    return feed.ev(TICK, t, due_at=format_utc(due_at), source="edge")


def test_reducer_knows_clock_tick_as_input() -> None:
    from guardian_domain.reducer import DERIVED_TYPES, INPUT_TYPES, SIGNAL_TYPES
    from guardian_domain.rules import EVIDENCE_TYPES

    assert TICK in INPUT_TYPES
    assert TICK not in DERIVED_TYPES
    assert TICK not in SIGNAL_TYPES
    assert TICK not in EVIDENCE_TYPES


def test_tick_with_nothing_pending_produces_no_decision(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    start = rk.initial(parked=True)
    step = rk.reducer.reduce(start, _tick_input(rk, feed, 3600))
    assert step.decisions == ()
    for dimension in ("security", "connectivity", "power", "health"):
        assert getattr(step.state, dimension) == getattr(start, dimension)
    assert step.state.incidents == ()
    assert step.state.sensors == start.sensors


def test_tick_is_not_evidence(rk: SimpleNamespace) -> None:
    """Desde NORMAL un tick no lleva a SUSPICIOUS, y no es la segunda evidencia de R-004."""
    feed = rk.feed()
    final, steps = rk.run([_tick_input(rk, feed, 10), _tick_input(rk, feed, 20)])
    assert final.security == rk.S.NORMAL
    assert rk.decisions(steps) == []
    feed = rk.feed(1)
    events = [feed.ev("tamper.detected", 10), _tick_input(rk, feed, 20)]
    final, _ = rk.run(events)
    assert final.security == rk.S.SUSPICIOUS
    assert final.incidents == ()


def test_tick_expires_suspicious_r006_with_the_tick_as_cause(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    tamper = feed.ev("tamper.detected", 100)
    tick = _tick_input(rk, feed, 100 + 600 + 1)
    final, steps = rk.run([tamper, tick])
    assert final.security == rk.S.NORMAL
    (change,) = rk.of(steps[1].decisions, rk.reducer.StateChanged)
    assert (change.from_state, change.to_state, change.rule_id) == (
        rk.S.SUSPICIOUS,
        rk.S.NORMAL,
        "R-006",
    )
    assert change.cause_event_ids == (tick.event_id,)


def test_tick_marks_door_stuck_r040(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("door.opened", 10, door="sleeper", sensor_id="door-sleeper-1"),
    ]
    tick = _tick_input(rk, feed, 10 + 120 + 1)
    final, steps = rk.run([*events, tick])
    assert final.health == rk.H.DEGRADED
    assert dict(final.sensors)["door-sleeper-1"] == rk.state.SensorStatus.STUCK
    (fault,) = rk.of(steps[-1].decisions, rk.reducer.SensorFaultDetected)
    assert fault.rule_id == "R-040"
    assert fault.cause_event_ids == (tick.event_id,)


def _recovery(rk: SimpleNamespace, feed: Any) -> tuple[list[Any], Any]:
    panic = feed.ev("panic.pressed", 0)
    _, steps = rk.run([panic])
    (incident,) = rk.opened(steps)
    return [panic, feed.close(10, incident.incident_id)], incident


def test_tick_closes_recovery_after_the_timeout_r009(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events, incident = _recovery(rk, feed)
    tick = _tick_input(rk, feed, 10 + 1800 + 1)
    final, steps = rk.run([*events, tick])
    assert final.security == rk.S.NORMAL
    assert final.incidents == ()
    assert rk.in_state(final, incident.incident_id) is None
    changes = rk.changes(steps[-1:])
    assert changes == [(rk.D.security, rk.S.RECOVERY, rk.S.NORMAL, "R-009")]
    (updated,) = rk.of(steps[-1].decisions, rk.reducer.IncidentUpdated)
    assert updated.incident.status == rk.IS.closed
    assert updated.incident.close_action_id == events[1].event_id
    assert updated.cause_event_ids == (tick.event_id,)


def test_tick_in_recovery_is_not_new_evidence(rk: SimpleNamespace) -> None:
    """R-009: el plazo corre "sin evidencia nueva"; un tick no lo reinicia."""
    feed = rk.feed()
    events, _ = _recovery(rk, feed)
    events += [_tick_input(rk, feed, 900), _tick_input(rk, feed, 10 + 1800 + 1)]
    final, _ = rk.run(events)
    assert final.security == rk.S.NORMAL


def test_tick_before_the_deadline_changes_nothing(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    tamper = feed.ev("tamper.detected", 100)
    tick = _tick_input(rk, feed, 100 + 600 - 1)
    final, steps = rk.run([tamper, tick])
    assert final.security == rk.S.SUSPICIOUS
    assert steps[1].decisions == ()


def test_tick_uses_occurred_at_not_due_at(rk: SimpleNamespace) -> None:
    """§6.2: `due_at` es informativo; el reducer usa `occurred_at`."""
    feed = rk.feed()
    tamper = feed.ev("tamper.detected", 100)
    early = _tick_input(rk, feed, 200, due=100_000)
    final, steps = rk.run([tamper, early])
    assert final.security == rk.S.SUSPICIOUS
    assert steps[1].decisions == ()
    feed = rk.feed(1)
    tamper = feed.ev("tamper.detected", 100)
    late = _tick_input(rk, feed, 100 + 601, due=0)
    assert rk.run([tamper, late])[0].security == rk.S.NORMAL


def test_old_tick_does_not_rewind_the_clock(rk: SimpleNamespace) -> None:
    """`t = max(t_anterior, occurred_at)`: un tick viejo no vuelve a abrir nada."""
    feed = rk.feed()
    events = [
        feed.ev("tamper.detected", 100),
        feed.ev("ignition.changed", 800),  # vence la evidencia: R-006
        _tick_input(rk, feed, 150),
        feed.ev("tamper.detected", 160, sensor_id="enclosure-2"),
    ]
    final, steps = rk.run(events)
    assert steps[1].state.security == rk.S.NORMAL
    assert steps[2].decisions == ()
    # La segunda evidencia llega a t=800 (el reloj no retrocede): sola, es SUSPICIOUS.
    assert final.security == rk.S.SUSPICIOUS


def test_tick_advances_the_clock_like_any_other_event(rk: SimpleNamespace) -> None:
    """§6.1: un tick no adelanta el reloj más que cualquier otro evento con el mismo
    `occurred_at` (R25 sigue igual)."""
    for base, filler in ((0, "ignition.changed"), (1, TICK)):
        feed = rk.feed(base)
        tamper = feed.ev("tamper.detected", 100)
        middle = _tick_input(rk, feed, 650) if filler == TICK else feed.ev("ignition.changed", 650)
        later = feed.ev("tamper.detected", 660, sensor_id="enclosure-2")
        final, steps = rk.run([tamper, middle, later])
        # 650 < 100 + 600: la primera evidencia sigue vigente y la segunda da R-004.
        assert steps[1].decisions == (), filler
        assert final.security == rk.S.ALERT, filler
        late = _tick_input(rk, feed, 702) if filler == TICK else feed.ev("ignition.changed", 702)
        assert rk.run([tamper, late])[0].security == rk.S.NORMAL, filler


def test_tick_does_not_open_incidents_or_touch_connectivity(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    start = rk.initial(parked=True, connectivity=rk.C.OFFLINE)
    events = [_tick_input(rk, feed, t) for t in (10, 1000, 100_000)]
    final, steps = rk.run(events, start)
    assert final.connectivity == rk.C.OFFLINE
    assert final.security == rk.S.NORMAL
    assert rk.opened(steps) == []


def test_tick_expiry_order_and_single_cause(rk: SimpleNamespace) -> None:
    """Dos vencimientos que descubre el mismo tick: seguridad antes que salud, y los dos
    con la causa `(tick,)` (§4.3)."""
    feed = rk.feed()
    events = [
        feed.ev("motion.changed", 0, moving=True, speed_kph=50),
        feed.ev("tamper.detected", 5),
        feed.ev("door.opened", 10, door="sleeper", sensor_id="door-sleeper-1"),
    ]
    tick = _tick_input(rk, feed, 5 + 600 + 1)
    _, steps = rk.run([*events, tick])
    changes = rk.of(steps[-1].decisions, rk.reducer.StateChanged)
    assert [(c.dimension, c.rule_id) for c in changes] == [
        (rk.D.security, "R-006"),
        (rk.D.health, "R-040"),
    ]
    assert all(d.cause_event_ids == (tick.event_id,) for d in steps[-1].decisions)


def test_tick_hash_is_deterministic(rk: SimpleNamespace) -> None:
    feed = rk.feed()
    events = [feed.ev("tamper.detected", 10), _tick_input(rk, feed, 700)]
    first, _ = rk.run(events)
    second, _ = rk.run(events)
    assert rk.state.state_hash(first) == rk.state.state_hash(second)


def test_tick_delta_is_seconds(rk: SimpleNamespace) -> None:
    """Sanidad del helper: `due_at` se arma en UTC con `Z`."""
    feed = rk.feed()
    tick = _tick_input(rk, feed, 61)
    assert tick.payload["due_at"] == "2026-01-01T00:01:01Z"
    assert tick.occurred_at == rk.epoch + timedelta(seconds=61)
