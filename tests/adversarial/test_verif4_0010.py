"""Tests del cuarto verificador del PR #10 (Sprint 3, PR A), sobre ``74ccf8a``.

Comprueban variantes de V3-0010-01 que el autor no probó: el tope de evidencia lo
vacía un solo tamper agregado, y un fallo bajo el umbral posterior a uno ya formado
debe sobrevivir al cierre aunque la evidencia ``identity`` haya salido por el tope (la
dirección insegura sería consumirlo). Los marcados ``xfail(strict=True)`` serían
problemas nuevos (V4-0010-NN); la aserción no se cambia.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from guardian_domain.reducer import (
    SOURCE_LIMIT,
    IncidentOpened,
    InputEvent,
    fold,
)
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
    state_hash,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
FAILED = {"method": "nfc_pin", "reason": "bad_pin"}
TAMPER = {"sensor_id": "s1", "kind": "enclosure_open"}


def _ev(n: int, kind: str, payload: Mapping[str, object], at: float) -> InputEvent:
    return InputEvent(UUID(int=n), kind, n, T0 + timedelta(seconds=at), "simulation", payload)


def _moving_with_driver() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=False, maintenance_window=False, driver_authenticated=True),
        at=T0,
    )


def _close(state: GuardianState, n: int, at: float) -> GuardianState:
    payload = {
        "incident_id": str(state.incidents[0].incident_id),
        "action": "close",
        "actor_kind": "operator",
        "actor_ref": "opr-" + "c" * 32,
        "session_id": "00000000-0000-4000-8000-0000000000cc",
        "channel": "remote_signed",
    }
    return fold(state, [_ev(n, "incident.action", payload, at)])[0]


def _flood(n: int, at: float) -> InputEvent:
    """Un tamper agregado con ``SOURCE_LIMIT`` sensores: llena el tope de evidencia."""
    sensors = [f"t{k:03d}" for k in range(SOURCE_LIMIT)]
    payload = {"sensor_id": "s1", "kind": "enclosure_open", "aggregate": {"sensor_ids": sensors}}
    return _ev(n, "tamper.detected", payload, at)


def test_v4_0010_evicted_by_one_aggregate_tamper_still_consumes_the_formed_failures() -> None:
    """V3-0010-01 con el tope vaciado por un solo evento agregado (una clave por sensor)."""
    events = [_ev(n, "identity.failed", FAILED, n) for n in (1, 2, 3)]
    events += [_ev(4, "tamper.detected", TAMPER, 4), _flood(5, 5)]
    s, _ = fold(_moving_with_driver(), events)
    assert s.security is SecurityState.ALERT
    assert not any(e.key == ("identity",) for e in s.evidence)
    assert [f.formed for f in s.identity_failures] == [False, False, True]
    s = _close(s, 50, 100)
    assert s.security is SecurityState.RECOVERY
    assert s.identity_failures == ()
    s, steps = fold(
        s, [_ev(51, "identity.failed", FAILED, 110), _ev(52, "tamper.detected", TAMPER, 111)]
    )
    assert s.security is SecurityState.RECOVERY
    assert not any(isinstance(d, IncidentOpened) for st in steps for d in st.decisions)


def test_v4_0010_failure_below_threshold_after_a_formed_one_survives_the_close() -> None:
    """Dirección insegura: un fallo posterior al formado que quedó bajo el umbral (los
    anteriores vencieron por la ventana) no se consume, aunque el tope ya sacara la
    evidencia ``identity``. Con él y dos fallos más después del cierre se forma evidencia."""
    events = [_ev(1, "identity.failed", FAILED, 0), _ev(2, "identity.failed", FAILED, 0)]
    events += [_ev(3, "tamper.detected", TAMPER, 1)]
    events += [_ev(5, "identity.failed", FAILED, 300)]  # tercer fallo: forma evidencia
    events += [_ev(6, "identity.failed", FAILED, 650)]  # 1 y 2 vencieron: suma 2, no forma
    events += [_flood(7, 651)]
    s, _ = fold(_moving_with_driver(), events)
    assert s.security is SecurityState.ALERT
    assert not any(e.key == ("identity",) for e in s.evidence)
    assert [f.formed for f in s.identity_failures] == [True, False]
    s = _close(s, 60, 700)
    assert s.security is SecurityState.RECOVERY
    assert [f.event_id for f in s.identity_failures] == [UUID(int=6)]
    s, _ = fold(
        s, [_ev(61, "identity.failed", FAILED, 710), _ev(62, "identity.failed", FAILED, 711)]
    )
    assert any(e.key == ("identity",) for e in s.evidence)


def test_v4_0010_state_hash_sees_the_formed_flag() -> None:
    """``formed`` decide qué consume R-007: dos estados que solo difieren en él no pueden
    tener el mismo ``state_hash`` (el replay lo compara)."""
    events = [_ev(n, "identity.failed", FAILED, n) for n in (1, 2, 3)]
    s, _ = fold(_moving_with_driver(), events)
    flipped = replace(
        s, identity_failures=tuple(replace(f, formed=False) for f in s.identity_failures)
    )
    assert state_hash(flipped) != state_hash(s)


def test_v4_0010_close_consumes_up_to_the_last_formed_failure_not_the_first() -> None:
    """Con dos fallos formados (el 3.º y el 4.º), R-007 consume hasta el último. Si
    consumiera solo hasta el primero, el 4.º seguiría contando y dos fallos nuevos más un
    tamper de s1 abrirían incidente en RECOVERY (V0010-03 con un fallo menos)."""
    events = [_ev(n, "identity.failed", FAILED, n) for n in (1, 2, 3, 4)]
    events += [_ev(5, "tamper.detected", TAMPER, 5), _flood(6, 6)]
    s, _ = fold(_moving_with_driver(), events)
    assert [f.formed for f in s.identity_failures] == [False, False, True, True]
    s = _close(s, 70, 100)
    assert s.identity_failures == ()
    s, steps = fold(
        s,
        [
            _ev(71, "identity.failed", FAILED, 110),
            _ev(72, "identity.failed", FAILED, 111),
            _ev(73, "tamper.detected", TAMPER, 112),
        ],
    )
    assert s.security is SecurityState.RECOVERY
    assert not any(isinstance(d, IncidentOpened) for st in steps for d in st.decisions)
