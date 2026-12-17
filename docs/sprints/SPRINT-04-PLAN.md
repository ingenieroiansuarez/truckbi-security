# Plan del Sprint 4: outbox, sincronización y nube mock

- Estado: aprobado. ian aceptó la división y las decisiones S4-01 a S4-05 de la §3 con las recomendaciones del autor (2026-11-18).
- Zona crítica: journal y outbox, ingesta del mock-cloud y aislamiento de tenants, credenciales (METODOLOGIA §3.2). Dos adversarios independientes y tests de especificación previos en cada PR.
- Fuente del alcance: [ROADMAP.md, Sprint 4](../roadmap/ROADMAP.md#sprint-4-outbox-sincronización-y-nube-mock-zona-crítica), [PROTOCOLO_EVENTOS §3 y §4](../contratos/PROTOCOLO_EVENTOS.md) y [ADR-0004](../arquitectura/adr/0004-frontera-nube.md).
- Objetivo: los incidentes llegan a la nube una y solo una vez, aunque la red falle durante días.

## 1. Alcance y división en tres PR

El sprint es grande y toca cuatro zonas críticas, así que va en tres PR ("una rama, un objetivo", METODOLOGIA §4.1). Cada uno tiene su especificador, sus dos adversarios y sus verificadores.

**PR A (`feat/sprint-04-outbox-sync`): los eventos salen del edge y la nube los acepta una sola vez.**

1. Outbox transaccional en el store (migración 7): cada fila que entra al journal deja su entrada de outbox en la misma transacción.
2. Cliente de sincronización en el edge: lotes acotados, backoff exponencial con jitter, ACK por evento, reinicio a mitad de lote sin pérdida ni duplicado.
3. Puerto de salida instrumentado: toda salida HTTP del edge pasa por él, con una lista permitida de rutas y una lista negativa (INV-01 b y c).
4. `apps/mock-cloud` (FastAPI) con `POST /v1/devices/{device_id}/events:batch`: credencial por dispositivo (ADR-0018), tenant ligado a la credencial, idempotencia por `event_id` (INV-05) y las validaciones de ingest que el schema no puede expresar (PROTOCOLO §1), incluida INV-02 en la nube para incidentes.
5. Seguridad: cruce de tenants, replay de lotes y de firmas, suplantación de dispositivo. Carga: P3 (72 h offline) dentro del proceso.

**PR B (`feat/sprint-04-nube-sistema`): la nube como sistema.**

1. `GET /v1/devices/{device_id}/config` con la versión máxima de schema que acepta la nube (negociación de versión: `unsupported_version` vuelve a enviarse cuando la nube anuncia esa versión).
2. `GET /v1/vehicles/{vehicle_id}/guardian/status` y el monitor de latidos: la ausencia de latidos se muestra solo como conectividad (INV-02 en la nube).
3. Escenarios S13 (72 h offline) y S18 (429 y 500), con la extensión del schema de escenarios que necesitan (fallas de nube y expectativas sobre lo que llegó a la nube).
4. Docker Compose edge + mock-cloud y E2E de contrato de cada endpoint por la red (G12 de API).
5. Seguridad: OWASP ZAP baseline, trivy y SBOM (G21, G22). Carga: P4 con k6 (250 dispositivos).

**PR C (`feat/sprint-04-acciones-firmadas`): acciones de operador firmadas.**

1. ADR-0020 (el 0019 es el de las apps Android, decisión de ian del 2026-11-24): canal de acciones firmadas y forma canónica común (U-17).
2. `GET /v1/devices/{device_id}/actions` con acciones firmadas (cerrar incidente, abrir ventana de mantenimiento) y configuración firmada.
3. El edge verifica la firma, la vigencia y que no se repita antes de convertirla en `incident.action` o `maintenance.window_opened`.
4. La nube valida que un `incident.updated` con `status: closed` apunte a una acción de cierre firmada y válida (PROTOCOLO §1).

Fuera del sprint:

- carga de evidencia (`evidence:init`), que va en el Sprint 7 con los clips;
- el bucle de producción del edge, que une ingesta, proyección y sincronización en un proceso y cierra V7-0011-02, V8-0011-02 y V10-0011-01; va en PR propio después del PR A;
- la hora de recepción del edge (V2-0011-01 y -02), en PR propio;
- el adaptador real de TruckBI (línea TB, U-01).

## 2. Riesgos

- **Un ACK perdido duplica en la nube:** el edge reenvía y la nube tiene que reconocerlo (INV-05). Lo cubren los tests de idempotencia y un kill -9 entre el envío y la marca del ACK.
- **Cruce de tenants:** un dispositivo de un tenant escribe o lee datos de otro. Lo cubre una suite dedicada; el tenant sale de la credencial, nunca del payload (ADR-0004).
- **Replay de una petición capturada:** lo cubren la ventana de tiempo, el nonce de un solo uso y la idempotencia por `event_id`.
- **Outbox y retención:** la compactación de latidos borra filas del journal. Hoy los latidos son P2 y se compactan por espacio, no por edad. Un latido compactado sin sincronizar no llega a la nube; queda su tramo. Se documenta como riesgo; los P0 y P1 nunca se borran sin sincronizar (ADR-0012).
- **Tamaño del PR A:** el objetivo es ≤ 400 líneas de producción y este PR lo pasa (store, cliente, transporte y mock-cloud). Se justifica en el PR; partirlo más dejaría un outbox sin nadie que lo lea, o una nube sin nadie que le envíe.
- **Dependencias nuevas:** `fastapi`, `uvicorn` y `httpx` (BSD), y `cryptography` (Apache-2.0 o BSD). Todas están en la lista de G17. Pasan por G16 y G17.

## 3. Decisiones (aprobadas por ian el 2026-11-18)

| Id | Pregunta | Recomendación del autor |
|---|---|---|
| S4-01 | División del sprint | Tres PR, como en la §1 |
| S4-02 | Credencial de dispositivo (PROTOCOLO §4: mTLS o token firmado) | Llave Ed25519 por dispositivo y firma de cada petición (ADR-0018). La nube guarda solo la llave pública. mTLS queda para el despliegue real, donde lo da el balanceador |
| S4-03 | Qué `device_id` puede subir el edge | La credencial es del edge y autoriza una lista de `device_id` aprovisionados para ese vehículo (el del edge y los de sus fuentes, por ejemplo `sim-device-01`). Cada evento debe tener un `device_id` de esa lista y el `tenant_id` y `vehicle_id` de la credencial; si no, se rechaza el lote entero (403) |
| S4-04 | Forma canónica común (U-17) | RFC 8785 (JCS) para lo que se firma (acciones y configuración, PR C). El hash interno del journal no cambia: lo calcula solo Python y cambiarlo exige migrar la cadena. El PR A no la necesita: la firma de la petición cubre el SHA-256 de los bytes del cuerpo tal como viajan |
| S4-05 | Qué se sincroniza | Todo lo que entra al journal, incluidos los derivados y los `clock.tick`. La nube tiene que poder reconstruir la traza (INV-03) |

## 4. PR A: contrato para el especificador

### 4.1 ADR-0018: credencial de dispositivo y firma de peticiones

Ver [ADR-0018](../arquitectura/adr/0018-credencial-de-dispositivo.md) (aceptado). En resumen:

- **Llave del dispositivo:** cada dispositivo tiene una llave Ed25519. La nube registra la llave pública con `device_id`, `tenant_id`, `vehicle_id` y los `device_id` autorizados.
- **Firma de cada petición:** sobre la cadena `GUARDIAN-REQ-V1\n<MÉTODO>\n<ruta>\n<timestamp>\n<nonce>\n<sha256 del cuerpo en hex>`, en las cabeceras `X-Guardian-Device`, `X-Guardian-Timestamp` (UTC `Z`, segundos), `X-Guardian-Nonce` (16 a 64 caracteres `[A-Za-z0-9_-]`) y `X-Guardian-Signature` (base64url sin relleno).
- **Ventana de tiempo:** la nube rechaza la petición con 401 si el timestamp está a más de 300 s de su reloj o si el nonce ya se usó dentro de la ventana.
- **Errores de autorización:**
  - 401: falta la credencial, es desconocida o la firma no vale;
  - 403: el `device_id` de la ruta no es el de la credencial, o el lote tiene un evento de otro tenant, vehículo o dispositivo no autorizado.
  - La respuesta nunca dice qué campo falló de otro tenant (sin enumeración).
- **Llaves en el repo:** son solo sintéticas, generadas en los tests. Nunca se guarda una llave privada en el repo (G14).

### 4.2 Store: outbox (`guardian_adapters.sqlite_store`, migración 7)

- **Tabla `outbox`:** una fila por fila del journal, en la misma transacción en que se inserta (`process_inbox`). Columnas: `position` (la del journal), `event_id`, `state` y `reason`.
  - `state` ∈ `pending`, `synced`, `held_invalid`, `held_version`.
  - La migración crea las entradas `pending` de lo que ya está en el journal.
- **`outbox_batch(limit=500, max_bytes=1_048_576) -> list[OutboxItem]`:** los `pending` en orden de `position`, con los bytes guardados del evento (los mismos que el journal, revalidados con su huella). Un evento que solo no cabe en `max_bytes` sale solo en su lote.
- **`mark_synced(event_ids)`:** pasa a `synced` en una transacción. Un `event_id` que no está o ya está `synced` no hace nada.
- **`hold(event_id, reason, code)`:** con `code` = `invalid` pasa a `held_invalid`, que nunca se reintenta, se cuenta en la salud y queda para revisión humana; con `code` = `unsupported_version` pasa a `held_version`.
- **`release_version(max_schema_version)`:** vuelve a `pending` los `held_version` cuyo `schema_version` es ≤ al anunciado.
- **`outbox_state() -> OutboxState`:** `pending`, `synced`, `held_invalid`, `held_version` y el `position` del pendiente más viejo. Es lo que lee `device.heartbeat.outbox_backlog` y la salud.
- **Compactación:** la de latidos borra también su entrada de outbox y cuenta en `outbox_state()` cuántos se compactaron sin sincronizar.
- **kill -9:** un kill -9 en cualquier punto no deja una fila del journal sin outbox ni un outbox sin fila (L4).

### 4.3 Edge: `guardian_edge.sync`

- **`SyncClient(store, transport, policy, rng)`:** `run_once(now) -> SyncResult` hace como mucho un envío. Devuelve qué mandó, qué ACK recibió y cuándo conviene volver (`next_attempt_at`).
- **`SyncPolicy`, con límites duros:**
  - `base_backoff_s` = 1, `max_backoff_s` = 900, `batch_limit` ≤ 500 y `max_batch_bytes` ≤ 1 MiB;
  - jitter completo: el intento n espera `uniform(0, min(max, base·2^n))`;
  - `rng` inyectado, para que sea determinista en tests y escenarios.
- **ACK por evento:**
  - `accepted` y `duplicate` → `mark_synced`;
  - `rejected` + `invalid` → `hold(..., "invalid")`;
  - `rejected` + `unsupported_version` → `hold(..., "unsupported_version")`.
  - Un evento del lote sin ACK en la respuesta sigue `pending`, y la respuesta cuenta como error de protocolo.
- **Respuestas que no son 200:**
  - 429: respeta `Retry-After` (acotado a `max_backoff_s`);
  - 500 a 599, timeout y error de red: backoff;
  - 401 y 403: no reintenta hasta `max_backoff_s` y lo reporta en la salud (`sync_unauthorized`), nunca en bucle cerrado;
  - un 413 o un 400 de lote entero no marca nada.
- **Reinicio:** el cliente no guarda estado fuera del store. Tras un kill -9 reenvía lo `pending` y la nube responde `duplicate` (INV-05).

### 4.4 Adaptador: `guardian_adapters.cloud`

- **`HttpCloudTransport(base_url, credential, outbound)`:** firma cada petición (ADR-0018) y manda el lote como JSON compacto.
- **`OutboundPort`:** toda salida pasa por él. Valida el método y la ruta contra la lista permitida: por ahora solo `POST /v1/devices/{id}/events:batch`; en el PR B, `GET config` y `status`; en el PR C, `GET actions`.
- **Lista negativa (INV-01 c):** el puerto rechaza, antes de abrir conexión, cualquier ruta que contenga `immobiliz`, `inmoviliz`, `engine`, `ignition`, `lock`, `command`, `actuat`, `relay` u `output`. Lo registra.
- **Test de INV-01 b:** en todos los escenarios, cada mensaje que sale está en la lista permitida.

### 4.5 `apps/mock-cloud`

- **App:** FastAPI con un store SQLite propio (no comparte código de escritura con el journal del edge) y un registro de dispositivos sintético que se carga en el arranque.
- **`POST /v1/devices/{device_id}/events:batch`:**
  - **Límites del cuerpo:** `{"events": [...]}` con 1 a 500 eventos y ≤ 8 MiB; si no, 413 o 400.
  - **Autorización:** 401 y 403 como en la §4.1.
  - **Validación por evento:**
    - cada evento se valida con `guardian_contracts` (formatos, frontera JSON y 16 KiB);
    - si no pasa, `rejected` con `invalid`;
    - si su `schema_version` es mayor que la anunciada, `rejected` con `unsupported_version`.
  - **Respuesta:** 200 con `{"acks": [{"event_id", "status", "reason"?}]}`, uno por evento, en el mismo orden.
- **Idempotencia (INV-05):**
  - el mismo `event_id` con el mismo contenido da `duplicate` sin efecto;
  - el mismo `event_id` con otro contenido da `rejected` con `invalid`, `reason: event_id_reused`, y se registra como anomalía;
  - una secuencia repetida con otro `event_id` se registra como anomalía y se acepta.
- **Validaciones de ingest (PROTOCOLO §1)** sobre lo que ya está en la nube más el propio lote:
  - `causation_id` ∈ `source_event_ids`;
  - `event_id` ∉ `source_event_ids`;
  - los eventos fuente existen;
  - `bbox` con x2 > x1 e y2 > y1;
  - un incidente, o una escalada de seguridad a `ALERT`/`INCIDENT`, sin ninguna fuente de la lista cerrada de ADR-0010 regla 2 da `rejected` con `invalid` (INV-02 en la nube; ajustado por ADV-0013-51/52, PROTOCOLO §1);
  - `source: simulation` se rechaza salvo con `GUARDIAN_ENV=simulation`;
  - el cierre de un incidente queda para el PR C.
  - Una fuente que llega después que su derivado (orden distinto) queda como `rejected` con `invalid` (`missing_source`). El edge sube en orden de journal, así que no pasa con un edge correcto.
- **Fallas para tests:** un hook de fallas solo en pruebas (no expuesto por HTTP) responde 429, 500 o se demora. S18 y los tests del cliente lo usan.
- **Límite de tasa:** por dispositivo, con un token bucket. Responde 429 con `Retry-After`.

### 4.6 Tests que se esperan del especificador

- **Spec del outbox:** atomicidad journal + outbox; orden; estados y transiciones; `release_version`; compactación.
- **Spec del cliente:** backoff con jitter (con `rng` fijo); `Retry-After`; mapeo de cada ACK; respuesta parcial; 401 y 403; reinicio.
- **Spec de mock-cloud** por HTTP, con `httpx` en ASGI:
  - autorización: firma, ventana, nonce, 401 y 403;
  - aislamiento de tenants;
  - idempotencia;
  - cada validación de ingest;
  - límites del cuerpo;
  - límite de tasa (429).
- **Propiedad de INV-05:** cualquier secuencia de entregas, reintentos, duplicados y kills deja en la nube exactamente una copia de cada evento confirmado del edge.
- **Propiedad de INV-02 en la nube:** ningún incidente aceptado tiene como fuentes solo conectividad o latidos.
- **INV-01 b y c:** cada mensaje saliente está en la lista permitida, y la lista negativa se rechaza.
- **L4:** kill -9 entre `receive` y el commit, entre el envío y `mark_synced`, y a mitad de lote.
- **Seguridad (`tests/security/`):**
  - cruce de tenants;
  - replay de una petición firmada;
  - firma de otro dispositivo;
  - `device_id` de la ruta distinto;
  - cuerpo enorme;
  - lote con un evento de otro vehículo.
- **Carga P3 (en proceso, con reloj virtual):** 72 h offline al ritmo nominal y luego sincronización; 0 pérdidas, 0 duplicados y el tiempo de drenaje medido.

## 5. Incógnitas

- U-17 queda resuelta con S4-04, aprobada por ian el 2026-11-18.
- U-10 (dónde vive la nube del piloto) no bloquea: el mock es el doble oficial y el adaptador real pasa los mismos tests de contrato (ADR-0004).
- U-11: la máquina de referencia sigue sin definirse; P3 y P4 son orientativos.

## 6. Estado del PR A (lo actualiza el autor)

- **Hecho:** outbox (migración 7), `guardian_adapters.cloud`, `guardian_edge.sync` y `apps/mock-cloud` (`guardian_mock_cloud`); los 307 specs del especificador pasan.
- **Decisiones de implementación que ian puede revisar** (cada una está en el código y en el informe del PR):
  - la idempotencia de la nube es por `(tenant_id, event_id)`: un `event_id` de otro tenant no se ve, ni como `duplicate` ni como `event_id_reused` (sin enumeración, ADR-0004);
  - hasta el PR C, la nube responde `rejected`/`invalid` (`close_not_supported`) a un `incident.updated` con `status: closed`: el cierre exige la acción firmada del operador (ADR-0010), en la dirección segura;
  - un incidente sin `causation_id` es `invalid` en la nube (el edge siempre lo pone);
  - un 200 con ACK repetidos, ajenos al lote, con estado o código desconocido, o incompleto, es error de protocolo: no marca esos eventos y el cliente espera con backoff (no reintenta en bucle);
  - un 429 sin `Retry-After` usa el backoff; con `Retry-After: 0` el cliente vuelve enseguida, pero la falla cuenta para el próximo backoff.
- **Pendiente en este PR:** revisión adversarial (dos adversarios y verificadores, zona crítica).
