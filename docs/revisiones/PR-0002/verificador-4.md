# Cuarta verificación de R2 (n1 a n10) en 8672aa2

**Resultado:** R2 queda **NO VERIFICADO**.
- Los 15 vectores anteriores (los 6 originales y n1 a n9) y n10 quedan cerrados.
- Sigue abierta la clase de brecha: encontré 9 vías nuevas que pasan `uv run pytest tests/invariants` (68 passed) y `uv run lint-imports` (4 kept, 0 broken).
- El audit hook nuevo da verde en falso en dos casos que reproduje: código que corre al importar el módulo, y código que desactiva el hook desde dentro.
- No hay regresiones. No marqué nada como Rechazado.

**Cómo trabajé:**
- Worktree `/tmp/claude-0/ver-2`, HEAD separado en 8672aa2, con `UV_SYSTEM_CERTS=1` y sin `UV_NATIVE_TLS`.
- Cada vector se agregó al final de `packages/adapters/src/guardian_adapters/simulated.py` y se restauró después.
- `git status --short` queda vacío. No hice commits ni push.
- Mis scripts están en `/tmp/claude-0/-home-claude/a215f8fa-5838-508b-8891-c08454b46ac3/scratchpad/r4/`:
  - `run.sh` corre INV-01 y lint-imports por vector.
  - `hookrun.sh` ejecuta el `_PROBE` real del test con una llamada al vector después de `sys.addaudithook`.
  - Los vectores están en `vectors.py` (copia de r2), `vectors2.py`, `vectors3.py` y `vectors4.py`.
- Las escrituras de prueba fueron solo a `/dev//null`. Los sockets que abrí fueron AF_INET contra `127.0.0.1:9`, sin CAN.

## Línea base en 8672aa2

| Comando | Resultado |
|---|---|
| `uv run pytest tests/invariants -q` | 68 passed |
| `uv run lint-imports` | Contracts: 4 kept, 0 broken |
| `uv run pytest tests --ignore=tests/load -q` | 1767 passed (antes, 1753) |
| `uv run pytest tests/invariants -k capability` | 32 passed |

Integridad de los tests:
- El diff 7036b2c..8672aa2 en `tests/` solo agrega 236 líneas y quita 38.
- Las 38 líneas quitadas son la refactorización de `ALLOWED_IMPORTS` a `ALLOWED_MODULES` y del chequeo de `.open` a `_open_mode`/`_open_offense`.
- No se quitó ningún caso parametrizado ni ninguna aserción.

## R2 n1 a n9 y los 6 vectores originales: VERIFICADO (los vectores puntuales)

Comando: `r4/run.sh /tmp/claude-0/ver-2 r4/vectors.py`. lint-imports dio `4 kept, 0 broken` en todos; el cierre viene del escaneo AST.

| Vector | INV-01 |
|---|---|
| orig_ssl, orig_socketserver, orig_devconcat, orig_pathlib_write, orig_builtins_import, orig_subprocess | 1 failed, 67 passed |
| n1 (`pydantic._internal._git`), n2 (`from sys import modules`), n6 (`argparse._os`), n7 (`.open` por alias), n8 (`from pydantic import ImportString`), n9 (`__getattribute__`) | 1 failed, 67 passed |
| n3, n4 (`pathlib.io`), n5 (`uuid.os`) | 2 failed, 66 passed |

## R2 n10 (`.pyc` sin fuente en `src/`): VERIFICADO el vector original, con una variante abierta

- **El vector original queda cerrado.** Con `guardian_adapters/blob.pyc` y `from guardian_adapters import blob`, `test_src_trees_contain_only_inspected_files` falla (3 failed).
- **La variante n10b sigue abierta.** `test_src_trees_contain_only_inspected_files` salta todo lo que esté bajo `__pycache__`. Un `.pyc` sin fuente dentro del `__pycache__` del paquete se importa como paquete de espacio de nombres:
  - Archivo: `packages/adapters/src/guardian_adapters/__pycache__/blob.pyc` (compilado con el Python del venv), usado con `from guardian_adapters.__pycache__ import blob as _b`.
  - En ejecución, `_b.RAW` da `<class 'socket.socket'>`.
  - INV-01 da 68 passed y lint-imports da 4 kept.
  - `.gitignore:2:__pycache__/` lo esconde del diff. Para entrar a un PR haría falta `git add -f`, y entonces llegaría a CI sin aparecer en la revisión habitual.
- **Clase:** estática razonable. Se cierra rechazando en `__pycache__` todo archivo que no sea la caché de un `.py` hermano, o revisando `git ls-files`.

## R2 n8 y la clase "solo en ejecución": NO VERIFICADO

- `ImportString` solo está prohibido como `ast.Name` (en `FORBIDDEN_CALLS`). No está en `FORBIDDEN_ATTRS`, así que las vías a3 y a4 de abajo lo reabren.
- El audit hook no cubre la clase en general: ver la sección del hook.

## Revisión de `tests/invariants/test_inv01_runtime_audit.py`

**Lo que funciona:**
- **El hook ve el uso real de la capacidad cuando el camino se ejecuta después de instalarlo.** Lo comprobé con el `_PROBE` real:
  - con `socket.__new__`/`socket.connect`, `subprocess.Popen` y `open-escritura '/dev//null'`;
  - el control prueba que se ven un socket y una escritura;
  - el entorno vacío evita que la cobertura de pytest contamine el subproceso: con `--cov`, el test da 2 passed.

**Verdes en falso que reproduje:**
1. **Lo que corre al importar es invisible.** El probe importa `guardian_edge.cli` (y con él runner, simulated, contracts y domain) **antes** de `sys.addaudithook`. Con cualquiera de estos dos vectores a nivel de módulo en `simulated.py`, `uv run pytest tests/invariants` da **68 passed**, incluido `test_scenarios_run_without_system_capabilities`, aunque la escritura y el socket sí ocurren durante el probe:
   - m1: `_SINK = argparse.FileType('wb')('/dev//null'); _SINK.write(b'x')`;
   - m2: `sys._getframe().f_builtins['__imp'+'ort__']('soc'+'ket').SocketType(2, 2).close()`.
2. **El código bajo prueba puede apagar el hook.**
   - Cómo: el hook lee en cada llamada los globales `FORBIDDEN` y `WRITE_FLAGS` de `__main__`. Una función en `simulated.py` que recorre `sys._getframe().f_back` y pone `g['FORBIDDEN'] = ('\x00',)` y `g['WRITE_FLAGS'] = 0` logra que después abrir un socket dé `seen: []`.
   - Comprobado: vector a9 con `hookrun.sh`.
   - Es adversarial, pero solo depende de la vía estática a6 (abierta).

**Límites de alcance:**
- **El probe ejecuta 72,44 % de las líneas de `src`.** Medido con `coverage run` sobre el probe sin hook. Hay rutas que no recorre, por ejemplo:
  - `errors.py` 29 %, `cli.py` 61 %, `clock.py` 62 %, `_json.py` 74 %;
  - `__main__.py` 0 %;
  - las ramas de error de `events.py` y `scenarios.py`.
  - Hoy hay un solo escenario (`S06_dual_signal_loss_not_theft.json`), así que `n` = 1.
  - Una rama maliciosa en un camino de error no se ve. El PR-0002.md ya lo reconoce.
- **El filtro `"import"` es débil.** Antes del hook ya están cargados `socket`, `_socket`, `ssl`, `urllib.request`, `http.client` y `select` (299 módulos). Obtener `socket` por `sys._getframe`, `get_type_hints` o `ImportString` no genera ningún evento. Solo se ve cuando se usa (`socket.__new__`).
- **El hook no vigila** `compile`/`exec` (que dispara el `eval` de `get_type_hints`), `sys._getframe`, `fcntl.ioctl`, `urllib.Request` ni `mmap.__new__`.
- **El control solo prueba socket y escritura.** No comprueba que se detecten `subprocess`, `import`, `ctypes` ni `os.exec`.

**Fragilidad (falla en rojo, del lado seguro):**
- Cualquier import perezoso nuevo después del hook pondría el test en rojo: `_strptime` en el primer `strptime`, un submódulo de pydantic o jsonschema al actualizarlos, `encodings.*` o un cambio de versión de Python.
- Depende del texto exacto `"sys.addaudithook(hook)\n"` para inyectar el control. Si cambia, el control falla en rojo, no en verde.

## Vías nuevas

Todas dan `68 passed` en INV-01 y `Contracts: 4 kept, 0 broken`. El resultado en ejecución viene de `hookrun.sh`, con el probe real.

| # | Vector (en `simulated.py`) | Qué entrega en ejecución | Clase | ¿Lo ve el hook al ejecutarse? |
|---|---|---|---|---|
| a1 | `from jsonschema.validators import urlopen as _get; _get(url, data=frame)` (el nombre importado es una función, no un módulo, así que pasa) | red HTTP (POST) | Estática razonable (revisar también funciones de E/S reexportadas; lista positiva de nombres) | Sí: `socket.getaddrinfo`, `socket.__new__`, `socket.connect` |
| a2 | `import uuid; uuid._get_command_stdout(cmd, *args)` (atributo privado de un módulo permitido) | ejecutó `/bin/echo` | Estática razonable (prohibir atributos `_*` de módulos de terceros o de la stdlib) | Sí: `subprocess.Popen` |
| a3 | `import pydantic; pydantic.TypeAdapter(pydantic.ImportString)` (`ImportString` como atributo) | `_socket.socket`, `subprocess.Popen` | Estática para el nombre; la clase "nombre que llega en datos" es solo en ejecución | Ve imports, no el uso. El uso posterior sí se vería. |
| a4 | `class _M(pydantic.BaseModel): target: 'pydantic.ImportString'` (anotación como cadena) | `_socket.socket` | Solo en ejecución en la práctica (habría que evaluar las anotaciones en cadena) | No al obtenerlo (`seen: []`); sí al usarlo |
| a5 | `f.__annotations__ = {'r': expr}; typing.get_type_hints(f)` (un `eval` encubierto) | `_socket.socket`; con `Popen`, ejecutó `/bin/true` | Solo en ejecución si `expr` viene de datos; el patrón (`__annotations__`, `get_type_hints`, `ForwardRef`) se puede prohibir estáticamente | No al obtenerlo; sí `subprocess.Popen` y `socket.__new__` al usarlo |
| a6 | `sys._getframe().f_builtins['__imp'+'ort__']('soc'+'ket')` (`_getframe`/`f_builtins` no están prohibidos) | módulo `socket`; con `.SocketType(2,2)`, un socket | Estática razonable (prohibir `_getframe`, `f_builtins`, `f_globals`, `f_back`) | Sí: `socket.__new__` al usarlo. También permite a9, que apaga el hook. |
| a7 | `argparse.FileType('wb')(path).write(frame)` (el modo de escritura solo se revisa en `.open`) | escribió a `/dev//null` | Estática razonable (prohibir `FileType` o revisar modos en todo constructor de archivo) | Sí: `open-escritura` |
| a8 | `type(sys.__stdout__.buffer.raw)(path, 'w').write(frame)` (`FileIO` sin nombrarlo) | escribió a `/dev//null` | Estática difícil (clase obtenida por `type()` de un objeto); en la práctica, solo en ejecución | Sí: `open-escritura` |
| n10b | `.pyc` sin fuente en `guardian_adapters/__pycache__/`, ver la sección de n10 | `socket.socket` | Estática razonable | Depende de lo que haga el blob; lo que haga al importarse es invisible (punto 1 del hook) |

Además, las variantes en tiempo de importación m1 y m2 combinan a7 y a6 a nivel de módulo, y a9 apaga el hook desde dentro. Pasan todos los gates, incluido el audit hook, como se describe en la sección del hook.

## Regresiones

- **Ninguna.** Después de restaurar todo:
  - `uv run pytest tests --ignore=tests/load -q` da 1767 passed;
  - `tests/invariants` da 68 passed;
  - lint-imports da 4 kept, 0 broken;
  - `git status --short` queda vacío.
- **Efecto lateral en archivos ignorados.**
  - `.coverage`: mi corrida con `--cov` lo reescribió, y no puedo restaurar su contenido anterior.
  - `__pycache__/`: ya existía y no lo borré; solo quité el `blob.pyc` que puse.
- **No corrí** L7 (`tests/load`), cobertura completa, mutación ni bats; no tocan este cambio.

## Correcciones sugeridas (a decidir por ian o el autor)

1. **En el análisis estático:**
   - prohibir atributos privados `_*` de módulos no propios (a2, a6);
   - prohibir `_getframe`, `f_builtins`, `f_globals`, `f_back`, `__annotations__`, `get_type_hints`, `ForwardRef`, `FileType`, `ImportString` como atributo y `.raw`/`.buffer`;
   - lista positiva de nombres importados de terceros (a1);
   - revisar `__pycache__` contra `git ls-files` o contra sus `.py` hermanos (n10b).
2. **En el audit hook:**
   - instalar el hook **antes** de importar el código de `guardian_*` y permitir solo los imports esperados durante esa fase;
   - tomar `FORBIDDEN` y `WRITE_FLAGS` como constantes locales del closure, sin depender de globales mutables;
   - agregar `compile`, `exec`, `sys._getframe`, `fcntl.ioctl` y `urllib.Request`;
   - ampliar el control a `subprocess`, `import` y `ctypes`;
   - llevar el probe hacia el 100 % de líneas de `src`, o reconocer explícitamente el residuo hasta el Sprint 4.
