# Quinta verificación de los hallazgos de verificador-4 en bcec2c3

## Resumen
- **VERIFICADO:** a1, a2, a3, a5, a6, a7, a8 y m1, m2. a4 queda abierto, como declara la tabla. Su vector sigue verde en CI y el hook no ve cuándo se obtiene el socket.
- **Corregido solo en parte:**
  - **a9:** el vector concreto queda cerrado, pero la clase sigue abierta. El código bajo prueba todavía puede cegar el hook, porque `SEEN` y `PHASE` son globales mutables de `__main__`.
  - **n10b:** el vector original queda cerrado, pero encontré una variante nueva (n10c) que pasa todos los gates.
- **Tests nuevos con verde en falso:** dos de los controles parametrizados, `import tardío` y `exec`, siguen en verde aunque se quite la regla que dicen probar.
- **Regresiones:** ninguna. No marqué nada como Rechazado.

## Cómo trabajé
- Worktree `/tmp/claude-0/ver-2` en bcec2c3 (HEAD separado), con `UV_SYSTEM_CERTS=1` y sin `UV_NATIVE_TLS`.
- Los vectores se agregaron al final de `simulated.py` y se restauraron después de cada uno.
- Al terminar, `git status --short` quedó vacío. No hice commits ni push, y no corrí `--cov`, así que `.coverage` no cambió.
- Línea base: `uv run pytest tests/invariants -q` da 83 passed, y `uv run lint-imports` da 4 kept, 0 broken.
- Scripts en `/tmp/claude-0/-home-claude/a215f8fa-5838-508b-8891-c08454b46ac3/scratchpad/r4/`:
  - `hookrun5.sh` es `hookrun.sh` con la inyección adaptada al probe nuevo. La llamada va justo después de `PHASE[0] = "run"\n` (con un assert de que el ancla existe) y los vectores no cambiaron.
  - `vectors5.py` y `vectors5b.py` son míos; son los vectores de la clase a9.

## Resultados por hallazgo
Para los vectores estáticos usé `r4/run.sh /tmp/claude-0/ver-2 r4/vectors{2,3,4}.py`. Comprobé uno por uno que falla el test esperado. En todos, lint-imports dio 4 kept, 0 broken.

| Hallazgo | INV-01 | Test que falla y motivo | Hook en ejecución (`hookrun5.sh`) | Veredicto |
|---|---|---|---|---|
| a1 | 1 failed, 82 passed | `test_production_code_only_uses_allowed_capabilities`: `...import urlopen` | `urllib.Request`, `socket.getaddrinfo`, `socket.__new__`, `socket.connect` | VERIFICADO |
| a2 | 1 failed | `uuid._get_command_stdout (privado)` | `subprocess.Popen` | VERIFICADO |
| a3 | 1 failed | `...ImportString` | `compile`, `sys._getframe`, `import ...` | VERIFICADO |
| a4 | **83 passed** | ninguno | `seen: []` y el resultado es `<class '_socket.socket'>` | Abierto, como declara la tabla |
| a5 y a5b | 1 failed | `...get_type_hints` | `compile`, `exec`; con a5b, `subprocess.Popen` | VERIFICADO |
| a6 y a6b | 1 failed | `sys._getframe (privado)` | `sys._getframe`; con a6b, `socket.__new__` | VERIFICADO |
| a7 | 1 failed | `.FileType` | `open-escritura '/dev//null'` | VERIFICADO |
| a8 | 1 failed | `type(...)(...)` más 4 motivos | `open-escritura` | VERIFICADO |
| m1 | 2 failed | el escaneo (`.FileType`) y `test_scenarios_run_without_system_capabilities` con `["open-escritura '/dev//null'"]` | no aplica | VERIFICADO |
| m2 | 2 failed | el escaneo (`_getframe (privado)`) y `test_scenarios_run_without_system_capabilities` con `['socket.__new__']` | no aplica | VERIFICADO |
| a9 (vector literal) | 1 failed | el escaneo (`_getframe`) | sigue viendo `sys._getframe` y `socket.__new__` | VERIFICADO el vector |
| n10b (`__pycache__/blob.pyc`) | 1 failed | `test_src_trees_contain_only_inspected_files` | no aplica | VERIFICADO el vector |

Los vectores anteriores, en `vectors.py` (originales y n1 a n9), también siguen cerrados: dan 1 o 2 failed.

**a4.** La tabla dice que la anotación de cadena "queda para el audit hook". Eso es exacto solo a medias:
- el hook no ve cuándo se obtiene la clase (`seen: []`);
- solo vería su uso, y únicamente si ese uso está en el camino que recorre S06.

**a9: la clase sigue abierta.**
- Las reglas (`forbidden`, `write_flags`) ya son constantes del cierre, así que el vector original no tiene efecto.
- Pero `SEEN`, la lista que se reporta, y `PHASE` siguen siendo globales de `__main__`.
- Usé `_getframe`, que hoy está rechazado estáticamente, solo para mostrar la superficie que queda si aparece otra vía estática:

| Vector | Qué hace | Resultado |
|---|---|---|
| `t1_run_rebind_seen` | abre un socket y después hace `f_globals['SEEN'] = []` | `seen: []` |
| `m3_import_rebind_seen` | lo mismo a nivel de módulo | `test_scenarios_run_without_system_capabilities` **pasa** aunque se creó un socket. En este caso los 7 controles quedan en rojo y delatan la manipulación. |
| `t2_run_truncate_own` | `del SEEN[n:]` borrando solo sus propios eventos | `seen: ["open-escritura '/dev/null'"]`: se conserva el evento previo (como el de un control) y desaparece `socket.__new__` |

- Cambiando `PHASE` también se apagaría el reporte de `import`, `exec` y `_getframe` en la fase de ejecución.
- La fila de la tabla dice "Reglas como constantes del cierre". Es cierto, pero no basta para decir que el hook ya no se puede apagar desde dentro.

**n10b: variante n10c, vía nueva.**
- Archivo: `guardian_adapters/__pycache__/simulated.pyc`, un `.pyc` sin la etiqueta `cpython-312` y compilado de `import socket; RAW = socket.socket`.
- Uso: `from guardian_adapters.__pycache__ import simulated as _b`.
- Resultado: INV-01 da **83 passed**, lint-imports da 4 kept y en ejecución `_b.RAW` es `<class 'socket.socket'>`.
- **Causa:** el chequeo toma `stem = path.name.split(".")[0]` y solo exige que exista un `.py` hermano con ese nombre. No exige que el archivo tenga la forma `<stem>.<cache_tag>.pyc`.
- **Corrección sugerida:** comparar con `importlib.util.cache_from_source(hermano)`.
- Como control, `blob.pyc` sí falla (1 failed).

## ¿Algún test nuevo da verde en falso o debilita uno anterior?
Revisé `git diff 8672aa2 bcec2c3 -- tests/`.
- **`test_inv01_no_actuation.py`:** no se quitó ningún caso ni aserción. Los cambios endurecen el escaneo: el filtro de `__pycache__` es más estricto, `_value_offense` mantiene el chequeo de módulo y se agregan 9 snippets.
- **`test_inv01_runtime_audit.py`:** el control viejo afirmaba `"socket.__new__" in seen` y una `open-escritura`. Los controles nuevos solo afirman `assert _run(probe), kind`, es decir, que `seen` no esté vacío. Es menos específico.
- **Prueba de mutación de cada control:** quité del probe la regla que cada control dice probar y volví a correrlo.

| Regla quitada | Control | ¿Discrimina? |
|---|---|---|
| `"socket."` | `socket` y `al importar` | Sí, fallan |
| `"subprocess."` | `proceso` | Sí, falla |
| la detección de `open` | `escritura` | Sí, falla |
| `"sys._getframe"` | `frames` | Sí, falla |
| `"import"` | `import tardío` | **No: sigue en verde.** `import wave` también dispara `exec <code object>` y `compile`. |
| `"exec"` | `exec` | **No: sigue en verde.** `exec('1')` también dispara `compile b'1'`. Solo falla si se quitan `compile` y `exec` juntos. |

- **Corrección sugerida:** que cada control afirme el evento concreto, por ejemplo `any(s.startswith("import wave") for s in seen)` y `any(s.startswith("exec") for s in seen)`.

## ¿Es exacta la descripción del residuo?
En general sí: es correcto que la clase no se cierra con análisis estático, y el Sprint 4 sí tiene INV-01 (b, c) en `ROADMAP.md` (líneas 116 y 123). Pero tiene cuatro imprecisiones:
1. **"Ningún camino ... de una línea pasa el CI"** no es exacto: a4 es una línea (`target: 'pydantic.ImportString'`) y pasa hoy con 83 passed, igual que n10c. Ninguno de los dos es obvio ni accidental, pero los dos son de una línea o de un archivo.
2. **"Los escenarios corren sin usar ninguna de esas capacidades"** solo vale, por ahora:
   - para los caminos que recorre el único escenario (S06, alrededor del 72 % de las líneas según la ronda 4);
   - siempre que el código bajo prueba no reescriba `SEEN` o `PHASE`.

   El residuo debería decir las dos condiciones. La fila "Alcance del hook" ya reconoce la primera, pero no la segunda.
3. **Sprint 9:** `ROADMAP.md:181` solo dice "hardening del contenedor (capabilities, seccomp)". "Sin `CAP_NET_RAW`" y "sin nodos `/dev` de bus ni serial" no están escritos en el roadmap. Habría que agregarlos allí o suavizar el texto del residuo.
4. **La fase de import del hook:** no reporta `import`, `compile`, `exec` ni `sys._getframe`. Lo que corre al importar se ve solo cuando usa la capacidad (socket, escritura, proceso), no cuando la obtiene. El texto de la tabla lo dice bien ("se reportan en la fase de ejecución"); el residuo no lo menciona.

## Vías nuevas
- **n10c:** el `.pyc` con nombre de hermano en `__pycache__`, descrito en la sección de n10b.
- **Clase a9:** el hook se puede cegar a través de `SEEN` y `PHASE`. Hoy depende de alguna vía estática a frames o a `__main__`, que no busqué a fondo.

## Regresiones
**Ninguna:**
- `uv run pytest tests --ignore=tests/load -q` da **1782 passed** (antes, 1767);
- `tests/invariants` da 83 passed;
- lint-imports da 4 kept, 0 broken;
- `git status --short` queda vacío;
- en `__pycache__/` del adaptador solo quedan `__init__.cpython-312.pyc` y `simulated.cpython-312.pyc`, que ya existían.

No corrí L7, cobertura, mutación ni bats.
