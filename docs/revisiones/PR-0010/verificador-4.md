# PR #10: cuarto verificador (sobre `74ccf8a`)

- Rama verificada: `feat/sprint-03-reducer-reglas`, commit `74ccf8a`. Diff revisado: `git diff 3784257..74ccf8a`, que es un solo commit: `74ccf8a fix(domain): R-007 consume los fallos que formaron evidencia aunque el tope la saque`.
- Worktree propio: `/tmp/claude-0/verif-0010d`, rama local `verif/0010d`. No hice push.
- Alcance:
  - V3-0010-01 y V3-0010-02, los dos "Corregido" de la tabla del verificador 3 en `docs/revisiones/PR-0010.md`;
  - comprobar que V2-0010-01 y V0010-03 siguen cerrados.
- No escribí el código ni los hallazgos. No modifiqué código de producción ni tests existentes. No corrí mutmut. Los mutantes los apliqué a mano en copias del dominio en el scratchpad y los cargué con `PYTHONPATH`. Comprobé con `guardian_domain.__file__` que se cargaba la copia.

**Resultado:**

| Hallazgo | Veredicto |
|---|---|
| V3-0010-01 | VERIFICADO |
| V3-0010-02 | VERIFICADO |
| V2-0010-01 | Sigue cerrado |
| V0010-03 | Sigue cerrado |

No encontré hallazgos nuevos (V4-0010-NN). Dejo una observación menor de cobertura de mutación, sin severidad (ver abajo).

## Commit nuevo en `verif/0010d` (sin push)

- `12a82ad` test(domain): variantes de V3-0010-01 del cuarto verificador del PR #10.
  - Agrega solo `tests/adversarial/test_verif4_0010.py`, con 4 tests, todos verdes en `74ccf8a`. No hay ninguno `xfail` porque no hay hallazgo nuevo.
  - Pasan `ruff check`, `ruff format --check` y `mypy` sobre el archivo.

## Comandos ejecutados y resultados reales

Antes de uv: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-report=term-missing --cov-fail-under=100` | 3531 passed, 1 skipped. Salida 0. Cobertura 100,00 % (2967 sentencias, 754 ramas) |
| `uv run pytest --ignore=tests/load --ignore=tests/unit --ignore=tests/spec` (con mis tests) | 372 passed, 9 xfailed (3:08). Antes eran 10 xfailed: el de V3-0010-01 ahora pasa |
| `diff docs/revisiones/PR-0010/test_verif3_0010.original.py.txt tests/adversarial/test_verif3_0010.py` | Solo se quitaron el `xfail` de V3-0010-01 y el `import pytest`. No cambió ninguna aserción |
| `git diff --stat 3784257..74ccf8a` | `test_verif_0010.py`, `test_verif2_0010.py` y `tests/spec` no se tocaron |
| Unit+spec (`pytest tests/unit tests/spec`) con cada mutante aplicado a mano (tabla abajo) | Los 3 mutantes de V3-0010-02 los mata el test nuevo. Los mutantes de las líneas nuevas de V3-0010-01 también mueren |
| Tests dirigidos (`-k 'v4_0010 or v3_0010 or v2_0010_01 or v0010_03'`) contra `74ccf8a`, `3784257` y los mutantes | `74ccf8a`: 7 passed. `3784257`: falla `test_v3_0010_01` (y los míos, que usan `formed`) |
| Fuzzer diferencial `scratchpad/v4/fuzz4.py` (abajo), `3784257` contra `74ccf8a` | 1200 semillas × 300 eventos. 52 semillas tienen un cierre R-007 con un fallo formado cuya evidencia ya salió por el tope. 13 semillas difieren, y las 13 a partir de ese cierre. 0 diferencias sin explicar |

## V3-0010-01: VERIFICADO

### La corrección

- `IdentityFailure.formed` (`state.py:189`, valor por defecto `False`) se pone en `True` en el fallo que hace que la suma llegue al umbral (`reducer.py:638-640`). Se marca antes de `_add_evidence`.
- `_unconsumed_failures` (`reducer.py:627`) consume hasta el último fallo con `formed`, sin mirar `state.evidence`.
- Así, el tope de evidencia (`SOURCE_LIMIT`) ya no influye.

### Evidencia

- `test_v3_0010_01_…` (sin cambios en sus aserciones):
  - verde en `74ccf8a`;
  - rojo con el dominio de `3784257`.
- **Variante del tope vaciado por un solo evento.** `test_v4_0010_evicted_by_one_aggregate_tamper_still_consumes_the_formed_failures`: un tamper agregado con 256 `sensor_ids` saca la evidencia `identity`. Después del cierre, `identity_failures == ()`. Un fallo nuevo más un tamper de s1 no abren incidente. Verde.
- **Dirección insegura: que consuma de más.**
  - Busqué un caso en que haya un fallo no formado *después* de uno formado: f1 y f2 en t=0, f3 en t=300 (forma), f4 en t=650. En ese momento f1 y f2 ya vencieron por la ventana, la suma es 2 y f4 no forma.
  - Saqué la evidencia con el tope y cerré.
  - `test_v4_0010_failure_below_threshold_after_a_formed_one_survives_the_close` comprueba que tras el cierre queda exactamente f4, y que con dos fallos más se forma evidencia. Verde: f4 no se consume.
- **Varios fallos formados.** `test_v4_0010_close_consumes_up_to_the_last_formed_failure_not_the_first`: el 3.º y el 4.º fallo forman, y se consumen los cuatro. Verde.
- **`state_hash` ve el campo nuevo.** `test_v4_0010_state_hash_sees_the_formed_flag`: dos estados que solo difieren en `formed` tienen hashes distintos. `asdict` incluye el campo. Verde.
- **Fuzzer diferencial** (`fuzz4.py`):
  - Huella por paso: `repr(decisiones)` + `state_hash` del estado con `identity_failures` reducido a `(event_id, attempts, at)`. Así comparo con `3784257`, que no tiene `formed`.
  - Tercio de semillas con tamper agregados de hasta 260 sensores, para forzar el tope.
  - En la corrida de `74ccf8a` se marca cada cierre R-007 en que algún fallo con `formed` ya no tiene su evidencia en el estado.
  - Resultado: 13 de 1200 semillas difieren. En las 13, la primera diferencia está en ese cierre o después. Ninguna diferencia aparece sin ese cierre.
  - Conclusión: el cambio solo altera el comportamiento en el caso de V3-0010-01.

### Por qué no hay otra divergencia entre `formed` y "la evidencia sigue en el estado"

- `evidence` solo se reescribe en tres lugares:
  - el vencimiento (`reducer.py:280`): el fallo y su evidencia tienen el mismo `at` y la misma ventana, así que vencen juntos;
  - el tope (`reducer.py:391`): es el caso corregido;
  - R-007 (`reducer.py:527`): consume los fallos en el mismo `replace`.
- Ningún paquete fuera del dominio construye ni persiste `IdentityFailure` o `GuardianState` (`grep`), así que el campo nuevo no rompe ningún códec.
- Ningún documento fuera de `revisiones` lista los campos de `IdentityFailure`.

### Mutantes de las líneas nuevas

Los generé con `mutmut.mutation.file_mutation.mutate_file_contents`, solo para leer el texto, y apliqué cada uno a mano. Corrí `pytest tests/unit tests/spec`:

| Mutante (número de mutmut) | Cambio | unit+spec |
|---|---|---|
| `_identity_failed` 27 | `formed=False` | muere (`test_close_consumes_only_identity_failures_that_formed_evidence`) |
| `_identity_failed` 21 | `failures[:+1]` | muere (`test_source_lists_are_capped`) |
| `_identity_failed` 22 | `failures[:-2]` | muere (`test_source_lists_are_capped`) |
| `_identity_failed` 32 | quita `identity_failures=failures` del segundo `replace` | muere (`test_close_consumes_…`) |
| `_unconsumed_failures` 8 | `default=+1` | muere |
| `_unconsumed_failures` 9 | `default=-2` | muere |
| `_unconsumed_failures` 10 | `last - 1` | muere |
| `_unconsumed_failures` 11 | `last + 2` | muere |
| Manual, no es de mutmut | `if not f.formed` | muere |

Los mutantes 24–26 y 28–31 se reducen a los de esta tabla (`formed=None` o falso, o el estado no se actualiza), así que no los corrí por separado.

## V3-0010-02: VERIFICADO

El test nuevo es `test_fault_cap_drops_the_open_door_of_an_evicted_sensor_reopened_late` (`tests/unit/domain/test_reducer.py:890`):

- tiene el mismo escenario y las mismas tres aserciones que `test_v3_0010_02_…`;
- usa los helpers de los unitarios;
- está en `tests/unit`, que es lo que corre mutmut.

Copias del dominio de `74ccf8a` con cada mutante aplicado a mano, y `PYTHONPATH=<copia> uv run pytest -q tests/unit tests/spec` (solo unit y spec):

| Mutante | Cambio aplicado | Resultado |
|---|---|---|
| Ninguno (base) | — | 3531 passed, 1 skipped |
| `_Faults.commit` 9 | quita `doors_open=self.doors,` del `replace` | 1 failed: **`test_fault_cap_drops_the_open_door_of_an_evicted_sensor_reopened_late`**, 3530 passed |
| `_Faults.mark` 15 | `d.sensor_id != oldest` → `==` | 1 failed: **el mismo test**, 3530 passed |
| `_detect_stuck_doors` 9 | `continue` → `break` | 1 failed: **el mismo test**, 3530 passed |

En los tres casos, el test nuevo es el único que falla, así que es él quien mata los tres mutantes. El verificador 3 había mostrado que antes sobrevivían en unit+spec.

Sobre la descripción en `PR-0010.md`: la tabla dice que "mata el mutante de `commit`". En realidad mata los tres. La descripción se queda corta, no es un error.

## V2-0010-01 y V0010-03: siguen cerrados

- Los dos tests están verdes en `74ccf8a`:
  - `test_v2_0010_01_sub_threshold_identity_failures_are_not_consumed_by_the_close`;
  - `test_v0010_03_pre_close_identity_failures_do_not_reopen_in_recovery`.
- Sus archivos no cambiaron en el diff.
- Los dos tests siguen siendo sensibles: V2-0010-01 se pone rojo con los mutantes `not f.formed`, 8, 9 y 11, y V0010-03 con `formed=False`, 10 y 32.

## Hallazgos nuevos

Ninguno.

### Observación, sin severidad y fuera de lo que mide la compuerta

Si `max` se cambia por `min` en `_unconsumed_failures` (consumir solo hasta el *primer* fallo formado), unit+spec dan 3531 passed. Ese cambio no es un operador de mutmut, así que no afecta a G08.

El comportamiento sí cambiaría:

- con dos fallos formados, el segundo seguiría contando después del cierre;
- dos fallos nuevos más un tamper abrirían un incidente en RECOVERY.

Lo detecta mi test verde `test_v4_0010_close_consumes_up_to_the_last_formed_failure_not_the_first` (rojo con ese cambio, 1 failed y 3 passed en el archivo). Si se quiere blindar en unit, basta llevarlo a `test_reducer.py`. Decide el autor o ian.

## Lo que intenté sin encontrar problema

- **Consumo de más:**
  - un fallo bajo el umbral posterior a uno formado, con la evidencia sacada por el tope;
  - varios fallos formados;
  - un fallo formado que vence por la ventana antes del cierre.

  En todos se conserva lo que debe conservarse.
- **El tope de `identity_failures`** (`SOURCE_LIMIT - 1` anteriores):
  - si saca al fallo formado, los que quedan son todos posteriores y se conservan, que es lo coherente;
  - mientras el formado sigue en la lista, todo fallo posterior suma hasta el umbral y queda también formado.
- **`state_hash`, persistencia y códecs:** el campo entra en el hash. Ningún otro código serializa `IdentityFailure`.
- **El escenario de V3-0010-01 con el tope vaciado por un solo evento agregado** (el original usaba 255 relecturas): está cerrado.
- **Debilitamiento de tests existentes:**
  - `test_verif3_0010.py` solo perdió el `xfail`;
  - `test_verif_0010.py`, `test_verif2_0010.py` y `tests/spec` no cambiaron;
  - el test unitario nuevo de V3-0010-02 tiene las mismas aserciones que el del verificador 3.

## Lo que no pude revisar

- **Mutación completa:** no corrí mutmut, por instrucción. No verifiqué el puntaje de G08 en el CI sobre `74ccf8a`. G08 sigue abierto por `guardian_contracts/__init__.py` y lo decide ian.
- **Carga:** no la corrí. Las correcciones agregan un `replace` solo cuando se alcanza el umbral de identidad, así que no es un camino caliente.
- **Scripts:** los scripts y salidas del scratchpad no están en el repo y pueden borrarse:
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v4/fuzz4.py`;
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v4/cmp4.py`;
  - `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v4/runmut.sh`;
  - las copias mutadas en ese mismo directorio.
