# Protocolo de eventos v1

Fuente de verdad: [`packages/contracts/schemas/guardian-event.v1.schema.json`](../../packages/contracts/schemas/guardian-event.v1.schema.json). Si este documento y el schema difieren, manda el schema y se corrige este documento.

## 1. Sobre del evento

| Campo | Tipo | Obligatorio | Regla |
|---|---|---|---|
| `schema_version` | `"1.x"` | Sí | Ver ADR-0008 |
| `event_id` | UUID | Sí | Clave de deduplicación global |
| `tenant_id` | id | Sí | Informativo. El servidor usa el tenant de la credencial del dispositivo y rechaza el lote si no coincide |
| `device_id` | id | Sí | Debe coincidir con el dispositivo autenticado |
| `vehicle_id` | id | Sí | |
| `boot_id` | UUID | Sí | Cambia en cada arranque (ADR-0011) |
| `sequence` | entero ≥ 0 | Sí | Monótono por dispositivo, persistido (ADR-0011) |
| `occurred_at` | UTC con `Z` | Sí | Mejor estimación; no sirve para ordenar |
| `clock_uncertainty_ms` | entero ≥ 0 | Sí | Incertidumbre explícita del reloj |
| `event_type` | enum | Sí | Lista cerrada (sección 2) |
| `source` | enum | Sí | `simulation`, `teltonika`, `sensor_board`, `camera`, `edge` |
| `payload` | objeto | Sí | Tipado por `event_type`, sin campos extra |
| `correlation_id` | UUID o null | No | Agrupa eventos de un incidente |
| `causation_id` | UUID o null | No | Evento que causó este (eventos derivados) |

Formato de `id`: `^[a-z0-9][a-z0-9-]{0,62}$`. Tamaño máximo de un evento serializado: 16 KiB (se valida en el adaptador de entrada; JSON Schema no puede expresarlo).

**Nunca** se incluye en un evento: PIN, UID crudo de NFC, datos biométricos, nombre o documento del conductor (INV-07). Los payloads tienen `additionalProperties: false` para que un campo así no pase la validación.

## 2. Tipos de evento

| Tipo | Payload | Origen típico |
|---|---|---|
| `door.opened`, `door.closed` | `door`, `sensor_id` | sensor_board, simulation |
| `identity.authenticated` | `driver_ref` (seudónimo), `method`, `session_id` | edge |
| `identity.failed` | `method`, `reason`, `attempt_count` | edge |
| `panic.pressed` | `input_id`, `mode` | sensor_board |
| `tamper.detected` | `sensor_id`, `kind` | sensor_board, camera |
| `power.main_lost`, `power.main_restored`, `power.low_battery` | `main_voltage_mv`, `backup_soc_pct` | sensor_board, teltonika |
| `connectivity.cellular_lost`, `connectivity.gnss_lost`, `connectivity.restored` | `link`, `signal_dbm` | edge, teltonika |
| `motion.changed` | `moving`, `speed_kph` | teltonika, edge |
| `ignition.changed` | `ignition_on` | teltonika |
| `device.sensor_fault` | `sensor_id`, `fault` | edge |
| `camera.person_detected` | `camera_id`, `confidence`, `bbox`, `model_id` | camera |
| `incident.created`, `incident.updated` | `incident_id`, `kind`, `severity`, `status`, `security_state`, `rule_id`, `rule_version`, `source_event_ids` (≥ 1) | edge |
| `evidence.ready` | `incident_id`, `evidence_id`, `media_type`, `size_bytes`, `sha256`, `encrypted: true`, `key_ref` | edge |
| `device.heartbeat` | estados de las 4 dimensiones, `uptime_s`, `config_version`, `outbox_backlog` | edge |

`connectivity.cellular_lost` exige `link: "cellular"` y `connectivity.gnss_lost` exige `link: "gnss"`.

Agregar un tipo de evento es un cambio menor (1.x → 1.x+1). **Regla de despliegue:** el receptor (nube) se actualiza antes que los emisores (edge), porque un receptor con la lista vieja rechaza tipos que no conoce.

## 3. Persistencia y sincronización

1. El adaptador valida el evento, lo escribe en el inbox y responde ACK a la fuente **solo después del commit**.
2. En una sola transacción: append al journal, actualización de proyecciones y escritura en el outbox.
3. El cliente de sincronización envía lotes desde el outbox con backoff exponencial con jitter y cola acotada.
4. La nube acepta `event_id` de forma idempotente y responde un ACK por evento (`accepted`, `duplicate`, `rejected` con razón).
5. El edge marca el ACK en una transacción. `accepted` y `duplicate` cuentan como sincronizado; `rejected` se registra y se reporta en salud del dispositivo, nunca se reintenta en bucle infinito.
6. Los eventos no sincronizados no se borran por antigüedad; la política de espacio está en ADR-0012.
7. La evidencia se sube aparte, después de su metadato, con una URL de carga de corta duración y un solo uso.

## 4. API (propuesta para el mock; se ajusta tras la auditoría de TruckBI)

| Método y ruta | Uso |
|---|---|
| `POST /v1/devices/{device_id}/events:batch` | Lote de hasta 500 eventos; respuesta con ACK por `event_id` |
| `GET /v1/devices/{device_id}/config` | Configuración versionada del dispositivo |
| `POST /v1/incidents/{incident_id}/evidence:init` | Pide URL de carga de evidencia |
| `GET /v1/vehicles/{vehicle_id}/guardian/status` | Estado actual para el tablero |

Autorización: credencial por dispositivo (mTLS o token firmado por dispositivo, se decide en S4 con ADR), TLS siempre, protección contra replay por `event_id` y ventana de tiempo, tenant ligado a la credencial. `device_id` de la ruta debe coincidir con el de la credencial.
