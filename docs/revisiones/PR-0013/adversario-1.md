# Adversario 1 del PR #13 (enfoques A, B, D y F)

Informe literal, sin editar.

# Revisión adversarial del PR #13 (feat/sprint-04-outbox-sync), enfoques A, B, D y F

- **Rama:** `adv/0013-abdf`, creada desde FETCH_HEAD `3c76397`. El diff revisado es `d1630dd...HEAD`.
- **Commit de los tests:** `cf3f084`, sin push.
- **Archivo:** `/home/claude/truckbi-security/.claude/worktrees/agent-a65a2063548a827fd/tests/adversarial/test_adv_0013_abdf.py`. Son 6 tests, todos `xfail(strict=True)`.

**Comandos y resultados:**
- `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_adv_0013_abdf.py` → `6 xfailed`.
- Con `--runxfail`, los 6 fallan en la aserción esperada.
- `ruff check` y `ruff format` dejan el archivo limpio.

No toqué código de producción.

## Hallazgos

### ADV-0013-01: el incidente de un pánico en conflicto nunca llega a la nube
- **Severidad:** Alta. **Enfoque:** A y D. **Veredicto:** CONFIRMADO.
- **Ubicación:** `_outbox.py` (solo encola filas del journal), `apps/edge/src/guardian_edge/projection.py` (`_conflict_input`) y `guardian_mock_cloud/_ingest.py::_check_incident`.
- **Qué pasa:**
  1. Un `panic.pressed` que reusa una secuencia recibe `CONFLICT`.
  2. Queda en `anomalies`, no en el journal.
  3. Aun así el reducer lo aplica como pánico (decisión de ian del 2026-11-17) y escribe `incident.created` con `source_event_ids=[<id del pánico>]`.
  4. Esa fuente nunca entra al outbox. La nube responde `rejected/invalid` (`missing_source`) y el incidente queda `held_invalid` para siempre. La anomalía misma tampoco se sube.
- **Contradicción en el texto:** SPRINT-04-PLAN §4.5 dice "El edge sube en orden de journal, así que no pasa con un edge correcto". También choca con el objetivo del sprint: "los incidentes llegan a la nube una y solo una vez".
- **Reproducción:** `test_adv_0013_01_conflict_panic_incident_reaches_the_cloud`. Usa uvicorn real y `HttpCloudTransport` firmado. Con `--runxfail` falla con `AssertionError: [('missing_source',)]`, `held_invalid=1`.
- **Impacto:** el incidente de pánico (severidad critical) no llega nunca a la nube. Ningún reintento lo recupera.
- **Corrección propuesta:** sincronizar también el P0 en conflicto que el reducer usa como fuente, o que la nube acepte fuentes declaradas como anomalía. Hay que documentarlo en PROTOCOLO §1 y §3.

### ADV-0013-02: una fuente `held_version` deja a su incidente `held_invalid` para siempre
- **Severidad:** Media. **Enfoque:** A y D. **Veredicto:** CONFIRMADO.
- **Ubicación:** `_outbox.release_version` y el orden de `pending_rows`; `_ingest._check_incident`.
- **Qué pasa:**
  1. El edge acepta un evento fuente 1.3 (comprobado con `validate_event`) y deriva incidentes en 1.2 (`EDGE_SCHEMA_VERSION`).
  2. La nube anuncia 1.2: la fuente queda `held_version` y el incidente sale igual, porque el outbox salta lo retenido.
  3. La nube responde `missing_source` y el incidente pasa a `held_invalid`, que nunca se reintenta.
  4. Después de `release_version("1.3")` la fuente sube, pero el incidente sigue perdido.
- **Contradicción en el texto:** PROTOCOLO §3.5 y ADR-0008 dicen que con `unsupported_version` el evento "no se pierde", pero aquí se pierden sus derivados.
- **Reproducción:** `test_adv_0013_02_held_version_source_does_not_lose_its_incident`. En la nube solo queda la puerta (`0xd1`).
- **Corrección propuesta:** no enviar un evento mientras una de sus fuentes siga `held_version`. Otra opción es que la nube devuelva `missing_source` como reintentable y no como `invalid`.

### ADV-0013-03: una fila dañada del journal bloquea todo el outbox
- **Severidad:** Media. **Enfoque:** D. **Veredicto:** CONFIRMADO. Es una decisión de diseño que ian tiene que aceptar o corregir.
- **Ubicación:** `sqlite_store.outbox_batch` (`_decode` lanza `JournalCorrupted`) y `SyncClient.run_once`, que no la captura.
- **Qué pasa:**
  1. Una sola huella alterada en una fila hace fallar cada `outbox_batch`.
  2. Fallan también los eventos válidos anteriores y posteriores, incluido un `panic.pressed`.
  3. No hay estado retenido para la fila dañada ni señal en la salud del dispositivo, solo una excepción.
- **Contraste:** la compactación sí salta las filas ilegibles ("lo verá el replay").
- **Reproducción:** `test_adv_0013_03_one_corrupt_row_does_not_block_the_outbox`.
- **Corrección propuesta:** retener la fila dañada con un estado propio, reportarla en la salud y seguir con las demás.

### ADV-0013-04: `mark_synced` saca un `held_invalid` de la revisión humana
- **Severidad:** Baja. **Enfoque:** A y F. **Veredicto:** CONFIRMADO.
- **Ubicación:** en `_outbox._SQL_MARK_SYNCED`, la condición `state != 'synced'` también pasa `held_invalid` y `held_version` a `synced`.
- **Contradicción en el texto:** el plan §4.2 dice que `held_invalid` "nunca se reintenta… queda para revisión humana".
- **Cómo se llega:** con un ACK tardío o con dos instancias del cliente.
- **Reproducción:** `test_adv_0013_04_mark_synced_does_not_clear_held_invalid`.
- **Corrección propuesta:** usar `WHERE state = 'pending'`.

### ADV-0013-05: si el reloj se corrige hacia atrás, la sincronización se detiene por años
- **Severidad:** Media. **Enfoque:** A y F. **Veredicto:** CONFIRMADO.
- **Ubicación:** `sync.py`, en `run_once` (`if self._next is not None and now < self._next`).
- **Qué pasa:**
  1. Un RTC adelantado al arrancar, que es justo el caso de "reloj desfasado" de ADR-0018, provoca un 401.
  2. `next_attempt_at` queda en 2030 + 900 s.
  3. Cuando el GNSS o el NTP corrige el reloj a 2026, `now < _next` y el cliente no vuelve a enviar hasta 2030 o hasta un reinicio.
- **Contradicción en el texto:** el plan §4.3 dice que no reintenta "hasta `max_backoff_s`", no hasta una fecha absoluta.
- **Reproducción:** `test_adv_0013_05_clock_correction_does_not_stall_sync` (`cloud.calls == 1`).
- **Corrección propuesta:** acotar la espera, por ejemplo con `now < _next and _next - now <= max_backoff_s`, o usar un reloj monotónico.

### ADV-0013-06: un latido compactado mientras su lote estaba en vuelo cuenta como "compactado sin sincronizar"
- **Severidad:** Baja. **Enfoque:** F. **Veredicto:** CONFIRMADO.
- **Ubicación:** `_outbox.drop` y la secuencia `outbox_batch` → `compact_heartbeats` → `mark_synced`.
- **Qué pasa:** `compacted_unsynced` queda en 4 aunque la nube aceptó los 4 latidos. La salud reporta una pérdida que no ocurrió, y el `mark_synced` posterior no hace nada.
- **Reproducción:** `test_adv_0013_06_in_flight_heartbeat_compaction_is_not_counted_as_lost`.
- **Corrección propuesta:** documentarlo como una cota superior, o evitar que la compactación borre filas que están en vuelo.

### Hallazgos sin test
- **ADV-0013-07 (Baja, B, contradicción documental, CONFIRMADO):**
  - ADR-0012, línea 50: "La nube anuncia la versión 1.1 en el Sprint 4".
  - `create_app(max_schema_version="1.2")` y el edge deriva en 1.2 (`projection.py:79`).
  - Si la nube anunciara 1.1, como dice el ADR, todos los incidentes quedarían `held_version`, y en el PR A nadie llama a `release_version`.
- **ADV-0013-08 (Baja, B, PLAUSIBLE):** la carga P3 (`tests/load/test_sync_backlog_load.py`) tiene tres límites:
  - desactiva el límite de tasa de la nube (`rate_capacity=1_000_000`), así que no mide el drenaje con el límite por defecto (60 de capacidad y 1/s);
  - no incluye incidentes ni compactación, así que no cubre ADV-01, -02 ni -06;
  - su bucle llama a `run_once` sin respetar `next_attempt_at`.
- **ADV-0013-09 (Baja, F y seguridad, PLAUSIBLE):**
  - La idempotencia de la nube va por `(tenant_id, event_id)`, no por vehículo.
  - Los `event_id` derivados son `uuid5(NS_DERIVED, f"{cause}:{i}")`, con un namespace público.
  - Así, un edge comprometido del mismo tenant que conozca el `event_id` causa podría ocupar de antemano el ID de un incidente de otro vehículo. Ese incidente recibiría `event_id_reused` y quedaría `held_invalid`.
  - Hace falta filtrar el ID causa, así que no lo reproduje.

## Lo que intenté y no encontró problema
- **Reúso de `position`:** el journal es `AUTOINCREMENT`, así que `enqueue_last` con `last_insert_rowid()` no choca.
- **Inserciones en el journal:** la única es `_SQL_MOVE_TO_JOURNAL`, que siempre encola en la misma transacción.
- **Borrados del journal:** el único es la compactación de latidos, que siempre hace `drop`.
- **`outbox_batch`:**
  - respeta los límites de bytes y cantidad;
  - un evento demasiado grande sale solo;
  - un `event_id` que no coincide es `JournalCorrupted`.
- **`SyncClient._apply`:** maneja bien los ACK repetidos, ajenos al lote, de estado desconocido, `rejected` sin código y los incompletos (error de protocolo con backoff). El 429 está acotado a `max_backoff_s`; `Retry-After: 0` está documentado como decisión del autor.
- **Autenticación de la nube mock:**
  - firma, ventana de ±300 s, nonce de un solo uso que vence en `at + 600 s`;
  - el replay fuera de la ventana se rechaza;
  - el 401 es idéntico para cualquier falla.
- **Límites del cuerpo:** el tope de 8 MiB funciona también con un `content-length` falso o con chunked.
- **Autorización por evento:** la lectura permisiva contra la estricta, con claves duplicadas, valores que no son texto o un evento que no es objeto, termina siempre en 403 o en `invalid`.
- **Sin rutas a actuadores:** `OutboundPort` revisa la lista negativa sobre la ruta cruda y la decodificada, y rechaza cualquier query.
- **Cruce de tenant por idempotencia:** no hay; un evento de otro tenant da 403 antes de llegar al store.
- **Rutas de INV-02 en la nube vía `flood_evidence`:** los IDs sintéticos de la ventana de inundación solo se usan en el overlay de lectura y nunca se escriben como fuentes de derivados.

## Lo que no pude revisar
- **Kill -9 real entre el envío y `mark_synced`, y a mitad de lote:** no armé un harness de procesos. Lo cubren, según el autor, los specs L4 existentes, que no reejecuté.
- **Mutation testing y cobertura:** no los corrí sobre la zona.
- **La suite spec completa** (307 tests): no la reejecuté.
- **Concurrencia real de varios hilos sobre `SqliteEventStore`:** solo la revisé leyendo el código (mutex y `_write`).

**Siguiente paso:** un verificador distinto debe confirmar estos hallazgos, e ian decide los de diseño (ADV-01, -02 y -03).
