"""L1 (autor): `guardian_edge.sync`, los bordes que los specs no tocan."""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest

from guardian_adapters.cloud import Ack, BatchResponse, RouteDenied
from guardian_adapters.sqlite_store import JournalCorrupted, OutboxItem, StoreError
from guardian_edge.sync import SyncClient, SyncPolicy

NOW = datetime(2026, 1, 1, tzinfo=UTC)
IDS = [UUID(int=n) for n in range(1, 4)]


class Store:
    def __init__(self, ids: Sequence[UUID]) -> None:
        self.items = [OutboxItem(n, i, b"{}") for n, i in enumerate(ids, 1)]
        self.synced: list[list[UUID]] = []
        self.held: list[tuple[UUID, str, str]] = []

    def outbox_batch(self, limit: int = 500, max_bytes: int = 1) -> list[OutboxItem]:
        del max_bytes
        return self.items[:limit]

    def mark_synced(self, event_ids: Sequence[UUID]) -> None:
        self.synced.append(list(event_ids))

    def hold(self, event_id: UUID, reason: str, code: str) -> None:
        self.held.append((event_id, reason, code))


class Cloud:
    def __init__(self, *responses: BatchResponse) -> None:
        self.responses = list(responses)

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        del events
        return self.responses.pop(0)


def _client(store: Any, cloud: Any) -> SyncClient:
    return SyncClient(store, cloud, SyncPolicy(), random.Random(1))  # noqa: S311 - determinista


def test_all_rejected_marks_nothing_synced_and_reason_falls_back_to_code() -> None:
    store = Store(IDS[:2])
    acks = (
        Ack(IDS[0], "rejected", "invalid", None),
        Ack(IDS[1], "rejected", "unsupported_version"),
    )
    result = _client(store, Cloud(BatchResponse(200, acks))).run_once(NOW)
    assert store.synced == []
    assert store.held == [
        (IDS[0], "invalid", "invalid"),
        (IDS[1], "unsupported_version", "unsupported_version"),
    ]
    assert result.protocol_error is False
    assert result.next_attempt_at == NOW


def test_repeated_ack_is_a_protocol_error_and_marks_nothing_for_that_event() -> None:
    store = Store(IDS[:2])
    acks = (Ack(IDS[0], "accepted"), Ack(IDS[0], "rejected", "invalid"), Ack(IDS[1], "accepted"))
    result = _client(store, Cloud(BatchResponse(200, acks))).run_once(NOW)
    assert store.synced == [[IDS[1]]]
    assert store.held == []
    assert result.protocol_error is True
    assert result.next_attempt_at > NOW


def test_rejected_without_code_is_not_an_ack() -> None:
    store = Store(IDS[:1])
    result = _client(store, Cloud(BatchResponse(200, (Ack(IDS[0], "rejected"),)))).run_once(NOW)
    assert (store.synced, store.held, result.protocol_error) == ([], [], True)


def test_429_with_retry_after_zero_comes_back_now_without_resetting() -> None:
    store = Store(IDS[:1])
    cloud = Cloud(BatchResponse(429, retry_after_s=0), BatchResponse(500))
    client = SyncClient(store, cloud, SyncPolicy(), _Max())
    first = client.run_once(NOW)
    assert first.next_attempt_at == NOW
    # El 429 contó como falla: la siguiente espera es la del segundo intento (base·2).
    second = client.run_once(NOW)
    assert second.next_attempt_at == NOW + timedelta(seconds=2)


def test_early_call_keeps_reporting_unauthorized() -> None:
    store = Store(IDS[:1])
    client = _client(store, Cloud(BatchResponse(401)))
    first = client.run_once(NOW)
    early = client.run_once(NOW + timedelta(seconds=1))
    assert first.sync_unauthorized
    assert early.sync_unauthorized
    assert early.sent == ()


def test_backoff_exponent_is_bounded() -> None:
    store = Store(IDS[:1])
    cloud = Cloud(*[BatchResponse(500)] * 80)
    client = SyncClient(store, cloud, SyncPolicy(), _Max())
    now = NOW
    for _ in range(80):
        now = client.run_once(now).next_attempt_at
    assert client.run_once(now - timedelta(seconds=1)).next_attempt_at == now


@pytest.mark.parametrize(
    "bad", [{"base_backoff_s": -1}, {"max_backoff_s": 0.5, "base_backoff_s": 1}]
)
def test_policy_rejects_inverted_or_negative_backoff(bad: dict[str, float]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - el mensaje no es parte del contrato
        SyncPolicy(**bad)


class _Max(random.Random):
    def random(self) -> float:
        return 1.0


# ---------------------------------------------------------------- ADV-0013-03 y 57


class _CorruptStore(Store):
    def __init__(self) -> None:
        super().__init__(IDS)
        self.calls = 0

    def outbox_batch(self, limit: int = 500, max_bytes: int = 1) -> list[OutboxItem]:
        self.calls += 1
        if self.calls == 1:
            raise JournalCorrupted("fila dañada")
        return super().outbox_batch(limit, max_bytes)


def test_a_corrupt_row_backs_off_and_the_next_attempt_sends_the_rest() -> None:
    store = _CorruptStore()
    acks = tuple(Ack(i, "accepted") for i in IDS)
    client = _client(store, Cloud(BatchResponse(200, acks)))
    first = client.run_once(NOW)
    assert first.sent == ()
    assert first.next_attempt_at > NOW
    second = client.run_once(first.next_attempt_at)
    assert second.sent == tuple(IDS)
    assert store.synced == [IDS]


class _DeniedCloud:
    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        del events
        raise RouteDenied("lista negativa")


def test_a_denied_route_waits_the_maximum_and_reports_it_until_a_success() -> None:
    store = Store(IDS)
    client = _client(store, _DeniedCloud())
    result = client.run_once(NOW)
    assert result.route_denied
    assert result.next_attempt_at == NOW + timedelta(seconds=SyncPolicy().max_backoff_s)
    assert client.run_once(NOW).route_denied  # mientras espera lo sigue diciendo
    assert store.synced == []
    client._transport = Cloud(BatchResponse(200, tuple(Ack(i, "accepted") for i in IDS)))
    assert not client.run_once(result.next_attempt_at).route_denied


def test_a_wait_longer_than_the_maximum_is_not_honoured() -> None:
    """Si el reloj vuelve atrás, la espera calculada con la hora vieja no vale (ADV-0013-05)."""
    store = Store(IDS)
    client = _client(store, Cloud(BatchResponse(401), BatchResponse(401)))
    client.run_once(NOW + timedelta(days=365))
    assert client.run_once(NOW).sent == tuple(IDS)


class _BrokenStore(Store):
    def outbox_batch(self, limit: int = 500, max_bytes: int = 1) -> list[OutboxItem]:
        del limit, max_bytes
        raise StoreError("base cerrada")


def test_another_store_error_backs_off_and_counts_as_a_failure() -> None:
    client = _client(_BrokenStore(IDS), Cloud())
    first = client.run_once(NOW)
    assert first.sent == ()
    assert first.next_attempt_at >= NOW
    assert client._failures == 1
