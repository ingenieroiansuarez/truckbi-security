"""Especificación del presupuesto de disco y las sub-reservas P0 en el `SqliteEventStore`.

Fuente: SPRINT-02-PLAN §5.4 (`open(..., policy, clock)`, `ReceiptStatus.AGGREGATED` y
`REFUSED`, "Presupuesto", `budget()`), §5.2 (el presupuesto es lógico: bytes de JSON
canónico), ADR-0012 (dos sub-reservas anidadas; `identity.failed` y `tamper.detected` no
usan ninguna; nada de lo escrito se borra; nunca se descarta P0 en silencio), T25, T31 y
ADR-0014 §4 (tope de anomalías y `anomaly_overflow`).

Cubre: los dos estados nuevos; `policy=None` equivale a `RetentionPolicy()`; la cuenta de
bytes (inbox, journal, anomalías) y `by_class`; el borde exacto `usado + s ≤ límite`; que
cada clase usa solo su límite (general, protegida, crítica); `REFUSED` no cambia nada y se
puede reintentar; `DUPLICATE` gana a `REFUSED`; la inundación nunca entra a las reservas;
las anomalías con el espacio general agotado se cuentan en `anomaly_overflow()`; `degraded`;
reabrir con un presupuesto menor no borra nada.

La agregación, las ventanas y las inundaciones por motivo están en
`test_retention_flood_spec.py`; la compactación de latidos, en
`test_retention_compaction_spec.py`.

Las ambigüedades se marcan con `AMBIGÜEDAD R-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_adapters import sqlite_store
from guardian_contracts import GuardianEvent, serialize_event
from guardian_domain import retention
from guardian_domain.clock import VirtualClock
from guardian_edge import ingest

pytestmark = pytest.mark.spec

# Se importa el módulo (no sus nombres) para que el orden de imports no dependa de que exista.
SqliteEventStore = sqlite_store.SqliteEventStore
ReceiptStatus = sqlite_store.ReceiptStatus
RetentionPolicy = retention.RetentionPolicy
RetentionClass = retention.RetentionClass

ACCEPTED = ReceiptStatus.ACCEPTED
DUPLICATE = ReceiptStatus.DUPLICATE
CONFLICT = ReceiptStatus.CONFLICT

T0 = datetime(2026, 1, 1, tzinfo=UTC)
DEVICE = "sim-device-01"
# §5.4 y §5.5 (CX-02): los valores de `RetentionClass`, `"anomalies"` y `"compaction"`.
BY_CLASS_KEYS = {
    "critical",
    "protected",
    "flood",
    "context",
    "telemetry",
    "anomalies",
    "compaction",
}


def _aggregated() -> Any:
    return ReceiptStatus.AGGREGATED


def _refused() -> Any:
    return ReceiptStatus.REFUSED


def size(event: GuardianEvent) -> int:
    """§5.2: el presupuesto cuenta bytes de JSON canónico (`serialize_event`)."""
    return len(serialize_event(event))


class Feed:
    """Eventos sintéticos de un dispositivo con `event_id` y secuencia nuevos cada vez."""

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
        occurred_at: str = "2026-01-01T00:00:00Z",
    ) -> GuardianEvent:
        event = self.spec.journal_event(
            self.n,
            sequence=self.seq,
            device_id=self.device_id,
            event_type=event_type,
            payload=payload,
            occurred_at=occurred_at,
        )
        self.n += 1
        self.seq += 1
        return event

    def many(self, count: int, event_type: str = "ignition.changed") -> list[GuardianEvent]:
        return [self.make(event_type) for _ in range(count)]


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


def _open(
    db: Path,
    spec: SimpleNamespace,
    n: int,
    *,
    policy: Any = None,
    clock: Any = None,
    fault_hook: Any = None,
) -> Any:
    return SqliteEventStore.open(
        db,
        boot_id=spec.boot_uuid(n),
        fault_hook=fault_hook,
        policy=policy,
        clock=clock if clock is not None else VirtualClock(T0),
    )


def _statuses(receipts: Any) -> list[Any]:
    return [r.status for r in receipts]


# ---------------------------------------------------------------------------
# Tipos y valores por defecto
# ---------------------------------------------------------------------------


def test_receipt_status_has_aggregated_and_refused() -> None:
    assert ReceiptStatus.AGGREGATED == "aggregated"
    assert ReceiptStatus.REFUSED == "refused"
    assert {s.value for s in ReceiptStatus} == {
        "accepted",
        "duplicate",
        "conflict",
        "aggregated",
        "refused",
    }


def test_policy_none_is_the_default_policy(db: Path, spec: SimpleNamespace) -> None:
    with _open(db, spec, 1) as store:
        state = store.budget()
        assert state.policy == RetentionPolicy()
        assert state.used_bytes == 0
        assert state.refused == 0
        assert state.aggregated == 0
        assert state.degraded is False
        assert set(state.by_class) == BY_CLASS_KEYS
        assert all(v == 0 for v in state.by_class.values())


def test_open_without_clock_uses_system_time(db: Path, spec: SimpleNamespace) -> None:
    """`clock=None` usa la hora UTC del sistema: abrir y recibir funciona."""
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as store:
        assert store.receive(Feed(spec).make()).status == ACCEPTED
        assert store.budget().policy == RetentionPolicy()


def test_budget_reports_the_policy_given(db: Path, spec: SimpleNamespace) -> None:
    policy = RetentionPolicy(total_bytes=100_000, p0_reserve_bytes=10_000, critical_reserve_bytes=1)
    with _open(db, spec, 1, policy=policy) as store:
        assert store.budget().policy == policy


def test_no_budget_never_refuses(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    with _open(db, spec, 1) as store:
        receipts = store.receive_many(feed.many(200))
        assert set(_statuses(receipts)) == {ACCEPTED}
        state = store.budget()
        assert state.refused == 0
        assert state.degraded is False


# ---------------------------------------------------------------------------
# Cuenta de bytes
# ---------------------------------------------------------------------------


def test_used_bytes_are_canonical_json_bytes_by_class(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events = {
        "critical": feed.make("panic.pressed"),
        "protected": feed.make("config.applied"),
        "flood": feed.make("identity.failed"),
        "context": feed.make("door.opened"),
        "telemetry": feed.make("device.heartbeat"),
    }
    with _open(db, spec, 1) as store:
        for event in events.values():
            assert store.receive(event).status == ACCEPTED
        state = store.budget()
        # §5.5 CX-02: el bucket `compaction` existe y vale 0 mientras no se compacte nada.
        expected = {cls: size(e) for cls, e in events.items()} | {"anomalies": 0, "compaction": 0}
        assert dict(state.by_class) == expected
        assert state.used_bytes == sum(expected.values())
        # Pasar del inbox al journal no cambia lo usado.
        assert store.process_inbox() == len(events)
        assert store.budget().used_bytes == sum(expected.values())
        assert dict(store.budget().by_class) == expected


def test_anomalies_count_in_used_bytes(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    first = feed.make()
    clash = spec.journal_event(9_000, sequence=first.sequence)  # otra `event_id`, misma secuencia
    with _open(db, spec, 1) as store:
        store.receive(first)
        assert store.receive(clash).status == CONFLICT
        state = store.budget()
        assert state.by_class["anomalies"] == size(clash)
        assert state.used_bytes == size(first) + size(clash)
        assert sum(state.by_class.values()) == state.used_bytes


def test_used_bytes_survive_reopen(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events = feed.many(5)
    policy = RetentionPolicy(total_bytes=10**6)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(events)
        store.process_inbox(limit=2)
    with _open(db, spec, 2, policy=policy) as store:
        assert store.budget().used_bytes == sum(size(e) for e in events)


# ---------------------------------------------------------------------------
# Espacio general: borde exacto y REFUSED
# ---------------------------------------------------------------------------


def _general_policy(general: int, reserve: int = 50_000, critical: int = 20_000) -> Any:
    return RetentionPolicy(
        total_bytes=general + reserve,
        p0_reserve_bytes=reserve,
        critical_reserve_bytes=critical,
    )


def test_exact_fit_is_accepted_and_one_more_is_refused(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.many(4, "door.opened")
    extra = feed.make("door.opened")
    policy = _general_policy(sum(size(e) for e in fill))
    with _open(db, spec, 1, policy=policy) as store:
        assert _statuses(store.receive(e) for e in fill) == [ACCEPTED] * 4
        assert store.budget().used_bytes == policy.limit(RetentionClass.CONTEXT)
        assert store.receive(extra).status == _refused()
        assert store.budget().refused == 1


def test_one_byte_short_is_refused(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.many(3, "door.opened")
    policy = _general_policy(sum(size(e) for e in fill) - 1)
    with _open(db, spec, 1, policy=policy) as store:
        assert _statuses(store.receive(e) for e in fill) == [ACCEPTED, ACCEPTED, _refused()]


def test_refused_changes_nothing_but_the_counter(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.many(2)
    late = feed.make()
    policy = _general_policy(sum(size(e) for e in fill))
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        before = store.budget()
        receipt = store.receive(late)
        assert receipt.status == _refused()
        assert receipt.event_id == late.event_id
        after = store.budget()
        assert after.used_bytes == before.used_bytes
        assert dict(after.by_class) == dict(before.by_class)
        assert after.refused == before.refused + 1
        assert after.aggregated == before.aggregated
        assert store.inbox_pending() == 2
        assert store.next_sequence(DEVICE) == late.sequence  # no avanzó
        assert store.anomalies() == []
        # Sigue sin entrar: no es DUPLICATE, vuelve a ser REFUSED.
        assert store.receive(late).status == _refused()
        assert store.budget().refused == before.refused + 2


def test_refused_event_is_accepted_when_retried_with_room(db: Path, spec: SimpleNamespace) -> None:
    """La fuente conserva el evento y lo reintenta: no quedó como visto."""
    feed = Feed(spec)
    fill = feed.many(2)
    late = feed.make()
    small = _general_policy(sum(size(e) for e in fill))
    with _open(db, spec, 1, policy=small) as store:
        store.receive_many(fill)
        assert store.receive(late).status == _refused()
    bigger = _general_policy(10**6)
    with _open(db, spec, 2, policy=bigger) as store:
        assert store.receive(late).status == ACCEPTED
        assert store.next_sequence(DEVICE) == late.sequence + 1
        store.process_inbox()
        assert [e.event_id for e in store.replay()] == [e.event_id for e in [*fill, late]]


def test_duplicate_wins_over_refused(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.many(2)
    policy = _general_policy(sum(size(e) for e in fill))
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        assert store.receive(fill[0]).status == DUPLICATE
        store.process_inbox()
        assert store.receive(fill[1]).status == DUPLICATE
        assert store.budget().refused == 0


def test_telemetry_in_the_inbox_is_refused_when_full(db: Path, spec: SimpleNamespace) -> None:
    """Los latidos del inbox no se compactan: no hay de dónde liberar espacio."""
    feed = Feed(spec)
    fill = feed.many(3, "device.heartbeat")
    late = feed.make("device.heartbeat")
    policy = _general_policy(sum(size(e) for e in fill))
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        assert store.receive(late).status == _refused()
        assert store.inbox_pending() == 3


def test_receive_many_decides_each_event(db: Path, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD R-03: en un lote, `REFUSED` es un estado por evento, no una falla del lote:
    los que caben se confirman en la misma transacción y los que no, quedan `REFUSED`."""
    feed = Feed(spec)
    fits = feed.make("door.opened")
    too_much = feed.make("door.opened")
    panic = feed.make("panic.pressed")
    policy = _general_policy(size(fits))
    with _open(db, spec, 1, policy=policy) as store:
        receipts = store.receive_many([fits, too_much, panic])
        assert _statuses(receipts) == [ACCEPTED, _refused(), ACCEPTED]
        assert [r.event_id for r in receipts] == [fits.event_id, too_much.event_id, panic.event_id]
        assert store.inbox_pending() == 2
        assert store.budget().refused == 1


# ---------------------------------------------------------------------------
# Sub-reservas anidadas
# ---------------------------------------------------------------------------


def _layered(spec: SimpleNamespace) -> tuple[Any, dict[str, list[GuardianEvent]]]:
    """General = 3 `door.opened`; protegida = 2 `config.applied`; crítica = 2 pánicos."""
    feed = Feed(spec)
    groups = {
        "general": feed.many(3, "door.opened"),
        "protected": feed.many(2, "config.applied"),
        "critical": feed.many(2, "panic.pressed"),
        "extra_context": [feed.make("door.closed")],
        "extra_protected": [feed.make("maintenance.window_opened")],
        "extra_critical": [feed.make("incident.created")],
    }
    general = sum(size(e) for e in groups["general"])
    protected = sum(size(e) for e in groups["protected"])
    critical = sum(size(e) for e in groups["critical"])
    policy = RetentionPolicy(
        total_bytes=general + protected + critical,
        p0_reserve_bytes=protected + critical,
        critical_reserve_bytes=critical,
    )
    return policy, groups


def test_each_class_stops_at_its_own_limit(db: Path, spec: SimpleNamespace) -> None:
    policy, g = _layered(spec)
    with _open(db, spec, 1, policy=policy) as store:
        assert set(_statuses(store.receive(e) for e in g["general"])) == {ACCEPTED}
        # Espacio general agotado: P1 no entra, P0 protegido sí.
        assert store.receive(g["extra_context"][0]).status == _refused()
        assert set(_statuses(store.receive(e) for e in g["protected"])) == {ACCEPTED}
        assert store.budget().used_bytes == policy.limit(RetentionClass.PROTECTED)
        # Protegida agotada: `maintenance.*` ya no entra, pánico sí.
        assert store.receive(g["extra_protected"][0]).status == _refused()
        assert set(_statuses(store.receive(e) for e in g["critical"])) == {ACCEPTED}
        assert store.budget().used_bytes == policy.limit(RetentionClass.CRITICAL)
        # Todo agotado: ni un `incident.*` entra (nunca en silencio: REFUSED y contado).
        assert store.receive(g["extra_critical"][0]).status == _refused()
        assert store.budget().refused == 3


def test_critical_reserve_is_exclusive(db: Path, spec: SimpleNamespace) -> None:
    """Con la protegida llena, ningún P0 que no sea pánico o incidente entra en la crítica."""
    policy, g = _layered(spec)
    feed = Feed(spec, first_n=500)
    feed.seq = 500
    others = [
        feed.make("config.applied"),
        feed.make("maintenance.window_opened"),
        feed.make("maintenance.window_closed"),
        feed.make("identity.authenticated"),
        feed.make("security.state_changed"),
        feed.make("evidence.ready"),
    ]
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(g["general"] + g["protected"])
        for event in others:
            assert store.receive(event).status == _refused(), event.event_type
        # La crítica sigue entera para el pánico.
        assert store.receive(g["critical"][0]).status == ACCEPTED
        assert store.receive(g["critical"][1]).status == ACCEPTED


@pytest.mark.parametrize(
    "event_type",
    ["panic.pressed", "incident.created", "incident.updated", "incident.action"],
)
def test_every_critical_type_uses_the_critical_reserve(
    db: Path, spec: SimpleNamespace, event_type: str
) -> None:
    feed = Feed(spec)
    general = feed.many(2, "door.opened")
    protected = feed.many(2, "config.applied")
    event = feed.make(event_type)
    second = feed.make(event_type)
    g = sum(size(e) for e in general)
    p = sum(size(e) for e in protected)
    policy = RetentionPolicy(
        total_bytes=g + p + size(event),
        p0_reserve_bytes=p + size(event),
        critical_reserve_bytes=size(event),
    )
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(general + protected)
        assert store.budget().used_bytes == policy.limit(RetentionClass.PROTECTED)
        assert store.receive(feed.make("config.applied")).status == _refused()
        assert store.receive(event).status == ACCEPTED
        assert store.budget().used_bytes == policy.limit(RetentionClass.CRITICAL)
        assert store.receive(second).status == _refused()


@pytest.mark.parametrize(
    "event_type",
    [
        "config.applied",
        "maintenance.window_opened",
        "maintenance.window_closed",
        "identity.authenticated",
        "security.state_changed",
        "evidence.ready",
    ],
)
def test_every_protected_type_uses_the_p0_reserve(
    db: Path, spec: SimpleNamespace, event_type: str
) -> None:
    feed = Feed(spec)
    fill = feed.many(3, "door.opened")
    event = feed.make(event_type)
    general = sum(size(e) for e in fill)
    policy = RetentionPolicy(
        total_bytes=general + size(event) + 10,
        p0_reserve_bytes=size(event) + 10,
        critical_reserve_bytes=10,
    )
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        assert store.receive(feed.make("door.opened")).status == _refused()
        assert store.receive(event).status == ACCEPTED


@pytest.mark.parametrize("event_type", ["identity.failed", "tamper.detected"])
def test_flood_types_never_enter_the_reserves(
    db: Path, spec: SimpleNamespace, event_type: str
) -> None:
    """Con el espacio general agotado, un tipo de inundación va `AGGREGATED` aunque su
    ventana no tenga N guardados: ni lo guarda en la reserva ni lo rechaza."""
    feed = Feed(spec)
    fill = feed.many(2, "door.opened")
    policy = _general_policy(sum(size(e) for e in fill))
    flood = [feed.make(event_type) for _ in range(5)]
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        before = store.budget()
        assert _statuses(store.receive(e) for e in flood) == [_aggregated()] * 5
        after = store.budget()
        assert after.used_bytes == before.used_bytes
        assert after.by_class["flood"] == 0
        assert after.refused == 0
        assert after.aggregated == 5
        assert store.next_sequence(DEVICE) == flood[-1].sequence + 1


# ---------------------------------------------------------------------------
# Anomalías con el espacio general agotado
# ---------------------------------------------------------------------------


def test_anomaly_without_general_space_goes_to_overflow(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.many(2, "door.opened")
    policy = _general_policy(sum(size(e) for e in fill))
    clash = spec.journal_event(9_001, sequence=fill[0].sequence, event_type="door.opened")
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        before = store.budget().used_bytes
        overflow = store.anomaly_overflow()
        assert store.receive(clash).status == CONFLICT
        assert store.anomaly_overflow() == overflow + 1
        assert store.anomalies() == []
        assert store.budget().used_bytes == before
        assert store.budget().by_class["anomalies"] == 0


def test_p0_anomaly_without_general_space_goes_to_overflow(db: Path, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD R-04: ADR-0014 §4 dice que las anomalías de P0 "se guardan siempre
    completas", pero §5.1/§5.4 dicen que "las anomalías solo usan el espacio general" y
    que, sin espacio, "una anomalía se cuenta en `anomaly_overflow()`". Se elige §5.4 (más
    nuevo y concreto): un pánico en conflicto sin espacio general se cuenta, no se guarda."""
    feed = Feed(spec)
    fill = feed.many(2, "door.opened")
    panic = feed.make("panic.pressed")
    policy = _general_policy(sum(size(e) for e in fill))
    clash = spec.journal_event(9_002, sequence=panic.sequence, event_type="panic.pressed")
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many([*fill, panic])
        overflow = store.anomaly_overflow()
        assert store.receive(clash).status == CONFLICT
        assert store.anomaly_overflow() == overflow + 1
        assert store.budget().used_bytes == sum(size(e) for e in [*fill, panic])


# ---------------------------------------------------------------------------
# degraded
# ---------------------------------------------------------------------------


def test_degraded_when_general_space_is_exhausted(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.many(3)
    policy = _general_policy(sum(size(e) for e in fill))
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill[:2])
        assert store.budget().degraded is False
        store.receive(fill[2])
        assert store.budget().used_bytes == policy.limit(RetentionClass.CONTEXT)
        assert store.budget().degraded is True  # `≥`, no `>`


def test_degraded_when_p0_goes_past_the_general_limit(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.many(1)
    panic = feed.make("panic.pressed")
    policy = _general_policy(size(fill[0]) + 1)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill[0])
        assert store.budget().degraded is False
        assert store.receive(panic).status == ACCEPTED
        assert store.budget().used_bytes > policy.limit(RetentionClass.CONTEXT)
        assert store.budget().degraded is True


def test_reopen_with_a_smaller_budget_deletes_nothing(db: Path, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD R-05: abrir una base que ya supera el presupuesto nuevo no es un error;
    nada de lo escrito se borra (ADR-0012), lo nuevo de P1 va `REFUSED` y `degraded`."""
    feed = Feed(spec)
    events = feed.many(10)
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        store.process_inbox(limit=5)
    small = _general_policy(size(events[0]))
    with _open(db, spec, 2, policy=small) as store:
        assert store.journal_count() == 5
        assert store.inbox_pending() == 5
        assert store.budget().used_bytes == sum(size(e) for e in events)
        assert store.budget().degraded is True
        assert store.receive(feed.make()).status == _refused()
        assert store.process_inbox() == 5
        assert [e.event_id for e in store.replay()] == [e.event_id for e in events]


# ---------------------------------------------------------------------------
# §5.5: `IngestPipeline.persisted` no cuenta los REFUSED
# ---------------------------------------------------------------------------


def test_ingest_counts_refused_apart_from_persisted(db: Path, spec: SimpleNamespace) -> None:
    """ADV-0005-08: `persisted` no cuenta los `REFUSED`; el contador nuevo `refused` sí."""
    feed = Feed(spec)
    fill = feed.many(2, "door.opened")
    late = feed.many(3, "door.opened")
    policy = _general_policy(sum(size(e) for e in fill))
    with _open(db, spec, 1, policy=policy) as store:
        pipeline = ingest.IngestPipeline(store, capacity=10, batch_size=1)
        pipeline.start()
        try:
            for event in [*fill, *late]:
                assert pipeline.offer(event) is True
        finally:
            pipeline.stop()
        assert pipeline.persisted == 2
        assert pipeline.refused == 3
        assert store.budget().refused == 3
        # El pipeline no fija si pasa lo persistido al journal: se cuentan los dos.
        assert store.inbox_pending() + store.journal_count() == 2


# ---------------------------------------------------------------------------
# §5.5 (CX-01): `event_id_reused` sin espacio general se cuenta con alcance "*"
# ---------------------------------------------------------------------------
#
# Fuente: SPRINT-02-PLAN §5.5, "Admisión de inundaciones" (CX-01): "Con el espacio general
# lleno, una anomalía `event_id_reused` se cuenta en `anomaly_overflow` con alcance `"*"`, no
# por `device_id`: el `device_id` lo elige quien envía". ADR-0014 §4 nombra la tabla
# `anomaly_overflow(kind, device_id, dropped)`. La API pública (`anomaly_overflow()` es un
# total, `budget()` no ve esa tabla) no distingue un contador por dispositivo de uno con
# alcance "*", así que se lee la base con `sqlite3` en modo solo lectura, con el store cerrado.

ROGUE_DEVICES = 300


def _read_only(db: Path) -> Any:
    import sqlite3

    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)


def _overflow_rows(db: Path) -> list[tuple[str, str, int]]:
    raw = _read_only(db)
    try:
        rows = raw.execute(
            "SELECT kind, device_id, dropped FROM anomaly_overflow ORDER BY kind, device_id"
        ).fetchall()
    finally:
        raw.close()
    return [(str(k), str(d), int(n)) for k, d, n in rows]


def _row_counts(db: Path) -> dict[str, int]:
    """Filas por tabla, contadas en el volcado SQL (`iterdump`) para no armar SQL a mano."""
    raw = _read_only(db)
    try:
        tables = [
            str(name)
            for (name,) in raw.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        counts = dict.fromkeys(tables, 0)
        for line in raw.iterdump():
            for table in tables:
                if line.startswith(f'INSERT INTO "{table}" '):
                    counts[table] += 1
        return counts
    finally:
        raw.close()


def _reuse_with_rogue_devices(
    db: Path, spec: SimpleNamespace, deliveries: int
) -> tuple[list[Any], int, int, int]:
    """Llena el espacio general y reusa `deliveries` veces el `event_id` de un evento ya
    aceptado, con un `device_id` nuevo cada vez (y su secuencia libre, para que el único
    conflicto posible sea `event_id_reused`).

    Devuelve los estados, el aumento de `anomaly_overflow()`, `used_bytes` antes y después."""
    feed = Feed(spec)
    fill = feed.many(3, "door.opened")
    policy = _general_policy(sum(size(e) for e in fill))
    original = fill[0]
    statuses: list[Any] = []
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        assert store.budget().degraded is True  # espacio general agotado
        before_bytes = store.budget().used_bytes
        before_overflow = store.anomaly_overflow()
        for i in range(deliveries):
            reused = spec.journal_event(
                20_000 + i,
                event_id=str(original.event_id),
                device_id=f"rogue-{i:04d}",
                sequence=original.sequence,
                event_type="door.opened",
            )
            statuses.append(store.receive(reused).status)
            # Cada entrega se cuenta: el total sube de a uno.
            assert store.anomaly_overflow() == before_overflow + i + 1
        assert store.anomalies() == []
        after_bytes = store.budget().used_bytes
        grew = store.anomaly_overflow() - before_overflow
    return statuses, grew, before_bytes, after_bytes


def test_cx01_event_id_reused_with_rogue_devices_is_conflict_and_counted(
    db: Path, spec: SimpleNamespace
) -> None:
    """CX-01: cada entrega es `CONFLICT`, cada una suma 1 a `anomaly_overflow()`, no se guarda
    ninguna anomalía y el presupuesto no se mueve."""
    statuses, grew, before_bytes, after_bytes = _reuse_with_rogue_devices(db, spec, ROGUE_DEVICES)
    assert statuses == [CONFLICT] * ROGUE_DEVICES
    assert grew == ROGUE_DEVICES
    assert after_bytes == before_bytes


def test_cx01_event_id_reused_overflow_has_a_single_star_scope(
    db: Path, spec: SimpleNamespace
) -> None:
    """CX-01: el desborde de `event_id_reused` vive en una sola fila
    `("event_id_reused", "*", N)`; ninguna fila lleva un `device_id` elegido por la fuente."""
    _reuse_with_rogue_devices(db, spec, ROGUE_DEVICES)
    rows = _overflow_rows(db)
    reused = [r for r in rows if r[0] == "event_id_reused"]
    assert reused == [("event_id_reused", "*", ROGUE_DEVICES)]
    assert not [r for r in rows if r[1].startswith("rogue-")]


def test_cx01_rogue_deliveries_do_not_grow_the_database(
    tmp_path: Path, spec: SimpleNamespace
) -> None:
    """CX-01 (cota observable): con el espacio general agotado, 30 o 300 entregas dejan las
    mismas filas en cada tabla de la base; solo cambia el número `dropped`.

    AMBIGÜEDAD R-18: §5.5 solo fija el alcance del contador; no dice en palabras si un
    `CONFLICT` puede crear otras filas por `device_id` (por ejemplo en `devices`). Se lee
    el motivo de CX-01 ("el `device_id` lo elige quien envía"; la fuente "ya no puede hacer
    crecer la base") y ADR-0014 §4 ("nunca entra al journal"): un evento en conflicto sin
    espacio general no deja nada por dispositivo. Se compara la cuenta de filas, no el
    tamaño del archivo, porque SQLite reserva páginas de forma no determinista."""
    small, large = tmp_path / "small" / "journal.db", tmp_path / "large" / "journal.db"
    _reuse_with_rogue_devices(small, spec, ROGUE_DEVICES // 10)
    _reuse_with_rogue_devices(large, spec, ROGUE_DEVICES)
    assert _row_counts(large) == _row_counts(small)
    assert [r for r in _overflow_rows(large) if r[0] == "event_id_reused"] == [
        ("event_id_reused", "*", ROGUE_DEVICES)
    ]


def test_cx01_star_scope_is_shared_by_every_reused_event_id(
    db: Path, spec: SimpleNamespace
) -> None:
    """CX-01: el alcance es `"*"` para el `kind`, no para cada `event_id`: reusar dos
    `event_id` distintos, con el mismo `device_id` del original o con otro, suma en la
    misma fila."""
    feed = Feed(spec)
    fill = feed.many(3, "door.opened")
    policy = _general_policy(sum(size(e) for e in fill))
    clashes = [
        # Mismo dispositivo, otro contenido (otro tipo de evento).
        spec.journal_event(
            30_000,
            event_id=str(fill[0].event_id),
            device_id=fill[0].device_id,
            sequence=fill[0].sequence,
            event_type="ignition.changed",
        ),
        spec.journal_event(
            30_001,
            event_id=str(fill[1].event_id),
            device_id="rogue-a",
            sequence=fill[1].sequence,
            event_type="door.opened",
        ),
        spec.journal_event(
            30_002,
            event_id=str(fill[1].event_id),
            device_id="rogue-b",
            sequence=fill[1].sequence,
            event_type="door.opened",
        ),
    ]
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        overflow = store.anomaly_overflow()
        assert _statuses(store.receive_many(clashes)) == [CONFLICT] * 3
        assert store.anomaly_overflow() == overflow + 3
        assert store.anomalies() == []
    rows = _overflow_rows(db)
    assert [r for r in rows if r[0] == "event_id_reused"] == [("event_id_reused", "*", 3)]
    assert not [r for r in rows if r[1] in {"rogue-a", "rogue-b"}]


def test_cx01_sequence_reused_keeps_its_device_scope(db: Path, spec: SimpleNamespace) -> None:
    """CX-01 cambia solo `event_id_reused` (y §5.5 suma `forged_summary`); `sequence_reused`
    no cambia de alcance.

    AMBIGÜEDAD R-19: §5.5 no dice en palabras el alcance del desborde de `sequence_reused`.
    Se toma ADR-0014 §4 ("el tope de `event_id_reused` es por `kind`; el de
    `sequence_reused`, por dispositivo", y la tabla `anomaly_overflow(kind, device_id,
    dropped)`): sin espacio general, cada dispositivo tiene su propia fila y ninguna es
    `"*"`. Un `sequence_reused` exige una secuencia ya aceptada del dispositivo, así que la
    fuente no puede inventar dispositivos sin pagar espacio."""
    first = Feed(spec, device_id=DEVICE)
    second = Feed(spec, device_id="sim-device-02", first_n=1_000)
    fill = [*first.many(2, "door.opened"), *second.many(2, "door.opened")]
    policy = _general_policy(sum(size(e) for e in fill))
    clashes = [
        spec.journal_event(40_000, sequence=0, device_id=DEVICE, event_type="door.opened"),
        spec.journal_event(40_001, sequence=1, device_id=DEVICE, event_type="door.opened"),
        spec.journal_event(40_002, sequence=0, device_id="sim-device-02", event_type="door.opened"),
    ]
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        overflow = store.anomaly_overflow()
        assert _statuses(store.receive_many(clashes)) == [CONFLICT] * 3
        assert store.anomaly_overflow() == overflow + 3
        assert store.anomalies() == []
    rows = [r for r in _overflow_rows(db) if r[0] == "sequence_reused"]
    assert rows == [("sequence_reused", DEVICE, 2), ("sequence_reused", "sim-device-02", 1)]
