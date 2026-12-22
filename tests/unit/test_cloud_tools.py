"""Los jueces de P4 (tools/perf/cloud_load.py) y del DAST (tools/ci/dast.py): que fallen cuando
deben. Las corridas reales van en su propio job."""

from __future__ import annotations

import copy
import http.client
import importlib.util
import json
import socket
import sqlite3
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _load(path: str) -> ModuleType:
    name = f"tool_{Path(path).stem}"
    spec = importlib.util.spec_from_file_location(name, TOOLS / path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


load = _load("perf/cloud_load.py")
dast = _load("ci/dast.py")

GOOD: dict[str, Any] = {
    "requests": 100,
    "distinct_events_sent": 900,
    "k6": {"requests": 100, "accepted": 900, "error_rate": 0.0, "p95_ms": 300.0},
    "cloud": {"stored": 900, "missing": 0, "duplicated": 0, "foreign": 0, "anomalies": 0},
}


def test_the_plan_mixes_what_p4_asks_for() -> None:
    plan = load.make_plan(200, T0)
    assert len(plan.requests) == 200 * load.RATE_PER_S
    kinds = Counter(r["kind"] for r in plan.requests)
    assert kinds["retry"] == plan.retries
    assert kinds["probe"] == plan.probes
    events = kinds["batch"] * load.EVENTS_PER_BATCH
    assert 0.04 < plan.retries / kinds["batch"] < 0.06
    assert 0.007 < plan.duplicates / events < 0.013
    assert len(plan.expected) == events - plan.duplicates
    assert {r["headers"]["X-Guardian-Device"] for r in plan.requests} == {
        r["device_id"] for r in plan.registry
    }
    assert len(plan.registry) == 250


def test_a_probe_always_targets_another_tenant() -> None:
    plan = load.make_plan(100, T0)
    tenants = {r["device_id"]: r["tenant_id"] for r in plan.registry}
    vehicles = {r["vehicle_id"]: r["tenant_id"] for r in plan.registry}
    probes = [r for r in plan.requests if r["kind"] == "probe"]
    assert {r["method"] for r in probes} == {"GET", "POST"}
    for probe in probes:
        mine = tenants[probe["headers"]["X-Guardian-Device"]]
        if probe["method"] == "GET":
            theirs = vehicles[probe["path"].split("/")[3]]
        else:
            event = json.loads(probe["body"])["events"][0]
            theirs = event["tenant_id"]
            assert not any(event["event_id"] == e for _, _, e in plan.expected)
        assert (theirs != mine, probe["status"]) == (True, 403)


def test_the_plan_never_carries_a_private_key() -> None:
    plan = load.make_plan(2, T0)
    assert {k for r in plan.registry for k in r} == {
        "device_id",
        "tenant_id",
        "vehicle_id",
        "public_key",
        "authorized_device_ids",
    }


def _db(path: Path, rows: list[tuple[str, str, str]]) -> Path:
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE events (tenant_id, vehicle_id, event_id)")
        conn.execute("CREATE TABLE anomalies (x)")
        conn.executemany("INSERT INTO events VALUES (?, ?, ?)", rows)
    conn.close()
    return path


def test_compare_sees_a_loss_a_duplicate_and_a_foreign_event(tmp_path: Path) -> None:
    plan = load.Plan([], [], {("t", "v", "1"), ("t", "v", "2")}, 0, 0, 0)
    db = _db(tmp_path / "a.db", [("t", "v", "1"), ("t", "v", "1"), ("otro", "v", "2")])
    assert load.compare(db, plan) == {
        "stored": 3,
        "missing": 1,
        "duplicated": 1,
        "foreign": 1,
        "anomalies": 0,
    }


def test_p4_accepts_the_limit() -> None:
    assert load.failures(GOOD, 1.0) == []


@pytest.mark.parametrize(
    ("part", "name", "value"),
    [
        ("k6", "p95_ms", 300.1),
        ("k6", "error_rate", 0.001),
        ("k6", "requests", 99),
        ("k6", "accepted", 901),
        ("k6", "accepted", 899),
        ("cloud", "missing", 1),
        ("cloud", "duplicated", 1),
        ("cloud", "foreign", 1),
        ("cloud", "anomalies", 1),
    ],
)
def test_p4_fails_for_each_reason(part: str, name: str, value: float) -> None:
    report = copy.deepcopy(GOOD)
    report[part][name] = value
    assert len(load.failures(report, 1.0)) == 1


def _seen() -> Counter[tuple[str, str, int]]:
    return Counter({(m, p, 200): 1 for m, p in dast.ROUTES})


def test_dast_accepts_a_scan_that_entered_without_high_findings() -> None:
    assert dast.problems([(2, "medio", 3)], _seen()) == []


def test_dast_fails_with_a_high_finding_a_5xx_or_a_scan_that_never_entered() -> None:
    assert len(dast.problems([(3, "alto", 1)], _seen())) == 1
    assert len(dast.problems([], _seen() + Counter({("GET", "/x", 500): 2}))) == 1
    assert len(dast.problems([], Counter())) == len(dast.ROUTES) == 3


def test_dast_reads_every_alert_of_the_report() -> None:
    alert = {"riskcode": "3", "alert": "SQLi", "instances": [{}, {}]}
    report = {"site": [{"alerts": []}, {"alerts": [alert]}]}
    assert dast.alerts(report) == [(3, "SQLi", 2)]


def test_repeated_summarises_the_runs_like_the_other_baselines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS / "perf"))
    p95 = iter([30.0, 10.0, 20.0, 50.0, 40.0])
    monkeypatch.setattr(load, "run", lambda seconds: {"s": seconds, "k6": {"p95_ms": next(p95)}})
    result = load.repeated(7, 5)
    assert (result["median"], result["reps"], result["seconds_per_rep"]) == (30.0, 5, 7)
    assert result["samples"] == [30.0, 10.0, 20.0, 50.0, 40.0]
    assert result["ci95"][0] <= 30.0 <= result["ci95"][1]
    assert [r["s"] for r in result["runs"]] == [7] * 5


# ---------------------------------------------------------------- el proxy del DAST


@contextmanager
def _peer(handle: Callable[[socket.socket], None]) -> Iterator[int]:
    """Una "nube" de una conexión, para ver qué cuenta el proxy según cómo se porte."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = int(listener.getsockname()[1])

        def serve() -> None:
            conn, _ = listener.accept()
            listener.close()  # la siguiente conexión se rechaza
            with conn:
                handle(conn)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        yield port
        thread.join(10)


def _reply(body: bytes) -> Callable[[socket.socket], None]:
    def handle(conn: socket.socket) -> None:
        got.append(conn.recv(65536))
        head = f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode()
        conn.sendall(head + body)

    got: list[bytes] = []
    handle.got = got  # type: ignore[attr-defined]
    return handle


def _through(proxy: Any, method: str = "GET", path: str = "/x", body: bytes = b"") -> int:
    client = http.client.HTTPConnection("127.0.0.1", proxy.server_address[1], timeout=10)
    try:
        client.request(method, path, body=body)
        return client.getresponse().status
    finally:
        client.close()


@contextmanager
def _proxy(key: Any, port: int) -> Iterator[Any]:
    proxy, _ = dast.serve(key, port)
    try:
        yield proxy
    finally:
        proxy.shutdown()
        proxy.server_close()


def test_the_proxy_counts_accepted_events_and_signs_only_with_a_key() -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    for key in (None, Ed25519PrivateKey.generate()):
        handle = _reply(b'{"results":[{"status":"accepted"}]}')
        with _peer(handle) as port, _proxy(key, port) as proxy:
            assert _through(proxy, "POST", "/x?q=1", b"{}") == 200
            assert proxy.seen == Counter({("POST", "/x", 200): 1})
            assert proxy.accepted == 1
        assert (b"x-guardian-signature" in handle.got[0].lower()) == (key is not None)  # type: ignore[attr-defined]


def test_a_cloud_that_hangs_up_or_is_gone_is_a_problem() -> None:
    """ADV-0016-04: un proceso que muere no responde 5xx."""
    with _peer(lambda conn: conn.recv(65536) and None) as port, _proxy(None, port) as proxy:
        assert _through(proxy) == 502
        assert _through(proxy) == 502  # ya nadie escucha: conexión rechazada
        assert proxy.seen == Counter({("GET", "/x", dast.NO_REPLY): 2})
        found = dast.problems([], _seen() + proxy.seen)
        assert found == ["GET /x quedó sin respuesta (2 veces)"]
        assert not dast.still_alive(proxy)


def test_still_alive_asks_for_the_configuration() -> None:
    handle = _reply(b"{}")
    with _peer(handle) as port, _proxy(None, port) as proxy:
        assert dast.still_alive(proxy)
    assert handle.got[0].startswith(f"GET {dast.ROUTES[1][1]} ".encode())  # type: ignore[attr-defined]
