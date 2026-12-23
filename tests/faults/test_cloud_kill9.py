"""L4 (G11): kill -9 de la nube mock mientras ingiere lotes con latidos (ADV-0016-11).

Cada iteración arranca la nube en su proceso sobre la misma base, le manda lotes firmados sin
pausa y la mata con SIGKILL tras una espera aleatoria (semilla fija). Al final, todo lote
confirmado está completo y una sola vez, y `heartbeats` dice lo del latido de mayor secuencia.
Iteraciones: la quinta parte de ``GUARDIAN_KILL_ITERATIONS`` (20 en CI), porque cada una arranca
un servidor entero.
"""

from __future__ import annotations

import contextlib
import json
import os
import random
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from _support import cloud_spec_kit as kit
from _support.cloud_server import keypair
from guardian_adapters.cloud import DeviceCredential, HttpCloudTransport, OutboundPort
from guardian_adapters.cloud import TransportError as CloudDown

ITERATIONS = max(1, int(os.environ.get("GUARDIAN_KILL_ITERATIONS", "100")) // 5)
SEED = 20261222


def _spawn(root: Path) -> tuple[subprocess.Popen[bytes], str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {
        **os.environ,
        "GUARDIAN_ENV": "simulation",
        "GUARDIAN_REGISTRY": str(root / "registry.json"),
        "GUARDIAN_CLOUD_DB": str(root / "cloud.db"),
    }
    command = ["uvicorn", "--factory", "guardian_mock_cloud.server:app_from_env"]
    server = subprocess.Popen(
        [sys.executable, "-m", *command, "--port", str(port), "--log-level", "error"], env=env
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(600):
        try:
            assert httpx.get(base, timeout=5).status_code == 404
        except httpx.TransportError:
            assert server.poll() is None, "la nube no arrancó sobre la base que dejó el kill"
            time.sleep(0.05)
        else:
            return server, base
    raise AssertionError("la nube no respondió")


def test_kill9_of_the_cloud_never_loses_or_splits_an_acked_batch(tmp_path: Path) -> None:
    rng = random.Random(SEED)  # noqa: S311 - azar reproducible para el harness, no cripto
    private, public = keypair()
    cred = kit.default_creds()["a"]
    record = {
        "device_id": cred.device_id,
        "tenant_id": cred.tenant_id,
        "vehicle_id": cred.vehicle_id,
        "public_key": kit.b64url(public),
        "authorized_device_ids": [cred.device_id, *cred.sources],
    }
    (tmp_path / "registry.json").write_text(json.dumps([record]), encoding="utf-8")
    events = kit.EventFactory(cred)
    sent: list[list[str]] = []
    acked: list[list[str]] = []

    def traffic(base: str) -> None:
        with httpx.Client(trust_env=False) as client:
            transport = HttpCloudTransport(
                base, DeviceCredential(cred.device_id, private), OutboundPort(client)
            )
            while True:
                batch = [events.ev("device.heartbeat"), events.ev(), events.ev("device.heartbeat")]
                ids = [e["event_id"] for e in batch]
                sent.append(ids)
                try:
                    reply = transport.send_batch([kit.compact(e) for e in batch])
                except CloudDown:
                    return
                if reply.status == 429:  # un equipo rápido llega al límite por dispositivo
                    time.sleep(0.02)
                    continue
                assert [a.status for a in reply.acks] == ["accepted"] * 3
                acked.append(ids)

    for _ in range(ITERATIONS):
        server, base = _spawn(tmp_path)
        sender = threading.Thread(target=traffic, args=(base,))
        sender.start()
        time.sleep(rng.uniform(0.02, 0.6))
        server.send_signal(signal.SIGKILL)
        assert server.wait(30) == -signal.SIGKILL
        sender.join(60)
        assert not sender.is_alive()

    assert len(acked) >= ITERATIONS, "la nube casi no confirmó: el test no prueba nada"
    with contextlib.closing(sqlite3.connect(tmp_path / "cloud.db")) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        stored = [str(r[0]) for r in conn.execute("SELECT event_id FROM events")]
        beats = conn.execute("SELECT sequence, canonical FROM heartbeats").fetchall()
        (last,) = conn.execute(
            "SELECT canonical FROM events WHERE event_type = 'device.heartbeat'"
            " ORDER BY sequence DESC LIMIT 1"
        )
    assert len(stored) == len(set(stored))
    kept = set(stored)
    assert all(kept.issuperset(ids) for ids in acked), "se perdió un lote confirmado"
    assert all(len(kept.intersection(ids)) in {0, 3} for ids in sent), "un lote quedó a medias"
    assert beats == [(json.loads(last[0])["sequence"], last[0])]
