# Protocolo de eventos v1

Fuente de verdad: [`packages/contracts/schemas/guardian-event.v1.schema.json`](../../packages/contracts/schemas/guardian-event.v1.schema.json). Si este documento y el schema difieren, manda el schema y se corrige este documento.

## 1. Sobre del evento

| Campo | Tipo | Obligatorio | Regla |
|---|---|---|---|
| `schema_version` | `"1.0"` a `"1.999"` | Sí | Ver ADR-0008 |
| `event_id` | UUID v1–v8 (no nil) | Sí | Clave de deduplicación global |
| `tenant_id` | id | Sí | Informativo. El servidor usa el tenant de la credencial del dispositivo y rechaza el lote si no coincide |
| `device_id` | id | Sí | Debe coincidir con el dispositivo autenticado |
| `vehicle_id` | id | Sí | |
| `boot_id` | UUID | Sí | Cambia en cada arranque (ADR-0011) |
| `sequence` | entero ≥ 0 | Sí | Monótono por dispositivo, persistido (ADR-0011) |
| `occurred_at` | UTC con `Z` | Sí | Mejor estimación; no sirve para ordenar |
| `clock_uncertainty_ms` | entero ≥ 0 | Sí | Incertidumbre explícita del reloj |
| `event_type` | enum | Sí | Lista cerrada (sección 2) |
| `source` | enum | Sí | `simulation`, `teltonika`, `sensor_board`, `camera`, `edge`. Cada tipo de evento admite solo algunas fuentes (sección 2). Es coherencia, no autenticación |
| `payload` | objeto | Sí | Tipado por `event_type`, sin campos extra |
| `correlation_id` | UUID o null | No | Agrupa eventos de un incidente |
| `causation_id` | UUID o null | No | Evento que causó este (eventos derivados) |

Formato de `id`: `^[a-z0-9][a-z0-9-]{0,62}$`. Los `id` los asigna el aprovisionamiento o la configuración, nunca un usuario. Tamaño máximo de un evento serializado: 16 KiB (se valida en el adaptador de entrada; JSON Schema no puede expresarlo).

**Validación obligatoria de `format`.** En JSON Schema 2020-12 `format` es solo anotación. Todo validador del proyecto (Pydantic, ajv con ajv-formats, check-jsonschema) debe tener activada la aserción de formatos. Los patrones del schema cubren lo principal (UTC con rangos, UUID no nil), pero, por ejemplo, el 30 de febrero solo lo rechaza `format`.

**Frontera JSON (desde el Sprint 1, ADR-0013).** Todo validador del proyecto aplica además: el `$` final de cada `pattern` con semántica ECMA-262 (no acepta un `\n` final); rechazo de claves duplicadas, `NaN`/`Infinity`, UTF-8 inválido y sustitutos sueltos; anidamiento máximo de 32 niveles; enteros dentro de ±(2^53 − 1) en todo el evento, incluso en campos sin `maximum`, para que sobrevivan a un cliente JavaScript, también si vienen escritos con decimales (`1e300`); un número entero escrito con decimales (`3.0`) se normaliza a entero antes de validar, así un evento lógico tiene una sola forma canónica (ADV-0002-54); `integer` en el schema exige un entero JSON, no `1.0` (más estricto que JSON Schema 2020-12). Los mensajes de error indican ruta y regla, nunca el valor rechazado, y solo muestran claves que son nombres de campo del schema; cualquier otra clave aparece como `[?]` (INV-07, ADV-0002-56). La forma canónica (`json.dumps` ordenado y compacto) es la de Python: no es RFC 8785 y puede diferir de `JSON.stringify` en exponentes (`1e-07`); su adopción se decide antes de que otro lenguaje calcule hashes (ADV-0002-58, U-17).

**Lo que el schema no puede expresar y se valida en el ingest** (edge y nube), con tests desde el Sprint 3/4: `causation_id` ∈ `source_event_ids`; `event_id` ∉ `source_event_ids`; los eventos fuente existen; `bbox` con x2 > x1 e y2 > y1; un incidente, y un `security.state_changed` de la dimensión `security` hacia `ALERT` o `INCIDENT`, necesita al menos una fuente (o causa) de la lista cerrada de ADR-0010 regla 2 (`door.opened`, `tamper.detected`, `power.main_lost`, `identity.failed`, `panic.pressed`), del mismo vehículo; si no, `inv02_weak_sources` o `missing_source` (INV-02, ADV-0013-51/52/55). La nube no evalúa el contexto de la regla 2 (conductor autenticado, `identity.failed` repetido, `camera_occluded` con la cámara sin enlace): eso lo decide el reducer del edge; todo `security.state_changed` de la dimensión `security` tiene causas que existen y son del mismo vehículo (`missing_source`, V-0013-02); hasta el PR C del Sprint 4 la nube rechaza (`close_not_supported`) todo `incident.updated` con `status` `recovery` o `closed` o con un `security_state` que no sea `ALERT` ni `INCIDENT`, y todo cambio de seguridad que, desde `ALERT`, `INCIDENT` o `RECOVERY`, no va a `ALERT` ni a `INCIDENT`, porque bajar exige la acción del operador (R-007, R-008, R-009; ADV-0013-53, V-0013-03, V2-0013-02); la nube guarda la vista de cada incidente por vehículo (otro vehículo no puede ocupar su `incident_id`, V4-0013-01) y rechaza volver a crearlo (`incident_id_reused`) y cambiarle la clase o la severidad o bajarle el estado (`incident_lowered`, V3-0013-01); desde entonces, el `action_event_id` de un `incident.updated` con `status: closed` apunta a un `incident.action` existente con `action: close`, `actor_kind: operator`, `channel: remote_signed`, firma válida y el mismo `incident_id`; el ingest de producción rechaza `source: simulation` (solo se acepta en ambientes de simulación y CI); `tamper.detected` con `source: camera` (`camera_occluded`) viene de un chequeo determinista de imagen, nunca de un modelo de ML.

**Nunca** se incluye en un evento: PIN, UID crudo de NFC, datos biométricos, nombre o documento del conductor (INV-07). El schema **mitiga** esto pero no lo garantiza: `additionalProperties: false` bloquea campos no declarados, y `driver_ref` exige el formato de seudónimo `drv-` + 32 hex (HMAC del identificador de credencial con una llave del tenant), que no se puede confundir con un UID ni con un número de documento. Un valor sensible dentro de un `id` libre no lo detecta el schema; para eso están los tests de propiedades de INV-07 y las reglas de gitleaks.

## 2. Tipos de evento

**Entrada** son los eventos que llegan desde fuera del dominio (sensores, rastreador, cámara, verificador de identidad, acciones humanas, configuración). **Derivados** son los que produce el propio edge; los adaptadores de entrada y los escenarios **no** pueden inyectarlos.

| Tipo | Payload | Fuentes permitidas | Clase |
|---|---|---|---|
| `door.opened`, `door.closed` | `door`, `sensor_id` | sensor_board, simulation | Entrada |
| `identity.authenticated` | `driver_ref` (seudónimo), `method: nfc_pin`, `session_id` | edge | Entrada (resultado del verificador) |
| `identity.failed` | `method: nfc_pin`, `reason`, `attempt_count`; desde 1.1, `aggregate` opcional (resumen de ventana, ADR-0012) | edge | Entrada |
| `panic.pressed` | `input_id`, `mode` | sensor_board, simulation | Entrada |
| `tamper.detected` | `sensor_id`, `kind`; desde 1.1, `aggregate` opcional (resumen de ventana, ADR-0012) | sensor_board, simulation, camera | Entrada |
| `power.main_lost`, `power.main_restored` | `main_voltage_mv`, `backup_soc_pct` | sensor_board, simulation, teltonika | Entrada |
| `power.low_battery` | igual | sensor_board, simulation | Entrada |
| `connectivity.cellular_lost`, `connectivity.gnss_lost`, `connectivity.restored` | `link`, `signal_dbm` | edge, teltonika, simulation | Entrada |
| `motion.changed` | `moving`, `speed_kph` | teltonika, sensor_board, simulation | Entrada |
| `ignition.changed` | `ignition_on` | teltonika, sensor_board, simulation | Entrada |
| `camera.person_detected` | `camera_id`, `confidence`, `bbox`, `model_id` (`nombre@hash12`) | camera, simulation | Entrada (solo evidencia) |
| `incident.action` | `incident_id`, `action`, `actor_kind`, `actor_ref`, `session_id`, `channel` | edge | Entrada (acción humana verificada) |
| `maintenance.window_opened` / `maintenance.window_closed` | `window_id`, `authorized_by` (operador), `expires_at`, `reason` | edge | Entrada |
| `config.applied` | `config_version`, `sha256`, `signed_by` | edge | Entrada |
| `clock.tick` | `due_at` (el plazo que lo motivó); desde 1.2 | edge | Entrada (tic del reloj de reglas, ADR-0017) |
| `device.sensor_fault` | `sensor_id`, `fault` | edge | Derivado |
| `security.state_changed` | `dimension`, `from_state`, `to_state`, `rule_id`, `rule_version`, `cause_event_ids` | edge | Derivado |
| `incident.created` | `status: open`, `security_state` ∈ {ALERT, INCIDENT}, `kind`, `severity`, `rule_id`, `rule_version`, `source_event_ids` | edge | Derivado |
| `incident.updated` | igual, con `status` libre y **o** `rule_id` + `rule_version` **o** `action_event_id`; un cierre exige `action_event_id` | edge | Derivado |
| `evidence.ready` | `incident_id`, `evidence_id`, `media_type`, `size_bytes` (≤ 2 GiB), `sha256`, `encrypted: true`, `key_ref` | edge | Derivado |
| `device.heartbeat` | estados de las 4 dimensiones, `uptime_s`, `config_version`, `outbox_backlog` | edge | Derivado |

Reglas del contrato:

- `connectivity.cellular_lost` exige `link: "cellular"` y `connectivity.gnss_lost` exige `link: "gnss"`.
- `incident.kind` es una lista cerrada (`panic`, `unauthorized_entry`, `tamper`, `power_cut`), sin comodín "other".
- En `incident.action`, un conductor solo puede `acknowledge` o `request_recovery`. `close` exige `actor_kind: operator` y `channel: remote_signed` (ADR-0010 regla 5).
- `driver_ref` y `operator_ref` son seudónimos con prefijo (`drv-`, `opr-`) y 32 hex.

**Regla de despliegue:** agregar un tipo, un campo o un valor de enum es un cambio menor (1.x → 1.x+1). El receptor se actualiza antes que los emisores (ADR-0008).

## 3. Persistencia y sincronización

1. El adaptador valida el evento, lo escribe en el inbox y responde ACK a la fuente **solo después del commit**. El recibo tiene uno de cinco estados (ADR-0012), y la fuente actúa así:

   | Estado | ¿Es ACK? | Qué hace la fuente |
   |---|---|---|
   | `accepted` | Sí | Lo descarta: quedó en el inbox con commit. |
   | `duplicate` | Sí | Lo descarta: ya estaba (guardado, agregado o un latido compactado). |
   | `aggregated` | Sí | Lo descarta: quedó contado en la ventana de su inundación, sin fila propia, y llega al journal dentro del resumen (`payload.aggregate`). |
   | `conflict` | Sí, sin reintento | Lo descarta: reusa un `event_id` o una secuencia, o trae un `payload.aggregate` que solo el store emite. Queda como anomalía o en su contador. |
   | `refused` | **No** | Lo conserva y lo vuelve a ofrecer más tarde con la misma secuencia: no hubo espacio para su clase. `next_sequence` no avanza. |

2. En una sola transacción: append al journal, actualización de proyecciones y escritura en el outbox (tabla `outbox`, migración 7 del store, desde el Sprint 4: una entrada `pending` por fila del journal; estados `pending`, `synced`, `held_invalid` y `held_version`).
3. El cliente de sincronización envía lotes desde el outbox con backoff exponencial con jitter y cola acotada.
4. La nube acepta `event_id` de forma idempotente y responde un ACK por evento, en el orden del lote: `{"acks": [{"event_id", "status", "code"?, "reason"?}]}`. `status` es `accepted`, `duplicate` o `rejected`; un `rejected` trae `code` (`invalid` o `unsupported_version`) y un `reason` corto (por ejemplo `event_id_reused`, `missing_source`, `contract`). Un ACK que nombra un evento que no se envió, uno repetido, un estado o código desconocido, o un evento sin ACK no marcan nada: el cliente lo cuenta como error de protocolo y espera con backoff.
5. El edge marca el ACK en una transacción. `accepted` y `duplicate` cuentan como sincronizado. `rejected` trae un código: `unsupported_version` deja el evento en el outbox y se reintenta cuando la nube anuncia esa versión en `/config` (no se pierde); `invalid` se registra, se reporta en la salud del dispositivo y queda retenido para revisión humana, nunca se borra ni se reintenta en bucle. Excepción: un derivado rechazado `missing_source` cuya fuente quedó `held_version` sigue `pending`, y ningún derivado que cite una fuente `held_version` sale hasta que esa fuente se suelta (ADV-0013-02). Una fila del journal que no pasa su huella o su contrato nunca sale: queda `held_invalid` con motivo `journal_corrupted` (todas las dañadas de la ventana a la vez) y el resto sigue en el próximo intento, sin que eso cuente como falla para el backoff (ADV-0013-03, V2-0013-01); la llamada es `JournalRowsHeld`, un `JournalCorrupted` que solo se usa cuando de verdad cambió alguna fila a retenida (V4-0013-02): cualquier otro error del store espera con backoff (V3-0013-02). Un `raw` que no es BLOB cuenta como fila dañada (V3-0013-03). Solo un `pending` pasa a `synced` (ADV-0013-04).
   El cliente nunca espera más que `max_backoff_s` aunque el reloj se corrija hacia atrás (ADV-0013-05); una ruta frenada por la lista negativa vuelve como resultado `route_denied` con la espera máxima, sin excepción (ADV-0013-57); el puerto de salida nunca sigue redirecciones (ADV-0013-56).
   Un P0 que recibió `conflict` también sale a la nube (ADV-0013-01/-54, decisión de ian del 2026-12-03): queda `pending` en la tabla `outbox_marks` (migración 7) en la misma transacción que su anomalía, una sola vez aunque se reentregue, y sale antes que las filas del journal del mismo lote, con los mismos estados y ACK. Sale con su `event_id` si ninguna otra fila lo usa; si lo reusa (o ya lo tiene una fila del journal, del inbox u otro P0 en conflicto), sale con `uuid5(NS_CONFLICT_SYNC, "<event_id>:<id de la anomalía>")`, determinista, y el resto del evento queda igual. El reducer del edge cita el P0 con ese mismo `event_id` (`source_event_ids`, `causation_id`), así el incidente y su fuente llegan juntos. Un evento que no es P0 en conflicto nunca sale, ni un derivado del edge en conflicto (el edge lo reescribe con otra secuencia y sale por el journal, V6-0013-01). Otro evento que llega con el `event_id` con que ya sale un P0 en conflicto es `event_id_reused` (V6-0013-02). La migración 7 solo carga los P0 en conflicto que ya había si salen con su propio `event_id` (R29, V6-0013-03).
6. Los eventos no sincronizados no se borran por antigüedad; la política de espacio está en ADR-0012.
7. La evidencia se sube aparte, después de su metadato, con una URL de carga de corta duración y un solo uso.

## 4. API (propuesta para el mock; se ajusta tras la auditoría de TruckBI)

| Método y ruta | Uso |
|---|---|
| `POST /v1/devices/{device_id}/events:batch` | Lote de 1 a 500 eventos en `{"events": [...]}`, cuerpo ≤ 8 MiB; respuesta 200 con un ACK por `event_id`. Errores de lote entero: 400 (sobre mal formado o cantidad fuera de rango), 401 (credencial, idéntico para cualquier falla), 403 (ruta de otro dispositivo o un evento fuera de la credencial, idéntico y sin datos ajenos), 413 (tamaño) y 429 con `Retry-After` (límite por dispositivo). En el mock, hasta el PR C, un `incident.updated` con `status: closed` es `rejected`/`invalid` (`close_not_supported`): el cierre exige la acción firmada del operador (ADR-0010) |
| `GET /v1/devices/{device_id}/config` | `{"config_version", "max_schema_version"}`. El edge usa solo `max_schema_version`, para soltar los eventos retenidos por versión. La configuración firmada llega en el PR C del Sprint 4: el edge rechazará la que viole sus límites duros (ADR-0010 regla 7) |
| `POST /v1/incidents/{incident_id}/evidence:init` | Pide URL de carga de evidencia |
| `GET /v1/vehicles/{vehicle_id}/guardian/status` | Estado actual para el tablero: `connectivity` (según la hora de la nube en que aceptó el último latido: `ONLINE`, `OFFLINE` o `UNKNOWN`), `reported` (lo que dijo el último latido) e `incidents`. La ausencia de latidos solo cambia `connectivity` (INV-02). Hasta el PR C del Sprint 4 lo lee la credencial del dispositivo de ese vehículo; cualquier otro `vehicle_id` es 403 idéntico, exista o no (SPRINT-04-PLAN §7.2) |
| `GET /v1/devices/{device_id}/actions` | Acciones de operador firmadas pendientes (cerrar incidente, abrir ventana de mantenimiento). El edge verifica la firma antes de convertirlas en `incident.action` o `maintenance.window_opened`. Se define con ADR en el Sprint 4 |

Autorización: credencial Ed25519 por dispositivo con cada petición firmada ([ADR-0018](../arquitectura/adr/0018-credencial-de-dispositivo.md), aceptado en el Sprint 4), TLS siempre, protección contra replay por `event_id` y ventana de tiempo, tenant ligado a la credencial. `device_id` de la ruta debe coincidir con el de la credencial.
