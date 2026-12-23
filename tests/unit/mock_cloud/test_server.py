"""L1 (autor): `server.read_registry`, `_env` y los bordes de `/config` y `/status`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb
from guardian_mock_cloud import CloudStore, _env, create_app, server

KEY = kit.b64url(kit.Key.generate().public_raw)


def _entry(**changes: Any) -> dict[str, Any]:
    return {
        "device_id": "sim-edge-01",
        "tenant_id": "sim-tenant",
        "vehicle_id": "sim-vehicle-01",
        "public_key": KEY,
        "authorized_device_ids": ["sim-edge-01"],
        **changes,
    }


def _write(tmp_path: Path, data: Any) -> Path:
    path = tmp_path / "registry.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_reads_every_field(tmp_path: Path) -> None:
    (record,) = server.read_registry(_write(tmp_path, [_entry()]))
    assert (record.device_id, record.tenant_id, record.vehicle_id) == (
        "sim-edge-01",
        "sim-tenant",
        "sim-vehicle-01",
    )
    assert kit.b64url(record.public_key) == KEY
    assert record.authorized_device_ids == frozenset({"sim-edge-01"})


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({}, "el registro es una lista JSON con al menos un dispositivo"),
        ([], "el registro es una lista JSON con al menos un dispositivo"),
        ([_entry(), _entry()], "el registro repite un device_id"),
        (
            [_entry(), _entry(private_key="secreto")],
            "registro[1]: los campos son ['authorized_device_ids', 'device_id', 'public_key',"
            " 'tenant_id', 'vehicle_id']",
        ),
        (
            [_entry(tenant_id="")],
            "registro[0]: device_id, tenant_id, vehicle_id son identificadores del contrato",
        ),
        (
            [_entry(authorized_device_ids=[1])],
            "registro[0]: authorized_device_ids es una lista de identificadores",
        ),
        (
            [_entry(authorized_device_ids=["sim-device-01"])],
            "registro[0]: authorized_device_ids incluye el propio device_id",
        ),
        (
            [_entry(public_key=kit.b64url(b"\xec" + b"\xff" * 31))],
            "registro[0]: public_key no es la llave de nadie",
        ),
        (
            [_entry(public_key=KEY + "=")],
            "registro[0]: public_key son 32 bytes en base64url sin relleno",
        ),
    ],
)
def test_errors_name_the_position_and_not_the_content(
    tmp_path: Path, data: Any, message: str
) -> None:
    with pytest.raises(ValueError, match=r".") as info:
        server.read_registry(_write(tmp_path, data))
    assert str(info.value) == message


def test_a_required_variable_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUARDIAN_X", "")
    with pytest.raises(RuntimeError) as info:
        _env.required("GUARDIAN_X")
    assert str(info.value) == "falta la variable de entorno GUARDIAN_X"
    monkeypatch.setenv("GUARDIAN_X", "v")
    assert _env.required("GUARDIAN_X") == "v"


@pytest.mark.parametrize(
    "options",
    [{"config_version": -1}, {"heartbeat_timeout_s": 0}, {"heartbeat_timeout_s": float("nan")}],
)
def test_create_app_rejects_bad_options(tmp_path: Path, options: dict[str, Any]) -> None:
    with CloudStore.open(tmp_path / "c.db") as store, pytest.raises(ValueError, match="config_v"):
        create_app(registry=[], store=store, clock=kb.MovableClock(), **options)


def test_no_answer_is_cacheable(tmp_path: Path) -> None:
    cloud = kit.Cloud(tmp_path / "c", kb.MovableClock(), rate_capacity=1)
    replies = [
        kb.request(cloud, kb.config_path()),
        kb.request(cloud, kb.status_path("sim-vehicle-99")),
        kb.request(cloud, kb.config_path()),
        kb.request(cloud, kb.config_path(), sign_with=kit.Key.generate()),
    ]
    cloud.store.close()
    assert [r.status for r in replies] == [200, 403, 429, 401]
    for reply in replies:
        assert reply.headers["cache-control"] == "no-store"
        assert reply.headers["x-content-type-options"] == "nosniff"
    assert replies[2].headers["retry-after"] == "1"
