"""INV-01 (a): toda conexión SQLite del store lleva el autorizador que niega ``ATTACH``.

La auditoría en tiempo de ejecución (``test_inv01_runtime_audit.py``) ve un ``ATTACH``
fuera del run solo si alguien lo intenta; este test exige además, en el código, que la
única llamada a ``sqlite3.connect`` esté en ``_connect`` y que ``_connect`` instale
``_deny_attach`` en la conexión que devuelve (ADV-0003-56).
"""

from __future__ import annotations

import ast
import sqlite3
from pathlib import Path

import pytest

from guardian_adapters import sqlite_store

SOURCE = Path(sqlite_store.__file__).read_text(encoding="utf-8")


def _connect_calls(tree: ast.AST) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "connect"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "sqlite3"
    ]


def test_only_connect_opens_sqlite_and_installs_the_authorizer() -> None:
    tree = ast.parse(SOURCE)
    assert len(_connect_calls(tree)) == 1, "sqlite3.connect fuera de _connect"
    (function,) = [
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_connect"
    ]
    assert len(_connect_calls(function)) == 1
    installs = [
        n
        for n in ast.walk(function)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "set_authorizer"
        and [a.id for a in n.args if isinstance(a, ast.Name)] == ["_deny_attach"]
    ]
    assert installs, "_connect no instala _deny_attach"


@pytest.mark.parametrize("sql", ["ATTACH ':memory:' AS x", "VACUUM INTO ':memory:'"])
def test_store_connections_deny_attach_and_vacuum_into(tmp_path: Path, sql: str) -> None:
    conn = sqlite_store._connect(str(tmp_path / "a.db"))
    try:
        with pytest.raises(sqlite3.DatabaseError, match=r"not authorized|authorization denied"):
            conn.execute(sql)
    finally:
        conn.close()


def test_the_static_check_sees_a_second_connect() -> None:
    # Control: el detector cuenta una llamada nueva fuera de ``_connect``.
    tree = ast.parse(SOURCE + "\n\ndef _other():\n    return sqlite3.connect(':memory:')\n")
    assert len(_connect_calls(tree)) == 2
