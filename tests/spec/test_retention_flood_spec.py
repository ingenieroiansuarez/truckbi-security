"""Especificación de la agregación sin pérdida de `identity.failed` y `tamper.detected`.

Fuente: SPRINT-02-PLAN §5.4 ("Agregación", "Cierre de ventana", "Integridad"), §5.2
(clave para todos los dispositivos, 4096 recibos para deduplicar, reloj del store, salto
del reloj hacia atrás), ADR-0012 (agregación por motivo y ventana, contador en la misma
transacción, resumen al cerrar o al arrancar, "Cómo se verifica"), T25, ADR-0014 §4 y §10
(tope de anomalías, marca de agua) y METODOLOGIA §9 (INV-04: el resumen es determinista;
INV-07: el resumen no agrega campos).

Cubre: los N primeros `ACCEPTED` y el resto `AGGREGATED`; una ventana por motivo y no por
dispositivo; el borde exacto de la ventana; cierre en cada transacción y en `open()`; el
contenido exacto del resumen; deduplicación y conflictos de agregados (y el borde de los
4096 recibos); el tope de anomalías; el salto del reloj hacia atrás; el resumen que no
cabe; un test de inundación **por cada motivo y cada `kind`** con las dos sub-reservas
intactas; kill -9 real (proceso hijo) a mitad de una ventana desbordada, entre recibos,
antes y después del commit; y la vuelta atrás que pierde un `AGGREGATED`.

Las ambigüedades se marcan con `AMBIGÜEDAD R-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import json
import shutil
import signal
import subprocess
import sys
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from guardian_adapters import sqlite_store
from guardian_contracts import GuardianEvent, serialize_event, validate_event
from guardian_domain import retention
from guardian_domain.clock import VirtualClock, format_utc

pytestmark = pytest.mark.spec

# Se importa el módulo (no sus nombres) para que el orden de imports no dependa de que exista.
SqliteEventStore = sqlite_store.SqliteEventStore
ReceiptStatus = sqlite_store.ReceiptStatus
JournalCorrupted = sqlite_store.JournalCorrupted
StoreError = sqlite_store.StoreError
RetentionPolicy = retention.RetentionPolicy
RetentionClass = retention.RetentionClass

ACCEPTED = ReceiptStatus.ACCEPTED
DUPLICATE = ReceiptStatus.DUPLICATE
CONFLICT = ReceiptStatus.CONFLICT

T0 = datetime(2026, 1, 1, tzinfo=UTC)
SEC = timedelta(seconds=1)
US = timedelta(microseconds=1)
DEVICE = "sim-device-01"

IDENTITY_REASONS = (
    "unknown_credential",
    "challenge_failed",
    "replay_detected",
    "locked_out",
    "bad_pin",
)
TAMPER_KINDS = ("enclosure_open", "wire_cut", "camera_occluded", "device_moved", "other")
FLOOD_CASES = [("identity.failed", r) for r in IDENTITY_REASONS] + [
    ("tamper.detected", k) for k in TAMPER_KINDS
]
FLOOD_IDS = [f"{t}:{r}" for t, r in FLOOD_CASES]


def _aggregated() -> Any:
    return ReceiptStatus.AGGREGATED


def _refused() -> Any:
    return ReceiptStatus.REFUSED


def size(event: GuardianEvent) -> int:
    return len(serialize_event(event))


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def flood_payload(event_type: str, reason: str, attempt: int = 1) -> dict[str, Any]:
    if event_type == "identity.failed":
        return {"method": "nfc_pin", "reason": reason, "attempt_count": attempt}
    return {"sensor_id": "enclosure-1", "kind": reason}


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

    def flood(
        self, count: int, event_type: str = "identity.failed", reason: str = "bad_pin"
    ) -> list[GuardianEvent]:
        return [
            self.make(
                event_type,
                flood_payload(event_type, reason, attempt=1 + i % 7),
                occurred_at=format_utc(T0 + i * SEC),
            )
            for i in range(count)
        ]


class ManualClock:
    """Reloj que puede ir hacia atrás (el `VirtualClock` nunca retrocede)."""

    def __init__(self, now: datetime) -> None:
        self.t = now

    def now(self) -> datetime:
        return self.t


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


def _statuses(receipts: Iterable[Any]) -> list[Any]:
    return [r.status for r in receipts]


def _drain(store: Any) -> None:
    while store.process_inbox():
        pass


def _summaries(store: Any) -> list[GuardianEvent]:
    return [e for e in store.replay() if "aggregate" in e.payload]


def _windows(store: Any) -> list[tuple[Any, ...]]:
    return sorted(
        (w.event_type, w.reason, w.started_at, w.stored, w.aggregated)
        for w in store.open_flood_windows()
    )


def assert_summary(
    spec: SimpleNamespace,
    summary: GuardianEvent,
    aggregated: list[GuardianEvent],
    *,
    window_started: datetime,
    window_s: int,
) -> None:
    """El resumen es el primer agregado con `event_id` nuevo, 1.1 y `payload.aggregate`."""
    assert aggregated, "un resumen sin agregados no debe existir"
    got = json.loads(serialize_event(summary))
    assert spec.oracle_event_valid(got)
    first = json.loads(serialize_event(aggregated[0]))
    assert got["schema_version"] == "1.1"
    assert spec.matches_uuid(got["event_id"])
    assert UUID(got["event_id"]).version == 5  # §5.5: uuid5 determinista
    assert UUID(got["event_id"]) not in {e.event_id for e in aggregated}
    agg = got["payload"].pop("aggregate")
    assert got["payload"] == first["payload"]
    envelope = set(got) | set(first)
    for key in envelope - {"event_id", "schema_version", "payload"}:
        assert got.get(key) == first.get(key), key
    five = {"count", "first_occurred_at", "last_occurred_at", "window_started_at", "window_s"}
    if summary.event_type == "tamper.detected":
        # §5.5: sensores distintos y ordenados de los agregados (hasta 32) y cuántos
        # agregados vinieron de otros sensores.
        assert set(agg) == five | {"sensor_ids", "other_sensor_events"}
        sensors = agg["sensor_ids"]
        seen = {e.payload["sensor_id"] for e in aggregated}
        assert sensors == sorted(set(sensors))
        assert 1 <= len(sensors) <= 32
        assert set(sensors) <= seen
        if len(seen) <= 32:
            assert set(sensors) == seen
            assert agg["other_sensor_events"] == 0
        listed = sum(e.payload["sensor_id"] in sensors for e in aggregated)
        assert agg["other_sensor_events"] == len(aggregated) - listed
    else:
        assert set(agg) == five
    assert agg["count"] == len(aggregated)
    instants = [_dt(e.occurred_at) for e in aggregated]
    assert _dt(agg["first_occurred_at"]) == min(instants)
    assert _dt(agg["last_occurred_at"]) == max(instants)
    assert _dt(agg["first_occurred_at"]) <= _dt(agg["last_occurred_at"])
    assert _dt(agg["window_started_at"]) == window_started
    assert agg["window_s"] == window_s


# ---------------------------------------------------------------------------
# N primeros uno a uno, el resto agregado
# ---------------------------------------------------------------------------


def test_first_n_are_accepted_then_aggregated(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events = feed.flood(25)
    with _open(db, spec, 1) as store:
        statuses = _statuses(store.receive(e) for e in events)
        assert statuses == [ACCEPTED] * 20 + [_aggregated()] * 5
        assert store.inbox_pending() == 20
        assert store.next_sequence(DEVICE) == 25  # avanza también con los agregados
        assert store.budget().aggregated == 5
        assert _windows(store) == [("identity.failed", "bad_pin", T0, 20, 5)]
        window = store.open_flood_windows()[0]
        assert isinstance(window.started_at, datetime)
        assert window.started_at.utcoffset() == timedelta(0)


@pytest.mark.parametrize("limit", [1, 3])
def test_custom_individual_limit(db: Path, spec: SimpleNamespace, limit: int) -> None:
    feed = Feed(spec)
    events = feed.flood(limit + 4, "tamper.detected", "wire_cut")
    policy = RetentionPolicy(flood_individual_limit=limit)
    with _open(db, spec, 1, policy=policy) as store:
        statuses = _statuses(store.receive(e) for e in events)
        assert statuses == [ACCEPTED] * limit + [_aggregated()] * 4


def test_receive_many_aggregates_inside_the_batch(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events = feed.flood(30)
    with _open(db, spec, 1) as store:
        assert _statuses(store.receive_many(events)) == [ACCEPTED] * 20 + [_aggregated()] * 10
        assert store.budget().aggregated == 10


def test_each_reason_has_its_own_window(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    policy = RetentionPolicy(flood_individual_limit=2)
    with _open(db, spec, 1, policy=policy) as store:
        for event_type, reason in FLOOD_CASES:
            events = feed.flood(3, event_type, reason)
            assert _statuses(store.receive(e) for e in events) == [
                ACCEPTED,
                ACCEPTED,
                _aggregated(),
            ], (event_type, reason)
        assert _windows(store) == sorted((t, r, T0, 2, 1) for t, r in FLOOD_CASES)


def test_window_key_is_shared_by_all_devices(db: Path, spec: SimpleNamespace) -> None:
    """§5.2: la clave es `(event_type, motivo)` para todos los dispositivos."""
    feeds = [Feed(spec, f"sim-device-{d:02d}", first_n=1000 * d) for d in (1, 2, 3)]
    policy = RetentionPolicy(flood_individual_limit=4)
    with _open(db, spec, 1, policy=policy) as store:
        assert _statuses(store.receive(e) for e in feeds[0].flood(2)) == [ACCEPTED] * 2
        assert _statuses(store.receive(e) for e in feeds[1].flood(2)) == [ACCEPTED] * 2
        third = feeds[2].flood(2)
        assert _statuses(store.receive(e) for e in third) == [_aggregated()] * 2
        assert store.next_sequence("sim-device-03") == 2
        assert _windows(store) == [("identity.failed", "bad_pin", T0, 4, 2)]


def test_window_starts_at_the_store_clock_of_the_first_event(
    db: Path, spec: SimpleNamespace
) -> None:
    """§5.2: la ventana usa el reloj del store, no `occurred_at`."""
    clock = VirtualClock(T0)
    feed = Feed(spec)
    event = feed.make(
        "identity.failed",
        flood_payload("identity.failed", "bad_pin"),
        occurred_at="2030-06-01T00:00:00Z",
    )
    with _open(db, spec, 1, clock=clock) as store:
        clock.advance(timedelta(seconds=100))
        store.receive(event)
        assert _windows(store) == [("identity.failed", "bad_pin", T0 + 100 * SEC, 1, 0)]


def test_occurred_at_cannot_open_new_windows(db: Path, spec: SimpleNamespace) -> None:
    """Quien emite no abre ventanas eligiendo timestamps: todos caen en la misma."""
    feed = Feed(spec)
    events = [
        feed.make(
            "identity.failed",
            flood_payload("identity.failed", "challenge_failed"),
            occurred_at=format_utc(T0 + timedelta(days=i)),
        )
        for i in range(5)
    ]
    policy = RetentionPolicy(flood_individual_limit=2)
    with _open(db, spec, 1, policy=policy) as store:
        assert _statuses(store.receive(e) for e in events) == [ACCEPTED] * 2 + [_aggregated()] * 3


def test_redelivered_accepted_flood_event_is_duplicate_and_not_counted(
    db: Path, spec: SimpleNamespace
) -> None:
    """La deduplicación va antes de la agregación."""
    feed = Feed(spec)
    events = feed.flood(2)
    policy = RetentionPolicy(flood_individual_limit=2)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(events)
        for _ in range(5):
            assert store.receive(events[0]).status == DUPLICATE
        assert _windows(store) == [("identity.failed", "bad_pin", T0, 2, 0)]
        assert store.budget().aggregated == 0


# ---------------------------------------------------------------------------
# Cierre de ventana
# ---------------------------------------------------------------------------


def test_window_border_is_exclusive_at_start_plus_window(db: Path, spec: SimpleNamespace) -> None:
    clock = VirtualClock(T0)
    feed = Feed(spec)
    e = feed.flood(4)
    policy = RetentionPolicy(flood_individual_limit=1, flood_window_s=60)
    with _open(db, spec, 1, policy=policy, clock=clock) as store:
        assert store.receive(e[0]).status == ACCEPTED
        clock.advance(60 * SEC - US)
        assert store.receive(e[1]).status == _aggregated()  # ahora < inicio + 60
        assert store.inbox_pending() == 1
        clock.advance(US)  # ahora == inicio + 60: ventana vencida
        assert store.receive(e[2]).status == ACCEPTED  # ventana nueva, cuenta desde cero
        assert store.inbox_pending() == 3  # e[0], resumen y e[2]
        assert _windows(store) == [("identity.failed", "bad_pin", T0 + 60 * SEC, 1, 0)]
        assert store.receive(e[3]).status == _aggregated()
        _drain(store)
        summaries = _summaries(store)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], [e[1]], window_started=T0, window_s=60)


def test_window_without_aggregates_leaves_no_summary(db: Path, spec: SimpleNamespace) -> None:
    clock = VirtualClock(T0)
    feed = Feed(spec)
    with _open(db, spec, 1, clock=clock) as store:
        store.receive_many(feed.flood(5))
        clock.advance(timedelta(seconds=600))
        store.receive(feed.make("door.opened"))
        assert store.open_flood_windows() == []
        assert store.inbox_pending() == 6
        _drain(store)
        assert _summaries(store) == []


@pytest.mark.parametrize("trigger", ["receive", "receive_many", "process_inbox"])
def test_every_transaction_closes_expired_windows(
    db: Path, spec: SimpleNamespace, trigger: str
) -> None:
    clock = VirtualClock(T0)
    feed = Feed(spec)
    events = feed.flood(23, "tamper.detected", "camera_occluded")
    other = feed.make("door.closed")
    with _open(db, spec, 1, clock=clock) as store:
        store.receive_many(events)
        clock.advance(timedelta(seconds=600))
        if trigger == "receive":
            store.receive(other)
        elif trigger == "receive_many":
            store.receive_many([other])
        else:
            store.process_inbox()
        assert store.open_flood_windows() == []
        _drain(store)
        summaries = _summaries(store)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], events[20:], window_started=T0, window_s=600)


def test_no_transaction_means_no_close(db: Path, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD R-07: leer no cierra ventanas (solo las transacciones y `open()`), y
    `open_flood_windows()` sigue listando una ventana vencida que aún no se cerró."""
    clock = VirtualClock(T0)
    feed = Feed(spec)
    with _open(db, spec, 1, clock=clock) as store:
        store.receive_many(feed.flood(21))
        clock.advance(timedelta(hours=2))
        store.budget()
        store.inbox_pending()
        assert len(store.open_flood_windows()) == 1


def test_summary_content_is_exact(db: Path, spec: SimpleNamespace) -> None:
    clock = VirtualClock(T0)
    feed = Feed(spec)
    accepted = feed.flood(20, "identity.failed", "locked_out")
    # Agregados con `occurred_at` desordenado: el resumen toma el mínimo y el máximo.
    aggregated = [
        feed.make(
            "identity.failed",
            flood_payload("identity.failed", "locked_out", attempt=9),
            occurred_at=at,
        )
        for at in (
            "2026-01-01T00:05:00Z",
            "2026-01-01T00:01:00.250000Z",
            "2026-01-01T00:09:00Z",
            "2026-01-01T00:03:00Z",
        )
    ]
    with _open(db, spec, 1, clock=clock) as store:
        store.receive_many(accepted)
        clock.advance(30 * SEC)
        assert _statuses(store.receive(e) for e in aggregated) == [_aggregated()] * 4
        clock.advance(timedelta(seconds=600))
        store.process_inbox()
        _drain(store)
        summaries = _summaries(store)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], aggregated, window_started=T0, window_s=600)
        assert summaries[0].sequence == aggregated[0].sequence
        # INV-07: lo único nuevo en el payload es `aggregate`.
        assert set(summaries[0].payload) == set(aggregated[0].payload) | {"aggregate"}
        # El journal queda en orden de secuencia con el resumen en el lugar del primer agregado.
        seqs = [e.sequence for e in store.replay()]
        assert seqs == sorted(seqs)
        assert seqs == [*range(20), aggregated[0].sequence]


def test_summary_event_id_is_deterministic(tmp_path: Path, spec: SimpleNamespace) -> None:
    """INV-04: la misma entrada da el mismo resumen, byte a byte."""
    outputs: list[list[bytes]] = []
    for run in (1, 2):
        clock = VirtualClock(T0)
        feed = Feed(spec)
        with _open(tmp_path / f"run{run}" / "journal.db", spec, 1, clock=clock) as store:
            store.receive_many(feed.flood(26, "tamper.detected", "device_moved"))
            clock.advance(timedelta(seconds=601))
            store.process_inbox()
            _drain(store)
            outputs.append([serialize_event(e) for e in _summaries(store)])
    assert len(outputs[0]) == 1
    assert outputs[0] == outputs[1]


def test_open_closes_every_open_window(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    bad_pin = feed.flood(22, "identity.failed", "bad_pin")
    wire = feed.flood(21, "tamper.detected", "wire_cut")
    quiet = feed.flood(3, "tamper.detected", "other")
    with _open(db, spec, 1) as store:
        store.receive_many(bad_pin + wire + quiet)
        assert len(store.open_flood_windows()) == 3
    # Mismo instante del reloj: no vencieron, pero arrancar las cierra todas.
    with _open(db, spec, 2) as store:
        assert store.open_flood_windows() == []
        _drain(store)
        by_reason = {
            e.payload["reason" if "reason" in e.payload else "kind"]: e for e in _summaries(store)
        }
        assert set(by_reason) == {"bad_pin", "wire_cut"}
        assert_summary(spec, by_reason["bad_pin"], bad_pin[20:], window_started=T0, window_s=600)
        assert_summary(spec, by_reason["wire_cut"], wire[20:], window_started=T0, window_s=600)


def test_aggregated_total_survives_reopen(db: Path, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD R-06: `budget().aggregated` es el total persistido (entra en `received`
    de la marca de agua), no solo el de esta apertura."""
    feed = Feed(spec)
    with _open(db, spec, 1) as store:
        store.receive_many(feed.flood(27))
    with _open(db, spec, 2) as store:
        assert store.budget().aggregated == 7


def test_backward_clock_jump_closes_the_window(db: Path, spec: SimpleNamespace) -> None:
    """§5.2: un salto hacia atrás cierra la ventana y abre otra."""
    clock = ManualClock(T0)
    feed = Feed(spec)
    events = feed.flood(5)
    policy = RetentionPolicy(flood_individual_limit=2)
    with _open(db, spec, 1, policy=policy, clock=clock) as store:
        assert (
            _statuses(store.receive(e) for e in events[:4]) == [ACCEPTED] * 2 + [_aggregated()] * 2
        )
        clock.t = T0 - SEC  # ahora < inicio: fuera de la ventana abierta
        assert store.receive(events[4]).status == ACCEPTED
        assert _windows(store) == [("identity.failed", "bad_pin", T0 - SEC, 1, 0)]
        _drain(store)
        summaries = _summaries(store)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], events[2:4], window_started=T0, window_s=600)


# ---------------------------------------------------------------------------
# §5.5: la cuota de una ventana vigente sobrevive al arranque
# ---------------------------------------------------------------------------


def test_restart_does_not_give_another_n(db: Path, spec: SimpleNamespace) -> None:
    """ADV-0005-52: al arrancar, la ventana vigente se cierra con su resumen y deja su cuota
    (inicio y guardados uno a uno); la ventana nueva de la misma clave la retoma.

    AMBIGÜEDAD R-15: se lee que la cuota no aparece en `open_flood_windows()` hasta que
    llega otro evento de la clave (la ventana "nueva" nace con ese evento)."""
    feed = Feed(spec)
    events = feed.flood(22)
    more = feed.flood(3)
    with _open(db, spec, 1) as store:
        assert _statuses(store.receive_many(events)) == [ACCEPTED] * 20 + [_aggregated()] * 2
    clock = VirtualClock(T0 + 10 * SEC)
    with _open(db, spec, 2, clock=clock) as store:
        assert store.open_flood_windows() == []
        assert store.receive(more[0]).status == _aggregated()  # no regala otros N
        assert _windows(store) == [("identity.failed", "bad_pin", T0, 20, 1)]
        clock.advance_to(T0 + 600 * SEC)  # vence según el inicio retomado
        assert store.receive(more[1]).status == ACCEPTED
        assert _windows(store) == [("identity.failed", "bad_pin", T0 + 600 * SEC, 1, 0)]
        _drain(store)
        counts = [e.payload["aggregate"]["count"] for e in _summaries(store)]
        assert counts == [2, 1]


def test_summary_event_id_depends_on_the_first_boot(tmp_path: Path, spec: SimpleNamespace) -> None:
    """§5.5: `uuid5(NS, "{primer boot_id}:{event_id del primer agregado}:{k}")`. El mismo
    primer arranque da el mismo id aunque el resumen salga al reabrir; otro primer
    arranque da otro id."""

    def summary_id(path: Path, first_boot: int, *, reopen: bool) -> UUID:
        feed = Feed(spec)
        clock = VirtualClock(T0)
        events = feed.flood(21)
        with _open(path, spec, first_boot, clock=clock) as store:
            store.receive_many(events)
            if not reopen:
                clock.advance(timedelta(seconds=600))
                store.process_inbox()
                _drain(store)
                return _summaries(store)[0].event_id
        with _open(path, spec, first_boot + 100, clock=clock) as store:
            _drain(store)
            return _summaries(store)[0].event_id

    direct = summary_id(tmp_path / "a" / "j.db", 1, reopen=False)
    reopened = summary_id(tmp_path / "b" / "j.db", 1, reopen=True)
    other_boot = summary_id(tmp_path / "c" / "j.db", 7, reopen=False)
    assert direct.version == 5
    assert direct == reopened
    assert direct != other_boot


def test_is_aggregated(db: Path, spec: SimpleNamespace) -> None:
    """§5.5: `store.is_aggregated(event_id)` (lo usa el runner, ADV-0005-58)."""
    feed = Feed(spec)
    events = feed.flood(21)
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        assert store.is_aggregated(events[20].event_id) is True
        assert store.is_aggregated(events[0].event_id) is False
        assert store.is_aggregated(UUID(spec.synth_uuid(0xDEAD))) is False


# ---------------------------------------------------------------------------
# §5.5: `tamper.detected` por sensor
# ---------------------------------------------------------------------------


def _tamper(feed: Feed, sensor: str, kind: str = "enclosure_open") -> GuardianEvent:
    return feed.make("tamper.detected", {"sensor_id": sensor, "kind": kind})


def test_first_tamper_of_a_new_sensor_is_accepted_after_n(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    plan = ["sensor-a", "sensor-a", "sensor-a", "sensor-b", "sensor-b", "sensor-c"]
    events = [_tamper(feed, sensor) for sensor in plan]
    with _open(db, spec, 1, policy=RetentionPolicy(flood_individual_limit=2)) as store:
        assert _statuses(store.receive(e) for e in events) == [
            ACCEPTED,
            ACCEPTED,
            _aggregated(),
            ACCEPTED,  # sensor nuevo: entra aunque N ya se llenó
            _aggregated(),
            ACCEPTED,
        ]
        assert _windows(store) == [("tamper.detected", "enclosure_open", T0, 4, 2)]


def test_new_sensors_are_capped_at_32_stored_per_window(db: Path, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD R-14: "hasta 32 sensores guardados por ventana" se lee contando también
    los sensores guardados dentro de N."""
    feed = Feed(spec)
    events = [_tamper(feed, f"sensor-{i:02d}") for i in range(34)]
    with _open(db, spec, 1, policy=RetentionPolicy(flood_individual_limit=1)) as store:
        statuses = _statuses(store.receive(e) for e in events)
        assert statuses == [ACCEPTED] * 32 + [_aggregated()] * 2
        assert _windows(store) == [("tamper.detected", "enclosure_open", T0, 32, 2)]


def test_tamper_summary_lists_the_aggregated_sensors(db: Path, spec: SimpleNamespace) -> None:
    clock = VirtualClock(T0)
    feed = Feed(spec)
    stored = [_tamper(feed, s, "camera_occluded") for s in ("cam-c", "cam-a", "cam-b")]
    aggregated = [_tamper(feed, s, "camera_occluded") for s in ("cam-b", "cam-a", "cam-b", "cam-c")]
    policy = RetentionPolicy(flood_individual_limit=1)
    with _open(db, spec, 1, policy=policy, clock=clock) as store:
        assert _statuses(store.receive_many(stored)) == [ACCEPTED] * 3
        assert _statuses(store.receive_many(aggregated)) == [_aggregated()] * 4
        clock.advance(timedelta(seconds=600))
        store.process_inbox()
        _drain(store)
        (summary,) = _summaries(store)
    assert_summary(spec, summary, aggregated, window_started=T0, window_s=600)
    assert list(summary.payload["aggregate"]["sensor_ids"]) == ["cam-a", "cam-b", "cam-c"]
    assert summary.payload["aggregate"]["other_sensor_events"] == 0


def test_tamper_summary_with_more_than_32_sensors(db: Path, spec: SimpleNamespace) -> None:
    """Con más de 32 sensores agregados, `sensor_ids` lleva 32 y `other_sensor_events`
    cuenta los demás; nada se pierde.

    AMBIGÜEDAD R-16: §5.5 no dice cuáles 32 sensores se listan (los primeros en llegar o
    los menores al ordenar). Se exige solo lo que no depende de esa elección."""
    clock = VirtualClock(T0)
    feed = Feed(spec)
    stored = [_tamper(feed, f"sensor-{i:02d}", "device_moved") for i in range(32)]
    aggregated = [_tamper(feed, f"sensor-{i:02d}", "device_moved") for i in range(40)]
    policy = RetentionPolicy(flood_individual_limit=1)
    with _open(db, spec, 1, policy=policy, clock=clock) as store:
        assert _statuses(store.receive_many(stored)) == [ACCEPTED] * 32
        assert _statuses(store.receive_many(aggregated)) == [_aggregated()] * 40
        clock.advance(timedelta(seconds=600))
        store.process_inbox()
        _drain(store)
        (summary,) = _summaries(store)
    assert_summary(spec, summary, aggregated, window_started=T0, window_s=600)
    agg = summary.payload["aggregate"]
    assert len(agg["sensor_ids"]) == 32
    assert agg["other_sensor_events"] == 8


# ---------------------------------------------------------------------------
# §5.5: un resumen falsificado por la fuente
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("event_type", ["identity.failed", "tamper.detected"])
def test_forged_summary_from_a_source_is_conflict(
    db: Path, spec: SimpleNamespace, event_type: str
) -> None:
    """ADV-0005-57 y 04: no se guarda, se cuenta en `anomaly_overflow()` y no avanza la
    secuencia."""
    aggregate: dict[str, Any] = {
        "count": 1_000,
        "first_occurred_at": "2026-01-01T00:00:00Z",
        "last_occurred_at": "2026-01-01T00:09:00Z",
        "window_started_at": "2026-01-01T00:00:00Z",
        "window_s": 600,
    }
    if event_type == "tamper.detected":
        aggregate |= {"sensor_ids": ["enclosure-1"], "other_sensor_events": 0}
    feed = Feed(spec)
    reason = "other" if event_type == "tamper.detected" else "bad_pin"
    first = feed.flood(1, event_type, reason)[0]
    forged = spec.journal_event(
        77_000,
        sequence=5,
        event_type=event_type,
        payload={**first.payload, "aggregate": aggregate},
        schema_version="1.1",
    )
    with _open(db, spec, 1) as store:
        store.receive(first)
        before = (store.inbox_pending(), store.anomalies(), store.budget().used_bytes)
        overflow = store.anomaly_overflow()
        assert store.receive(forged).status == CONFLICT
        assert store.anomaly_overflow() == overflow + 1
        assert (store.inbox_pending(), store.anomalies(), store.budget().used_bytes) == before
        assert store.next_sequence(DEVICE) == 1
        assert store.budget().aggregated == 0
        _drain(store)
        assert _summaries(store) == []


# ---------------------------------------------------------------------------
# §5.5: lo que cobra un agregado y el tope de rangos
# ---------------------------------------------------------------------------


def test_aggregate_charges_the_rows_it_creates(db: Path, spec: SimpleNamespace) -> None:
    """ADV-0005-53 y 07: 64 B por la fila de un dispositivo nuevo y 64 B por cada rango más
    allá del primero; un rango que une otros dos libera los suyos."""
    feed = Feed(spec)
    opener = feed.flood(1)[0]
    newcomer = Feed(spec, "sim-device-09", first_n=90_000)
    seq0, seq1, seq2 = newcomer.flood(3)
    policy = RetentionPolicy(flood_individual_limit=1)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(opener)
        flood_bucket = [store.budget().by_class["flood"]]
        for event in (seq0, seq2, seq1):  # dispositivo nuevo, rango aparte, rango que une
            assert store.receive(event).status == _aggregated()
            flood_bucket.append(store.budget().by_class["flood"])
    base = size(opener)
    assert flood_bucket == [base, base + 64, base + 128, base + 64]


def test_aggregate_whose_rows_do_not_fit_is_refused(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = [feed.make("door.opened") for _ in range(2)]
    same_device = feed.flood(1)[0]  # dispositivo conocido, primer rango: no cobra nada
    newcomer = Feed(spec, "sim-device-09", first_n=90_000).flood(1)[0]
    policy = RetentionPolicy(
        total_bytes=sum(size(e) for e in fill) + 10_000, p0_reserve_bytes=10_000
    )
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many(fill)
        assert store.receive(same_device).status == _aggregated()
        before = store.budget()
        assert store.receive(newcomer).status == _refused()
        after = store.budget()
        assert after.refused == before.refused + 1
        assert after.aggregated == before.aggregated
        assert after.used_bytes == before.used_bytes
        assert store.next_sequence("sim-device-09") == 0
        assert store.is_aggregated(newcomer.event_id) is False


def _ranges_dropped(store: Any) -> int:
    """AMBIGÜEDAD R-17: §5.5 nombra el total `ranges_dropped` pero no dice dónde se lee.
    Se acepta `budget().ranges_dropped` o un método `store.ranges_dropped()`."""
    state = store.budget()
    if hasattr(state, "ranges_dropped"):
        return int(state.ranges_dropped)
    return int(store.ranges_dropped())


def test_ranges_are_capped_at_256_per_device(db: Path, spec: SimpleNamespace) -> None:
    """§5.5 (ADV-0005-14 y 15): al pasar de 256 rangos se descarta el más viejo (el de
    `low` más bajo) y se suma 1 a `ranges_dropped`. El agregado sigue `AGGREGATED`, nunca
    se funden rangos (un hueco puede ser un evento atrasado) y nunca se rechaza."""
    feed = Feed(spec)
    opener = feed.flood(1)[0]  # secuencia 0
    odd = [
        spec.journal_event(
            1 + i,
            sequence=2 * i + 1,
            event_type="identity.failed",
            payload=flood_payload("identity.failed", "bad_pin"),
        )
        for i in range(258)
    ]
    policy = RetentionPolicy(flood_individual_limit=1, flood_window_s=86_400)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(opener)
        assert _statuses(store.receive_many(odd[:256])) == [_aggregated()] * 256
        assert store.receive(odd[256]).status == _aggregated()  # rango 257
        assert store.receive(odd[257]).status == _aggregated()
        assert store.budget().aggregated == 258
        overflow = store.anomaly_overflow()
        # Los huecos no se funden: un evento atrasado con una secuencia del hueco entra.
        for n, sequence in ((60_000, 2), (60_001, 4), (60_002, 300)):
            late = spec.journal_event(n, sequence=sequence, event_type="panic.pressed")
            assert store.receive(late).status == ACCEPTED, sequence
        assert store.anomaly_overflow() == overflow


def test_dropped_ranges_are_counted(db: Path, spec: SimpleNamespace) -> None:
    """§5.5: cada rango descartado suma 1 al total `ranges_dropped`."""
    feed = Feed(spec)
    opener = feed.flood(1)[0]
    odd = [
        spec.journal_event(
            1 + i,
            sequence=2 * i + 1,
            event_type="identity.failed",
            payload=flood_payload("identity.failed", "bad_pin"),
        )
        for i in range(258)
    ]
    policy = RetentionPolicy(flood_individual_limit=1, flood_window_s=86_400)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(opener)
        store.receive_many(odd[:256])
        assert _ranges_dropped(store) == 0
        store.receive(odd[256])
        assert _ranges_dropped(store) == 1
        store.receive(odd[257])
        assert _ranges_dropped(store) == 2


# ---------------------------------------------------------------------------
# Deduplicación y conflictos de agregados
# ---------------------------------------------------------------------------


def test_redelivered_aggregate_is_duplicate_and_not_counted_twice(
    db: Path, spec: SimpleNamespace
) -> None:
    clock = VirtualClock(T0)
    feed = Feed(spec)
    events = feed.flood(24)
    with _open(db, spec, 1, clock=clock) as store:
        store.receive_many(events)
        for event in events[20:]:
            assert store.receive(event).status == DUPLICATE
        assert _windows(store) == [("identity.failed", "bad_pin", T0, 20, 4)]
        assert store.budget().aggregated == 4
        clock.advance(timedelta(seconds=600))
        store.process_inbox()
        # Con la ventana ya cerrada, la re-entrega sigue siendo DUPLICATE (recibos guardados).
        assert store.receive(events[21]).status == DUPLICATE
        _drain(store)
        assert [s.payload["aggregate"]["count"] for s in _summaries(store)] == [4]
    with _open(db, spec, 2, clock=clock) as store:
        assert store.receive(events[22]).status == DUPLICATE
        assert store.open_flood_windows() == []


def test_aggregate_with_same_event_id_and_other_content_is_conflict(
    db: Path, spec: SimpleNamespace
) -> None:
    feed = Feed(spec)
    events = feed.flood(21)
    target = events[20]
    tampered = spec.journal_event(
        20,
        sequence=target.sequence,
        event_type="identity.failed",
        payload=flood_payload("identity.failed", "bad_pin", attempt=999),
        occurred_at=target.occurred_at,
    )
    assert tampered.event_id == target.event_id
    assert serialize_event(tampered) != serialize_event(target)
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        assert store.receive(tampered).status == CONFLICT
        anomalies = store.anomalies()
        assert [a.kind for a in anomalies] == ["event_id_reused"]
        assert anomalies[0].raw == serialize_event(tampered)
        assert store.budget().aggregated == 1


def test_aggregate_sequence_reused_is_conflict(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    events = feed.flood(21)
    clash = spec.journal_event(
        7_777,
        sequence=events[20].sequence,
        event_type="identity.failed",
        payload=flood_payload("identity.failed", "bad_pin"),
    )
    with _open(db, spec, 1) as store:
        store.receive_many(events)
        assert store.receive(clash).status == CONFLICT
        assert [a.kind for a in store.anomalies()] == ["sequence_reused"]
        assert store.anomalies()[0].sequence == events[20].sequence
        assert _windows(store) == [("identity.failed", "bad_pin", T0, 20, 1)]


def test_aggregated_receipts_constant() -> None:
    assert sqlite_store.AGGREGATED_RECEIPTS == 4096


def test_aggregate_older_than_the_kept_receipts_is_conflict_in_overflow(
    db: Path, spec: SimpleNamespace
) -> None:
    """Borde de los 4096: el agregado más viejo fuera de los recibos es `CONFLICT` y se
    cuenta en `anomaly_overflow()`; el siguiente (todavía dentro) es `DUPLICATE`. Nunca
    infla el conteo."""
    keep = sqlite_store.AGGREGATED_RECEIPTS
    clock = VirtualClock(T0)
    feed = Feed(spec)
    policy = RetentionPolicy(flood_individual_limit=1, flood_window_s=86_400)
    events = feed.flood(1 + keep + 1, "identity.failed", "replay_detected")
    with _open(db, spec, 1, policy=policy, clock=clock) as store:
        for start in range(0, len(events), 512):
            store.receive_many(events[start : start + 512])
        assert store.budget().aggregated == keep + 1
        overflow = store.anomaly_overflow()
        oldest, still_kept = events[1], events[2]
        assert store.receive(oldest).status == CONFLICT
        assert store.anomaly_overflow() == overflow + 1
        assert store.receive(still_kept).status == DUPLICATE
        assert store.budget().aggregated == keep + 1
        clock.advance(timedelta(days=1))
        store.process_inbox()
        _drain(store)
        assert [s.payload["aggregate"]["count"] for s in _summaries(store)] == [keep + 1]


def test_flood_type_anomalies_have_the_non_p0_cap(db: Path, spec: SimpleNamespace) -> None:
    """§5.4: las anomalías de estos dos tipos tienen el tope `ANOMALY_FULL_LIMIT`; los
    conflictos no cuentan en la ventana."""
    cap = sqlite_store.ANOMALY_FULL_LIMIT
    assert isinstance(cap, int)
    assert cap >= 1
    feed = Feed(spec)
    base = feed.flood(1, "tamper.detected", "enclosure_open")[0]
    clashes = [
        spec.journal_event(
            20_000 + i,
            sequence=base.sequence,
            event_type="tamper.detected",
            payload=flood_payload("tamper.detected", "enclosure_open"),
        )
        for i in range(cap + 3)
    ]
    with _open(db, spec, 1) as store:
        store.receive(base)
        overflow = store.anomaly_overflow()
        assert set(_statuses(store.receive(c) for c in clashes)) == {CONFLICT}
        assert len(store.anomalies()) == cap
        assert store.anomaly_overflow() == overflow + 3
        assert _windows(store) == [("tamper.detected", "enclosure_open", T0, 1, 0)]


# ---------------------------------------------------------------------------
# §5.5: el resumen entra con el límite del espacio general; si no cabe, `blocked`
# ---------------------------------------------------------------------------


def _expected_summary_size(spec: SimpleNamespace, first: GuardianEvent, count: int) -> int:
    data = json.loads(serialize_event(first))
    data["schema_version"] = "1.1"
    data["event_id"] = spec.synth_uuid(0xFFFF_FFFF)
    data["payload"]["aggregate"] = {
        "count": count,
        "first_occurred_at": "2026-01-01T00:00:00.000000Z",
        "last_occurred_at": "2026-01-01T00:00:00.000000Z",
        "window_started_at": "2026-01-01T00:00:00.000000Z",
        "window_s": 600,
    }
    if first.event_type == "tamper.detected":
        data["payload"]["aggregate"] |= {
            "sensor_ids": [first.payload["sensor_id"]],
            "other_sensor_events": count,
        }
    return size(validate_event(data))


def test_summary_that_does_not_fit_keeps_the_window_open(db: Path, spec: SimpleNamespace) -> None:
    """§5.5 (ADV-0005-01 y 52): el resumen entra con el límite del espacio general y se
    cobra en `flood`. Si no cabe, la ventana queda `blocked`, sigue contando y `degraded`
    es `True` aunque el espacio general no esté agotado."""
    clock = VirtualClock(T0)
    feed = Feed(spec)
    general = [feed.make("door.opened") for _ in range(2)]
    flood = feed.flood(6, "identity.failed", "unknown_credential")
    late = feed.flood(2, "identity.failed", "unknown_credential")
    headroom = 100  # menos que un resumen: el espacio general no se agota
    g = sum(size(e) for e in [*general, flood[0]]) + headroom
    # Mucha reserva P0: el resumen igual no puede usarla.
    tight = RetentionPolicy(
        total_bytes=g + 20_000,
        p0_reserve_bytes=20_000,
        critical_reserve_bytes=5_000,
        flood_individual_limit=1,
    )
    with _open(db, spec, 1, policy=tight, clock=clock) as store:
        store.receive_many(general)
        assert _statuses(store.receive_many(flood)) == [ACCEPTED] + [_aggregated()] * 5
        assert store.budget().degraded is False
        clock.advance(timedelta(seconds=600))
        # Vencida pero todavía sin cerrar: no degrada (ADV-0005-03).
        assert store.budget().degraded is False
        store.process_inbox()
        assert _windows(store) == [("identity.failed", "unknown_credential", T0, 1, 5)]
        state = store.budget()
        assert state.used_bytes == g - headroom
        assert state.used_bytes < tight.limit(RetentionClass.CONTEXT)
        assert state.by_class["protected"] == 0
        assert state.by_class["critical"] == 0
        assert state.degraded is True
        # Sigue contando en la misma ventana: no se pierde nada.
        assert _statuses(store.receive_many(late)) == [_aggregated()] * 2
        assert _windows(store) == [("identity.failed", "unknown_credential", T0, 1, 7)]
        _drain(store)
        assert _summaries(store) == []
    room = _expected_summary_size(spec, flood[1], 7) + 64
    roomy = RetentionPolicy(
        total_bytes=g + 20_000 + room,
        p0_reserve_bytes=20_000,
        critical_reserve_bytes=5_000,
        flood_individual_limit=1,
    )
    with _open(db, spec, 2, policy=roomy, clock=clock) as store:
        assert store.open_flood_windows() == []
        _drain(store)
        summaries = _summaries(store)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], flood[1:] + late, window_started=T0, window_s=600)
        state = store.budget()
        assert state.aggregated == 7
        assert state.used_bytes == g - headroom + size(summaries[0])
        assert state.by_class["flood"] == size(flood[0]) + size(summaries[0])
        assert state.by_class["protected"] == 0
        # Cupo y lo usado sigue por debajo del límite general: ya no degrada.
        assert state.used_bytes < roomy.limit(RetentionClass.CONTEXT)
        assert state.degraded is False


def test_expired_window_nobody_closed_does_not_degrade(db: Path, spec: SimpleNamespace) -> None:
    """§5.5 (ADV-0005-03): solo degrada un resumen que se intentó y no cupo."""
    clock = VirtualClock(T0)
    feed = Feed(spec)
    flood = feed.flood(4, "tamper.detected", "wire_cut")
    policy = RetentionPolicy(
        total_bytes=size(flood[0]) + 50 + 10_000,
        p0_reserve_bytes=10_000,
        flood_individual_limit=1,
    )
    with _open(db, spec, 1, policy=policy, clock=clock) as store:
        assert _statuses(store.receive_many(flood)) == [ACCEPTED] + [_aggregated()] * 3
        clock.advance(timedelta(hours=5))
        assert store.budget().degraded is False
        store.process_inbox()  # ahora se intenta y no cabe
        assert store.budget().degraded is True


# ---------------------------------------------------------------------------
# ADR-0012 "Cómo se verifica": inundación por cada motivo y cada `kind`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("event_type", "reason"), FLOOD_CASES, ids=FLOOD_IDS)
def test_flood_by_reason_keeps_both_sub_reserves_intact(  # noqa: PLR0915 - un recorrido T25
    db: Path, spec: SimpleNamespace, event_type: str, reason: str
) -> None:
    """T25 con el espacio general agotado por la inundación.

    Los P0 llegan desde otro dispositivo para que no corten el rango de secuencias
    agregadas del atacante (§5.5: un rango nuevo cobra 64 B en `flood`; eso se prueba
    aparte). Con §5.5 el resumen va al espacio general: mientras está agotado la ventana
    queda `blocked`, sigue contando, y el resumen sale con el conteo completo cuando hay
    espacio (aquí, al reabrir con más espacio general)."""
    clock = VirtualClock(T0)
    feed = Feed(spec)
    others = Feed(spec, "sim-device-02", first_n=50_000)
    first_wave = feed.flood(150, event_type, reason)
    protected = [
        others.make(t)
        for t in ("config.applied", "maintenance.window_opened", "maintenance.window_closed")
    ]
    critical = [
        others.make(t)
        for t in ("panic.pressed", "incident.created", "incident.updated", "incident.action")
    ]
    context = others.make("door.opened")
    second_wave = feed.flood(100, event_type, reason)
    late_critical = others.make("panic.pressed")

    stored_individually = first_wave[:3]
    aggregated = first_wave[3:] + second_wave
    g = sum(size(e) for e in stored_individually)
    p = sum(size(e) for e in protected)
    c = sum(size(e) for e in [*critical, late_critical])
    policy = RetentionPolicy(
        total_bytes=g + p + c, p0_reserve_bytes=p + c, critical_reserve_bytes=c
    )
    with _open(db, spec, 1, policy=policy, clock=clock) as store:
        statuses = _statuses(store.receive_many(first_wave[:50]))
        statuses += _statuses(store.receive(e) for e in first_wave[50:])
        assert statuses == [ACCEPTED] * 3 + [_aggregated()] * 147
        after_flood = store.budget()
        # La inundación solo ocupó el espacio general: las dos reservas siguen enteras.
        assert after_flood.used_bytes == g == policy.limit(RetentionClass.CONTEXT)
        assert after_flood.by_class["flood"] == g
        assert after_flood.by_class["protected"] == 0
        assert after_flood.by_class["critical"] == 0
        assert after_flood.refused == 0
        assert after_flood.degraded is True

        # Durante la inundación se siguen guardando `config.applied`, `maintenance.*`,
        # `panic.pressed` e `incident.*`; un P1 ya no cabe.
        assert _statuses(store.receive(e) for e in protected) == [ACCEPTED] * 3
        assert _statuses(store.receive(e) for e in critical) == [ACCEPTED] * 4
        assert store.receive(context).status == _refused()
        assert _statuses(store.receive_many(second_wave)) == [_aggregated()] * 100
        assert store.receive(late_critical).status == ACCEPTED
        state = store.budget()
        assert state.by_class["protected"] == p
        assert state.by_class["critical"] == c
        assert state.by_class["flood"] == g
        assert state.used_bytes == policy.total_bytes

        assert _windows(store) == [(event_type, reason, T0, 3, 247)]
        assert state.aggregated == 247

        # Vence: el resumen no cabe en el espacio general y la ventana queda abierta.
        clock.advance(timedelta(seconds=600))
        store.process_inbox()
        _drain(store)
        assert _summaries(store) == []
        assert _windows(store) == [(event_type, reason, T0, 3, 247)]
        assert store.budget().by_class["protected"] == p
        assert store.budget().degraded is True

    room = _expected_summary_size(spec, aggregated[0], len(aggregated)) + 64
    # "Usado" es todo lo guardado, P0 incluido: el límite general tiene que cubrir lo que
    # ya hay más el resumen.
    roomier = RetentionPolicy(
        total_bytes=g + p + c + room + p + c, p0_reserve_bytes=p + c, critical_reserve_bytes=c
    )
    with _open(db, spec, 2, policy=roomier, clock=clock) as store:
        _drain(store)
        journal = list(store.replay())
        summaries = [e for e in journal if "aggregate" in e.payload]
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], aggregated, window_started=T0, window_s=600)
        state = store.budget()
        assert state.by_class["flood"] == g + size(summaries[0])
        assert state.by_class["protected"] == p
        assert state.by_class["critical"] == c

        kept = {e.event_id for e in journal}
        for event in [*protected, *critical, late_critical, *stored_individually]:
            assert event.event_id in kept, event.event_type
        assert not kept & {e.event_id for e in aggregated}
        assert context.event_id not in kept
        # El número de `security.state_changed` no crece con la inundación.
        assert sum(e.event_type == "security.state_changed" for e in journal) == 0
        # Volumen acotado por ventanas, no por el atacante: 3 + 1 resumen de este tipo.
        assert sum(e.event_type == event_type for e in journal) == 4


@pytest.mark.parametrize(("event_type", "reason"), FLOOD_CASES, ids=FLOOD_IDS)
def test_flood_without_budget_is_bounded_by_windows(
    db: Path, spec: SimpleNamespace, event_type: str, reason: str
) -> None:
    """Sin presupuesto el volumen también queda acotado: N por ventana y un resumen."""
    clock = VirtualClock(T0)
    feed = Feed(spec)
    policy = RetentionPolicy(flood_individual_limit=5, flood_window_s=60)
    with _open(db, spec, 1, policy=policy, clock=clock) as store:
        per_window: list[list[GuardianEvent]] = []
        for _ in range(3):
            events = feed.flood(40, event_type, reason)
            assert _statuses(store.receive_many(events)) == [ACCEPTED] * 5 + [_aggregated()] * 35
            per_window.append(events)
            clock.advance(timedelta(seconds=60))
        store.process_inbox()
        _drain(store)
        journal = list(store.replay())
        assert sum(e.event_type == event_type for e in journal) == 3 * (5 + 1)
        summaries = [e for e in journal if "aggregate" in e.payload]
        assert [s.payload["aggregate"]["count"] for s in summaries] == [35, 35, 35]
        for i, (summary, events) in enumerate(zip(summaries, per_window, strict=True)):
            assert_summary(spec, summary, events[5:], window_started=T0 + i * 60 * SEC, window_s=60)


# ---------------------------------------------------------------------------
# L4: kill -9 a mitad de una ventana desbordada
# ---------------------------------------------------------------------------

_CHILD_FLOOD = r"""
import json
import os
import signal
import sys
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_contracts import parse_event
from guardian_domain.clock import VirtualClock

args = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
events = [parse_event(raw.encode("utf-8")) for raw in args["events"]]
kill_at = args["kill_at"]
stage = args["stage"]
current = {"i": -1}


def hook(where):
    if current["i"] == kill_at and where == stage:
        os.kill(os.getpid(), signal.SIGKILL)


clock = VirtualClock(datetime.fromisoformat(args["t0"]))
store = SqliteEventStore.open(
    Path(args["db"]), boot_id=UUID(args["boot"]), fault_hook=hook, clock=clock
)
for i, event in enumerate(events):
    current["i"] = i
    if stage == "between" and i == kill_at:
        os.kill(os.getpid(), signal.SIGKILL)
    receipt = store.receive(event)
    print(i, receipt.status.value, flush=True)
    clock.advance(timedelta(seconds=1))
print("not-killed", flush=True)
"""


def _run_child_and_kill(  # noqa: PLR0917 - datos del hijo
    tmp_path: Path,
    db: Path,
    spec: SimpleNamespace,
    events: list[GuardianEvent],
    kill_at: int,
    stage: str,
) -> list[str]:
    args = {
        "db": str(db),
        "boot": str(spec.boot_uuid(1)),
        "t0": T0.isoformat(),
        "events": [serialize_event(e).decode("utf-8") for e in events],
        "kill_at": kill_at,
        "stage": stage,
    }
    args_path = tmp_path / "child-args.json"
    args_path.write_text(json.dumps(args), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD_FLOOD, str(args_path)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == -signal.SIGKILL, (proc.returncode, proc.stderr)
    assert "not-killed" not in proc.stdout
    return [line.split()[1] for line in proc.stdout.splitlines() if line.strip()]


@pytest.mark.parametrize(
    ("event_type", "reason"), [FLOOD_CASES[3], FLOOD_CASES[6]], ids=["locked_out", "wire_cut"]
)
@pytest.mark.parametrize("kill_at", [21, 33, 57])
def test_kill_9_between_receipts_keeps_the_full_count(  # noqa: PLR0917 - parámetros de pytest
    tmp_path: Path, db: Path, spec: SimpleNamespace, event_type: str, reason: str, kill_at: int
) -> None:
    feed = Feed(spec)
    events = feed.flood(80, event_type, reason)
    acks = _run_child_and_kill(tmp_path, db, spec, events, kill_at, "between")
    assert acks == ["accepted"] * 20 + ["aggregated"] * (kill_at - 20)
    clock = VirtualClock(T0 + kill_at * SEC)
    with _open(db, spec, 2, clock=clock) as store:
        assert store.open_flood_windows() == []
        assert store.budget().aggregated == kill_at - 20
        _drain(store)
        summaries = _summaries(store)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], events[20:kill_at], window_started=T0, window_s=600)
        assert store.next_sequence(DEVICE) == kill_at
        assert store.boots() == [spec.boot_uuid(1), spec.boot_uuid(2)]


def test_kill_9_after_commit_counts_the_unacked_aggregate(
    tmp_path: Path, db: Path, spec: SimpleNamespace
) -> None:
    """Muere después del commit y antes del ACK: el agregado ya está contado; la fuente lo
    re-entrega y es `DUPLICATE`, sin inflar el conteo."""
    feed = Feed(spec)
    events = feed.flood(40, "identity.failed", "challenge_failed")
    kill_at = 30
    acks = _run_child_and_kill(tmp_path, db, spec, events, kill_at, "after_commit")
    assert acks == ["accepted"] * 20 + ["aggregated"] * 10
    with _open(db, spec, 2, clock=VirtualClock(T0 + 31 * SEC)) as store:
        assert store.receive(events[kill_at]).status == DUPLICATE
        _drain(store)
        summaries = _summaries(store)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], events[20:31], window_started=T0, window_s=600)


def test_kill_9_before_commit_does_not_count_the_aggregate(
    tmp_path: Path, db: Path, spec: SimpleNamespace
) -> None:
    """Muere antes del commit: ese evento no se confirmó ni se contó. Al arrancar, la
    ventana vigente se cierra con su resumen y deja su cuota (§5.5, ADV-0005-52): la
    re-entrega cae en la ventana nueva que la retoma y va `AGGREGATED`, no `ACCEPTED`."""
    feed = Feed(spec)
    events = feed.flood(40, "tamper.detected", "enclosure_open")
    kill_at = 30
    acks = _run_child_and_kill(tmp_path, db, spec, events, kill_at, "before_commit")
    assert acks == ["accepted"] * 20 + ["aggregated"] * 10
    with _open(db, spec, 2, clock=VirtualClock(T0 + 31 * SEC)) as store:
        assert store.next_sequence(DEVICE) == kill_at
        assert store.receive(events[kill_at]).status == _aggregated()
        assert _windows(store) == [("tamper.detected", "enclosure_open", T0, 20, 1)]
        _drain(store)
        summaries = _summaries(store)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], events[20:30], window_started=T0, window_s=600)


class SimulatedCrash(Exception):  # noqa: N818 (nombre del dominio de la simulación)
    pass


def test_store_dead_without_close_emits_the_full_count_on_open(
    db: Path, spec: SimpleNamespace
) -> None:
    """Variante en proceso: el `fault_hook` mata el store sin `close()` limpio."""
    feed = Feed(spec)
    events = feed.flood(30, "identity.failed", "unknown_credential")
    armed = {"on": False}

    def hook(stage: str) -> None:
        if armed["on"] and stage == "after_commit":
            raise SimulatedCrash(stage)

    store = _open(db, spec, 1, fault_hook=hook)
    store.receive_many(events[:25])
    armed["on"] = True
    with pytest.raises(SimulatedCrash):
        store.receive(events[25])
    with pytest.raises(StoreError):
        store.receive(events[26])
    with _open(db, spec, 2) as fresh:
        assert fresh.open_flood_windows() == []
        _drain(fresh)
        summaries = _summaries(fresh)
        assert len(summaries) == 1
        assert_summary(spec, summaries[0], events[20:26], window_started=T0, window_s=600)


# ---------------------------------------------------------------------------
# Integridad: una vuelta atrás que pierde un AGGREGATED se detecta
# ---------------------------------------------------------------------------


def _base_files(db: Path) -> list[Path]:
    return [p for p in (db, Path(f"{db}-wal"), Path(f"{db}-shm")) if p.exists()]


def test_old_database_that_loses_an_aggregate_is_a_rollback(
    db: Path, spec: SimpleNamespace, tmp_path: Path
) -> None:
    """§5.4: el total de agregados entra en `received` de la marca de agua."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    policy = RetentionPolicy(
        total_bytes=size(fill) + 10_000, p0_reserve_bytes=10_000, critical_reserve_bytes=0
    )
    flood = feed.flood(1, "identity.failed", "bad_pin")[0]
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(fill).status == ACCEPTED
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    saved = {p.name: shutil.copy2(p, snapshot / p.name) for p in _base_files(db)}
    with _open(db, spec, 2, policy=policy) as store:
        # Sin espacio general: va AGGREGATED y no cambia ninguna fila de eventos.
        assert store.receive(flood).status == _aggregated()
    for p in _base_files(db):
        p.unlink()
    for name, copy in saved.items():
        shutil.copy2(copy, db.parent / name)
    with _open(db, spec, 3, policy=policy) as store:
        assert store.p0_conflicts().rolled_back is True
        with pytest.raises(JournalCorrupted):
            list(store.replay())
