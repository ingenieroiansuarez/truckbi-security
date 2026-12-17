"""Tests del verificador 3 del PR #13 (correcciones de V2-0013-01 y V2-0013-02).

Cada test intenta romper una corrección con una variante cercana del hallazgo original y
falla contra el código revisado: ``xfail(strict=True)`` con la excepción que espera. La
aserción fija lo que exige la documentación citada; solo ian puede declarar inválido un test
(METODOLOGIA §3.3). Hallazgos V3-0013-NN.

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
from guardian_adapters.sqlite_store import JournalCorrupted, SqliteEventStore
from guardian_contracts import GuardianEvent, parse_event
from guardian_domain.clock import VirtualClock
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


class _AcceptingCloud:
    """Una nube que acepta todo lo que recibe."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        self.sent.extend(str(json.loads(e)["event_id"]) for e in events)
        return BatchResponse(200, tuple(Ack(parse_event(e).event_id, "accepted") for e in events))


def _journal(store: SqliteEventStore, count: int) -> tuple[list[GuardianEvent], GuardianEvent]:
    events = [
        make_event(n, event_type="ignition.changed", payload={"ignition_on": True})
        for n in range(count)
    ]
    panic = make_event(count, eid=99, event_type="panic.pressed", payload=PANIC)
    store.receive_many([*events, panic])
    store.process_inbox()
    return events, panic


# ---------------------------------------------------------------------------
# V3-0013-01: la corrección de V2-0013-02 exige que un incidente declare ALERT o INCIDENT,
# pero no mira el incidente que ya existe. Un incident.updated (o un incident.created que
# reusa el incident_id) del mismo incidente lo baja de INCIDENT a ALERT, de critical a low o
# a otra clase, sin acción del operador. El reducer nunca cambia kind, severity ni
# security_state de un incidente abierto (solo suma fuentes y cambia status por R-007/R-008/
# R-010), así que un edge correcto nunca emite eso (ADR-0010 regla 5, V-0013-03, V2-0013-02).
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="V3-0013-01: la nube acepta que un incidente se baje a sí mismo (security_state "
    "INCIDENT->ALERT, severity critical->low o un incident.created que reusa su incident_id) "
    "sin acción del operador",
)
@pytest.mark.parametrize("via", ["updated_to_alert", "updated_to_low", "recreated_lower"])
def test_v3_0013_01_an_incident_is_not_lowered_without_operator(
    cloud: kit.Cloud, fa: kit.EventFactory, via: str
) -> None:
    panic = fa.ev("panic.pressed", PANIC)
    created = fa.incident([panic])  # panic, critical, INCIDENT, R-001
    escalation = fa.ev(
        "security.state_changed",
        {
            "dimension": "security",
            "from_state": "NORMAL",
            "to_state": "INCIDENT",
            "rule_id": "R-001",
            "rule_version": 1,
            "cause_event_ids": [panic["event_id"]],
        },
    )
    if via == "updated_to_alert":
        step = fa.incident([panic], updated=True, status="open", security_state="ALERT")
    elif via == "updated_to_low":
        step = fa.incident([panic], updated=True, status="open", severity="low")
    else:
        step = fa.incident(
            [panic], kind="unauthorized_entry", severity="low", security_state="ALERT"
        )
    step["payload"]["incident_id"] = created["payload"]["incident_id"]
    reply = cloud.send([panic, created, escalation, step])
    assert reply.status == 200, (reply.status, reply.body)
    acks = [(a["status"], a.get("code"), a.get("reason")) for a in reply.acks]
    assert acks[:3] == [("accepted", None, None)] * 3, acks
    assert acks[3][0] == "rejected", acks


# ---------------------------------------------------------------------------
# V3-0013-02: la corrección de V2-0013-01 trata todo ``JournalCorrupted`` de
# ``outbox_batch`` como "las filas dañadas ya quedaron retenidas" y no lo cuenta como falla.
# Pero el store también traduce ``SQLITE_CORRUPT`` (una página dañada de la base, no una
# fila) a ``JournalCorrupted``: no se retuvo nada y nunca se va a retener. El cliente
# reintenta cada ``base_backoff_s`` como mucho para siempre, sin backoff exponencial. Antes
# de la corrección ese caso iba por el backoff de V-0013-01.
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="V3-0013-02: una página dañada del índice del outbox es JournalCorrupted sin nada "
    "retenido; el cliente reintenta cada <= base_backoff_s para siempre, sin backoff",
)
def test_v3_0013_02_a_damaged_page_with_nothing_held_still_backs_off(
    store: SqliteEventStore, tmp_path: Path
) -> None:
    _journal(store, 5)
    path = tmp_path / "edge" / "journal.db"
    other = sqlite3.connect(path, isolation_level=None)
    try:
        other.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        (root,) = other.execute(
            "SELECT rootpage FROM sqlite_master WHERE name = 'outbox_by_state'"
        ).fetchone()
        (page_size,) = other.execute("PRAGMA page_size").fetchone()
        # Un daño de disco en la página del índice que usa la consulta de pendientes.
        with path.open("r+b") as raw:
            raw.seek((root - 1) * page_size)
            raw.write(b"\xff" * 16)
        # Una escritura confirmada por otra conexión invalida la caché de páginas del store.
        other.execute("CREATE TABLE sim_touch (x INTEGER)")
    finally:
        other.close()
    with pytest.raises(JournalCorrupted):
        store.outbox_batch()
    policy = SyncPolicy()
    client = SyncClient(store, _AcceptingCloud(), policy, random.Random(1))  # noqa: S311 - determinista
    now = T0
    waits: list[float] = []
    for _ in range(30):
        result = client.run_once(now)
        waits.append((result.next_attempt_at - now).total_seconds())
        now = max(now + timedelta(milliseconds=1), result.next_attempt_at)
    # PROTOCOLO §3.3: backoff exponencial con jitter. §3.5 solo exime del backoff a la fila
    # que quedó retenida; aquí no hay ninguna (V-0013-01: otra falla del store, backoff).
    assert max(waits) > policy.base_backoff_s, waits


# ---------------------------------------------------------------------------
# V3-0013-03: variante de ADV-0013-03. Una fila del journal cuyo ``raw`` deja de ser BLOB
# (un daño en la cabecera del registro cambia su tipo; ``integrity_check`` lo detecta como
# "non-BLOB value in journal.raw", pero solo al abrir) hace que ``pending_rows`` llame a
# ``bytes(str)``: ``TypeError`` sale de ``outbox_batch`` y de ``SyncClient.run_once`` en
# cada llamada, la fila nunca queda retenida y el pánico de detrás nunca sale.
# ---------------------------------------------------------------------------


def _strip_strict(path: Path, restore: str | None) -> str:
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.execute("PRAGMA writable_schema=ON")
        (sql,) = con.execute("SELECT sql FROM sqlite_master WHERE name = 'journal'").fetchone()
        (version,) = con.execute("PRAGMA schema_version").fetchone()
        new = restore if restore is not None else sql.replace(") STRICT", ")")
        con.execute("UPDATE sqlite_master SET sql = ? WHERE name = 'journal'", (new,))
        con.execute(f"PRAGMA schema_version = {int(version) + 1}")
    finally:
        con.close()
    return str(sql)


@pytest.mark.xfail(
    strict=True,
    raises=TypeError,
    reason="V3-0013-03: una fila del journal con raw TEXT hace que TypeError salga de "
    "SyncClient.run_once en cada llamada; la fila no se retiene y el pánico no sale",
)
def test_v3_0013_03_a_row_whose_raw_is_not_a_blob_is_held_and_does_not_escape(
    store: SqliteEventStore, tmp_path: Path
) -> None:
    events, panic = _journal(store, 2)
    path = tmp_path / "edge" / "journal.db"
    original = _strip_strict(path, None)
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.execute(
            "UPDATE journal SET raw = 'sim-garbage' WHERE event_id = ?",
            (str(events[0].event_id),),
        )
    finally:
        con.close()
    _strip_strict(path, original)
    accepting = _AcceptingCloud()
    client = SyncClient(store, accepting, SyncPolicy(), random.Random(1))  # noqa: S311 - determinista
    now = T0
    for _ in range(10):
        if str(panic.event_id) in accepting.sent:
            break
        result = client.run_once(now)
        now = max(now + timedelta(milliseconds=1), result.next_attempt_at)
    # PROTOCOLO §3.5: una fila que no pasa su huella o su contrato queda held_invalid
    # (journal_corrupted) y el resto sigue; ninguna excepción llega a quien llama (V-0013-01).
    assert str(panic.event_id) in accepting.sent
    assert store.outbox_state().held_invalid == 1
