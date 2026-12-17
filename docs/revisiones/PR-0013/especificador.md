## Informe del especificador: PR A del Sprint 4

Escribí los tests de especificación del PR A solo a partir de la documentación: CLAUDE.md, METODOLOGIA, QUALITY_GATES, ROADMAP del Sprint 4, SPRINT-04-PLAN §1 a §4, ADR-0018, PROTOCOLO_EVENTOS y los ADR-0004, 0011, 0012 y 0014. Del código existente solo miré la API pública actual del store y de los contratos. No toqué código de producción ni tests existentes, no instalé dependencias y no hice push.

**Commit:** `f7c1013`, en la rama `spec/sprint-04a`, en el worktree `/tmp/claude-0/spec-s4a` (base 5c18516).

### Archivos y número de tests (307 en total)

Los conté con `--collect-only`, poniendo dobles de los módulos que faltan solo en un script del scratchpad. No se hizo commit de ese script.

- **`/tmp/claude-0/spec-s4a/tests/spec/test_outbox_spec.py` (37 tests), §4.2:**
  - migración 7, y el relleno de las entradas a partir de las bases v5 y v6;
  - una entrada por fila del journal; ninguna por el inbox, por duplicados ni por conflictos;
  - el resumen de inundación que emite el store también entra al outbox;
  - `outbox_batch`: orden, `limit=500`, `max_bytes=1 MiB` (un evento que solo no cabe sale solo) y bytes revalidados con su huella (`JournalCorrupted`);
  - `mark_synced` idempotente;
  - `hold` con `invalid`, que nunca se reintenta y guarda el motivo, y con `unsupported_version`;
  - `release_version` con comparación numérica (1.10 > 1.9);
  - `oldest_pending`, persistencia al reabrir y compactación de latidos con su conteo `compacted_unsynced`;
  - L4: kill -9 por temporizador y entre transacciones; después, journal y outbox quedan alineados.
- **`/tmp/claude-0/spec-s4a/tests/spec/test_sync_client_spec.py` (40 tests), §4.3.** Usa un transporte doble escrito en el propio archivo:
  - límites de `SyncPolicy`; un envío por `run_once`; lotes acotados;
  - mapeo de cada ACK; respuesta parcial; ACK de un evento que no iba en el lote; estado de ACK desconocido;
  - 429 con `Retry-After` acotado a 900 s;
  - 5xx, error de red y timeout con jitter completo, comprobado exactamente contra una copia de `random.Random`; tope de 900 s; el backoff vuelve a cero tras un éxito;
  - no envía antes de `next_attempt_at`;
  - 401 y 403: espera ≥ 900 s y `sync_unauthorized`;
  - 400 y 413 no marcan nada;
  - reinicio, y kill -9 entre el envío y `mark_synced` en un proceso hijo: al volver, la nube responde `duplicate` y no hay pérdida ni duplicado.
- **`/tmp/claude-0/spec-s4a/tests/spec/test_cloud_transport_spec.py` (107 tests), §4.4:**
  - `OutboundPort` sobre `httpx.MockTransport`;
  - lista negativa: rechazo antes de abrir conexión, con log WARNING, sin distinguir mayúsculas, también en la query, y aunque la ruta tenga la forma permitida;
  - rutas fuera de la lista permitida;
  - INV-01 b: toda petición que llega al doble de red se revisa;
  - firma de ADR-0018 verificada con la llave pública mediante un oráculo propio; nonce fresco en cada petición; la llave privada nunca viaja;
  - lectura de 200, 429 y errores; `TransportError` ante fallas de red;
  - un 200 malformado nunca confirma nada.
- **`/tmp/claude-0/spec-s4a/tests/spec/test_mock_cloud_spec.py` (120 tests), §4.5 por HTTP con `httpx.ASGITransport`:**
  - 401: cada cabecera que falta; dispositivo desconocido; firma sobre el cuerpo, la ruta y el método; ventana de ±300 s; formatos de timestamp y nonce; nonce repetido; replay exacto; un nonce no se gasta con una firma mala; nonces por dispositivo; la respuesta 401 es idéntica en todos los casos; autentica antes de leer el cuerpo;
  - 403: ruta de otro dispositivo; otro tenant, otro vehículo o dispositivo no autorizado rechaza el lote entero; la respuesta 403 es idéntica y no nombra datos ajenos;
  - límites del cuerpo: 0, 500 y 501 eventos; más de 8 MiB; cuerpo malformado; clave `events` duplicada;
  - validación por evento: contrato, 16 KiB, clave duplicada o NaN dentro de un evento; `unsupported_version`, con comparación numérica de versiones;
  - idempotencia: `duplicate`, `event_id_reused` y `sequence_reused`, persistencia en el store;
  - validaciones de ingest: `causation_id`, `event_id` entre las fuentes, `missing_source` (también entre tenants), `bbox`, INV-02 en `created` y `updated`, `source: simulation` según `GUARDIAN_ENV`;
  - 429 por dispositivo con `Retry-After`; las peticiones no autenticadas no gastan el cupo;
  - hook de fallas, que no se expone por HTTP.
- **`/tmp/claude-0/spec-s4a/tests/spec/test_cloud_properties_spec.py` (3 propiedades, hypothesis):**
  - INV-05 en la nube por HTTP;
  - INV-05 de punta a punta: store, `SyncClient` y la mock-cloud real, con respuestas perdidas, caídas de red, 5xx, caídas del proceso y reinicios;
  - INV-02 en la nube.
- **Soporte:**
  - `/tmp/claude-0/spec-s4a/tests/_support/cloud_spec_kit.py`: firmante y oráculo de ADR-0018, registro sintético, fábrica de eventos con fuentes de producción y cliente ASGI. Las llaves se generan en cada corrida.
  - `/tmp/claude-0/spec-s4a/tests/spec/fixtures/store_v6/` (`journal.db`, `.writer`, `regenerate.py`): base sintética de la versión 6, generada con el código de 5c18516. Se agregó con `git add -f` porque `*.db` está en `.gitignore`, como la v5.

### Ambigüedades (cada una está anotada también en el test; las decide ian)

- **S4A-01, forma del ACK.** Plan §4.5 dice `{"event_id","status","reason"?}`, pero también "rejected con invalid, reason: event_id_reused", y PROTOCOLO §3.5 dice que `rejected` trae un código. Asumí un campo `code` (`invalid` o `unsupported_version`) más `reason` como detalle; en Python, `Ack(event_id, status, code, reason)`.
- **S4A-02.** `OutboxItem(position, event_id: UUID, raw: bytes)`.
- **S4A-03.** `hold(..., code)` con texto; otro código da `ValueError`.
- **S4A-04.** `release_version("1.N")`, y la versión que anuncia la nube, se comparan como número por la parte menor.
- **S4A-05.** `OutboxState` tiene `oldest_pending` y `compacted_unsynced`. Compactar un latido ya sincronizado borra su entrada, así que también baja `synced`.
- **S4A-06.** `max_bytes` se mide como la suma de los bytes guardados; los tests dejan margen para el sobre del lote.
- **S4A-07.** Backoff: n = fallas consecutivas − 1, así que la primera falla espera U(0, 1).
- **S4A-08.** Límites duros de `SyncPolicy`: `ValueError` para `batch_limit` fuera de [1, 500], `max_batch_bytes` fuera de [1, 1 MiB], `base_backoff_s` ≤ 0, `max_backoff_s` > 900 o menor que el base.
- **S4A-09.** `SyncResult(sent, acks, next_attempt_at, sync_unauthorized, protocol_error)`; la salud se informa en el resultado.
- **S4A-10.** Transporte: `send_batch(Sequence[bytes]) -> BatchResponse(status, acks, retry_after_s)` y `TransportError`, todo en `guardian_adapters.cloud`. Va ahí por las capas: edge > adapters.
- **S4A-11.** `run_once` respeta su propio `next_attempt_at`. Tras un éxito con pendientes, `next_attempt_at ≤ now`. 401 y 403 esperan ≥ 900 s; 400 y 413 esperan algo (> now).
- **S4A-12.** No confirman nada: un ACK de un evento fuera del lote, un estado o código desconocido, ni los ACK dentro de una respuesta que no sea 200. Los tres primeros casos cuentan como `protocol_error`.
- **S4A-13.** `OutboundPort(httpx.Client).request(method, url, *, headers, content)`, con `RouteDenied` y log WARNING. No se restringe el host.
- **S4A-14.** `DeviceCredential(device_id, private_key)`, con la llave privada en 32 bytes crudos.
- **S4A-15.** La lista negativa busca subcadenas en toda la ruta, así que un `device_id` legítimo como `sim-block-01` o `sim-clock-01` (contiene `lock`) nunca podría sincronizar. El test exige el rechazo. ian debería decidir si el aprovisionamiento prohíbe esos ids.
- **S4A-16.** Un 200 malformado da `TransportError` o una respuesta sin ACK.
- **S4A-17.** La lista negativa no distingue mayúsculas e incluye la query.
- **S4A-18.** "413 o 400": asumí 400 para la cantidad de eventos y para una clave duplicada en el sobre, y 413 para más de 8 MiB.
- **S4A-19.** La frontera JSON se aplica por evento: una clave duplicada o un NaN dentro de un evento rechaza solo ese evento.
- **S4A-20.** `create_app(max_schema_version="1.2")` por defecto.
- **S4A-21.** Las fuentes se buscan solo en el tenant de la credencial.
- **S4A-22.** El token bucket cuenta solo peticiones autenticadas.
- **S4A-23.** `fault_hook(device_id) -> int | None` como parámetro de `create_app`.
- **S4A-24.** Paquete `guardian_mock_cloud` con:
  - `create_app(*, registry, store, clock, max_schema_version, rate_capacity, rate_refill_per_s, fault_hook)`;
  - `DeviceRecord(device_id, tenant_id, vehicle_id, public_key, authorized_device_ids)`;
  - `CloudStore.open/close/events/anomalies`.
- **S4A-25.** `GUARDIAN_ENV` se lee al crear la app o después, y solo vale exactamente `simulation`.
- **S4A-26.** "Más el propio lote" significa solo lo anterior en el orden del lote. Una fuente rechazada no existe para la nube.
- **S4A-27 (proceso).** El kit vive en `tests/_support/`, no en `tests/spec/`. Con `--import-mode=importlib` los módulos de test no pueden importarse entre sí, y el `conftest.py` de `tests/spec/` es de sprints anteriores y no se toca. También agregué la base v6.
- **S4A-28 (seguridad).** El `event_id` es clave de deduplicación global, así que si otro tenant envía un `event_id` que ya existe, la respuesta `event_id_reused` revela que existe. No lo afirmé en los tests.
- **S4A-29.** "Sin mirar el cuerpo antes de autenticar" choca con que la firma cubre el hash del cuerpo. Lo interpreté como hashear el cuerpo pero no interpretarlo: un JSON inválido con firma mala da 401.
- **S4A-30.** INV-01 b "en todos los escenarios" no se puede verificar todavía: el bucle de producción, que une ingesta y sincronización, está fuera del PR A. Hoy se cubre con el doble de red y queda pendiente para ese PR.
- **S4A-31.** Compactar latidos sin sincronizar se permite (riesgo de §2 del plan). El test solo exige que se cuenten.

### Comandos y resultados reales

- **Antes de cada `uv`:** `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- **`uv run ruff format` y `uv run ruff check`** sobre los 7 archivos Python: "All checks passed!". Para cumplir con ruff agregué `noqa` en S311 (rng determinista), PLR0917 y PLR0915.
- **`uv run pytest` sobre los 5 specs nuevos:**
  - 4 archivos dan error de colección por `ModuleNotFoundError`: `httpx` y `cryptography` no están instalados, como se esperaba.
  - `test_outbox_spec.py`: 36 fallan y 1 pasa (la sanidad de la base v6). Fallan por `LATEST_VERSION != 7` y por `AttributeError: outbox_batch, mark_synced, outbox_state, hold`, como se esperaba.
- **Verificaciones de supuestos con el código actual**, en un script del scratchpad:
  - un incidente con 100 fuentes mide 4431 B, así que 500 pasan de 1 MiB;
  - `compact_heartbeats()` devuelve 4 en el caso del test;
  - el store acepta `schema_version "1.10"`.

### Riesgos que quedan

- No pude ejecutar los specs que dependen de `httpx` y `cryptography`. Los errores de lógica en esos tests solo saldrán cuando exista la implementación; el autor debe reportarlos y no cambiarlos.
- Muchos nombres de la API los elegí yo (S4A-01 a S4A-24). Si ian decide otros, hay que actualizar los specs.
- Los kill -9 por temporizador no son deterministas en el punto de corte, pero el invariante que verifican vale en cualquier punto.
- Las dependencias nuevas siguen pendientes de G16 y G17.

**Siguiente tarea:** que ian revise y decida las ambigüedades S4A, y que el autor implemente el PR A contra estos tests.
