# Propuesta para ian: ampliar el test de INV-01 (a) para el Sprint 4

**Estado:** aplicada el 2026-12-03, con la aprobación de ian ("sí a tus recomendaciones"). Al aplicarla, dos partes del diff de abajo fallaban y se ajustaron sin agregar permisos fuera de lo propuesto:

1. **`os`:** en la lista positiva, `import os` dejaba de contar como evasión en todo el código (fallaba `test_capability_scan_catches_stdlib_bypasses[import os]`). Ahora `os` queda fuera de la lista positiva, y la única excepción es la línea `import os` de `guardian_mock_cloud/_env.py` (`OS_ENVIRON_FILE`), que `test_os_is_only_environ` limita a `os.environ`. Se comprobó que `import os` en otro archivo, o `os.system` en `_env.py`, ponen el test en rojo.
2. **starlette:** `fastapi.Request`, `Response` y `JSONResponse` se definen en `starlette.requests` y `starlette.responses`. Se agregaron esos dos módulos a la lista positiva y `starlette` a `RESTRICTED_MODULES`, solo para `guardian_mock_cloud.app`.

Texto original de la propuesta:

## Por qué

El PR A del Sprint 4 agrega, como pide SPRINT-04-PLAN §4.4 y §4.5, la salida a la nube (`httpx`), la firma Ed25519 (`cryptography`) y la app de la nube mock (`fastapi`, con su propio `sqlite3`). `tests/invariants/test_inv01_no_actuation.py` tiene una lista **positiva** de módulos y dice: "Agregar un módulo aquí es un cambio revisable en un PR". Hoy fallan 3 de sus tests:

1. `test_no_actuation_identifiers_in_code`: las cadenas de la **lista negativa** de rutas (`immobiliz`, `inmoviliz`, `actuat`, `relay`) en `guardian_adapters/cloud.py`. Son lo que el puerto rechaza, no una ruta de actuación.
2. `test_file_capable_modules_only_where_allowed`: `sqlite3` en el store de la nube mock.
3. `test_production_code_only_uses_allowed_capabilities`: los módulos nuevos (`httpx`, `cryptography`, `fastapi`, `base64`, `logging`, `secrets`, `random`, `urllib.parse`, `os`) y el paquete propio `guardian_mock_cloud`.

Lo que ya resolví en el código, sin tocar el test: el atributo `.raw` (ahora `OutboxItem` es una tupla y el cliente la desarma) y `os` (queda en un módulo de 3 líneas, `guardian_mock_cloud/_env.py`, que solo lee `os.environ`).

## Qué cambiaría

- **Lista positiva:** agrega esos módulos, por nombre completo.
- **Cada módulo con capacidad, solo en su archivo** (`RESTRICTED_MODULES`):
  - `httpx` solo en `guardian_adapters.cloud` (INV-01 b: la red sale solo por el puerto);
  - `cryptography` solo en `guardian_adapters.cloud` y `guardian_mock_cloud._auth`;
  - `fastapi` solo en `guardian_mock_cloud.app`;
  - `sqlite3` también en `guardian_mock_cloud._store`;
  - `os` solo en `guardian_mock_cloud._env`.
- **Un test nuevo, `test_os_is_only_environ`:** `_env.py` importa `os` una vez y solo usa `os.environ`.
- **INV-01 c:**
  - un test nuevo, `test_negative_list_is_exactly_the_plan`, exige que la tupla `NEGATIVE_WORDS` de `cloud.py` sea exactamente la del plan;
  - la única excepción a `FORBIDDEN_WORDS` son esas cadenas exactas, en esa tupla y en esas líneas. Cualquier otra aparición, en cualquier archivo, sigue fallando.

No se quita ninguna comprobación ni se relaja `FORBIDDEN_CALLS` o `FORBIDDEN_ATTRS`.

## Diff propuesto

```diff
--- tests/invariants/test_inv01_no_actuation.py	2026-11-17 16:40:30.883680029 +0000
+++ tests/invariants/test_inv01_no_actuation.py (propuesto)	2026-11-18 18:42:24.511658867 +0000
@@ -1,7 +1,9 @@
 """INV-01 (a): no existe ningún módulo, símbolo ni dependencia de actuación sobre el vehículo.
 
-(b) y (c) se agregan en el Sprint 4 (puerto de salida instrumentado y lista negativa de
-rutas). Ver METODOLOGIA §9 y ADR-0007.
+(c), desde el Sprint 4: la lista negativa de rutas del puerto de salida es exactamente la del
+plan, y es la única excepción a ``FORBIDDEN_WORDS`` (sus cadenas son lo que se rechaza, no
+una ruta de actuación). (b) se comprueba en ``tests/e2e/test_sync_e2e.py`` (todo lo que
+sale) y en los specs del transporte. Ver METODOLOGIA §9, ADR-0007 y SPRINT-04-PLAN §4.4.
 """
 
 from __future__ import annotations
@@ -124,13 +126,53 @@
     return found
 
 
+# INV-01 c (SPRINT-04-PLAN §4.4): la lista negativa del puerto de salida. Es la única
+# excepción a ``FORBIDDEN_WORDS`` y vale solo para estas cadenas exactas, como elementos de la
+# tupla ``NEGATIVE_WORDS`` de ``guardian_adapters/cloud.py``.
+NEGATIVE_LIST_FILE = ROOT / "packages/adapters/src/guardian_adapters/cloud.py"
+NEGATIVE_LIST = (
+    "immobiliz",
+    "inmoviliz",
+    "engine",
+    "ignition",
+    "lock",
+    "command",
+    "actuat",
+    "relay",
+    "output",
+)
+
+
+def _negative_list_nodes(tree: ast.Module) -> list[ast.Constant]:
+    """Los elementos de la tupla ``NEGATIVE_WORDS = (...)`` del nivel del módulo."""
+    for node in tree.body:
+        if (
+            isinstance(node, ast.Assign)
+            and [t.id for t in node.targets if isinstance(t, ast.Name)] == ["NEGATIVE_WORDS"]
+            and isinstance(node.value, ast.Tuple)
+            and all(isinstance(e, ast.Constant) for e in node.value.elts)
+        ):
+            return [e for e in node.value.elts if isinstance(e, ast.Constant)]
+    return []
+
+
+def test_negative_list_is_exactly_the_plan() -> None:
+    tree = ast.parse(NEGATIVE_LIST_FILE.read_text(encoding="utf-8"))
+    assert tuple(n.value for n in _negative_list_nodes(tree)) == NEGATIVE_LIST
+
+
 def test_no_actuation_identifiers_in_code() -> None:
-    # Sin excepciones por archivo: solo los docstrings y comentarios quedan fuera.
+    # Sin excepciones por archivo: solo los docstrings y comentarios quedan fuera, y las
+    # cadenas exactas de la lista negativa en su tupla (INV-01 c).
+    negative = ast.parse(NEGATIVE_LIST_FILE.read_text(encoding="utf-8"))
+    exempt = {(n.lineno, n.value) for n in _negative_list_nodes(negative)}
+    assert {text for _, text in exempt} <= set(NEGATIVE_LIST)
     offenders = [
         f"{path.relative_to(ROOT)}:{line}: {name}"
         for path in _python_sources()
         for line, name in _identifiers(path.read_text(encoding="utf-8"))
         if FORBIDDEN_WORDS.search(name)
+        and not (path == NEGATIVE_LIST_FILE and (line, name) in exempt)
     ]
     assert offenders == []
 
@@ -144,6 +186,7 @@
     {
         "__future__",
         "argparse",
+        "base64",
         "collections",
         "collections.abc",
         "contextlib",
@@ -156,16 +199,21 @@
         "hashlib",
         "heapq",
         "json",
+        "logging",
         "math",
+        "os",
         "pathlib",
         "queue",
+        "random",
         "re",
+        "secrets",
         "sqlite3",
         "sys",
         "tempfile",
         "threading",
         "types",
         "typing",
+        "urllib.parse",
         "uuid",
         "jsonschema",
         "jsonschema.exceptions",
@@ -173,15 +221,36 @@
         "pydantic",
         "referencing",
         "referencing.jsonschema",
+        # Sprint 4: la salida a la nube, la firma Ed25519 (ADR-0018) y la app de la nube
+        # mock. Cada uno, solo en su módulo (``RESTRICTED_MODULES``).
+        "httpx",
+        "cryptography.exceptions",
+        "cryptography.hazmat.primitives.asymmetric.ed25519",
+        "fastapi",
+        "fastapi.responses",
     }
 )
-OWN_PACKAGES = ("guardian_domain", "guardian_contracts", "guardian_adapters", "guardian_edge")
+OWN_PACKAGES = (
+    "guardian_domain",
+    "guardian_contracts",
+    "guardian_adapters",
+    "guardian_edge",
+    "guardian_mock_cloud",
+)
 # Módulos de la lista positiva que dan acceso a archivos: solo los puede importar el
 # módulo indicado (Sprint 2). ``sqlite3.connect`` abre cualquier ruta, incluido un nodo
 # ``/dev``; el store valida la ruta y niega ``ATTACH``. ``tempfile`` crea el directorio de
 # datos del runner. El *audit hook* verifica en ejecución que todo quede dentro de él.
 RESTRICTED_MODULES = {
-    "sqlite3": frozenset({"guardian_adapters.sqlite_store"}),
+    # La nube mock tiene su propio store (SPRINT-04-PLAN §4.5).
+    "sqlite3": frozenset({"guardian_adapters.sqlite_store", "guardian_mock_cloud._store"}),
+    # Sprint 4: la red sale solo por el puerto de salida (INV-01 b); la firma solo donde se
+    # firma o se verifica; el servidor HTTP solo en la nube mock; el entorno solo para
+    # ``GUARDIAN_ENV`` (``test_os_is_only_environ``).
+    "httpx": frozenset({"guardian_adapters.cloud"}),
+    "cryptography": frozenset({"guardian_adapters.cloud", "guardian_mock_cloud._auth"}),
+    "fastapi": frozenset({"guardian_mock_cloud.app"}),
+    "os": frozenset({"guardian_mock_cloud._env"}),
     "tempfile": frozenset({"guardian_edge.runner"}),
     # R21: candado por inodo de la base. Solo ``flock`` (ver ``test_fcntl_is_only_flock``).
     "fcntl": frozenset({"guardian_adapters.sqlite_store"}),
@@ -452,7 +521,31 @@
 
 
 def test_restricted_modules_are_in_the_positive_list() -> None:
-    assert set(RESTRICTED_MODULES) <= ALLOWED_MODULES
+    roots = {m.split(".", maxsplit=1)[0] for m in ALLOWED_MODULES}
+    assert set(RESTRICTED_MODULES) <= roots
+
+
+def test_os_is_only_environ() -> None:
+    """``os`` solo en ``guardian_mock_cloud._env`` y solo para leer ``os.environ``."""
+    path = ROOT / "apps/mock-cloud/src/guardian_mock_cloud/_env.py"
+    tree = ast.parse(path.read_text(encoding="utf-8"))
+    uses = [
+        node.attr
+        for node in ast.walk(tree)
+        if isinstance(node, ast.Attribute)
+        and isinstance(node.value, ast.Name)
+        and node.value.id == "os"
+    ]
+    imports = [
+        a.asname or a.name
+        for node in ast.walk(tree)
+        if isinstance(node, ast.Import | ast.ImportFrom)
+        for a in node.names
+        if (isinstance(node, ast.Import) and a.name == "os")
+        or (isinstance(node, ast.ImportFrom) and node.module == "os")
+    ]
+    assert imports == ["os"]
+    assert uses == ["environ"]
 
 
 def _fcntl_offenses(tree: ast.Module) -> list[str]:
```
