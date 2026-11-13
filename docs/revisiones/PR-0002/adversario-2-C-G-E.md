# Revisión adversarial PR #2 (feat/sprint-01-esqueleto-contratos-reloj): enfoques C, G, E

Revisor adversarial con enfoques C (invariantes de seguridad física), G (contratos) y E (seguridad). Trabajé en el worktree `/tmp/claude-0/adv-2-CGE`, rama `adv/2-CGE`, con el commit local `3081d42` (sin push). Las reproducciones están en `/tmp/claude-0/adv-2-CGE/tests/adv/test_adv_0002_cge.py`: 29 tests que fallan a propósito con el código actual.

Comando: `cd /tmp/claude-0/adv-2-CGE && uv run pytest tests/adv -q` → `29 failed in 1.08s`.

Línea base del PR, sin mis tests: `uv run pytest -q` → `1659 passed in 40.22s`; `uv run lint-imports` → `4 kept, 0 broken`.

Nota: `tests/adv/` no debe llegar a `main` tal cual, porque son tests rojos de reproducción.

---

## Hallazgos

### ADV-0002-50: el detector de nombres de INV-01 (a) no ve rutas de actuación comunes
- **Severidad:** Media. **Enfoque:** C. **Veredicto:** CONFIRMADO.
- **Ubicación:** `tests/invariants/test_inv01_no_actuation.py`, `FORBIDDEN_WORDS`.
- **Reproducción:** `uv run pytest tests/adv -k adv50`. Fallan 14 nombres:
  - CAN crudo de la biblioteca estándar: `socket.AF_CAN`, `CAN_RAW`, `can_send`.
  - Variantes en español: `cortar_motor`, `corte_motor`, `inhibir_arranque`, `bloquear_puertas`. La regex solo cubre `corte_de_motor` y `bloqueo_de_puerta`.
  - Otras rutas de actuación: `kill_switch`, `fuel_cut`, `engine_stop`, `stop_engine`, `disable_ignition`, `starter_relay_off`, `set_digital_output`.
- **Impacto:** G13/INV-01 (a) da verde sobre código que nombra explícitamente una ruta de actuación. `test_detector_catches_known_bad_names` solo prueba 6 nombres que ya están en la regex, así que no mide la cobertura del detector.
- **Corrección propuesta:**
  - Ampliar la regex con `AF_CAN|CAN_RAW|PF_CAN|can_send|cort(e|ar)_?(de_)?motor|inhib|bloque(o|ar)_?(de_)?puerta|kill_?switch|fuel_?cut|(stop|shutdown)_?engine|engine_?(stop|off)|relay|digital_?out|dout`.
  - Agregar un corpus de nombres prohibidos, en inglés y en español, que el test deba detectar.

### ADV-0002-51: la excepción por archivo completo y el corte en `#` ocultan código de actuación
- **Severidad:** Media. **Enfoque:** C. **Veredicto:** CONFIRMADO.
- **Ubicación:** `tests/invariants/test_inv01_no_actuation.py::test_no_actuation_identifiers_in_code`. El problema está en dos líneas:
  - `allowed = {"packages/adapters/src/guardian_adapters/__init__.py"}` exime el archivo entero, no solo su docstring.
  - `code = line.split("#", 1)[0]` corta también un `#` que esté dentro de una cadena.
- **Reproducción:** `uv run pytest tests/adv -k adv51`. Los dos tests dan `DID NOT RAISE AssertionError`:
  - Con `def send_can_frame(bus): bus.write(b'immobilize')` dentro de `guardian_adapters/__init__.py`, el test de INV-01 pasa.
  - Con `TAG = "#"; send_can_frame(bus)` en cualquier módulo, también pasa.
- **Impacto:** el archivo que declara "no existe ningún adaptador de actuación" es justo el único lugar donde se puede definir uno sin que el gate lo vea.
- **Corrección propuesta:**
  - Analizar con `ast` y `tokenize`: revisar nombres, atributos, definiciones e imports, y saltar solo los tokens de comentario y los docstrings.
  - Quitar la excepción por archivo. Si hace falta una, que sea por número de línea y contenido exacto.

### ADV-0002-52: el contrato INV-01 de import-linter no prohíbe `socket`, `serial` ni `scapy` en adapters/edge
- **Severidad:** Alta (junto con 50: es un bypass completo de INV-01 (a) en zona crítica). **Enfoques:** C y E. **Veredicto:** CONFIRMADO.
- **Ubicación:** `pyproject.toml`, contrato `INV-01 (a)`:
  - `forbidden_modules = ["can", "cantools", "canmatrix", "j1939", "udsoncan", "isotp", "pymodbus"]`.
  - `socket` y `serial` solo están prohibidos en `guardian_domain`.
  - Faltan además `scapy` (`scapy.contrib.cansocket`), `canopen`, `pyvit` y `caringcaribou`. Los dos últimos están en `FORBIDDEN_PACKAGES` del test de lockfile, pero no en import-linter.
- **Reproducción:** `uv run pytest tests/adv -k adv52` → `AssertionError: "socket"`.
- **Impacto:** un módulo en `guardian_adapters` o `guardian_edge` que haga `socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW).send(frame)` no agrega ninguna dependencia al lock. Por eso pasa:
  - import-linter;
  - el test de lockfile;
  - el detector de nombres (ADV-50, `AF_CAN` y `CAN_RAW` no están).

  Es una escritura CAN con la biblioteca estándar que deja verde todo G04/G13 hasta que llegue INV-01 (b) en el Sprint 4. Con `serial`, lo mismo vale para órdenes por serial al Teltonika.
- **Corrección propuesta:**
  - Prohibir `socket`, `serial`, `scapy`, `canopen`, `pyvit` y `caringcaribou` fuera de un único módulo de salida permitido (el futuro `OutboundPort`).
  - Buscar `AF_CAN`, `PF_CAN` y `CAN_RAW` por AST en todas las fuentes.

### ADV-0002-53: el puerto `SensorSource` acepta acciones de operador, configuración, mantenimiento e identidad
- **Severidad:** Alta. **Enfoque:** C (ADR-0010, regla 3 de CLAUDE.md, T23 y T24). **Veredicto:** CONFIRMADO para el comportamiento. El impacto es PLAUSIBLE: todavía no hay reducer.
- **Ubicación:** `packages/adapters/src/guardian_adapters/simulated.py`, `SimulatedSensorSource.emit` y el `Protocol` `SensorSource`. Solo rechaza `DERIVED_EVENT_TYPES`.
- **Contradicción:** `docs/arquitectura/ARQUITECTURA.md`, tabla de puertos:
  - `SensorSource` → "ESP32-S3 por serial autenticado";
  - `OperatorActionSource` → "mock-cloud (`/actions` firmadas)";
  - `ConfigurationProvider` → firmada;
  - `IdentityVerifier` → reto-respuesta.

  PROTOCOLO_EVENTOS §4 dice: "El edge verifica la firma antes de convertirlas en `incident.action` o `maintenance.window_opened`".
- **Reproducción:** `uv run pytest tests/adv -k adv53`. El puerto de sensores acepta y devuelve como `GuardianEvent` válido cada uno de estos casos:
  - `incident.action` con `action: close`, `actor_kind: operator`, `channel: remote_signed`;
  - `config.applied`;
  - `maintenance.window_opened`;
  - `identity.authenticated`.

  Los 4 casos fallan en el test (`DID NOT RAISE`).
- **Impacto:** MVP_Y_FASES dice que "pasar de fase es cambiar adaptadores". Este PR fija el contrato del puerto, y la placa de sensores física que lo implemente podría emitir un cierre de incidente "de operador por canal firmado" o abrir una ventana de mantenimiento sin firma. `channel: remote_signed` es una etiqueta, no una firma, y `source: edge` es "coherencia, no autenticación" (PROTOCOLO §1). Ningún test exige que una fuente de sensores rechace estos tipos.
- **Corrección propuesta:**
  - Restringir `SensorSource.emit` a una lista cerrada de tipos de sensor: door, panic, tamper, power, connectivity, motion, ignition y camera.
  - Producir `incident.action`, `maintenance.*`, `config.applied` e `identity.*` solo desde sus puertos (`OperatorActionSource`, `ConfigurationProvider`, `IdentityVerifier`).
  - Si el runner necesita inyectarlos, que use un doble de esos puertos.
  - Agregar un test L1 y L2 que pruebe el rechazo.

### ADV-0002-54: los enteros escritos como float saltan el tope ±(2^53 − 1) y rompen la unicidad de la forma canónica
- **Severidad:** Media. **Enfoque:** G. **Veredicto:** CONFIRMADO.
- **Ubicación:** `packages/contracts/src/guardian_contracts/_json.py::_check_scalar`. El tope solo se aplica a `int`, y `jsonschema` trata `1e300` y `3.0` como `"integer"`.
- **Contradicción:** PROTOCOLO_EVENTOS §1 dice "enteros dentro de ±(2^53 − 1) en todo el evento, incluso en campos sin `maximum`". ADR-0013 §3 dice lo mismo.
- **Reproducción:** `uv run pytest tests/adv -k adv54`.
  - `config.applied` con `config_version: 1e300` se acepta y se serializa como `"config_version":1e+300`.
  - `identity.failed` con `attempt_count: 3.0` se serializa como `3.0`, y con `3` como `3`. El mismo evento lógico da dos `serialize_event` distintos y por lo tanto dos `sequence_hash` distintos.
  - `sequence: 1.0` se acepta. Pydantic lo convierte a `1`, mientras que en el payload el float se conserva.
- **Impacto:**
  - Un `config_version` absurdo pasa la frontera.
  - La forma canónica no es única. Eso afecta a la comparación de replays (G10/INV-04) y a cualquier hash o firma futura (T24).
- **Corrección propuesta:** en `check_json_value`, aplicar el tope a los float con `is_integer()`. Mejor todavía: normalizar a `int` los float enteros donde el schema pide `integer`, o rechazarlos.

### ADV-0002-55: una semilla `1.0` pasa `validate` y hace que `run` termine con un traceback de `TypeError`
- **Severidad:** Media. **Enfoques:** G y E (T27: "toda falla es `ContractViolation`"). **Veredicto:** CONFIRMADO.
- **Ubicación:** `scenarios.py` deja pasar `seed` como float porque el schema lo acepta como `integer`. Después, `DeterministicIdGenerator.__init__` lanza `TypeError` y el runner no lo captura.
- **Reproducción:**
  - Copiar S06 con `"seed": 1.0` y ejecutar `uv run guardian scenario validate <archivo>` → `ok: ... (S06, 2 eventos)`, código 0.
  - `uv run guardian scenario run <archivo>` → `Traceback ... TypeError: seed debe ser int, no float`, código 1 (el de una excepción no capturada, no un código controlado).
  - Tests: `pytest tests/adv -k adv55`.
- **Impacto:**
  - `validate` y `run` no coinciden.
  - Falla con una excepción que no es de contrato.
  - El código 1 coincide de casualidad con "inválido", sin mensaje de contrato.
- **Corrección propuesta:** normalizar o rechazar los enteros escritos como float en la frontera (lo mismo que en ADV-54) y agregar un test de regresión con `seed: 1.0`.

### ADV-0002-56: claves con forma de PIN, UID o cédula se copian en el mensaje de error
- **Severidad:** Baja. **Enfoque:** E (INV-07, T28). **Veredicto:** CONFIRMADO.
- **Ubicación:** `errors.py::render_path`. `_SAFE_KEY = ^[a-z0-9_]{1,64}$` deja pasar `4821`, `04a2b3c4d5e6f7` y `1023456789`.
- **Contradicción:** MODELO_AMENAZAS T28 dice "las claves desconocidas se muestran como `[?]`".
- **Reproducción:** `pytest tests/adv -k adv56`. Con `{"x": {"4821": inf}}` se obtiene `$.payload.x.4821: número no finito`. Lo mismo pasa con un entero fuera de rango, con anidamiento mayor que 32 y con tipos que no son JSON.
- **Impacto:** un valor sensible usado como clave termina en los logs.
- **Corrección propuesta:** mostrar solo las claves que existen en el schema (lista blanca derivada de `properties`) o exigir que la clave empiece por letra. En cualquier otro caso, `[?]`.

### ADV-0002-57: con `at_seconds` por debajo de 1 µs los eventos salen en orden de archivo, no de tiempo
- **Severidad:** Baja. **Enfoque:** G. **Veredicto:** CONFIRMADO.
- **Ubicación:** `runner.py::_offset` redondea a microsegundos, y el desempate es por orden de agenda.
- **Contradicción:** ESCENARIOS.md (texto nuevo) dice "los eventos se entregan por `at_seconds` y los empates salen en orden de archivo".
- **Reproducción:** con los eventos `[4e-7, 1e-7]`, el reloj entrega primero el índice 0 (`pytest tests/adv -k adv57`).
- **Corrección propuesta:** rechazar en el schema o en `validate_scenario` cualquier `at_seconds` con resolución menor que 1 µs, u ordenar por el valor exacto (`Decimal`).

### ADV-0002-58: la "forma canónica" no coincide con la de JavaScript
- **Severidad:** Baja. **Enfoque:** G. **Veredicto:** PLAUSIBLE (todavía no hay implementación en TS).
- **Ubicación:** `_json.py::canonical_bytes`, que usa `json.dumps`.
- **Reproducción:** `confidence: 1e-7` se serializa como `1e-07`, mientras que `JSON.stringify` da `1e-7`. `speed_kph: 1.0` se serializa como `1.0`, mientras que JS da `1`.
- **Impacto:** el simulador TS (ADR-0002) o la nube recalcularían hashes de secuencia o de auditoría distintos.
- **Corrección propuesta:** documentar que el hash es solo para Python, o adoptar RFC 8785 (JCS) antes del Sprint 4/5.

### ADV-0002-59: falta la estructura `pnpm` que exigen el ROADMAP y el plan
- **Severidad:** Baja. **Enfoque:** documentación. **Veredicto:** CONFIRMADO.
- **Contradicción:**
  - ROADMAP, Sprint 1: "`uv` workspace para Python 3.12, `pnpm` para TS (solo estructura de TS en este sprint)".
  - SPRINT-01-PLAN §1: "estructura `pnpm` vacía para TS".
- **Reproducción:** `git ls-files | grep -iE "pnpm|package.json|tsconfig"` no devuelve nada.
- **Corrección propuesta:** agregar la estructura, o documentar el desvío y pedir la decisión de ian.

### ADV-0002-60: las herramientas del CI no están fijadas por completo
- **Severidad:** Baja. **Enfoque:** E (T26). **Veredicto:** PLAUSIBLE.
- **Ubicación:** `.github/workflows/ci.yml`:
  - `uvx bandit==1.9.4`, `uvx semgrep==1.185.0` y `uvx pip-audit==2.10.1` resuelven sus dependencias transitivas sin lock ni hash;
  - `npm install --global bats@1.13.0` se instala sin integridad.
- **Contradicción:** T26, texto nuevo: "herramientas con versión exacta (`uvx herramienta==x.y.z`)". Fija la versión de primer nivel, no la cadena.
- **Impacto:** un release malicioso de una dependencia transitiva corre en el CI y podría dar verde en falso en G15/G16. El token es de solo lectura y sin credenciales persistidas.
- **Corrección propuesta:** usar `uv tool run --with-requirements` con un requirements que lleve hashes, y `npm ci` con un lockfile.

### ADV-0002-61: el runner ignora `initial` y `context` sin informarlos como pendientes
- **Severidad:** Baja. **Enfoque:** G. **Veredicto:** CONFIRMADO, por lectura del código.
- **Ubicación:** `runner.py::_pending` solo lista `expect` y `fault`. S06 declara `context.driver_authenticated: true` e `initial.*`, y nada los consume ni los informa.
- **Contradicción:** la docstring del runner dice que lo no evaluado "se informa como pendiente y nunca se da por cumplido".
- **Corrección propuesta:** agregar `initial` y `context` a `pending` hasta el Sprint 3.

### ADV-0002-62: `check_traceability.py` acepta como test cualquier texto entre comillas invertidas
- **Severidad:** Baja. **Enfoque:** E/G (gate de METODOLOGIA §2.2). **Veredicto:** CONFIRMADO.
- **Reproducción:** reemplazar en MATRIZ las celdas L1 y L2 de `guardian_edge.cli` por `` `pendiente` `` y `` `ninguno` ``. `check(text)` devuelve `[]`.
- **Ubicación:** la verificación de existencia solo se aplica a los refs con `/`, y la de "tiene L1/L2" acepta cualquier ref.
- **Corrección propuesta:** exigir que cada ref de L1/L2 sea una ruta `tests/...py` existente.

### ADV-0002-63: T27 y T28 quedaron antes que T26 en MODELO_AMENAZAS
- **Severidad:** Info. **Enfoque:** documentación. **Veredicto:** CONFIRMADO.
- **Ubicación:** `docs/seguridad/MODELO_AMENAZAS.md`, tabla §3: las filas T27 y T28 están antes de T26.
- **Corrección propuesta:** reordenar.

---

## Lo que intenté y no encontró problema
- **Diferencias ECMA/Python en los `pattern`:** ningún patrón usa `\d`, `\w` ni `\s`, no hay `$` interno y no hay `patternProperties`. El reemplazo del `$` final respeta los backslashes escapados.
- **Frontera JSON:**
  - se rechazan las claves duplicadas, `NaN`, `Infinity` y `1e999`;
  - los enteros de 5 000 dígitos dan "JSON inválido";
  - el tamaño en bytes se controla antes del parseo y otra vez en forma canónica;
  - `sequence` igual a `9007199254740992.0` choca con `maximum`.
- **Fuente y validación:** los tipos derivados se rechazan en la fuente. Un tipo desconocido da `ContractViolation`. Si `emit` falla, la secuencia no avanza.
- **VirtualClock:** no retrocede. `schedule_at` rechaza el pasado, y `advance`/`advance_to`/`step` mantienen la monotonía. Un overflow de `at_seconds` enorme se captura como `ContractViolation`.
- **INV-06:** el dominio solo importa una lista cerrada, hay import-linter que lo refuerza y no se usa `importlib`.
- **Mensajes de error:** los del schema y los de Pydantic (`include_input=False`) no copian valores.
- **Lectura de archivos en la CLI:** `/dev/zero` y directorios fallan de forma controlada, y la lectura se corta en 4 MiB + 1.
- **CI:** las acciones están fijadas por SHA, `persist-credentials: false`, `contents: read`, `UV_FROZEN`, y el paso G10 falla si no hay escenarios (sin `nullglob`).
- **ADRs aceptadas:** en este diff solo cambia su campo *Estado*.

## Lo que no pude revisar y por qué
- **osv-scanner:** el clasificador del entorno me bloqueó la descarga del binario, así que no verifiqué que `OSV_SHA256` coincida con v2.3.8 ni que `scan source --lockfile uv.lock` sea la sintaxis correcta.
- **semgrep y pip-audit:** no los ejecuté (semgrep.dev y api.osv.dev no son alcanzables), así que no sé si G15/G16 dan verde de verdad.
- **Tests y carga:** no ejecuté los tests `bats` ni la línea base de carga (`tools/perf`). Tampoco revisé a fondo los 1 395 tests de `tests/spec/` ni si alguno no verifica nada.
- **Fuzzing largo:** no corrí el perfil `fuzz` de hypothesis (≥ 10 min).
- **Mutación:** G08 no está vigente hasta el Sprint 2, así que no se midió. CLAUDE.md pide "mutation testing sobre el umbral" desde ya; queda para que ian lo decida.
