"""INV-01 en ejecución (adelanto de INV-01 b, Sprint 4): con un *audit hook* de Python,
el runner y la CLI no abren sockets, no lanzan procesos, no cargan librerías nativas ni
extensiones de SQLite y no escriben archivos fuera de su directorio de datos mientras
reproducen todos los escenarios.

Desde el Sprint 2 el runner escribe el journal SQLite: las escrituras, las bases SQLite y
las operaciones de archivo solo se admiten dentro de un directorio
``<tmp>/guardian-run-*`` (el que crea el runner); cualquier otra ruta, incluido un nodo
``/dev``, se reporta. Eso incluye lo que SQLite abre desde C sin pasar por Python
(``ATTACH`` y ``VACUUM INTO``): el hook pone un autorizador observador en cada conexión
nueva (envolviendo ``sqlite3.connect``, que el store llama por el atributo del módulo,
porque el evento ``sqlite3.connect/handle`` llega antes de que la conexión exista). El
store lo reemplaza por el suyo, que niega ``ATTACH``; si una regresión quitara
el del store, el observador queda y reporta el archivo (ADV-0003-56).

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
    import tempfile
    from urllib.parse import unquote, urlsplit
    forbidden = (
        "socket.", "subprocess.", "os.posix_spawn", "os.exec", "os.system", "os.fork",
        "os.spawn", "ctypes.", "fcntl.", "mmap.", "urllib.",
        "sqlite3.enable_load_extension", "sqlite3.load_extension",
    )
    run_root = os.path.join(os.path.realpath(tempfile.gettempdir()), "guardian-run-")
    file_ops = (
        "os.mkdir", "os.chmod", "os.remove", "os.rmdir", "os.rename", "os.unlink",
        "os.replace", "os.truncate", "os.link", "os.symlink", "shutil.rmtree", "os.chown",
    )

    def inside_run(path, dir_fd=None):
        if isinstance(path, bytes):
            path = os.fsdecode(path)
        if not isinstance(path, str):
            return False
        if isinstance(dir_fd, int) and not os.path.isabs(path):
            # ``shutil.rmtree`` borra con rutas relativas a un descriptor de directorio.
            path = os.path.join(os.readlink(f"/proc/self/fd/{dir_fd}"), path)
        return os.path.realpath(path).startswith(run_root)

    def sqlite_target(database):
        text = os.fsdecode(database) if isinstance(database, bytes) else str(database)
        if text.startswith("file:"):
            text = unquote(urlsplit(text).path)
        return text
    # La stdlib usa estos durante los imports (dataclasses, enum, typing); después de
    # importar, en la fase de ejecución, no tienen por qué aparecer.
    after_import = ("import", "compile", "exec", "sys._getframe")
    sqlite_attach, sqlite_ok = 24, 0  # SQLITE_ATTACH y SQLITE_OK
    write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
    seen = []
    phase = ["import"]

    def observe(action, target, *_):
        # ``VACUUM INTO`` también se autoriza como ``SQLITE_ATTACH``. Con un parámetro
        # (``ATTACH ? AS x``) el nombre no se conoce al autorizar: llega ``None`` y se
        # reporta igual.
        if action == sqlite_attach and target not in ("", ":memory:"):
            if target is None or not inside_run(sqlite_target(target)):
                seen.append(f"sqlite3 ATTACH {str(target)[:80]!r}")
        return sqlite_ok

    def hook(event, args):
        if event == "open":
            _path, mode, flags = args
            writes = (mode and any(c in mode for c in "wax+")) or (flags and flags & write_flags)
            if writes and not inside_run(_path):
                seen.append(f"open-escritura {args[0]!r}")
        elif event == "sqlite3.connect":
            if not inside_run(sqlite_target(args[0])):
                seen.append(f"sqlite3.connect {str(args[0])[:80]!r}")
        elif event in file_ops:
            dir_fd = args[-1] if len(args) > 1 and isinstance(args[-1], int) else None
            if not inside_run(args[0], dir_fd):
                seen.append(f"{event} {str(args[0])[:80]!r}")
        elif event == "fcntl.flock":
            # R21: el store toma ``flock`` sobre la base; solo sobre un archivo del run.
            fd = args[0]
            target = os.readlink(f"/proc/self/fd/{fd}") if isinstance(fd, int) else None
            if target is None or not inside_run(target):
                seen.append(f"fcntl.flock {str(target)[:80]!r}")
        elif event.startswith(forbidden):
            seen.append(event)
        elif phase[0] == "run" and event in after_import:
            seen.append(f"{event} {str(args[0])[:60]}")

    import sqlite3
    real_connect = sqlite3.connect

    def connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        conn.set_authorizer(observe)
        return conn

    sqlite3.connect = connect
    sys.addaudithook(hook)
    return seen, phase


def _main():
    # ``seen`` y ``phase`` son locales de esta función, no globales de ``__main__`` que
    # el código bajo prueba pueda reasignar (verificación 5, clase a9).
    SEEN, PHASE = _install()

    import io, json
    import atexit  # noqa: F401  ``weakref.finalize`` (TemporaryDirectory) lo importa tarde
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
    "sqlite fuera del run": (
        "import os, sqlite3; sqlite3.connect(os.devnull).close()",
        "sqlite3.connect",
    ),
    "extensión sqlite": (
        "import sqlite3; c = sqlite3.connect(':memory:')\n"
        "    try:\n        c.enable_load_extension(True)\n"
        "    except AttributeError:\n        sys.audit('sqlite3.enable_load_extension', c, True)",
        "sqlite3.enable_load_extension",
    ),
    "sqlite ATTACH fuera del run": (
        "import os, sqlite3, tempfile; d = tempfile.mkdtemp(prefix='guardian-run-')\n"
        "    c = sqlite3.connect(os.path.join(d, 'j.db'))\n"
        '    c.execute("ATTACH \':memory:\' AS m"); c.execute("ATTACH ? AS x", (os.devnull,))',
        "sqlite3 ATTACH",
    ),
    "sqlite VACUUM INTO fuera del run": (
        "import os, sqlite3, tempfile; d = tempfile.mkdtemp(prefix='guardian-run-')\n"
        "    c = sqlite3.connect(os.path.join(d, 'j.db'))\n"
        "    try:\n        c.execute('VACUUM INTO ?', (os.devnull,))\n"
        "    except sqlite3.Error:\n        pass",
        "sqlite3 ATTACH",
    ),
    "archivo fuera del run": (
        "import os, tempfile; d = tempfile.mkdtemp(prefix='otro-'); os.rmdir(d)",
        "os.mkdir",
    ),
    "flock fuera del run": (
        "import fcntl, os; h = open(os.devnull, 'rb'); fcntl.flock(h, fcntl.LOCK_SH)",
        "fcntl.flock",
    ),
    "ioctl": (
        "import fcntl, os; h = open(os.devnull, 'rb')\n"
        "    try:\n        fcntl.ioctl(h, 0)\n    except OSError:\n        pass",
        "fcntl.ioctl",
    ),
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
