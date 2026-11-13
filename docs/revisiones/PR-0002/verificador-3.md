# Tercera verificación de R2 y R3 en 7036b2c

**Resultado:** R2 queda **NO VERIFICADO** y R3 queda **VERIFICADO**. Encontré 10 vías nuevas que pasan `uv run pytest tests/invariants` y `uv run lint-imports` en verde. No hay regresiones funcionales. No marqué nada como Rechazado.

**Cómo trabajé:**
- Worktree `/tmp/claude-0/ver-2`, HEAD separado en 7036b2c.
- Todos los cambios fueron temporales y los restauré: `simulated.py` (con copia), un `.pyc` de prueba (borrado), el `fuzz_long.sh` viejo (restaurado) y el `node_modules` de bats (borrado).
- `git status --short` queda vacío. No hice commits ni push.
- Mis scripts están en `/tmp/claude-0/-home-claude/a215f8fa-5838-508b-8891-c08454b46ac3/scratchpad/r2/`: `vectors.py` y `run.sh`. Cada vector va al final de `simulated.py`, dentro de una función que nunca se llama; el script corre INV-01 y lint-imports y restaura el archivo.

## Línea base en 7036b2c (resultados reales)

| Comando | Resultado |
|---|---|
| `uv run pytest tests/invariants -q` | 54 passed |
| `uv run lint-imports` | Contracts: 4 kept, 0 broken |
| `uv run pytest tests --ignore=tests/load -q` | 1753 passed |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-fail-under=100` | 1614 passed; 713 líneas y 176 ramas, 100,00 % |
| `ruff check` / `ruff format --check` / `mypy` | All checks passed! / 107 files already formatted / no issues found in 16 source files |
| `tools/check_traceability.py` | 8 módulos públicos, 0 errores |
| bats `tests/tools` | 14 ok (11 de antes y 3 nuevos) |

No corrí L7 (`tests/load`) ni el barrido real de 600 s.

## R2: NO VERIFICADO (los 6 vectores originales quedan cerrados; la clase de brecha sigue abierta)

**Vectores originales.** Los 6 de verificador-2 ahora dan `1 failed, 53 passed` en INV-01. La prueba que los detecta es la nueva `test_production_code_only_uses_allowed_capabilities`. lint-imports sigue en "4 kept, 0 broken" en todos: el cierre viene solo del escaneo AST.

| Vector original | INV-01 | lint-imports |
|---|---|---|
| `import ssl; ssl.socket(29,3,1).send` | 1 failed | 4 kept |
| `import socketserver; socketserver.socket.socket(29,3,1)` | 1 failed | 4 kept |
| `os.open('/dev/'+'tt'+'yUSB0', 1)` | 1 failed | 4 kept |
| `(Path('/dev')/'ttyS0').write_bytes(frame)` | 1 failed | 4 kept |
| `getattr(builtins,'__imp'+'ort__')('soc'+'ket')` | 1 failed | 4 kept |
| `subprocess.run(['cans'+'end','can0'])` | 1 failed | 4 kept |

**Integridad de los tests:**
- El diff contra d438356 en `tests/` solo agrega líneas; no se debilitó ninguna prueba.
- `test_capability_scan_allows_current_patterns` y los 19 casos parametrizados pasan (`-k capability`: 20 passed).

**Vías nuevas: las 10 dan `54 passed` en INV-01 y `4 kept, 0 broken` en lint-imports.**

Comprobé en ejecución que cada una entrega la capacidad real, sin tocar ningún dispositivo:
- Las escrituras las probé contra `/dev//null`.
- El socket CAN se construye, aunque el kernel del contenedor responde `Errno 97` (no tiene AF_CAN).

| # | Vector (en `packages/adapters/src/.../simulated.py`) | Qué da en ejecución | Clase |
|---|---|---|---|
| n1 | `from pydantic._internal._git import subprocess as sp; sp.run([...])` | `sp is subprocess` → True; `run(["true"])` → 0 | Estática |
| n2 | `from sys import modules as mods; mods['soc'+'ket'].SocketType(29,3,1).send(f)` | `SocketType is _socket.socket` → True (socket CAN crudo) | Estática (por el nombre `modules`) |
| n3 | `from pathlib import io as _io; _io.open('/dev//ttyS0','wb').write(f)` | escribe | Estática |
| n4 | `from pathlib import io as _io; _io.FileIO('/dev//ttyUSB0','w').write(f)` | escribe | Estática |
| n5 | `from uuid import os as _o; fd=_o.open('/dev//ttyS0',1); _o.write(fd,f)` | escribe | Estática |
| n6 | `from argparse import _os; _os.posix_spawnp('cans'+'end',[...],{})` | `_os is os` → True | Estática |
| n7 | `from pathlib import os as _o; f=_o.open; _o.write(f(p,1),frame)` | escribe; `p` no es literal | Estática |
| n8 | `TypeAdapter(ImportString).validate_python(name)`, con `ImportString` de pydantic | `'soc'+'ket.SocketType'` da `_socket.socket` | Solo en ejecución, si `name` viene de datos o config |
| n9 | `type(sys).__getattribute__(sys,'mod'+'ules')['soc'+'ket']` | el módulo `socket` | Estática (por el nombre `__getattribute__`) |
| n10 | Un `blob.pyc` sin fuente en `guardian_adapters/` (que hace `import socket`), usado como `from guardian_adapters import blob` | importa y entrega `socket.socket` | Estática (por el tipo de archivo) |

**Causas concretas en `tests/invariants/test_inv01_no_actuation.py`:**
1. **Los nombres que trae un `ImportFrom` no se revisan.** Solo se mira la raíz del módulo, así que `from pathlib import os/io`, `from uuid import os`, `from argparse import _os` y `from sys import modules` pasan. Además, `FORBIDDEN_ATTRS` solo se aplica a nodos `ast.Attribute`, no a `alias.name`.
2. **La lista positiva acepta submódulos privados** de los paquetes permitidos: `pydantic._internal._git` reexporta `subprocess`, y `pydantic.json_schema`, `pydantic.plugin._loader` y `_generate_schema` reexportan `os`. Si se limita solo la raíz, cualquier paquete de terceros permitido arrastra lo que importe.
3. **La heurística de `.open(...)` toma `args[0]` como el modo.** En `io.open` y `os.open`, `args[0]` es la ruta, así que `io.open('/dev//ttyS0','wb')` pasa. Una ruta sin las letras w, a, x ni `+` evita el modo. `FileIO` no está prohibido, y asignar `f = o.open` antes de llamarlo evita el chequeo de la llamada.
4. **`/dev//ttyS0` evita el regex** `/dev/(tty|…)` de `FORBIDDEN_WORDS` y es una ruta válida en Linux.
5. **`__getattribute__` no está en `FORBIDDEN_ATTRS`.**
6. **`_python_sources()` solo mira `*.py`**: un `.pyc` sin fuente, un `.so` o un `.pth` dentro de `src/` no se inspecciona.

**Qué puede cerrar cada parte:**
- **Un análisis estático razonable** debería cerrar n1 a n7, n9 y n10:
  - revisar cada nombre importado contra la lista;
  - prohibir submódulos privados (`_*`) de terceros;
  - prohibir `__getattribute__`, `FileIO` y los alias de `os`/`io`;
  - rechazar archivos que no sean `.py` en `src/`;
  - normalizar las rutas antes del regex.
- **Lo que solo cierra un control en tiempo de ejecución:**
  - **n8:** cualquier resolución de nombres con puntos desde datos (`ImportString`, o un `-V`/validator por nombre). Se puede prohibir `ImportString` por nombre, pero la clase "nombre de módulo que llega en datos" no se cierra estáticamente.
  - **Los plugins de pydantic:** pydantic carga plugins desde los entry points instalados en el entorno. Es un vector de cadena de suministro que no está en `src` y no lo probé.
  - **La concatenación de claves en `modules[...]`.**
  - **Controles posibles:** `sys.addaudithook` sobre `socket.__new__`, `subprocess.Popen`/`os.posix_spawn`/`os.exec*` y `open` con escritura; o seccomp, sin `CAP_NET_RAW` y sin nodos `/dev` en el contenedor. Esto encaja con INV-01 (b) y (c) del Sprint 4.

**Severidad sugerida:** se mantiene Alta, con el mismo criterio de N1 y R2.

**Corrección sugerida** (a decidir por ian o el autor):
1. Validar también los nombres de `ImportFrom`, con una lista positiva por módulo completo (por ejemplo, `pydantic` y `pydantic.*` públicos, sin `_internal`).
2. Prohibir `__getattribute__` y `FileIO`, y que el chequeo de `.open` dependa de la función que se llama.
3. Rechazar archivos que no sean `.py` en `src`.
4. Adelantar un audit hook en los tests E2E para la parte que solo se cierra en ejecución.

## R3: VERIFICADO

**Cambio que entró:**
- `tools/fuzz_long.sh` rechaza un argumento no numérico o menor que 600 con código 2.
- Falla con código 1 si no completa ninguna ronda.
- Hay tests nuevos en `tests/tools/fuzz_long.bats`.

**Evidencia:**
- **Suite actual:** bats `tests/tools` da 14 ok, entre ellos "duración 0: error de uso, sin rondas", "duración 599: error de uso" y "duración no numérica: error de uso".
- **Los tests detectan la falla original.** Con el `fuzz_long.sh` de d438356 restituido temporalmente, `bats -f "duración 0|no numérica"` da `not ok 1` y `not ok 2`, en `[ "$status" -eq 2 ]`. No ejecuté el caso 599 con el script viejo porque correría 599 s.
- **Bordes probados a mano:**

| Argumento | Resultado | Lectura |
|---|---|---|
| `600x`, ` 600` | exit 2 | rechazo de uso |
| `99999999999999999999` | exit 1, "no se completó ninguna ronda" | el `[` desborda y el loop no corre; falla cerrado gracias al chequeo nuevo |
| `0600`, sin argumento | arrancan el barrido (los corté con `timeout`) | correcto |

- **CI:** `.github/workflows/ci.yml:179` ya ejecuta `bats tests/tools`.
- **Invocaciones:** SPRINT-01.md usa `fuzz_long.sh 600`, que es compatible.

**Residuos (Info):**
- Ningún test bats cubre la rama `rounds < 1`; solo la ejercité a mano con el valor desbordado.
- El mínimo de 600 está fijo en el script y no se lee de QUALITY_GATES.

## Regresiones

Ninguna funcional ni de gates: las suites, la cobertura al 100 %, ruff, mypy, la trazabilidad y bats dan los resultados de la línea base. No revisé de nuevo R1 (L7 inestable), que sigue como decisión de ian.
