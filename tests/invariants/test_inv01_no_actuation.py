"""INV-01 (a): no existe ningún módulo, símbolo ni dependencia de actuación sobre el vehículo.

(b) y (c) se agregan en el Sprint 4 (puerto de salida instrumentado y lista negativa de
rutas). Ver METODOLOGIA §9 y ADR-0007.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOTS = [ROOT / "packages", ROOT / "apps"]

# Palabras que delatan una ruta de actuación (inglés y español).
FORBIDDEN_WORDS = re.compile(
    r"actuat|immobili[sz]|inmoviliz|engine[_ ]?cut|cut[_ ]?engine|kill[_ ]?engine|"
    r"starter[_ ]?inhibit|inhibit[_ ]?start|start[_ ]?inhibit|door[_ ]?lock|lock[_ ]?door|"
    r"jamm(er|ing)|corte[_ ]?de[_ ]?motor|bloqueo[_ ]?de[_ ]?puerta|can[_ ]?write|write[_ ]?can|"
    r"send[_ ]?can|j1939[_ ]?write|teltonika[_ ]?command|send[_ ]?command|setdigout",
    re.IGNORECASE,
)
# Librerías que escriben en CAN/J1939 o mandan comandos a equipos de campo.
FORBIDDEN_PACKAGES = {
    "python-can",
    "cantools",
    "canmatrix",
    "j1939",
    "can-j1939",
    "udsoncan",
    "can-isotp",
    "pymodbus",
    "pyvit",
    "caringcaribou",
}


def _python_sources() -> list[Path]:
    return sorted(p for root in SOURCE_ROOTS for p in root.rglob("*.py") if ".venv" not in p.parts)


def test_sources_exist() -> None:
    assert len(_python_sources()) >= 10


def test_no_actuator_package_or_module_names() -> None:
    for root in SOURCE_ROOTS:
        for path in root.rglob("*"):
            rel = path.relative_to(ROOT)
            assert not FORBIDDEN_WORDS.search(path.name), f"nombre prohibido: {rel}"
    assert not (ROOT / "packages" / "actuators").exists()


def test_no_actuation_identifiers_in_code() -> None:
    offenders = []
    for path in _python_sources():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            code = line.split("#", 1)[0]
            if FORBIDDEN_WORDS.search(code):
                offenders.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    # Los docstrings que explican la prohibición son la única excepción permitida.
    allowed = {"packages/adapters/src/guardian_adapters/__init__.py"}
    assert [o for o in offenders if o.split(":", 1)[0] not in allowed] == []


def test_detector_catches_known_bad_names() -> None:
    for bad in (
        "EngineCut",
        "send_can_frame",
        "immobilize",
        "inmovilizar",
        "door_lock",
        "SETDIGOUT",
    ):
        assert FORBIDDEN_WORDS.search(bad), bad
    for ok in ("candidate", "scan", "cancel", "lockfile", "clock", "door_opened"):
        assert not FORBIDDEN_WORDS.search(ok), ok


def test_lockfile_has_no_can_or_command_libraries() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    names = {pkg["name"].lower() for pkg in lock["package"]}
    assert len(names) > 5
    assert names.isdisjoint(FORBIDDEN_PACKAGES), names & FORBIDDEN_PACKAGES


def test_import_linter_contracts_hold() -> None:
    result = subprocess.run(
        [
            str(Path(sys.executable).parent / "lint-imports"),
            "--config",
            str(ROOT / "pyproject.toml"),
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "INV-01 (a)" in result.stdout
    assert "BROKEN" not in result.stdout
    assert "0 broken" in result.stdout
