"""P4 de QUALITY_GATES §3: 250 dispositivos virtuales contra la nube mock, con k6.

    uv run python tools/perf/cloud_load.py --seconds 60 --out /tmp/p4.json

1. Arma el plan: lotes firmados de antemano (ADR-0018) con eventos sintéticos, 1 % de eventos
   duplicados, 5 % de lotes reintentados (firma y nonce nuevos) y sondas de cruce de tenants.
2. Levanta la nube como en la imagen (`uvicorn --factory`, base en disco) y corre k6 a ritmo
   constante: la petición `i` sale en su segundo, dentro de la ventana de su firma.
3. Abre la base de la nube y la compara con el plan: exactamente una copia de cada evento, cada
   una en su tenant, y nada de lo que mandaron las sondas.

Las llaves privadas nunca se escriben: al disco solo va el plan firmado y el registro público.
k6 corre en un contenedor fijado por digest; hace falta Docker.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
import random
import secrets
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

K6 = "grafana/k6:2.4.0@sha256:d41bb79cd8de5a7ad619b53570e3712633e8bff0937010a5c6c57a4747e7a276"
SCRIPT = Path(__file__).with_name("cloud_load.k6.js")
DEVICES = 250
EVENTS_PER_BATCH = 10
RATE_PER_S = 25  # un lote por dispositivo cada 10 s: 250 eventos/s en total
DUPLICATES = 0.01
RETRIES = 0.05
PROBES = 0.02
P95_MS = 300.0
MAX_ERROR_RATE = 0.001
WARM_UP = timedelta(seconds=8)  # de armar el plan a la primera petición


@dataclass
class Device:
    number: int
    signer: Ed25519PrivateKey = field(default_factory=Ed25519PrivateKey.generate)
    sequence: int = 0
    sent: list[bytes] = field(default_factory=list)

    @property
    def edge(self) -> str:
        return f"sim-edge-{self.number:03d}"

    @property
    def sensor(self) -> str:
        return f"sim-device-{self.number:03d}"

    @property
    def vehicle(self) -> str:
        return f"sim-vehicle-{self.number:03d}"

    @property
    def tenant(self) -> str:
        return f"sim-tenant-{self.number % 5}"

    def record(self) -> dict[str, Any]:
        public = self.signer.public_key().public_bytes_raw()
        return {
            "device_id": self.edge,
            "tenant_id": self.tenant,
            "vehicle_id": self.vehicle,
            "public_key": base64.urlsafe_b64encode(public).rstrip(b"=").decode(),
            "authorized_device_ids": [self.edge, self.sensor],
        }

    def event(self, at: datetime) -> bytes:
        self.sequence += 1
        event = {
            "schema_version": "1.0",
            "event_id": f"00000000-0000-4000-8{self.number:03x}-{self.sequence:012x}",
            "tenant_id": self.tenant,
            "device_id": self.sensor,
            "vehicle_id": self.vehicle,
            "boot_id": f"00000000-0000-4000-9{self.number:03x}-000000000000",
            "sequence": self.sequence,
            "occurred_at": _ts(at),
            "clock_uncertainty_ms": 0,
            "event_type": "ignition.changed",
            "source": "simulation",
            "payload": {"ignition_on": self.sequence % 2 == 0},
        }
        return json.dumps(event, separators=(",", ":")).encode()


@dataclass
class Plan:
    requests: list[dict[str, Any]]
    registry: list[dict[str, Any]]
    expected: set[tuple[str, str, str]]  # (tenant, vehículo, event_id)
    duplicates: int
    retries: int
    probes: int


def _ts(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _signed(  # noqa: PLR0913, PLR0917 - los campos de una petición firmada
    device: Device, method: str, path: str, body: bytes, at: datetime, kind: str
) -> dict[str, Any]:
    nonce = secrets.token_urlsafe(18)
    digest = hashlib.sha256(body).hexdigest()
    message = "\n".join(("GUARDIAN-REQ-V1", method, path, _ts(at), nonce, digest))
    signature = base64.urlsafe_b64encode(device.signer.sign(message.encode())).rstrip(b"=").decode()
    return {
        "kind": kind,
        "method": method,
        "path": path,
        "body": body.decode(),
        "status": 403 if kind == "probe" else 200,
        "headers": {
            "Content-Type": "application/json",
            "X-Guardian-Device": device.edge,
            "X-Guardian-Timestamp": _ts(at),
            "X-Guardian-Nonce": nonce,
            "X-Guardian-Signature": signature,
        },
    }


def _batch(events: list[bytes]) -> bytes:
    return b'{"events":[' + b",".join(events) + b"]}"


def _probe(rng: random.Random, device: Device, other: Device, at: datetime) -> dict[str, Any]:
    """Un intento de leer o escribir en el vehículo de otro tenant: siempre 403."""
    if rng.random() < 0.5:
        path = f"/v1/vehicles/{other.vehicle}/guardian/status"
        return _signed(device, "GET", path, b"", at, "probe")
    foreign = json.loads(other.event(at))
    other.sequence -= 1
    foreign["event_id"] = f"00000000-0000-4000-a000-{secrets.randbits(48):012x}"
    body = _batch([json.dumps(foreign, separators=(",", ":")).encode()])
    return _signed(device, "POST", f"/v1/devices/{device.edge}/events:batch", body, at, "probe")


def make_plan(seconds: int, start: datetime, seed: int = 4) -> Plan:
    rng = random.Random(seed)  # noqa: S311 - mezcla reproducible, no criptografía
    devices = [Device(n) for n in range(DEVICES)]
    plan = Plan([], [d.record() for d in devices], set(), 0, 0, 0)
    turn = 0
    while len(plan.requests) < seconds * RATE_PER_S:
        at = start + timedelta(seconds=len(plan.requests) / RATE_PER_S)
        device = devices[turn % DEVICES]
        turn += 1
        if rng.random() < PROBES:
            other = devices[(device.number + rng.randrange(1, 5)) % DEVICES]
            plan.requests.append(_probe(rng, device, other, at))
            plan.probes += 1
            continue
        events = []
        for _ in range(EVENTS_PER_BATCH):
            if device.sent and rng.random() < DUPLICATES:
                events.append(rng.choice(device.sent))
                plan.duplicates += 1
            else:
                events.append(device.event(at))
        device.sent = events
        plan.expected.update(
            (device.tenant, device.vehicle, json.loads(e)["event_id"]) for e in events
        )
        path, body = f"/v1/devices/{device.edge}/events:batch", _batch(events)
        plan.requests.append(_signed(device, "POST", path, body, at, "batch"))
        if rng.random() < RETRIES and len(plan.requests) < seconds * RATE_PER_S:
            # Un ACK perdido: el mismo lote otra vez, con firma y nonce nuevos.
            plan.requests.append(_signed(device, "POST", path, body, at, "retry"))
            plan.retries += 1
    return plan


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _wait_ready(port: int, server: subprocess.Popen[bytes]) -> None:
    for _ in range(200):
        if server.poll() is not None:
            raise RuntimeError("la nube no arrancó")
        probe = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            probe.request("GET", "/")
            probe.getresponse()
        except OSError:
            time.sleep(0.05)  # nosemgrep: arbitrary-sleep (espera a que arranque la nube)
        else:
            return
        finally:
            probe.close()
    raise RuntimeError("la nube no respondió")


def _run_k6(work: Path, port: int, seconds: int) -> dict[str, Any]:
    out = work / "out"
    out.mkdir()
    out.chmod(0o777)  # k6 corre con otro usuario; aquí solo escribe su resumen
    # nosemgrep: dangerous-subprocess-use-audit (lista de argumentos fija, sin shell)
    subprocess.run(  # noqa: S603 - comando fijo
        [
            *("docker", "run", "--rm", "--network", "host", "--read-only", "--cap-drop", "ALL"),
            *("-v", f"{work / 'plan.json'}:/work/plan.json:ro"),
            *("-v", f"{SCRIPT}:/work/script.js:ro", "-v", f"{out}:/out"),
            *("-e", f"BASE=http://127.0.0.1:{port}"),
            *("-e", f"RATE={RATE_PER_S}", "-e", f"SECONDS={seconds}"),
            *(K6, "run", "--quiet", "--no-usage-report", "/work/script.js"),
        ],
        check=True,
        timeout=seconds + 120,
    )
    summary: dict[str, Any] = json.loads((out / "summary.json").read_text("utf-8"))
    return summary


def compare(db: Path, plan: Plan) -> dict[str, int]:
    """Lo guardado contra el plan. La tabla no admite dos copias de un evento: si la nube
    aplica uno dos veces, lo delata el conteo de ``accepted`` (``failures``)."""
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT tenant_id, vehicle_id, event_id FROM events").fetchall()
        anomalies = conn.execute("SELECT count(*) FROM anomalies").fetchone()[0]
    conn.close()
    stored = [(str(t), str(v), str(e)) for t, v, e in rows]
    return {
        "stored": len(stored),
        "missing": len(plan.expected - set(stored)),
        "duplicated": len(stored) - len(set(stored)),
        "foreign": len(set(stored) - plan.expected),
        "anomalies": int(anomalies),
    }


def run(seconds: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="guardian-p4-") as tmp:
        work = Path(tmp)
        work.chmod(0o755)
        plan = make_plan(seconds, datetime.now(UTC) + WARM_UP)
        (work / "plan.json").write_text(json.dumps(plan.requests), encoding="utf-8")
        (work / "registry.json").write_text(json.dumps(plan.registry), encoding="utf-8")
        port = _free_port()
        env = {
            **os.environ,
            "GUARDIAN_ENV": "simulation",
            "GUARDIAN_REGISTRY": str(work / "registry.json"),
            "GUARDIAN_CLOUD_DB": str(work / "cloud.db"),
        }
        command = ["uvicorn", "--factory", "guardian_mock_cloud.server:app_from_env"]
        # nosemgrep: dangerous-subprocess-use-audit (lista de argumentos fija, sin shell)
        server = subprocess.Popen(  # noqa: S603 - comando fijo
            [sys.executable, "-m", *command, "--port", str(port), "--log-level", "warning"],
            env=env,
        )
        try:
            _wait_ready(port, server)
            k6 = _run_k6(work, port, seconds)
        finally:
            server.terminate()
            server.wait(timeout=30)
        cloud = compare(work / "cloud.db", plan)
    return {
        "profile": "P4",
        "devices": DEVICES,
        "seconds": seconds,
        "requests": len(plan.requests),
        "duplicated_events_sent": plan.duplicates,
        "distinct_events_sent": len(plan.expected),
        "retried_batches": plan.retries,
        "cross_tenant_probes": plan.probes,
        "k6": k6,
        "cloud": cloud,
    }


def repeated(seconds: int, reps: int) -> dict[str, Any]:
    """Varias corridas para la regla de regresión de QUALITY_GATES §0: la mediana del p95 y su
    intervalo del 95 %, con el mismo bootstrap que las demás líneas base."""
    from reducer_load import bootstrap_ci  # noqa: PLC0415 - vecino, solo en sys.path como programa

    runs = [run(seconds) for _ in range(reps)]
    samples = [float(r["k6"]["p95_ms"]) for r in runs]
    return {
        "profile": "P4",
        "metric": "batch_p95_ms",
        "seconds_per_rep": seconds,
        "reps": reps,
        "median": statistics.median(samples),
        "ci95": list(bootstrap_ci(samples)),
        "samples": samples,
        "runs": runs,
    }


def failures(report: dict[str, Any], factor: float) -> list[str]:
    k6, cloud = report["k6"], report["cloud"]
    checks = {
        f"p95 {k6['p95_ms']:.1f} ms > {P95_MS * factor:.0f} ms": k6["p95_ms"] > P95_MS * factor,
        f"errores {k6['error_rate']:.4%}": k6["error_rate"] >= MAX_ERROR_RATE,
        # Cada evento se aplica una sola vez: tantos «accepted» como eventos distintos.
        f"aplicados {k6['accepted']} de {report['distinct_events_sent']}": k6["accepted"]
        != report["distinct_events_sent"],
        f"salieron {k6['requests']} de {report['requests']}": k6["requests"] != report["requests"],
        **{
            f"{name}: {cloud[name]}": cloud[name] != 0
            for name in ("missing", "duplicated", "foreign", "anomalies")
        },
    }
    return [message for message, failed in checks.items() if failed]


def main() -> int:
    parser = argparse.ArgumentParser(description="P4: ingesta de la nube mock con k6")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--reps", type=int, default=1, help="5 para una línea base")
    parser.add_argument("--factor", type=float, default=2.0, help="holgura del p95 (2 alojado)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = run(args.seconds) if args.reps == 1 else repeated(args.seconds, args.reps)
    text = json.dumps(report, indent=2)
    print(text)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    problems = [p for r in report.get("runs", [report]) for p in failures(r, args.factor)]
    for problem in problems:
        print(f"P4 FALLA: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
