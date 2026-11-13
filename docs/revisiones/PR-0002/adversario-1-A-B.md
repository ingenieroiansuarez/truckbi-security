# Revisión adversarial PR #2: enfoques A (corrección) y B (calidad de los tests)

- Rama revisada: `feat/sprint-01-esqueleto-contratos-reloj` @ 950debb (`git diff main...HEAD`)
- Rama del adversario: `adv/2-AB` @ 4eb5c90, worktree `/tmp/claude-0/adv-2-AB`. No se hizo push. No se tocó código de producción.
- Archivo de tests: `/tmp/claude-0/adv-2-AB/tests/adversarial/test_adv_0002_ab.py` (hay copia en `/tmp/claude-0/-home-claude/a215f8fa-5838-508b-8891-c08454b46ac3/scratchpad/test_adv_0002_ab.py`)
- Comando: `cd /tmp/claude-0/adv-2-AB && uv run pytest tests/adversarial -q -rA` → **12 failed, 3 passed** (los 12 rojos reproducen hallazgos; los 3 verdes matan mutantes que la suite deja vivos)
- Línea base: `uv run pytest tests/unit tests/spec --cov --cov-branch` → 1583 passed, cobertura de líneas y ramas al 100,00 %.

## Mutación manual (enfoque B)

Se aplicaron 54 mutantes de a uno, con restauración automática (script `/tmp/claude-0/-home-claude/a215f8fa-5838-508b-8891-c08454b46ac3/scratchpad/mut.py`). Los supervivientes se volvieron a correr contra **toda** la carpeta `tests/` (L1 + L2 + E2E + invariantes + seguridad + carga):

- Muertos: 48 (m46 murió por timeout: la suite se colgó más de 600 s).
- Sobrevivieron 6 contra la suite completa:
  - m24 `validate_scenario` sin la copia `json.loads(json.dumps(obj))`: equivalente, porque `_freeze` ya copia. Es código muerto (Info).
  - **m26** autoprueba de `format` sin la mitad de `date-time`: ver ADV-0002-04.
  - m33 `sequence_hash` sin el separador `\n`: casi equivalente, pero muestra que ningún test fija un hash dorado. Ver ADV-0002-10.
  - **m34** `_offset` con `int(at_seconds * 1_000_000)`: ver ADV-0002-03.
  - m51 `load_scenario` con `handle.read()` sin tope: el rechazo sigue, pero el tope de memoria no se prueba. Ver ADV-0002-10.
  - m54 `delivered=runs[-1]`: equivalente mientras el runner sea determinista.

---

### ADV-0002-01: las rutas de error copian claves con forma de PIN o de UID de NFC (INV-07)

- Severidad: Alta
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `packages/contracts/src/guardian_contracts/errors.py:15` (`_SAFE_KEY = ^[a-z0-9_]{1,64}$`) y `render_path`. Se alcanza desde `_json.py` (`check_json_value`, que recorre las claves antes que el schema), desde `runner.py:77-80` (copia los issues al mensaje) y desde `cli.py:_print_violation`.
- Reproducción:
  - `test_rojo_issue_path_does_not_echo_sensitive_key_from_raw_json[pin|uid]`: `parse_event` con `"payload": {"4815": 2**60, ...}` da `$.payload.4815: entero fuera del rango admitido`. Con la clave `04a1b2c3d4e5f6` da `$.payload.04a1b2c3d4e5f6`.
  - `..._from_object`: `validate_event` con el valor `NaN` bajo la clave `4815`.
  - `test_rojo_cli_validate_does_not_echo_sensitive_key`, y a mano: `guardian scenario validate S01_leak.json` imprime `$.events[0].payload.4815[0][0]…: anidamiento mayor que 32 niveles`.
  - Contradice textualmente a `errors.py`: "Las claves que no parecen nombres de campo del schema se muestran como ``[?]``, porque una clave arbitraria del atacante podría contener un dato sensible". También a PROTOCOLO_EVENTOS §1: "Los mensajes de error indican ruta y regla, nunca el valor rechazado (INV-07)".
- Impacto: un PIN (solo dígitos), una cédula (solo dígitos) o un UID de NFC en hex minúscula usado como clave pasa por "nombre de campo seguro". Termina en `Issue.path`, en `str(ContractViolation)`, en la stdout de la CLI y en cualquier log que registre la excepción. Es justo la vía que el módulo dice cerrar. El test actual (`test_errors_and_json.py:33-35`) solo prueba `pin=1111`, mayúsculas y largo 65.
- Corrección propuesta: no derivar la seguridad de la forma de la clave. Mostrar una clave solo si es un nombre declarado en el schema (lista cerrada sacada de `properties` de los schemas) o, como mínimo, exigir que empiece por una letra: `^[a-z][a-z0-9_]{0,63}$`. Ojo: esto último sigue dejando pasar un UID que empiece por `a`-`f`, así que la lista cerrada es la opción correcta.
- Estado: Abierto

### ADV-0002-02: eventos con `at_seconds` distintos dentro del mismo microsegundo salen en orden de archivo, no de `at_seconds`

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/runner.py:51-54` (`_offset` redondea al microsegundo) y `:60-62` (agenda con ese instante redondeado).
- Reproducción: `test_rojo_sub_microsecond_at_seconds_keeps_at_seconds_order`. Con eventos `[1.0000004 cellular_lost, 1.0000001 gnss_lost]` se entrega `cellular_lost` primero.
  - SPRINT-01-PLAN §4.5: "orden por `at_seconds`, empates por orden en el archivo".
  - ESCENARIOS §1: "los eventos se entregan por `at_seconds` y los empates salen en orden de archivo".
  - Aquí no hay empate en `at_seconds`.
- Impacto: un escenario puede expresar un orden que el runner invierte en silencio. Desde el Sprint 3 el orden alimenta al reducer (INV-04). El schema (`at_seconds: number, minimum 0`) no impide la submicrosegundad.
- Corrección propuesta: rechazar en `validate_scenario` todo `at_seconds` que no sea múltiplo exacto de 1 µs (o agregar `multipleOf` al schema por PR de contrato). Otra opción: ordenar por el `Decimal` exacto y documentar el redondeo.
- Estado: Abierto

### ADV-0002-03: ningún test fija la conversión exacta de `at_seconds` a microsegundos (mutante m34 vivo)

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/runner.py:51-54`, y `tests/unit/edge/test_runner.py` más el resto de la suite.
- Reproducción: el mutante `micros = int(at_seconds * 1_000_000)` pasa los 1659 tests. Con ese cambio, 2.01 s se entrega como `00:00:02.009999Z`. En el rango 0..999,99 con dos decimales hay 1196 valores afectados (2.01, 2.03, 4.35…).
  - `test_mutante_offset_is_exact_for_decimal_seconds[2.01|4.35]` pasa hoy y mata el mutante.
- Impacto: la lógica `Decimal(repr())`, que el autor introdujo precisamente para esto, no tiene ningún test que la defienda. Una regresión cambiaría `occurred_at` y los hashes sin que nada falle, porque todos los escenarios y tests usan segundos enteros.
- Corrección propuesta: incorporar el test (sin modificar su aserción).
- Estado: Abierto

### ADV-0002-04: la autoprueba de `format` no se prueba en el caso real que justifica su existencia (mutante m26 vivo)

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `packages/contracts/src/guardian_contracts/_schemas.py:83-91`, y `tests/unit/contracts/test_events.py:163-168`.
- Reproducción: el mutante que elimina la comprobación de `date-time` en `assert_format_enforced` pasa toda la suite. Los tests solo usan `FormatChecker(formats=())`, al que le faltan ambos formatos, y `FormatChecker(formats=("date-time",))`, al que le falta `uuid`. El caso del riesgo documentado (plan §2: "si falta `rfc3339-validator`, `jsonschema` deja pasar fechas imposibles"), con `uuid` presente (no necesita librería) y `date-time` ausente, no está probado.
  - `test_mutante_self_check_fails_when_only_date_time_is_missing` pasa hoy y lo mata.
- Impacto: si alguien simplifica la autoprueba, una instalación sin `rfc3339-validator` aceptaría el 30 de febrero en producción sin aviso. En CI lo atraparían los tests de especificación, pero no en un edge mal empaquetado.
- Estado: Abierto

### ADV-0002-05: `GuardianEvent` se puede construir o copiar sin pasar por el schema, y `serialize_event` emite sobres inválidos

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `packages/contracts/src/guardian_contracts/events.py:61-79` (modelo sin restricciones) y `:126-128` (`serialize_event` no valida).
- Reproducción:
  - `test_rojo_guardian_event_cannot_be_built_outside_the_schema`: `GuardianEvent(...)` acepta UUID nil, `tenant_id="Nombre Apellido"`, `sequence=-1`, `clock_uncertainty_ms=-5`, el 30 de febrero, `incident.created` con `source=teltonika` y `payload={"pin": ...}`.
  - `test_rojo_serialize_round_trip_holds_for_every_guardian_event`: `valid.model_copy(update={"tenant_id": "OTRO TENANT", "sequence": -1})` se serializa sin error, y `parse_event` de esos bytes lanza `ContractViolation`.
  - SPRINT-01-PLAN §4.3: "`parse_event(serialize_event(e)) == e`".
  - ADR-0013 §4: el modelo "se construye sobre un valor que ya pasó el schema".
- Impacto: el tipo público `GuardianEvent` no garantiza la validez. Desde el Sprint 2/3, el journal o el reducer que construyan derivados con el constructor, o con `model_copy`, pueden persistir o enviar eventos con datos personales, tenant ajeno o secuencia negativa. Nada lo detecta hasta el ingest.
- Corrección propuesta: validar contra el schema en un `model_validator(mode="before")`, o hacer privado el constructor y exponer solo `validate_event`. Además, `serialize_event` debería revalidar, o al menos `_to_json_dict` debería pasar por `validate_event`.
- Estado: Abierto

### ADV-0002-06: `guardian scenario validate` con un archivo que no existe sale con 1, no con 2

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/cli.py:56-66`.
- Reproducción: `test_rojo_validate_reports_missing_file_as_not_found_exit_2` (`assert 1 == 2`). El plan §4.5 dice: "2 si el uso es incorrecto o no se encuentra el escenario". `run` sí devuelve 2 en ese caso, así que los dos subcomandos no son coherentes.
- Impacto: un script de CI no distingue "escenario inválido" de "ruta mal escrita".
- Estado: Abierto

### ADV-0002-07: `validate` da ok a escenarios que `run` rechaza; ESCENARIOS §1 dice lo contrario

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `packages/contracts/src/guardian_contracts/scenarios.py:57` (`check_json_value(obj, MAX_SCENARIO_INT)` aplicado también a los payloads).
- Reproducción: `test_rojo_validate_ok_implies_run_ok`. `config.applied` con `config_version: 2**60` pasa `validate_scenario`, y `run_scenario` lanza `ContractViolation: $.payload.config_version entero fuera del rango admitido`. Choca con ESCENARIOS §1, en este PR: "Los enteros de un escenario (por ejemplo `seed`) admiten hasta 2^1023; los payloads de eventos siguen el tope de ±(2^53 − 1)".
- Corrección propuesta: aplicar `MAX_SAFE_INT` a `events[*].payload` en `validate_scenario`.
- Estado: Abierto

### ADV-0002-08: el test de INV-01 (a) deja pasar código de actuación por tres vías

- Severidad: Alta
- Enfoque: B (también relevante para C)
- Veredicto: CONFIRMADO
- Ubicación: `tests/invariants/test_inv01_no_actuation.py:19-25` (regex), `:59-67` (escaneo y lista permitida) y `pyproject.toml` (el contrato `forbidden` de INV-01 no incluye `socket`).
- Reproducción, sobre el worktree y restaurado después:
  1. Agregar `def immobilize_engine() -> None: ...` a `packages/adapters/src/guardian_adapters/__init__.py`. El archivo entero está en `allowed`, no solo su docstring.
  2. Agregar a `simulated.py` la línea `_TAG = "#"; engine_cut = None`. `line.split("#", 1)[0]` corta dentro de la cadena.
  3. Agregar `socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)` con `s.send(...)`: SocketCAN de la stdlib, sin ninguna librería prohibida.
  - Resultado: `uv run pytest tests/invariants/test_inv01_no_actuation.py` da **6 passed** y `uv run lint-imports` da "4 kept, 0 broken".
  - Tests rojos: `test_rojo_inv01_detector_catches_stdlib_socketcan[AF_CAN|PF_CAN/CAN_J1939]` y `test_rojo_inv01_scan_does_not_stop_at_hash_inside_a_string`.
- Impacto: INV-01 (a) es la única defensa automática de INV-01 hasta el Sprint 4, y no detecta una escritura CAN real hecha con la stdlib ni un símbolo de inmovilización en un archivo con excepción. Según PRUEBAS_ADVERSARIALES §6, un "test que no detecta un bug real en zona crítica" es Alta.
- Corrección propuesta:
  - Escanear con `tokenize` o `ast`, que separa comentarios, cadenas y docstrings, en vez de cortar por `#`.
  - Limitar la excepción al docstring, no al archivo.
  - Agregar `AF_CAN|PF_CAN|CAN_RAW|CAN_BCM|CAN_J1939|CAN_ISOTP` a la regex.
  - Prohibir `socket`, `fcntl` y `ctypes` en todos los paquetes salvo un adaptador de red futuro, que se declararía explícitamente.
- Estado: Abierto

### ADV-0002-09: la carga de humo (G19) no aplica la regla de regresión de QUALITY_GATES §0

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO (contradicción citada)
- Ubicación: `tests/load/test_validation_smoke.py:37-42`.
- Reproducción, cita contra cita:
  - QUALITY_GATES G19: "Umbrales de la §3 ×2 en runner alojado; **regla de regresión de la §0**".
  - QUALITY_GATES §0: "falla si empeora más de 10 % y el intervalo de confianza del 95 % no se superpone con el de la línea base".
  - El test: `floor = baseline / 2`, es decir, solo falla si el throughput cae más del 50 %. El "×2" se aplicó a la línea base en lugar de a los umbrales de la §3.
- Impacto: una regresión de hasta 49 % pasa en verde. Como la regla de la §0 ya es una relajación aprobada por ian, aplicar una regla todavía más laxa equivale a bajar un umbral sin el procedimiento de METODOLOGIA §7.
- Corrección propuesta: implementar la comparación de la §0 (mediana +10 % y CI95 sin superposición, usando el `bootstrap_ci` que ya existe) y dejar el ×2 solo para umbrales absolutos.
- Estado: Abierto

### ADV-0002-10: huecos menores de la suite (supervivientes no equivalentes)

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO (mutantes m33 y m51)
- Ubicación: `apps/edge/src/guardian_edge/runner.py:43-49` y `packages/contracts/src/guardian_contracts/scenarios.py:96`.
- Reproducción:
  - m33 (hash sin `\n`) y m51 (`read()` sin tope) pasan los 1659 tests.
  - Ningún test fija un `sequence_hash` dorado para S06. El formato "uno por línea" y cualquier cambio del algoritmo de hash o de IDs entre versiones pasan sin detectarse, porque los tests de determinismo solo comparan dos corridas del mismo binario.
  - Ningún test verifica que `load_scenario` no lea más de 4 MiB + 1.
- Corrección propuesta: un test con el hash dorado de S06 y un test con un archivo de más de 4 MiB que mida lo leído (por ejemplo, con un objeto de archivo instrumentado).
- Estado: Abierto

---

## Lo que intenté y no encontró problema

- **Reloj:**
  - offsets distintos de 0, `tzinfo` no UTC con offset 0 (se normaliza);
  - `delta` negativo, desbordamiento en `advance`, `advance_to` hacia atrás;
  - `schedule_at` en `now`, empates FIFO, `step` vacío;
  - formato de microsegundos y años con 4 dígitos.
  - Todos los mutantes del reloj (m01–m08, m53) murieron.
- **IDs:** codificación de la semilla, contador, versión y variante, semilla negativa y `bool`. Los mutantes m09–m12 murieron.
- **Frontera JSON:**
  - claves duplicadas, `NaN`/`Infinity`, BOM, sustitutos sueltos, enteros de más de 4300 dígitos, anidamiento profundo (`RecursionError` capturado);
  - tope de bytes en `str` y en `bytes`;
  - tamaño canónico frente al tamaño crudo (el canónico puede crecer, por ejemplo `1e5` → `100000.0`, pero se rechaza de forma coherente).
  - Los mutantes m13–m18, m40, m46, m49 y m50 murieron.
- **Schema:**
  - `$` final con semántica ECMA (m25 murió);
  - los patrones no usan `\d`, `\w` ni `\s`, así que no hay discrepancias Unicode con ECMA;
  - todos los `payload_*` tienen `additionalProperties: false`;
  - toda regla `allOf` define fuentes (m47 y m48 murieron).
- **Fuente simulada:** no consume secuencia si falla, rechaza tipos derivados, elige la fuente por defecto, propaga `correlation_id` y `boot_id`. Los mutantes m27–m30, m39 y m41 murieron.
- **Runner y CLI:**
  - determinismo, `replays` (incluidos `bool` y 0), pendientes de `fault`, `start` respetado;
  - `at_seconds` enormes (el `OverflowError` se convierte en `ContractViolation`).
  - Los mutantes m31, m32, m35–m38, m42–m44 y m52 murieron.
- **CI:**
  - el bucle de G10 falla si no hay escenarios (el glob queda literal);
  - la cobertura se mide solo en L1 y con `fail_under = 100`;
  - las acciones están fijadas por SHA y osv-scanner se verifica por hash.
- **`check_licenses`:** "MIT OR GPL" se rechaza, las expresiones con AND se rechazan (falso rojo, nunca falso verde) y "UNKNOWN" se rechaza.

## Observaciones Info (sin reproducción de daño)

- `check_licenses.verdict` acepta cualquier paquete externo cuyo nombre empiece con `guardian-` y declare `LicenseRef-Proprietary`.
- `check_traceability` da por buena cualquier referencia de test que no contenga `/`, aunque no exista.
- QUALITY_GATES G15 cita `p/python`, `p/typescript` y `p/secrets`, mientras que el CI usa `python/lang` y `generic/secrets` del repo de reglas.
- El JSON Schema acepta `1.0` como entero (`sequence: 1.0`, `attempt_count: 1.0`). Es conforme a 2020-12, pero en el payload el valor queda como `float`.
- `GuardianEvent` no es *hashable*: su payload es un `MappingProxyType`.

## Lo que no pude revisar y por qué

- No ejecuté mutmut completo: la revisión usó mutación manual dirigida (54 mutantes). No es un puntaje G08, que se exige desde el Sprint 2.
- No ejecuté bats, bandit, semgrep, pip-audit ni osv-scanner. No eran del enfoque A/B, y en este entorno los binarios externos (bats por npm, osv por descarga) no se probaron.
- No probé en Windows ni WSL el symlink `packages/contracts/src/guardian_contracts/schemas -> ../../schemas`. En Windows sin modo desarrollador, git lo crea como archivo de texto y `SCHEMA_DIR` fallaría. Queda como PLAUSIBLE, sin número de hallazgo.
- Los enfoques C, D, E, F, G y H quedan para los otros adversarios. ADV-0002-08 toca C y ADV-0002-09 toca H solo porque aparecieron al atacar la calidad de los tests.
