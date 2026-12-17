"""Tests del verificador 1 del PR #13 (correcciones de ADV-0013).

Cada test intenta romper una corrección con una variante cercana del hallazgo original y
falla contra el código revisado: ``xfail(strict=True)``. La aserción fija lo que exige la
documentación citada; solo ian puede declarar inválido un test (METODOLOGIA §3.3).
Hallazgos V-0013-NN.

Todo es sintético: identificadores ``sim-*``, UUID con ceros y llaves generadas en la corrida.
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from _support import cloud_spec_kit as kit
from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import JournalCorrupted, SqliteEventStore
from guardian_domain.clock import VirtualClock
from guardian_edge.projection import format_utc

T0 = datetime(2026, 1, 1, tzinfo=UTC)
PANIC = {"input_id": "panic-1", "mode": "silent"}


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "edge" / "journal.db", boot_id=BOOT) as s:
        yield s


@pytest.fixture
def clock() -> VirtualClock[Any]:
    return VirtualClock(kit.T0)


@pytest.fixture
def cloud(tmp_path: Path, clock: VirtualClock[Any], monkeypatch: pytest.MonkeyPatch) -> kit.Cloud:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    return kit.Cloud(tmp_path / "cloud", clock)


@pytest.fixture
def fa(cloud: kit.Cloud) -> kit.EventFactory:
    return kit.EventFactory(cloud.creds["a"], base=1)


def _statuses(reply: kit.Reply) -> list[tuple[str, str | None, str | None]]:
    assert reply.status == 200, (reply.status, reply.body)
    return [(a["status"], a.get("code"), a.get("reason")) for a in reply.acks]


# ---------------------------------------------------------------------------
# V-0013-01: con una entrada held_version en el outbox, una fila del journal que no es JSON
# válido bloquea todo el outbox (la consulta de ADV-0013-02 usa json_each sobre cada fila
# pendiente) y la corrección de ADV-0013-03 no llega a retenerla.
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="V-0013-01: con un held_version en el outbox, una fila del journal que no es JSON "
    "hace fallar json_each en _SQL_PENDING: StoreError en cada llamada, la fila no queda "
    "held_invalid y nada más sale (ni el pánico)",
)
@pytest.mark.parametrize("raw", [b'{"truncated', b"\xff\xfe{}"], ids=["json", "utf8"])
def test_v_0013_01_unparseable_row_with_a_held_version_does_not_block_the_outbox(
    store: SqliteEventStore, tmp_path: Path, raw: bytes
) -> None:
    events = [
        make_event(n, event_type="ignition.changed", payload={"ignition_on": True})
        for n in range(3)
    ]
    panic = make_event(3, eid=99, event_type="panic.pressed", payload=PANIC).model_copy(
        update={"occurred_at": format_utc(T0 + timedelta(seconds=10))}
    )
    store.receive_many([*events, panic])
    store.process_inbox()
    # Un evento más nuevo que la nube, retenido por versión (PROTOCOLO §3.5): situación normal.
    store.hold(events[2].event_id, "schema_version", "unsupported_version")
    with sqlite3.connect(tmp_path / "edge" / "journal.db") as con:
        con.execute("UPDATE journal SET raw = ? WHERE event_id = ?", (raw, str(events[0].event_id)))
    # PROTOCOLO §3.5 (ADV-0013-03): la fila dañada queda held_invalid (journal_corrupted) y
    # "el resto sigue en el próximo intento". La primera llamada puede ser JournalCorrupted.
    with contextlib.suppress(JournalCorrupted):
        store.outbox_batch()
    second = store.outbox_batch()
    assert panic.event_id in {item.event_id for item in second}
    assert store.outbox_state().held_invalid == 1


# ---------------------------------------------------------------------------
# V-0013-02: la nube solo comprueba que existan las causas de una escalada a ALERT o
# INCIDENT; un cambio de estado de seguridad hacia otro estado con causas inexistentes o de
# otro vehículo se acepta (INV-03 en la nube; PROTOCOLO §1 "los eventos fuente existen").
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="V-0013-02: security.state_changed a SUSPICIOUS o NORMAL con causas que no "
    "existen o son de otro vehículo queda accepted: la traza se rompe en la nube",
)
@pytest.mark.parametrize(
    ("step", "cause"),
    [
        (("NORMAL", "SUSPICIOUS", "R-003"), "unknown"),
        (("NORMAL", "SUSPICIOUS", "R-003"), "other_vehicle"),
        (("SUSPICIOUS", "NORMAL", "R-006"), "unknown"),
    ],
)
def test_v_0013_02_security_change_with_unresolvable_causes_is_rejected(
    cloud: kit.Cloud, fa: kit.EventFactory, step: tuple[str, str, str], cause: str
) -> None:
    from_state, to_state, rule_id = step
    if cause == "unknown":
        cause_id = kit.synth_uuid(0xDEAD02)
    else:
        f3 = kit.EventFactory(cloud.creds["a3"], base=3)
        door = f3.ev("door.opened")
        assert _statuses(cloud.send([door], cred="a3")) == [("accepted", None, None)]
        cause_id = door["event_id"]
    change = fa.ev(
        "security.state_changed",
        {
            "dimension": "security",
            "from_state": from_state,
            "to_state": to_state,
            "rule_id": rule_id,
            "rule_version": 1,
            "cause_event_ids": [cause_id],
        },
    )
    acks = _statuses(cloud.send([change]))
    assert acks == [("rejected", "invalid", "missing_source")], acks


# ---------------------------------------------------------------------------
# V-0013-03: la corrección de ADV-0013-53 solo mira ``status`` de incident.updated. El
# vehículo sale de INCIDENT (o el incidente pasa a RECOVERY/NORMAL) sin acción del operador
# por otras dos vías que la nube acepta (ADR-0010 regla 5, INV-06).
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="V-0013-03: la nube acepta salir de INCIDENT sin acción del operador por "
    "security.state_changed INCIDENT->RECOVERY (R-007) o por un incident.updated con status "
    "open y security_state RECOVERY/NORMAL",
)
@pytest.mark.parametrize(
    "via", ["state_changed_r007", "updated_open_recovery", "updated_open_normal"]
)
def test_v_0013_03_leaving_incident_without_operator_action_is_rejected(
    cloud: kit.Cloud, fa: kit.EventFactory, via: str
) -> None:
    panic = fa.ev("panic.pressed")
    created = fa.incident([panic])
    if via == "state_changed_r007":
        step = fa.ev(
            "security.state_changed",
            {
                "dimension": "security",
                "from_state": "INCIDENT",
                "to_state": "RECOVERY",
                "rule_id": "R-007",
                "rule_version": 1,
                "cause_event_ids": [panic["event_id"]],
            },
        )
    else:
        state = "RECOVERY" if via == "updated_open_recovery" else "NORMAL"
        step = fa.incident([panic], updated=True, status="open", security_state=state)
        step["payload"]["incident_id"] = created["payload"]["incident_id"]
    acks = _statuses(cloud.send([panic, created, step]))
    assert acks[:2] == [("accepted", None, None)] * 2, acks
    assert acks[2][0] == "rejected", acks
