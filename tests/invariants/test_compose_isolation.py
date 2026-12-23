"""INV-01 en el despliegue: ningún contenedor puede tocar hardware ni al host.

El Compose de la Fase 1 no declara dispositivos, privilegios, capacidades, espacios de nombres
del host ni montajes del host, y cada servicio repite los candados. La lista de claves
permitidas es positiva: una clave nueva (`devices`, `privileged`, `pid`…) falla aquí primero.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
COMPOSE: dict[str, Any] = yaml.safe_load((DEPLOY / "compose.yaml").read_text("utf-8"))
SERVICES: dict[str, dict[str, Any]] = COMPOSE["services"]
ALLOWED = {
    "image",
    "build",
    "command",
    "depends_on",
    "environment",
    "volumes",
    "networks",
    "dns",
    "network_mode",
    "ports",
    "healthcheck",
    "tmpfs",
    "init",
    "user",
    "read_only",
    "cap_drop",
    "security_opt",
    "pids_limit",
    "mem_limit",
}


def test_the_services_are_the_ones_of_the_plan() -> None:
    assert set(SERVICES) == {"provision", "cloud", "edge"}
    assert set(COMPOSE) == {"name", "x-locked", "services", "networks", "volumes"}


@pytest.mark.parametrize("name", SERVICES)
def test_every_service_is_locked_down(name: str) -> None:
    service = SERVICES[name]
    assert set(service) <= ALLOWED, "clave nueva: revisar INV-01 antes de permitirla"
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["user"] == "10001:10001"
    assert service.get("network_mode", "none") == "none"


@pytest.mark.parametrize("name", SERVICES)
def test_only_named_volumes_are_mounted(name: str) -> None:
    for mount in SERVICES[name].get("volumes", []):
        assert isinstance(mount, str)
        assert mount.split(":", maxsplit=1)[0] in COMPOSE["volumes"], mount
    assert all(v is None for v in COMPOSE["volumes"].values()), "sin opciones de montaje"


def test_only_the_edge_sees_the_private_key() -> None:
    owners = {n for n, s in SERVICES.items() if any("edge-key" in v for v in s.get("volumes", []))}
    assert owners == {"provision", "edge"}
    assert "edge-key:/run/guardian/edge:ro" in SERVICES["edge"]["volumes"]


def test_the_edge_has_no_way_out_and_the_cloud_listens_on_loopback() -> None:
    assert SERVICES["edge"]["networks"] == ["internal"]
    bridge = "com.docker.network.bridge"
    assert COMPOSE["networks"] == {
        "internal": {
            "internal": True,
            "driver_opts": {f"{bridge}.gateway_mode_ipv4": "isolated"},
        },
        "published": {"driver_opts": {f"{bridge}.enable_ip_masquerade": "false"}},
    }
    assert SERVICES["cloud"]["networks"] == ["internal", "published"]
    assert SERVICES["cloud"]["dns"] == ["127.0.0.1"], "nada que resolver fuera"
    published = {n: s["ports"] for n, s in SERVICES.items() if "ports" in s}
    assert published == {"cloud": ["127.0.0.1:${GUARDIAN_CLOUD_PORT:-8080}:8080"]}


def test_the_compose_is_a_simulation_without_secrets() -> None:
    assert SERVICES["cloud"]["environment"] == {
        "GUARDIAN_ENV": "simulation",
        "GUARDIAN_REGISTRY": "/run/guardian/cloud/registry.json",
        "GUARDIAN_CLOUD_DB": "/var/lib/guardian/cloud.db",
    }
    assert all("environment" not in s for n, s in SERVICES.items() if n != "cloud")


def test_the_images_are_pinned_and_never_run_as_root() -> None:
    lines = (DEPLOY / "Dockerfile").read_text("utf-8").splitlines()
    froms = [line.split() for line in lines if line.startswith("FROM ")]
    stages = {f[-1] for f in froms}
    external = [f[1] for f in froms if f[1] not in stages]
    assert external
    assert all("@sha256:" in image for image in external)
    users = [line for line in lines if line.startswith("USER ")]
    assert users == ["USER 10001:10001"]
