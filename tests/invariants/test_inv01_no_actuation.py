"""INV-01 (a): no existe ningún módulo, símbolo ni dependencia de actuación sobre el vehículo.

(c), desde el Sprint 4: la lista negativa de rutas del puerto de salida es exactamente la del
plan, y es la única excepción a ``FORBIDDEN_WORDS`` (sus cadenas son lo que se rechaza, no
una ruta de actuación). (b) se comprueba en ``tests/e2e/test_sync_e2e.py`` (todo lo que
sale) y en los specs del transporte. Ver METODOLOGIA §9, ADR-0007 y SPRINT-04-PLAN §4.4.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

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
    r"/dev/+(tty|can|vcan|serial|gpio|spidev|i2c)|(?<![a-z])vcan\d|__import__|"
    r"(?<![a-z0-9_])(eval|exec)(?![a-z0-9_])|"
    # Resolución de nombres desde texto, también en anotaciones de cadena (verif. 5, a4).
    r"importstring|get_type_hints|forwardref",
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


# INV-01 c (SPRINT-04-PLAN §4.4): la lista negativa del puerto de salida. Es la única
# excepción a ``FORBIDDEN_WORDS`` y vale solo para estas cadenas exactas, como elementos de la
# tupla ``NEGATIVE_WORDS`` de ``guardian_adapters/cloud.py``.
NEGATIVE_LIST_FILE = ROOT / "packages/adapters/src/guardian_adapters/cloud.py"
NEGATIVE_LIST = (
    "immobiliz",
    "inmoviliz",
    "engine",
    "ignition",
    "lock",
    "command",
    "actuat",
    "relay",
    "output",
)


def _negative_list_nodes(tree: ast.Module) -> list[ast.Constant]:
    """Los elementos de la tupla ``NEGATIVE_WORDS = (...)`` del nivel del módulo."""
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and [t.id for t in node.targets if isinstance(t, ast.Name)] == ["NEGATIVE_WORDS"]
            and isinstance(node.value, ast.Tuple)
            and all(isinstance(e, ast.Constant) for e in node.value.elts)
        ):
            return [e for e in node.value.elts if isinstance(e, ast.Constant)]
    return []


def test_negative_list_is_exactly_the_plan() -> None:
    tree = ast.parse(NEGATIVE_LIST_FILE.read_text(encoding="utf-8"))
    assert tuple(n.value for n in _negative_list_nodes(tree)) == NEGATIVE_LIST


def test_no_actuation_identifiers_in_code() -> None:
    # Sin excepciones por archivo: solo los docstrings y comentarios quedan fuera, y las
    # cadenas exactas de la lista negativa en su tupla (INV-01 c).
    negative = ast.parse(NEGATIVE_LIST_FILE.read_text(encoding="utf-8"))
    exempt = {(n.lineno, n.value) for n in _negative_list_nodes(negative)}
    assert {text for _, text in exempt} <= set(NEGATIVE_LIST)
    offenders = [
        f"{path.relative_to(ROOT)}:{line}: {name}"
        for path in _python_sources()
        for line, name in _identifiers(path.read_text(encoding="utf-8"))
        if FORBIDDEN_WORDS.search(name)
        and not (path == NEGATIVE_LIST_FILE and (line, name) in exempt)
    ]
    assert offenders == []


# Lista POSITIVA de módulos (nombre completo, no solo la raíz) que el código de
# producción puede importar (verificaciones 2 y 3, R2): una lista negativa siempre deja
# otra vía de la stdlib, y un submódulo privado de un paquete permitido reexporta
# ``os`` o ``subprocess`` (``pydantic._internal._git``). Agregar un módulo aquí es un
# cambio revisable en un PR. Los paquetes ``guardian_*`` se aceptan con sus submódulos.
ALLOWED_MODULES = frozenset(
    {
        "__future__",
        "argparse",
        "base64",
        "collections",
        "collections.abc",
        "contextlib",
        "dataclasses",
        "datetime",
        "decimal",
        "enum",
        "fcntl",
        "functools",
        "hashlib",
        "heapq",
        "json",
        "logging",
        "math",
        "pathlib",
        "queue",
        "random",
        "re",
        "secrets",
        "sqlite3",
        "sys",
        "tempfile",
        "threading",
        "types",
        "typing",
        "urllib.parse",
        "uuid",
        "jsonschema",
        "jsonschema.exceptions",
        "jsonschema.validators",
        "pydantic",
        "referencing",
        "referencing.jsonschema",
        # Sprint 4: la salida a la nube, la firma Ed25519 (ADR-0018) y la app de la nube
        # mock. Cada uno, solo en su módulo (``RESTRICTED_MODULES``).
        "httpx",
        "cryptography.exceptions",
        "cryptography.hazmat.primitives.asymmetric.ed25519",
        "fastapi",
        "fastapi.responses",
        # ``fastapi.Request`` y sus respuestas se definen en starlette (dependencia de
        # fastapi); solo los usa la app de la nube mock.
        "starlette.requests",
        "starlette.responses",
    }
)
OWN_PACKAGES = (
    "guardian_domain",
    "guardian_contracts",
    "guardian_adapters",
    "guardian_edge",
    "guardian_mock_cloud",
)
# Módulos de la lista positiva que dan acceso a archivos: solo los puede importar el
# módulo indicado (Sprint 2). ``sqlite3.connect`` abre cualquier ruta, incluido un nodo
# ``/dev``; el store valida la ruta y niega ``ATTACH``. ``tempfile`` crea el directorio de
# datos del runner. El *audit hook* verifica en ejecución que todo quede dentro de él.
RESTRICTED_MODULES = {
    # La nube mock tiene su propio store (SPRINT-04-PLAN §4.5).
    "sqlite3": frozenset({"guardian_adapters.sqlite_store", "guardian_mock_cloud._store"}),
    # Sprint 4: la red sale solo por el puerto de salida (INV-01 b); la firma solo donde se
    # firma o se verifica; el servidor HTTP solo en la nube mock. ``os`` no está en la lista
    # positiva: su única excepción es ``OS_ENVIRON_FILE`` (``test_os_is_only_environ``).
    "httpx": frozenset({"guardian_adapters.cloud"}),
    "cryptography": frozenset({"guardian_adapters.cloud", "guardian_mock_cloud._auth"}),
    "fastapi": frozenset({"guardian_mock_cloud.app"}),
    "starlette": frozenset({"guardian_mock_cloud.app"}),
    "tempfile": frozenset({"guardian_edge.runner"}),
    # R21: candado por inodo de la base. Solo ``flock`` (ver ``test_fcntl_is_only_flock``).
    "fcntl": frozenset({"guardian_adapters.sqlite_store"}),
}
# Lo único que se puede tomar de ``fcntl``: ``ioctl``, ``fcntl.fcntl`` y ``lockf`` abren
# un camino a dispositivos (``ioctl`` sobre un tty o un socket CAN).
FCNTL_ALLOWED_ATTRS = frozenset({"flock", "LOCK_EX", "LOCK_NB"})
# ``.open`` de un constructor propio, no de un archivo: solo cuando el nombre se importó
# tal cual de su módulo (un alias de ``Path`` con ese nombre no pasa).
# ``CloudStore`` es el store de la nube mock (Sprint 4, PR B): lo abre su servidor.
OWN_OPENERS = {
    "SqliteEventStore": "guardian_adapters.sqlite_store",
    "CloudStore": "guardian_mock_cloud._store",
}
# Llamadas, atributos y nombres importados que reabren lo que la lista positiva cierra:
# carga dinámica, acceso a módulos por atributo (``pathlib.os``), escritura de archivos
# o procesos.
FORBIDDEN_CALLS = frozenset(
    {"__import__", "eval", "exec", "compile", "open", "getattr", "setattr", "delattr"}
    | {"globals", "vars", "breakpoint", "FileIO", "ImportString", "FileType"}
    | {"get_type_hints", "ForwardRef", "urlopen"}
)
FORBIDDEN_ATTRS = frozenset(
    {"os", "io", "socket", "_socket", "subprocess", "builtins", "importlib", "ctypes"}
    | {"fcntl", "termios", "modules", "system", "popen", "import_module", "exec_module"}
    | {"write_bytes", "write_text", "__builtins__", "__import__", "__globals__"}
    | {"__subclasses__", "__dict__", "__code__", "__getattribute__", "FileIO"}
    | {"posix_spawn", "posix_spawnp", "fork", "execv", "execve", "spawnv"}
    | {"_getframe", "f_builtins", "f_globals", "f_locals", "f_back", "__annotations__"}
    | {"get_type_hints", "ForwardRef", "FileType", "ImportString", "urlopen"}
    | {"raw", "buffer", "__stdout__", "__stderr__", "__stdin__", "cell_contents"}
    # ``f.__self__`` de una función de C es su módulo (``fcntl.flock.__self__`` es
    # ``fcntl``, ``sqlite3.connect.__self__`` es ``_sqlite3``; ADV-0004-03).
    | {"__self__", "__objclass__", "__wrapped__", "__func__"}
)
# Builtins peligrosos que un módulo permitido podría reexportar con otro nombre.
_DANGEROUS_BUILTINS = (open, eval, exec, compile, __import__, getattr, setattr, delattr)
_WRITE_MODE = re.compile(r"[wax+]")
# Archivos permitidos en ``src/`` además de ``.py``: un ``.pyc`` sin fuente, un ``.so``
# o un ``.pth`` no se inspeccionan y se importan igual (verificación 3, n10).
ALLOWED_DATA_SUFFIXES = {".json"}
ALLOWED_DATA_NAMES = {"py.typed"}


def _is_own(module: str) -> bool:
    return module.split(".", maxsplit=1)[0] in OWN_PACKAGES


def _imported_name_offense(module: str, name: str) -> str | None:
    """Un nombre importado con ``from module import name`` que reabre una capacidad."""
    if name in FORBIDDEN_ATTRS or name in FORBIDDEN_CALLS:
        return f"from {module} import {name}"
    if _is_own(module):
        return None
    if name.startswith("_"):
        return f"from {module} import {name} (privado)"
    try:
        value = getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError):
        return None  # lo resuelve el import real; aquí no hay nada que inspeccionar
    reason = _value_offense(value)
    return None if reason is None else f"from {module} import {name} ({reason})"


def _value_offense(value: object) -> str | None:
    if isinstance(value, ModuleType):
        return None if value.__name__ in ALLOWED_MODULES else f"módulo {value.__name__}"
    if any(value is b for b in _DANGEROUS_BUILTINS):
        return "builtin peligroso"
    # Una función o clase reexportada desde fuera de la lista positiva (por ejemplo
    # ``from jsonschema.validators import urlopen``, verificación 4, a1).
    origin = getattr(value, "__module__", None)
    if isinstance(origin, str) and not _origin_allowed(origin):
        return f"definido en {origin}"
    return None


_ORIGIN_ROOTS = (
    {m.split(".", maxsplit=1)[0] for m in ALLOWED_MODULES}
    | set(OWN_PACKAGES)
    | {"builtins", "pydantic_core", "_collections_abc", "_decimal"}
)


def _origin_allowed(origin: str) -> bool:
    return origin.split(".", maxsplit=1)[0] in _ORIGIN_ROOTS


def _open_mode(call: ast.Call) -> ast.expr | None:
    # ``Path.open(mode)`` lleva el modo primero; ``io.open``/``os.open`` llevan la ruta,
    # pero esos módulos no se pueden alcanzar (FORBIDDEN_ATTRS).
    if call.args:
        return call.args[0]
    return next((k.value for k in call.keywords if k.arg == "mode"), None)


def _import_offenses(node: ast.Import | ast.ImportFrom) -> list[str]:
    if isinstance(node, ast.Import):
        return [a.name for a in node.names if a.name not in ALLOWED_MODULES and not _is_own(a.name)]
    module = node.module or ""
    if node.level != 0:
        return []  # import relativo dentro del propio paquete
    if module not in ALLOWED_MODULES and not _is_own(module):
        return [module]
    return [o for a in node.names if (o := _imported_name_offense(module, a.name)) is not None]


def _module_attribute_offense(node: ast.Attribute, modules: dict[str, str]) -> str | None:
    """``json.decoder`` o ``pathlib.os``: un atributo de un módulo importado que es otro
    módulo fuera de la lista positiva."""
    if not (isinstance(node.value, ast.Name) and node.value.id in modules):
        return None
    if node.attr.startswith("_") and not _is_own(modules[node.value.id]):
        # Atributo privado de la stdlib o de un tercero (``uuid._get_command_stdout``,
        # ``sys._getframe``; verificación 4, a2 y a6).
        return f"{node.value.id}.{node.attr} (privado)"
    try:
        value = getattr(importlib.import_module(modules[node.value.id]), node.attr)
    except (ImportError, AttributeError):
        return None
    if isinstance(value, ModuleType) and value.__name__ not in ALLOWED_MODULES:
        return f"{node.value.id}.{node.attr} (módulo {value.__name__})"
    return None


def _open_offense(node: ast.Call) -> str | None:
    mode = _open_mode(node)
    if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
        return ".open(<modo no literal>)"
    if _WRITE_MODE.search(mode.value):
        return f".open({mode.value!r})"
    return None


def _own_openers(tree: ast.Module) -> set[str]:
    """Nombres de ``OWN_OPENERS`` importados tal cual de su módulo y nunca reasignados."""
    imported = {
        a.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.level == 0
        for a in n.names
        if a.asname is None and OWN_OPENERS.get(a.name) == n.module
    }
    rebound: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store | ast.Del):
            rebound.add(n.id)
        elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            rebound.add(n.name)
        elif isinstance(n, ast.arg):
            rebound.add(n.arg)
        elif (
            isinstance(n, ast.alias)
            and (n.asname or n.name) in OWN_OPENERS
            and not (n.asname is None and n.name in imported)
        ):
            rebound.add(n.asname or n.name)
    # Un segundo ``from X import SqliteEventStore`` desde otro módulo también cuenta.
    sources = [
        n.module
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom)
        for a in n.names
        if (a.asname or a.name) in OWN_OPENERS
    ]
    if any(m != OWN_OPENERS.get(name) for m in sources for name in imported):
        return set()
    return imported - rebound


def _capability_offenses(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    openers = _own_openers(tree)
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    modules = {
        (a.asname or a.name).split(".")[0]: (a.name if a.asname else a.name.split(".")[0])
        for n in ast.walk(tree)
        if isinstance(n, ast.Import)
        for a in n.names
    }
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        offenses: list[str | None] = []
        if isinstance(node, ast.Import | ast.ImportFrom):
            offenses += _import_offenses(node)
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_CALLS | {"__builtins__"}:
            offenses.append(node.id)
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_ATTRS:
                offenses.append("." + node.attr)
            elif node.attr == "open" and id(node) not in called:
                offenses.append(".open sin llamar (alias)")
            offenses.append(_module_attribute_offense(node, modules))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "open"
            and not (isinstance(node.func.value, ast.Name) and node.func.value.id in openers)
        ):
            offenses.append(_open_offense(node))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Call)
            and isinstance(node.func.func, ast.Name)
            and node.func.func.id == "type"
        ):
            # ``type(obj)(...)`` construye una clase obtenida de un objeto (FileIO sin
            # nombrarlo; verificación 4, a8). ``type(x).__name__`` sigue permitido.
            offenses.append("type(...)(...)")
        found += [(line, o) for o in offenses if o is not None]
    return found


# El sitio de inversionistas (PR #14) es una página estática en TypeScript/Astro, fuera del
# camino del vehículo: no es Python, así que no entra en el chequeo de abajo. A cambio, su
# código no puede hacer ninguna llamada de red (decisión de ian del 2026-12-03).
STATIC_SITE_SRC = ROOT / "apps/investor-site/src"
# Cualquier mención de ``fetch`` (también ``window.fetch`` o ``globalThis["fetch"]``), las
# API de red del navegador, ``import()`` y toda URL absoluta que el navegador cargaría sola
# (``src``, ``href`` de un ``<link>``/``<script>``, ``action``, ``import ... from``)
# (V6-0013-04). Los enlaces ``<a href>`` no cargan nada hasta que alguien hace clic.
NETWORK_CALL = re.compile(
    r"\bfetch\b|XMLHttpRequest|WebSocket|sendBeacon|EventSource|\bimport\s*\(|@import\b|"
    r"\bnew\s+(?:Audio|Image|Worker|SharedWorker)\b|\blocation\s*\.\s*(?:replace|assign)\b|"
    r"\blocation(?:\s*\.\s*href)?\s*=[^=]|\bwindow\s*\.\s*open\s*\(|"
    r"setAttribute\s*\(\s*[\"'`](?:src|srcset|href|action|formaction|poster|data|background)[\"'`]|"
    r"http-equiv\s*=\s*[\"']?refresh|"
    # Lista positiva (V8-0013-02, V9-0013-01 y -03): todo ``http:``/``https:`` y todo ``//``
    # seguido de algo que no sea espacio, ``/`` o ``*`` cuenta como carga salvo lo que
    # ``ALLOWED_SITE_LOADS`` borra antes. Cubre hosts con ``%XX``, Unicode o ``_``,
    # ``http:host``, una URL partida o con tabulador y una plantilla ``https://${...}``.
    r"(?i:\bhttps?:)|//[^ /\n]|"
    # Atributos que cargan (en cualquier caja: ``srcSet``), V9-0013-03 y V10-0013-02/-03:
    # - dos barras seguidas (``/`` o ``\``, con espacios entre ellas) en el valor;
    # - un valor que queda abierto al final de la línea (URL partida en dos líneas);
    # - un valor calculado, salvo una ruta relativa literal sin ``//``.
    r"(?i:(?<![\w-])(?:src|href|srcset|poster|data|background|action|formaction)\s*=\s*"
    r"\{?\s*[\"'`][^\"'`]*?[/\\]\s*[/\\])|"
    r"(?i:(?<![\w-])(?:src|href|srcset|poster|data|background)\s*=\s*\{?\s*[\"'`][^\"'`]*$)|"
    # Sin comillas: ``src=\\host`` o ``src=/\host`` (V11-0013-01, regresión de 3d11fde).
    r"(?i:(?<![\w-])(?:src|href|srcset|poster|data|background|action|formaction)\s*=\s*"
    r"[/\\]\s*[/\\])|"
    r"(?i:(?<![\w-])(?:src|srcset|poster|data|background)\s*=\s*\{"
    r"(?!\s*[\"'`](?:[^\"'`/\\]|/(?![/\\]))*[\"'`]\s*\}))|"
    # Otras formas de cargar un valor calculado (V10-0013-03): ``<link>``, ``<base>`` o
    # ``<image>`` de SVG con ``href={...}``, un ``href={...}`` al inicio de una línea (etiqueta
    # partida), ``url(${...})``, asignar ``.src``/``.href`` y un spread con ``src``.
    r"<(?:link|base|image)\b[^>]*\bhref\s*=\s*\{|<base\b|^\s*href\s*=\s*\{|"
    r"\burl\(\s*[\"'`]?\s*\$\{|"
    r"(?i:\.(?:src|srcset|href|data|poster|background)\s*=(?!=))|"
    r"\{\s*\.\.\.\s*\{[^}]*\b(?i:src|srcset|href)\b|"
    # Escapes que el navegador decodifica antes de cargar (V10-0013-04).
    r"(?i:\\0*2f|\\0*3a\b|&#0*(?:47|58);|&#x0*(?:2f|3a);|&(?:sol|colon);)"
)
# Lo único con URL absoluta que el sitio puede tener:
# - las fuentes tipográficas de Google por ``https``, que carga desde su primera versión
#   (PR #14), con el host terminado ahí (``fonts.googleapis.com.otro`` no se borra);
# - el ``href`` literal de un ``<a>`` cuando entre ``<a`` y el ``href`` no hay ``:``,
#   ``/``, ``\`` ni paréntesis (un ``style`` con ``url()`` antes no se borra, V9-0013-02);
# - el campo ``url:`` de una cita (los enlaces de las fuentes);
# - el ``xmlns`` de SVG del W3C (un nombre, no una carga).
ALLOWED_SITE_LOADS = re.compile(
    r"(?:https:)?//fonts\.(?:googleapis|gstatic)\.com(?=[/\"'`?#\s)>]|$)|"
    r"<a(?:\s+[\w-]+(?:\s*=\s*\"[^\"<>{}:/\\()]*\")?)*?\s+href\s*=\s*([\"'])https://[^\"'\s]*\1|"
    r"\burl:\s*([\"'])https://[^\"'\s]*\2|"
    r"\bxmlns(?::\w+)?\s*=\s*([\"'])http://www\.w3\.org/[^\"'\s]*\3"
)


def test_static_site_makes_no_network_calls() -> None:
    assert STATIC_SITE_SRC.is_dir()
    offenders = [
        f"{path.relative_to(ROOT)}:{n}"
        for path in sorted(STATIC_SITE_SRC.rglob("*"))
        if path.is_file()
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if NETWORK_CALL.search(ALLOWED_SITE_LOADS.sub("", line))
    ]
    assert offenders == []


def test_static_site_check_detects_a_network_call() -> None:
    assert NETWORK_CALL.search("const r = await fetch('/v1/x')")
    assert NETWORK_CALL.search("new WebSocket(url)")
    assert NETWORK_CALL.search("navigator.sendBeacon(u, d)")
    assert NETWORK_CALL.search("const m = await import('./x')")
    assert not NETWORK_CALL.search("const prefetch = true")
    assert NETWORK_CALL.search('<script src="https://x.invalid/t.js"></script>')
    assert NETWORK_CALL.search('<link rel="stylesheet" href="https://x.invalid/s.css">')
    assert not NETWORK_CALL.search(ALLOWED_SITE_LOADS.sub("", '<a href="https://x.invalid/">f</a>'))
    assert not NETWORK_CALL.search(ALLOWED_SITE_LOADS.sub("", 'url: "https://x.invalid/a",'))
    assert NETWORK_CALL.search(ALLOWED_SITE_LOADS.sub("", '<img src={"https://x.invalid/p"} />'))
    assert NETWORK_CALL.search('const a = new Audio("/a.mp3");')
    assert NETWORK_CALL.search('location.replace("/x")')
    assert not NETWORK_CALL.search("if (location.hash === x) {}")
    assert NETWORK_CALL.search("<script src={s.url}></script>")
    assert not NETWORK_CALL.search('<img src={"/a.png"} />')
    assert not NETWORK_CALL.search("<button data-action={c.action}>")
    assert NETWORK_CALL.search('<img src="/\\evil.invalid/p.gif">')
    assert not NETWORK_CALL.search('t.replace(/\\s/g, "")')
    assert NETWORK_CALL.search(
        ALLOWED_SITE_LOADS.sub("", '<link href="http://fonts.gstatic.com/x">')
    )
    assert not NETWORK_CALL.search(
        ALLOWED_SITE_LOADS.sub("", '<link href="https://fonts.googleapis.com/css2">')
    )
    assert NETWORK_CALL.search('  href="https://x.invalid/s.css"')
    assert NETWORK_CALL.search("background: url(https://x.invalid/p.png);")
    assert NETWORK_CALL.search('@import "s.css";')
    assert NETWORK_CALL.search('img.setAttribute("src", u)')
    assert not NETWORK_CALL.search('el.setAttribute("data-shot", id)')
    assert NETWORK_CALL.search('<meta http-equiv="refresh" content="0; url=/x">')
    assert not NETWORK_CALL.search('<path marker-end="url(#arrow)"></path>')
    assert NETWORK_CALL.search(
        ALLOWED_SITE_LOADS.sub("", '<img src="https://fonts.gstatic.com@x.invalid/p.gif">')
    )
    assert NETWORK_CALL.search(
        ALLOWED_SITE_LOADS.sub("", '<script src="//fonts.googleapis.com.x.invalid/t.js">')
    )


def test_src_trees_contain_only_inspected_files() -> None:
    offenders = []
    for root in SOURCE_ROOTS:
        for src in root.glob("*/src"):
            if src == STATIC_SITE_SRC:
                continue
            for path in src.rglob("*"):
                if path.is_dir():
                    continue
                if "__pycache__" in path.parts:
                    # Solo la caché de un ``.py`` hermano (verificación 4, n10b): un
                    # ``.pyc`` sin fuente se importaría como espacio de nombres.
                    stem = path.name.split(".")[0]
                    source = path.parent.parent / f"{stem}.py"
                    # Exactamente la caché de ese ``.py`` para este intérprete (verificación
                    # 5, n10c: ``__pycache__/simulated.pyc`` sin etiqueta se importaba).
                    if source.is_file() and Path(importlib.util.cache_from_source(source)) == path:
                        continue
                    offenders.append(str(path.relative_to(ROOT)))
                    continue
                if path.suffix == ".py" or path.name in ALLOWED_DATA_NAMES:
                    continue
                if path.suffix in ALLOWED_DATA_SUFFIXES and "schemas" in path.parts:
                    continue
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def _module_name(path: Path) -> str:
    parts = path.relative_to(ROOT).parts
    src = parts.index("src")
    names = list(parts[src + 1 :])
    names[-1] = names[-1].removesuffix(".py")
    if names[-1] == "__init__":
        names.pop()
    return ".".join(names)


def _imported_modules(tree: ast.Module) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.append((node.lineno, node.module))
    return found


def test_file_capable_modules_only_where_allowed() -> None:
    offenders = []
    for path in _python_sources():
        owner = _module_name(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for line, module in _imported_modules(tree):
            root = module.split(".", maxsplit=1)[0]
            allowed = RESTRICTED_MODULES.get(root)
            if allowed is not None and owner not in allowed:
                offenders.append(f"{path.relative_to(ROOT)}:{line}: {module}")
    assert offenders == []


def test_restricted_modules_are_in_the_positive_list() -> None:
    roots = {m.split(".", maxsplit=1)[0] for m in ALLOWED_MODULES}
    assert set(RESTRICTED_MODULES) <= roots


def test_os_is_only_environ() -> None:
    """``os`` solo en ``guardian_mock_cloud._env`` y solo para leer ``os.environ``."""
    tree = ast.parse(OS_ENVIRON_FILE.read_text(encoding="utf-8"))
    uses = [
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
    ]
    imports = [
        a.asname or a.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for a in node.names
        if (isinstance(node, ast.Import) and a.name == "os")
        or (isinstance(node, ast.ImportFrom) and node.module == "os")
    ]
    assert imports == ["os"]
    assert uses == ["environ"]


def _fcntl_offenses(tree: ast.Module) -> list[str]:
    offenses = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "fcntl":
            offenses.append(f"{node.lineno}: from fcntl import ...")
        elif isinstance(node, ast.Import):
            offenses += [
                f"{node.lineno}: import {a.name} as {a.asname}"
                for a in node.names
                if a.name == "fcntl" and a.asname
            ]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "fcntl" and node.attr not in FCNTL_ALLOWED_ATTRS:
                offenses.append(f"{node.lineno}: fcntl.{node.attr}")
            elif node.value.id == "fcntl" and isinstance(
                getattr(node, "_parent", None), ast.Attribute
            ):
                # Nada se toma de lo que se toma de ``fcntl`` (``fcntl.flock.__self__``).
                offenses.append(f"{node.lineno}: fcntl.{node.attr}.<atributo>")
        elif (
            isinstance(node, ast.Name)
            and node.id == "fcntl"
            and not isinstance(getattr(node, "_parent", None), ast.Attribute)
        ):
            offenses.append(f"{node.lineno}: fcntl sin atributo")
    return offenses


def _with_parents(tree: ast.Module) -> ast.Module:
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child._parent = parent  # type: ignore[attr-defined]
    return tree


def test_fcntl_is_only_flock() -> None:
    """R21: ``fcntl`` entra a la lista positiva solo para ``flock`` sobre la base."""
    offenders = []
    for path in _python_sources():
        tree = _with_parents(ast.parse(path.read_text(encoding="utf-8")))
        offenders += [f"{path.relative_to(ROOT)}:{o}" for o in _fcntl_offenses(tree)]
    assert offenders == []


@pytest.mark.parametrize(
    "snippet",
    [
        "import fcntl\nfcntl.ioctl(3, 1)",
        "import fcntl\nfcntl.fcntl(3, 1)",
        "import fcntl\nfcntl.lockf(3, 1)",
        "from fcntl import ioctl",
        "import fcntl as f\nf.ioctl(3, 1)",
        "import fcntl\nx = fcntl\nx.ioctl(3, 1)",
        "import fcntl\nf(fcntl)",
        "import fcntl\nfcntl.flock.__self__.ioctl(3, 0x5401)",
        "import fcntl\nfcntl.LOCK_EX.real",
    ],
)
def test_fcntl_check_catches(snippet: str) -> None:
    assert _fcntl_offenses(_with_parents(ast.parse(snippet)))


def test_fcntl_check_allows_flock() -> None:
    snippet = "import fcntl\nfcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)"
    assert _fcntl_offenses(_with_parents(ast.parse(snippet))) == []


@pytest.mark.parametrize(
    "snippet",
    [
        "from pathlib import Path as SqliteEventStore\nSqliteEventStore.open(p, 'w')",
        "from guardian_adapters.sqlite_store import SqliteEventStore\n"
        "SqliteEventStore = Path\nSqliteEventStore.open(p, 'w')",
        "from guardian_adapters.sqlite_store import SqliteEventStore\n"
        "def f(SqliteEventStore):\n    SqliteEventStore.open(p, 'w')",
        "from guardian_adapters.sqlite_store import SqliteEventStore\n"
        "from pathlib import Path as SqliteEventStore\nSqliteEventStore.open(p, 'w')",
        "from x import SqliteEventStore\nSqliteEventStore.open(p, 'w')",
    ],
)
def test_own_opener_exception_cannot_be_borrowed(snippet: str) -> None:
    assert _capability_offenses(snippet), snippet


def test_own_opener_exception_allows_the_store() -> None:
    ok = (
        "from guardian_adapters.sqlite_store import SqliteEventStore\n"
        "SqliteEventStore.open(db, boot_id=b)\n"
    )
    assert _capability_offenses(ok) == []


# ``os`` queda fuera de la lista positiva (``import os`` sigue siendo una evasión en cualquier
# otro archivo). La nube mock lee ``GUARDIAN_ENV`` en un solo módulo, que importa ``os`` una
# vez y solo usa ``os.environ`` (``test_os_is_only_environ``); esa línea es la excepción.
OS_ENVIRON_FILE = ROOT / "apps/mock-cloud/src/guardian_mock_cloud/_env.py"


def test_production_code_only_uses_allowed_capabilities() -> None:
    offenders = [
        f"{path.relative_to(ROOT)}:{line}: {what}"
        for path in _python_sources()
        for line, what in _capability_offenses(path.read_text(encoding="utf-8"))
        if not (path == OS_ENVIRON_FILE and what == "os")
    ]
    assert offenders == []


@pytest.mark.parametrize(
    "snippet",
    [
        "import ssl\nssl.socket(29, 3, 1)",
        "import socketserver",
        "import subprocess",
        "import os",
        "from os import open",
        "import _socket",
        "import importlib",
        "import ctypes",
        "import builtins",
        "import pathlib\npathlib.os.open('x', 1)",
        "import sqlite3\nsqlite3.connect.__self__",
        "import fcntl\nfcntl.flock.__self__.ioctl(3, 0x5401)",
        "from pathlib import Path\nPath('/dev') .joinpath('ttyS0').write_bytes(b'')",
        "from pathlib import Path\nPath('x').open('wb')",
        "from pathlib import Path\nPath('x').open(mode='a')",
        "from pathlib import Path\nm = 'w'\nPath('x').open(m)",
        "getattr(__builtins__, 'x')",
        "__import__('soc' + 'ket')",
        "open('/dev/' + 'tty', 'wb')",
        "import sys\nsys.modules['socket']",
        "exec('x')",
        "from pydantic._internal._git import subprocess",
        "from pydantic import _internal",
        "from sys import modules",
        "from pathlib import io",
        "from pathlib import os",
        "from uuid import os",
        "from argparse import _os",
        "from pydantic import ImportString",
        "import sys\ntype(sys).__getattribute__(sys, 'x')",
        "from pathlib import Path\nf = Path('x').open\nf('wb')",
        "import json\njson.decoder.scanner",
        "from jsonschema.validators import urlopen",
        "import uuid\nuuid._get_command_stdout('x')",
        "import pydantic\npydantic.TypeAdapter(pydantic.ImportString)",
        "import typing\ntyping.get_type_hints(f)",
        "def f(): pass\nf.__annotations__ = {}",
        "import sys\nsys._getframe().f_builtins['x']",
        "import argparse\nargparse.FileType('wb')('x')",
        "import sys\ntype(sys.__stdout__.buffer.raw)('x', 'w')",
        "x = type(y)('z')",
    ],
)
def test_capability_scan_catches_stdlib_bypasses(snippet: str) -> None:
    assert _capability_offenses(snippet), snippet


def test_capability_scan_allows_current_patterns() -> None:
    ok = (
        "from __future__ import annotations\n"
        "import json\nfrom pathlib import Path\n"
        "with Path('x').open('rb') as h:\n    h.read(10)\n"
        "import re\nre.compile('a')\n"
        "from guardian_contracts import validate_event\n"
        "from . import cli\n"
    )
    assert _capability_offenses(ok) == []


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
        "/dev//ttyS0",
        "vcan0",
        "__import__",
        "pydantic.ImportString",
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
