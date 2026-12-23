# Adversario 2 del PR #16 (enfoques C, E, G y H)

Informe literal, sin editar.

# Informe adversarial del PR #16: enfoques C, E, G y H

- Alcance: `git diff 183389f...HEAD` en la rama `adv/0016-ceg`, revisado sobre `beaf7ae`.
- Tests: `tests/adversarial/test_adv_0016_cegh.py` (14 casos, sin Docker) y `tests/system/test_adv_0016_cegh.py` (1 caso, con las imágenes construidas). Los 15 son `xfail(strict=True)`. Con `--runxfail` fallan los 15, cada uno por el defecto que nombra.
- Comando: `uv run pytest tests/adversarial/test_adv_0016_cegh.py tests/system/test_adv_0016_cegh.py --runxfail`

**Resultado:** 0 Críticas, 0 Altas, 7 Medias y 8 Bajas. No encontré ninguna ruta de actuación, ninguna violación de INV-02 ni ningún cruce de tenants. Lo más serio es que tres controles nuevos prometen más de lo que comprueban: el aislamiento del Compose (-50), el DAST (-52) y trivy (-53).

| Id | Severidad | Enfoque | Veredicto | Título |
|---|---|---|---|---|
| ADV-0016-50 | Media | C, E | CONFIRMADO | El contenedor del edge llega a los servicios del host |
| ADV-0016-51 | Baja | E, G | CONFIRMADO | La nube mock llega al host y resuelve DNS externo; ningún test fija su red |
| ADV-0016-52 | Media | E | CONFIRMADO | El DAST sale verde si la nube corta la conexión |
| ADV-0016-53 | Media | E | CONFIRMADO | trivy no ve el intérprete de Python de las imágenes |
| ADV-0016-54 | Media | G | CONFIRMADO | El E2E de persistencia pasa aunque la nube pierda toda su base |
| ADV-0016-55 | Media | E | CONFIRMADO | Un 200 muy anidado lanza `RecursionError` fuera de `SyncClient` |
| ADV-0016-56 | Media | E | CONFIRMADO | La respuesta de la nube no tiene tope de tamaño |
| ADV-0016-57 | Baja | G | CONFIRMADO | El runner martilla a una nube real que pide esperar |
| ADV-0016-58 | Media | H | CONFIRMADO | La matriz cita para `ConfigClient` un E2E que no lo ejerce |
| ADV-0016-59 | Baja | E | CONFIRMADO | La nube arranca con un registro inválido, incluso con una llave que cualquiera puede firmar |
| ADV-0016-60 | Baja | G | CONFIRMADO | El latido de una base del PR A no aparece en `reported` |
| ADV-0016-61 | Baja | H | CONFIRMADO | Documentos que el cambio dejó falsos o sin actualizar |
| ADV-0016-62 | Baja | G | CONFIRMADO | Un escenario `1.0` puede traer `cloud` |
| ADV-0016-63 | Baja | E | CONFIRMADO | Dos comprobaciones de P4 y del DAST no pueden fallar por lo que dicen medir |
| ADV-0016-64 | Baja | E | PLAUSIBLE | Dos corridas en el runner propio comparten las etiquetas `:local` |

## Hallazgos

### ADV-0016-50: El contenedor del edge llega a los servicios del host

- Severidad: Media
- Enfoque: C, E
- Veredicto: CONFIRMADO
- Ubicación: `deploy/compose.yaml` (comentario inicial y red `internal`), `tests/system/probe.py` (`reaches("1.1.1.1", 443)`), `tests/system/test_compose.py` (`test_every_endpoint_from_the_edge_container`)
- Reproducción:
  - Test por la red real: `tests/system/test_adv_0016_cegh.py::test_adv_50_the_edge_container_cannot_reach_the_host`.
  - Test estático: `test_adv_50_the_internal_network_has_no_gateway_on_the_host`.
  - A mano, con Docker 29.10.1: un servicio que escuchaba en `0.0.0.0:18999` del host recibió la conexión desde `172.18.0.3` (el edge) hacia `172.18.0.1` y el edge leyó su respuesta.
  - Afirmaciones contradichas: `compose.yaml` dice "El edge solo está en la red interna: no tiene salida a internet, solo a la nube mock". El test L5 dice "el edge solo llega a la nube mock", pero solo prueba `1.1.1.1:443`.
- Impacto: `internal: true` quita la ruta por defecto, pero Docker deja una dirección del host en el puente. Un edge comprometido llega a todo lo que el host escuche en `0.0.0.0`, por ejemplo una base local o un puente serie-TCP. El Compose es la defensa de ejecución que la matriz atribuye a INV-01, y el test L5 da por probado algo falso. No hay hoy ninguna ruta de actuación; por eso es Media.
- Corrección propuesta: `driver_opts: {com.docker.network.bridge.gateway_mode_ipv4: isolated}` en `internal`. La probé con un archivo de Compose adicional: el host ya no recibe conexiones y S18 sigue con 0 perdidos y 0 duplicados. `test_compose_isolation.py` fija hoy `{"internal": True}`, así que ese test de invariante también cambia y lo decide ian.
- Estado: Abierto

### ADV-0016-51: La nube mock llega al host y resuelve DNS externo; ningún test fija su red

- Severidad: Baja
- Enfoque: E, G
- Veredicto: CONFIRMADO
- Ubicación: `deploy/compose.yaml`, red `published`; `tests/invariants/test_compose_isolation.py`
- Reproducción:
  - Desde el contenedor `cloud`, `socket.gethostbyname("pypi.org")` devolvió una dirección pública. También conectó a `172.18.0.1:18999` y a `172.19.0.1:18999`, ambas del host. La conexión a `1.1.1.1:443` sí expiró.
  - Quité `driver_opts` de `published` y `uv run pytest tests/invariants/test_compose_isolation.py` siguió en verde (restauré el archivo).
  - Afirmaciones contradichas: "sin NAT, la nube mock tampoco sale a internet" (`compose.yaml`) y la fila de la matriz "Contenedores sin privilegios, dispositivos ni salida a internet".
- Impacto: el DNS basta para sacar datos de la nube mock. Además, la opción que quita el NAT se puede borrar sin que falle ningún test.
- Corrección propuesta: fijar `published` en el test de invariante, probar la salida de `cloud` en L5 y corregir la frase, o poner un resolvedor nulo con `dns`.
- Estado: Abierto

### ADV-0016-52: El DAST sale verde si la nube corta la conexión

- Severidad: Media
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `tools/ci/dast.py`, `_Forward._forward`, `except (http.client.HTTPException, ValueError)`; `problems`
- Reproducción: `test_adv_52_dast_reports_a_cloud_that_drops_the_connection`. Una nube que acepta la petición y cierra el socket deja `seen` vacío, el proxy responde 400 y `problems` devuelve `[]`.
- Impacto:
  - El comentario supone que `HTTPException` es "una petición que http.client se niega a armar", pero `RemoteDisconnected`, `BadStatusLine` e `IncompleteRead` también lo son. Son fallas de la nube y se descartan.
  - `ConnectionResetError` y `TimeoutError` son `OSError`: no se capturan ni se cuentan (esto último por lectura del código).
  - Una entrada que mata o cuelga la nube, justo lo que busca un DAST, no pone el job en rojo si las tres rutas ya habían respondido 200.
  - `zap-baseline` va directo a la nube, sin el proxy: un 5xx de esa fase tampoco se cuenta, aunque la docstring dice "falla si la nube respondió algún 5xx" y la matriz "0 respuestas 5xx".
- Corrección propuesta: separar armar la petición de leer la respuesta y contar toda falla posterior al envío como problema; pasar también el baseline por un contador; comprobar al final que la nube sigue viva.
- Estado: Abierto

### ADV-0016-53: trivy no ve el intérprete de Python de las imágenes

- Severidad: Media
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `tools/ci/scan_images.sh`, `deploy/Dockerfile` (justificación de la base Alpine), G21 en `docs/trazabilidad/MATRIZ.md`
- Reproducción, con las dos imágenes fijadas en el script y sin red:
  - `trivy image --format cyclonedx --input e.tar` sobre `guardian-edge:local`: 64 componentes, ninguno es Python.
  - `syft scan docker-archive:e.tar -o cyclonedx-json`: 65 componentes, con `python 3.12.16 pkg:generic/python@3.12.16`.
- Impacto: la imagen oficial compila CPython en `/usr/local`, sin paquete `apk`, y trivy no lo reconoce. Una CVE crítica del intérprete que ejecuta el edge y la nube deja G21 en verde. No comprobé si la 3.12.16 tiene hoy una CVE conocida. La comparación con Debian ("10 CVE altas sin arreglo") tampoco incluye el intérprete.
- Corrección propuesta: escanear además el SBOM de syft con una herramienta que resuelva CPython por CPE, y hacer fallar el script si el intérprete no está en el inventario escaneado. Si no, dejar la limitación escrita y aceptada en el registro de riesgos.
- Estado: Abierto

### ADV-0016-54: El E2E de persistencia pasa aunque la nube pierda toda su base

- Severidad: Media
- Enfoque: G (calidad del test)
- Veredicto: CONFIRMADO
- Ubicación: `tests/system/test_compose.py`, `test_the_scenario_reaches_the_cloud_once`
- Reproducción:
  - `test_adv_54_the_compose_e2e_notices_a_cloud_that_forgets` corre ese mismo test con un Compose de mentira cuyo `restart` borra la base: pasa.
  - Con contenedores: paré `cloud`, borré todo el volumen `cloud-data`, lo levanté y repetí S13. Salió `synced: 6, lost: 0, duplicated: 0`, lo mismo que exige el test.
- Impacto: el comentario dice "La nube se reinicia y conserva todo: otra corrida del mismo recorrido solo repite", y la docstring promete "la persistencia de la nube tras un reinicio". `duplicated` solo cuenta un evento aceptado dos veces **en la misma corrida**, así que una nube vacía da el mismo resultado. Si alguien quita el volumen o mueve la base a `tmpfs`, G12 sigue verde. Es Media y no Alta porque la persistencia del store sí se prueba en L2 (`test_the_server_from_the_environment_keeps_its_data_across_restarts`); lo que queda sin probar es la del despliegue.
- Corrección propuesta: comparar `/status` (los `incidents`) antes y después del reinicio, o exigir ACK `duplicate`.
- Estado: Abierto

### ADV-0016-55: Un 200 muy anidado lanza `RecursionError` fuera de `SyncClient`

- Severidad: Media
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/cloud.py`, `_parse_acks`
- Reproducción: `test_adv_55_a_deeply_nested_ack_body_is_a_transport_error`. Con un 200 cuyo cuerpo es `[` repetido 200 000 veces, `SyncClient.run_once` lanza `RecursionError`. `fetch_config` con el mismo cuerpo da `TransportError`.
- Impacto: un 200 ilegible debe ser un error de transporte con backoff. Aquí la excepción sale a quien llama y, como el evento sigue `pending`, se repite en cada intento. El defecto viene del PR A, pero este PR arregló el caso en `_parse_config` y dejó igual a su gemelo en el mismo archivo.
- Corrección propuesta: agregar `RecursionError` a la tupla de `_parse_acks`.
- Estado: Abierto

### ADV-0016-56: La respuesta de la nube no tiene tope de tamaño

- Severidad: Media
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/cloud.py`, `OutboundPort.request`
- Reproducción: `test_adv_56_a_compressed_bomb_is_not_expanded_in_memory`. Aparte, una respuesta de `/config` de 194 KB con `Content-Encoding: gzip` se expandió a 200 MB en memoria y `fetch_config` la aceptó como válida.
- Impacto: una nube comprometida, o un intermediario mientras no haya TLS (R26), agota la memoria del edge con una respuesta pequeña. El contenedor tiene 512 MB. La lectura de configuración es periódica (cada 900 s), así que se repite. `httpx` tampoco limita el tiempo total: `HTTP_TIMEOUT_S` vale por operación, y una respuesta a goteo puede retener al cliente mucho más de 30 s (esto lo deduzco de la documentación de `httpx`; no lo reproduje).
- Corrección propuesta: leer en streaming con un máximo de bytes ya descomprimidos, pedir `Accept-Encoding: identity` y poner un plazo total.
- Estado: Abierto

### ADV-0016-57: El runner martilla a una nube real que pide esperar

- Severidad: Baja
- Enfoque: G
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/cloud_link.py`, `CloudLink.run_until` y `_attempt`; `runner.py`, elección de `synced`
- Reproducción:
  - `test_adv_57_a_real_retry_after_is_not_hammered`: con un cupo de 5 y S01, la nube respondió entre 102 y 161 veces 429 en un segundo (dos corridas). Quien respeta `Retry-After: 1` recibe una por segundo.
  - Con el Compose y el cupo por defecto, cinco corridas (S18 ×3, S18 ×10, S01 ×10, S13 ×3 y S18 ×3) dejaron 1300 respuestas 429 y 94 respuestas 200 en el registro de la nube. El informe de S01 dijo `intentos=9 (0 fallidos)`.
- Impacto: la espera ocurre en el reloj virtual y la nube mide la hora real, así que el cliente reintenta en bucle hasta que el cupo se recarga. Además, el informe muestra solo el primer recorrido limpio y oculta los 429 de los demás. No vi pérdidas: el tope de 24 h virtuales deja margen.
- Corrección propuesta: ante un 429 que no es inyectado, esperar también en tiempo real, o documentar que la nube de los escenarios corre con un cupo alto. Sumar los intentos de todos los replays en el informe.
- Estado: Abierto

### ADV-0016-58: La matriz cita para `ConfigClient` un E2E que no lo ejerce

- Severidad: Media
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `docs/trazabilidad/MATRIZ.md`, filas "Cliente de configuración" y "Salida firmada de lectura"
- Reproducción: `test_adv_58_the_e2e_cited_for_the_config_client_exercises_it`. La fila cita `tests/e2e/test_cloud_cli_e2e.py`, y ese archivo no nombra `ConfigClient`, `fetch_config` ni la ruta de configuración. `grep -rln "ConfigClient\|fetch_config" apps packages tests` solo da `sync.py`, `cloud.py` y tests de spec, unitarios, de integración y de seguridad.
- Impacto:
  - Ningún programa usa `ConfigClient`: ni la CLI ni el runner lo llaman. La negociación de versión, entregable del Sprint 4, no tiene E2E, y METODOLOGIA §2.3 lo exige. `tests/system/probe.py` llama a `/config` con una petición armada a mano, no con el cliente.
  - El plan §7.8 lista lo que queda para el bucle de producción, pero solo nombra los latidos. No dice que la configuración tampoco está conectada.
  - T37 afirma que "el E2E registra lo que httpx manda en todos los escenarios". Ese E2E (`test_sync_e2e.py`) solo manda lotes; las dos lecturas nuevas no pasan por él.
- Corrección propuesta: quitar la cita o agregar un E2E que retenga un evento por versión y lo suelte con el cliente real; escribir en §7.8 que `ConfigClient` no está conectado.
- Estado: Abierto

### ADV-0016-59: La nube arranca con un registro inválido

- Severidad: Baja
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `apps/mock-cloud/src/guardian_mock_cloud/server.py`, `_record`
- Reproducción: `test_adv_59_an_invalid_registry_does_not_start`, 5 casos. Se aceptan `device_id: "../../ x"`, `tenant_id: "ACME\n"`, una lista vacía de dispositivos autorizados, la llave de 32 ceros y el punto identidad de Ed25519. Con esa última, la firma "R = identidad, S = 0" valió para tres mensajes distintos sin ninguna llave privada; con la llave de ceros valió al menos una de 50 firmas del mismo estilo.
- Impacto: SPRINT-04-PLAN §7.7 dice "si falta algo o el registro es inválido, no arranca". Un registro con un marcador de posición (`"AAAA…"`) no falla: deja ese dispositivo abierto a cualquiera. El registro lo escribe quien despliega, no un atacante; por eso es Baja.
- Corrección propuesta: validar los identificadores con el patrón de `id` de PROTOCOLO §1, exigir que `device_id` esté entre los autorizados y rechazar las llaves de orden pequeño.
- Estado: Abierto

### ADV-0016-60: El latido de una base del PR A no aparece en `reported`

- Severidad: Baja
- Enfoque: G
- Veredicto: CONFIRMADO
- Ubicación: `apps/mock-cloud/src/guardian_mock_cloud/_store.py`, tabla `heartbeats`
- Reproducción: `test_adv_60_a_heartbeat_kept_from_pr_a_is_reported`, con la base de ejemplo `tests/spec/fixtures/cloud_pr_a/cloud.sql`. La base tiene un `device.heartbeat` aceptado y `/status` responde `reported: null`.
- Impacto: §7.2 define `reported` como "el latido de mayor `sequence` del dispositivo, o `null` si no hay", y `UNKNOWN` como "si nunca llegó un latido". Tras actualizar la nube, ambas cosas son falsas hasta el siguiente latido. La hora de aceptación no se puede recuperar (el especificador ya lo anotó como S4B-04), pero `reported` sí. Solo afecta a bases de simulación.
- Corrección propuesta: al abrir, cargar `reported` desde `events`, o escribir la excepción en §7.2.
- Estado: Abierto

### ADV-0016-61: Documentos que el cambio dejó falsos o sin actualizar

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO (citas)
- Ubicación y reproducción:
  1. `REGISTRO_RIESGOS.md`, R26: "con registro sintético en memoria y llaves generadas en el arranque". Ahora el registro se lee de un archivo (`GUARDIAN_REGISTRY`) y `provision.py` guarda las llaves en volúmenes y no las cambia si ya existen. El PR no toca `REGISTRO_RIESGOS.md`, aunque METODOLOGIA §6 lo pide cuando cambia la superficie de ataque o las credenciales.
  2. `MODELO_AMENAZAS.md`, T23: la mitigación es "Configuración firmada y versionada". Este PR entrega la configuración **sin firma** (§7.1), y ni T23 ni T36 mencionan esa ventana ni las dos lecturas nuevas.
  3. ADR-0018, "Verificación en la nube", paso 5: "el `device_id` de la ruta es el de la credencial". `/v1/vehicles/{vehicle_id}/guardian/status` no tiene `device_id`; compara el vehículo, y el ADR no lo recoge.
  4. `tools/ci/dast.py`, docstring: cita "SPRINT-04-PLAN §7.8", que es "Fuera del PR B". El DAST está en §7.7.
  5. `ESCENARIOS.md`: `outbox_count` y el conteo del puerto "quedan pendientes hasta el Sprint 4". §7.8 dice que "siguen pendientes", ya dentro del Sprint 4 y sin nuevo destino.
  6. `README.md` propone `uv run pytest … tests/load`, que desde este PR necesita Docker y k6. No lo dice, y tampoco menciona `tests/system`.
  7. `long-runs.yml` corre `pytest tests/load` completo en un solo job de 60 min: ahora incluye P4, que `ci.yml` separó a su propio job, y no permite cambiar su duración con `GUARDIAN_P4_SECONDS`.
- Impacto: el registro de riesgos y el modelo de amenazas no describen lo que se despliega.
- Corrección propuesta: actualizar cada texto en este PR.
- Estado: Abierto

### ADV-0016-62: Un escenario `1.0` puede traer `cloud`

- Severidad: Baja
- Enfoque: G
- Veredicto: CONFIRMADO
- Ubicación: `packages/contracts/schemas/scenario.v1.schema.json`
- Reproducción: `test_adv_62_cloud_needs_scenario_version_1_1`. Un escenario con `scenario_version: "1.0"` y `cloud` valida.
- Impacto: el schema de eventos sí amarra cada adición a su versión (`aggregate` exige 1.1 y `clock.tick`, 1.2), y PROTOCOLO §2 dice que un campo nuevo sube la versión menor. En los escenarios, `1.0` no garantiza que un lector 1.0 lo entienda. El especificador lo anotó como ambigüedad (S4B-13) y quedó sin decidir.
- Corrección propuesta: exigir `1.1` o más cuando hay `cloud`, o escribir que `scenario_version` es informativa.
- Estado: Abierto

### ADV-0016-63: Dos comprobaciones de P4 y del DAST no pueden fallar por lo que dicen medir

- Severidad: Baja
- Enfoque: E (calidad de los jueces)
- Veredicto: CONFIRMADO
- Ubicación: `tools/perf/cloud_load.py`, `compare`; `tools/ci/dast.py`, `problems`
- Reproducción:
  - P4: "La copia extra se busca en la tabla, no en los ACK". La tabla real tiene `UNIQUE (tenant_id, event_id)`: insertar la copia da `UNIQUE constraint failed`. `duplicated` vale siempre 0. El test unitario lo prueba con una tabla sin esa restricción.
  - DAST: pide un 200 en `events:batch` como prueba de que el escaneo entró. `{"events":[1]}` firmado da 200 con un ACK `rejected`/`contract`, así que un escaneo que nunca logra un evento aceptado también cumple.
- Impacto: limitado. En P4, el conteo de `accepted` contra los eventos distintos sí detecta la doble aplicación.
- Corrección propuesta: corregir el comentario de P4 y exigir al menos un ACK `accepted` en el DAST.
- Estado: Abierto

### ADV-0016-64: Dos corridas en el runner propio comparten las etiquetas `:local`

- Severidad: Baja
- Enfoque: E
- Veredicto: PLAUSIBLE (no reproducido: no tengo el runner)
- Ubicación: `.github/workflows/ci.yml`, job `system`; `deploy/compose.yaml`, `image: guardian-*:local`
- Reproducción: ADR-0015 describe varios runners (`truckbi-wsl-*`) en el mismo PC, y RUNNER_LOCAL.md pone al usuario en el grupo `docker`. La concurrencia del workflow se agrupa por rama, así que dos PR corren a la vez contra el mismo Docker y ambos etiquetan `guardian-edge:local`.
- Impacto: entre construir y escanear, otro PR puede cambiar la etiqueta. G12, G21 y el SBOM evaluarían la imagen de otro cambio. En runners alojados no ocurre.
- Corrección propuesta: etiquetar con el SHA del commit o un prefijo por corrida.
- Estado: Abierto

## Lo que intenté y no encontró problema

- **INV-01 (C):** busqué rutas de actuación en las tres rutas nuevas, el puerto de salida, el Compose y la CLI. La lista negativa se revisa primero, la permitida compara método y ruta crudos y sin query, y las redirecciones no se siguen. Los servicios no declaran dispositivos, privilegios ni montajes del host.
- **INV-02 en la nube (C):** leí el monitor de latidos completo. `/status` no escribe, y la falta de latidos solo cambia `connectivity`. Un latido puede declarar `security_state: INCIDENT` sin que exista un incidente, pero sale en `reported` como dicho del edge y no crea nada, como pide §7.2.
- **Regresión de escenarios (C, G):** corrí los 13 escenarios con 3 replays, dos vueltas, contra una misma nube mock real: 0 perdidos, 0 duplicados y todas las expectativas cumplidas.
- **Configuración hostil (E):** un entero de 6000 dígitos, UTF-8 inválido y anidamiento extremo en `/config` dan `TransportError`. Por lectura, una versión falsa solo suelta `held_version`, que la nube vuelve a rechazar sin pérdida.
- **Cruce de tenants y vehículos (E):** el tenant, el vehículo y el dispositivo de `/status` salen de la credencial, y el 403 es idéntico exista o no el vehículo. No encontré cómo leer datos ajenos. Los 403 se responden antes del límite de tasa, así que no consumen cupo; es el orden documentado.
- **Llaves (E):** `provision.py` no imprime la llave, la escribe con modo 0400 y la nube no monta su volumen. La CLI no muestra el contenido de un archivo inválido.
- **DNS del edge (E):** desde la red interna no resuelve nombres externos ni alcanza `1.1.1.1`.
- **Schema de escenarios (G):** `cloud` y `expect.cloud` van juntos, las ventanas no se solapan y la resolución de 1 µs se comprueba.

## Lo que no pude revisar y por qué

- **DAST completo con ZAP y P4 con k6:** los revisé por lectura y con tests de sus jueces; no los corrí por el límite de 2 minutos y la máquina compartida.
- **trivy con su base de vulnerabilidades:** solo comparé inventarios, sin descargar la base. No confirmo ni niego que las imágenes tengan 0 altas hoy.
- **Suite completa, mutación y cobertura:** no las corrí. Solo ejecuté mis tests, `test_compose_isolation.py`, `ruff` y `mypy`.
- **El workflow en GitHub y en el runner propio:** solo lectura.
- **Persistencia ante caídas y concurrencia (D, F) y corrección fina del edge (A, B):** fuera de mis enfoques; solo las toqué donde se cruzan con C, E, G y H.
- **La corrección de -50** la probé solo con Docker 29.10.1 en Linux, no en Docker Desktop ni en WSL2.
