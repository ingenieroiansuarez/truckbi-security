"""Especificación de `guardian_mock_cloud.server:app_from_env` (SPRINT-04-PLAN §7.7, solo la
fábrica de la app; Docker, ZAP y carga van aparte).

Fuente: §7.7 ("Lee del entorno `GUARDIAN_REGISTRY` (JSON con las llaves públicas) y
`GUARDIAN_CLOUD_DB`; si falta algo o el registro es inválido, no arranca") y ADR-0018 (qué guarda
el registro).

AMBIGÜEDAD S4B-18: el plan no dice si `GUARDIAN_REGISTRY` es el JSON o la ruta de un archivo, ni
la forma del JSON. El test acepta cualquiera de las combinaciones de `_SHAPES` (los campos son
los de `DeviceRecord`) y exige que al menos una arranque; los casos de error usan esa misma.

Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import importlib
import itertools
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from _support.cloud_server import WallClock

pytestmark = pytest.mark.spec

REGISTRY, DATABASE = "GUARDIAN_REGISTRY", "GUARDIAN_CLOUD_DB"
_CARRIERS = ("file", "inline")
_WRAPPERS: dict[str, Callable[[list[dict[str, Any]]], Any]] = {
    "list": lambda records: records,
    "devices": lambda records: {"devices": records},
    "by_id": lambda records: {r["device_id"]: r for r in records},
    "by_id_bare": lambda records: {
        r["device_id"]: {k: v for k, v in r.items() if k != "device_id"} for r in records
    },
}
_KEYS: dict[str, Callable[[bytes], str]] = {"b64url": kit.b64url, "hex": bytes.hex}
_SHAPES = tuple(itertools.product(_CARRIERS, _WRAPPERS, _KEYS))
CREDS = kit.default_creds()


def _records(encode: Callable[[bytes], str]) -> list[dict[str, Any]]:
    return [
        {
            "device_id": c.device_id,
            "tenant_id": c.tenant_id,
            "vehicle_id": c.vehicle_id,
            "public_key": encode(c.key.public_raw),
            "authorized_device_ids": sorted(c.authorized),
        }
        for c in CREDS.values()
    ]


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[], Any]:
    app_from_env: Callable[[], Any] = importlib.import_module(
        "guardian_mock_cloud.server"
    ).app_from_env
    monkeypatch.delenv(REGISTRY, raising=False)
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    monkeypatch.setenv(DATABASE, str(tmp_path / "cloud.db"))
    return app_from_env


def _set_registry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, carrier: str, text: str) -> None:
    if carrier == "inline":
        monkeypatch.setenv(REGISTRY, text)
        return
    path = tmp_path / "registry.json"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setenv(REGISTRY, str(path))


@pytest.fixture
def started(
    factory: Callable[[], Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[Any, tuple[str, str, str]]:
    errors = []
    for shape in _SHAPES:
        carrier, wrapper, key = shape
        text = json.dumps(_WRAPPERS[wrapper](_records(_KEYS[key])))
        _set_registry(monkeypatch, tmp_path, carrier, text)
        try:
            return factory(), shape
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - se busca la forma que arranca
            errors.append(f"{shape}: {type(exc).__name__}")
    pytest.fail(f"ninguna forma razonable del registro arranca: {errors}")


def _refuses(factory: Callable[[], Any]) -> None:
    with pytest.raises((Exception, SystemExit)):
        factory()


def _cloud(app: Any) -> Any:
    """Un `kit.Cloud` sin store propio: solo para firmar peticiones contra `app`."""
    cloud = object.__new__(kit.Cloud)
    cloud.creds, cloud.clock, cloud.app = CREDS, WallClock(), app
    cloud.nonce = kit.NonceSource()
    return cloud


def test_app_from_env_serves_the_registered_devices(
    started: tuple[Any, tuple[str, str, str]], tmp_path: Path
) -> None:
    cloud = _cloud(started[0])
    fa = kit.EventFactory(CREDS["a"], base=80)
    assert kb.statuses(cloud.send([fa.ev(), fa.ev("device.heartbeat")])) == ["accepted"] * 2
    config = kb.request(cloud, kb.config_path())
    assert config.json() == {"config_version": 1, "max_schema_version": "1.2"}
    status = kb.request(cloud, kb.status_path()).json()
    assert status["connectivity"]["state"] == "ONLINE"
    assert kb.request(cloud, kb.config_path("sim-edge-02"), cred="b").status == 200
    assert kb.request(cloud, kb.config_path("sim-edge-02")).status == 403
    assert kb.request(cloud, kb.config_path(), sign_with=kit.Key.generate()).status == 401
    assert (tmp_path / "cloud.db").is_file()


def test_a_second_start_keeps_the_data(
    factory: Callable[[], Any], started: tuple[Any, tuple[str, str, str]]
) -> None:
    fa = kit.EventFactory(CREDS["a"], base=81)
    event = fa.ev()
    first = _cloud(started[0])
    assert kb.statuses(first.send([event])) == ["accepted"]
    second = _cloud(factory())
    second.nonce = kit.NonceSource("again")
    assert kb.statuses(second.send([event])) == ["duplicate"]


def test_production_is_the_default(started: tuple[Any, tuple[str, str, str]]) -> None:
    """PROTOCOLO §1: sin `GUARDIAN_ENV=simulation` no se acepta `source: simulation`."""
    fa = kit.EventFactory(CREDS["a"], base=82)
    assert kb.statuses(_cloud(started[0]).send([fa.ev(source="simulation")])) == ["rejected"]


@pytest.mark.parametrize("missing", [REGISTRY, DATABASE])
@pytest.mark.parametrize("empty", [False, True])
def test_a_missing_variable_does_not_start(
    factory: Callable[[], Any],
    started: tuple[Any, tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
    missing: str,
    empty: bool,
) -> None:
    if empty:
        monkeypatch.setenv(missing, "")
    else:
        monkeypatch.delenv(missing)
    _refuses(factory)


@pytest.mark.parametrize("carrier", _CARRIERS)
@pytest.mark.parametrize("text", ["", "not json", "3", "null", '"x"', '[{"device_id": "x"}]'])
def test_an_unreadable_registry_does_not_start(
    factory: Callable[[], Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    carrier: str,
    text: str,
) -> None:
    _set_registry(monkeypatch, tmp_path, carrier, text)
    _refuses(factory)


def test_a_registry_path_that_does_not_exist_does_not_start(
    factory: Callable[[], Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(REGISTRY, str(tmp_path / "no-existe.json"))
    _refuses(factory)


@pytest.mark.parametrize(
    "defect",
    [
        {"public_key": None},
        {"public_key": ""},
        {"public_key": "AAAA"},
        {"public_key": "no es una llave!"},
        {"public_key": 3},
        {"tenant_id": None},
        {"vehicle_id": None},
        {"vehicle_id": 7},
        {"authorized_device_ids": "sim-edge-01"},
    ],
    ids=lambda d: "-".join(f"{k}={v}" for k, v in d.items()),
)
def test_an_invalid_record_does_not_start(
    factory: Callable[[], Any],
    started: tuple[Any, tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    defect: dict[str, Any],
) -> None:
    """Un registro válido salvo por un campo que falta (`None`) o está mal."""
    carrier, wrapper, key = started[1]
    records = _records(_KEYS[key])
    records[0] = {k: v for k, v in {**records[0], **defect}.items() if v is not None}
    _set_registry(monkeypatch, tmp_path, carrier, json.dumps(_WRAPPERS[wrapper](records)))
    _refuses(factory)
