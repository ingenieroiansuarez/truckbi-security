"""Propiedades de INV-05 e INV-02 en la nube (hypothesis).

Fuente: SPRINT-04-PLAN §4.6 ("Propiedad de INV-05": cualquier secuencia de entregas,
reintentos, duplicados y kills deja en la nube exactamente una copia de cada evento
confirmado del edge; "Propiedad de INV-02 en la nube": ningún incidente aceptado tiene como
fuentes solo conectividad o latidos), §4.3 (reinicio), §4.5 (idempotencia) y METODOLOGIA §9.

Tres propiedades:

1. **INV-05 en la nube, por HTTP:** cualquier orden de lotes con repeticiones guarda cada
   evento una sola vez; la primera vez es `accepted` y las siguientes `duplicate`.
2. **INV-05 de punta a punta:** el outbox del edge, el `SyncClient` y la mock-cloud real
   (por ASGI), con respuestas perdidas, caídas de red, 5xx, caídas del proceso entre el
   envío y `mark_synced` y eventos nuevos en cualquier orden. Al drenar, la nube tiene
   exactamente una copia de cada evento del journal y el outbox queda todo `synced`. El
   transporte de aquí firma con el oráculo de ADR-0018 del kit; no es el doble oficial.
3. **INV-02 en la nube:** con fuentes existentes de tipos al azar, un incidente se acepta si
   y solo si alguna fuente es de la lista cerrada de evidencia de ADR-0010 regla 2
   (METODOLOGIA §9 INV-02: "Solo cuenta como 'otra evidencia' la de la lista cerrada";
   ADR-0016 regla 3: la señal nunca entra a la lista). Si no, `rejected` con `invalid`. En
   particular, nunca se acepta uno cuyas fuentes son solo conectividad o latidos
   (SPRINT-04-PLAN §4.6, PROTOCOLO §1), que es el mínimo de esos documentos.

Los nombres que se esperan son los de los otros specs del PR A (ver sus ambigüedades).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import json
import random
import tempfile
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from _support import cloud_spec_kit as kit
from guardian_domain.clock import VirtualClock

pytestmark = pytest.mark.spec

PROPS = settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
E2E_PROPS = settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)

INPUT_TYPES = ("ignition.changed", "door.opened", "panic.pressed", "motion.changed")


def _new_cloud(directory: Path) -> kit.Cloud:
    return kit.Cloud(directory / "cloud", VirtualClock(kit.T0))


# ---------------------------------------------------------------------------
# 1. INV-05 en la nube por HTTP
# ---------------------------------------------------------------------------


@PROPS
@given(data=st.data())
def test_inv05_any_batch_order_stores_each_event_once(
    data: st.DataObject, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    count = data.draw(st.integers(1, 12), label="events")
    with tempfile.TemporaryDirectory() as tmp:
        cloud = _new_cloud(Path(tmp))
        fa = kit.EventFactory(cloud.creds["a"], base=20)
        events = [fa.ev(data.draw(st.sampled_from(INPUT_TYPES))) for _ in range(count)]
        batches = data.draw(
            st.lists(
                st.lists(st.integers(0, count - 1), min_size=1, max_size=8),
                min_size=1,
                max_size=10,
            ),
            label="batches",
        )
        seen: set[str] = set()
        for batch in batches:
            reply = cloud.send([events[i] for i in batch])
            assert reply.status == 200
            for index, ack in zip(batch, reply.acks, strict=True):
                event_id = events[index]["event_id"]
                assert ack["event_id"] == event_id
                expected = "duplicate" if event_id in seen else "accepted"
                assert ack["status"] == expected
                seen.add(event_id)
            kit.advance(cloud.clock, data.draw(st.integers(0, 400)))
        stored = cloud.stored_ids()
        assert Counter(stored) == Counter(seen)
        assert list(cloud.store.anomalies()) == []


# ---------------------------------------------------------------------------
# 2. INV-05 de punta a punta: edge, outbox, cliente y nube
# ---------------------------------------------------------------------------


class Crash(BaseException):
    """El proceso del edge muere entre el envío y `mark_synced` (no es un `Exception`)."""


class CloudLink:
    """Transporte que firma con el oráculo de ADR-0018 y habla con la mock-cloud por ASGI.
    `mode` decide qué pasa con el próximo envío."""

    def __init__(self, cloud: kit.Cloud) -> None:
        self.cloud = cloud
        self.mode = "ok"
        self.sent = 0

    def send_batch(self, events: Sequence[bytes]) -> Any:
        from guardian_adapters import cloud as adapters

        self.sent += 1
        mode, self.mode = self.mode, "ok"
        if mode == "down":
            raise adapters.TransportError("sin red")
        if mode == "5xx":
            return adapters.BatchResponse(status=503, acks=(), retry_after_s=None)
        reply = self.cloud.send(list(events))
        if mode == "lost":
            raise adapters.TransportError("timeout")
        if mode == "crash":
            raise Crash
        acks: tuple[Any, ...] = ()
        if reply.status == 200:
            acks = tuple(
                adapters.Ack(
                    event_id=UUID(a["event_id"]),
                    status=a["status"],
                    code=a.get("code"),
                    reason=a.get("reason"),
                )
                for a in json.loads(reply.body)["acks"]
            )
        retry = reply.headers.get("retry-after")
        return adapters.BatchResponse(
            status=reply.status, acks=acks, retry_after_s=None if retry is None else float(retry)
        )


ACTIONS = ("deliver", "ok", "lost", "down", "5xx", "crash", "restart")


@E2E_PROPS
@given(data=st.data())
def test_inv05_edge_to_cloud_exactly_one_copy(  # noqa: PLR0915 - una sola propiedad
    data: st.DataObject, monkeypatch: pytest.MonkeyPatch
) -> None:
    from guardian_edge.sync import SyncClient, SyncPolicy

    from guardian_adapters.sqlite_store import SqliteEventStore
    from guardian_contracts import validate_event

    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    batch_limit = data.draw(st.integers(1, 5), label="batch_limit")
    actions = data.draw(st.lists(st.sampled_from(ACTIONS), min_size=1, max_size=25))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cloud = _new_cloud(root)
        link = CloudLink(cloud)
        fa = kit.EventFactory(cloud.creds["a"], base=30)
        db = root / "edge" / "journal.db"
        boots = iter(range(1, 1000))

        def open_store() -> Any:
            return SqliteEventStore.open(db, boot_id=UUID(kit.synth_uuid(0xB500 + next(boots))))

        def new_client(store: Any) -> Any:
            return SyncClient(store, link, SyncPolicy(batch_limit=batch_limit), random.Random(7))  # noqa: S311 - rng determinista

        store = open_store()
        client = new_client(store)
        now = kit.T0

        def step() -> None:
            nonlocal now
            result = client.run_once(now)
            now = max(now, result.next_attempt_at)
            if now > cloud.clock.now():
                cloud.clock.advance_to(now)

        try:
            for action in actions:
                if action == "deliver":
                    events = [validate_event(fa.ev()) for _ in range(data.draw(st.integers(1, 4)))]
                    store.receive_many(events)
                    while store.process_inbox():
                        pass
                elif action == "restart":
                    store.close()
                    store = open_store()
                    client = new_client(store)
                else:
                    link.mode = action
                    try:
                        step()
                    except Crash:
                        store.close()
                        store = open_store()
                        client = new_client(store)
                    finally:
                        # La falla es de esta acción. Si el cliente no envió (outbox vacío o
                        # esperando su backoff), no queda armada para el drenaje.
                        link.mode = "ok"
            # Drenaje con la red sana.
            for _ in range(200):
                if store.outbox_state().pending == 0:
                    break
                step()
            state = store.outbox_state()
            assert state.pending == 0
            assert state.held_invalid == 0
            assert state.held_version == 0
            journal_ids = [str(e.event.event_id) for e in store.journal_since()]
            assert state.synced == len(journal_ids)
        finally:
            store.close()
        stored = cloud.stored_ids()
        assert len(stored) == len(set(stored)), "una copia por evento"
        assert sorted(stored) == sorted(journal_ids)


# ---------------------------------------------------------------------------
# 3. INV-02 en la nube
# ---------------------------------------------------------------------------

SOURCE_TYPES = (
    "connectivity.cellular_lost",
    "connectivity.gnss_lost",
    "connectivity.restored",
    "device.heartbeat",
    "panic.pressed",
    "door.opened",
    "tamper.detected",
    "power.main_lost",
    "ignition.changed",
    "door.closed",
    "motion.changed",
    "power.main_restored",
    "clock.tick",
)


def test_inv02_evidence_list_is_the_closed_list_of_adr_0010() -> None:
    """La lista del dominio es la de ADR-0010 regla 2 (la nube usa esa misma constante)."""
    from guardian_domain.rules import EVIDENCE_TYPES

    assert frozenset(EVIDENCE_TYPES) == kit.EVIDENCE_TYPES


@PROPS
@given(data=st.data())
def test_inv02_no_accepted_incident_rests_only_on_connectivity_or_heartbeats(
    data: st.DataObject, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    with tempfile.TemporaryDirectory() as tmp:
        cloud = _new_cloud(Path(tmp))
        fa = kit.EventFactory(cloud.creds["a"], base=40)
        kinds = data.draw(st.lists(st.sampled_from(SOURCE_TYPES), min_size=1, max_size=10))
        sources = [fa.ev(k) for k in kinds]
        reply = cloud.send(sources)
        assert [a["status"] for a in reply.acks] == ["accepted"] * len(sources)
        picks = data.draw(
            st.lists(
                st.lists(st.integers(0, len(sources) - 1), min_size=1, max_size=5, unique=True),
                min_size=1,
                max_size=6,
            )
        )
        incidents = [
            fa.incident([sources[i] for i in pick], updated=data.draw(st.booleans()))
            for pick in picks
        ]
        reply = cloud.send(incidents)
        assert reply.status == 200
        for pick, incident, ack in zip(picks, incidents, reply.acks, strict=True):
            has_evidence = any(kinds[i] in kit.EVIDENCE_TYPES for i in pick)
            if not has_evidence:
                assert ack["status"] == "rejected", (pick, ack)
                assert ack.get("code") == "invalid"
            else:
                assert ack["status"] == "accepted", (pick, ack)
            assert ack["event_id"] == incident["event_id"]
        by_id = {str(e.event_id): e for e in cloud.store.events()}
        for event in by_id.values():
            if event.event_type.startswith("incident."):
                types = {by_id[str(s)].event_type for s in event.payload["source_event_ids"]}
                assert not types <= kit.CONNECTIVITY_OR_HEARTBEAT
                assert types & kit.EVIDENCE_TYPES
