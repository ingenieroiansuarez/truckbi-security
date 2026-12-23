# Especificador del PR #16

Informe literal, sin editar.

# Informe del especificador: PR B del Sprint 4 (SPRINT-04-PLAN §7)

Commit `58120fc` en `spec/sprint-04b` (worktree `/tmp/spec-s4b`), sin push. Son 8 archivos nuevos y ningún archivo existente cambió. No miré `/home/user/truckbi-security`.

De lo ya fusionado usé la documentación, las firmas públicas, los tests y los kits. Hay una excepción: para el fixture del PR A volqué con SQLite la base que crea la nube mock, así que vi su esquema de tablas.

## Archivos y número de tests

Son 328 tests hoy y 330 cuando existan S13 y S18, porque un test se parametriza por archivo de escenario.

| Archivo | Tests | Qué cubre |
|---|---|---|
| `tests/spec/test_cloud_config_spec.py` | 26 | **§7.1.** Respuesta exacta; versión anunciada igual a la que aplica el ingest; 401 idéntico para 15 fallas de credencial e igual al de `events:batch`; 403 idéntico exista o no el dispositivo; nonce y cupo compartidos entre rutas; `fault_hook` solo del lote; solo lectura; la nube expone exactamente tres rutas `/v1` (INV-01). |
| `tests/spec/test_cloud_status_spec.py` | 29 | **§7.2.** Ejemplo del plan con un `occurred_at` viejo; bordes de `ONLINE`, `OFFLINE` y `UNKNOWN`; reloj de la nube hacia atrás; latidos duplicados, rechazados o de otro dispositivo; `reported` por mayor `sequence`; incidentes en orden de llegada; 401 y 403; aislamiento; reinicio; bases del PR A. **Propiedad de INV-02** con modelo: latidos, consultas y tiempo sin latidos no crean eventos, incidentes ni anomalías, ni cambian `reported` o `incidents`. |
| `tests/spec/test_config_client_spec.py` | 109 | **§7.3.** Puerto de salida: solo GET, sin query, lista negativa primero (INV-01 b y c). `fetch_config`: firma del cuerpo vacío, 28 respuestas 200 ilegibles, redirecciones. `ConfigClient`: intervalo de 900 s, liberación por versión, backoff exacto, 401, 403, ruta denegada, error del store. T23 e INV-06: solo llama a `release_version`. Negociación completa contra la nube mock real. |
| `tests/spec/test_scenario_cloud_schema_spec.py` | 53 | **§7.4 y archivos de §7.6.** Casos válidos; 27 rechazos comprobados también con `jsonschema` sobre el archivo del schema; reglas de `validate_scenario` (orden, solape, 1 µs); S13 y S18 existen, validan y cumplen §7.6. |
| `tests/spec/test_runner_cloud_spec.py` | 82 (84) | **§7.5 y §7.6.** Todos los escenarios con nube sana; conteo exacto de intentos por tipo de falla; ventanas semiabiertas; `Retry-After`; fallas reales; tope de 24 h; filas retenidas como `lost`; nube no idempotente como `duplicated`; fallas de journal y de nube juntas. **Propiedad de INV-05 e INV-06** con recorridos y fallas de nube aleatorios contra la nube mock. S13 y S18 en proceso. CLI: nube real en 127.0.0.1, nube caída, opciones sueltas y llaves malas sin mostrar su contenido. |
| `tests/spec/test_cloud_server_spec.py` | 29 | **§7.7, solo `app_from_env`.** Arranca y atiende a los dispositivos registrados; conserva datos entre arranques; rechaza `simulation` por defecto; no arranca si falta una variable o el registro es inválido. |
| `tests/_support/cloud_spec_kit_b.py` | – | Kit nuevo: peticiones firmadas a cualquier ruta, reloj movible, transportes que anotan, escenarios con fallas de nube, oráculo del backoff. |
| `tests/spec/fixtures/cloud_pr_a/cloud.sql` | – | Volcado de una base creada con el código del PR A ya fusionado. Es sintético y no tiene llaves. |

## Verificación real

- `ruff check` y `ruff format --check` pasan sobre los archivos Python.
- **Contra el código actual:** 247 fallan, 52 pasan y 29 dan error de fixture (falta `server`), en 11 s. Los 52 que pasan son sobre todo rechazos que ya ocurren hoy por otra razón: no prueban nada nuevo hasta que exista la implementación.
- La recolección de `tests/spec` completa funciona (3734 tests). No corrí el resto de la suite.
- **Contra una implementación de referencia desechable**, escrita por mí fuera del repo sobre la API pública y ya borrada:
  - En la última corrida completa pasaron 328 y fallaron 2, los dos de CLI: `test_cli_runs_s13_and_s18[S18]` y `test_cli_with_a_dead_cloud_exits_1`. Tardó 36 s.
  - Rehíce una versión parcial (schema, runner y CLI) para diagnosticarlos. Mi CLI no cerraba el `httpx.Client`, y pytest convierte ese `ResourceWarning` en falla. Al cerrarlo, los dos pasaron en tres corridas seguidas.
  - En esa versión parcial solo fallaron los 2 tests de S13 y S18 que consultan `/guardian/status`, ruta que no volví a escribir. Con la referencia completa habían pasado.
  - No hay, por tanto, una única corrida completa con los 330 en verde.
- **Aviso al autor:** la CLI tiene que cerrar su cliente HTTP; si no, fallan tests al azar.
- No corrí mutación ni gitleaks.

## Ambigüedades y lo que asumí

- **S4B-01:** el estado usa la edad real y `heartbeat_age_s` la redondeada: a 90,5 s es `OFFLINE` y muestra 90.
- **S4B-02:** "aceptó" es el ACK `accepted`: un latido `duplicate` no renueva la conectividad.
- **S4B-03:** el último latido se guarda en la base y sobrevive a un reinicio de la nube.
- **S4B-04:** el PR A no guardó cuándo aceptó sus latidos. No fijo qué muestra `connectivity` por ellos; un latido nuevo la pone `ONLINE`.
- **S4B-05:** fuera de un 200, `max_schema_version` y `config_version` son `None` aunque el cuerpo los traiga.
- **S4B-06:** una llamada antes de `next_attempt_at` no consulta, da `fetched=False` y conserva la última versión. Antes del primer 200 la versión es `None`.
- **S4B-07:** tras un error del store, `ConfigClient` vuelve por backoff y no en 900 s, y el intento siguiente suelta los eventos.
- **S4B-08:** ADV-0013-05 vale también para `ConfigClient`: con el reloj corregido hacia atrás nunca espera más de 900 s.
- **S4B-09:** las ventanas pueden venir desordenadas si no se solapan.
- **S4B-10:** los errores de ventanas se reportan en una ruta bajo `$.cloud`.
- **S4B-11:** con `replays=3` y una misma nube, `CloudReport` describe un recorrido, no la suma de los tres.
- **S4B-12:**
  - el primer intento es a la hora del evento;
  - cada reintento corre justo en su `next_attempt_at`;
  - el `rng` es solo del cliente;
  - un outbox vacío no cuenta como intento;
  - `offline`, `http_429` y `http_500` no llegan a la nube; `ack_lost` sí.
- **S4B-13:** no se sabe si `cloud` exige una versión de escenario mayor que 1.0. Los tests usan `1.1` y no fijan qué pasa con `1.0`.
- **S4B-14:** sin nube, el pendiente contiene el texto `expect.cloud`, `passed` sigue `True`, y en el JSON `cloud` es `null` o no está.
- **S4B-15 (conviene decidirla):** el schema admite `retry_after_s: 0` y el cliente vuelve "enseguida". En reloj virtual, la hora no avanza y la ventana no termina nunca. El test solo exige que el recorrido termine y que cada fila quede contada como `synced` o `lost`. Falta decidir entre un avance mínimo en el runner o un mínimo de 1 en el schema.
- **S4B-16:** las fallas de S18 tienen que ejercerse de verdad: al menos 3 intentos fallidos y al menos un `duplicate` de la nube. Puede obligar a ajustar la semilla o las ventanas. Además, S13 y S18 deben declarar `min_failed_attempts` ≥ 1.
- **S4B-17:** una nube que no contesta no es un error de uso: da filas `lost`, expectativa fallida y código 1.
- **S4B-18 (conviene documentarla):** el plan no dice si `GUARDIAN_REGISTRY` es el JSON o la ruta de un archivo, ni su forma. El test acepta:
  - ruta o texto en línea;
  - lista, `{"devices": [...]}` o mapa por `device_id`;
  - llave en base64url o hex, con los nombres de campo de `DeviceRecord`.

**Sin test, para el adversario o para ian:** dos latidos con la misma `sequence`, `faults` vacío, `config_version` negativo en `create_app`, ventanas con valores enormes y un `--cloud-url` mal formado.
