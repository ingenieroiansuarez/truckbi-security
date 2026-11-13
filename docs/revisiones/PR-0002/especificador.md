# Entrega del especificador: tests de especificación del Sprint 1 (reloj, IDs, contratos)

Escribí 1395 tests de especificación (contando la parametrización). Contra el estado actual de la rama, 1380 pasan y 15 fallan. No toqué la implementación: los 15 fallos son del código (comportamiento observado por fuera, ver §3), no de los tests.

Solo escribí dentro de `tests/spec/`. No hice commits ni push. Todos los tests llevan `pytestmark = pytest.mark.spec`. Los datos son sintéticos. Los PIN y UID que se usan para probar el rechazo son ceros y se arman al ejecutar el test, para no disparar las reglas propias de gitleaks; con una emulación de esas reglas hay 0 coincidencias.

## 1. Archivos creados

- **`/home/claude/truckbi-security/tests/spec/conftest.py`**: soporte compartido.
  - Carga los schemas y ejemplos desde `Path(__file__).resolve().parents[2]`.
  - Tiene un payload válido por cada uno de los 25 tipos de evento y un constructor de eventos (`make_event`).
  - Calcula desde el schema las fuentes permitidas por tipo.
  - Tiene un oráculo independiente: jsonschema 2020-12 con aserción de `format`, más un `registry` para el `$ref` del schema de escenarios.
  - Parametriza por ejemplo, escenario, tipo y fuente con `pytest_generate_tests`. Si un directorio está vacío, falla en lugar de dar verde en falso.
  - Los helpers se entregan con el fixture de sesión `spec`, porque con `--import-mode=importlib` los tests no pueden importar el conftest.
- **`test_clock_spec.py`** (§4.1):
  - Construcción: zona UTC obligatoria; sin zona o con offset distinto de 0 es `ValueError`, incluido ±1 µs; se aceptan `timezone(0)`, `ZoneInfo("UTC")` y `ZoneInfo("Etc/UTC")`.
  - `advance`: avance exacto, `delta` negativo es `ValueError` sin cambiar el estado, límite inclusivo, nada se entrega dos veces.
  - `advance_to`: destino igual a `now` permitido; pasado o sin zona es `ValueError`.
  - `schedule_at`: devuelve números de orden estrictamente crecientes que coinciden con `Scheduled.order`; pasado o sin zona se rechaza sin quedar agendado; `at == now` sale con `advance(0)`, con `advance_to(now)` y con `step`.
  - Orden de entrega por `at` y empates FIFO, también intercalados.
  - `step` y `pending`; `Scheduled` inmutable; el ítem `None` se entrega.
  - Propiedades: modelo de referencia con operaciones aleatorias (nunca retrocede, entrega completa en orden (at, order), cada ítem una sola vez) y replays idénticos (INV-04).
  - `format_utc`: salidas exactas, años 1, 999 y 9999 con cuatro dígitos, rechazo sin zona y con offsets, y propiedad: coincidencia completa con el patrón `utc` del schema e ida y vuelta.
- **`test_ids_spec.py`** (§4.2):
  - Cada UUID es v4, variante RFC, no nil y cumple el patrón del schema.
  - Determinismo en el proceso. Determinismo entre procesos: los esperados se calculan en subprocesos nuevos con PYTHONHASHSEED 0, 1 y 4242, sin valores escritos a mano.
  - Las instancias no comparten estado. El generador no toca ni depende del `random` global.
  - Sin repeticiones en 20 000. 500 semillas pequeñas distintas dan secuencias distintas. Semillas que solo difieren por encima de 2^32, 2^64 o 2^128 también.
  - Sin solapamiento entre semillas adyacentes. Propiedades con hypothesis.
  - Semillas inválidas: `True`, `False`, negativas, `float`, `str`, `bytes`, `None`, `Decimal`, `list`, `nan`.
- **`test_contracts_event_spec.py`** (`validate_event` y el modelo):
  - Cada ejemplo válido pasa y conserva sus valores (`occurred_at` sin reescribir; UUID como `uuid.UUID`).
  - Cada ejemplo inválido falla con `ContractViolation` y la ruta de su `.expect` está entre los `issues`.
  - 30 de febrero, 29 de febrero de 2026 y 2100, y 31 de abril, junio, septiembre y noviembre: pasan el patrón y se rechazan por `format`, también dentro del payload (`expires_at`).
  - Cadenas UTC no canónicas.
  - Unos 80 casos de límites del sobre: `schema_version`, versiones de UUID y variantes, mayúsculas, `id` de 63 y 64 caracteres, `sequence` hasta 2^53−1, valores `bool`, etc.
  - `\n` final.
  - Matriz tipo x fuente contra el schema. `INPUT_EVENT_TYPES` y `DERIVED_EVENT_TYPES` contra el schema y contra la tabla de PROTOCOLO §2. `allowed_sources`, y `KeyError` para tipos desconocidos.
  - INV-01: ningún tipo nombra una actuación.
  - Unos 70 casos de reglas del contrato:
    - INV-03: fuentes obligatorias; cierre solo con `action_event_id`.
    - INV-06: incidentes y cambios de estado solo desde `edge`.
    - ADR-0010: el conductor nunca cierra un incidente; el cierre solo es de operador por `remote_signed`.
    - `INCIDENT` solo pasa a `RECOVERY`; tope de 2 GiB en evidencia; etc.
  - Campos y requeridos del modelo contra el schema. Inmutabilidad, copia defensiva e `Issue` inmutable.
- **`test_contracts_parse_spec.py`** (`parse_event` y `serialize_event`):
  - Desde `bytes` y desde `str`.
  - Exactamente 16384 bytes se acepta; 16385 se rechaza; el tamaño se cuenta en bytes UTF-8, no en caracteres; entrada de 10 MiB.
  - Claves duplicadas: en la raíz, en el payload, con el mismo valor, y un `actor_kind` duplicado que ocultaría un cierre del conductor.
  - `NaN`, `Infinity`, `-Infinity` y `1e400`.
  - Entero de 5000 dígitos (Python lanza ValueError).
  - Anidamiento profundo dentro del límite de tamaño y en la raíz.
  - UTF-8 inválido: 8 variantes, entre ellas una codificación demasiado larga, CESU-8 y valores sobre U+10FFFF. Sustitutos sueltos.
  - 25 JSON mal formados y basura al final.
  - Fuzzing de bytes y texto arbitrarios, y de mutaciones de bytes de eventos válidos con el oráculo.
  - JSON canónico; independencia del orden de las claves; ida y vuelta para los 25 tipos, para los ejemplos y para eventos válidos generados con hypothesis.
- **`test_contracts_fuzz_spec.py`**:
  - Fuzzing de `validate_event` y `validate_scenario` con valores JSON arbitrarios, con objetos de Python arbitrarios (`nan`, `Decimal`, `complex`, `bytes`, `object`, `frozenset`, `tuple`) y con mutaciones de eventos y escenarios válidos. Siempre debe salir `ContractViolation` o un modelo.
  - Prueba diferencial en una sola dirección: si la implementación acepta, el oráculo también. Además, validar no modifica la entrada.
  - Estructuras cíclicas, anidamiento de Python de 100 000 niveles, claves que no son `str`, objetos enormes.
  - Autoprueba del oráculo: confirma que aplica `format`.
- **`test_contracts_inv07_spec.py`**:
  - Claves sensibles (`pin`, `nfc_uid`, `card_uid`, `uid`, `driver_name`, `document`, etc.) en el payload de los 25 tipos y en el sobre.
  - `driver_ref`, `actor_ref` del conductor y referencias de operador que no son seudónimo: UID de 4, 7 y 10 bytes, mayúsculas, con dos puntos, PIN, 31 o 33 hex, `\n` final, etc.
  - El texto de la violación no repite el valor sensible.
  - Propiedades: cualquier clave no declarada se rechaza; `driver_ref` solo acepta `drv-` + 32 hex.
  - PIN y UID dentro del payload de un escenario.
  - Guardia de que todos los payloads del schema están cerrados.
- **`test_contracts_scenario_spec.py`**:
  - `scenarios/*.json` es válido con `load_scenario` y con `validate_scenario`; campos del modelo; el nombre de archivo coincide con `id` y `name`.
  - Cada escenario inválido de ejemplo falla con la ruta de su `.expect`.
  - `count < len(kinds)`: 10 casos, también por `load_scenario`.
  - Ningún evento derivado se puede inyectar (6 tipos). Matriz tipo de entrada x fuente. `format` en el payload. Reglas del evento dentro del escenario.
  - Límites de campos y de eventos; `initial` y `context` completos.
  - INV-01: `vehicle_actuator_commands` es obligatorio y vale 0.
  - INV-02: S04, S05, S06, S15 y S20 declaran INV-02 y terminan en NORMAL; todo escenario con INV-02 prohíbe ALERT e INCIDENT.
  - Entradas hostiles; archivos con JSON inválido, con claves duplicadas o inexistentes.
  - Inmutabilidad y sin alias con la entrada.

## 2. Comandos y resultados reales

- **Entorno:** un venv aislado en el scratchpad (Python 3.12.3, pytest 9.2.0, hypothesis 6.170.15, jsonschema y pydantic según los pyproject), con `uv pip install -e packages/domain -e packages/contracts`. No usé `uv sync` en el repo porque crearía `.venv` y `uv.lock`: un primer intento creó `.venv` y lo borré.
- **`ruff check tests/spec` y `ruff format --check tests/spec`** (ruff 0.17.5): sin hallazgos.
- **`pytest tests/spec -p no:cacheprovider --tb=no -rf`**: 1395 recolectados, 1380 pasan y 15 fallan, en 20 s. Los que fallan:
  - **`\n` final aceptado (12 fallos):**
    - `test_non_canonical_utc_strings_are_rejected[...Z\n]`
    - `test_envelope_field_limits` para `schema_version`, `tenant_id`, `device_id` y `vehicle_id` con `\n`
    - `test_trailing_newline_is_never_accepted`, 4 casos
    - `test_driver_ref_must_be_a_pseudonym` y `test_driver_actor_ref_must_be_a_pseudonym`: se acepta `drv-…1\n`
    - `test_top_level_field_limits` del escenario para `scenario_version` e `id` con `\n`
  - **`test_payload_cannot_be_mutated_through_the_event`**: el `payload` es un `dict`/`list` mutable y la mutación cambia lo que serializa `serialize_event`.
  - **`test_large_seed_is_accepted`**: rechaza `seed = 2**64+1`.

Para el `\n` final, el oráculo jsonschema también acepta `"sim-tenant\n"`: es el `$` del `re` de Python. `event_id` y `boot_id` con `\n` sí se rechazan, por `format: uuid`.

## 3. Declaración de contaminación

En la primera ejecución, el traceback de pytest me mostró unas líneas de la implementación: `guardian_contracts/scenarios.py:58` y `_json.py:52` con el mensaje "entero fuera de ±(2^53 - 1)". Desde ahí ejecuté con `--tb=no`. Para separar mis errores de los del código, probé la API desde fuera, imprimiendo solo `issues` y resultados.

Por esas pruebas corregí un solo bug mío: `make_event(event_type=...)` chocaba con un parámetro propio. No cambié ninguna aserción para ajustarla al código.

También vi aparecer un `tests/conftest.py` raíz, `uv.lock`, `perf/` y `tools/perf/` creados por otro actor mientras yo trabajaba. Por las horas y por el `git status` intermedio, no son míos. Pytest carga ese conftest, que no leí.

## 4. Ambigüedades de la documentación y la interpretación que asumí (preguntas para ian)

1. **A-01:** "start debe tener zona y ser UTC (offset 0)". Una zona con offset 0 solo en invierno (Europe/London en enero) no queda clara. Asumí que se acepta `ValueError` o una normalización a UTC, pero `now()` nunca puede pasar a +01:00 en verano. `format_utc` con esa zona no se prueba.
2. **A-02:** avanzar más allá de `datetime.max` no está definido. Exijo `ValueError` u `OverflowError` y el estado sin cambios.
3. **A-03:** `advance_to` con zona distinta de UTC no está definido. Acepto `ValueError` o que se trate como el mismo instante, con `now()` en UTC.
4. **A-04:** "semillas distintas producen secuencias distintas". Asumí que además no se solapan (por ejemplo, semilla+1 igual a la misma secuencia corrida un lugar), porque `event_id` es clave de deduplicación global.
5. **A-05:** la segunda línea de cada `.expect` es un mensaje en el estilo de jsonschema; la API solo dice `message: str`. Solo comparo la ruta y no el texto. Para el texto basta G18.
6. **A-06:** `42.0` es `integer` en 2020-12. Acepto rechazarlo o aceptarlo, pero si se acepta, el modelo guarda `int` y el JSON escribe `42`.
7. **A-07:** "modelo inmutable" no dice si lo anidado lo es. Asumí que un evento o escenario validado no se puede alterar por ninguna vía: la entrada se copia y el payload no se puede mutar, o mutarlo no tiene efecto. Hoy falla en eventos.
8. **A-08:** un opcional en `None` puede serializarse como `null` u omitirse. Acepto ambos.
9. **A-09:** el BOM UTF-8 al inicio de `parse_event` no está definido. Acepto éxito o `ContractViolation`.
10. **A-10:** `parse_event` con un tipo que no es `bytes | str`. Acepto `ContractViolation` o `TypeError`.
11. **A-11:** `NaN` o `Infinity` como `float` de Python en `validate_event` y `validate_scenario`. Exijo rechazo; si no, la ida y vuelta se rompe.
12. **A-12:** el límite de 16 KiB solo se documenta para `parse_event`. En `validate_event` solo exijo que un objeto enorme sea `ContractViolation`.
13. **A-13:** la API no dice si `Issue.message` o `str(exc)` pueden citar el valor rechazado. Asumí que no deben repetir el PIN ni el UID (INV-07, logs). Hoy pasa.
14. **A-14:** `ScenarioEvent.index` lo tomé en base 0 y en orden de archivo. El modelo no reordena por `at_seconds`; eso lo hace el runner.
15. **A-15:** las claves duplicadas solo se documentan para `parse_event`. Asumí que `load_scenario` también las rechaza.
16. **A-16:** "errores como ContractViolation" en `load_scenario` no dice si incluye E/S. Para un archivo inexistente o un directorio acepto `ContractViolation` u `OSError`.
17. **`\n` final:** los patrones del schema son ECMA-262 y su `$` no coincide antes de un `\n` final; el `re` de Python sí. Exijo rechazo en `id`, `schema_version`, `occurred_at`, `driver_ref`, `id` y `scenario_version` del escenario. Hoy falla. Sugiero confirmar y documentar en PROTOCOLO §1.
18. **Tope de la semilla:** `scenario.v1` pone `seed` con `minimum: 0` y sin máximo, y §4.2 tampoco fija tope. Exijo que `2**64+1` se acepte y que las semillas sobre 2^64 se distingan. La implementación limita los enteros a ±(2^53−1), al estilo I-JSON. Si ian prefiere ese tope, hay que escribirlo en el schema y en ESCENARIOS.
19. **Rutas de los `issues`:** asumí que se reportan todos los errores, o al menos el del `.expect`. Un requerido que falta o una clave extra se reporta en la ruta del objeto padre (`$`, `$.payload`), como jsonschema. La regla `count >= len(kinds)` se reporta bajo `$.expect.incidents`.
20. **"tzinfo UTC":** solo exijo `utcoffset() == 0`, no `tzinfo is timezone.utc`.
21. **Número de orden de `schedule_at`:** solo exijo enteros estrictamente crecientes. No exijo valor inicial ni que una agenda rechazada no consuma número; queda sin probar.
22. **Tipos de Python que no son JSON dentro de un evento** (`tuple`, `Decimal`, etc.): acepto rechazo o éxito, siempre que la ida y vuelta se mantenga.
23. **Excepción al mutar un modelo inmutable:** acepto `AttributeError`, `TypeError` o `ValueError` (el `ValidationError` de Pydantic es `ValueError`).
24. **PIN o UID dentro de un `id` libre** (por ejemplo `sensor_id`): es una limitación documentada en PROTOCOLO §1 y no se prueba aquí. Queda para las propiedades de INV-07 del Sprint 6 y para gitleaks.

## 5. Lo que no queda cubierto

No se puede probar "en cualquier plataforma" (solo cambio de proceso y de PYTHONHASHSEED). Tampoco la autoprueba interna de `format` del validador, que es interna, ni §4.4 y §4.5, que no estaban en el encargo. El binario de gitleaks no está instalado: usé una emulación de sus tres reglas propias.
