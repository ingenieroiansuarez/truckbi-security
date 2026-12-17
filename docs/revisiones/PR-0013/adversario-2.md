## Informe del adversario C/E/G del PR #13 (feat/sprint-04-outbox-sync)

Rama `adv/0013-ceg`, commit **af6be09**. No hice push. El archivo nuevo es `/home/claude/truckbi-security/.claude/worktrees/agent-ab8f3a0f181980ed2/tests/adversarial/test_adv_0013_ceg.py`, con 15 casos `xfail(strict=True)`.

- `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_adv_0013_ceg.py` da **15 xfailed**.
- Con `--runxfail` los 15 fallan con la aserción esperada.
- ruff check y ruff format pasan.
- mypy solo da `import-not-found` de `_support.*`. Es el mismo error que ya da `test_adv_0011_cefg.py` y viene del entorno.

## Hallazgos

**ADV-0013-50: Alta · C, G · CONFIRMADO**
- **Ubicación:** `tests/invariants/test_inv01_no_actuation.py`.
- **Reproducción:** `uv run pytest -q --no-cov -p no:cacheprovider tests/invariants` da 3 failed y 119 passed. Fallan:
  - `test_no_actuation_identifiers_in_code`
  - `test_file_capable_modules_only_where_allowed`
  - `test_production_code_only_uses_allowed_capabilities`, con 23 infractores, el primero `sync.py:11: random`.
- **Impacto:** con el código del PR, el gate de INV-01 (a) está en rojo. `propuesta-inv01.md` lo declara, pero sin aplicar. Hoy nada impide de forma automática que `httpx`, `os` o `fastapi` aparezcan en otro módulo.
- **Corrección:** que ian decida sobre la propuesta antes de fusionar. El PR no se puede declarar verde así.

**ADV-0013-51: Alta · C (INV-02 en la nube) · CONFIRMADO**
- **Ubicación:** `_ingest.py`, `_WEAK_SOURCES`.
- **Causa:** el chequeo es una lista negativa de solo 4 tipos. METODOLOGIA §9 INV-02 dice: "Solo cuenta como 'otra evidencia' la de la lista cerrada de ADR-0010 (regla 2)". ADR-0010 regla 2 excluye "`device.sensor_fault` con falla `missing` y cualquier evento que sea consecuencia de la propia pérdida de enlace".
- **Reproducción:** `test_incident_backed_only_by_signal_loss_consequences_is_rejected`, 4 casos. La nube acepta un incidente (ALERT, `unauthorized_entry`) cuyas fuentes son solo:
  - `[sensor_fault missing]`
  - `[cellular_lost, sensor_fault missing]`
  - `[cellular_lost, clock.tick]`
  - `[cellular_lost, security.state_changed de conectividad]`
- **Corrección:** exigir al menos una fuente de la lista cerrada de ADR-0010 (o de los tipos fuente propios de cada `kind`), en vez de excluir unos pocos tipos.

**ADV-0013-52: Alta · C, G · CONFIRMADO**
- **Ubicación:** `_ingest._check_rules`. Solo valida `incident.*`.
- **Causa:** INV-02 incluye ALERT: "nunca produce `ALERT`, `INCIDENT` … ni en el edge ni en la nube".
- **Reproducción:**
  - `test_security_escalation_caused_only_by_signal_loss_is_rejected[ALERT|INCIDENT]`: un `security.state_changed` a ALERT o INCIDENT con `cause_event_ids=[cellular_lost]` queda `accepted`.
  - `test_state_change_with_unknown_causes_is_rejected`: con causas que no existen también queda `accepted`, así que la traza se rompe en la nube (INV-03).
- **Corrección:** aplicar a `cause_event_ids` de `security.state_changed` la misma existencia y la misma regla INV-02.

**ADV-0013-53: Media · C (ADR-0010 regla 5, INV-06) · CONFIRMADO**
- **Ubicación:** `_ingest._check_incident`.
- **Causa:** solo rechaza `status: closed`. El primer paso del cierre del operador (R-007, `status: recovery` y `security_state: RECOVERY`) se acepta igual cuando viene:
  - por `rule_id`, sin ninguna acción;
  - con un `action_event_id` que no existe.
- **Reproducción:** `test_incident_moved_to_recovery_without_verified_operator_action_is_rejected[rule|unknown_action]`.
- **Impacto:** la nube registra un incidente "en recuperación" sin acción humana. Esto contradice "Ninguna decisión que cierre o suprima un incidente puede tomarse sin esa acción humana".
- **Corrección:** tratar `recovery` igual que `closed` (`close_not_supported`) hasta el PR C.

**ADV-0013-54: Alta · C (objetivo del sprint, INV-02, INV-03) · CONFIRMADO**
- **Ubicación:** la unión entre los conflictos P0 del store (S3B-17), el outbox y `_ingest`.
- **Causa:** un `panic.pressed` que reusa el `event_id` de una fila ya reducida queda en anomalías. Nunca entra al journal ni al outbox, aunque sus derivados sí entran, y esos derivados citan ese `event_id`. En la nube, ese id apunta al otro evento.
- **Reproducción, caso 1:** `test_panic_incident_in_conflict_reaches_the_cloud`. Con un `connectivity.gnss_lost` previo:
  - el edge queda en INCIDENT;
  - el `incident.created` de pánico recibe `rejected/inv02_weak_sources` y se retiene `held_invalid` para siempre (resultado: `OutboxState(... held_invalid=1)`);
  - la nube sí guarda el `security.state_changed` NORMAL→INCIDENT con causa `gnss_lost`. La nube termina con un INCIDENT causado solo por señal y sin incidente.
- **Reproducción, caso 2:** `test_panic_in_conflict_is_traceable_in_the_cloud`. Con un `door.closed` previo, la nube tiene un incidente `kind: panic` cuya única fuente es `door.closed`, y el pánico nunca llega.
- **Impacto:** el operador no ve el incidente de pánico, o lo ve con una traza falsa.
- **Corrección:** sincronizar también los P0 en conflicto, con un id propio o un tipo de evidencia, y que los derivados del conflicto citen algo que la nube pueda resolver.

**ADV-0013-55: Media · C, E · CONFIRMADO en el comportamiento, PLAUSIBLE en la explotación**
- **Ubicación:** `Batch.find` filtra por tenant, no por vehículo.
- **Reproducción:** `test_incident_sources_must_belong_to_the_same_vehicle`. Un incidente del vehículo 01 con fuentes `[su cellular_lost, door.opened del vehículo 03]` queda `accepted` y pasa INV-02. ADR-0010 pide "evidencia independiente" del vehículo.
- **Impacto:** explotarlo requiere conocer un `event_id` de otro vehículo. Los derivados son uuid5 deterministas a partir de la causa.
- **Corrección:** buscar las fuentes también por `vehicle_id` de la credencial.

**ADV-0013-56: Media · C (INV-01 c), E · CONFIRMADO**
- **Ubicación:** `cloud.OutboundPort`.
- **Causa:** el puerto acepta cualquier `httpx.Client` y valida solo la primera URL. No controla ni `follow_redirects` ni el host.
- **Reproducción:** `test_outbound_port_never_follows_a_redirect_to_a_denied_route`. Con `follow_redirects=True` y una 307, salen `['POST /v1/devices/sim-edge-01/events:batch', 'POST /v1/vehicles/v1/immobilize']`.
- **Impacto:** "antes de abrir conexión" deja de valer. Hoy no hay cableado de producción, así que el impacto es futuro.
- **Corrección:** que el puerto cree su propio cliente o fuerce `follow_redirects=False`, que trate un 3xx como error, y que tenga una lista permitida de hosts.

**ADV-0013-57: Baja · C, E · CONFIRMADO**
- **Ubicación:** `SyncClient.run_once`. Captura `TransportError` pero no `RouteDenied`.
- **Reproducción:** `test_sync_client_reports_a_denied_route_instead_of_raising`, con `xfail raises=RouteDenied`. Con un `device_id` válido como `sim-clock-01` (el caso de R27), `run_once` lanza la excepción. No fija `next_attempt_at` ni marca la salud.
- **Impacto:** si quien llama reintenta, lo hace en bucle cerrado. R27 solo dice "WARNING y pending".
- **Corrección:** mapear `RouteDenied` a un resultado con `max_backoff` y un indicador en la salud.

**ADV-0013-58: Baja · G, E · CONFIRMADO**
- **Ubicación:** `_ingest.authorize`. Lee el evento en modo permisivo, donde gana la última clave.
- **Reproducción:** `test_event_naming_a_foreign_tenant_in_a_duplicate_key_rejects_the_batch`. Un evento con `"tenant_id":"sim-tenant-b","tenant_id":"sim-tenant"` no da 403 de lote entero. Da 200 con `rejected/contract`, y ADR-0018 pide 403 si un evento "no cumple".
- **Impacto:** no se escribe nada ajeno. Solo es una divergencia de contrato.
- **Corrección:** autorizar sobre una lectura estricta, o rechazar con 403 cualquier clave de identidad duplicada.

## Lo que intenté y no encontró problema
- **Firma (ADR-0018):**
  - el orden existe → ventana → firma → nonce se cumple, y el nonce se gasta solo tras una firma válida;
  - las firmas base64url no canónicas no permiten un replay, porque el nonce se gasta igual;
  - la ventana de ±300 s con caducidad en at+600 no abre un replay;
  - la query no se firma, pero el cliente nunca la envía y el puerto la deniega.
- **Cruce de tenants:** la idempotencia por (tenant, event_id) no filtra eventos de otro tenant. La ruta de otro dispositivo da 403.
- **INV-05:** un duplicado canónico da `duplicate`, un `event_id_reused` se rechaza sin reemplazar lo guardado, y los ACK repetidos o ajenos no marcan nada en el edge.
- **Sobre del lote:** una clave `events` repetida, más de 500 eventos o 0 eventos dan 400. El 413 llega antes de leer el cuerpo.
- **Outbox:** la entrada se crea en la misma transacción que `_move_inbox`. Solo la compactación borra filas, y también quita su entrada del outbox. `UNIQUE(event_id)` no puede chocar porque el journal ya es único.
- **Lista negativa:** la doble codificación no pasa, porque la lista permitida exige `[a-z0-9-]` en la ruta cruda.

## Lo que no revisé
- El cableado de producción del puerto y del cliente: no existe en este PR, va en un PR propio.
- L4 (kill -9) entre el envío y `mark_synced`, y la carga P3: no los volví a correr.
- El resto de la suite y la cobertura y mutación: no corrí la suite completa.
- La deriva de reloj del edge contra la ventana de 300 s: va en el Sprint 8.
- TLS: el mock no lo tiene.