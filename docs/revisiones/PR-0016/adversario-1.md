# Adversario 1 del PR #16 (enfoques A, B, D y F)

Informe literal, sin editar.

# Revisión adversarial del PR #16, enfoques A, B, D y F

- Cambio: `git diff 183389f...HEAD` (Sprint 4, PR B), revisado en `beaf7ae`.
- Tests: `tests/adversarial/test_adv_0016_abdf.py`, commit local en `adv/0016-abdf` (sin push). Resultado: 1 pasa y 14 casos `xfail(strict=True)`. Con `--runxfail` los 14 fallan por la causa descrita.
- Código de producción: sin cambios. Las mutaciones manuales se revirtieron.

**Resumen:** 0 Críticas, 1 Alta, 3 Medias, 7 Bajas. No encontré pérdidas, duplicados ni violaciones de INV-01, INV-02, INV-05 o INV-06 en el código. Lo más serio está en los tests: varios seguirían en verde con justo la falla que dicen vigilar.

| Id | Severidad | Enfoque | Veredicto | Título |
|---|---|---|---|---|
| ADV-0016-01 | Alta | B | CONFIRMADO | Quitar el filtro de tenant de `/status` no rompe ningún test |
| ADV-0016-02 | Media | B, D | CONFIRMADO | El E2E de persistencia pasa aunque la nube pierda su base |
| ADV-0016-03 | Media | A, B | CONFIRMADO | S13 da `duplicated: 0` contra una nube sin idempotencia |
| ADV-0016-04 | Media | B, F | CONFIRMADO | El DAST no ve caídas ni cuelgues de la nube |
| ADV-0016-05 | Baja | F | CONFIRMADO | P4 no aplica la regla de regresión |
| ADV-0016-06 | Baja | D | CONFIRMADO | `provision.py` puede dejar llave y registro que no coinciden |
| ADV-0016-07 | Baja | A | CONFIRMADO | Tras actualizar una base del PR A, `reported` ignora el latido guardado |
| ADV-0016-08 | Baja | A | CONFIRMADO | `--cloud-url` acepta direcciones inválidas; una termina en traceback |
| ADV-0016-09 | Baja | A | CONFIRMADO | La nube arranca con un registro inservible |
| ADV-0016-10 | Baja | F | PLAUSIBLE | `retry_after_s: 0` en una ventana larga cuesta horas |
| ADV-0016-11 | Baja | B, D | CONFIRMADO | Mutantes vivos en runner y latidos; sin L4 nuevo |

## Hallazgos

### ADV-0016-01: Quitar el filtro de tenant de `/status` no rompe ningún test

- Severidad: Alta (PRUEBAS_ADVERSARIALES §6: "test que no detecta un bug real en zona crítica")
- Enfoque: B
- Veredicto: CONFIRMADO. El código actual es correcto; falta el test.
- Ubicación: `apps/mock-cloud/src/guardian_mock_cloud/_store.py`, `CloudStore.vehicle_view`; `tests/security/test_cloud_status_abuse.py`; `tests/_support/cloud_spec_kit.py`, `default_creds`
- Reproducción: en la consulta de incidentes de `vehicle_view`, cambiar `WHERE tenant_id = ? AND vehicle_id = ?` por `WHERE vehicle_id = ?`, con su parámetro. Con ese mutante pasan:
  - `tests/unit/mock_cloud`, los specs de la nube y `tests/security`: 356 pasan;
  - los tests de integración y E2E de nube y los adversariales que usan la nube mock: 82 pasan y 3 xfail previos.

  La causa es que las credenciales de prueba usan un `vehicle_id` distinto en cada tenant, así que nunca hay colisión. `test_adv_0016_01_same_vehicle_id_in_two_tenants_does_not_leak_incidents` pasa hoy y falla con el mutante.
- Impacto: `vehicle_id` no es único entre tenants (la clave de `incidents` incluye el tenant). Una regresión ahí mostraría a un cliente los incidentes de otro con el CI en verde. Como el filtro está dentro de una cadena SQL, tampoco es seguro que la mutación automática lo señale (no la corrí).
- Corrección propuesta: conservar el test y añadir a la suite de cruce de tenants dos credenciales con el mismo `vehicle_id`.
- Estado: Abierto

### ADV-0016-02: El E2E de persistencia pasa aunque la nube pierda su base

- Severidad: Media (la persistencia sí tiene un test L2 que funciona, `test_the_server_from_the_environment_keeps_its_data_across_restarts`)
- Enfoque: B, D
- Veredicto: CONFIRMADO, también con Docker real
- Ubicación: `tests/system/test_compose.py`, `test_the_scenario_reaches_the_cloud_once`
- Reproducción: el test dice "La nube se reinicia y conserva todo: otra corrida del mismo recorrido solo repite", pero solo comprueba `(lost, duplicated) == (0, 0)`. Una nube vacía da lo mismo: acepta todo una vez.
  - Con Docker: en `deploy/compose.yaml` cambié el volumen `cloud-data` por un `tmpfs` en `/var/lib/guardian`, que se vacía al reiniciar. `uv run pytest tests/system -k scenario_reaches` dio **2 passed**, y `tests/invariants/test_compose_isolation.py`, 11 passed.
  - Sin Docker: `test_adv_0016_02_the_restart_e2e_notices_a_cloud_that_forgets`.
- Impacto: el despliegue puede perder el volumen de la nube sin que G12 lo note.
- Corrección propuesta: comprobar tras el reinicio algo que solo dé una base conservada, por ejemplo que `/status` siga mostrando el incidente antes de la segunda corrida.
- Estado: Abierto

### ADV-0016-03: S13 da `duplicated: 0` contra una nube sin idempotencia

- Severidad: Media
- Enfoque: A, B
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/cloud_link.py` (`_FaultyTransport.accepted`, un contador por recorrido); `runner.py`, `run_scenario`; `scenarios/S13_offline_72h_then_sync.json`
- Reproducción: `test_adv_0016_03_s13_fails_against_a_cloud_without_idempotency`. Con los 3 replays por defecto y una nube que siempre responde `accepted`, los 6 eventos se aceptan 3 veces cada uno, y el reporte dice `duplicated=0` y `passed=True`.
- Impacto: §7.5 define `duplicated` como "eventos que la nube respondió `accepted` más de una vez". Los tres replays usan la misma nube y los mismos `event_id`, pero cada uno cuenta aparte. Además, `offline` corta antes de enviar, así que dentro de un recorrido S13 nunca reenvía algo ya recibido. Declara INV-05 sin poder detectar su violación. S18 sí la detecta, gracias a `ack_lost`.
- Corrección propuesta: contar los `accepted` de todos los replays que comparten nube, o añadir a S13 una ventana `ack_lost` al volver la red.
- Estado: Abierto

### ADV-0016-04: El DAST no ve caídas ni cuelgues de la nube

- Severidad: Media
- Enfoque: B, F
- Veredicto: CONFIRMADO para la conexión cortada y la rechazada. El cuelgue y el 5xx del baseline salen de leer el código.
- Ubicación: `tools/ci/dast.py`, `_Forward._forward` y `problems`
- Reproducción: `test_adv_0016_04_dast_fails_when_the_cloud_drops_a_request`. Una nube que lee la petición y cierra sin responder da `seen == {}` y `problems(...) == []`.
  - `RemoteDisconnected` es una `HTTPException`. El proxy la trata como "una petición que http.client se niega a armar", responde 400 y no la cuenta.
  - Con la conexión rechazada, `ConnectionRefusedError` no se captura: sale un traceback en el hilo y tampoco se cuenta.
  - Un cuelgue de 30 s lanza `TimeoutError`, que tampoco se captura.
  - `zap-baseline` va directo a la nube, sin pasar por el proxy que cuenta. La cabecera promete fallar "si la nube respondió algún 5xx", pero los de esa fase no se cuentan.
- Impacto: si el escaneo activo tumba o cuelga la nube después de un 200 en cada ruta, el gate queda en verde. Es el tipo de falla que un DAST debe encontrar.
- Corrección propuesta: separar el error al armar la petición del error de respuesta, contar este último y `OSError` como problema, comprobar al final que la nube sigue viva y pasar el baseline por un proxy que cuente.
- Estado: Abierto

### ADV-0016-05: P4 no aplica la regla de regresión

- Severidad: Baja (la línea base de P1 tampoco guarda repeticiones)
- Enfoque: F
- Veredicto: CONFIRMADO
- Ubicación: `perf/baselines/cloud-ingest-p4.json`, `tools/perf/cloud_load.py`, `tests/load/test_cloud_ingest_load.py`
- Reproducción: QUALITY_GATES G19 pide "Umbrales de la §3 ×2 en runner alojado; regla de regresión de la §0", y la §0 dice "se compara la mediana de 5 repeticiones contra la línea base". La línea base de P4 es una sola corrida, sin `reps` ni `ci95`, y ningún código la lee. Test: `test_adv_0016_05_the_p4_baseline_supports_the_regression_rule`.
- Impacto: el p95 medido es 28 ms y el umbral del CI, 600 ms. Una regresión de 20 veces pasaría sin aviso.
- Corrección propuesta: medir 5 repeticiones y comparar como en `tools/perf/reducer_load.py`, o que ian acepte por escrito la excepción.
- Estado: Abierto

### ADV-0016-06: `provision.py` puede dejar llave y registro que no coinciden

- Severidad: Baja (solo llaves sintéticas del Compose)
- Enfoque: D
- Veredicto: CONFIRMADO
- Ubicación: `deploy/provision.py`, `main`
- Reproducción: `test_adv_0016_06_provision_recovers_from_a_crash_between_writes`. Existe `device.key` pero falta `registry.json` (volumen recreado). `main` escribe el registro nuevo y el proceso muere antes de reemplazar la llave. La corrida siguiente ve los dos archivos y responde "las llaves ya existen", aunque la pública del registro no es la de la llave.
- Impacto: todo queda en 401 hasta borrar los volúmenes. Contradice el comentario "si algo falla antes, la próxima corrida empieza de nuevo".
- Corrección propuesta: borrar la llave vieja antes de escribir el registro, o comprobar que ambos coinciden en vez de solo que existen.
- Estado: Abierto

### ADV-0016-07: Tras actualizar una base del PR A, `reported` ignora el latido guardado

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `apps/mock-cloud/src/guardian_mock_cloud/_store.py`, tabla `heartbeats` ("Una base del PR A la crea vacía")
- Reproducción: `test_adv_0016_07_reported_includes_the_heartbeats_already_stored`. La base `tests/spec/fixtures/cloud_pr_a/cloud.sql` tiene un `device.heartbeat` de `sim-edge-01`, y `/status` responde `reported: null`.
- Impacto: §7.2 dice que `reported` es el "latido de mayor `sequence` del dispositivo, o `null` si no hay", y que `UNKNOWN` es "si nunca llegó un latido". Aquí llegó uno. Dura hasta el siguiente latido. El especificador ya marcó como ambigua la hora de aceptación (S4B-04), pero `reported` no depende de esa hora.
- Corrección propuesta: rellenar `reported` desde `events` al crear la tabla, o escribir la excepción en §7.2.
- Estado: Abierto

### ADV-0016-08: `--cloud-url` acepta direcciones inválidas; una termina en traceback

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/cloud.py`, `open_transport` y `HttpCloudTransport._signed`
- Reproducción: `test_adv_0016_08_open_transport_rejects_what_it_says_it_rejects`, con `http://h#`, `http://h/#`, `http://@h`, `http://h:99999` y `http://a..b`. Por la CLI, `guardian scenario run S18 --replays 1 --cloud-url URL --device-key ARCHIVO`:
  - `http://h#`: el `#` se come la ruta, el puerto de salida la niega y la corrida termina con código 1 y `perdidos=5`, como si la nube hubiera fallado;
  - `http://a..b`: traceback `UnicodeError: label empty or too long`.
- Impacto: un error de uso se informa como pérdida de eventos. Además, `UnicodeError` no es `httpx.HTTPError`, así que `send_batch` y `fetch_config` lanzan algo distinto de `TransportError`, y ni `SyncClient` ni `ConfigClient` lo capturan. La lista permitida aguantó en todos los casos.
- Corrección propuesta: comparar la dirección con la reconstruida desde esquema, host y puerto, validar host y puerto al abrir, y convertir `UnicodeError` en `TransportError`.
- Estado: Abierto

### ADV-0016-09: La nube arranca con un registro inservible

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `apps/mock-cloud/src/guardian_mock_cloud/server.py`, `_record`
- Reproducción: `test_adv_0016_09_an_unusable_registry_does_not_start`. `read_registry` acepta `tenant_id: "Sim Tenant"`, `vehicle_id: "a/b"` y `authorized_device_ids: []`.
- Impacto: §7.7 dice que si "el registro es inválido, no arranca". Los dos primeros no cumplen el formato de `id` de PROTOCOLO §1, así que ningún evento válido puede coincidir. Con la lista vacía, todo lote es 403, y ADR-0018 dice que la lista "incluye el propio edge". El error de aprovisionamiento aparece como 403 en el edge y no al arrancar.
- Corrección propuesta: validar los tres identificadores con el patrón del contrato y exigir que `device_id` esté en su lista.
- Estado: Abierto

### ADV-0016-10: `retry_after_s: 0` en una ventana larga cuesta horas

- Severidad: Baja
- Enfoque: F
- Veredicto: PLAUSIBLE (medido hasta 1 h virtual; el resto es extrapolación lineal)
- Ubicación: `apps/edge/src/guardian_edge/cloud_link.py`, `_MIN_RETRY`
- Reproducción: un evento en `t=0`, una falla `http_429` de 0 a N segundos con `retry_after_s: 0`, `run_scenario(..., replays=1)`. N=600: 600 intentos fallidos y 0,76 s. N=3600: 3600 intentos y 2,87 s.
- Impacto: el schema admite ventanas de hasta 2 592 000 s. A 0,8 ms por intento son unos 34 min por replay y más de hora y media con tres. No es un bucle infinito, pero un escenario válido puede agotar un job de CI. Los escenarios del repositorio no lo hacen.
- Corrección propuesta: acotar el número de intentos por recorrido o saltar al final de la ventana.
- Estado: Abierto

### ADV-0016-11: Mutantes vivos en runner y latidos; sin L4 nuevo

- Severidad: Baja
- Enfoque: B, D
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/runner.py`; `apps/mock-cloud/src/guardian_mock_cloud/_store.py`
- Reproducción: cada cambio, aplicado solo, deja en verde las suites que corrí sobre su zona. Para el runner: `tests/unit/edge`, `tests/unit/mock_cloud`, los unitarios de `cloud`, los specs del PR B y `tests/integration/test_cloud_config_integration.py`. Para la nube: las 356 pruebas de ADV-0016-01.
  - quitar `self.sync_until(due)` antes de cada `clock.tick`;
  - quitar `run.sync_until(clock.now() + window)` antes de la ventana final;
  - tras un reinicio, cambiar el store pero conservar la espera del cliente viejo, en lugar de `link.attach(...)`;
  - usar en `heartbeats` `accepted_at = max(accepted_at, excluded.accepted_at)`: un latido nuevo tras una corrección del reloj hacia atrás no actualiza la hora.

  Aparte, el diff no toca `tests/faults`, aunque METODOLOGIA §5 pide "Inyección de fallas (L4) para todo cambio en persistencia, sincronización o reloj" y el PR añade una tabla y su upsert.
- Impacto: el orden de sincronización que describe §7.5 y el "cliente nuevo" tras un crash pueden romperse sin aviso. No encontré que hoy estén rotos.
- Corrección propuesta: un test por mutante y un kill -9 de la nube con latidos.
- Estado: Abierto

## Lo que intenté y no encontró problema

- **Fallas de S13 y S18:** conté los intentos por ventana. S13: 590 en `offline` y 2 sin falla. S18: 4 en 429, 5 en 500, 2 en `ack_lost` y 1 sin falla. Las tres fallas de S18 sí actúan.
- **kill -9 de la nube:** 20 rondas matando un proceso que ingería lotes con latidos (296 lotes confirmados). Ningún lote confirmado se perdió, ninguno quedó a medias y `heartbeats` siempre coincidió con el latido de mayor secuencia.
- **Versión retenida:** busqué que un derivado `pending` con su fuente en `held_version` hiciera girar el runner segundo a segundo. No se alcanza hoy: los derivados son 1.2 y se retienen antes. Con una nube 1.0 el recorrido terminó en 2 intentos y contó 2 perdidos.
- **Escala del runner con nube:** de 200 a 1600 eventos con toda la ventana `offline`, el tiempo crece casi lineal (1,8 s a 14,1 s; sin nube, 1,3 s a 12,3 s).
- **Refactor de `SyncClient`:** comparé `_Waits` con el código anterior. Backoff, 401/403, `Retry-After`, ruta denegada y reloj hacia atrás conservan su comportamiento.
- **`ConfigClient` y `_parse_config`:** leí los casos de booleano como `config_version`, versión que no es texto, JSON profundo, 200 sin versión y falla del store. Todos terminan en `TransportError` o backoff.
- **Mutantes que sí mueren:** quitar las fallas del plazo de drenaje, contar los `accepted` después de `ack_lost`, quitar el timeout HTTP, no reiniciar el backoff tras un 200, reportar siempre el primer recorrido y volver a activar las redirecciones.
- **Mutantes vivos que no cuento como hallazgo:** no releer el outbox al reabrir la base, `>=` en vez de `>` en la secuencia del latido, y quitar los filtros de dispositivo o tenant en los latidos. No encontré un caso en que cambien el resultado con un registro válido.
- **INV-01:** ninguna de las direcciones raras de ADV-0016-08 sacó una ruta fuera de la lista permitida. `tests/invariants` pasa (137).
- **INV-02:** leer el estado no escribe en la base, y los latidos solo cambian su propia tabla.

## Lo que no pude revisar y por qué

- **Suite completa, cobertura y mutmut:** fuera del límite de tiempo por comando. No verifiqué los porcentajes de G06, G07 y G08.
- **ZAP, trivy, syft y P4 con k6:** no los ejecuté, por duración y por medir con la máquina compartida. Los juicios sobre `dast.py` y P4 salen del código y de los jueces.
- **`tests/system` completo:** solo corrí los dos casos de escenario, con imágenes ya construidas en la máquina. No las reconstruí ni comprobé que salgan de este commit.
- **Salida a internet del contenedor de la nube:** `compose.yaml` afirma que sin NAT "tampoco sale a internet". La sonda de `tests/system` solo lo comprueba desde el edge, y yo no lo probé.
- **Disco lleno en la nube mock:** no lo simulé.
- **Enfoques C, E, G y H:** no eran los asignados; solo los toqué donde se cruzaban con los míos.
