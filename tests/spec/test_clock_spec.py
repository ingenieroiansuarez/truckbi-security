"""Especificación de `guardian_domain.clock` (SPRINT-01-PLAN §4.1).

Cubre: construcción en UTC, avance, `advance_to`, agenda, orden por `at` con
empates FIFO, el reloj nunca retrocede, `step`/`pending`, `Scheduled` inmutable y
`format_utc` contra el patrón `utc` del schema de eventos. INV-04 (determinismo):
el reloj no depende del reloj de pared y la misma serie de operaciones da la misma
entrega (test de propiedades con modelo de referencia).

Las ambigüedades se marcan con `AMBIGÜEDAD A-NN` (lista en la entrega del especificador).
"""

from __future__ import annotations

import itertools
import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from guardian_domain.clock import Clock, Scheduled, VirtualClock, format_utc

pytestmark = pytest.mark.spec

T0 = datetime(2026, 1, 1, tzinfo=UTC)
SEC = timedelta(seconds=1)
US = timedelta(microseconds=1)

_EVENT_SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "packages/contracts/schemas/guardian-event.v1.schema.json"
    ).read_text(encoding="utf-8")
)
_UTC_RE = re.compile(_EVENT_SCHEMA["$defs"]["utc"]["pattern"])


def utc_fullmatch(value: str) -> bool:
    """Patrón `utc` del schema con coincidencia completa (ECMA-262 no acepta `\\n` final)."""
    return _UTC_RE.fullmatch(value) is not None


def _zoneinfo(name: str) -> Any:
    zoneinfo = pytest.importorskip("zoneinfo")
    try:
        return zoneinfo.ZoneInfo(name)
    except zoneinfo.ZoneInfoNotFoundError:  # pragma: no cover - depende del sistema
        pytest.skip(f"base de zonas horarias sin {name}")


def _assert_utc_aware(dt: datetime) -> None:
    assert isinstance(dt, datetime)
    assert dt.tzinfo is not None
    assert dt.utcoffset() == timedelta(0)


def _triples(items: list[Scheduled[Any]]) -> list[tuple[datetime, int, Any]]:
    return [(s.at, s.order, s.item) for s in items]


# ---------------------------------------------------------------------------
# Construcción y now()
# ---------------------------------------------------------------------------


def test_now_returns_start_in_utc() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    assert clock.now() == T0
    _assert_utc_aware(clock.now())


def test_start_keeps_microsecond_resolution() -> None:
    start = datetime(2026, 1, 1, 0, 0, 0, 123456, tzinfo=UTC)
    assert VirtualClock(start).now() == start
    assert VirtualClock(start).now().microsecond == 123456


def test_now_does_not_follow_wall_clock() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    first = clock.now()
    for _ in range(1000):
        assert clock.now() == first


def test_virtual_clock_is_usable_as_clock_port() -> None:
    def read(port: Clock) -> datetime:
        return port.now()

    assert read(VirtualClock(T0)) == T0


def test_generic_subscription_works() -> None:
    clock = VirtualClock[int](T0)
    clock.schedule_at(T0, 7)
    assert [s.item for s in clock.advance(timedelta(0))] == [7]


def test_start_without_timezone_is_rejected() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - la API solo fija el tipo
        VirtualClock(datetime(2026, 1, 1))


@pytest.mark.parametrize(
    "offset",
    [
        timedelta(hours=-5),
        timedelta(hours=1),
        timedelta(minutes=1),
        timedelta(microseconds=1),
        timedelta(microseconds=-1),
    ],
    ids=["-05:00", "+01:00", "+00:01", "+1us", "-1us"],
)
def test_start_with_non_zero_offset_is_rejected(offset: timedelta) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        VirtualClock(datetime(2026, 1, 1, tzinfo=timezone(offset)))


def test_start_with_zero_offset_fixed_timezone_is_accepted() -> None:
    start = datetime(2026, 1, 1, tzinfo=timezone(timedelta(0)))
    clock: VirtualClock[str] = VirtualClock(start)
    assert clock.now() == start
    _assert_utc_aware(clock.now())


@pytest.mark.parametrize("name", ["UTC", "Etc/UTC"])
def test_start_with_utc_zoneinfo_is_accepted(name: str) -> None:
    start = datetime(2026, 1, 1, tzinfo=_zoneinfo(name))
    clock: VirtualClock[str] = VirtualClock(start)
    assert clock.now() == start
    _assert_utc_aware(clock.now())


def test_start_in_zone_with_offset_zero_only_in_winter_never_drifts_from_utc() -> None:
    """AMBIGÜEDAD A-01: "UTC (offset 0)". Europe/London en enero tiene offset 0 pero no es UTC.

    Se acepta cualquiera de las dos lecturas: rechazarla con ValueError, o aceptarla
    normalizando a UTC. Lo que no se acepta es que `now()` herede la zona y en verano
    devuelva offset +01:00 (dejaría de ser "siempre UTC").
    """
    start = datetime(2026, 1, 1, tzinfo=_zoneinfo("Europe/London"))
    try:
        clock: VirtualClock[str] = VirtualClock(start)
    except ValueError:
        return
    assert clock.now() == start
    clock.advance(timedelta(days=180))
    _assert_utc_aware(clock.now())
    assert clock.now() == T0 + timedelta(days=180)


# ---------------------------------------------------------------------------
# advance
# ---------------------------------------------------------------------------


def test_advance_moves_clock_by_exact_delta() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    assert clock.advance(timedelta(seconds=90)) == []
    assert clock.now() == T0 + timedelta(seconds=90)
    clock.advance(US)
    assert clock.now() == T0 + timedelta(seconds=90, microseconds=1)
    _assert_utc_aware(clock.now())


def test_advance_returns_a_list() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + SEC, "a")
    result = clock.advance(SEC)
    assert isinstance(result, list)
    assert all(isinstance(s, Scheduled) for s in result)


def test_advance_zero_keeps_now() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    assert clock.advance(timedelta(0)) == []
    assert clock.now() == T0


def test_advance_negative_is_rejected_and_changes_nothing() -> None:
    clock: VirtualClock[str] = VirtualClock(T0 + SEC)
    clock.schedule_at(T0 + 2 * SEC, "a")
    with pytest.raises(ValueError):  # noqa: PT011
        clock.advance(-US)
    assert clock.now() == T0 + SEC
    assert clock.pending() == 1


def test_advance_delivers_due_items_and_keeps_future_ones() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + 5 * SEC, "five")
    clock.schedule_at(T0 + 1 * SEC, "one")
    clock.schedule_at(T0 + 10 * SEC, "ten")
    delivered = clock.advance(5 * SEC)
    assert [s.item for s in delivered] == ["one", "five"]
    assert clock.now() == T0 + 5 * SEC  # el reloj queda en el destino, no en el último `at`
    assert clock.pending() == 1


def test_advance_boundary_is_inclusive() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + SEC, "edge")
    assert clock.advance(SEC - US) == []
    assert [s.item for s in clock.advance(US)] == ["edge"]


def test_delivered_items_are_not_delivered_twice() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + SEC, "a")
    assert len(clock.advance(SEC)) == 1
    assert clock.advance(timedelta(0)) == []
    assert clock.advance(SEC) == []
    assert clock.step() is None


def test_advance_returns_scheduled_with_exact_at_order_and_same_item_object() -> None:
    clock: VirtualClock[object] = VirtualClock(T0)
    payload = object()
    at = T0 + timedelta(seconds=3, microseconds=7)
    order = clock.schedule_at(at, payload)
    (scheduled,) = clock.advance(10 * SEC)
    assert scheduled.at == at
    assert scheduled.order == order
    assert scheduled.item is payload


def test_advance_beyond_datetime_max_fails_without_changing_state() -> None:
    """AMBIGÜEDAD A-02: la API no dice qué pasa si el destino excede `datetime.max`.

    Se exige que falle (ValueError u OverflowError) y que no cambie el estado.
    """
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + SEC, "a")
    with pytest.raises((ValueError, OverflowError)):
        clock.advance(timedelta.max)
    assert clock.now() == T0
    assert clock.pending() == 1


# ---------------------------------------------------------------------------
# advance_to
# ---------------------------------------------------------------------------


def test_advance_to_moves_to_target_and_delivers_due_items() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + 2 * SEC, "b")
    clock.schedule_at(T0 + SEC, "a")
    clock.schedule_at(T0 + 3 * SEC, "c")
    delivered = clock.advance_to(T0 + 2 * SEC)
    assert [s.item for s in delivered] == ["a", "b"]
    assert clock.now() == T0 + 2 * SEC
    assert clock.pending() == 1


def test_advance_to_now_is_allowed() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    assert clock.advance_to(T0) == []
    assert clock.now() == T0


def test_advance_to_past_is_rejected_and_changes_nothing() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.advance(10 * SEC)
    clock.schedule_at(T0 + 20 * SEC, "a")
    with pytest.raises(ValueError):  # noqa: PT011
        clock.advance_to(T0 + 10 * SEC - US)
    assert clock.now() == T0 + 10 * SEC
    assert clock.pending() == 1


def test_advance_to_naive_is_rejected() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    with pytest.raises(ValueError):  # noqa: PT011
        clock.advance_to(datetime(2026, 1, 2))
    assert clock.now() == T0


def test_advance_to_aware_non_utc_target_keeps_now_in_utc() -> None:
    """AMBIGÜEDAD A-03: `advance_to` con zona distinta de UTC no está especificado.

    Se acepta ValueError o tratarlo como el mismo instante; `now()` sigue en UTC.
    """
    clock: VirtualClock[str] = VirtualClock(T0)
    target = datetime(2026, 1, 1, 5, 0, 0, tzinfo=timezone(timedelta(hours=5)))  # == T0
    target_later = target + SEC
    try:
        clock.advance_to(target_later)
    except ValueError:
        assert clock.now() == T0
        return
    assert clock.now() == T0 + SEC
    _assert_utc_aware(clock.now())


# ---------------------------------------------------------------------------
# schedule_at
# ---------------------------------------------------------------------------


def test_schedule_at_returns_strictly_increasing_order_numbers() -> None:
    clock: VirtualClock[int] = VirtualClock(T0)
    orders = [clock.schedule_at(T0 + timedelta(seconds=(7 * i) % 5), i) for i in range(50)]
    assert all(isinstance(o, int) and not isinstance(o, bool) for o in orders)
    assert all(b > a for a, b in itertools.pairwise(orders))


def test_scheduled_order_matches_returned_number() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    orders = {clock.schedule_at(T0 + SEC, name): name for name in ("a", "b", "c")}
    for scheduled in clock.advance(SEC):
        assert orders[scheduled.order] == scheduled.item


def test_schedule_in_past_is_rejected_and_not_queued() -> None:
    clock: VirtualClock[str] = VirtualClock(T0 + SEC)
    with pytest.raises(ValueError):  # noqa: PT011
        clock.schedule_at(T0 + SEC - US, "late")
    assert clock.pending() == 0


def test_schedule_naive_is_rejected_and_not_queued() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    with pytest.raises(ValueError):  # noqa: PT011
        clock.schedule_at(datetime(2026, 1, 1, 0, 0, 1), "naive")
    assert clock.pending() == 0


def test_schedule_at_now_is_delivered_by_zero_advance() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.advance(10 * SEC)
    clock.schedule_at(clock.now(), "now")
    delivered = clock.advance(timedelta(0))
    assert [s.item for s in delivered] == ["now"]
    assert clock.now() == T0 + 10 * SEC


def test_schedule_at_now_is_delivered_by_advance_to_now() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0, "now")
    assert [s.item for s in clock.advance_to(T0)] == ["now"]


def test_schedule_accepts_none_item() -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    clock.schedule_at(T0 + SEC, None)
    scheduled = clock.step()
    assert scheduled is not None
    assert scheduled.item is None
    assert clock.step() is None


# ---------------------------------------------------------------------------
# Orden de entrega: `at` ascendente, empates FIFO
# ---------------------------------------------------------------------------


def test_items_scheduled_in_reverse_time_come_out_sorted() -> None:
    clock: VirtualClock[int] = VirtualClock(T0)
    for i in reversed(range(20)):
        clock.schedule_at(T0 + timedelta(seconds=i), i)
    assert [s.item for s in clock.advance(timedelta(minutes=1))] == list(range(20))


def test_ties_come_out_in_schedule_order_fifo() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    at = T0 + SEC
    for name in ("first", "second", "third", "fourth"):
        clock.schedule_at(at, name)
    assert [s.item for s in clock.advance(SEC)] == ["first", "second", "third", "fourth"]


def test_ties_fifo_with_interleaved_times() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + 2 * SEC, "x@2")
    clock.schedule_at(T0 + 1 * SEC, "y@1")
    clock.schedule_at(T0 + 2 * SEC, "z@2")
    clock.schedule_at(T0 + 1 * SEC, "w@1")
    assert [s.item for s in clock.advance(5 * SEC)] == ["y@1", "w@1", "x@2", "z@2"]


def test_ties_fifo_with_step() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    for name in ("a", "b", "c"):
        clock.schedule_at(T0 + SEC, name)
    got = []
    while (scheduled := clock.step()) is not None:
        got.append(scheduled.item)
        assert clock.now() == T0 + SEC
    assert got == ["a", "b", "c"]


def test_same_microsecond_is_a_tie_but_one_microsecond_later_is_not() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + SEC + US, "later")
    clock.schedule_at(T0 + SEC, "earlier")
    assert [s.item for s in clock.advance(2 * SEC)] == ["earlier", "later"]


# ---------------------------------------------------------------------------
# step y pending
# ---------------------------------------------------------------------------


def test_step_without_items_returns_none_and_does_not_move() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    assert clock.step() is None
    assert clock.now() == T0
    assert clock.pending() == 0


def test_step_jumps_to_next_item_only() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0 + 30 * SEC, "b")
    clock.schedule_at(T0 + 10 * SEC, "a")
    first = clock.step()
    assert first is not None
    assert first.item == "a"
    assert first.at == T0 + 10 * SEC
    assert clock.now() == T0 + 10 * SEC
    assert clock.pending() == 1
    second = clock.step()
    assert second is not None
    assert second.item == "b"
    assert clock.now() == T0 + 30 * SEC
    assert clock.pending() == 0
    assert clock.step() is None
    assert clock.now() == T0 + 30 * SEC


def test_step_on_item_due_now_does_not_move_clock() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.advance(5 * SEC)
    clock.schedule_at(clock.now(), "now")
    scheduled = clock.step()
    assert scheduled is not None
    assert scheduled.item == "now"
    assert clock.now() == T0 + 5 * SEC


def test_pending_counts_scheduled_minus_delivered() -> None:
    clock: VirtualClock[int] = VirtualClock(T0)
    assert clock.pending() == 0
    for i in range(10):
        clock.schedule_at(T0 + timedelta(seconds=i), i)
    assert clock.pending() == 10
    clock.advance(timedelta(seconds=3))  # entrega 0..3
    assert clock.pending() == 6
    clock.step()
    assert clock.pending() == 5
    clock.advance_to(T0 + timedelta(seconds=9))
    assert clock.pending() == 0


# ---------------------------------------------------------------------------
# Scheduled
# ---------------------------------------------------------------------------


def test_scheduled_is_immutable() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.schedule_at(T0, "a")
    (scheduled,) = clock.advance(timedelta(0))
    for field, value in (("at", T0 + SEC), ("order", 999), ("item", "b")):
        with pytest.raises((AttributeError, TypeError, ValueError)):
            setattr(scheduled, field, value)
    assert (scheduled.at, scheduled.item) == (T0, "a")


# ---------------------------------------------------------------------------
# Propiedades: nunca retrocede, cada elemento una vez, orden (at, FIFO)
# ---------------------------------------------------------------------------

_op = st.one_of(
    st.tuples(st.just("advance"), st.integers(0, 5_000_000)),
    st.tuples(st.just("advance_to"), st.integers(0, 5_000_000)),
    st.tuples(
        st.just("schedule"),
        st.one_of(st.sampled_from([0, 1, 1_000_000]), st.integers(0, 8_000_000)),
    ),
    st.tuples(st.just("step"), st.just(0)),
    st.tuples(st.just("back"), st.integers(1, 5_000_000)),
    st.tuples(st.just("schedule_past"), st.integers(1, 5_000_000)),
)


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(ops=st.lists(_op, max_size=60), start_us=st.integers(0, 10**12))
def test_clock_matches_reference_model(ops: list[tuple[str, int]], start_us: int) -> None:
    start = T0 + timedelta(microseconds=start_us)
    clock: VirtualClock[int] = VirtualClock(start)
    now = start
    queue: list[tuple[datetime, int, int]] = []
    delivered_log: list[tuple[datetime, int, int]] = []
    last_order: int | None = None
    counter = 0

    def due(limit: datetime) -> list[tuple[datetime, int, int]]:
        ready = sorted((x for x in queue if x[0] <= limit), key=lambda x: (x[0], x[1]))
        for x in ready:
            queue.remove(x)
        return ready

    for kind, amount in ops:
        delta = timedelta(microseconds=amount)
        if kind == "advance":
            now += delta
            got = _triples(clock.advance(delta))
            assert got == due(now)
            delivered_log.extend(got)
        elif kind == "advance_to":
            now += delta
            got = _triples(clock.advance_to(now))
            assert got == due(now)
            delivered_log.extend(got)
        elif kind == "schedule":
            counter += 1
            order = clock.schedule_at(now + delta, counter)
            assert last_order is None or order > last_order
            last_order = order
            queue.append((now + delta, order, counter))
        elif kind == "step":
            scheduled = clock.step()
            if not queue:
                assert scheduled is None
            else:
                expected = min(queue, key=lambda x: (x[0], x[1]))
                queue.remove(expected)
                assert scheduled is not None
                assert (scheduled.at, scheduled.order, scheduled.item) == expected
                now = expected[0]
                delivered_log.append(expected)
        elif kind == "back":
            with pytest.raises(ValueError):  # noqa: PT011
                clock.advance_to(now - delta)
        else:  # schedule_past
            with pytest.raises(ValueError):  # noqa: PT011
                clock.schedule_at(now - delta, -1)
        assert clock.now() == now
        _assert_utc_aware(clock.now())
        assert clock.pending() == len(queue)

    # Ningún elemento entregado dos veces y la entrega global va en orden (at, order).
    keys = [(at, order) for at, order, _ in delivered_log]
    assert len(set(keys)) == len(keys)
    assert keys == sorted(keys)


@settings(max_examples=50, deadline=None)
@given(
    times=st.lists(st.integers(0, 100), min_size=1, max_size=40),
    replays=st.integers(2, 4),
)
def test_same_operations_give_same_delivery_inv04(times: list[int], replays: int) -> None:
    def run() -> list[tuple[datetime, int, int]]:
        clock: VirtualClock[int] = VirtualClock(T0)
        for i, t in enumerate(times):
            clock.schedule_at(T0 + timedelta(seconds=t), i)
        out: list[tuple[datetime, int, int]] = []
        while (s := clock.step()) is not None:
            out.append((s.at, s.order, s.item))
        return out

    first = run()
    assert all(run() == first for _ in range(replays))
    assert [item for _, _, item in first] == sorted(range(len(times)), key=lambda i: (times[i], i))


# ---------------------------------------------------------------------------
# format_utc
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("dt", "expected"),
    [
        (datetime(2026, 1, 1, tzinfo=UTC), "2026-01-01T00:00:00Z"),
        (datetime(2026, 11, 12, 20, 0, 5, 250000, tzinfo=UTC), "2026-11-12T20:00:05.250000Z"),
        (datetime(2026, 11, 12, 20, 0, 5, 1, tzinfo=UTC), "2026-11-12T20:00:05.000001Z"),
        (datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=UTC), "2026-12-31T23:59:59.999999Z"),
        (datetime(2028, 2, 29, 12, 0, 0, tzinfo=UTC), "2028-02-29T12:00:00Z"),
        (datetime(1, 1, 1, tzinfo=UTC), "0001-01-01T00:00:00Z"),
        (datetime(999, 7, 4, 1, 2, 3, tzinfo=UTC), "0999-07-04T01:02:03Z"),
        (datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC), "9999-12-31T23:59:59Z"),
    ],
    ids=["epoch", "ms", "1us", "max-us", "leap-day", "year-1", "year-999", "year-9999"],
)
def test_format_utc_exact_output(dt: datetime, expected: str) -> None:
    out = format_utc(dt)
    assert isinstance(out, str)
    assert out == expected
    assert utc_fullmatch(out)


def test_format_utc_accepts_other_zero_offset_tzinfos() -> None:
    assert format_utc(datetime(2026, 1, 1, tzinfo=timezone(timedelta(0)))) == "2026-01-01T00:00:00Z"
    assert format_utc(datetime(2026, 1, 1, tzinfo=_zoneinfo("UTC"))) == "2026-01-01T00:00:00Z"


def test_format_utc_rejects_naive() -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        format_utc(datetime(2026, 1, 1))


@pytest.mark.parametrize(
    "offset",
    [timedelta(hours=-5), timedelta(hours=1), timedelta(microseconds=1), timedelta(minutes=-30)],
    ids=["-05:00", "+01:00", "+1us", "-00:30"],
)
def test_format_utc_rejects_non_zero_offset(offset: timedelta) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        format_utc(datetime(2026, 1, 1, tzinfo=timezone(offset)))


def test_format_utc_of_virtual_clock_now() -> None:
    clock: VirtualClock[str] = VirtualClock(T0)
    clock.advance(timedelta(seconds=5, microseconds=250000))
    assert format_utc(clock.now()) == "2026-01-01T00:00:05.250000Z"


@settings(max_examples=500, deadline=None)
@given(
    dt=st.datetimes(
        min_value=datetime(1, 1, 1),
        max_value=datetime(9999, 12, 31, 23, 59, 59, 999999),
        timezones=st.just(UTC),
    )
)
def test_format_utc_always_matches_schema_and_round_trips(dt: datetime) -> None:
    out = format_utc(dt)
    assert utc_fullmatch(out)
    assert out.endswith("Z")
    assert len(out) == (20 if dt.microsecond == 0 else 27)
    assert datetime.fromisoformat(out) == dt
