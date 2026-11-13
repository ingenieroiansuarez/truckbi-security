# Verificación independiente de las correcciones del PR-0002 (rama `feat/sprint-01-esqueleto-contratos-reloj` @ 36a191a)

Hallazgos: 24 marcados Corregido. **23 VERIFICADO, 1 NO VERIFICADO (ADV-0002-05).** Además encontré 3 brechas nuevas, una de severidad Alta.

Worktree: `/tmp/claude-0/ver-2`, en HEAD separado en 36a191a. No modifiqué la rama ni hice commits. Usé solo cambios temporales y los restauré: el directorio `tests/zz_verif/`, mutantes y vectores de INV-01 (con `git checkout`), y el `node_modules/` que creó pnpm. `git status --short` queda vacío. Mis scripts están en `/tmp/claude-0/-home-claude/a215f8fa-5838-508b-8891-c08454b46ac3/scratchpad/` (`vmut.py`, `p05.py`).

## Comandos generales y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest tests --ignore=tests/load -q` | 1728 passed |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-fail-under=100` | 1610 passed, líneas y ramas 100,00 % |
| `uv run pytest tests/load -q` (solo) | 4 passed en 8,0 s |
| `uv run pytest tests/adversarial -q` | 44 passed |
| ruff check | "All checks passed!" |
| ruff format --check | "104 files already formatted" |
| mypy | "no issues found in 16 source files" |
| lint-imports | "4 kept, 0 broken" |
| `tools/check_traceability.py` | 8 módulos, 0 errores |
| `guardian scenario run` sobre S06 | exit 0, 3 replays idénticos, sha `144ada42…` |
| G17 (`check_licenses.py`) | 38 paquetes, 0 rechazados |
| bandit (medium) | 0 |
| semgrep `python/lang` + `generic/secrets` | 385 reglas, 0 findings |
| `gitleaks git main..HEAD` | 8 commits, no leaks |
| bats `tests/tools` | 11 ok, 0 not ok |
| `pnpm install --frozen-lockfile --offline` (pnpm 10.28.0) | ok |
| `uv pip install --require-hashes -r tools/ci/requirements-bandit.txt` | instala bandit 1.9.4 |

- **gitleaks dir:** da un hit (`guardian-colombian-id`) en un `.pyc` de `__pycache__`, sin seguimiento en git. El fuente arma el valor en tiempo de ejecución y el escaneo de git sale limpio. No es hallazgo.
- **Copias literales de los tests:** `docs/revisiones/PR-0002/adversario-*-tests.py.txt` son idénticas byte a byte a los originales de `/tmp/claude-0/adv-2-AB` y `/tmp/claude-0/adv-2-CGE` (con `diff`). No pude contrastar los `.md` contra la salida original, porque no hay copia fuente.
- **Tests originales contra la rama corregida:** los copié literales en `tests/zz_verif/` (temporal). Resultado: **39 passed y 5 failed**. Los 5 rojos son exactamente los 5 marcados ADAPTADO, y fallan por el rechazo nuevo en la frontera, no por el bug:
  - AB, ADV-02 y CGE, ADV-57: `ContractViolation: $.events[0].at_seconds: resolución menor que 1 µs`.
  - ADV-05: `model_copy` lanza `ContractViolation` en `$.sequence` y `$.tenant_id`.
  - ADV-07: `$.events[0].payload.config_version: entero fuera del rango admitido`, ahora en `validate`.
  - ADV-08: el original reimplementaba `split("#")` dentro del propio test.

## Adversario A/B (ADV-0002-01 a 10)

### ADV-0002-01: VERIFICADO
- **Corrección:** `render_path` solo muestra los 95 nombres de `properties` de los schemas; cualquier otra clave sale como `[?]`.
- **Prueba directa:** `render_path(['payload', PIN, UID, cédula, hex, 'deadbeef', 'Payload'])` → `$.payload[?][?][?][?][?][?]`. PIN, UID y cédula los armé en tiempo de ejecución.
- **Tests originales (literales):** `..._from_raw_json[pin|uid]`, `..._from_object` y `test_rojo_cli_validate_does_not_echo_sensitive_key` pasan.
- **CLI:** `guardian scenario validate` con una clave de 4 dígitos y anidamiento de 34 niveles imprime `$.events[0].payload[?][0]…: anidamiento mayor que 32 niveles` y sale con 1.

### ADV-0002-02: VERIFICADO (adaptación aceptable; la elección entre las dos correcciones la decide ian)
- **Corrección elegida:** rechazar en la frontera un `at_seconds` con resolución menor que 1 µs. Es una de las dos que propuso el propio adversario.
- **Original:** exigía la otra opción (ordenar por el valor exacto), así que no puede pasar.
- **Por qué la adaptación no debilita lo exigido:** busqué violaciones del orden en 3000 escenarios aleatorios (1030 aceptados, 1970 rechazados). Entre los aceptados, la entrega quedó en orden de `at_seconds` sin ninguna violación. Por la CLI, `1.0000004` sale con 1 y el mensaje de contrato.

### ADV-0002-03: VERIFICADO
- Apliqué el mutante m34 (`int(at_seconds * 1_000_000)`) y lo corrí con `vmut.py`.
- Lo mata `tests/adversarial` (`test_mutante_offset_is_exact_for_decimal_seconds[2.01-…]`), que corre en CI G13.
- El resto de la suite no lo mata (1684 passed).

### ADV-0002-04: VERIFICADO
- El mutante m26 lo mata `test_mutante_self_check_fails_when_only_date_time_is_missing`, en `tests/adversarial` (CI G13).
- Igual que en 03, la suite unitaria por sí sola lo deja vivo (1684 passed).

### ADV-0002-05: NO VERIFICADO (cierre parcial)
**Lo que sí quedó cerrado:**
- El constructor, `model_validate`, `model_validate_json`, `model_validate_strings` y `model_copy` pasan por el schema. Los dos casos del adversario (constructor con PIN o tenant inválido, `model_copy` con `sequence=-1`) lanzan `ContractViolation`.

**Lo que sigue abierto:**
- La API pública de Pydantic `GuardianEvent.model_construct(...)` sigue armando un evento sin validar, y `serialize_event` lo emite sin revalidar. Lo reproduje con `p05.py` y un one-liner:
  ```
  forged = GuardianEvent.model_construct(**{**dict(good), 'tenant_id': 'OTRO TENANT', 'sequence': -1})
  serialize_event(forged)  -> emite bytes
  parse_event(...)         -> ContractViolation: $.sequence minimum; $.tenant_id pattern
  ```
- La segunda mitad del hallazgo ("serialize_event emite sobres inválidos") sigue reproducible.
- El docstring nuevo afirma "no existe un GuardianEvent que el schema rechace", y eso es falso.
- Tampoco se aplicó la segunda corrección propuesta: que `serialize_event` revalide.

**Sobre la adaptación del test:** es razonable, porque el `forged` original ya no se puede construir con `model_copy`. Pero no cubre la vía `model_construct`.

**Para cerrarlo:** sobrescribir `model_construct` para que valide o lance error, o hacer que `serialize_event` valide.

### ADV-0002-06: VERIFICADO
- `guardian scenario validate <inexistente>` → "error: no existe el archivo de escenario …", exit=2.
- `run` también da 2. El test original pasa.

### ADV-0002-07: VERIFICADO (adaptación aceptable)
- **Corrección:** la que propuso el adversario, `MAX_SAFE_INT` sobre `events[*].payload` en `validate_scenario`.
- `validate` ahora rechaza con ruta `$.events[0].payload.config_version`, así que "validate ok ⇒ run ok" vale para este caso. ESCENARIOS §1 se actualizó.
- **Detalle del test adaptado:** `assert run_scenario is not None` es una aserción vacía (solo mantiene el import). No debilita nada, pero no aporta.

### ADV-0002-08: VERIFICADO (con brecha nueva, ver N1)
Reproduje los tres vectores originales en el worktree y restauré después:

| Vector | Test INV-01 | lint-imports |
|---|---|---|
| `def immobilize_engine()` en `guardian_adapters/__init__.py` | 1 failed, 6 passed | 4 kept |
| `_TAG = "#"; engine_cut = None` | 1 failed, 6 passed | 4 kept |
| `socket.socket(socket.AF_CAN, SOCK_RAW, CAN_RAW).send` | 2 failed, 5 passed | 3 kept, **1 broken** |

- La adaptación del test (probar `_identifiers` por AST) es correcta: el original probaba su propia reimplementación de `split`.
- No se aplicó la parte de la propuesta que prohibía `fcntl` y `ctypes` (ver N1).

### ADV-0002-09: VERIFICADO
- `regressed()` implementa la regla de §0: mediana < 0,9 × base **y** IC alto < IC bajo de la base.
- Se suma un umbral absoluto de ≥ 2×50 ev/s, que va en la dirección estricta.
- `test_regression_rule_needs_both_conditions` cubre los dos lados. `tests/load` da 4 passed.
- Observación: se quitó el piso anterior de `baseline/2`. Ver N3.

### ADV-0002-10: VERIFICADO
- m33 lo mata `tests/unit/edge/test_runner.py::test_s06_golden_sequence_hash`.
- m51 lo mata `tests/unit/contracts/test_scenarios.py::test_load_reads_at_most_the_limit_plus_one`.
- Los dos mueren con la suite sin la carpeta adversarial.

### Observaciones Info del adversario A/B
- **`check_licenses` con prefijo `guardian-`:** corregido. Ahora es una lista cerrada `OWN_PACKAGES` y el test con `guardian-evil` pasa. VERIFICADO.
- **`check_traceability`:** ver ADV-62. VERIFICADO, con un residuo (N2).
- **QUALITY_GATES G15:** describe ahora `python/lang` y `generic/secrets`. VERIFICADO.
- **`1.0` aceptado como integer:** `_is_strict_integer`. `"seed": 1.0` da `$.seed: no cumple la regla type`. VERIFICADO.
- **GuardianEvent no hashable:** sigue igual (`hash` → `TypeError unhashable type: 'dict'`), y `copy.deepcopy` falla con `cannot pickle 'mappingproxy'`. Ya venía de antes, no es regresión. Queda como Info.
- **Symlink en Windows:** registrado como R17.

## Adversario C/G/E (ADV-0002-50 a 63)

### ADV-0002-50: VERIFICADO
- La regex ampliada detecta los 14 nombres del adversario (test adv50, original literal, pasa).
- El corpus de 20 nombres prohibidos y 9 permitidos queda en `test_detector_catches_known_bad_names`.

### ADV-0002-51: VERIFICADO
- No queda ninguna exención por archivo.
- El escaneo por AST salta solo comentarios y docstrings.
- Los dos tests adv51 originales pasan, y los vectores manuales de ADV-08 (1 y 2) fallan como deben.

### ADV-0002-52: VERIFICADO (con brecha nueva, ver N1)
- import-linter prohíbe ahora `socket`, `serial`, `scapy`, `canopen`, `pyvit` y `caringcaribou`.
- El vector `socket` deja "1 broken". El test adv52 pasa.

### ADV-0002-53: VERIFICADO
- `SimulatedSensorSource` rechaza los 6 `PORT_EVENT_TYPES` sin consumir secuencia.
- `SimulatedPortInputs` rechaza los tipos de sensor y los derivados.
- El runner enruta según el tipo. Los 4 tests adv53 pasan, más los nuevos tests L1 y L2.
- Residuo de diseño (Baja): `SENSOR_EVENT_TYPES = INPUT_EVENT_TYPES - PORT_EVENT_TYPES` es un complemento, no la lista cerrada que se propuso. Hoy coincide con door, panic, tamper, power, connectivity, motion, ignition y camera. Pero un tipo de entrada nuevo en el schema caería por defecto en el puerto de sensores (falla abierta).

### ADV-0002-54: VERIFICADO
- Hay tope para los float enteros (`1e300` da "rango") y normalización a `int`.
- Los tests adv54 pasan: `config_version 1e300` se rechaza, `3.0` y `3` serializan igual y `sequence 1.0` queda normalizado.

### ADV-0002-55: VERIFICADO
- Con `seed: 1.0`, `validate` y `run` salen los dos con exit=1 y `$.seed: no cumple la regla type del schema`, sin traceback.

### ADV-0002-57: VERIFICADO
- Es el mismo caso que ADV-02, con la misma adaptación y el mismo juicio (aceptable).
- La CLI con `[4e-7, 1e-7]` rechaza en `validate` y en `run`.

### ADV-0002-58: VERIFICADO (cierre por documentación)
- ADR-0013 y PROTOCOLO §1 documentan que la forma canónica no es JCS. U-17 queda abierta en INCOGNITAS.
- La normalización de `1.0` a `1` elimina, de paso, una de las dos divergencias con JS; `1e-07` sigue documentado.

### ADV-0002-59: VERIFICADO
- Agregados: `package.json` (`pnpm@10.28.0`), `pnpm-workspace.yaml`, `pnpm-lock.yaml` y `apps/simulator/package.json`.
- `pnpm install --frozen-lockfile --offline` da "Already up to date".

### ADV-0002-60: VERIFICADO
- Los tres archivos `tools/ci/requirements-*.txt` traen pin `==` y `--hash` en toda la cadena: 7/85, 29/380 y 67/919 (paquetes/hashes), 0 sin pin.
- El CI instala con `--require-hashes`, y lo probé en local con bandit.
- bats se instala con `npm ci` y `integrity` sha512 en el lockfile.

### ADV-0002-61: VERIFICADO
- `run S06` imprime los pendientes `expect`, `initial` y `context`.

### ADV-0002-62: VERIFICADO (con residuo, ver N2)
- Con las celdas L1 y L2 de `guardian_edge.cli` cambiadas por `` `pendiente` `` y `` `ninguno` ``, `check()` devuelve `['guardian_edge.cli sin test L1 o L2']`.

### ADV-0002-63: VERIFICADO
- T26 quedó antes de T27 y T28 en MODELO_AMENAZAS §3.

## Regresiones y brechas nuevas al revisar las correcciones

**N1 (Alta, sugerida con el mismo criterio que ADV-52): INV-01 (a) se salta con la stdlib por nombres que no se prohibieron.**
Lo probé en `simulated.py` y restauré después. En los cuatro casos el test INV-01 da **7 passed** y lint-imports da **4 kept, 0 broken**:

| Código agregado | Qué permite |
|---|---|
| `import _socket; _socket.socket(29, 3, 1).send(frame)` | CAN crudo con constantes numéricas (AF_CAN = 29, SOCK_RAW = 3, CAN_RAW = 1) |
| `importlib.import_module("soc" + "ket").socket(29, 3, 1)` | lo mismo, evitando el import directo |
| `os.open("/dev/ttyUSB0", os.O_WRONLY); os.write(fd, frame)` | escritura por serial sin `serial` |
| `import ctypes; ctypes.CDLL(None)` | acceso nativo arbitrario |

Corrección sugerida: agregar `_socket`, `fcntl`, `ctypes` e `importlib` al contrato forbidden. Para las rutas `/dev/tty*`, `/dev/can*` y `vcan`, buscar las cadenas en el escaneo AST.

**N2 (Baja): `check_traceability` cuenta como L1/L2 cualquier `.py` existente bajo un prefijo `tests/`.**
- `` `tests/../tools/check_licenses.py` `` como L1 y `` `tests/conftest.py` `` como L2 dan `check() == []`.
- Corrección sugerida: normalizar la ruta y exigir el nombre `test_*.py` dentro de `tests/`.

**N3 (Baja): G19 perdió el piso de `baseline/2`.**
- Con la regla nueva, un throughput muy bajo con muestras dispersas, por ejemplo `[600, 600, 600, 1400, 1400]` (mediana 600), puede no contar como regresión si el IC bootstrap alcanza la base. Solo lo atajaría el absoluto de ≥ 100 ev/s, y el test viejo sí fallaba.
- No lo medí en una corrida real: es el razonamiento sobre la fórmula.
- Corrección sugerida: conservar también un piso absoluto relativo a la base.

**Proceso y documentación (sin severidad de código):**
- `docs/revisiones/PR-0002.md` no consolida los hallazgos: dice "Adversarios: en curso", no tiene tabla de estados y no tiene la justificación que citan los 5 tests ADAPTADO ("ver docs/revisiones/PR-0002.md, ADV-0002-02/57"). Hay que completarlo (CLAUDE.md, METODOLOGIA §3.3).
- Los mutantes m26 y m34 solo los matan los tests de `tests/adversarial`, que corren en G13 pero no en el job de L1. Si esa carpeta se excluyera, revivirían.
- El commit e0b1cb1 es posterior a la base que revisaron los adversarios (950debb) y ninguno lo revisó:
  - baja el perfil `fuzz` de hypothesis de 1 000 000 a 20 000 ejemplos, compensado con el bucle de 600 s de `tools/fuzz_long.sh`;
  - refactoriza `_freeze_payload`;
  - cambia la instalación de bats en el CI.

  No lo considero un debilitamiento del gate, porque el gate es por duración, pero conviene que lo vea un adversario o ian.

No marqué ningún hallazgo como Rechazado.
