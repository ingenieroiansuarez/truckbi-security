# Revisión adversarial del PR #5 (`feat/sprint-02-retention-budget`), enfoques C, D y E

- Revisor: adversario C/D/E (sesión nueva, sin ver el razonamiento del autor)
- Base revisada: `origin/feat/sprint-02-retention-budget`, contra `main...HEAD`
- Rama con los tests rojos: `adv/0005-cde` (commit `c88b6e0`, ya subida a origin)
- Archivo: `tests/adversarial/test_adv_0005_cde.py`
- Comando: `uv run pytest -q -p no:randomly tests/adversarial/test_adv_0005_cde.py`. Resultado real: **10 failed in 10.00s**. Todos fallan a propósito, uno o más por hallazgo.
- `uv run ruff check` y `uv run ruff format` sobre el archivo: limpios.

---

### ADV-0005-50: un `event_id` de resumen calculable de antemano deja el store fuera de servicio, pánico incluido

- Severidad: Alta
- Enfoque: D, E
- Veredicto: CONFIRMADO
- Ubicación:
  - `packages/adapters/src/guardian_adapters/_retention.py:392`: `event_id = uuid5(_SUMMARY_NAMESPACE, first.event_id)`, con el namespace fijo en el código.
  - `_retention.py:399-411`: `_store_summary` hace un INSERT directo al inbox, sin mirar el journal ni el inbox.
  - `sqlite_store.py`: `receive_many` y `process_inbox` llaman a `_close_windows` en cada transacción, y `open()` las cierra todas.
- Reproducción. Los tres tests fallan con `StoreError('error de SQLite: IntegrityError')`:
  - `test_adv0005_50_colliding_summary_id_blocks_a_later_panic`: una fuente manda un `door.opened` cuyo `event_id` es `uuid5(NS, id_del_primer_agregado)`. Vence la ventana. Desde ahí cada `receive` falla, y el `receive(panic)` también.
  - `test_adv0005_50b_colliding_summary_id_makes_the_store_unopenable`: la misma situación tras cerrar o tras un kill -9. `SqliteEventStore.open()` falla siempre, así que el edge no vuelve a arrancar.
  - `test_adv0005_50c_colliding_summary_id_in_journal_blocks_process_inbox`: si el evento hostil ya está en el journal, el resumen sí entra al inbox. Pero `process_inbox` choca con `UNIQUE(event_id)` del journal en cada llamada, y un pánico ya confirmado (ACK) queda trabado en el inbox para siempre.
- Impacto:
  - Una sola fuente hostil o comprometida (T30: una placa de sensores que manda `tamper.detected`) basta, con un evento armado a partir de un `event_id` que ella misma eligió. Con eso deja de guardarse todo evento posterior, P0 y pánico incluidos.
  - Antes la peor falla de una fuente así era un `CONFLICT` aislado. Ahora la falla es del store entero y sobrevive al reinicio.
  - No es una pérdida silenciosa: la fuente conserva lo que no recibió ACK. Pero es una denegación de servicio permanente del registro de evidencia.
- Corrección propuesta:
  - Que el `event_id` del resumen no se pueda adivinar desde afuera: derivarlo de un secreto del store o de un UUID aleatorio que se guarda en `flood_windows` al abrir la ventana.
  - Y además, antes de insertar el resumen, comprobar con `_SQL_SEEN_EVENT_ID` y con los recibos. Ante una colisión, generar otro id o registrar la anomalía, sin abortar la transacción.
  - Ninguna falla del cierre de ventanas debería tumbar `receive`, `process_inbox` ni `open`.
- Estado: Abierto

### ADV-0005-51: una lápida forjada saca un pánico del medio del journal sin dejar rastro (regresión de ADR-0014 §10)

- Severidad: Alta
- Enfoque: E, D
- Veredicto: CONFIRMADO
- Ubicación: `sqlite_store.py`, `_verify_tombstones` y `_SQL_BAD_TOMBSTONES`. Solo miran las columnas `event_type` y `priority`, que la huella no cubre, y comparan `count(compacted=1)` con `sum(heartbeat_summaries.count)`. Los dos datos se pueden editar sin calcular hashes. `_SQL_REPLAY_*` filtra `compacted = 0`, así que la fila ni siquiera se verifica contra su huella.
- Reproducción: `test_adv0005_51_forged_tombstone_hides_a_panic_without_trace`.
  - El journal tiene latido, pánico y latido. Se compacta y se cierra limpio.
  - Luego se corren dos sentencias:
    - `UPDATE journal SET compacted=1, raw=X'', event_type='device.heartbeat', priority='P2' WHERE event_type='panic.pressed'`
    - `UPDATE heartbeat_summaries SET count=count+1`
  - Al reabrir, `replay()` devuelve `[]` sin `JournalCorrupted`, y `p0_conflicts().rolled_back` es `False`.
- Impacto:
  - ADR-0014 §10 sigue afirmando que la marca de agua "detecta … un `DELETE` o un `UPDATE` de evidencia, por ejemplo un pánico sustituido por un evento P2 con su huella válida (ADV-0004-01, 02 y 04)". Con esta lápida, ese `UPDATE` vuelve a pasar sin detección, y es más barato que el residual R22 que ya estaba aceptado: dos sentencias, en cualquier posición del journal, sin tocar la marca de agua.
  - R23 lo menciona ("quien reescriba de forma coherente la lápida…"), pero le da probabilidad Baja e impacto Media. Esconder un pánico es impacto Alto, y el costo real es trivial.
- Corrección propuesta:
  - Que una lápida no se pueda forjar sin hashes. Por ejemplo, que `heartbeat_summaries` guarde una cadena sobre `(position, raw_sha256)` de las filas que compactó, y que el replay la recalcule con las huellas de las lápidas.
  - O agregar a la marca de agua de `.writer` la cuenta y la cadena de las lápidas, como ya se hace con las anomalías.
  - Si no, corregir la frase de §10 y subir R23 a impacto Alto para que ian lo decida.
- Estado: Abierto

### ADV-0005-52: los resúmenes de la inundación ocupan la reserva protegida, y cada reinicio reinicia las ventanas

- Severidad: Alta
- Enfoque: C, D
- Veredicto: CONFIRMADO
- Ubicación:
  - `_retention.py:371`: `fits(conn, policy, RetentionClass.PROTECTED, ...)`.
  - `_retention.py:411`: `add_usage(..., PROTECTED, ...)`.
  - `sqlite_store.py`, `open()`: `_close_windows(every=True)`.
- Reproducción: `test_adv0005_52_flood_summaries_exhaust_the_protected_reserve`.
  - Política: `total=20 000`, `p0=10 000`, `critical=2 000`, `N=1`.
  - Hay 40 reinicios separados por 5 s. En cada uno llegan 3 `identity.failed` por cada uno de los 5 motivos.
  - Medido: `by_class['protected'] = 13 677 B`, y `receive(config.applied)` devuelve **`REFUSED`**. El pánico todavía entra, porque la reserva crítica sigue intacta.
- Las dos frases que se contradicen:
  - ADR-0012: "una **sub-reserva protegida** para el resto de los P0, salvo los tipos que se pueden disparar desde afuera sin límite (`identity.failed` y `tamper.detected`), que **no pueden ocupar ninguna de las dos**" y "Así el volumen máximo queda acotado por el tiempo (motivos × ventanas) y no por el atacante".
  - SPRINT-02-PLAN §5.4 y ADR-0014 §11: "El resumen entra con el límite `PROTECTED`".
- Impacto:
  - El resumen es un `identity.failed` y consume la sub-reserva protegida.
  - Además, `open()` cierra todas las ventanas, así que tras cada reinicio salen otra vez N individuales y un resumen nuevo por motivo. Quien puede cortar la energía del edge controla ese ritmo, y el volumen deja de estar acotado por el tiempo.
  - Aun sin reinicios, en 72 h offline con ventanas de 600 s y unas 10 claves, los resúmenes consumen unos 3 MB de reserva protegida.
  - Con la reserva agotada, `security.state_changed`, `config.applied` y `maintenance.*` reciben `REFUSED`.
  - El test de ADR-0012 ("las dos sub-reservas quedan intactas") solo pasa porque mira una sola ventana.
- Corrección propuesta:
  - Contar los resúmenes en el espacio general. Con un general lleno, la ventana sigue abierta y contando, como ya pasa hoy.
  - O dar a los resúmenes una cuota propia y acotada (motivos × un tope), documentada en ADR-0012.
  - No reiniciar `stored` de una ventana todavía vigente al arrancar: cerrar solo para emitir el conteo y conservar `started_us` y `stored`.
  - Si se mantiene el diseño actual, que lo decida ian, porque contradice un ADR aceptado.
- Estado: Abierto

### ADV-0005-53: `aggregated_ranges` y `devices` crecen sin límite y fuera del presupuesto con eventos `AGGREGATED`

- Severidad: Media
- Enfoque: D, E
- Veredicto: CONFIRMADO
- Ubicación:
  - `_retention.py:333-345` (`_mark_range`): una fila por cada tramo de secuencias de cada dispositivo, que nunca se poda.
  - `sqlite_store.py` (`_receive_one`): `_SQL_UPSERT_DEVICE` también corre para `AGGREGATED`.
- Reproducción: `test_adv0005_53_aggregated_flood_grows_tables_outside_the_budget`.
  - El espacio general está agotado y llegan 6 096 `identity.failed`, cada uno con un `device_id` distinto.
  - Medido: 6 500 filas en `aggregated_ranges`, más que los 4 096 recibos. `budget().used_bytes` casi no se mueve.
- Impacto:
  - El presupuesto lógico de ADR-0012 no ve este crecimiento. El disco real se llena hasta `StorageFull`, y ahí tampoco entra un pánico.
  - El mismo efecto se logra desde un solo dispositivo con secuencias salteadas.
  - R23 solo dice "el presupuesto es lógico y no cuenta índices, lápidas ni el WAL". No menciona tablas que crecen con cada ACK que da el atacante.
- Corrección propuesta:
  - Acotar los rangos. Por ejemplo, conservar solo los de dispositivos con eventos recientes, o fusionar los tramos más viejos en una cota `high` por dispositivo.
  - No crear filas de `devices` para eventos que solo se cuentan.
  - O cargar esas filas a un bucket del presupuesto.
- Estado: Abierto

### ADV-0005-54: `JournalChecks` no puede detectar un conteo de agregados perdido

- Severidad: Media
- Enfoque: D (y B)
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/runner.py:270`, `lost=len(run.acked - run.aggregated - set(ids))`. Además, los `AGGREGATED` nunca se suman a `acked`.
- Reproducción: `test_adv0005_54_runner_checks_cannot_see_a_lost_aggregate`. Se reemplaza `_retention.close_windows` por una versión que borra las ventanas sin emitir el resumen, y se pierden 5 ACK `AGGREGATED`. Aun así `report.journal_checks.ok` es `True`.
- Impacto:
  - El harness (S12 y los escenarios de inundación) no verifica que cada `AGGREGATED` esté contado en algún resumen. "Agregación sin pérdida" no tiene ningún control E2E.
  - El test R-09 del especificador (`test_runner_without_expiry_leaves_no_summary_in_the_journal`) consagra el caso: cuando el escenario termina con la ventana abierta, el reopen del runner deja el resumen en el inbox (no en `replay()`), y `lost == 0`.
- Corrección propuesta:
  - En `_checks`, comprobar que la suma de `aggregate.count` de los resúmenes del journal sea `len(run.aggregated)`, por `(tipo, motivo)`.
  - Y en el reopen, correr `process_inbox()` antes de `replay()`, así el resumen que emite `open()` llega al journal del informe.
- Estado: Abierto

### ADV-0005-55: una inundación en un sensor esconde un sabotaje en otro sensor

- Severidad: Alta
- Enfoque: C
- Veredicto: CONFIRMADO
- Ubicación:
  - `_retention.py:281-283` (`reason_of`): la clave es `(event_type, kind)`, sin `sensor_id`.
  - `_retention.py:379-396` (`_summary`): copia el `payload` del primer agregado.
- Reproducción: `test_adv0005_55_flood_on_one_sensor_masks_a_tamper_on_another`.
  - Llegan 21 `tamper.detected` `camera_occluded` de `cam-cabin-1` y después uno de `cam-cargo-1`, que queda `AGGREGATED`.
  - Al cerrar la ventana, el journal solo tiene `sensor_id = {'cam-cabin-1'}`. La cámara de carga tapada no aparece en ningún evento.
- Impacto:
  - ADR-0012 dice: "Un `tamper.detected` agregado sigue contando como evidencia para el reducer igual que uno individual; la agregación solo cambia cómo se guarda".
  - Hoy la agregación cambia **qué sensor** fue saboteado. Un ladrón que tapa y destapa la cámara de cabina 21 veces en 10 minutos puede después tapar la de carga sin que quede rastro de qué sensor fue.
  - R23 documenta la pérdida de identidad entre dispositivos, pero no la de sensores dentro del mismo dispositivo, que no exige una fuente comprometida.
- Corrección propuesta:
  - Incluir `sensor_id` en la clave de agregación de `tamper.detected`. Está acotado por el aprovisionamiento, a diferencia de `device_id`.
  - O guardar siempre individual el primer evento de cada `(kind, sensor_id)` en la ventana.
  - O llevar en el resumen la lista de sensores distintos.
- Estado: Abierto

### ADV-0005-56: un sabotaje agregado no llega al journal hasta que cierra la ventana (hasta 24 h)

- Severidad: Media
- Enfoque: C
- Veredicto: CONFIRMADO por cita (lo muestra también el test 55: antes de `clock.advance(601)` el journal no tiene nada del evento agregado)
- Ubicación: `_retention.close_windows`. El resumen se emite solo al vencer la ventana o al arrancar. `WINDOW_BOUNDS_S = (60, 86400)`.
- Las dos frases que se contradicen:
  - ADR-0012: "Un `tamper.detected` agregado sigue contando como evidencia para el reducer igual que uno individual".
  - SPRINT-02-PLAN §5.4: "Una ventana con al menos un agregado deja **un** evento de resumen en el inbox" al cerrarse.
- Impacto:
  - El reducer del Sprint 3 lee el journal. Un sabotaje distinto que llega dentro de una ventana ya desbordada queda invisible durante `flood_window_s`: 10 min por defecto, y hasta 24 h si se configura al máximo.
  - Ese evento no cuenta "igual que uno individual" para escalar a `ALERT` a tiempo.
- Corrección propuesta: que el reducer del Sprint 3 lea también `open_flood_windows()` como evidencia viva, documentado en ADR-0012. O limitar `flood_window_s` para `tamper.detected`. O guardar individualmente el primer evento de cada sensor, como en 55.
- Estado: Abierto

### ADV-0005-57: cualquier fuente puede inyectar un resumen `aggregate` falso

- Severidad: Media
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación:
  - `packages/contracts/schemas/guardian-event.v1.schema.json`: `aggregate` es opcional en `payload_tamper` y `payload_identity_failed`, sin restricción de `source`.
  - `sqlite_store._admit`: no distingue un evento que trae `aggregate`.
- Reproducción: `test_adv0005_57_a_source_can_inject_a_forged_summary`. Un `tamper.detected` 1.1 de `source: sensor_board` con `aggregate.count = 1 000 000 000` y una ventana de 2025 recibe `ACCEPTED` y se guarda.
- Impacto:
  - El resumen es "P0 y auditable" (ADR-0012), pero su origen no se puede verificar. Una fuente puede fabricar conteos de intentos o de sabotaje que nunca ocurrieron, y el reducer y la nube los leerán igual que uno del store.
  - También puede presentar un sabotaje con `first_occurred_at` y `window_started_at` falsos.
- Corrección propuesta: en `receive`, rechazar con `CONFLICT` y una anomalía (o con un `ContractViolation` en la frontera de ingesta) todo evento que llegue de afuera con `payload.aggregate`. Solo `close_windows` puede producirlo. Agregar el caso al PROTOCOLO_EVENTOS ("lo emite solo el store del edge").
- Estado: Abierto

### ADV-0005-58: un `crash_after_commit` sobre un evento agregado da una pérdida falsa en el runner

- Severidad: Baja
- Enfoque: D
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/runner.py:191-197`. La re-entrega da `DUPLICATE`, que cae en la rama `acked`. El primer intento murió antes del ACK, así que el evento nunca entró en `run.aggregated`.
- Reproducción: `test_adv0005_58_crash_after_commit_on_an_aggregate_reports_a_false_loss`.
  - Hay 25 `identity.failed` con `crash_after_commit` en `events[22]`.
  - El conteo está completo: 22 individuales más un resumen de 3, que salió porque el reinicio cerró la ventana (lo que confirma también 52).
  - Aun así, `journal_checks.lost == 1`.
- Impacto: un escenario de falla correcto falla en el CLI, `guardian scenario run` sale con 1. Es un falso positivo que empuja a debilitar el chequeo.
- Corrección propuesta: en la re-entrega, si el `event_id` está en los recibos de agregados, contarlo en `aggregated` y no en `acked`. Por ejemplo, con un estado de recibo `DUPLICATE` que diga si lo original fue agregado, o consultando `aggregated_receipts`.
- Estado: Abierto

---

## Observaciones sin test (Info)

- **El runner descarta `REFUSED` en silencio.** `runner.py:196` trata `REFUSED` como entregado (`send` devuelve `True`) y no lo reintenta ni lo cuenta. Con la política por defecto del runner, que es sin presupuesto, hoy no ocurre. Pero contradice "la fuente lo conserva y lo reintenta" si mañana un escenario configura un presupuesto.
- **`degraded` tras un arranque.** Si en `open()` el resumen no cabe y la ventana todavía no venció, `budget()` calcula `blocked` solo con ventanas vencidas, así que `degraded` puede quedar en `False` aunque un resumen no cupo. §5.4 dice "`True` … si hay un resumen que no cupo". No lo reproduje con un test.
- **Ventanas vencidas que no cierran.** Cuando un resumen no cabe, la ventana vencida sigue sumando con su `window_started_at` y su `window_s` originales. El resumen final dirá `window_s: 600` aunque cubra horas.
- **Salto del reloj hacia atrás.** `_within` da falso con `now < started`, cierra la ventana y abre otra con N individuales nuevos. Sin un test de `clock_jump` (Sprint 8), queda como dependencia de ADV-0005-52.

## Lo que intenté y no encontró problema

- **INV-01.** El diff no agrega ningún import de actuación. `_retention` usa solo `hashlib`, `json` y los contratos. `uv run pytest tests/invariants` dio 155 passed junto con el unit de retención.
- **INV-02.** Ninguna ruta nueva clasifica `connectivity.*` ni latidos como `FLOOD`, ni produce estado de seguridad. La compactación solo resume latidos y no cambia el estado.
- **Atomicidad ante kill -9.** El contador de la ventana, el recibo, el rango, `totals.aggregated` y `usage` van en la misma transacción que el evento. La compactación y el cierre de ventanas también. No encontré un punto intermedio donde se pierda un ACK.
- **Marca de agua contra un WAL viejo.** `_SQL_RECEIVED` ahora suma `totals.aggregated`, así que un WAL viejo que pierde un `AGGREGATED` baja los recibidos y se detecta. La compactación no cambia filas, eslabón ni recibidos.
- **Re-entregas de agregados.** El mismo id con el mismo contenido da `DUPLICATE` (por huella). Con otro contenido da `event_id_reused`. Una secuencia agregada reusada da `sequence_reused`. Una más vieja que 4 096 recibos da `CONFLICT` contado. No encontré doble conteo.
- **Una re-entrega de un latido compactado** da `DUPLICATE`, porque `_SQL_SEEN_EVENT_ID` compara huellas.
- **Reserva crítica.** Ningún camino que no sea `CRITICAL` usa el límite `total_bytes`. Las anomalías usan el límite de `CONTEXT`. El pánico entró incluso con la reserva protegida agotada (corrida manual de 52).

## Lo que no pude revisar y por qué

- **Disco lleno real (ENOSPC) y WAL corrupto en la rama de retención.** No tengo un sistema de archivos acotado en el contenedor. Solo leí que `StorageFull` sigue igual.
- **El test L4 `tests/faults/test_flood_kill9.py` con kill -9 en puntos aleatorios.** No lo amplié, por tiempo.
- **La relación de bytes lógicos contra disco de `perf/REFERENCIA.md` en la máquina de referencia.** No hay hardware (U-11).
- **El comportamiento del reducer del Sprint 3 ante `degraded` y los resúmenes.** Todavía no existe; 55 y 56 anticipan el impacto.
