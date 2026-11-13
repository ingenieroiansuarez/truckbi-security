"""INV-01 en ejecución (adelanto de INV-01 b, Sprint 4): con un *audit hook* de Python,
el runner y la CLI no abren sockets, no lanzan procesos, no cargan librerías nativas y no
abren archivos para escribir mientras reproducen todos los escenarios.

El análisis estático (``test_inv01_no_actuation.py``) no puede cerrar toda vía de Python
a una capacidad del sistema (verificación 3 del PR #2, n8); este test mira lo que de
verdad pasa. Corre en un proceso aparte porque un audit hook no se puede quitar.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_PROBE = r"""
import io, json, os, sys
from pathlib import Path

from guardian_contracts import parse_event, serialize_event
from guardian_edge.cli import main

root = Path(sys.argv[1])
scenarios = sorted(str(p) for p in (root / "scenarios").glob("S[0-9][0-9]_*.json"))
examples = sorted((root / "packages/contracts/examples/valid").glob("*.json"))
raw = [p.read_bytes() for p in examples]

FORBIDDEN = (
    "socket.", "subprocess.", "os.posix_spawn", "os.exec", "os.system", "os.fork",
    "os.spawn", "ctypes.", "_ctypes", "import",
)
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
seen = []


def hook(event, args):
    if event == "open":
        _path, mode, flags = args
        if (mode and any(c in mode for c in "wax+")) or (flags and flags & WRITE_FLAGS):
            seen.append(f"open-escritura {args[0]!r}")
    elif event.startswith(FORBIDDEN):
        seen.append(event)


sys.addaudithook(hook)
out = io.StringIO()
codes = [main(["scenario", "validate", *scenarios], out=out)]
codes += [main(["scenario", "run", s, "--json"], out=out) for s in scenarios]
for data in raw:
    serialize_event(parse_event(data))
sys.stdout.write(json.dumps({"codes": codes, "seen": seen, "n": len(scenarios)}))
"""


def _probe() -> dict[str, object]:
    result = subprocess.run(
        [sys.executable, "-B", "-c", _PROBE, str(ROOT)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
        env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": ""},
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return json.loads(result.stdout)  # type: ignore[no-any-return]


def test_scenarios_run_without_system_capabilities() -> None:
    report = _probe()
    assert report["n"] >= 1
    assert report["codes"] == [0] * (1 + report["n"])  # type: ignore[operator]
    assert report["seen"] == []


def test_probe_detects_a_forbidden_capability() -> None:
    # Control: el mismo hook sí ve un socket y una escritura, así que el verde de arriba
    # no es un hook que no mira nada.
    probe = _PROBE.replace(
        "sys.addaudithook(hook)\n",
        "sys.addaudithook(hook)\n"
        "import socket\n"
        "socket.socket(socket.AF_INET, socket.SOCK_DGRAM).close()\n"
        "open(os.devnull, 'wb').close()\n",
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", probe, str(ROOT)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
        env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": ""},
    )
    assert result.returncode == 0, result.stderr[-2000:]
    seen = json.loads(result.stdout)["seen"]
    assert "socket.__new__" in seen
    assert any(s.startswith("open-escritura") for s in seen)
