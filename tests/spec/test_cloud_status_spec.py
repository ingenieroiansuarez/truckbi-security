"""Especificación de `GET /v1/vehicles/{vehicle_id}/guardian/status` y del monitor de latidos.

Fuente: SPRINT-04-PLAN §7.2, PROTOCOLO §4, ADR-0018 y METODOLOGIA §9 (INV-02: la ausencia de
latidos nunca produce `ALERT`, `INCIDENT` ni un robo). API esperada:
`create_app(..., heartbeat_timeout_s=90)`.

Cubre: la respuesta del ejemplo del plan; `ONLINE`, `OFFLINE` y `UNKNOWN` con la hora de la nube
y sus bordes; el reloj que retrocede; qué latidos cuentan (aceptados y del propio dispositivo);
`reported` por mayor `sequence`; `incidents` en orden de llegada; 401 y 403 sin enumeración;
aislamiento; persistencia; bases del PR A; e INV-02 como propiedad con un modelo.

Ambigüedades S4B-01 a S4B-04 (ver cada test y el informe).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb

pytestmark = pytest.mark.spec

PR_A_DUMP = Path(__file__).parent / "fixtures" / "cloud_pr_a" / "cloud.sql"
UNKNOWN = {"state": "UNKNOWN", "last_heartbeat_at": None, "heartbeat_age_s": None}
REPORTED_KEYS = (
    "security_state",
    "connectivity_state",
    "power_state",
    "health_state",
    "config_version",
    "outbox_backlog",
)


@pytest.fixture
def clock() -> kb.MovableClock:
    return kb.MovableClock()


@pytest.fixture
def cloud(tmp_path: Path, clock: kb.MovableClock, monkeypatch: pytest.MonkeyPatch) -> kit.Cloud:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    return kit.Cloud(tmp_path / "cloud", clock)


@pytest.fixture
def fa(cloud: kit.Cloud) -> kit.EventFactory:
    return kit.EventFactory(cloud.creds["a"], base=60)


def _status(cloud: kit.Cloud, cred: str = "a") -> dict[str, Any]:
    reply = kb.request(cloud, kb.status_path(cloud.creds[cred].vehicle_id), cred=cred)
    assert reply.status == 200, (reply.status, reply.body)
    data: dict[str, Any] = reply.json()
    assert set(data) == {"vehicle_id", "as_of", "connectivity", "reported", "incidents"}
    assert set(data["connectivity"]) == {"state", "last_heartbeat_at", "heartbeat_age_s"}
    return data


def _heartbeat(fa: kit.EventFactory, payload: Mapping[str, Any] | None = None, **env: Any) -> Any:
    return fa.ev("device.heartbeat", {**kit.PAYLOADS["device.heartbeat"], **(payload or {})}, **env)


def _reported(event: Mapping[str, Any]) -> dict[str, Any]:
    payload = event["payload"]
    return {"occurred_at": event["occurred_at"], **{k: payload[k] for k in REPORTED_KEYS}}


def _accept(cloud: kit.Cloud, *events: Any, cred: str = "a") -> None:
    assert kb.statuses(cloud.send(events, cred=cred)) == ["accepted"] * len(events)


# ---------------------------------------------------------------------------
# Forma y conectividad
# ---------------------------------------------------------------------------


def test_example_of_the_plan(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    """El ejemplo de §7.2, con un `occurred_at` de tres días antes (backlog de 72 h):
    `last_heartbeat_at` es la hora en que la nube lo aceptó, no la del camión."""
    kit.advance(clock, 580)
    heartbeat = _heartbeat(fa, occurred_at="2025-12-29T00:09:40Z")
    door = fa.ev("panic.pressed")
    incident = fa.incident([door])
    _accept(cloud, heartbeat, door, incident)
    kit.advance(clock, 20)
    assert _status(cloud) == {
        "vehicle_id": "sim-vehicle-01",
        "as_of": "2026-01-01T00:10:00Z",
        "connectivity": {
            "state": "ONLINE",
            "last_heartbeat_at": "2026-01-01T00:09:40Z",
            "heartbeat_age_s": 20,
        },
        "reported": {
            "occurred_at": "2025-12-29T00:09:40Z",
            "security_state": "NORMAL",
            "connectivity_state": "ONLINE",
            "power_state": "MAIN",
            "health_state": "HEALTHY",
            "config_version": 1,
            "outbox_backlog": 0,
        },
        "incidents": [
            {
                "incident_id": incident["payload"]["incident_id"],
                "kind": "panic",
                "severity": "critical",
                "security_state": "INCIDENT",
            }
        ],
    }


def test_without_heartbeats_connectivity_is_unknown(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    """Otros eventos no son latidos: un edge que sube pero no late sigue `UNKNOWN` (§7.8)."""
    for _ in range(2):
        status = _status(cloud)
        assert status["connectivity"] == UNKNOWN
        assert status["reported"] is None
        assert status["incidents"] == []
        _accept(cloud, fa.ev("ignition.changed"), fa.ev("connectivity.cellular_lost"))
        kit.advance(clock, 1_000_000)


@pytest.mark.parametrize(
    ("timeout", "age", "state"),
    [
        (None, 0, "ONLINE"),
        (None, 90, "ONLINE"),
        (None, 91, "OFFLINE"),
        (None, 259_200, "OFFLINE"),
        (10, 10, "ONLINE"),
        (10, 11, "OFFLINE"),
        (600, 600, "ONLINE"),
    ],
)
def test_heartbeat_timeout(  # noqa: PLR0917 - parámetros de pytest
    tmp_path: Path,
    clock: kb.MovableClock,
    monkeypatch: pytest.MonkeyPatch,
    timeout: int | None,
    age: int,
    state: str,
) -> None:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    options = {} if timeout is None else {"heartbeat_timeout_s": timeout}
    cloud = kit.Cloud(tmp_path / "c", clock, **options)
    _accept(cloud, _heartbeat(kit.EventFactory(cloud.creds["a"], base=61)))
    kit.advance(clock, age)
    assert _status(cloud)["connectivity"] == {
        "state": state,
        "last_heartbeat_at": "2026-01-01T00:00:00Z",
        "heartbeat_age_s": age,
    }


def test_age_is_floored_but_the_state_uses_the_real_age(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    """AMBIGÜEDAD S4B-01: a 90,5 s la edad ya es mayor que 90 (`OFFLINE`), aunque
    `heartbeat_age_s`, redondeado hacia abajo, muestre 90."""
    _accept(cloud, _heartbeat(fa))
    kit.advance(clock, 89.999)
    assert _status(cloud)["connectivity"]["heartbeat_age_s"] == 89
    assert _status(cloud)["connectivity"]["state"] == "ONLINE"
    kit.advance(clock, 0.501)
    connectivity = _status(cloud)["connectivity"]
    assert connectivity["heartbeat_age_s"] == 90
    assert type(connectivity["heartbeat_age_s"]) is int
    assert connectivity["state"] == "OFFLINE"


def test_age_is_zero_if_the_cloud_clock_goes_back(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    kit.advance(clock, 1000)
    _accept(cloud, _heartbeat(fa))
    kit.advance(clock, -600)
    status = _status(cloud)
    assert status["as_of"] == "2026-01-01T00:06:40Z"
    assert status["connectivity"] == {
        "state": "ONLINE",
        "last_heartbeat_at": "2026-01-01T00:16:40Z",
        "heartbeat_age_s": 0,
    }


def test_offline_recovers_with_a_new_heartbeat(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    _accept(cloud, _heartbeat(fa))
    kit.advance(clock, 500)
    assert _status(cloud)["connectivity"]["state"] == "OFFLINE"
    _accept(cloud, _heartbeat(fa))
    assert _status(cloud)["connectivity"] == {
        "state": "ONLINE",
        "last_heartbeat_at": "2026-01-01T00:08:20Z",
        "heartbeat_age_s": 0,
    }


# ---------------------------------------------------------------------------
# Qué latidos cuentan
# ---------------------------------------------------------------------------


def test_a_duplicate_heartbeat_does_not_refresh(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    """AMBIGÜEDAD S4B-02: "aceptó" es el ACK `accepted`. Un `duplicate` no tiene efectos
    (INV-05), tampoco sobre la conectividad."""
    heartbeat = _heartbeat(fa)
    _accept(cloud, heartbeat)
    kit.advance(clock, 200)
    assert kb.statuses(cloud.send([heartbeat])) == ["duplicate"]
    assert _status(cloud)["connectivity"] == {
        "state": "OFFLINE",
        "last_heartbeat_at": "2026-01-01T00:00:00Z",
        "heartbeat_age_s": 200,
    }


@pytest.mark.parametrize("case", ["contract", "version", "reused"])
def test_a_rejected_heartbeat_does_not_count(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock, case: str
) -> None:
    first = _heartbeat(fa)
    _accept(cloud, first)
    before = _status(cloud)
    kit.advance(clock, 200)
    bad = {
        "contract": lambda: _heartbeat(fa, {"uptime_s": -1}),
        "version": lambda: _heartbeat(fa, {"security_state": "ALERT"}, schema_version="1.999"),
        "reused": lambda: _heartbeat(
            fa, {"security_state": "ALERT"}, event_id=first["event_id"], sequence=99
        ),
    }[case]()
    assert kb.statuses(cloud.send([bad])) == ["rejected"]
    after = _status(cloud)
    assert after["reported"] == before["reported"]
    assert after["connectivity"]["last_heartbeat_at"] == "2026-01-01T00:00:00Z"
    assert after["connectivity"]["state"] == "OFFLINE"


def test_only_the_heartbeats_of_the_credential_device_count(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    """Un latido con el `device_id` de una fuente aprovisionada puede subir, pero no es del
    dispositivo de la credencial."""
    foreign = _heartbeat(fa, {"security_state": "ALERT"}, device_id="sim-device-01", sequence=500)
    _accept(cloud, foreign)
    status = _status(cloud)
    assert status["connectivity"] == UNKNOWN
    assert status["reported"] is None


def test_reported_is_the_heartbeat_with_the_highest_sequence(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    """Un latido viejo que llega tarde renueva la conectividad (la nube lo aceptó ahora),
    pero no pisa lo que dijo el más nuevo, ni entre lotes ni dentro de uno."""
    newest = _heartbeat(fa, {"security_state": "ALERT", "outbox_backlog": 4}, sequence=50)
    _accept(cloud, newest, _heartbeat(fa, {"power_state": "BACKUP"}, sequence=49))
    assert _status(cloud)["reported"] == _reported(newest)
    kit.advance(clock, 300)
    late = _heartbeat(fa, occurred_at="2026-01-01T09:00:00Z", sequence=9)
    _accept(cloud, late)
    status = _status(cloud)
    assert status["reported"] == _reported(newest)
    assert status["connectivity"]["last_heartbeat_at"] == "2026-01-01T00:05:00Z"
    newer = _heartbeat(fa, {"connectivity_state": "OFFLINE", "config_version": 3}, sequence=100)
    _accept(cloud, newer)
    assert _status(cloud)["reported"] == _reported(newer)


def test_the_cloud_never_changes_reported(
    cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    """INV-02: 30 días sin latidos cambian solo `as_of`, `state` y `heartbeat_age_s`."""
    _accept(cloud, _heartbeat(fa))
    before = _status(cloud)
    kit.advance(clock, 30 * 86_400)
    after = _status(cloud)
    assert after["reported"] == before["reported"]
    assert after["incidents"] == before["incidents"] == []
    assert after["connectivity"] == {
        "state": "OFFLINE",
        "last_heartbeat_at": before["connectivity"]["last_heartbeat_at"],
        "heartbeat_age_s": 30 * 86_400,
    }


# ---------------------------------------------------------------------------
# Incidentes
# ---------------------------------------------------------------------------


def test_incidents_in_arrival_order_with_their_current_view(
    cloud: kit.Cloud, fa: kit.EventFactory
) -> None:
    door, panic = fa.ev("door.opened"), fa.ev("panic.pressed")
    # El primero en llegar tiene el `incident_id` mayor: el orden no es el del ID.
    first = {
        "incident_id": kit.synth_uuid(0xFFFF),
        "kind": "unauthorized_entry",
        "severity": "high",
    }
    second = {"incident_id": kit.synth_uuid(0x0001), "kind": "panic", "severity": "critical"}
    _accept(
        cloud,
        door,
        fa.incident([door], **first, security_state="ALERT"),
        panic,
        fa.incident([panic], **second, security_state="INCIDENT"),
    )
    assert _status(cloud)["incidents"] == [
        {**first, "security_state": "ALERT"},
        {**second, "security_state": "INCIDENT"},
    ]
    _accept(cloud, fa.incident([door], updated=True, **first, security_state="INCIDENT"))
    assert _status(cloud)["incidents"] == [
        {**first, "security_state": "INCIDENT"},
        {**second, "security_state": "INCIDENT"},
    ]


def test_rejected_incidents_are_not_shown(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    """INV-02: un incidente que solo se apoya en latidos o conectividad no llega al tablero."""
    heartbeat, lost = _heartbeat(fa), fa.ev("connectivity.cellular_lost")
    reply = cloud.send([heartbeat, lost, fa.incident([heartbeat, lost])])
    assert kb.statuses(reply) == ["accepted", "accepted", "rejected"]
    assert _status(cloud)["incidents"] == []


def test_each_vehicle_sees_only_its_own_data(cloud: kit.Cloud, fa: kit.EventFactory) -> None:
    panic = fa.ev("panic.pressed")
    _accept(cloud, _heartbeat(fa, {"security_state": "INCIDENT"}), panic, fa.incident([panic]))
    assert len(_status(cloud)["incidents"]) == 1
    for cred in ("a3", "b"):
        status = _status(cloud, cred)
        assert status["vehicle_id"] == cloud.creds[cred].vehicle_id
        assert status["connectivity"] == UNKNOWN
        assert status["reported"] is None
        assert status["incidents"] == []


# ---------------------------------------------------------------------------
# 401 y 403
# ---------------------------------------------------------------------------


def test_every_credential_failure_is_the_same_401(cloud: kit.Cloud) -> None:
    replies = kb.unauthorized_replies(cloud, kb.status_path())
    assert {name: r.status for name, r in replies.items()} == dict.fromkeys(replies, 401)
    config = kb.request(cloud, kb.config_path(), sign_with=kit.Key.generate())
    assert {r.body for r in replies.values()} == {config.body}


def test_another_vehicle_is_the_same_403_exists_or_not(cloud: kit.Cloud) -> None:
    """Mismo tenant, otro tenant, inexistente o el `device_id` puesto como vehículo."""
    others = ("sim-vehicle-03", "sim-vehicle-02", "sim-vehicle-99", "sim-edge-01")
    replies = [kb.request(cloud, kb.status_path(v)) for v in others]
    assert [r.status for r in replies] == [403] * len(others)
    assert len({r.body for r in replies}) == 1
    assert len({tuple(sorted(r.headers.items())) for r in replies}) == 1
    for vehicle in others:
        assert vehicle.encode() not in replies[0].body


# ---------------------------------------------------------------------------
# Persistencia y bases del PR A
# ---------------------------------------------------------------------------


def _reopen(cloud: kit.Cloud, path: Path) -> None:
    from guardian_mock_cloud import CloudStore, create_app

    cloud.store.close()
    cloud.store = CloudStore.open(path)
    cloud.app = create_app(
        registry=kit.registry_for(cloud.creds.values()), store=cloud.store, clock=cloud.clock
    )


def test_status_survives_a_restart_of_the_cloud(
    tmp_path: Path, cloud: kit.Cloud, fa: kit.EventFactory, clock: kb.MovableClock
) -> None:
    """AMBIGÜEDAD S4B-03: §7.2 habla de tablas nuevas, así que el último latido se guarda y no
    vuelve a `UNKNOWN` al reiniciar la nube."""
    panic = fa.ev("panic.pressed")
    _accept(cloud, _heartbeat(fa), panic, fa.incident([panic]))
    kit.advance(clock, 30)
    before = _status(cloud)
    _reopen(cloud, tmp_path / "cloud" / "cloud.db")
    assert _status(cloud) == before


@pytest.fixture
def pr_a_cloud(
    tmp_path: Path, clock: kb.MovableClock, monkeypatch: pytest.MonkeyPatch
) -> kit.Cloud:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    directory = tmp_path / "pr-a"
    directory.mkdir(mode=0o700)
    con = sqlite3.connect(directory / "cloud.db")
    con.executescript(PR_A_DUMP.read_text(encoding="utf-8"))
    con.close()
    cloud = kit.Cloud(directory, clock)
    # La base trae gastados los nonces `spec-nonce-…1` y `…2`: los nuevos llevan otro prefijo.
    cloud.nonce = kit.NonceSource("after-pr-a")
    return cloud


def test_a_pr_a_database_opens_and_keeps_its_data(pr_a_cloud: kit.Cloud) -> None:
    kept = [kit.synth_uuid(0xC5A0_0000 + n) for n in range(3)]
    assert pr_a_cloud.stored_ids() == kept
    assert [a.kind for a in pr_a_cloud.store.anomalies()] == ["event_id_reused"]
    assert _status(pr_a_cloud)["incidents"] == [
        {
            "incident_id": kit.synth_uuid(0x1C1DA),
            "kind": "unauthorized_entry",
            "severity": "high",
            "security_state": "ALERT",
        }
    ]


def test_a_pr_a_database_still_rejects_its_spent_nonces(pr_a_cloud: kit.Cloud) -> None:
    """Actualizar la nube no puede reabrir la ventana de replay (ADR-0018 paso 4)."""
    reply = kb.request(pr_a_cloud, kb.status_path(), nonce="spec-nonce-000000000001")
    assert reply.status == 401


def test_a_pr_a_database_works_with_new_heartbeats(
    tmp_path: Path, pr_a_cloud: kit.Cloud, clock: kb.MovableClock
) -> None:
    """AMBIGÜEDAD S4B-04: el PR A no guardó cuándo aceptó sus latidos. No se fija qué muestra
    `connectivity` por ellos; un latido nuevo la pone `ONLINE` con su hora."""
    kit.advance(clock, 3600)
    fa = kit.EventFactory(pr_a_cloud.creds["a"], base=62)
    heartbeat = _heartbeat(fa, sequence=10)
    _accept(pr_a_cloud, heartbeat)
    for _ in range(2):
        status = _status(pr_a_cloud)
        assert status["connectivity"] == {
            "state": "ONLINE",
            "last_heartbeat_at": "2026-01-01T01:00:00Z",
            "heartbeat_age_s": 0,
        }
        assert status["reported"] == _reported(heartbeat)
        _reopen(pr_a_cloud, tmp_path / "pr-a" / "cloud.db")


# ---------------------------------------------------------------------------
# INV-02 en la nube: propiedad con modelo
# ---------------------------------------------------------------------------


_STATES = {
    "security_state": ("NORMAL", "SUSPICIOUS", "ALERT", "INCIDENT", "RECOVERY"),
    "connectivity_state": ("ONLINE", "DEGRADED", "OFFLINE"),
    "power_state": ("MAIN", "BACKUP", "LOW_POWER"),
}


@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(data=st.data())
def test_inv02_heartbeats_reads_and_silence_only_move_connectivity(
    data: st.DataObject, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ninguna secuencia de latidos (nuevos, viejos o repetidos), consultas y tiempo sin latidos
    crea eventos, incidentes o anomalías, ni cambia `reported` o `incidents`. Vale también si
    el edge informó `ALERT` o `INCIDENT` en su latido: la nube no abre nada por eso."""
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    with tempfile.TemporaryDirectory() as tmp:
        clock = kb.MovableClock()
        cloud = kit.Cloud(Path(tmp) / "c", clock)
        fa = kit.EventFactory(cloud.creds["a"], base=63)
        stored: list[str] = []
        if data.draw(st.booleans(), label="incidente previo"):
            panic = fa.ev("panic.pressed")
            incident = fa.incident([panic])
            _accept(cloud, panic, incident)
            stored = [panic["event_id"], incident["event_id"]]
        incidents = _status(cloud)["incidents"]
        assert len(incidents) == len(stored) // 2
        sent: list[dict[str, Any]] = []
        last_at = None
        sequences = data.draw(st.permutations(range(100, 125)), label="secuencias")
        steps = st.sampled_from(("beat", "repeat", "wait", "status", "config"))
        for step in data.draw(st.lists(steps, min_size=1, max_size=15)):
            if step == "beat":
                states = {k: data.draw(st.sampled_from(v)) for k, v in _STATES.items()}
                beat = _heartbeat(fa, states, sequence=sequences[len(sent)])
                _accept(cloud, beat)
                sent.append(beat)
                stored.append(beat["event_id"])
                last_at = clock.now()
            elif step == "repeat" and sent:
                assert kb.statuses(cloud.send([sent[-1]])) == ["duplicate"]
            elif step == "wait":
                kit.advance(clock, data.draw(st.sampled_from((1, 60, 90, 91, 3600, 259_200))))
            elif step == "config":
                assert kb.request(cloud, kb.config_path()).status == 200
            status = _status(cloud)
            assert status["as_of"] == kit.fmt_ts(clock.now())
            assert status["incidents"] == incidents
            newest = max(sent, key=lambda e: e["sequence"], default=None)
            assert status["reported"] == (None if newest is None else _reported(newest))
            if last_at is None:
                assert status["connectivity"] == UNKNOWN
            else:
                age = (clock.now() - last_at) // timedelta(seconds=1)
                assert status["connectivity"] == {
                    "state": "ONLINE" if age <= 90 else "OFFLINE",
                    "last_heartbeat_at": kit.fmt_ts(last_at),
                    "heartbeat_age_s": age,
                }
            assert cloud.stored_ids() == stored
            assert list(cloud.store.anomalies()) == []
        cloud.store.close()
