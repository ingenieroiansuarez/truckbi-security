"""Especificación del cliente de sincronización del edge (`guardian_edge.sync`).

Fuente: SPRINT-04-PLAN §4.3 y §4.6 ("Spec del cliente", L4, INV-05), PROTOCOLO_EVENTOS §3
(puntos 3 a 5: backoff exponencial con jitter, ACK por evento, `unsupported_version` no se
pierde, `invalid` nunca se reintenta en bucle) y ADR-0018 (un 401 por reloj desfasado se
reporta en la salud como `sync_unauthorized`).

API que se espera (los nombres que el plan no fija están marcados con su ambigüedad):

- `guardian_edge.sync.SyncPolicy(base_backoff_s=1, max_backoff_s=900, batch_limit=500,
  max_batch_bytes=1_048_576)`, con límites duros que dan `ValueError` (AMBIGÜEDAD S4A-08).
- `guardian_edge.sync.SyncClient(store, transport, policy, rng)` y
  `run_once(now) -> SyncResult`, con `now` un `datetime` UTC.
- `SyncResult` con `sent` (los `event_id` enviados, en orden), `acks` (los `Ack` recibidos),
  `next_attempt_at` (`datetime`), `sync_unauthorized` (`bool`) y `protocol_error` (`bool`)
  (AMBIGÜEDAD S4A-09: el plan nombra solo `next_attempt_at` y `sync_unauthorized`).
- El transporte es un objeto con `send_batch(events: Sequence[bytes]) -> BatchResponse`, que
  lanza `guardian_adapters.cloud.TransportError` ante un timeout o un error de red. Los tipos
  `BatchResponse(status, acks, retry_after_s)` y `Ack(event_id, status, code, reason)` son de
  `guardian_adapters.cloud` (AMBIGÜEDAD S4A-01 y S4A-10).
- `rng` es un `random.Random`; la espera del intento n es `uniform(0, min(max, base·2^n))`
  con n = fallas consecutivas - 1 (AMBIGÜEDAD S4A-07).
- `run_once(now)` con `now < next_attempt_at` no envía nada (AMBIGÜEDAD S4A-11).

El transporte de este archivo es un doble escrito aquí, no el doble oficial: guarda una copia
por `event_id` y responde `accepted` o `duplicate` como la nube (INV-05), o lo que diga su
guion.

Cubre: límites de la política, un envío por `run_once`, lotes acotados, mapeo de cada ACK,
respuesta parcial y ACK ajenos, 429 con `Retry-After`, 5xx, timeout y error de red con
backoff y jitter deterministas, 401 y 403 sin bucle cerrado, 400 y 413 que no marcan nada,
reinicio y kill -9 entre el envío y `mark_synced` sin pérdida ni duplicado.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import json
import random
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from guardian_adapters import cloud, sqlite_store
from guardian_contracts import serialize_event
from guardian_edge import sync

pytestmark = pytest.mark.spec

SqliteEventStore = sqlite_store.SqliteEventStore
SyncClient = sync.SyncClient
SyncPolicy = sync.SyncPolicy
Ack = cloud.Ack
BatchResponse = cloud.BatchResponse
TransportError = cloud.TransportError

NOW = datetime(2026, 1, 1, tzinfo=UTC)
MIB = 1_048_576
TOLERANCE = timedelta(milliseconds=1)


# ---------------------------------------------------------------------------
# Doble de transporte
# ---------------------------------------------------------------------------


def _eid(raw: bytes) -> UUID:
    return UUID(json.loads(raw)["event_id"])


Step = Callable[["FakeCloud", Sequence[bytes]], BatchResponse]


class FakeCloud:
    """Guarda una copia por `event_id`. Sin guion, responde 200 con un ACK por evento."""

    def __init__(self) -> None:
        self.stored: dict[UUID, bytes] = {}
        self.copies: dict[UUID, int] = {}
        self.sends: list[list[bytes]] = []
        self.script: list[Step] = []

    def store_batch(self, events: Sequence[bytes]) -> list[Ack]:
        acks = []
        for raw in events:
            event_id = _eid(raw)
            if event_id in self.stored:
                acks.append(Ack(event_id=event_id, status="duplicate", code=None, reason=None))
            else:
                self.stored[event_id] = raw
                self.copies[event_id] = 1
                acks.append(Ack(event_id=event_id, status="accepted", code=None, reason=None))
        return acks

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        events = list(events)
        self.sends.append(events)
        if self.script:
            return self.script.pop(0)(self, events)
        return ok(self, events)


def ok(c: FakeCloud, events: Sequence[bytes]) -> BatchResponse:
    return BatchResponse(status=200, acks=tuple(c.store_batch(events)), retry_after_s=None)


def status(code: int, retry_after: float | None = None) -> Step:
    def step(_c: FakeCloud, _events: Sequence[bytes]) -> BatchResponse:
        return BatchResponse(status=code, acks=(), retry_after_s=retry_after)

    return step


def network_error(_c: FakeCloud, _events: Sequence[bytes]) -> BatchResponse:
    raise TransportError("sin red")


def lost_response(c: FakeCloud, events: Sequence[bytes]) -> BatchResponse:
    """La nube guardó el lote, pero la respuesta no llegó al edge (timeout)."""
    c.store_batch(events)
    raise TransportError("timeout")


def acks_with(make: Callable[[Sequence[bytes]], Sequence[Ack]]) -> Step:
    def step(_c: FakeCloud, events: Sequence[bytes]) -> BatchResponse:
        return BatchResponse(status=200, acks=tuple(make(events)), retry_after_s=None)

    return step


def ack(raw: bytes, status_: str, code: str | None = None, reason: str | None = None) -> Ack:
    return Ack(event_id=_eid(raw), status=status_, code=code, reason=reason)


class ScriptedRandom(random.Random):
    """`random()` fijo: `uniform(0, b)` devuelve `fraction · b`."""

    def __init__(self, fraction: float) -> None:
        super().__init__(0)
        self.fraction = fraction

    def random(self) -> float:
        return self.fraction


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


@pytest.fixture
def store(db: Path, spec: SimpleNamespace) -> Iterator[Any]:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as opened:
        yield opened


def _deliver(store: Any, events: list[Any]) -> None:
    store.receive_many(events)
    while store.process_inbox():
        pass


def _events(spec: SimpleNamespace, count: int, start: int = 0) -> list[Any]:
    return [spec.journal_event(n) for n in range(start, start + count)]


def _client(
    store: Any,
    transport: Any,
    *,
    rng: random.Random | None = None,
    **policy: Any,
) -> Any:
    return SyncClient(store, transport, SyncPolicy(**policy), rng or random.Random(1234))  # noqa: S311 - rng determinista (§4.3)


def _state(store: Any) -> tuple[int, int, int, int]:
    s = store.outbox_state()
    return (s.pending, s.synced, s.held_invalid, s.held_version)


def _close(a: datetime, b: datetime) -> bool:
    return abs(a - b) <= TOLERANCE


# ---------------------------------------------------------------------------
# Política
# ---------------------------------------------------------------------------


def test_policy_defaults() -> None:
    policy = SyncPolicy()
    assert policy.base_backoff_s == 1
    assert policy.max_backoff_s == 900
    assert policy.batch_limit == 500
    assert policy.max_batch_bytes == MIB


@pytest.mark.parametrize(
    "bad",
    [
        {"batch_limit": 501},
        {"batch_limit": 0},
        {"max_batch_bytes": MIB + 1},
        {"max_batch_bytes": 0},
        {"base_backoff_s": 0},
        {"max_backoff_s": 901},
        {"base_backoff_s": 10, "max_backoff_s": 5},
    ],
)
def test_policy_hard_limits(bad: dict[str, Any]) -> None:
    """§4.3: "`SyncPolicy`, con límites duros". AMBIGÜEDAD S4A-08: se lee que 900 s es el
    techo del backoff y que un valor fuera de rango es `ValueError`, nunca un recorte
    silencioso (ADR-0010 regla 7: límites duros del edge)."""
    with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
        SyncPolicy(**bad)


# ---------------------------------------------------------------------------
# Envío y ACK por evento
# ---------------------------------------------------------------------------


def test_empty_outbox_sends_nothing(store: Any) -> None:
    fake = FakeCloud()
    result = _client(store, fake).run_once(NOW)
    assert fake.sends == []
    assert tuple(result.sent) == ()
    assert result.next_attempt_at >= NOW


def test_run_once_sends_one_batch_with_the_stored_bytes(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 3)
    _deliver(store, events)
    fake = FakeCloud()
    result = _client(store, fake).run_once(NOW)
    assert fake.sends == [[serialize_event(e) for e in events]]
    assert list(result.sent) == [e.event_id for e in events]
    assert [a.status for a in result.acks] == ["accepted"] * 3
    assert _state(store) == (0, 3, 0, 0)
    assert result.sync_unauthorized is False
    assert result.protocol_error is False


def test_run_once_makes_at_most_one_send(store: Any, spec: SimpleNamespace) -> None:
    _deliver(store, _events(spec, 7))
    fake = FakeCloud()
    client = _client(store, fake, batch_limit=3)
    result = client.run_once(NOW)
    assert len(fake.sends) == 1
    assert len(fake.sends[0]) == 3
    assert _state(store) == (4, 3, 0, 0)
    # Queda trabajo: conviene volver ya.
    assert result.next_attempt_at <= NOW
    client.run_once(NOW)
    client.run_once(NOW)
    assert [len(s) for s in fake.sends] == [3, 3, 1]
    assert _state(store) == (0, 7, 0, 0)


def test_batches_respect_max_batch_bytes(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 5)
    _deliver(store, events)
    size = len(serialize_event(events[0]))
    fake = FakeCloud()
    _client(store, fake, max_batch_bytes=2 * size + size // 2).run_once(NOW)
    assert fake.sends == [[serialize_event(e) for e in events[:2]]]


def test_duplicate_ack_counts_as_synced(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 2)
    _deliver(store, events)
    fake = FakeCloud()
    fake.stored[events[0].event_id] = serialize_event(events[0])
    result = _client(store, fake).run_once(NOW)
    assert [a.status for a in result.acks] == ["duplicate", "accepted"]
    assert _state(store) == (0, 2, 0, 0)


def test_rejected_acks_hold_by_code(db: Path, store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 3)
    _deliver(store, events)
    fake = FakeCloud()
    fake.script.append(
        acks_with(
            lambda raws: [
                ack(raws[0], "accepted"),
                ack(raws[1], "rejected", "invalid", "bbox_inverted"),
                ack(raws[2], "rejected", "unsupported_version", "schema"),
            ]
        )
    )
    result = _client(store, fake).run_once(NOW)
    assert result.protocol_error is False
    assert _state(store) == (0, 1, 1, 1)
    assert store.outbox_batch() == []
    # El motivo de la nube queda con el evento retenido para la revisión humana.
    import sqlite3

    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        reasons = dict(con.execute("SELECT event_id, reason FROM outbox WHERE state != 'synced'"))
    finally:
        con.close()
    assert reasons[str(events[1].event_id)] == "bbox_inverted"


def test_held_invalid_is_not_sent_again(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 2)
    _deliver(store, events)
    fake = FakeCloud()
    fake.script.append(
        acks_with(lambda raws: [ack(raws[0], "rejected", "invalid", "x"), ack(raws[1], "accepted")])
    )
    client = _client(store, fake)
    client.run_once(NOW)
    later = NOW + timedelta(hours=1)
    client.run_once(later)
    assert len(fake.sends) == 1
    new = spec.journal_event(2)
    _deliver(store, [new])
    client.run_once(later + timedelta(hours=1))
    assert fake.sends[-1] == [serialize_event(new)]


def test_event_without_ack_stays_pending_and_is_a_protocol_error(
    store: Any, spec: SimpleNamespace
) -> None:
    events = _events(spec, 3)
    _deliver(store, events)
    fake = FakeCloud()
    fake.script.append(
        acks_with(lambda raws: [ack(raws[0], "accepted"), ack(raws[2], "duplicate")])
    )
    result = _client(store, fake).run_once(NOW)
    assert result.protocol_error is True
    assert _state(store) == (1, 2, 0, 0)
    assert [i.event_id for i in store.outbox_batch()] == [events[1].event_id]


def test_ack_for_an_event_outside_the_batch_is_ignored(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S4A-12: un ACK de un `event_id` que no se envió en ese lote no marca nada
    (una nube defectuosa o falsa no puede dar por sincronizado lo que nunca recibió)."""
    events = _events(spec, 4)
    _deliver(store, events)
    outside = serialize_event(events[3])
    fake = FakeCloud()
    fake.script.append(
        acks_with(lambda raws: [*(ack(r, "accepted") for r in raws), ack(outside, "accepted")])
    )
    result = _client(store, fake, batch_limit=3).run_once(NOW)
    assert len(fake.sends[0]) == 3
    assert result.protocol_error is True
    assert [i.event_id for i in store.outbox_batch()] == [events[3].event_id]


def test_unknown_ack_status_leaves_the_event_pending(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S4A-12: un estado fuera de `accepted`, `duplicate` y `rejected`, o un
    `rejected` con un código desconocido, no cuenta como ACK."""
    events = _events(spec, 3)
    _deliver(store, events)
    fake = FakeCloud()
    fake.script.append(
        acks_with(
            lambda raws: [
                ack(raws[0], "accepted"),
                ack(raws[1], "stored"),
                ack(raws[2], "rejected", "later", "x"),
            ]
        )
    )
    result = _client(store, fake).run_once(NOW)
    assert result.protocol_error is True
    assert _state(store) == (2, 1, 0, 0)


# ---------------------------------------------------------------------------
# Respuestas que no son 200
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("retry_after", "expected"), [(30, 30), (0.5, 0.5), (5000, 900)])
def test_429_respects_retry_after_capped(
    store: Any, spec: SimpleNamespace, retry_after: float, expected: float
) -> None:
    _deliver(store, _events(spec, 2))
    fake = FakeCloud()
    fake.script.append(status(429, retry_after))
    result = _client(store, fake).run_once(NOW)
    assert _state(store) == (2, 0, 0, 0)
    assert _close(result.next_attempt_at, NOW + timedelta(seconds=expected))


def _failures(step: Step, count: int) -> list[Step]:
    return [step] * count


@pytest.mark.parametrize(
    "failure",
    [status(500), status(502), status(503), status(599), network_error, lost_response],
    ids=["500", "502", "503", "599", "network", "timeout"],
)
def test_server_and_network_errors_back_off_with_full_jitter(
    store: Any, spec: SimpleNamespace, failure: Step
) -> None:
    """§4.3: el intento n espera `uniform(0, min(max, base·2^n))`, con el `rng` inyectado.
    Se compara con una copia del mismo `random.Random`: el resultado es el mismo si el
    cliente usa `uniform(0, b)` o `random() · b`."""
    _deliver(store, _events(spec, 2))
    fake = FakeCloud()
    fake.script.extend(_failures(failure, 14))
    seed = 99
    client = _client(store, fake, rng=random.Random(seed))  # noqa: S311 - rng determinista
    oracle = random.Random(seed)  # noqa: S311 - oráculo del rng
    now = NOW
    for k in range(14):
        result = client.run_once(now)
        cap = min(900, 1 * 2**k)
        wait = oracle.uniform(0, cap)
        assert _close(result.next_attempt_at, now + timedelta(seconds=wait)), k
        now = result.next_attempt_at
    assert len(fake.sends) == 14
    pending = _state(store)[0]
    assert pending == 2


def test_backoff_bound_grows_and_caps_at_max(store: Any, spec: SimpleNamespace) -> None:
    _deliver(store, _events(spec, 1))
    fake = FakeCloud()
    fake.script.extend(_failures(status(500), 13))
    client = _client(store, fake, rng=ScriptedRandom(1.0))
    now = NOW
    waits = []
    for _ in range(13):
        result = client.run_once(now)
        waits.append((result.next_attempt_at - now).total_seconds())
        now = result.next_attempt_at
    assert waits == pytest.approx([1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 900, 900, 900], abs=1e-3)


def test_backoff_resets_after_a_success(store: Any, spec: SimpleNamespace) -> None:
    _deliver(store, _events(spec, 3))
    fake = FakeCloud()
    fake.script.extend([status(500), status(500), status(500)])
    client = _client(store, fake, rng=ScriptedRandom(1.0), batch_limit=1)
    now = NOW
    for _ in range(3):
        now = client.run_once(now).next_attempt_at
    client.run_once(now)  # éxito
    fake.script.append(status(500))
    result = client.run_once(now)
    assert _close(result.next_attempt_at, now + timedelta(seconds=1))


def test_run_once_before_next_attempt_sends_nothing(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S4A-11: el cliente respeta su propio `next_attempt_at`; así una llamada
    apurada nunca produce un bucle cerrado contra la nube."""
    _deliver(store, _events(spec, 1))
    fake = FakeCloud()
    fake.script.append(status(500))
    client = _client(store, fake, rng=ScriptedRandom(0.5))
    first = client.run_once(NOW)
    assert first.next_attempt_at > NOW
    early = client.run_once(NOW + (first.next_attempt_at - NOW) / 2)
    assert len(fake.sends) == 1
    assert tuple(early.sent) == ()
    assert _close(early.next_attempt_at, first.next_attempt_at)
    client.run_once(first.next_attempt_at)
    assert len(fake.sends) == 2
    assert _state(store) == (0, 1, 0, 0)


@pytest.mark.parametrize("code", [401, 403])
def test_unauthorized_waits_max_backoff_and_reports_health(
    store: Any, spec: SimpleNamespace, code: int
) -> None:
    """§4.3: 401 y 403 no se reintentan hasta `max_backoff_s`, se reportan como
    `sync_unauthorized` y nunca en bucle cerrado (ADR-0018: reloj desfasado)."""
    _deliver(store, _events(spec, 2))
    fake = FakeCloud()
    fake.script.extend([status(code), status(code)])
    client = _client(store, fake, rng=ScriptedRandom(0.0))
    result = client.run_once(NOW)
    assert result.sync_unauthorized is True
    assert result.next_attempt_at >= NOW + timedelta(seconds=900)
    assert _state(store) == (2, 0, 0, 0)
    for seconds in (0, 1, 60, 899):
        client.run_once(NOW + timedelta(seconds=seconds))
    assert len(fake.sends) == 1
    again = client.run_once(result.next_attempt_at)
    assert len(fake.sends) == 2
    assert again.sync_unauthorized is True
    assert again.next_attempt_at >= result.next_attempt_at + timedelta(seconds=900)
    fixed = client.run_once(again.next_attempt_at)
    assert fixed.sync_unauthorized is False
    assert _state(store) == (0, 2, 0, 0)


@pytest.mark.parametrize("code", [400, 413])
def test_whole_batch_rejection_marks_nothing(store: Any, spec: SimpleNamespace, code: int) -> None:
    _deliver(store, _events(spec, 3))
    fake = FakeCloud()
    fake.script.append(status(code))
    result = _client(store, fake, rng=ScriptedRandom(0.5)).run_once(NOW)
    assert _state(store) == (3, 0, 0, 0)
    assert result.next_attempt_at > NOW


def test_error_responses_never_mark_even_with_acks(store: Any, spec: SimpleNamespace) -> None:
    """Un cuerpo de ACK en una respuesta que no es 200 no cuenta: solo un 200 confirma."""
    events = _events(spec, 2)
    _deliver(store, events)
    raws = [serialize_event(e) for e in events]
    fake = FakeCloud()

    def step(_c: FakeCloud, _events: Sequence[bytes]) -> BatchResponse:
        return BatchResponse(
            status=500, acks=tuple(ack(r, "accepted") for r in raws), retry_after_s=None
        )

    fake.script.append(step)
    _client(store, fake).run_once(NOW)
    assert _state(store) == (2, 0, 0, 0)


# ---------------------------------------------------------------------------
# Reinicio sin pérdida ni duplicado (INV-05)
# ---------------------------------------------------------------------------


def test_lost_response_is_resent_and_answered_duplicate(store: Any, spec: SimpleNamespace) -> None:
    events = _events(spec, 3)
    _deliver(store, events)
    fake = FakeCloud()
    fake.script.append(lost_response)
    client = _client(store, fake, rng=ScriptedRandom(0.0))
    first = client.run_once(NOW)
    assert _state(store) == (3, 0, 0, 0)
    second = client.run_once(first.next_attempt_at)
    assert [a.status for a in second.acks] == ["duplicate"] * 3
    assert _state(store) == (0, 3, 0, 0)
    assert sorted(fake.stored) == sorted(e.event_id for e in events)
    assert set(fake.copies.values()) == {1}


def test_new_client_after_restart_resends_pending(db: Path, spec: SimpleNamespace) -> None:
    """§4.3: "el cliente no guarda estado fuera del store"."""
    events = _events(spec, 5)
    fake = FakeCloud()
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as store:
        _deliver(store, events)
        fake.script.append(lost_response)
        _client(store, fake, batch_limit=2).run_once(NOW)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as again:
        client = _client(again, fake, batch_limit=2)
        now = NOW
        while again.outbox_state().pending:
            now = client.run_once(now).next_attempt_at
        assert _state(again) == (0, 5, 0, 0)
    assert sorted(fake.stored) == sorted(e.event_id for e in events)
    assert fake.sends[1][:2] == fake.sends[0]


_CHILD_SYNC = r"""
import json
import os
import signal
import sys
from datetime import datetime
from pathlib import Path
from uuid import UUID

from guardian_adapters.cloud import BatchResponse
from guardian_adapters.sqlite_store import SqliteEventStore
from guardian_edge.sync import SyncClient, SyncPolicy
import random

args = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
cloud_log = Path(args["cloud_log"])


class DyingCloud:
    sends = 0

    def send_batch(self, events):
        with cloud_log.open("ab") as f:
            for raw in events:
                f.write(raw + b"\n")
            f.flush()
            os.fsync(f.fileno())
        DyingCloud.sends += 1
        if DyingCloud.sends == args["die_on_send"]:
            os.kill(os.getpid(), signal.SIGKILL)
        from guardian_adapters.cloud import Ack
        acks = tuple(
            Ack(event_id=UUID(json.loads(r)["event_id"]), status="accepted", code=None, reason=None)
            for r in events
        )
        return BatchResponse(status=200, acks=acks, retry_after_s=None)


store = SqliteEventStore.open(Path(args["db"]), boot_id=UUID(args["boot"]))
client = SyncClient(store, DyingCloud(), SyncPolicy(batch_limit=args["batch"]), random.Random(1))
now = datetime.fromisoformat(args["now"])
for _ in range(1000):
    now = client.run_once(now).next_attempt_at
print("not-killed", flush=True)
"""


@pytest.mark.parametrize("die_on_send", [1, 2, 3])
def test_kill_9_between_send_and_mark_synced_loses_and_duplicates_nothing(
    tmp_path: Path, db: Path, spec: SimpleNamespace, die_on_send: int
) -> None:
    """§4.6 L4 y §4.3 "Reinicio": un kill -9 después de que la nube guardó el lote y antes
    de `mark_synced` deja el lote `pending`; al volver, la nube responde `duplicate`."""
    events = _events(spec, 10)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as store:
        _deliver(store, events)
    cloud_log = tmp_path / "cloud.log"
    args = {
        "db": str(db),
        "boot": str(spec.boot_uuid(2)),
        "cloud_log": str(cloud_log),
        "die_on_send": die_on_send,
        "batch": 3,
        "now": NOW.isoformat(),
    }
    args_path = tmp_path / "child-args.json"
    args_path.write_text(json.dumps(args), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD_SYNC, str(args_path)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == -signal.SIGKILL, (proc.returncode, proc.stderr)
    fake = FakeCloud()
    fake.store_batch([line for line in cloud_log.read_bytes().split(b"\n") if line])
    assert len(fake.stored) == 3 * die_on_send
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(3)) as again:
        assert again.outbox_state().pending == 10 - 3 * (die_on_send - 1)
        client = _client(again, fake, batch_limit=3)
        now = NOW
        first = client.run_once(now)
        assert [a.status for a in first.acks] == ["duplicate"] * 3
        now = first.next_attempt_at
        while again.outbox_state().pending:
            now = client.run_once(now).next_attempt_at
        assert _state(again) == (0, 10, 0, 0)
    assert sorted(fake.stored) == sorted(e.event_id for e in events)
    assert set(fake.copies.values()) == {1}
