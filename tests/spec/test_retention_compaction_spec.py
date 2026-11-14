"""Especificación de la compactación de latidos (P2) en el `SqliteEventStore`.

Fuente: SPRINT-02-PLAN §5.4 ("Compactación", "Presupuesto", "Integridad"), §5.2 (la fila
compactada queda como lápida: conserva su huella y su eslabón, sale del replay, la cadena
y la marca de agua no cambian), ADR-0012 (P2 se compacta en un resumen por ventana con
conteo, primer y último latido y estados; la compactación queda registrada), ADR-0014 §5 y
§10 (cadena, secuencia más alta y marca de agua) y METODOLOGIA §9 (INV-02: compactar
latidos nunca produce eventos de seguridad; INV-04: determinismo).

CX-02 (§5.5, revisión externa del PR #5): cada fila nueva de `heartbeat_summaries`,
`journal_gaps`, `compacted_ranges` y `compactions` cuesta `ROW_BYTES` (64 B) en el bucket
`"compaction"` de `budget().by_class`; un rango que se funde devuelve sus 64 B;
`freed_bytes` sigue siendo el JSON canónico de los latidos borrados.

Cubre: qué se compacta (solo `device.heartbeat` del journal), el valor devuelto,
`HeartbeatSummary` campo por campo y su ventana truncada desde la época Unix, el orden de
`heartbeat_summaries()`, `compactions()` y sus bytes liberados, lo que no cambia
(`next_sequence`, replay sin `JournalCorrupted`, sin vuelta atrás al reabrir), la
compactación automática cuando un evento no cabe y la re-entrega de un latido compactado.

Las ambigüedades se marcan con `AMBIGÜEDAD R-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_adapters import sqlite_store
from guardian_contracts import GuardianEvent, serialize_event
from guardian_domain import retention
from guardian_domain.clock import VirtualClock, format_utc

pytestmark = pytest.mark.spec

# Se importa el módulo (no sus nombres) para que el orden de imports no dependa de que exista.
SqliteEventStore = sqlite_store.SqliteEventStore
ReceiptStatus = sqlite_store.ReceiptStatus
RetentionPolicy = retention.RetentionPolicy
RetentionClass = retention.RetentionClass

ACCEPTED = ReceiptStatus.ACCEPTED

T0 = datetime(2026, 1, 1, tzinfo=UTC)
DEVICE = "sim-device-01"
STATE_KEYS = {"security_state", "connectivity_state", "power_state", "health_state"}
ROW_BYTES = 64  # §5.5 CX-02: costo de cada fila nueva que deja la compactación.


def size(event: GuardianEvent) -> int:
    return len(serialize_event(event))


def _as_dt(value: Any) -> datetime:
    """AMBIGÜEDAD R-10: el plan no dice si los instantes del `HeartbeatSummary` son
    `datetime` o texto `utc`; se aceptan los dos y se comparan como instantes."""
    if isinstance(value, datetime):
        assert value.utcoffset() == timedelta(0)
        return value
    assert isinstance(value, str)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def heartbeat_payload(
    security: str = "NORMAL",
    connectivity: str = "ONLINE",
    power: str = "MAIN",
    health: str = "HEALTHY",
) -> dict[str, Any]:
    return {
        "uptime_s": 3600,
        "security_state": security,
        "connectivity_state": connectivity,
        "power_state": power,
        "health_state": health,
        "config_version": 1,
        "outbox_backlog": 0,
    }


class Feed:
    def __init__(self, spec: SimpleNamespace, device_id: str = DEVICE, first_n: int = 0) -> None:
        self.spec = spec
        self.device_id = device_id
        self.n = first_n
        self.seq = 0

    def make(
        self,
        event_type: str = "ignition.changed",
        payload: Mapping[str, Any] | None = None,
        *,
        at: datetime = T0,
    ) -> GuardianEvent:
        event = self.spec.journal_event(
            self.n,
            sequence=self.seq,
            device_id=self.device_id,
            event_type=event_type,
            payload=payload,
            occurred_at=format_utc(at),
        )
        self.n += 1
        self.seq += 1
        return event

    def heartbeat(self, at: datetime, **states: str) -> GuardianEvent:
        return self.make("device.heartbeat", heartbeat_payload(**states), at=at)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


def _open(db: Path, spec: SimpleNamespace, n: int, *, policy: Any = None) -> Any:
    return SqliteEventStore.open(
        db, boot_id=spec.boot_uuid(n), policy=policy, clock=VirtualClock(T0)
    )


def _summary_view(s: Any) -> tuple[Any, ...]:
    return (
        s.device_id,
        _as_dt(s.window_start),
        s.count,
        s.first_sequence,
        s.last_sequence,
        _as_dt(s.first_occurred_at),
        _as_dt(s.last_occurred_at),
        {k: tuple(v) for k, v in s.states.items()},
    )


def _mixed(feed: Feed) -> tuple[list[GuardianEvent], list[GuardianEvent]]:
    """Latidos en dos ventanas de una hora, intercalados con otros eventos."""
    hour = timedelta(hours=1)
    events = [
        feed.heartbeat(T0 + timedelta(minutes=1)),
        feed.make("door.opened", at=T0 + timedelta(minutes=2)),
        feed.heartbeat(T0 + timedelta(minutes=30), connectivity="OFFLINE", power="BACKUP"),
        feed.make("panic.pressed", at=T0 + timedelta(minutes=31)),
        feed.heartbeat(T0 + hour - timedelta(seconds=1), security="ALERT"),
        feed.heartbeat(T0 + hour, health="DEGRADED"),  # ventana siguiente
        feed.make("door.closed", at=T0 + hour + timedelta(minutes=5)),
        feed.heartbeat(T0 + hour + timedelta(minutes=10)),
    ]
    heartbeats = [e for e in events if e.event_type == "device.heartbeat"]
    return events, heartbeats


# ---------------------------------------------------------------------------
# Qué se compacta
# ---------------------------------------------------------------------------


def test_compact_heartbeats_compacts_only_journal_heartbeats(
    db: Path, spec: SimpleNamespace
) -> None:
    feed = Feed(spec)
    events, heartbeats = _mixed(feed)
    pending = feed.heartbeat(T0 + timedelta(hours=3))
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        assert store.process_inbox() == len(events)
        store.receive(pending)  # queda en el inbox: no se compacta
        assert store.compact_heartbeats() == len(heartbeats)
        assert store.inbox_pending() == 1
        others = [e for e in events if e.event_type != "device.heartbeat"]
        assert [serialize_event(e) for e in store.replay()] == [serialize_event(e) for e in others]
        assert store.journal_count() == len(others)
        assert store.next_sequence(DEVICE) == pending.sequence + 1
        assert store.process_inbox() == 1
        assert [e.event_id for e in store.replay()][-1] == pending.event_id


def test_compact_with_nothing_to_compact_returns_zero_and_logs_nothing(
    db: Path, spec: SimpleNamespace
) -> None:
    feed = Feed(spec)
    with _open(db, spec, 1) as store:
        assert store.compact_heartbeats() == 0
        store.receive(feed.make("door.opened"))
        store.process_inbox()
        assert store.compact_heartbeats() == 0
        assert store.compactions() == []
        assert store.heartbeat_summaries() == []


def test_second_compaction_has_nothing_left(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events, heartbeats = _mixed(feed)
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        store.process_inbox()
        assert store.compact_heartbeats() == len(heartbeats)
        assert store.compact_heartbeats() == 0
        assert len(store.compactions()) == 1


# ---------------------------------------------------------------------------
# HeartbeatSummary
# ---------------------------------------------------------------------------


def test_heartbeat_summaries_by_window(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events, hb = _mixed(feed)
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        store.process_inbox()
        store.compact_heartbeats()
        views = [_summary_view(s) for s in store.heartbeat_summaries()]
    assert views == [
        (
            DEVICE,
            T0,
            3,
            hb[0].sequence,
            hb[2].sequence,
            _as_dt(hb[0].occurred_at),
            _as_dt(hb[2].occurred_at),
            {
                "security_state": ("ALERT", "NORMAL"),
                "connectivity_state": ("OFFLINE", "ONLINE"),
                "power_state": ("BACKUP", "MAIN"),
                "health_state": ("HEALTHY",),
            },
        ),
        (
            DEVICE,
            T0 + timedelta(hours=1),
            2,
            hb[3].sequence,
            hb[4].sequence,
            _as_dt(hb[3].occurred_at),
            _as_dt(hb[4].occurred_at),
            {
                "security_state": ("NORMAL",),
                "connectivity_state": ("ONLINE",),
                "power_state": ("MAIN",),
                "health_state": ("DEGRADED", "HEALTHY"),
            },
        ),
    ]


def test_states_are_a_mapping_of_sorted_distinct_tuples(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    beats = [
        feed.heartbeat(T0 + timedelta(minutes=m), connectivity=c)
        for m, c in enumerate(["OFFLINE", "ONLINE", "DEGRADED", "ONLINE", "OFFLINE"])
    ]
    with _open(db, spec, 1) as store:
        store.receive_many(beats)
        store.process_inbox()
        store.compact_heartbeats()
        (summary,) = store.heartbeat_summaries()
    assert isinstance(summary.states, Mapping)
    assert set(summary.states) == STATE_KEYS
    for value in summary.states.values():
        assert isinstance(value, tuple)
        assert list(value) == sorted(set(value))
    assert summary.states["connectivity_state"] == ("DEGRADED", "OFFLINE", "ONLINE")


@pytest.mark.parametrize("window_s", [60, 7200, 86_400])
def test_window_start_is_truncated_from_the_unix_epoch(
    db: Path, spec: SimpleNamespace, window_s: int
) -> None:
    feed = Feed(spec)
    at = datetime(2026, 3, 7, 13, 47, 29, 123_000, tzinfo=UTC)
    beat = feed.heartbeat(at)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    expected = epoch + timedelta(seconds=(int((at - epoch).total_seconds()) // window_s) * window_s)
    with _open(db, spec, 1, policy=RetentionPolicy(heartbeat_window_s=window_s)) as store:
        store.receive(beat)
        store.process_inbox()
        store.compact_heartbeats()
        (summary,) = store.heartbeat_summaries()
    assert _as_dt(summary.window_start) == expected


def test_summaries_are_ordered_by_device_then_window(db: Path, spec: SimpleNamespace) -> None:
    b = Feed(spec, "sim-device-02", first_n=1000)
    a = Feed(spec, "sim-device-01", first_n=2000)
    hour = timedelta(hours=1)
    events = [
        b.heartbeat(T0 + 2 * hour),
        a.heartbeat(T0 + 3 * hour),
        b.heartbeat(T0),
        a.heartbeat(T0 + hour),
    ]
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        store.process_inbox()
        assert store.compact_heartbeats() == 4
        keys = [(s.device_id, _as_dt(s.window_start)) for s in store.heartbeat_summaries()]
    assert keys == [
        ("sim-device-01", T0 + hour),
        ("sim-device-01", T0 + 3 * hour),
        ("sim-device-02", T0),
        ("sim-device-02", T0 + 2 * hour),
    ]


def test_two_compactions_of_the_same_window_keep_every_count(
    db: Path, spec: SimpleNamespace
) -> None:
    """AMBIGÜEDAD R-11: si una ventana ya compactada recibe más latidos y se compacta otra
    vez, el plan no dice si se fusiona en un solo `HeartbeatSummary` o queda en dos. Se
    exige lo que no depende de esa elección: la suma de conteos y los extremos."""
    feed = Feed(spec)
    first = [feed.heartbeat(T0 + timedelta(minutes=m)) for m in (1, 2)]
    later = [feed.heartbeat(T0 + timedelta(minutes=m)) for m in (3, 4, 5)]
    with _open(db, spec, 1) as store:
        store.receive_many(first)
        store.process_inbox()
        assert store.compact_heartbeats() == 2
        store.receive_many(later)
        store.process_inbox()
        assert store.compact_heartbeats() == 3
        summaries = [s for s in store.heartbeat_summaries() if _as_dt(s.window_start) == T0]
        assert len(store.compactions()) == 2
    assert sum(s.count for s in summaries) == 5
    assert min(s.first_sequence for s in summaries) == first[0].sequence
    assert max(s.last_sequence for s in summaries) == later[-1].sequence


# ---------------------------------------------------------------------------
# Registro y bytes liberados
# ---------------------------------------------------------------------------


def test_compaction_is_logged_with_freed_bytes(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events, heartbeats = _mixed(feed)
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        store.process_inbox()
        before = store.budget()
        assert before.by_class["telemetry"] == sum(size(e) for e in heartbeats)
        assert before.by_class["compaction"] == 0
        store.compact_heartbeats()
        (record,) = store.compactions()
        assert record.boot_id == spec.boot_uuid(1)
        assert record.heartbeats == len(heartbeats)
        assert record.freed_bytes == sum(size(e) for e in heartbeats)
        after = store.budget()
        # §5.5 CX-02. Journal: hb, door, hb, panic, hb, hb, door, hb. Filas nuevas:
        # 2 resúmenes (dos ventanas de una hora), 4 tramos de posiciones borradas
        # ({0}, {2}, {4, 5}, {7}), 4 rangos de secuencias del dispositivo (los mismos,
        # porque las secuencias 1, 3 y 6 siguen vivas) y 1 registro de compactación.
        rows = 2 + 4 + 4 + 1
        assert after.by_class["compaction"] == rows * ROW_BYTES
        assert after.used_bytes == before.used_bytes - record.freed_bytes + rows * ROW_BYTES
        assert after.by_class["telemetry"] == 0
        assert sum(after.by_class.values()) == after.used_bytes


def test_compactions_record_the_boot_of_each_call(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    with _open(db, spec, 1) as store:
        store.receive(feed.heartbeat(T0))
        store.process_inbox()
        store.compact_heartbeats()
    with _open(db, spec, 2) as store:
        store.receive(feed.heartbeat(T0 + timedelta(minutes=1)))
        store.process_inbox()
        store.compact_heartbeats()
        records = store.compactions()
        assert [(r.boot_id, r.heartbeats) for r in records] == [
            (spec.boot_uuid(1), 1),
            (spec.boot_uuid(2), 1),
        ]


# ---------------------------------------------------------------------------
# Lo que no cambia: secuencia, cadena, marca de agua
# ---------------------------------------------------------------------------


def test_compaction_survives_reopen_without_rollback(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events, _ = _mixed(feed)
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        store.process_inbox()
        store.compact_heartbeats()
        expected = [serialize_event(e) for e in store.replay()]
        summaries = [_summary_view(s) for s in store.heartbeat_summaries()]
    with _open(db, spec, 2) as store:
        assert [serialize_event(e) for e in store.replay()] == expected
        assert store.p0_conflicts().rolled_back is False
        assert store.next_sequence(DEVICE) == events[-1].sequence + 1
        assert [_summary_view(s) for s in store.heartbeat_summaries()] == summaries
        assert len(store.compactions()) == 1


def test_last_event_compacted_keeps_the_sequence_check(db: Path, spec: SimpleNamespace) -> None:
    """El último evento recibido es un latido: su lápida sigue contando como la secuencia
    más alta guardada (ADR-0014 §5), así que el replay no da `JournalCorrupted`."""
    feed = Feed(spec)
    events = [feed.make("door.opened"), feed.heartbeat(T0 + timedelta(minutes=1))]
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        store.process_inbox()
        store.compact_heartbeats()
    with _open(db, spec, 2) as store:
        assert [e.event_id for e in store.replay()] == [events[0].event_id]
        assert store.next_sequence(DEVICE) == 2


def test_redelivered_compacted_heartbeat_does_not_come_back(
    db: Path, spec: SimpleNamespace
) -> None:
    """AMBIGÜEDAD R-12: la lápida conserva la huella, así que una re-entrega del mismo latido
    se lee como `DUPLICATE`; el plan no lo dice. Se exige al menos que no vuelva a entrar."""
    feed = Feed(spec)
    beat = feed.heartbeat(T0)
    with _open(db, spec, 1) as store:
        store.receive(beat)
        store.process_inbox()
        store.compact_heartbeats()
        status = store.receive(beat).status
        assert status == ReceiptStatus.DUPLICATE
        assert store.inbox_pending() == 0
        store.process_inbox()
        assert list(store.replay()) == []


def test_compaction_creates_no_security_events(db: Path, spec: SimpleNamespace) -> None:
    """INV-02: compactar (o perder) latidos no produce `security.state_changed` ni incidentes."""
    feed = Feed(spec)
    beats = [feed.heartbeat(T0 + timedelta(minutes=m), connectivity="OFFLINE") for m in range(30)]
    with _open(db, spec, 1) as store:
        store.receive_many(beats)
        store.process_inbox()
        store.compact_heartbeats()
        _ = store.process_inbox()
        types = {e.event_type for e in store.replay()}
        assert store.inbox_pending() == 0
    assert types == set()


def test_compaction_is_deterministic(tmp_path: Path, spec: SimpleNamespace) -> None:
    """INV-04: la misma entrada da los mismos resúmenes."""
    outputs = []
    for run in (1, 2):
        feed = Feed(spec)
        events, _ = _mixed(feed)
        with _open(tmp_path / f"r{run}" / "journal.db", spec, 1) as store:
            store.receive_many(events)
            store.process_inbox()
            store.compact_heartbeats()
            outputs.append(
                (
                    [_summary_view(s) for s in store.heartbeat_summaries()],
                    [(r.heartbeats, r.freed_bytes) for r in store.compactions()],
                    [serialize_event(e) for e in store.replay()],
                )
            )
    assert outputs[0] == outputs[1]


# ---------------------------------------------------------------------------
# Compactación automática al llegar al presupuesto
# ---------------------------------------------------------------------------


def _policy_for(general: int) -> Any:
    return RetentionPolicy(
        total_bytes=general + 20_000, p0_reserve_bytes=20_000, critical_reserve_bytes=5_000
    )


def test_event_that_does_not_fit_triggers_compaction_first(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    beats = [feed.heartbeat(T0 + timedelta(minutes=m)) for m in range(5)]
    door = feed.make("door.opened", at=T0 + timedelta(minutes=10))
    policy = _policy_for(sum(size(e) for e in beats))
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(beats)
        store.process_inbox()
        assert store.budget().used_bytes == policy.limit(RetentionClass.CONTEXT)
        assert store.receive(door).status == ACCEPTED
        (record,) = store.compactions()
        assert record.heartbeats == 5
        assert record.freed_bytes == sum(size(e) for e in beats)
        # §5.5 CX-02: 5 latidos seguidos de una ventana dejan 1 resumen, 1 tramo, 1 rango
        # y 1 registro de compactación.
        assert store.budget().by_class["compaction"] == 4 * ROW_BYTES
        assert store.budget().used_bytes == size(door) + 4 * ROW_BYTES
        assert store.budget().refused == 0
        (summary,) = store.heartbeat_summaries()
        assert summary.count == 5


def test_refused_when_compaction_is_not_enough(db: Path, spec: SimpleNamespace) -> None:
    """Se compacta primero y se vuelve a comprobar; si sigue sin caber, `REFUSED`.

    AMBIGÜEDAD R-13: se lee que la compactación ya hecha queda (y se registra) aunque el
    evento termine `REFUSED`; el plan no dice si se deshace."""
    feed = Feed(spec)
    beat = feed.heartbeat(T0)
    panics = [feed.make("panic.pressed") for _ in range(2)]  # P0 por encima del general
    late = feed.make("door.closed")
    policy = _policy_for(size(beat) + 100)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many([beat, *panics])
        store.process_inbox()
        used = store.budget().used_bytes
        assert used == size(beat) + sum(size(e) for e in panics)
        assert used - size(beat) + size(late) > policy.limit(RetentionClass.CONTEXT)
        assert store.receive(late).status == ReceiptStatus.REFUSED
        assert store.budget().refused == 1
        assert [r.heartbeats for r in store.compactions()] == [1]
        # §5.5 CX-02: el latido suelto deja 1 resumen, 1 tramo, 1 rango y 1 registro.
        assert store.budget().by_class["compaction"] == 4 * ROW_BYTES
        assert store.budget().used_bytes == used - size(beat) + 4 * ROW_BYTES


def test_inbox_heartbeats_are_not_compacted_to_make_room(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    beats = [feed.heartbeat(T0 + timedelta(minutes=m)) for m in range(3)]
    door = feed.make("door.opened")
    policy = _policy_for(sum(size(e) for e in beats))
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(beats)  # siguen en el inbox
        assert store.receive(door).status == ReceiptStatus.REFUSED
        assert store.compactions() == []
        assert store.inbox_pending() == 3


# ---------------------------------------------------------------------------
# §5.5: re-entregas contra secuencias compactadas
# ---------------------------------------------------------------------------


def test_heartbeat_with_a_compacted_sequence_and_other_content_is_duplicate(
    db: Path, spec: SimpleNamespace
) -> None:
    """§5.5: otra entrega de un latido con una secuencia compactada es `DUPLICATE`, aunque
    el contenido cambie."""
    feed = Feed(spec)
    beat = feed.heartbeat(T0)
    changed = spec.journal_event(
        40_000,
        sequence=beat.sequence,
        event_type="device.heartbeat",
        payload=heartbeat_payload(connectivity="OFFLINE"),
        occurred_at=format_utc(T0 + timedelta(seconds=5)),
    )
    with _open(db, spec, 1) as store:
        store.receive(beat)
        store.process_inbox()
        assert store.compact_heartbeats() == 1
        assert store.receive(changed).status == ReceiptStatus.DUPLICATE
        assert store.anomalies() == []
        assert store.inbox_pending() == 0


def test_other_type_with_a_compacted_sequence_is_sequence_reused(
    db: Path, spec: SimpleNamespace
) -> None:
    feed = Feed(spec)
    beat = feed.heartbeat(T0)
    door = spec.journal_event(40_001, sequence=beat.sequence, event_type="door.opened")
    with _open(db, spec, 1) as store:
        store.receive(beat)
        store.process_inbox()
        store.compact_heartbeats()
        assert store.receive(door).status == ReceiptStatus.CONFLICT
        assert [a.kind for a in store.anomalies()] == ["sequence_reused"]
        assert list(store.replay()) == []


# ---------------------------------------------------------------------------
# §5.5 CX-02: las filas de la compactación cuentan en el presupuesto
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("merges", [True, False], ids=["range_merges", "range_apart"])
def test_compaction_rows_cost_64_bytes_and_a_merged_range_gives_them_back(
    db: Path, spec: SimpleNamespace, merges: bool
) -> None:
    """Segunda compactación en otra ventana y con un tramo de posiciones aparte (lo separa
    un evento vivo). Si el separador es de otro dispositivo, las secuencias del rango nuevo
    siguen a las del rango viejo y se funden: el rango no cuesta nada neto. Si el separador
    es del mismo dispositivo, la secuencia viva entre los dos rangos impide fundirlos."""
    a = Feed(spec)
    b = Feed(spec, "sim-device-02", first_n=5000)
    first = [a.heartbeat(T0), a.heartbeat(T0 + timedelta(minutes=1))]
    separator = (b if merges else a).make("door.opened", at=T0 + timedelta(minutes=2))
    later = [a.heartbeat(T0 + timedelta(hours=2, minutes=m)) for m in (0, 1)]
    with _open(db, spec, 1) as store:
        store.receive_many(first)
        store.process_inbox()
        assert store.compact_heartbeats() == 2
        # 1 resumen, 1 tramo, 1 rango, 1 registro.
        assert store.budget().by_class["compaction"] == 4 * ROW_BYTES
        store.receive_many([separator, *later])
        store.process_inbox()
        before = store.budget()
        assert store.compact_heartbeats() == 2
        after = store.budget()
        record = store.compactions()[-1]
        assert record.freed_bytes == sum(size(e) for e in later)
        # 1 resumen (ventana nueva), 1 tramo (aparte) y 1 registro; el rango nuevo cuesta
        # 64 B salvo que se funda con el viejo, que entonces devuelve sus 64 B.
        added = 3 + (0 if merges else 1)
        assert after.by_class["compaction"] == before.by_class["compaction"] + added * ROW_BYTES
        assert after.used_bytes == before.used_bytes - record.freed_bytes + added * ROW_BYTES
        assert sum(after.by_class.values()) == after.used_bytes


def test_endless_heartbeats_with_a_small_budget_stay_within_the_budget(
    db: Path, spec: SimpleNamespace
) -> None:
    """§5.5 CX-02: sin cobrar las filas, un flujo de latidos sin fin con un presupuesto
    chico hacía crecer la base sin límite mientras `used_bytes` volvía a cero. Con el cobro,
    lo usado nunca pasa el espacio general y, como cada compactación deja al menos su
    registro (que nunca se devuelve), el flujo termina en `REFUSED` en lugar de crecer."""
    feed = Feed(spec)
    beat_size = size(feed.heartbeat(T0))
    feed = Feed(spec)
    policy = _policy_for(3 * beat_size)
    general = policy.limit(RetentionClass.CONTEXT)
    accepted = 0
    status = ACCEPTED
    with _open(db, spec, 1, policy=policy) as store:
        for hour in range(2000):
            status = store.receive(feed.heartbeat(T0 + timedelta(hours=hour))).status
            if status == ReceiptStatus.REFUSED:
                break
            assert status == ACCEPTED
            accepted += 1
            store.process_inbox()
            state = store.budget()
            assert state.used_bytes <= general
            assert sum(state.by_class.values()) == state.used_bytes
            assert state.by_class["compaction"] % ROW_BYTES == 0
            # Cada registro y cada resumen es una fila que cuesta 64 B (más tramos y rangos).
            assert state.by_class["compaction"] >= ROW_BYTES * (
                len(store.compactions()) + len(store.heartbeat_summaries())
            )
        assert status == ReceiptStatus.REFUSED
        state = store.budget()
        assert state.refused == 1
        assert state.used_bytes <= general
        # Nada se pierde en silencio: cada latido aceptado está en un resumen o en el journal.
        live = sum(1 for e in store.replay() if e.event_type == "device.heartbeat")
        assert sum(s.count for s in store.heartbeat_summaries()) + live == accepted
        assert sum(r.heartbeats for r in store.compactions()) == accepted - live
        used = state.used_bytes
    with _open(db, spec, 2, policy=policy) as store:
        assert store.budget().used_bytes == used
