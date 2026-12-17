"""Tests del verificador 2 del PR #13 (correcciones de ADV-0013-02/-03 y V-0013-01 a 03).

Cada test intenta romper una corrección con una variante cercana del hallazgo original y
falla contra el código revisado: ``xfail(strict=True)``. La aserción fija lo que exige la
documentación citada; solo ian puede declarar inválido un test (METODOLOGIA §3.3).
Hallazgos V2-0013-NN.

Todo es sintético: identificadores ``sim-*``, UUID con ceros y llaves generadas en la corrida.
"""

from __future__ import annotations

import json
import random
import sqlite3
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from _support import cloud_spec_kit as kit
from _support.events import BOOT, make_event
from guardian_adapters.cloud import Ack, BatchResponse
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import parse_event
from guardian_domain.clock import VirtualClock
from guardian_edge.projection import format_utc
from guardian_edge.sync import SyncClient, SyncPolicy

T0 = datetime(2026, 1, 1, tzinfo=UTC)
PANIC = {"input_id": "panic-1", "mode": "silent"}


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as s:
        yield s


@pytest.fixture
def cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> kit.Cloud:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    clock: VirtualClock[Any] = VirtualClock(kit.T0)
    return kit.Cloud(tmp_path / "cloud", clock)


@pytest.fixture
def fa(cloud: kit.Cloud) -> kit.EventFactory:
    return kit.EventFactory(cloud.creds["a"], base=1)


def _statuses(reply: kit.Reply) -> list[tuple[str, str | None, str | None]]:
    assert reply.status == 200, (reply.status, reply.body)
    return [(a["status"], a.get("code"), a.get("reason")) for a in reply.acks]


# ---------------------------------------------------------------------------
# V2-0013-01: cada fila dañada retenida (ADV-0013-03) cuenta como una falla del cliente y
# dispara el backoff exponencial. Con k filas dañadas delante de un pánico, el pánico solo
# sale tras k esperas crecientes: el outbox ya no se bloquea, pero un P0 se retrasa sin
# motivo (la fila ya quedó retenida; no hay nada que esperar de la nube).
# ---------------------------------------------------------------------------


class _AcceptingCloud:
    """Una nube que acepta todo lo que recibe."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        self.sent.extend(str(json.loads(e)["event_id"]) for e in events)
        return BatchResponse(200, tuple(Ack(parse_event(e).event_id, "accepted") for e in events))


@pytest.mark.xfail(
    strict=True,
    reason="V2-0013-01: cada fila retenida como journal_corrupted dispara el backoff "
    "exponencial del cliente; con 20 filas dañadas delante, el pánico sale tras ~83 min",
)
def test_v2_0013_01_damaged_rows_do_not_delay_a_later_panic_by_backoff(
    store: SqliteEventStore, tmp_path: Path
) -> None:
    damaged = 20
    events = [
        make_event(n, event_type="ignition.changed", payload={"ignition_on": True})
        for n in range(damaged + 1)
    ]
    panic = make_event(damaged + 1, eid=99, event_type="panic.pressed", payload=PANIC)
    panic = panic.model_copy(update={"occurred_at": format_utc(T0 + timedelta(seconds=10))})
    store.receive_many([*events, panic])
    store.process_inbox()
    # Un daño de disco que alcanza varias filas seguidas (una o más páginas de SQLite).
    with sqlite3.connect(tmp_path / "edge" / "journal.db") as con:
        for event in events[:damaged]:
            con.execute(
                "UPDATE journal SET raw_sha256 = ? WHERE event_id = ?",
                ("0" * 64, str(event.event_id)),
            )
    accepting = _AcceptingCloud()
    policy = SyncPolicy()
    client = SyncClient(store, accepting, policy, random.Random(1))  # noqa: S311 - determinista
    now = T0
    for _ in range(damaged + 5):
        if str(panic.event_id) in accepting.sent:
            break
        result = client.run_once(now)
        # El reloj avanza solo hasta el próximo intento que el cliente acepta.
        now = max(now + timedelta(milliseconds=1), result.next_attempt_at)
    assert str(panic.event_id) in accepting.sent
    assert store.outbox_state().held_invalid == damaged
    # PROTOCOLO §3.5: la fila dañada queda retenida y "el resto sigue en el próximo intento";
    # el cliente nunca espera más que max_backoff_s (ADV-0013-05). Retener filas ya retenidas
    # no es una falla de la nube: el pánico no espera más que una espera máxima en total.
    elapsed = (now - T0).total_seconds()
    assert elapsed <= policy.max_backoff_s, elapsed


# ---------------------------------------------------------------------------
# V2-0013-02: la corrección de V-0013-03 dice "salir de ALERT, INCIDENT o RECOVERY solo lo
# hace la acción del operador", pero solo bloquea el destino RECOVERY/NORMAL. ALERT ->
# SUSPICIOUS (prohibida en SECURITY_TRANSITIONS; el schema solo cubre la salida de INCIDENT)
# y un incident.updated con security_state SUSPICIOUS se aceptan: el vehículo o el
# incidente bajan de ALERT/INCIDENT sin operador (ADR-0010 regla 5, INV-06).
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="V2-0013-02: la nube acepta security.state_changed ALERT->SUSPICIOUS y un "
    "incident.updated con security_state SUSPICIOUS: sale de ALERT/INCIDENT sin operador",
)
@pytest.mark.parametrize(
    "via",
    ["state_changed_alert_to_suspicious", "updated_open_suspicious", "updated_ack_suspicious"],
)
def test_v2_0013_02_leaving_alert_or_incident_downwards_without_operator_is_rejected(
    cloud: kit.Cloud, fa: kit.EventFactory, via: str
) -> None:
    door = fa.ev("door.opened")
    created = fa.incident(
        [door],
        kind="unauthorized_entry",
        severity="high",
        security_state="ALERT",
        rule_id="R-002",
    )
    escalation = fa.ev(
        "security.state_changed",
        {
            "dimension": "security",
            "from_state": "NORMAL",
            "to_state": "ALERT",
            "rule_id": "R-002",
            "rule_version": 1,
            "cause_event_ids": [door["event_id"]],
        },
    )
    if via == "state_changed_alert_to_suspicious":
        step = fa.ev(
            "security.state_changed",
            {
                "dimension": "security",
                "from_state": "ALERT",
                "to_state": "SUSPICIOUS",
                "rule_id": "R-006",
                "rule_version": 1,
                "cause_event_ids": [door["event_id"]],
            },
        )
    else:
        status = "open" if via == "updated_open_suspicious" else "acknowledged"
        step = fa.incident(
            [door],
            updated=True,
            kind="unauthorized_entry",
            severity="high",
            status=status,
            security_state="SUSPICIOUS",
            rule_id="R-002",
        )
        step["payload"]["incident_id"] = created["payload"]["incident_id"]
    acks = _statuses(cloud.send([door, created, escalation, step]))
    assert acks[:3] == [("accepted", None, None)] * 3, acks
    assert acks[3][0] == "rejected", acks
