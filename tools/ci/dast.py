"""DAST con OWASP ZAP contra la nube mock (SPRINT-04-PLAN §7.7): 0 hallazgos altos.

    uv run python tools/ci/dast.py --out /tmp/dast

1. `zap-baseline` contra la nube, sin credencial: lo que ve cualquiera.
2. `zap-api-scan`, activo, a través de un proxy local que firma cada petición con la llave
   sintética del dispositivo (ADR-0018). Sin esa firma todo sería 401 y el escaneo no llegaría
   al código que interpreta el lote, la configuración o el estado.

Los dos escaneos pasan por un proxy local que cuenta lo que respondió la nube; el del baseline no
firma. Además de los hallazgos de ZAP, falla si la nube respondió algún 5xx, si cortó, rechazó o
colgó una petición, si al final ya no responde, o si el escaneo no entró: ninguna petición de
alguna de las tres rutas con 200, o ningún evento aceptado. La nube corre aquí con un límite de
tasa alto: con el normal, casi todo sería 429.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from guardian_mock_cloud import CloudStore, DeviceRecord, create_app

ZAP = (
    "zaproxy/zap-stable:2.17.1"
    "@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c"
)
EDGE, VEHICLE, TENANT = "sim-edge-01", "sim-vehicle-01", "sim-tenant"
ROUTES = (
    ("POST", f"/v1/devices/{EDGE}/events:batch"),
    ("GET", f"/v1/devices/{EDGE}/config"),
    ("GET", f"/v1/vehicles/{VEHICLE}/guardian/status"),
)
NO_REPLY = 0  # la nube recibió la petición y no la respondió
HIGH = 3  # riskcode de ZAP: 0 informativo, 1 bajo, 2 medio, 3 alto
SCAN_TIMEOUT_S = 1500


class RealClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


def heartbeat() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "event_id": str(uuid4()),
        "tenant_id": TENANT,
        "device_id": EDGE,
        "vehicle_id": VEHICLE,
        "boot_id": str(uuid4()),
        "sequence": 1,
        "occurred_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "clock_uncertainty_ms": 0,
        "event_type": "device.heartbeat",
        "source": "edge",
        "payload": {
            "security_state": "NORMAL",
            "connectivity_state": "ONLINE",
            "power_state": "MAIN",
            "health_state": "HEALTHY",
            "config_version": 1,
            "outbox_backlog": 0,
            "uptime_s": 60,
        },
    }


def openapi(base: str) -> dict[str, Any]:
    """Lo mínimo para que ZAP conozca las tres rutas. La nube no publica su OpenAPI."""
    ok = {"200": {"description": "ok"}}

    def path_id(name: str, value: str) -> dict[str, Any]:
        schema = {"type": "string"}
        return {"name": name, "in": "path", "required": True, "schema": schema, "example": value}

    device, vehicle = path_id("device_id", EDGE), path_id("vehicle_id", VEHICLE)
    batch = {"schema": {"type": "object"}, "example": {"events": [heartbeat()]}}
    return {
        "openapi": "3.0.3",
        "info": {"title": "Nube mock de Guardian", "version": "1"},
        "servers": [{"url": base}],
        "paths": {
            "/v1/devices/{device_id}/events:batch": {
                "post": {
                    "operationId": "batch",
                    "parameters": [device],
                    "requestBody": {"required": True, "content": {"application/json": batch}},
                    "responses": ok,
                }
            },
            "/v1/devices/{device_id}/config": {
                "get": {"operationId": "config", "parameters": [device], "responses": ok}
            },
            "/v1/vehicles/{vehicle_id}/guardian/status": {
                "get": {"operationId": "status", "parameters": [vehicle], "responses": ok}
            },
        },
    }


class Signer(ThreadingHTTPServer):
    """Pasa lo que llega a la nube, firmado si hay llave, y cuenta qué respondió."""

    daemon_threads = True

    def __init__(self, signs_with: Ed25519PrivateKey | None, cloud_port: int) -> None:
        super().__init__(("127.0.0.1", 0), _Forward)
        self.signs_with = signs_with
        self.cloud_port = cloud_port
        self.seen: Counter[tuple[str, str, int]] = Counter()
        self.accepted = 0
        self.lock = threading.Lock()


class _Forward(BaseHTTPRequestHandler):
    server: Signer
    protocol_version = "HTTP/1.1"

    def _signature(self, key: Ed25519PrivateKey, path: str, body: bytes) -> dict[str, str]:
        at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        nonce = secrets.token_urlsafe(18)
        digest = hashlib.sha256(body).hexdigest()
        message = "\n".join(("GUARDIAN-REQ-V1", self.command, path, at, nonce, digest))
        signature = key.sign(message.encode("latin-1"))
        return {
            "X-Guardian-Device": EDGE,
            "X-Guardian-Timestamp": at,
            "X-Guardian-Nonce": nonce,
            "X-Guardian-Signature": base64.urlsafe_b64encode(signature).rstrip(b"=").decode(),
        }

    def _forward(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        path = self.path.partition("?")[0]
        drop = {"host", "content-length", "connection", "proxy-connection", "transfer-encoding"}
        headers = {k: v for k, v in self.headers.items() if k.lower() not in drop}
        headers["Content-Length"] = str(len(body))
        if self.server.signs_with is not None:
            headers |= self._signature(self.server.signs_with, path, body)
        cloud = http.client.HTTPConnection("127.0.0.1", self.server.cloud_port, timeout=30)
        try:
            cloud.putrequest(self.command, self.path, skip_accept_encoding=True)
            for name, value in headers.items():
                cloud.putheader(name, value)
        except (http.client.HTTPException, ValueError):
            # Una petición que http.client se niega a armar (ruta con espacios o controles):
            # todavía no se abrió la conexión, así que no dice nada de la nube.
            self.send_error(400)
            return
        try:
            cloud.endheaders(body)
            reply = cloud.getresponse()
            content = reply.read()
        except (http.client.HTTPException, OSError):
            # Aquí la petición ya salió: la nube la cortó, la rechazó o la dejó colgada.
            self._count(path, NO_REPLY)
            self.send_error(502)
            return
        finally:
            cloud.close()
        self._count(path, reply.status, b'"status":"accepted"' in content)
        self.send_response_only(reply.status)
        for name, value in reply.getheaders():
            if name.lower() not in {"connection", "transfer-encoding", "content-length"}:
                self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _count(self, path: str, status: int, accepted: bool = False) -> None:
        with self.server.lock:
            self.server.seen[self.command, path, status] += 1
            self.server.accepted += accepted

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_OPTIONS = do_PATCH = _forward  # noqa: N815
    do_TRACE = _forward  # noqa: N815

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - firma heredada
        """Sin registro por petición: son miles."""


def start_cloud(out: Path, key: Ed25519PrivateKey) -> tuple[uvicorn.Server, int]:
    os.environ["GUARDIAN_ENV"] = "simulation"
    record = DeviceRecord(
        device_id=EDGE,
        tenant_id=TENANT,
        vehicle_id=VEHICLE,
        public_key=key.public_key().public_bytes_raw(),
        authorized_device_ids=frozenset({EDGE}),
    )
    app = create_app(
        registry=[record],
        store=CloudStore.open(out / "cloud.db"),
        clock=RealClock(),
        rate_capacity=1e9,
        rate_refill_per_s=1e6,
    )
    config = uvicorn.Config(app, port=0, log_level="error", server_header=False)
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)  # nosemgrep: arbitrary-sleep (espera a que arranque la nube)
    return server, int(server.servers[0].sockets[0].getsockname()[1])


def zap(out: Path, script: str, *args: str) -> dict[str, Any]:
    """Corre un escaneo empaquetado de ZAP. Sus códigos 1 y 2 son «hubo alertas»; el veredicto
    sale del informe. El 3 es que ZAP falló: ahí no hay escaneo."""
    report = f"{script}.json"
    # nosemgrep: dangerous-subprocess-use-audit (lista de argumentos fija, sin shell)
    result = subprocess.run(  # noqa: S603 - comando fijo
        [
            *("docker", "run", "--rm", "--network", "host", "-v", f"{out}:/zap/wrk"),
            *(ZAP, f"{script}.py", *args, "-J", report, "-z", "-silent"),
        ],
        check=False,
        timeout=SCAN_TIMEOUT_S,
    )
    if result.returncode not in {0, 1, 2}:
        raise RuntimeError(f"{script} terminó con {result.returncode}")
    parsed: dict[str, Any] = json.loads((out / report).read_text("utf-8"))
    return parsed


def alerts(report: dict[str, Any]) -> list[tuple[int, str, int]]:
    return sorted(
        {
            (int(alert["riskcode"]), str(alert["alert"]), len(alert["instances"]))
            for site in report["site"]
            for alert in site["alerts"]
        },
        reverse=True,
    )


def problems(found: list[tuple[int, str, int]], seen: Counter[tuple[str, str, int]]) -> list[str]:
    out = [f"hallazgo alto de ZAP: {name}" for risk, name, _ in found if risk >= HIGH]
    out += [f"{m} {p} respondió {s} ({n} veces)" for (m, p, s), n in seen.items() if s >= 500]
    out += [
        f"{m} {p} quedó sin respuesta ({n} veces)" for (m, p, s), n in seen.items() if s == NO_REPLY
    ]
    out += [f"{m} {p} nunca respondió 200" for m, p in ROUTES if not seen[m, p, 200]]
    return out


def still_alive(signer: Signer) -> bool:
    """La nube responde la configuración, firmada, después de los escaneos."""
    client = http.client.HTTPConnection("127.0.0.1", signer.server_address[1], timeout=60)
    try:
        client.request("GET", ROUTES[1][1])
        return client.getresponse().status == 200
    finally:
        client.close()


def serve(signs_with: Ed25519PrivateKey | None, cloud_port: int) -> tuple[Signer, str]:
    proxy = Signer(signs_with, cloud_port)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    return proxy, f"http://127.0.0.1:{proxy.server_address[1]}"


def main() -> int:
    parser = argparse.ArgumentParser(description="DAST de la nube mock con OWASP ZAP")
    parser.add_argument("--out", type=Path, required=True, help="carpeta nueva para los informes")
    args = parser.parse_args()
    out: Path = args.out.resolve()
    out.mkdir(parents=True)
    out.chmod(0o777)  # ZAP corre con otro usuario y escribe aquí su informe
    key = Ed25519PrivateKey.generate()
    server, port = start_cloud(out, key)
    anyone, open_base = serve(None, port)
    signer, base = serve(key, port)
    (out / "openapi.json").write_text(json.dumps(openapi(base)), encoding="utf-8")
    found = alerts(zap(out, "zap-baseline", "-t", open_base))
    found += alerts(zap(out, "zap-api-scan", "-t", "openapi.json", "-f", "openapi"))
    alive = still_alive(signer)
    server.should_exit = True
    anyone.shutdown()
    signer.shutdown()
    by_status = Counter[int]()
    for (_, _, status), count in signer.seen.items():
        by_status[status] += count
    print("respuestas de la nube al escaneo activo:", dict(sorted(by_status.items())))
    for risk, name, count in found:
        print(f"riesgo {risk}: {name} ({count})")
    failed = problems(found, signer.seen + anyone.seen)
    if not alive:
        failed.append("la nube ya no responde después de los escaneos")
    if not signer.accepted:
        failed.append("la nube no aceptó ningún evento: el escaneo no entró al ingest")
    for problem in failed:
        print(f"DAST FALLA: {problem}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
