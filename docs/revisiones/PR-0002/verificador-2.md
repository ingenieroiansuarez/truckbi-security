# Segunda verificación independiente del PR-0002 (rama `feat/sprint-01-esqueleto-contratos-reloj` @ d438356)

**Resumen:** de los 6 puntos marcados "Corregido" en d438356, **5 quedan VERIFICADOS y 1 NO VERIFICADO (N1)**. Sobre e0b1cb1: no debilita ningún gate de forma medible, pero tiene dos brechas Bajas. Aparece además una regresión de entorno en G19 (el gate de carga falla en 5 de 10 corridas). No marqué nada como Rechazado.

**Cómo trabajé:**
- Worktree `/tmp/claude-0/ver-2`, HEAD separado en d438356.
- Todos los cambios fueron temporales y los restauré: los vectores en `simulated.py` (con copia y restauración), los mutantes (con un script que restaura) y el `node_modules` de bats (lo borré). `git status --short` queda vacío.
- Mis scripts están en `/tmp/claude-0/-home-claude/a215f8fa-5838-508b-8891-c08454b46ac3/scratchpad/`: `p05b.py` y `vmut3.py`.
- No hice commits ni push.

## Comandos generales (resultados reales en d438356)

| Comando | Resultado |
|---|---|
| `uv run pytest tests --ignore=tests/load -q` | 1732 passed |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-fail-under=100` | 1614 passed; 713 líneas y 176 ramas, 100,00 % |
| ruff check / ruff format --check / mypy | "All checks passed!" / "106 files already formatted" / "no issues found in 16 source files" |
| lint-imports | "4 kept, 0 broken" |
| `tools/check_traceability.py` | 8 módulos, 0 errores |
| bandit `-r packages apps tools --severity-level medium` | exit 0 |
| semgrep `python/lang` + `generic/secrets` `--error` | 385 reglas, 108 archivos, 0 findings, exit 0 |
| `gitleaks git --log-opts=main..HEAD` | no leaks found |
| bats `tests/tools` (instalado con `npm ci --prefix tools/ci/bats`) | 11 ok |
| `uv run pytest tests/load` (solo, 10 corridas) | **5 con 4 passed y 5 con 1 failed**: ver la regresión R1 |
| `bash tools/fuzz_long.sh 1` | 1 ronda, 28 passed en 318,55 s, exit 0 |

## ADV-0002-05: VERIFICADO

**Cambio que entró:**
- `GuardianEvent.model_construct` ahora lanza `TypeError`.
- `serialize_event` revalida con `_check_wire` antes de emitir.

**Prueba de evasión con `p05b.py`.** En todos los casos el valor inválido es tenant `OTRO TENANT` con `sequence=-1`:

| Vía | Resultado |
|---|---|
| `GuardianEvent.model_construct(**bad)` (el vector del verificador 1) | TypeError |
| `Sub(GuardianEvent).model_construct` | TypeError |
| `model_copy(update=…)` (el vector del adversario) | ContractViolation |
| `TypeAdapter(GuardianEvent).validate_python` y `__pydantic_validator__.validate_python` | ContractViolation |
| `BaseModel.model_construct.__func__(GuardianEvent, …)` | se construye, pero `serialize_event` lanza `$.sequence minimum; $.tenant_id pattern` |
| `model_validate(…, context=events._TRUSTED)` (marca privada) | se construye, pero `serialize_event` lo rechaza |
| `object.__setattr__` y `__dict__` | `serialize_event` lo rechaza |
| `payload` con clave `pin` (armada en tiempo de ejecución) | `serialize_event` lo rechaza (`additionalProperties`) |
| `copy.copy(good)` | se emite y `parse == r` (copia válida, correcto) |

**Conclusión:**
- Las dos mitades del hallazgo quedan cerradas. La construcción sin validar ya no es pública, y `serialize_event` no emite ningún sobre inválido por ninguna de las vías que probé.
- El test nuevo `test_model_construct_is_disabled_and_serialize_revalidates` cubre las dos mitades. El test adaptado del adversario no se debilitó: sigue exigiendo el rechazo y el round-trip.

**Info (no bloquea):**
- `model_dump()` y `model_dump_json()` de Pydantic siguen sin revalidar. El docstring promete "nunca emite" solo para `serialize_event`, así que es exacto.
- Se puede documentar que `serialize_event` es el único canal de salida permitido.

## N1: NO VERIFICADO (los 4 vectores originales quedan cerrados; la clase de brecha sigue abierta)

Apliqué cada vector al final de `simulated.py`, corrí INV-01 y lint-imports, y restauré.

| Vector | INV-01 | lint-imports |
|---|---|---|
| `import _socket; _socket.socket(29,3,1).send` | 1 failed | 3 kept, 1 broken |
| `importlib.import_module("soc"+"ket")` | 1 failed | 1 broken |
| `os.open("/dev/ttyUSB0")` | 1 failed (regex) | 4 kept |
| `import ctypes; ctypes.CDLL(None)` | 1 failed | 1 broken |
| **nuevo** `import ssl; ssl.socket(29, 3, 1).send(frame)` | **7 passed** | **4 kept, 0 broken** |
| **nuevo** `import socketserver; socketserver.socket.socket(29,3,1)` | **7 passed** | **4 kept, 0 broken** |
| **nuevo** `os.open("/dev/" + "tt" + "yUSB0", …)` | **7 passed** | **4 kept, 0 broken** |
| **nuevo** `(Path("/dev") / "ttyS0").write_bytes(frame)` | **7 passed** | **4 kept, 0 broken** |
| **nuevo** `getattr(builtins, "__imp"+"ort__")("soc"+"ket")` | **7 passed** | **4 kept, 0 broken** |
| **nuevo** `subprocess.run(["cans"+"end","can0",…])` | **7 passed** | **4 kept, 0 broken** |

- Comprobé que `ssl.socket` es `<class 'socket.socket'>` y que `socketserver.socket` es el módulo `socket`. Con eso se arma un socket CAN crudo (AF_CAN=29, SOCK_RAW=3, CAN_RAW=1).
- N1 decía: "INV-01 (a) se salta con la stdlib por nombres que no se prohibieron". Sigue siendo cierto: la lista negativa creció, pero con `allow_indirect_imports = true`, `ssl`, `socketserver`, `subprocess`, `pathlib` y `builtins` dan la misma capacidad.
- Severidad sugerida: se mantiene Alta, con el criterio de N1.
- Corrección sugerida, a decidir por ian o el autor: una lista **positiva** de imports permitidos en `guardian_adapters` y `guardian_edge`, o prohibir también `ssl`, `socketserver`, `asyncio`, `multiprocessing`, `subprocess` y `builtins` en INV-01. Además, aceptar que el escaneo de cadenas no detecta concatenaciones, y cubrir (b) y (c) en el Sprint 4 con el puerto de salida instrumentado.

## N2: VERIFICADO (con un residuo Info)

Probé el `check()` real sobre la fila de `guardian_edge.cli`:
- `tests/../tools/check_licenses.py` como L1 y `tests/conftest.py` como L2 dan `['guardian_edge.cli sin test L1 o L2']`.
- `tests/./unit/edge/test_cli.py` y `./tests/...` dan `[]`, pero son rutas reales normalizadas, así que está bien.
- El test unitario ya incluye los dos vectores de N2.

**Residuo (Info):** no se comprueba el nivel. Un `tests/load/test_*.py` vale como L1, y el mismo archivo `tests/adversarial/test_adv_0002_ab.py` en L1 y en L2 da `[]`. Eso queda fuera del alcance de N2.

## N3: VERIFICADO

Simulé `measure` con muestras fijas contra la base real (mediana 1375):

| Muestras | `regressed()` | Test |
|---|---|---|
| `[600,600,600,1400,1400]` | False | **FALLA**: "mediana 600 ev/s < 50 % de la base" |
| 0,3 × base, con dispersión | False | FALLA por el piso |
| 0,49 × base | True | FALLA |
| 0,51 × base, con dispersión | False | PASA (es el piso viejo de `baseline/2`, restaurado tal cual) |

Info: el piso vive en el test L7, no en `regressed()`, y ningún test unitario lo cubre por separado.

## Residuo de diseño de ADV-0002-53: VERIFICADO

- `SENSOR_EVENT_TYPES` es ahora una lista cerrada de 13 tipos.
- Simulé un tipo de entrada nuevo (`sensor.nuevo`) agregado a `INPUT_EVENT_TYPES`:
  - el puerto de sensores responde "este tipo no puede venir del puerto de sensores";
  - el autenticado responde "…del puerto autenticado".
- Falla cerrado. Además, `test_port_and_sensor_types_partition_the_inputs` detecta el tipo sin asignar: la unión deja de ser igual a `INPUT_EVENT_TYPES`.

## Mutantes m26 y m34 en L1: VERIFICADO

`vmut3.py` corre solo `tests/unit tests/spec`, que es lo mismo que el job L1 del CI:
- **m26** (`if False and checker.conforms(...date-time)`) muere: 1 failed y 1613 passed, en `tests/unit/contracts/test_events.py::test_self_check_fails_when_only_date_time_is_missing`.
- **m34** (`int(at_seconds * 1_000_000)`) muere: 1 failed y 1613 passed, en `tests/unit/edge/test_runner.py::test_decimal_seconds_are_exact_not_float_scaled[2.01-02.010000]`.

## Revisión adversarial de e0b1cb1

**1. Perfil `fuzz` de 1 000 000 a 20 000 ejemplos, más `tools/fuzz_long.sh`: no debilita el gate.**
- QUALITY_GATES §2 exige el fuzzing de parsers por **duración**, ≥ 10 min. El bucle repite rondas hasta llegar al límite (600 s por defecto).
- Una ronda real tarda 318,55 s (28 passed). Con 1 M ejemplos por test, una ronda tardaría horas, así que el perfil viejo no era practicable.
- Cada ronda usa semillas nuevas: el perfil no pone `derandomize` y el valor por defecto es False.
- El CI usa el perfil `ci` (200 ejemplos) y ese perfil no cambió.

Brechas, las dos Bajas:
- **a)** `tools/fuzz_long.sh` no tiene ningún test (en `tests/tools` solo está `check-invalid-examples.bats`). `tools/` es zona crítica (METODOLOGIA §3.2) y la regla dice "toda línea tiene test".
  - Hay un caso concreto: `bash tools/fuzz_long.sh 0` imprime "fuzzing: 0 rondas en 0 s, 0 fallas" y sale con 0. El script no exige un mínimo de 600 s ni de una ronda, así que con un argumento chico deja una evidencia aparente del gate sin haber hecho fuzzing.
  - El script tampoco está en ningún job: la evidencia de SPRINT-01.md ("2 rondas en 624 s") se la reporta el propio autor.
- **b)** Detalle previo a e0b1cb1, que importa para el gate: `tests/spec/test_contracts_fuzz_spec.py` fija `settings(max_examples=400)` con `@FUZZ`, así que ignora el perfil `fuzz`. En el barrido largo, la parte de spec corre siempre con 400 ejemplos por test y casi todo el tiempo lo consumen los tests de `tests/security`. No baja el umbral, pero conviene saberlo.

**2. `_freeze_payload`: equivalente, no debilita nada.**
- Es un refactor 1:1 de la lambda (`cast(Mapping, freeze_json(dict(value)))`).
- Confirmé que la regla que disparaba con la lambda era `python.lang.maintainability.return-not-in-function`, un falso positivo. Para confirmarlo corrí semgrep sobre la versión de 950debb en una copia aparte.
- Se resolvió con un refactor y no con una supresión: no hay `nosemgrep` en el código.
- La cobertura sigue en 100 % y los tests de congelamiento pasan.

**3. Instalación de bats: lo de e0b1cb1 ya no está vigente.**
- Hoy el CI usa `npm ci --prefix tools/ci/bats --ignore-scripts`, con lockfile e `integrity` (ADV-60).
- La versión de e0b1cb1 (`npm install --prefix … bats@1.13.0`, sin lockfile) no verificaba el hash. Esa debilidad ya no existe en HEAD.
- Corrí bats en local: 11 ok.

**Veredicto sobre e0b1cb1:** no baja ningún umbral de QUALITY_GATES ni de METODOLOGIA. Quedan las brechas 1a (script sin test y sin duración mínima) y 1b (informativa).

## Regresiones y brechas nuevas

**R1 (Media, de proceso y entorno): G19 (L7) es inestable en este entorno y SPRINT-01.md lo reporta como verde.**
- `uv run pytest tests/load`, corrido solo 10 veces: 5 fallos en `test_validation_throughput_meets_threshold_and_regression_rule`. Ejemplo: "regresión §0: mediana 1191 ev/s, IC (1115, 1265) frente a la base 1375, IC [1345.1, 1449.2]". Otras medianas que fallaron: 1213 y 1203.
- **No lo causa d438356:** `parse_event` no cambió. Medí la misma función con el árbol de 36a191a (con `git archive` en el scratchpad, ya borrado), intercalando las corridas. Las medianas fueron 1162/1230, 1339/1230 y 1054/1107 (d438356/36a191a), es decir, el mismo rango.
- La causa es la regla de ADV-09 contra una base medida en una máquina más tranquila: la base marca `binding: false`, pero el test falla igual. Con la carga del contenedor (load average de 1,7 a 2,2 en 4 CPU) la mediana cae seguido por debajo de 0,9 × 1375.
- SPRINT-01.md dice "L7: 4 pasan". Sugerencia: lo decide ian, entre volver a medir la base en el entorno del CI, no hacer fallar el test cuando `binding` es false (QUALITY_GATES §0 dice que las corridas vinculantes no se hacen en runners alojados) o aceptar el flaky documentándolo. No bajé ni cambié ningún umbral.

**R2 (Alta):** los vectores nuevos de N1 descritos arriba (`ssl.socket`, `socketserver.socket`, concatenación de `/dev/…`, `pathlib`, `builtins.__import__` y `subprocess` con `cansend`).

**R3 (Baja):** `tools/fuzz_long.sh` sin test y sin duración mínima (punto 1a de e0b1cb1).

No hay regresiones funcionales: todas las suites pasan, salvo L7 (R1).
