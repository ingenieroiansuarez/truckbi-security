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

import pytest

ROOT = Path(__file__).resolve().parents[2]

_PROBE = r"""
import sys


def _install():
    # El hook se instala ANTES de importar ``guardian_*`` (verificación 4: lo que corre
    # al importar era invisible) y sus reglas son constantes del cierre, no globales
    # que el código bajo prueba pueda reescribir.
    import os
    forbidden = (
        "socket.", "subprocess.", "os.posix_spawn", "os.exec", "os.system", "os.fork",
        "os.spawn", "ctypes.", "fcntl.", "mmap.", "urllib.",
    )
    # La stdlib usa estos durante los imports (dataclasses, enum, typing); después de
    # importar, en la fase de ejecución, no tienen por qué aparecer.
    after_import = ("import", "compile", "exec", "sys._getframe")
    write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
    seen = []
    phase = ["import"]

    def hook(event, args):
        if event == "open":
            _path, mode, flags = args
            if (mode and any(c in mode for c in "wax+")) or (flags and flags & write_flags):
                seen.append(f"open-escritura {args[0]!r}")
        elif event.startswith(forbidden):
            seen.append(event)
        elif phase[0] == "run" and event in after_import:
            seen.append(f"{event} {str(args[0])[:60]}")

    sys.addaudithook(hook)
    return seen, phase


def _main():
    # ``seen`` y ``phase`` son locales de esta función, no globales de ``__main__`` que
    # el código bajo prueba pueda reasignar (verificación 5, clase a9).
    SEEN, PHASE = _install()

    import io, json
    from pathlib import Path

    from guardian_contracts import parse_event, serialize_event
    from guardian_edge.cli import main

    root = Path(sys.argv[1])
    scenarios = sorted(str(p) for p in (root / "scenarios").glob("S[0-9][0-9]_*.json"))
    valid = root / "packages/contracts/examples/valid"
    raw = [p.read_bytes() for p in sorted(valid.glob("*.json"))]
    CONTROL = None  # el test de control reemplaza esta línea
    PHASE[0] = "run"
    out = io.StringIO()
    codes = [main(["scenario", "validate", *scenarios], out=out)]
    codes += [main(["scenario", "run", s, "--json"], out=out) for s in scenarios]
    for data in raw:
        serialize_event(parse_event(data))
    sys.stdout.write(json.dumps({"codes": codes, "seen": SEEN, "n": len(scenarios)}))


_main()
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


# Cada control: código inyectado y prefijo del evento que tiene que aparecer (verificación
# 5: con solo "seen no vacío", quitar la regla de import o de exec seguía en verde).
CONTROLS = {
    "socket": (
        "import socket; socket.socket(socket.AF_INET, socket.SOCK_DGRAM).close()",
        "socket.__new__",
    ),
    "escritura": ("import os; open(os.devnull, 'wb').close()", "open-escritura"),
    "proceso": (
        "import subprocess; subprocess.run([sys.executable, '-c', ''], check=True)",
        "subprocess.Popen",
    ),
    "import tardío": ("PHASE[0] = 'run'; import wave", "import wave"),
    "exec": ("PHASE[0] = 'run'; exec(compile('1', 'x', 'eval'))", "exec "),
    "frames": ("PHASE[0] = 'run'; sys._getframe()", "sys._getframe"),
}


def _run(probe: str) -> list[str]:
    result = subprocess.run(
        [sys.executable, "-B", "-c", probe, str(ROOT)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
        env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": ""},
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return json.loads(result.stdout)["seen"]  # type: ignore[no-any-return]


@pytest.mark.parametrize("kind", sorted(CONTROLS))
def test_probe_detects_each_forbidden_capability(kind: str) -> None:
    # El mismo hook sí ve cada capacidad, así que el verde de arriba no es un hook que no
    # mira nada.
    code, expected = CONTROLS[kind]
    probe = _PROBE.replace("CONTROL = None  # el test de control reemplaza esta línea", code)
    assert probe != _PROBE
    seen = _run(probe)
    assert any(s.startswith(expected) for s in seen), (kind, seen)


def test_probe_sees_capabilities_used_at_import_time() -> None:
    # El hook se instala antes de importar ``guardian_*``: un socket abierto en la fase de
    # import también se ve.
    anchor = "    import io, json\n"
    probe = _PROBE.replace(anchor, anchor + "    import socket; socket.socket().close()\n")
    assert probe != _PROBE
    assert "socket.__new__" in _run(probe)
