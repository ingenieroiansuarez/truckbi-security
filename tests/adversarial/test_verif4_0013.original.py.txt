"""Tests del verificador 4 del PR #13 (correcciones de V3-0013-01 a 03).

Cada test intenta romper una corrección con una variante cercana del hallazgo original y
falla contra el código revisado: ``xfail(strict=True)`` con la excepción que espera. La
aserción fija lo que exige la documentación citada; solo ian puede declarar inválido un test
(METODOLOGIA §3.3). Hallazgos V4-0013-NN.

Todo es sintético: identificadores ``sim-*``, UUID con ceros y llaves generadas en la corrida.
"""

from __future__ import annotations

import json
import random
import sqlite3
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from _support import cloud_spec_kit as kit
from _support.events import BOOT, make_event
from guardian_adapters.cloud import Ack, BatchResponse
from guardian_adapters.sqlite_store import JournalRowsHeld, SqliteEventStore
from guardian_contracts import parse_event
from guardian_domain.clock import VirtualClock
from guardian_domain.reducer import INCIDENT_NAMESPACE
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


class _AcceptingCloud:
    """Una nube que acepta todo lo que recibe."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        self.sent.extend(str(json.loads(e)["event_id"]) for e in events)
        return BatchResponse(200, tuple(Ack(parse_event(e).event_id, "accepted") for e in events))


# ---------------------------------------------------------------------------
# V4-0013-01: la corrección de V3-0013-01 guarda la vista de cada incidente por
# ``(tenant_id, incident_id)`` y rechaza ``incident_id_reused`` si el id ya es de otro
# vehículo. El que llega primero se queda con el id. El reducer deriva el id de forma
# determinista, ``uuid5(INCIDENT_NAMESPACE, f"{event_id}:{rule_id}")``, con un namespace
# público. Un edge comprometido de otro vehículo del mismo tenant que conoce el ``event_id``
# del pánico de la víctima (la misma condición que ADV-0013-09) ocupa ese id con un incidente
# propio y válido (su propio pánico como fuente). Después el ``incident.created`` correcto de
# la víctima se rechaza, queda ``held_invalid`` en su edge y el operador nunca ve el
# incidente de pánico. Antes de la corrección no había ningún camino para esto.
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="V4-0013-01: un edge de otro vehículo del mismo tenant ocupa antes el incident_id "
    "derivable del pánico de la víctima; el incident.created correcto de la víctima se rechaza "
    "incident_id_reused",
)
def test_v4_0013_01_a_foreign_vehicle_cannot_take_an_incident_id_first(cloud: kit.Cloud) -> None:
    fa = kit.EventFactory(cloud.creds["a"], base=1)
    f3 = kit.EventFactory(cloud.creds["a3"], base=3)
    victim_panic = fa.ev("panic.pressed", PANIC)
    # El id que el reducer del edge de la víctima le va a dar a su incidente R-001.
    victim_incident_id = str(uuid.uuid5(INCIDENT_NAMESPACE, f"{victim_panic['event_id']}:R-001"))
    own_panic = f3.ev("panic.pressed", PANIC)
    squat = f3.incident([own_panic], incident_id=victim_incident_id)
    taken = cloud.send([own_panic, squat], cred="a3")
    if taken.status != 200 or [a["status"] for a in taken.acks] != ["accepted"] * 2:
        pytest.fail(f"preparación: el edge ajeno no ocupó el id: {taken.body!r}")
    reply = cloud.send([victim_panic, fa.incident([victim_panic], incident_id=victim_incident_id)])
    assert reply.status == 200, (reply.status, reply.body)
    acks = [(a["status"], a.get("code"), a.get("reason")) for a in reply.acks]
    # ADR-0010 regla 2 e INV-02: el incidente de un edge correcto, con evidencia propia del
    # vehículo, llega al operador. ADV-0013-55 y ADR-0018: lo que manda otro vehículo no
    # cambia lo que la nube acepta de este.
    assert acks == [("accepted", None, None)] * 2, acks


# ---------------------------------------------------------------------------
# V4-0013-02: variante de V3-0013-02. ``outbox_batch`` lanza ``JournalRowsHeld`` cuando
# encuentra filas dañadas, pero no mira si el ``UPDATE ... AND state = 'pending'`` de
# ``hold_corrupted`` retuvo alguna. Si el índice ``outbox_by_state`` quedó desfasado (dice
# ``pending`` y la tabla dice ``held_invalid``, un daño que SQLite no detecta en una lectura
# normal y que ``integrity_check`` solo ve al abrir), la consulta de pendientes devuelve la
# fila ya retenida. ``hold_corrupted`` no cambia nada y cada llamada vuelve a lanzar
# ``JournalRowsHeld``. El cliente reintenta cada ``base_backoff_s`` o menos para siempre, sin
# contar la falla, y el pánico de detrás nunca sale.
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="V4-0013-02: con el índice outbox_by_state desfasado, outbox_batch lanza "
    "JournalRowsHeld sin retener nada en cada llamada; el cliente reintenta sin backoff y el "
    "pánico de detrás no sale",
)
def test_v4_0013_02_rows_held_without_anything_held_still_backs_off(
    store: SqliteEventStore, tmp_path: Path
) -> None:
    events = [
        make_event(n, event_type="ignition.changed", payload={"ignition_on": True})
        for n in range(2)
    ]
    panic = make_event(2, eid=99, event_type="panic.pressed", payload=PANIC)
    store.receive_many([*events, panic])
    store.process_inbox()
    path = tmp_path / "edge" / "journal.db"
    other = sqlite3.connect(path, isolation_level=None)
    try:
        # Una fila dañada (no pasa su huella).
        other.execute(
            "UPDATE journal SET raw = X'7b7d' WHERE event_id = ?", (str(events[0].event_id),)
        )
        other.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        (root,) = other.execute(
            "SELECT rootpage FROM sqlite_master WHERE name = 'outbox_by_state'"
        ).fetchone()
        (page_size,) = other.execute("PRAGMA page_size").fetchone()
        with path.open("rb") as raw:
            raw.seek((root - 1) * page_size)
            snapshot = raw.read(page_size)
        # La primera llamada la retiene de verdad (V2-0013-01).
        with pytest.raises(JournalRowsHeld):
            store.outbox_batch()
        if store.outbox_state().held_invalid != 1:
            pytest.fail("preparación: la fila dañada no quedó retenida")
        # Un daño de disco deja la página del índice como estaba antes de retenerla.
        other.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with path.open("r+b") as raw:
            raw.seek((root - 1) * page_size)
            raw.write(snapshot)
        # Una escritura confirmada por otra conexión invalida la caché de páginas del store.
        other.execute("CREATE TABLE sim_touch (x INTEGER)")
        (problem,) = other.execute("PRAGMA integrity_check").fetchone()
        if "outbox_by_state" not in str(problem):
            pytest.fail(f"preparación: el índice no quedó desfasado: {problem!r}")
    finally:
        other.close()
    policy = SyncPolicy()
    accepting = _AcceptingCloud()
    client = SyncClient(store, accepting, policy, random.Random(1))  # noqa: S311 - determinista
    now = T0
    waits: list[float] = []
    for _ in range(30):
        result = client.run_once(now)
        waits.append((result.next_attempt_at - now).total_seconds())
        now = max(now + timedelta(milliseconds=1), result.next_attempt_at)
    # PROTOCOLO §3.3: backoff exponencial con jitter. §3.5 y V3-0013-02: solo se exime del
    # backoff la llamada que de verdad retuvo filas; aquí no se retuvo ninguna.
    assert max(waits) > policy.base_backoff_s, (waits, str(panic.event_id) in accepting.sent)
