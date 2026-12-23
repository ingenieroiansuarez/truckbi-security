"""L1 (autor): `guardian_edge.cloud_link` y su uso desde el runner y la CLI."""

from __future__ import annotations

import copy
import io
import json
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from uuid import UUID

import pytest

from guardian_adapters.cloud import Ack, BatchResponse, TransportError
from guardian_adapters.sqlite_store import JournalRowsHeld, OutboxItem, StoreError
from guardian_contracts import ContractViolation, validate_scenario
from guardian_edge import cli, cloud_link, runner
from guardian_edge.cloud_link import REAL_WAIT_LIMIT_S, CloudLink, CloudReport, FaultWindow
from guardian_edge.runner import EPOCH, MAX_CLOUD_SECONDS, PENDING_CLOUD, run_scenario

T0 = datetime(2026, 1, 1, tzinfo=UTC)
SEC = timedelta(seconds=1)


class Cloud:
    """Acepta todo la primera vez y anota cuántos lotes llegaron."""

    def __init__(self) -> None:
        self.batches: list[list[UUID]] = []
        self.seen: set[UUID] = set()

    def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
        ids = [UUID(json.loads(e)["event_id"]) for e in events]
        self.batches.append(ids)
        acks = tuple(Ack(i, "duplicate" if i in self.seen else "accepted") for i in ids)
        self.seen.update(ids)
        return BatchResponse(200, acks)


class Store:
    """Un outbox en memoria con lo que `CloudLink` usa."""

    def __init__(self, count: int = 1) -> None:
        self.pending = [UUID(int=n) for n in range(1, count + 1)]
        self.synced: list[UUID] = []
        self.error: Exception | None = None

    def outbox_state(self) -> Any:
        return SimpleNamespace(pending=len(self.pending))

    def outbox_batch(self, limit: int = 500, max_bytes: int = 1) -> list[OutboxItem]:
        del limit, max_bytes
        if self.error is not None:
            error, self.error = self.error, None
            raise error
        return [
            OutboxItem(n, i, json.dumps({"event_id": str(i)}).encode())
            for n, i in enumerate(self.pending, 1)
        ]

    def mark_synced(self, event_ids: Sequence[UUID]) -> None:
        self.synced.extend(event_ids)
        self.pending = [i for i in self.pending if i not in set(event_ids)]


def _link(store: Any, cloud: Any, *windows: FaultWindow) -> CloudLink:
    return CloudLink(cloud, windows, seed=1, start=T0, store=store)


def _state(**counts: int) -> Any:
    zero = {"pending": 0, "synced": 0, "held_invalid": 0, "held_version": 0}
    return SimpleNamespace(**{**zero, **counts})


@pytest.mark.parametrize("error", [StoreError("x"), JournalRowsHeld("x")])
def test_a_store_failure_is_not_an_attempt(error: Exception) -> None:
    store, cloud = Store(), Cloud()
    store.error = error
    link = _link(store, cloud)
    link.run_until(T0 + 60 * SEC)
    assert link.report(_state(synced=1)) == CloudReport(1, 0, 1, 0, 0, new=1)


def test_the_first_attempt_waits_for_until_and_includes_it() -> None:
    store, cloud = Store(), Cloud()
    link = _link(store, cloud, FaultWindow("http_429", T0, T0 + SEC, 40))
    link.run_until(T0 + 39 * SEC)
    assert cloud.batches == []
    link.run_until(T0 + 40 * SEC)
    assert len(cloud.batches) == 1
    assert link.report(_state()).failed_attempts == 1


def test_until_in_the_past_does_not_move_the_clock_back() -> None:
    store, cloud = Store(), Cloud()
    link = _link(store, cloud, FaultWindow("offline", T0 + 9 * SEC, T0 + 11 * SEC, None))
    link._store = Store(0)  # type: ignore[assignment]
    link.run_until(T0 + 10 * SEC)
    link.run_until(T0)
    link._store = store  # type: ignore[assignment]
    link.run_until(T0 + 10 * SEC)
    assert cloud.batches == [], "el intento es a los 10 s, dentro de la ventana"


def test_retry_after_zero_advances_one_second() -> None:
    store, cloud = Store(), Cloud()
    link = _link(store, cloud, FaultWindow("http_429", T0, T0 + 5 * SEC, 0))
    link.run_until(T0 + 60 * SEC)
    assert link.report(_state(synced=1)) == CloudReport(6, 5, 1, 0, 0, new=1)


def test_an_incomplete_200_counts_as_failed() -> None:
    class Half(Cloud):
        def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
            return BatchResponse(200, super().send_batch(events).acks[:1])

    link = _link(Store(2), Half())
    link.run_until(T0)
    report = link.report(_state())
    assert (report.attempts, report.failed_attempts) == (1, 1)


def test_a_restart_forgets_the_wait_but_not_the_counts() -> None:
    store, cloud = Store(), Cloud()
    link = _link(store, cloud, FaultWindow("http_429", T0, T0 + SEC, 900))
    link.run_until(T0 + 2 * SEC)
    assert cloud.batches == []
    link.attach(store)  # type: ignore[arg-type]
    link.run_until(T0 + 2 * SEC)
    assert len(cloud.batches) == 1
    assert link.report(_state()).attempts == 2


def test_lost_is_everything_that_is_not_synced() -> None:
    report = _link(Store(0), Cloud()).report(
        _state(pending=1, synced=8, held_invalid=2, held_version=4)
    )
    assert report == CloudReport(0, 0, 8, 7, 0)
    assert not report.clean
    assert not CloudReport(0, 0, 0, 0, 1).clean
    assert CloudReport(3, 3, 0, 0, 0).clean


def test_a_long_run_of_failures_slows_down_and_a_success_forgets_it() -> None:
    """ADV-0016-10: 100 fallas seguidas a 1 s y desde ahí una por minuto."""
    store, cloud = Store(), Cloud()
    link = _link(store, cloud, FaultWindow("http_429", T0, T0 + 1000 * SEC, 0))
    link.run_until(T0 + 1100 * SEC)
    # 0..99 s cada segundo, el 101.º a los 100 s y luego 160, 220… 1000 (ya fuera de la ventana).
    assert link.report(_state()).failed_attempts == 101 + 14
    assert link._failed_in_a_row == 0


def test_a_slow_retry_never_shortens_a_longer_wait() -> None:
    store, cloud = Store(), Cloud()
    link = _link(store, cloud, FaultWindow("http_429", T0, T0 + 200 * 900 * SEC, 900))
    link.run_until(T0 + 200 * 900 * SEC)
    assert link.report(_state()).attempts == 201


def test_a_real_429_is_waited_in_real_time_up_to_a_limit() -> None:
    """ADV-0016-57: la nube mide su hora, no la del escenario."""
    slept: list[float] = []

    class Limited(Cloud):
        replies: ClassVar = [None, 50, 100, 900]

        def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
            if len(slept) < len(self.replies):
                return BatchResponse(429, retry_after_s=self.replies[len(slept)])
            return super().send_batch(events)

    store: Any = Store()
    link = CloudLink(Limited(), [], seed=1, start=T0, store=store, sleep=slept.append)
    link.run_until(T0 + 86_400 * SEC)
    assert slept == [0, 50, REAL_WAIT_LIMIT_S - 50, 0]
    assert store.pending == []


def test_the_default_wait_is_real(monkeypatch: pytest.MonkeyPatch) -> None:
    waited: list[Any] = []
    monkeypatch.setattr(cloud_link.threading.Event, "wait", lambda _, t: waited.append(t))
    cloud_link._real_sleep(3.5)
    assert waited == [3.5]


def test_an_injected_429_does_not_wait_in_real_time() -> None:
    slept: list[float] = []
    window = FaultWindow("http_429", T0, T0 + SEC, 40)
    store: Any = Store()
    CloudLink(Cloud(), [window], seed=1, start=T0, store=store, sleep=slept.append).run_until(
        T0 + 60 * SEC
    )
    assert (slept, store.pending) == ([], [])


def test_replays_that_share_a_cloud_share_what_it_accepted() -> None:
    """ADV-0016-03: aceptar lo mismo en otro recorrido es un duplicado."""

    class Forgetful(Cloud):
        def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
            self.seen.clear()
            return super().send_batch(events)

    counts: Counter[UUID] = Counter()
    seen = []
    for _ in range(2):
        store: Any = Store(3)
        link = CloudLink(Forgetful(), [], seed=1, start=T0, store=store, accepted=counts)
        link.run_until(T0)
        seen.append(link.report(_state(synced=3)))
    assert [(r.duplicated, r.new) for r in seen] == [(0, 3), (3, 3)]


# ---------------------------------------------------------------- runner


def _with_cloud(s06: dict[str, Any], faults: list[dict[str, Any]], **expect: int) -> Any:
    data = copy.deepcopy(s06)
    data["scenario_version"] = "1.1"
    data["cloud"] = {"faults": faults}
    data["expect"]["cloud"] = {"lost": 0, "duplicated": 0, **expect}
    return validate_scenario(data)


def test_the_expectation_detail_says_the_numbers(s06: dict[str, Any]) -> None:
    fault = {"kind": "offline", "from_seconds": 0, "to_seconds": 11}
    report = run_scenario(_with_cloud(s06, [fault], min_failed_attempts=99), 1, cloud=Cloud())
    failed = report.cloud.failed_attempts if report.cloud else 0
    (result,) = [e for e in report.expectations if e.name == "cloud"]
    assert not result.ok
    assert result.detail == (f"perdidos=0, duplicados=0, intentos fallidos={failed} (mínimo 99)")
    assert 1 <= failed < 99


def test_pending_names_the_missing_cloud(s06: dict[str, Any]) -> None:
    report = run_scenario(_with_cloud(s06, []), 1)
    assert PENDING_CLOUD in report.pending
    assert PENDING_CLOUD == "expect.cloud: pendiente (el recorrido no tiene nube)"


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    """En qué orden el runner sube el outbox, escribe tics y conecta un store (ADV-0016-11)."""
    seen: list[tuple[str, Any]] = []

    def spy(owner: Any, name: str) -> None:
        real = getattr(owner, name)

        def recorded(self: Any, value: Any) -> Any:
            seen.append((name, value))
            return real(self, value)

        monkeypatch.setattr(owner, name, recorded)

    spy(CloudLink, "run_until")
    spy(CloudLink, "attach")
    spy(runner.LiveProjection, "tick")
    return seen


def test_what_is_due_is_sent_before_each_tick_and_before_the_final_window(
    calls: list[tuple[str, Any]],
) -> None:
    data = json.loads(S06_PATH.with_name("S10_door_sensor_stuck_open.json").read_text("utf-8"))
    run_scenario(validate_scenario(data), 1, cloud=Cloud())
    ticks = [n for n, (name, _) in enumerate(calls) if name == "tick"]
    assert ticks, "S10 tiene que tener plazos"
    for n in ticks:
        assert calls[n - 1] == ("run_until", calls[n][1])
    end = EPOCH + data["events"][-1]["at_seconds"] * SEC
    window = timedelta(seconds=runner.RetentionPolicy().flood_window_s)
    assert ("run_until", end + window) in calls


def test_a_reboot_starts_a_new_client_on_the_reopened_store(calls: list[tuple[str, Any]]) -> None:
    path = S06_PATH.with_name("S12_crash_during_sqlite_write.json")
    scenario = validate_scenario(json.loads(path.read_text("utf-8")))
    report = run_scenario(scenario, 1, cloud=Cloud())
    stores = [value for name, value in calls if name == "attach"]
    assert len({id(s) for s in stores}) == len(stores) > 1
    assert report.cloud is not None
    assert report.cloud.lost == 0


@pytest.mark.parametrize("extra", [0, 1])
def test_with_a_cloud_the_traversal_ends_within_30_days(s06: dict[str, Any], extra: int) -> None:
    data = copy.deepcopy(s06)
    data["events"][-1]["at_seconds"] = MAX_CLOUD_SECONDS + extra
    del data["expect"]["transitions"]
    scenario = validate_scenario(data)
    assert run_scenario(scenario, 1).cloud is None, "sin nube no hay tope"
    if not extra:
        assert run_scenario(scenario, 1, cloud=Cloud()).cloud is not None
        return
    with pytest.raises(ContractViolation) as info:
        run_scenario(scenario, 1, cloud=Cloud())
    issue = info.value.issues[0]
    assert issue.path == f"$.events[{len(data['events']) - 1}].at_seconds"
    assert issue.message == "con nube, el recorrido llega hasta 30 días"


def test_the_replay_that_loses_is_the_one_reported(s06: dict[str, Any]) -> None:
    """Si la nube se muere en el segundo recorrido, el reporte no muestra el primero."""

    class Dies(Cloud):
        def send_batch(self, events: Sequence[bytes]) -> BatchResponse:
            if len(self.seen) >= 2 and not self.batches[-1]:
                raise TransportError("muerta")
            reply = super().send_batch(events)
            if any(a.status == "duplicate" for a in reply.acks):
                self.batches.append([])
                raise TransportError("muerta")
            return reply

    report = run_scenario(validate_scenario(s06), 2, cloud=Dies())
    assert report.cloud is not None
    assert report.cloud.lost == len(report.journal)


def test_a_journal_that_cannot_be_reopened_still_reports_the_cloud(
    s06: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner.SqliteEventStore.open
    opened: list[int] = []

    def flaky(*args: Any, **kwargs: Any) -> Any:
        opened.append(1)
        if len(opened) == 2:
            raise StoreError("no abre")
        return real(*args, **kwargs)

    monkeypatch.setattr(runner.SqliteEventStore, "open", flaky)
    report = run_scenario(validate_scenario(s06), 1, cloud=Cloud())
    assert not report.journal_checks.integrity_ok
    assert report.cloud is not None
    assert (report.cloud.synced > 0, report.cloud.lost) == (True, 0)


# ---------------------------------------------------------------- CLI

KEY = "A" * 43
S06_PATH = Path(__file__).resolve().parents[3] / "scenarios" / "S06_dual_signal_loss_not_theft.json"


@pytest.fixture
def key(tmp_path: Path) -> Path:
    path = tmp_path / "device.key"
    path.write_text(KEY + "\n", encoding="ascii")
    return path


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    calls: list[Any] = []

    @contextmanager
    def fake(url: str, credential: Any) -> Iterator[Cloud]:
        calls.append((url, credential.device_id, credential.private_key))
        yield Cloud()

    monkeypatch.setattr(cli, "open_transport", fake)
    return calls


def _cli(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    return cli.main(["scenario", "run", str(S06_PATH), *args], out), out.getvalue()


def test_cli_text_shows_the_sync(key: Path, opened: list[Any]) -> None:
    code, text = _cli("--replays", "1", "--cloud-url", "http://c.test", "--device-key", str(key))
    assert code == cli.EXIT_OK
    assert opened == [("http://c.test", "sim-edge-01", bytes(32))]
    (line,) = [x for x in text.splitlines() if x.startswith("nube: ")]
    journal = json.loads(_cli("--replays", "1", "--json")[1])["journal"]
    assert line.startswith(f"nube: {len(journal)} sincronizados, perdidos=0, duplicados=0, ")
    assert line.endswith(f" (0 fallidos), nuevos={len(journal)}")


def test_cli_text_without_a_cloud_does_not_mention_it() -> None:
    assert "nube: " not in _cli("--replays", "1")[1]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("--cloud-url", "http://c.test"), "--cloud-url y --device-key van juntos"),
        (
            ("--cloud-url", "ftp://c.test", "--device-key", "KEY"),
            "--cloud-url: la dirección de la nube es http(s)://host[:puerto], sin nada más",
        ),
        (
            ("--cloud-url", "http://c.test", "--device-key", "/no/existe"),
            "no se pudo leer --device-key (No such file or directory)",
        ),
        (
            ("--cloud-url", "http://c.test", "--device-key", str(S06_PATH)),
            "--device-key no tiene una llave de 32 bytes en base64url",
        ),
    ],
)
def test_cli_usage_errors(
    key: Path, capsys: pytest.CaptureFixture[str], args: tuple[str, ...], message: str
) -> None:
    code, _ = _cli(*(str(key) if a == "KEY" else a for a in args))
    assert code == cli.EXIT_USAGE
    assert capsys.readouterr().err == f"error: {message}\n"


def test_epoch_is_the_start_of_the_windows() -> None:
    assert EPOCH == T0
