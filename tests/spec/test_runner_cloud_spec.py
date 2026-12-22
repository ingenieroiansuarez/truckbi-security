"""Especificación del runner y la CLI con nube.

Fuente: SPRINT-04-PLAN §7.5 y §7.6, ESCENARIOS §1 y §2 (S13, S18), §4.3 (backoff) y METODOLOGIA
§9 (INV-01 b, INV-05, INV-06).

API que se espera: `run_scenario(..., cloud: Transport | None = None)` y `RunReport.cloud`, con
`CloudReport(attempts, failed_attempts, synced, lost, duplicated)`; la CLI con `--cloud-url` y
`--device-key`.

El transporte del test anota lo que llegó a la nube y lo que respondió, y es el oráculo de
`CloudReport`. Casi todo corre con `replays=1` para que la suite sea rápida.

Ambigüedades S4B-11, S4B-12 y S4B-14 a S4B-17 (ver cada test y el informe).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import copy
import io
import json
import socket
import tempfile
from collections.abc import Callable, Iterator, Sequence
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from _support.cloud_server import Server, WallClock
from guardian_contracts import validate_scenario
from guardian_edge.runner import EPOCH, run_scenario

pytestmark = pytest.mark.spec

DAY = 86_400
BATCH_LINE = f"POST {kit.batch_path(kb.EDGE)}"


def _run(data: dict[str, Any], cloud: Any = None, replays: int = 1) -> Any:
    scenario = validate_scenario(copy.deepcopy(data))
    with kb.time_limit(30):
        if cloud is None:
            return run_scenario(scenario, replays=replays)
        return run_scenario(scenario, replays=replays, cloud=cloud)


def _numbers(report: Any) -> tuple[int, int, int]:
    return (report.cloud.synced, report.cloud.lost, report.cloud.duplicated)


def _journal_ids(report: Any) -> list[str]:
    return [str(e.event_id) for e in report.journal]


def _outcome(report: Any) -> tuple[Any, ...]:
    """Lo que INV-06 exige igual con nube, sin nube y con cualquier falla."""
    return (
        report.final_state,
        report.state_hashes[0],
        report.live_state_hash,
        report.transitions,
        report.incidents,
    )


def _expectation(report: Any, name: str = "cloud") -> Any:
    found = [e for e in report.expectations if e.name == name]
    assert len(found) == 1, [e.name for e in report.expectations]
    return found[0]


@pytest.fixture
def mock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[kit.Cloud]:
    """La nube mock real en proceso, en ambiente de simulación."""
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    cloud = kit.Cloud(tmp_path / "cloud", kb.MovableClock())
    yield cloud
    cloud.store.close()


# ---------------------------------------------------------------------------
# Sin nube
# ---------------------------------------------------------------------------


def test_without_a_cloud_the_expectation_stays_pending() -> None:
    """§7.5: "Sin nube queda en `pending` y nunca se da por cumplida". Un escenario sin nube no
    falla por eso (AMBIGÜEDAD S4B-14)."""
    report = _run(kb.scenario_dict([(10, kb.IGNITION)], [kb.fault("offline", 0, 60)]))
    assert report.cloud is None
    assert [e for e in report.expectations if e.name == "cloud"] == []
    assert len([p for p in report.pending if "expect.cloud" in p]) == 1
    assert report.passed is True


def test_a_scenario_without_cloud_has_nothing_pending_about_it() -> None:
    report = _run(kb.scenario_dict([(10, kb.IGNITION)]))
    assert report.cloud is None
    assert [p for p in report.pending if "expect.cloud" in p] == []


# ---------------------------------------------------------------------------
# Con nube y sin fallas
# ---------------------------------------------------------------------------


def test_every_scenario_syncs_with_a_healthy_cloud(
    spec: SimpleNamespace, scenario_path: Path, mock: kit.Cloud
) -> None:
    """§7.5: un escenario sin `cloud` también corre con nube, sin fallas y sin expectativas
    nuevas. Incluye S11 y S12: las fallas del journal no pierden ni duplican en la nube."""
    data = spec.load_json(scenario_path)
    link = kb.CloudLink(mock)
    report = _run(data, link)
    assert report.passed is True, [(e.name, e.detail) for e in report.expectations if not e.ok]
    assert _numbers(report) == (len(report.journal), 0, 0)
    assert sorted(mock.stored_ids()) == sorted(_journal_ids(report))
    assert ("cloud" in {e.name for e in report.expectations}) == ("cloud" in data)
    if "cloud" not in data:
        assert report.cloud.failed_attempts == 0
        assert report.cloud.attempts == link.calls


def test_pending_attempts_run_before_each_event() -> None:
    """§7.5: con la nube sana, lo de t=10 ya salió antes de entregar lo de t=1000, y los
    derivados del incidente salen con su fuente."""
    fake = kb.FakeCloud()
    report = _run(
        kb.scenario_dict([(10, kb.PANIC), (1000, kb.IGNITION)], final="INCIDENT", incidents=1),
        fake,
    )
    late = next(str(e.event_id) for e in report.journal if e.event_type == "ignition.changed")
    early = set(_journal_ids(report)) - {late}
    sent_before = set()
    for batch in fake.batches:
        if late in batch:
            break
        sent_before.update(batch)
    assert early <= sent_before
    assert len(early) >= 3, "pánico, incidente y cambio de seguridad"


def test_the_official_transport_sends_only_batches(
    mock: kit.Cloud, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INV-01 b: con `HttpCloudTransport` y el puerto de salida, lo único que sale del
    recorrido es el lote de eventos."""
    from guardian_adapters.cloud import DeviceCredential, HttpCloudTransport, OutboundPort

    monkeypatch.setattr(mock.clock, "now", WallClock().now)
    seen: list[str] = []
    with kb.bridge(mock.app, seen) as client:
        credential = DeviceCredential(kb.EDGE, mock.creds["a"].key.private_raw)
        transport = HttpCloudTransport("https://mock-cloud.test", credential, OutboundPort(client))
        data = kb.scenario_dict(
            [(10, kb.PANIC)], [kb.fault("ack_lost", 0, 30)], final="INCIDENT", incidents=1
        )
        report = _run(data, transport)
    assert report.passed is True
    assert set(seen) == {BATCH_LINE}
    assert sorted(mock.stored_ids()) == sorted(_journal_ids(report))


def test_three_replays_report_one_traversal(mock: kit.Cloud) -> None:
    """AMBIGÜEDAD S4B-11: con `replays=3` y una misma nube, `CloudReport` describe un recorrido
    (no la suma de los tres) y sigue sin pérdidas ni duplicados."""
    data = kb.scenario_dict([(10, kb.IGNITION), (20, kb.IGNITION)], [kb.fault("http_500", 0, 15)])
    link = kb.CloudLink(mock)
    report = _run(data, link, replays=3)
    assert report.deterministic is True
    assert _numbers(report) == (len(report.journal), 0, 0)
    assert link.accepted_more_than_once == 0
    assert report.passed is True


# ---------------------------------------------------------------------------
# Fallas inyectadas en el reloj virtual
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["offline", "http_429", "http_500", "ack_lost"])
@pytest.mark.parametrize(("seed", "until"), [(1, 60), (2, 1000), (3, 20_000)])
def test_each_fault_fails_the_attempts_of_its_window(kind: str, seed: int, until: int) -> None:
    """Oráculo exacto (AMBIGÜEDAD S4B-12): el primer intento es a la hora del último evento,
    cada reintento corre en su `next_attempt_at`, y el `rng = random.Random(seed)` es solo del
    cliente. `offline`, `http_429` y `http_500` no llegan a la nube; `ack_lost` sí."""
    fake = kb.FakeCloud()
    data = kb.scenario_dict([(0, kb.IGNITION)], [kb.fault(kind, 0, until)], seed=seed)
    report = _run(data, fake)
    failed = kb.backoff_attempts(seed, 0, until)
    assert report.cloud.failed_attempts == failed
    assert report.cloud.attempts == failed + 1
    assert fake.calls == (failed + 1 if kind == "ack_lost" else 1)
    assert _numbers(report) == (1, 0, 0)
    assert report.passed is True


@pytest.mark.parametrize(("start", "end", "fails"), [(0, 10, 0), (10, 10.000001, 1), (11, 99, 0)])
def test_windows_are_half_open(start: float, end: float, fails: int) -> None:
    """`[from, to)`: el intento de t=10 cae en `[10, …)` y no en `[0, 10)`. Una ventana futura
    no hace esperar a un outbox vacío."""
    data = kb.scenario_dict([(10, kb.IGNITION)], [kb.fault("offline", start, end)])
    report = _run(data, kb.FakeCloud())
    assert (report.cloud.attempts, report.cloud.failed_attempts) == (1 + fails, fails)


@pytest.mark.parametrize(("retry", "failed"), [(40, 3), (100, 1), (101, 1), (900, 1), (33, 4)])
def test_429_waits_the_retry_after_of_the_fault(retry: int, failed: int) -> None:
    """Ventana `[0, 100)` con el primer intento en 0: 0, 40, 80 fallan y 120 pasa."""
    data = kb.scenario_dict([(0, kb.IGNITION)], [kb.fault("http_429", 0, 100, retry)])
    report = _run(data, kb.FakeCloud())
    assert (report.cloud.attempts, report.cloud.failed_attempts) == (failed + 1, failed)
    assert _numbers(report) == (1, 0, 0)


def test_retry_after_zero_is_not_an_endless_loop() -> None:
    """AMBIGÜEDAD S4B-15: el schema admite `retry_after_s: 0` y el cliente vuelve "enseguida"
    (§6): en el reloj virtual la hora no avanzaría y la ventana no terminaría nunca. No se fija
    cómo se resuelve, solo que termina y que cada fila queda contada."""
    data = kb.scenario_dict([(0, kb.IGNITION)], [kb.fault("http_429", 0, 5, 0)])
    report = _run(data, kb.FakeCloud())
    assert report.cloud.synced + report.cloud.lost == len(report.journal)
    assert report.cloud.duplicated == 0


def test_a_fault_longer_than_a_day_is_waited_out() -> None:
    """El tope de 24 h cuenta desde el último evento **o la última falla**."""
    data = kb.scenario_dict([(10, kb.IGNITION)], [kb.fault("offline", 0, 3 * DAY)])
    report = _run(data, kb.FakeCloud())
    assert _numbers(report) == (1, 0, 0)
    assert report.passed is True


def test_same_seed_same_cloud_report() -> None:
    data = kb.scenario_dict(
        [(5, kb.PANIC), (500, kb.IGNITION)],
        [kb.fault("http_500", 0, 300), kb.fault("ack_lost", 300, 900)],
        final="INCIDENT",
        incidents=1,
    )
    first, second = (_run(data, kb.FakeCloud()).cloud for _ in range(2))
    assert first == second
    assert first.failed_attempts >= 2


# ---------------------------------------------------------------------------
# Fallas reales, tope y conteos
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "steps",
    [
        [kb.raise_transport_error, kb.raise_transport_error],
        [kb.respond(500), kb.respond(429, 3), kb.respond(503)],
        [kb.respond(401)],
        [kb.raise_route_denied],
    ],
    ids=["red", "5xx y 429", "401", "ruta denegada"],
)
def test_real_failures_are_counted_too(steps: list[Any]) -> None:
    """§7.5: `failed_attempts` son los intentos "con falla inyectada o real"."""
    fake = kb.FakeCloud()
    fake.script = list(steps)
    report = _run(kb.scenario_dict([(10, kb.IGNITION)]), fake)
    assert (report.cloud.attempts, report.cloud.failed_attempts) == (len(steps) + 1, len(steps))
    assert _numbers(report) == (1, 0, 0)


@pytest.mark.parametrize(
    ("always", "low", "high"),
    [
        (kb.raise_transport_error, 96, 2000),
        (kb.respond(500), 96, 2000),
        (kb.respond(401), 96, 98),
        (kb.raise_route_denied, 96, 98),
    ],
    ids=["red", "500", "401", "ruta denegada"],
)
def test_a_dead_cloud_is_reported_as_lost_after_24_hours(
    always: Callable[[Sequence[bytes]], Any], low: int, high: int
) -> None:
    """Tope de 24 h virtuales. Con 401 el cliente vuelve cada 900 s: 96 esperas."""
    fake = kb.FakeCloud()
    fake.always = always
    data = kb.scenario_dict(
        [(10, kb.PANIC)], [kb.fault("offline", 0, 1)], final="INCIDENT", incidents=1
    )
    report = _run(data, fake)
    assert _numbers(report) == (0, len(report.journal), 0)
    assert low <= report.cloud.attempts <= high
    assert report.cloud.failed_attempts == report.cloud.attempts
    assert _expectation(report).ok is False
    assert report.passed is False
    assert _expectation(report, "final").ok is True, "INV-06: el estado no depende de la nube"


def test_held_rows_are_lost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`lost` son las filas que no quedaron `synced`: también las retenidas. Esta nube solo
    acepta 1.0 y los derivados del edge son de una versión mayor."""
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    old = kit.Cloud(tmp_path / "old", kb.MovableClock(), max_schema_version="1.0")
    data = kb.scenario_dict(
        [(10, kb.PANIC)], [kb.fault("offline", 0, 1)], final="INCIDENT", incidents=1
    )
    report = _run(data, kb.CloudLink(old))
    old.store.close()
    newer = [e for e in report.journal if e.schema_version != "1.0"]
    assert newer
    assert _numbers(report) == (len(report.journal) - len(newer), len(newer), 0)
    assert _expectation(report).ok is False


def test_a_cloud_that_stores_twice_is_reported_as_duplicated() -> None:
    """`duplicated` cuenta los `accepted` repetidos aunque la respuesta se haya perdido. Una
    nube que no es idempotente hace fallar la expectativa."""
    fake = kb.FakeCloud(honest=False)
    data = kb.scenario_dict(
        [(0, kb.PANIC)], [kb.fault("ack_lost", 0, 60)], final="INCIDENT", incidents=1
    )
    report = _run(data, fake)
    assert fake.calls >= 2
    assert report.cloud.duplicated == fake.accepted_more_than_once == len(report.journal)
    assert report.cloud.lost == 0
    assert _expectation(report).ok is False
    assert report.passed is False


def test_min_failed_attempts(mock: kit.Cloud) -> None:
    faults = [kb.fault("http_429", 0, 100, 40)]
    for minimum, ok in ((3, True), (4, False)):
        expect = {**kb.CLOUD_OK, "min_failed_attempts": minimum}
        data = kb.scenario_dict([(0, kb.IGNITION)], faults, expect_cloud=expect)
        report = _run(data, kb.FakeCloud())
        assert report.cloud.failed_attempts == 3
        assert _expectation(report).ok is ok
        assert report.passed is ok


# ---------------------------------------------------------------------------
# INV-06 e INV-05
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["S11", "S12", "S03", "S10"])
def test_journal_faults_and_cloud_faults_together(
    spec: SimpleNamespace, mock: kit.Cloud, name: str
) -> None:
    """Crash antes y después del commit, duplicados y desorden, con respuestas perdidas."""
    data = spec.load_json(next(spec.scenarios_dir.glob(f"{name}_*.json")))
    alone = _run(data)
    data["scenario_version"] = "1.1"
    data["cloud"] = {"faults": [kb.fault("ack_lost", 0, 45), kb.fault("http_500", 45, 300)]}
    data["expect"]["cloud"] = dict(kb.CLOUD_OK)
    report = _run(data, kb.CloudLink(mock))
    assert report.passed is True, [(e.name, e.detail) for e in report.expectations if not e.ok]
    assert _outcome(report) == _outcome(alone)
    assert sorted(mock.stored_ids()) == sorted(_journal_ids(report))


_POOL = (
    kb.IGNITION,
    kb.PANIC,
    kb.DOOR,
    ("door.closed", {"door": "driver", "sensor_id": "door-driver"}),
    ("tamper.detected", {"sensor_id": "enclosure-1", "kind": "enclosure_open"}),
    ("connectivity.cellular_lost", {"link": "cellular", "signal_dbm": None}),
    ("connectivity.gnss_lost", {"link": "gnss", "signal_dbm": None}),
    ("connectivity.restored", {"link": "cellular", "signal_dbm": -80}),
    ("power.main_lost", {"main_voltage_mv": 0, "backup_soc_pct": 90}),
)


@settings(
    max_examples=12,
    deadline=None,
    # Sin reducción: cada ejemplo corre dos recorridos y la suite se corre por mutante.
    phases=(Phase.explicit, Phase.reuse, Phase.generate),
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(data=st.data())
def test_inv05_and_inv06_with_random_cloud_faults(
    data: st.DataObject, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con cualquier recorrido y cualquier combinación de fallas: el estado final, las
    transiciones y los incidentes son los de sin nube (INV-06), y la nube mock termina con
    exactamente una copia de cada fila del journal (INV-05)."""
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    gaps = data.draw(st.lists(st.integers(0, 400), min_size=1, max_size=6), label="eventos")
    at, events = 0, []
    for gap in gaps:
        at += gap
        events.append((at, data.draw(st.sampled_from(_POOL))))
    start, faults = 0, []
    for _ in range(data.draw(st.integers(1, 4), label="fallas")):
        start += data.draw(st.integers(0, 200))
        end = start + data.draw(st.integers(1, 500))
        kind = data.draw(st.sampled_from(("offline", "http_429", "http_500", "ack_lost")))
        retry = data.draw(st.sampled_from((None, 1, 60, 900))) if kind == "http_429" else None
        faults.append(kb.fault(kind, start, end, retry))
        start = end
    seed = data.draw(st.integers(0, 10_000), label="seed")
    alone = _run(kb.scenario_dict(events, seed=seed))
    with tempfile.TemporaryDirectory() as tmp:
        cloud = kit.Cloud(Path(tmp) / "c", kb.MovableClock())
        link = kb.CloudLink(cloud)
        report = _run(kb.scenario_dict(events, faults, seed=seed), link)
        stored = cloud.stored_ids()
        cloud.store.close()
    assert _outcome(report) == _outcome(alone)
    assert _numbers(report) == (len(report.journal), 0, 0)
    assert _expectation(report).ok is True
    assert link.accepted_more_than_once == 0
    assert sorted(stored) == sorted(_journal_ids(report))
    assert report.cloud.failed_attempts <= report.cloud.attempts


# ---------------------------------------------------------------------------
# S13 y S18 contra la nube mock
# ---------------------------------------------------------------------------


def _scenario(spec: SimpleNamespace, scenario_id: str) -> dict[str, Any]:
    paths = sorted(spec.scenarios_dir.glob(f"{scenario_id}_*.json"))
    assert len(paths) == 1, f"falta scenarios/{scenario_id}_*.json"
    data: dict[str, Any] = spec.load_json(paths[0])
    return data


@pytest.mark.parametrize("scenario_id", ["S13", "S18"])
def test_s13_and_s18_lose_and_duplicate_nothing(
    spec: SimpleNamespace, mock: kit.Cloud, scenario_id: str
) -> None:
    data = _scenario(spec, scenario_id)
    link = kb.CloudLink(mock)
    report = _run(data, link)
    assert report.passed is True, [(e.name, e.detail) for e in report.expectations if not e.ok]
    assert _expectation(report).ok is True
    assert _numbers(report) == (len(report.journal), 0, 0)
    assert report.cloud.failed_attempts >= 1
    stored = mock.stored_ids()
    assert sorted(stored) == sorted(_journal_ids(report))
    assert len(stored) == len(set(stored))
    assert _outcome(report) == _outcome(_run(data))
    # El incidente del recorrido se ve en el estado del vehículo.
    status = kb.request(mock, kb.status_path()).json()
    assert [i["incident_id"] for i in status["incidents"]] == [
        str(i.incident_id) for i in report.incidents
    ]
    assert status["connectivity"]["state"] == "UNKNOWN", "el runner no emite latidos (§7.8)"


def test_s13_detects_the_incident_while_offline(spec: SimpleNamespace, mock: kit.Cloud) -> None:
    link = kb.CloudLink(mock)
    report = _run(_scenario(spec, "S13"), link)
    assert "unauthorized_entry" in {str(i.kind) for i in report.incidents}
    alerts = [t for t in report.transitions if t.dimension == "security" and t.to_state == "ALERT"]
    assert alerts
    assert alerts[0].at_seconds < 259_200
    created = next(e for e in report.journal if e.event_type == "incident.created")
    assert created.occurred_at < kit.fmt_ts(EPOCH + timedelta(seconds=259_200))
    # Sin red 72 h con una espera máxima de 900 s: al menos un intento cada 15 min.
    assert report.cloud.failed_attempts >= 259_200 // 900


def test_s18_really_exercises_the_lost_ack(spec: SimpleNamespace, mock: kit.Cloud) -> None:
    """AMBIGÜEDAD S4B-16: las tres fallas de S18 tienen que morder. Con `ack_lost` la nube
    procesó algún lote y, al reenviarlo, respondió `duplicate`."""
    link = kb.CloudLink(mock)
    report = _run(_scenario(spec, "S18"), link)
    assert sum(link.duplicates.values()) >= 1
    assert report.cloud.failed_attempts >= 3
    assert "panic" in {str(i.kind) for i in report.incidents}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _cli(*args: str) -> tuple[int, str]:
    from guardian_edge.cli import main

    out = io.StringIO()
    try:
        code = main(["scenario", "run", *args], out)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue()


@pytest.fixture
def key() -> kit.Key:
    return kit.Key.generate()


@pytest.fixture
def key_file(tmp_path: Path, key: kit.Key) -> Path:
    path = tmp_path / "device.key"
    path.write_text(kit.b64url(key.private_raw) + "\n", encoding="ascii")
    path.chmod(0o600)
    return path


@pytest.fixture
def scenario_file(tmp_path: Path) -> Path:
    data = kb.scenario_dict(
        [(10, kb.PANIC)], [kb.fault("http_500", 0, 60)], final="INCIDENT", incidents=1
    )
    path = tmp_path / "S01_spec_cloud_faults.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def online(tmp_path: Path, key: kit.Key, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """La nube mock por HTTP real en 127.0.0.1, con la llave del test registrada."""
    monkeypatch.setenv("GUARDIAN_ENV", "simulation")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    creds = {"a": kit.Cred(kb.EDGE, "sim-tenant", kb.VEHICLE, ("sim-device-01",), key)}
    cloud = kit.Cloud(tmp_path / "online", WallClock(), creds)
    seen: list[str] = []

    async def spy(scope: Any, receive: Any, send: Any) -> None:
        seen.append(f"{scope['method']} {scope['path']}")
        await cloud.app(scope, receive, send)

    with Server(spy) as url:
        yield SimpleNamespace(url=url, cloud=cloud, seen=seen)
    cloud.store.close()


@pytest.mark.parametrize("newline", ["", "\n"])
def test_cli_runs_against_a_real_cloud(
    scenario_file: Path, key_file: Path, key: kit.Key, online: Any, newline: str
) -> None:
    key_file.write_text(kit.b64url(key.private_raw) + newline, encoding="ascii")
    code, out = _cli(
        str(scenario_file), "--json", "--cloud-url", online.url, "--device-key", str(key_file)
    )
    assert code == 0, out
    report = json.loads(out)
    assert set(report["cloud"]) == {
        "attempts",
        "failed_attempts",
        "synced",
        "lost",
        "duplicated",
    }
    assert (report["cloud"]["lost"], report["cloud"]["duplicated"]) == (0, 0)
    assert report["cloud"]["synced"] == len(report["journal"])
    assert report["cloud"]["failed_attempts"] >= 1
    assert "cloud" in {e["name"] for e in report["expectations"]}
    assert sorted(online.cloud.stored_ids()) == sorted(e["event_id"] for e in report["journal"])
    assert set(online.seen) == {BATCH_LINE}, "INV-01 b"
    assert kit.b64url(key.private_raw) not in out


@pytest.mark.parametrize("scenario_id", ["S13", "S18"])
def test_cli_runs_s13_and_s18(
    spec: SimpleNamespace, key_file: Path, online: Any, scenario_id: str
) -> None:
    where = ("--scenarios-dir", str(spec.scenarios_dir), "--replays", "1")
    cloud = ("--cloud-url", online.url, "--device-key", str(key_file))
    code, out = _cli(scenario_id, *where, *cloud)
    assert code == 0, out
    stored = online.cloud.stored_ids()
    assert stored
    assert len(stored) == len(set(stored))


def test_cli_without_a_cloud(scenario_file: Path) -> None:
    """AMBIGÜEDAD S4B-14: sin nube, `cloud` es `null` (o no está) y la expectativa pendiente."""
    code, out = _cli(str(scenario_file), "--json")
    assert code == 0
    report = json.loads(out)
    assert report.get("cloud") is None
    assert any("expect.cloud" in p for p in report["pending"])


def test_cli_with_a_dead_cloud_exits_1(scenario_file: Path, key_file: Path) -> None:
    """AMBIGÜEDAD S4B-17: una nube que no contesta no es un error de uso: son filas `lost`, una
    expectativa fallida y código 1."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{probe.getsockname()[1]}"
        args = ("--cloud-url", url, "--device-key", str(key_file), "--json", "--replays", "1")
        code, out = _cli(str(scenario_file), *args)
    assert code == 1
    report = json.loads(out)
    assert report["cloud"]["lost"] == len(report["journal"])
    assert report["final_state"]["security"] == "INCIDENT"


@pytest.mark.parametrize("only", ["--cloud-url", "--device-key"])
def test_cli_the_two_options_go_together(scenario_file: Path, key_file: Path, only: str) -> None:
    value = "http://127.0.0.1:9" if only == "--cloud-url" else str(key_file)
    code, _ = _cli(str(scenario_file), only, value)
    assert code == 2


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\n",
        b"A" * 42,
        b"A" * 44,
        b"A" * 43 + b"=",
        b"A" * 42 + b"+",
        b"A" * 42 + b"/",
        b"A" * 21 + b"\n" + b"A" * 21,
        b" " + b"A" * 43,
        b"secreto-que-no-se-muestra",
        b"\xff\xfe" + b"A" * 41,
        b"-----BEGIN KEY-----\n" + b"A" * 43 + b"\n",
    ],
)
def test_cli_rejects_a_bad_key_without_showing_it(
    tmp_path: Path, scenario_file: Path, capfd: pytest.CaptureFixture[str], content: bytes
) -> None:
    path = tmp_path / "bad.key"
    path.write_bytes(content)
    path.chmod(0o600)
    code, out = _cli(
        str(scenario_file), "--cloud-url", "http://127.0.0.1:9", "--device-key", str(path)
    )
    shown = capfd.readouterr()
    assert code == 2
    text = out + shown.out + shown.err
    assert "Traceback" not in text
    for piece in ("AAAAAAAA", "secreto-que", "BEGIN KEY"):
        assert piece not in text


@pytest.mark.parametrize("what", ["missing", "directory"])
def test_cli_rejects_an_unreadable_key_file(tmp_path: Path, scenario_file: Path, what: str) -> None:
    path = tmp_path / "no-existe.key" if what == "missing" else tmp_path
    code, _ = _cli(
        str(scenario_file), "--cloud-url", "http://127.0.0.1:9", "--device-key", str(path)
    )
    assert code == 2


def test_fake_cloud_answers_like_the_contract() -> None:
    """Control del doble de este archivo: `accepted` la primera vez, `duplicate` después."""
    fake = kb.FakeCloud()
    raw = json.dumps({"event_id": kit.synth_uuid(1)}).encode()
    first, second = fake.send_batch([raw]), fake.send_batch([raw])
    assert [a.status for a in (*first.acks, *second.acks)] == ["accepted", "duplicate"]
    assert first.acks[0].event_id == UUID(kit.synth_uuid(1))
