"""L1: reloj virtual y formato UTC (autor). Los tests de especificación están en tests/spec/."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from guardian_domain.clock import Scheduled, VirtualClock, format_utc

T0 = datetime(2026, 1, 1, tzinfo=UTC)
UTC_PATTERN = re.compile(
    r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(\.[0-9]{1,6})?Z$"
)


def test_start_must_be_aware_utc() -> None:
    with pytest.raises(ValueError, match="zona"):
        VirtualClock(datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="UTC"):
        VirtualClock(datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=-5))))
    with pytest.raises(TypeError):
        VirtualClock("2026-01-01")  # type: ignore[arg-type]


def test_other_zone_with_zero_offset_is_normalized_to_utc() -> None:
    clock: VirtualClock[str] = VirtualClock(datetime(2026, 1, 1, tzinfo=timezone(timedelta(0))))
    assert clock.now().tzinfo is UTC
    assert clock.now() == T0


def test_now_does_not_move_by_itself() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    assert clock.now() == T0
    assert clock.now() == T0
    assert clock.pending() == 0


def test_advance_delivers_in_time_order_and_ties_fifo() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    o_b = clock.schedule_at(T0 + timedelta(seconds=2), "b")
    o_a = clock.schedule_at(T0 + timedelta(seconds=1), "a")
    o_c = clock.schedule_at(T0 + timedelta(seconds=2), "c")
    late = clock.schedule_at(T0 + timedelta(seconds=9), "late")
    assert [o_b, o_a, o_c, late] == [0, 1, 2, 3]
    due = clock.advance(timedelta(seconds=2))
    assert [d.item for d in due] == ["a", "b", "c"]
    assert [d.order for d in due] == [1, 0, 2]
    assert due[0] == Scheduled(T0 + timedelta(seconds=1), 1, "a")
    assert clock.now() == T0 + timedelta(seconds=2)
    assert clock.pending() == 1


def test_advance_zero_delivers_items_at_now() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0, "now")
    assert [d.item for d in clock.advance(timedelta(0))] == ["now"]
    assert clock.now() == T0


def test_advance_rejects_negative_and_wrong_type() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    with pytest.raises(ValueError, match="retrocede"):
        clock.advance(timedelta(microseconds=-1))
    with pytest.raises(TypeError):
        clock.advance(5)  # type: ignore[arg-type]
    assert clock.now() == T0


def test_advance_overflow_is_value_error_and_keeps_state() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    with pytest.raises(ValueError, match="rango"):
        clock.advance(timedelta.max)
    assert clock.now() == T0


def test_advance_to_rules() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + timedelta(seconds=5), "x")
    assert clock.advance_to(T0 + timedelta(seconds=4)) == []
    assert clock.now() == T0 + timedelta(seconds=4)
    with pytest.raises(ValueError, match="retrocede"):
        clock.advance_to(T0)
    with pytest.raises(ValueError, match="zona"):
        clock.advance_to(datetime(2027, 1, 1))
    assert [d.item for d in clock.advance_to(T0 + timedelta(seconds=5))] == ["x"]


def test_schedule_in_past_or_naive_is_rejected() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.advance(timedelta(seconds=10))
    with pytest.raises(ValueError, match="pasado"):
        clock.schedule_at(T0, "old")
    with pytest.raises(ValueError, match="zona"):
        clock.schedule_at(datetime(2030, 1, 1), "naive")
    assert clock.pending() == 0


def test_step() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    assert clock.step() is None
    assert clock.now() == T0
    clock.schedule_at(T0 + timedelta(seconds=3), "b")
    clock.schedule_at(T0 + timedelta(seconds=1), "a")
    first = clock.step()
    assert first is not None
    assert first.item == "a"
    assert clock.now() == T0 + timedelta(seconds=1)
    second = clock.step()
    assert second is not None
    assert second.item == "b"
    assert clock.now() == T0 + timedelta(seconds=3)
    assert clock.step() is None
    assert clock.now() == T0 + timedelta(seconds=3)


@given(st.lists(st.integers(min_value=0, max_value=10**9), max_size=50))
def test_property_total_order(offsets: list[int]) -> None:
    clock: VirtualClock[int] = VirtualClock(T0)
    for i, off in enumerate(offsets):
        clock.schedule_at(T0 + timedelta(microseconds=off), i)
    due = clock.advance(timedelta(microseconds=10**9))
    keys = [(d.at, d.order) for d in due]
    assert keys == sorted(keys)
    assert sorted(d.item for d in due) == list(range(len(offsets)))
    assert clock.pending() == 0


def test_format_utc() -> None:
    assert format_utc(T0) == "2026-01-01T00:00:00Z"
    assert format_utc(T0 + timedelta(microseconds=5)) == "2026-01-01T00:00:00.000005Z"
    assert format_utc(datetime(2026, 1, 1, tzinfo=timezone(timedelta(0)))) == "2026-01-01T00:00:00Z"
    assert format_utc(datetime(5, 3, 4, 1, 2, 3, tzinfo=UTC)) == "0005-03-04T01:02:03Z"
    with pytest.raises(ValueError, match="zona"):
        format_utc(datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="UTC"):
        format_utc(datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=1))))


@given(st.datetimes(min_value=datetime(1, 1, 1), max_value=datetime(9999, 12, 31)))
def test_property_format_matches_schema_pattern(naive: datetime) -> None:
    text = format_utc(naive.replace(tzinfo=UTC))
    assert UTC_PATTERN.match(text)
    assert datetime.fromisoformat(text) == naive.replace(tzinfo=UTC)
