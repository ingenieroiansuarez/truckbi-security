"""Especificación de la negociación de versión en el edge y del puerto de salida del PR B.

Fuente: SPRINT-04-PLAN §7.3 y §7.1 (el edge usa solo `max_schema_version`), §4.3 (backoff,
`Retry-After`, 401 y 403), §4.4 (lista permitida y negativa), ADR-0018, PROTOCOLO §3.5 y
METODOLOGIA §9 (INV-01 b y c, INV-06).

API que se espera: `cloud.ConfigResponse(status, max_schema_version, config_version,
retry_after_s)`, `HttpCloudTransport.fetch_config()`, `sync.CONFIG_INTERVAL_S`,
`sync.ConfigClient(store, transport, policy, rng)` y `run_once(now) -> ConfigResult(
next_attempt_at, max_schema_version, sync_unauthorized, route_denied, fetched)`.

Ambigüedades S4B-05 a S4B-08 (ver cada test y el informe).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import logging
import random
import re
import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from _support.cloud_server import WallClock
from guardian_adapters import cloud, sqlite_store
from guardian_edge import sync

pytestmark = pytest.mark.spec

BASE = "https://mock-cloud.test"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
ALLOWED = re.compile(
    r"^(POST /v1/devices/[a-z0-9][a-z0-9-]{0,62}/events:batch"
    r"|GET /v1/devices/[a-z0-9][a-z0-9-]{0,62}/config"
    r"|GET /v1/vehicles/[a-z0-9][a-z0-9-]{0,62}/guardian/status)$"
)
GOOD = {"config_version": 1, "max_schema_version": "1.2"}


class Network:
    """`httpx.MockTransport` que anota cada petición (INV-01 b: solo rutas permitidas)."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.reply: Callable[[httpx.Request], httpx.Response] = lambda _r: httpx.Response(
            200, json=GOOD
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.reply(request)


@pytest.fixture
def network() -> Iterator[Network]:
    net = Network()
    yield net
    lines = [f"{r.method} {r.url.raw_path.decode('ascii')}" for r in net.requests]
    assert [x for x in lines if not ALLOWED.fullmatch(x)] == [], "INV-01 b"


@pytest.fixture
def port(network: Network) -> Iterator[Any]:
    with httpx.Client(transport=httpx.MockTransport(network)) as client:
        yield cloud.OutboundPort(client)


@pytest.fixture
def key() -> kit.Key:
    return kit.Key.generate()


def _transport(port: Any, key: kit.Key, device_id: str = kb.EDGE) -> Any:
    credential = cloud.DeviceCredential(device_id=device_id, private_key=key.private_raw)
    return cloud.HttpCloudTransport(BASE, credential, port)


# ---------------------------------------------------------------------------
# OutboundPort
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", [kb.config_path(), kb.status_path()])
def test_the_two_new_reads_are_allowed(port: Any, network: Network, path: str) -> None:
    assert port.request("GET", BASE + path, headers={}, content=b"").status_code == 200
    assert [r.method for r in network.requests] == ["GET"]


@pytest.mark.parametrize("path", [kb.config_path(), kb.status_path()])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
def test_the_new_routes_are_allowed_only_with_get(
    port: Any, network: Network, method: str, path: str
) -> None:
    with pytest.raises(cloud.RouteDenied):
        port.request(method, BASE + path, headers={}, content=b"")
    assert network.requests == []


@pytest.mark.parametrize(
    "path",
    [
        kb.config_path() + "?x=1",
        kb.status_path() + "?since=0",
        kb.config_path() + "/",
        kb.status_path() + "/",
        kb.config_path() + "/../actions",
        "/v1/devices//config",
        "/v1/devices/Sim-Edge-01/config",
        "/v1/devices/sim-edge-01/actions",
        "/v1/devices/sim-edge-01/status",
        "/v1/vehicles/sim-vehicle-01/config",
        "/v1/vehicles/sim-vehicle-01/status",
        "/v1/vehicles/sim-vehicle-01/guardian",
        "/v1/vehicles//guardian/status",
        "/v1/vehicles/sim-vehicle-01%2F..%2Fx/guardian/status",
        "/v2/devices/sim-edge-01/config",
    ],
)
def test_neighbours_of_the_new_routes_are_denied(port: Any, network: Network, path: str) -> None:
    with pytest.raises(cloud.RouteDenied):
        port.request("GET", BASE + path, headers={}, content=b"")
    assert network.requests == []


@pytest.mark.parametrize(
    "path",
    [
        kb.config_path("sim-lock-01"),
        kb.config_path("sim-relay-01"),
        kb.status_path("sim-engine-01"),
        kb.status_path("sim-ignition-01"),
        "/v1/vehicles/sim-vehicle-01/immobilize",
        "/v1/vehicles/sim-vehicle-01/guardian/command",
    ],
)
def test_the_negative_list_is_checked_first(
    port: Any, network: Network, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    """INV-01 c: la lista negativa manda sobre la forma permitida, y queda registrada."""
    with caplog.at_level(logging.WARNING), pytest.raises(cloud.RouteDenied):
        port.request("GET", BASE + path, headers={}, content=b"")
    assert network.requests == []
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


# ---------------------------------------------------------------------------
# HttpCloudTransport.fetch_config
# ---------------------------------------------------------------------------


def test_fetch_config_reads_a_200(port: Any, key: kit.Key) -> None:
    response = _transport(port, key).fetch_config()
    assert isinstance(response, cloud.ConfigResponse)
    assert response.status == 200
    assert response.max_schema_version == "1.2"
    assert response.config_version == 1
    assert response.retry_after_s is None


def test_fetch_config_is_signed_over_the_empty_body(
    port: Any, network: Network, key: kit.Key
) -> None:
    transport = _transport(port, key)
    transport.fetch_config()
    transport.fetch_config()
    nonces = set()
    for request in network.requests:
        assert request.method == "GET"
        assert request.url.raw_path.decode("ascii") == kb.config_path()
        assert request.content == b""
        h = request.headers
        assert h[kit.H_DEVICE] == kb.EDGE
        message = "\n".join(
            [
                kit.SIGNING_PREFIX,
                "GET",
                kb.config_path(),
                h[kit.H_TIMESTAMP],
                h[kit.H_NONCE],
                kit.EMPTY_SHA256,
            ]
        ).encode()
        assert kit.verify_signature(key.public_raw, message, h[kit.H_SIGNATURE])
        nonces.add(h[kit.H_NONCE])
    assert len(nonces) == 2


def test_fetch_config_ignores_extra_fields(port: Any, network: Network, key: kit.Key) -> None:
    body = {**GOOD, "evidence_window_s": 0, "maintenance_window": True, "x": None}
    network.reply = lambda _r: httpx.Response(200, json=body)
    response = _transport(port, key).fetch_config()
    assert (response.max_schema_version, response.config_version) == ("1.2", 1)


@pytest.mark.parametrize("version", ["1.0", "1.10", "1.999"])
def test_fetch_config_accepts_any_minor(
    port: Any, network: Network, key: kit.Key, version: str
) -> None:
    network.reply = lambda _r: httpx.Response(200, json={**GOOD, "max_schema_version": version})
    assert _transport(port, key).fetch_config().max_schema_version == version


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"[]",
        b"null",
        b'"1.2"',
        b"\xff\xfe",
        b"{}",
        b'{"max_schema_version":"1.2"}',
        b'{"config_version":1}',
        *(
            b'{"config_version":1,"max_schema_version":' + bad + b"}"
            for bad in (
                b"1.2",
                b"null",
                b'""',
                b'"1"',
                b'"1."',
                b'"2.0"',
                b'"0.9"',
                b'"1.02"',
                b'"1.2.3"',
                b'"1.x"',
                b'"1.-1"',
                b'" 1.2"',
                b'"1.2\\n"',
                b'"1.\\u0662"',
                b'["1.2"]',
            )
        ),
        *(
            b'{"config_version":' + bad + b',"max_schema_version":"1.2"}'
            for bad in (b'"1"', b"null", b"true", b"1.5", b"-1", b"[1]")
        ),
    ],
)
def test_an_unreadable_200_is_a_transport_error(
    port: Any, network: Network, key: kit.Key, body: bytes
) -> None:
    network.reply = lambda _r: httpx.Response(200, content=body)
    with pytest.raises(cloud.TransportError):
        _transport(port, key).fetch_config()


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500, 503])
def test_other_statuses_carry_no_version(
    port: Any, network: Network, key: kit.Key, status: int
) -> None:
    """AMBIGÜEDAD S4B-05: fuera del 200, `max_schema_version` y `config_version` son `None`
    aunque el cuerpo los traiga: solo un 200 anuncia una versión."""
    network.reply = lambda _r: httpx.Response(status, json=GOOD)
    response = _transport(port, key).fetch_config()
    assert response.status == status
    assert response.max_schema_version is None
    assert response.config_version is None


@pytest.mark.parametrize(("header", "expected"), [("17", 17), ("0", 0), (None, None)])
def test_fetch_config_carries_retry_after(
    port: Any, network: Network, key: kit.Key, header: str | None, expected: int | None
) -> None:
    headers = {} if header is None else {"Retry-After": header}
    network.reply = lambda _r: httpx.Response(429, headers=headers)
    assert _transport(port, key).fetch_config().retry_after_s == expected


@pytest.mark.parametrize("exc", [httpx.ConnectError("x"), httpx.ReadTimeout("x")])
def test_network_failures_are_transport_errors(
    port: Any, network: Network, key: kit.Key, exc: Exception
) -> None:
    def fail(_r: httpx.Request) -> httpx.Response:
        raise exc

    network.reply = fail
    with pytest.raises(cloud.TransportError):
        _transport(port, key).fetch_config()


def test_redirects_are_not_followed(port: Any, network: Network, key: kit.Key) -> None:
    """ADV-0013-56 (PROTOCOLO §3.5): el puerto de salida nunca sigue redirecciones."""
    where = BASE + kb.config_path("sim-edge-02")
    network.reply = lambda _r: httpx.Response(302, headers={"Location": where})
    assert _transport(port, key).fetch_config().status == 302
    assert len(network.requests) == 1


def test_fetch_config_goes_through_the_port(port: Any, network: Network, key: kit.Key) -> None:
    with pytest.raises(cloud.RouteDenied):
        _transport(port, key, device_id="sim-lock-01").fetch_config()
    assert network.requests == []


# ---------------------------------------------------------------------------
# ConfigClient
# ---------------------------------------------------------------------------


def _ok(version: str = "1.2", config_version: int = 1) -> Any:
    return cloud.ConfigResponse(
        status=200,
        max_schema_version=version,
        config_version=config_version,
        retry_after_s=None,
    )


def _http(status: int, retry_after_s: int | None = None) -> Any:
    return cloud.ConfigResponse(
        status=status, max_schema_version=None, config_version=None, retry_after_s=retry_after_s
    )


class FakeConfig:
    """`fetch_config()` con guion; al acabarse, repite `then`."""

    def __init__(self, *script: Any, then: Any = None) -> None:
        self.script = list(script)
        self.then = then
        self.calls = 0

    def fetch_config(self) -> Any:
        self.calls += 1
        step = self.script.pop(0) if self.script else self.then or _ok()
        if isinstance(step, Exception):
            raise step
        return step


class FixedRandom(random.Random):
    def __init__(self, fraction: float) -> None:
        super().__init__(0)
        self.fraction = fraction

    def random(self) -> float:
        return self.fraction


@pytest.fixture
def store(tmp_path: Path, spec: SimpleNamespace) -> Iterator[Any]:
    path = tmp_path / "edge" / "journal.db"
    with sqlite_store.SqliteEventStore.open(path, boot_id=spec.boot_uuid(1)) as opened:
        yield opened


@pytest.fixture
def held(store: Any, spec: SimpleNamespace) -> list[Any]:
    """Seis eventos: `synced`, `pending`, `held_invalid` (1.1) y `held_version` de las
    versiones 1.1, 1.2 y 1.10."""
    versions = ("1.0", "1.0", "1.1", "1.1", "1.2", "1.10")
    events = [spec.journal_event(n, schema_version=v) for n, v in enumerate(versions)]
    store.receive_many(events)
    while store.process_inbox():
        pass
    store.mark_synced([events[0].event_id])
    store.hold(events[2].event_id, "bbox_inverted", "invalid")
    for event in events[3:]:
        store.hold(event.event_id, "schema", "unsupported_version")
    return events


def _client(store: Any, transport: Any, rng: random.Random | None = None, **policy: Any) -> Any:
    rng = rng or random.Random(5)  # noqa: S311 - rng determinista (§4.3)
    return sync.ConfigClient(store, transport, sync.SyncPolicy(**policy), rng)


def _state(store: Any) -> tuple[int, int, int, int]:
    s = store.outbox_state()
    return (s.pending, s.synced, s.held_invalid, s.held_version)


def _wait(result: Any, now: datetime) -> float:
    return float((result.next_attempt_at - now).total_seconds())


def test_interval_is_900_seconds() -> None:
    assert sync.CONFIG_INTERVAL_S == 900


@pytest.mark.parametrize(
    ("announced", "released"), [("1.0", 0), ("1.1", 1), ("1.2", 2), ("1.9", 2), ("1.10", 3)]
)
def test_a_200_releases_only_what_the_cloud_accepts(
    store: Any, held: list[Any], announced: str, released: int
) -> None:
    """Las versiones se comparan como números (1.10 > 1.9). `held_invalid` nunca vuelve, y
    una versión anunciada menor no retiene lo que ya estaba `pending`."""
    fake = FakeConfig(_ok(announced))
    result = _client(store, fake).run_once(NOW)
    assert result.fetched is True
    assert result.max_schema_version == announced
    assert result.sync_unauthorized is False
    assert result.route_denied is False
    assert _wait(result, NOW) == 900
    assert _state(store) == (1 + released, 1, 1, 3 - released)
    pending = [i.event_id for i in store.outbox_batch()]
    assert pending == [e.event_id for e in (held[1], *held[3 : 3 + released])]


def test_one_request_per_call_and_none_before_next_attempt(store: Any) -> None:
    """AMBIGÜEDAD S4B-06: una llamada antes de `next_attempt_at` no consulta, devuelve
    `fetched=False`, la misma espera y la última versión conocida."""
    fake = FakeConfig(_ok("1.1"), _ok("1.2"))
    client = _client(store, fake)
    first = client.run_once(NOW)
    assert fake.calls == 1
    early = client.run_once(NOW + timedelta(seconds=899))
    assert fake.calls == 1
    assert early.fetched is False
    assert early.next_attempt_at == first.next_attempt_at
    assert early.max_schema_version == "1.1"
    second = client.run_once(NOW + timedelta(seconds=900))
    assert fake.calls == 2
    assert second.max_schema_version == "1.2"


def test_only_the_held_version_rows_change(store: Any, held: list[Any]) -> None:
    """T23 e INV-06: una configuración sin firma, con cualquier `config_version`, no deja
    ningún evento (`config.applied`) ni toca nada más del store."""
    journal = list(store.journal_since())
    called: list[str] = []

    class Spy:
        def __getattr__(self, name: str) -> Any:
            called.append(name)
            return getattr(store, name)

    _client(Spy(), FakeConfig(_ok("1.0", config_version=999))).run_once(NOW)
    assert called == ["release_version"]
    assert list(store.journal_since()) == journal
    assert store.inbox_pending() == 0
    assert _state(store) == (1, 1, 1, 3)
    assert list(store.anomalies()) == []


@pytest.mark.parametrize(("retry_after", "expected"), [(30, 30), (900, 900), (5000, 900)])
def test_429_respects_retry_after_capped(
    store: Any, held: list[Any], retry_after: int, expected: int
) -> None:
    result = _client(store, FakeConfig(_http(429, retry_after))).run_once(NOW)
    assert _wait(result, NOW) == expected
    assert result.fetched is False
    assert _state(store) == (1, 1, 1, 3)


@pytest.mark.parametrize(
    "failure",
    [
        lambda: _http(429),
        lambda: _http(500),
        lambda: _http(503),
        lambda: cloud.TransportError("sin red"),
    ],
    ids=["429-sin-retry", "500", "503", "red"],
)
def test_failures_back_off_like_the_sync_client(
    store: Any, held: list[Any], failure: Callable[[], Any]
) -> None:
    """§4.3: el intento n espera `uniform(0, min(max, base·2^n))` con el `rng` inyectado."""
    fake = FakeConfig(*(failure() for _ in range(13)))
    client = _client(store, fake, random.Random(41))  # noqa: S311 - rng determinista
    oracle = random.Random(41)  # noqa: S311 - oráculo del rng
    now = NOW
    for n in range(13):
        result = client.run_once(now)
        assert _wait(result, now) == pytest.approx(oracle.uniform(0, min(900, 2**n)), abs=1e-3), n
        assert result.fetched is False
        assert result.sync_unauthorized is False
        now = result.next_attempt_at
    assert _state(store) == (1, 1, 1, 3)
    assert client.run_once(now).fetched is True
    fake.script.append(_http(500))
    now += timedelta(seconds=900)
    assert _wait(client.run_once(now), now) <= 1, "un éxito reinicia el backoff"


@pytest.mark.parametrize("status", [401, 403])
def test_unauthorized_waits_the_maximum_and_is_reported(store: Any, status: int) -> None:
    fake = FakeConfig(_http(status))
    client = _client(store, fake, FixedRandom(0.0))
    result = client.run_once(NOW)
    assert result.sync_unauthorized is True
    assert _wait(result, NOW) == 900
    for seconds in (0, 1, 899):
        client.run_once(NOW + timedelta(seconds=seconds))
    assert fake.calls == 1
    again = client.run_once(NOW + timedelta(seconds=900))
    assert again.sync_unauthorized is False
    assert again.fetched is True


def test_a_denied_route_waits_the_maximum_without_raising(store: Any) -> None:
    fake = FakeConfig(cloud.RouteDenied("ruta denegada"))
    result = _client(store, fake, FixedRandom(0.0)).run_once(NOW)
    assert result.route_denied is True
    assert result.fetched is False
    assert _wait(result, NOW) == 900


def test_a_failure_keeps_the_last_known_version(store: Any) -> None:
    fake = FakeConfig(
        _http(500), _ok("1.1"), _http(500), _http(401), cloud.TransportError("x"), then=_ok("1.2")
    )
    client = _client(store, fake, FixedRandom(0.5))
    now, seen = NOW, []
    for _ in range(6):
        result = client.run_once(now)
        seen.append(result.max_schema_version)
        now = result.next_attempt_at
    # AMBIGÜEDAD S4B-06: antes del primer 200 no se conoce ninguna (`None`).
    assert seen == [None, "1.1", "1.1", "1.1", "1.1", "1.2"]


@pytest.mark.parametrize("error", [sqlite3.OperationalError("disk"), sqlite_store.StoreError("x")])
def test_a_store_error_does_not_escape_and_is_retried(
    store: Any, held: list[Any], error: Exception
) -> None:
    """AMBIGÜEDAD S4B-07: tras un error del store el cliente vuelve por backoff (no en 900 s)
    y el intento siguiente sí suelta los eventos."""

    class Flaky:
        failures = 1

        def __getattr__(self, name: str) -> Any:
            return getattr(store, name)

        def release_version(self, version: str) -> None:
            if self.failures:
                self.failures -= 1
                raise error
            store.release_version(version)

    client = _client(Flaky(), FakeConfig(), FixedRandom(0.5))
    result = client.run_once(NOW)
    assert _wait(result, NOW) == pytest.approx(0.5, abs=1e-3)
    assert _state(store) == (1, 1, 1, 3)
    client.run_once(result.next_attempt_at)
    assert _state(store) == (3, 1, 1, 1)


@pytest.mark.parametrize("first", [_http, _ok], ids=["falla", "200"])
def test_a_clock_correction_never_waits_more_than_the_maximum(store: Any, first: Any) -> None:
    """AMBIGÜEDAD S4B-08: vale ADV-0013-05 (PROTOCOLO §3.5): si el reloj se corrige un día
    hacia atrás, la espera desde la hora nueva no pasa de 900 s."""
    fake = FakeConfig(_http(401) if first is _http else _ok())
    client = _client(store, fake)
    client.run_once(NOW)
    back = NOW - timedelta(days=1)
    result = client.run_once(back)
    assert _wait(result, back) <= 900


def test_version_negotiation_against_the_real_mock_cloud(
    tmp_path: Path, store: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """De punta a punta en proceso: la nube vieja (1.0) retiene un evento 1.2; tras
    actualizarla, `ConfigClient` lo suelta y `SyncClient` lo entrega una sola vez."""
    from guardian_contracts import validate_event

    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    creds = kit.default_creds()
    fa = kit.EventFactory(creds["a"], base=70)
    events = [validate_event(fa.ev()), validate_event(fa.ev("clock.tick"))]
    store.receive_many(events)
    while store.process_inbox():
        pass
    now = NOW
    for version, expected in (("1.0", (0, 1, 0, 1)), ("1.2", (0, 2, 0, 0))):
        server = kit.Cloud(tmp_path / "cloud", WallClock(), creds, max_schema_version=version)
        seen: list[str] = []
        with kb.bridge(server.app, seen) as client:
            transport = _transport(cloud.OutboundPort(client), creds["a"].key)
            result = _client(store, transport).run_once(now)
            assert result.max_schema_version == version
            sync.SyncClient(store, transport, sync.SyncPolicy(), random.Random(1)).run_once(now)  # noqa: S311 - rng determinista
        assert _state(store) == expected
        assert [x for x in seen if not ALLOWED.fullmatch(x)] == []
        assert seen[0] == "GET " + kb.config_path()
        stored = server.stored_ids()
        server.store.close()
        now = result.next_attempt_at
    assert stored == [str(e.event_id) for e in events]
