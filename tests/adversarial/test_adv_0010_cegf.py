"""Tests adversariales del PR #10 (Sprint 3, PR A), enfoques C, E, F y G.

Cada test fija el comportamiento que la documentación exige y hoy falla (rojo). La
aserción no se cambia; solo ian puede declarar inválido un test (PRUEBAS_ADVERSARIALES
§4). Hallazgos ADV-0010-51 en adelante.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from guardian_contracts import validate_event
from guardian_domain.reducer import (
    IncidentOpened,
    IncidentUpdated,
    InputEvent,
    StateChanged,
    fold,
    reduce,
)
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    IncidentStatus,
    PowerState,
    SecurityState,
)
from guardian_edge.reduction import reduce_journal

T0 = datetime(2026, 1, 1, tzinfo=UTC)
FAR = datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)
OPR = "opr-" + "2" * 32
DRV = "drv-" + "0" * 32


def _state(*, parked: bool = True) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=parked, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


def _ev(n: int, kind: str, payload: Mapping[str, object], at: datetime) -> InputEvent:
    return InputEvent(UUID(int=n), kind, n, at, "simulation", payload)


def _s(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


# ---------------------------------------------------------------- ADV-0010-51


def test_adv_0010_51_far_future_occurred_at_must_not_crash_the_reducer() -> None:
    """Un ``occurred_at`` válido para el schema (año 9999) adelanta el reloj para siempre
    (``max``) y después cualquier ``identity.authenticated`` o
    ``maintenance.window_opened`` lanza ``OverflowError``: el journal queda envenenado y
    ningún replay vuelve a calcular el estado (ni el pánico que venga después)."""
    s = reduce(_state(), _ev(1, "door.closed", {"door": "cargo", "sensor_id": "d1"}, FAR)).state
    auth = _ev(2, "identity.authenticated", {"session_id": str(uuid4())}, _s(10))
    panic = _ev(3, "panic.pressed", {"input_id": "p1", "mode": "silent"}, _s(11))
    final, _ = fold(s, [auth, panic])  # hoy: OverflowError: date value out of range
    assert final.security is SecurityState.INCIDENT


def test_adv_0010_51_schema_accepts_the_poison_timestamp() -> None:
    """Precondición: el contrato deja pasar ese ``occurred_at`` desde ``sensor_board``."""
    event = validate_event(
        {
            "schema_version": "1.0",
            "event_id": "00000000-0000-4000-8000-00000000c051",
            "tenant_id": "tenant-sim",
            "device_id": "dev-sim",
            "vehicle_id": "veh-sim",
            "boot_id": "00000000-0000-4000-8000-00000000c052",
            "sequence": 1,
            "occurred_at": "9999-12-31T23:59:59Z",
            "clock_uncertainty_ms": 0,
            "event_type": "door.closed",
            "source": "sensor_board",
            "payload": {"door": "cargo", "sensor_id": "d1"},
        }
    )
    auth = validate_event(
        {
            "schema_version": "1.0",
            "event_id": "00000000-0000-4000-8000-00000000c053",
            "tenant_id": "tenant-sim",
            "device_id": "dev-sim",
            "vehicle_id": "veh-sim",
            "boot_id": "00000000-0000-4000-8000-00000000c052",
            "sequence": 2,
            "occurred_at": "2026-01-01T00:00:10Z",
            "clock_uncertainty_ms": 0,
            "event_type": "identity.authenticated",
            "source": "edge",
            "payload": {
                "driver_ref": DRV,
                "method": "nfc_pin",
                "session_id": "00000000-0000-4000-8000-00000000c054",
            },
        }
    )
    reduce_journal(_state(), [event, auth])  # hoy: OverflowError


# ---------------------------------------------------------------- ADV-0010-52


def test_adv_0010_52_open_doors_are_bounded() -> None:
    """ADR-0016 §4: "el estado está acotado". ``doors_open`` crece con cada ``sensor_id``
    distinto (patrón ``id``, sin límite) y nunca vence; cada evento cuesta O(n)."""
    events = [
        _ev(i + 1, "door.opened", {"door": "cargo", "sensor_id": f"d-{i}"}, _s(i * 0.02))
        for i in range(5000)
    ]
    final, _ = fold(_state(parked=False), events)
    assert len(final.doors_open) <= 64


def test_adv_0010_52_maintenance_windows_are_bounded() -> None:
    events = [
        _ev(
            i + 1,
            "maintenance.window_opened",
            {"window_id": str(UUID(int=10**6 + i)), "expires_at": "2026-01-01T11:00:00Z"},
            _s(i * 0.02),
        )
        for i in range(5000)
    ]
    final, _ = fold(_state(), events)
    assert len(final.maintenance) <= 64


def test_adv_0010_52_per_event_cost_does_not_grow_with_distinct_sensors() -> None:
    """Con 8000 puertas abiertas el ``reduce`` de un evento más cuesta ~100 veces lo de
    una (medido: 2000 → 0,16 s; 8000 → 3,5 s en total, cuadrático)."""

    def cost(n: int) -> float:
        s = _state(parked=False)
        evs = [
            _ev(i + 1, "door.opened", {"door": "cargo", "sensor_id": f"d-{i}"}, _s(i * 0.02))
            for i in range(n)
        ]
        s, _ = fold(s, evs)
        probe = _ev(n + 1, "door.opened", {"door": "cargo", "sensor_id": "x"}, _s(n))
        started = time.perf_counter()
        for _ in range(20):
            reduce(s, probe)
        return time.perf_counter() - started

    small, large = cost(10), cost(8000)
    assert large < 20 * small


# ---------------------------------------------------------------- ADV-0010-53


def test_adv_0010_53_reopening_the_same_window_cannot_exceed_12_hours() -> None:
    """ADR-0010 regla 7: "ninguna ventana de mantenimiento puede durar más de 12 horas".
    Reabrir el mismo ``window_id`` cada 11 h la renueva sin fin y suprime R-002/R-005."""
    wid = "00000000-0000-4000-8000-00000000c530"
    events = [
        _ev(
            k + 1,
            "maintenance.window_opened",
            {"window_id": wid, "expires_at": "2027-01-01T00:00:00Z"},
            _s(k * 11 * 3600),
        )
        for k in range(4)
    ]
    s, _ = fold(_state(), events)
    # 40 h después de abrir la ventana ``wid``, un intruso abre la puerta de carga.
    step = reduce(s, _ev(99, "door.opened", {"door": "cargo", "sensor_id": "d1"}, _s(40 * 3600)))
    assert step.state.security is SecurityState.ALERT


# ---------------------------------------------------------------- ADV-0010-54


def test_adv_0010_54_new_evidence_of_other_class_in_incident_is_not_dropped() -> None:
    """SPRINT-03-PLAN §4.4: "En ALERT e INCIDENT la evidencia nueva se agrega como fuente
    del incidente abierto de su clase (o abre uno de otra clase)". Un ``wire_cut`` en
    ``INCIDENT`` (pánico de hace más de ``evidence_window_s``) no produce ninguna
    decisión: el operador nunca ve el tamper."""
    s = reduce(_state(), _ev(1, "panic.pressed", {"input_id": "p1"}, _s(1))).state
    step = reduce(s, _ev(2, "tamper.detected", {"sensor_id": "enc-1", "kind": "wire_cut"}, _s(700)))
    assert any(isinstance(d, IncidentOpened | IncidentUpdated) for d in step.decisions)
    assert any(UUID(int=2) in i.source_event_ids for i in step.state.incidents)


# ---------------------------------------------------------------- ADV-0010-55


def test_adv_0010_55_aggregated_tamper_from_two_sensors_is_two_evidences() -> None:
    """Un ``tamper.detected`` agregado por el store con ``sensor_ids`` de dos sensores
    resume eventos de dos fuentes independientes, pero el reducer lo cuenta como una sola
    clave (``("tamper", sensor_id)`` del sobre): queda en SUSPICIOUS en vez de ALERT."""
    agg = {
        "count": 40,
        "first_occurred_at": "2026-01-01T00:00:00Z",
        "last_occurred_at": "2026-01-01T00:00:59Z",
        "window_started_at": "2026-01-01T00:00:00Z",
        "window_s": 60,
        "sensor_ids": ["enc-1", "enc-2"],
        "other_sensor_events": 20,
    }
    payload = {"sensor_id": "enc-1", "kind": "wire_cut", "aggregate": agg}
    step = reduce(_state(parked=False), _ev(1, "tamper.detected", payload, _s(60)))
    assert step.state.security is SecurityState.ALERT


# ---------------------------------------------------------------- ADV-0010-56


@pytest.mark.xfail(
    strict=True,
    reason="ADV-0010-56: contradice el spec (attempt_count no se suma); decide ian",
)
def test_adv_0010_56_locked_out_with_attempt_count_counts_as_repeated_failure() -> None:
    """El contrato exige ``attempt_count`` en ``identity.failed`` y el reducer lo ignora:
    un lector que avisa una vez ``locked_out`` con 1 000 000 intentos no es evidencia."""
    payload = {"method": "nfc_pin", "reason": "locked_out", "attempt_count": 1_000_000}
    step = reduce(_state(), _ev(1, "identity.failed", payload, _s(1)))
    assert step.state.security is SecurityState.SUSPICIOUS


# ---------------------------------------------------------------- ADV-0010-57


def test_adv_0010_57_signal_loss_alone_does_not_change_security() -> None:
    """ADR-0010 regla 2: la pérdida de señal "cambia solo la conectividad y deja la
    seguridad como estaba"; SPRINT-03-PLAN §5: "ninguna secuencia de connectivity.* (en
    cualquier orden y número, desde cualquier estado alcanzable) cambia la seguridad ni la
    evidencia". Con la evaluación perezosa, el ``cellular_lost`` baja SUSPICIOUS a NORMAL
    con él mismo como causa. El test de propiedades lo esquiva congelando el tiempo
    (``del delta``)."""
    s = reduce(
        _state(parked=False),
        _ev(1, "tamper.detected", {"sensor_id": "enc-1", "kind": "enclosure_open"}, _s(1)),
    ).state
    assert s.security is SecurityState.SUSPICIOUS
    step = reduce(s, _ev(2, "connectivity.cellular_lost", {"link": "cellular"}, _s(700)))
    assert step.state.security is s.security
    assert step.state.evidence == s.evidence
    assert not any(
        isinstance(d, StateChanged) and d.dimension == "security" for d in step.decisions
    )


def test_adv_0010_57_signal_event_is_never_the_cause_of_closing_an_incident() -> None:
    """Un ``gnss_lost`` termina de cerrar el incidente (R-009) y queda como causa del
    ``incident.updated`` ``closed``: un evento de señal en la traza de un cierre."""
    s = reduce(_state(), _ev(1, "door.opened", {"door": "cargo", "sensor_id": "d1"}, _s(1))).state
    inc = s.incidents[0].incident_id
    close = {
        "incident_id": str(inc),
        "action": "close",
        "actor_kind": "operator",
        "actor_ref": OPR,
        "session_id": "00000000-0000-4000-8000-00000000c570",
        "channel": "remote_signed",
    }
    s = reduce(s, _ev(2, "incident.action", close, _s(2))).state
    step = reduce(s, _ev(3, "connectivity.gnss_lost", {"link": "gnss"}, _s(5000)))
    for d in step.decisions:
        if isinstance(d, IncidentUpdated) and d.incident.status is IncidentStatus.closed:
            assert UUID(int=3) not in d.cause_event_ids


# ---------------------------------------------------------------- ADV-0010-59


def _wire(n: int, vehicle: str, kind: str, source: str, payload: dict[str, object]) -> object:
    return validate_event(
        {
            "schema_version": "1.0",
            "event_id": f"00000000-0000-4000-8000-{n:012x}",
            "tenant_id": f"tenant-{vehicle}",
            "device_id": f"dev-{vehicle}",
            "vehicle_id": vehicle,
            "boot_id": "00000000-0000-4000-8000-00000000b001",
            "sequence": n,
            "occurred_at": f"2026-01-01T00:00:{n:02d}Z",
            "clock_uncertainty_ms": 0,
            "event_type": kind,
            "source": source,
            "payload": payload,
        }
    )


def test_adv_0010_59_events_of_another_vehicle_do_not_close_this_incident() -> None:
    """``to_input_event`` descarta ``tenant_id``, ``vehicle_id`` y ``device_id``: un
    ``close`` de otro tenant/vehículo en el journal cierra el incidente de este."""
    panic = _wire(1, "veh-a", "panic.pressed", "sensor_board", {"input_id": "p1", "mode": "silent"})
    s, _ = reduce_journal(_state(), [panic])  # type: ignore[list-item]
    inc = s.incidents[0].incident_id
    close = {
        "incident_id": str(inc),
        "action": "close",
        "actor_kind": "operator",
        "actor_ref": OPR,
        "session_id": "00000000-0000-4000-8000-00000000c590",
        "channel": "remote_signed",
    }
    foreign = [
        _wire(2, "veh-b", "incident.action", "edge", close),
        _wire(3, "veh-b", "incident.action", "edge", {**close, "session_id": str(uuid4())}),
    ]
    final, _ = reduce_journal(_state(), [panic, *foreign])  # type: ignore[list-item]
    assert final.security is SecurityState.INCIDENT
