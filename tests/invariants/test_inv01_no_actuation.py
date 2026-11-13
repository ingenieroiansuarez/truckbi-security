"""INV-01 (a): no existe ningún módulo, símbolo ni dependencia de actuación sobre el vehículo.

(b) y (c) se agregan en el Sprint 4 (puerto de salida instrumentado y lista negativa de
rutas). Ver METODOLOGIA §9 y ADR-0007.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOTS = [ROOT / "packages", ROOT / "apps"]

# Palabras que delatan una ruta de actuación (inglés y español). Incluye CAN crudo de la
# biblioteca estándar (``socket.AF_CAN``), relés, salidas digitales y corte de combustible
# o encendido (ADV-0002-50).
FORBIDDEN_WORDS = re.compile(
    r"actuat|immobili[sz]|inmoviliz|engine[_ ]?cut|cut[_ ]?engine|kill[_ ]?engine|"
    r"starter[_ ]?inhibit|inhibit[_ ]?start|start[_ ]?inhibit|inhib|door[_ ]?lock|lock[_ ]?door|"
    r"jamm(er|ing)|cort(e|ar)[_ ]?(de[_ ]?)?motor|bloque(o|ar)[_ ]?(de[_ ]?)?puerta|"
    r"can[_ ]?write|write[_ ]?can|send[_ ]?can|can[_ ]?send|[ap]f_can|can_raw|"
    r"j1939[_ ]?write|teltonika[_ ]?command|send[_ ]?command|setdigout|"
    r"set[_ ]?dig(ital)?[_ ]?out|digital[_ ]?out|(?<![a-z])relay|kill[_ ]?switch|"
    r"fuel[_ ]?cut|cut[_ ]?fuel|(stop|shutdown|kill)[_ ]?engine|engine[_ ]?(stop|off|kill)|"
    r"(disable|cut|kill)[_ ]?ignition|ignition[_ ]?(cut|kill|disable)|"
    # Dispositivos de bus o serial y carga dinámica de módulos (verificador, N1).
    r"/dev/(tty|can|vcan|serial|gpio|spidev|i2c)|(?<![a-z])vcan\d|__import__|"
    r"(?<![a-z0-9_])(eval|exec)(?![a-z0-9_])",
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
    "scapy",
    "canopen",
    "pyserial",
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


def _docstring_nodes(tree: ast.Module) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        first = node.body[0] if node.body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            ids.add(id(first.value))
    return ids


def _identifiers(source: str) -> list[tuple[int, str]]:
    """Nombres, atributos, definiciones, imports y cadenas del código (sin comentarios ni
    docstrings). Se analiza con ``ast``: un ``#`` dentro de una cadena no corta nada
    (ADV-0002-51)."""
    tree = ast.parse(source)
    skip = _docstring_nodes(tree)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Name):
            found.append((line, node.id))
        elif isinstance(node, ast.Attribute):
            found.append((line, node.attr))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.append((line, node.name))
        elif isinstance(node, ast.arg):
            found.append((line, node.arg))
        elif isinstance(node, ast.keyword):
            found.append((line, node.arg or ""))
        elif isinstance(node, ast.alias):
            found.append((line, node.name))
            if node.asname:
                found.append((line, node.asname))
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append((line, node.module))
        elif (
            isinstance(node, ast.Constant)
            and id(node) not in skip
            and isinstance(node.value, str | bytes)
        ):
            text = node.value if isinstance(node.value, str) else node.value.decode("latin-1")
            found.append((line, text))
    return found


def test_no_actuation_identifiers_in_code() -> None:
    # Sin excepciones por archivo: solo los docstrings y comentarios quedan fuera.
    offenders = [
        f"{path.relative_to(ROOT)}:{line}: {name}"
        for path in _python_sources()
        for line, name in _identifiers(path.read_text(encoding="utf-8"))
        if FORBIDDEN_WORDS.search(name)
    ]
    assert offenders == []


def test_identifier_scan_skips_only_comments_and_docstrings() -> None:
    src = (
        '"""Prohibido: send_can_frame."""\n'
        "# immobilize\n"
        'TAG = "#"; send_can_frame(bus)\n'
        'def f():\n    """door_lock"""\n    return b\'immobilize\'\n'
    )
    hits = [n for _, n in _identifiers(src) if FORBIDDEN_WORDS.search(n)]
    assert hits == ["send_can_frame", "immobilize"]


def test_detector_catches_known_bad_names() -> None:
    for bad in (
        "EngineCut",
        "send_can_frame",
        "immobilize",
        "inmovilizar",
        "door_lock",
        "SETDIGOUT",
        "AF_CAN",
        "CAN_RAW",
        "can_send",
        "cortar_motor",
        "corte_motor",
        "inhibir_arranque",
        "bloquear_puertas",
        "kill_switch",
        "fuel_cut",
        "engine_stop",
        "stop_engine",
        "disable_ignition",
        "starter_relay_off",
        "set_digital_output",
        "/dev/ttyUSB0",
        "/dev/can0",
        "vcan0",
        "__import__",
        "eval",
        "exec",
    ):
        assert FORBIDDEN_WORDS.search(bad), bad
    for ok in (
        "candidate",
        "scan",
        "cancel",
        "lockfile",
        "clock",
        "door_opened",
        "stdout",
        "ignition.off",
        "canonical_bytes",
        "evaluate_rules",
        "executor",
        "compile",
        "/dev/null",
    ):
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
