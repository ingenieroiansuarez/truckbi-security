# Revisión adversarial PR #5: enfoques A (corrección) y B (calidad de los tests)

Encontré 13 hallazgos: 2 Altos, 8 Medios y 3 Bajos. Doce tienen un test rojo y uno se reproduce con un mutante (con su comando).

- **Rama revisada:** `feat/sprint-02-retention-budget`, diff contra `main`.
- **Rama del adversario:** `adv/0005-ab`, commit `870ff9b`, ya en origin.
- **Tests rojos:** `/home/claude/truckbi-security/.claude/worktrees/agent-a2a0b6542bde104a5/tests/adversarial/test_adv_0005_ab.py`. Son 12 y los 12 fallan hoy (`12 failed in 8.13s`).
- **Lint del archivo:** `ruff check`, `ruff format` y `mypy` en verde.
- **Comando para reproducir todos:** `UV_SYSTEM_CERTS=1 uv run pytest -q -p no:cacheprovider tests/adversarial/test_adv_0005_ab.py`
- **Línea base:** la suite completa (`tests/spec tests/unit tests/integration tests/faults tests/load`) da `2699 passed, 1 skipped in 231.62s`.

---

### ADV-0005-01: los resúmenes de inundación ocupan la sub-reserva protegida y un P0 legítimo recibe REFUSED

- Severidad: Alta
- Enfoque: A (y H)
- Veredicto: CONFIRMADO
- Ubicación:
  - `packages/adapters/src/guardian_adapters/_retention.py:371`: `fits(conn, policy, RetentionClass.PROTECTED, ...)`
  - `_store_summary`, que cobra en el bucket `protected`.
- Reproducción: `test_adv_0005_01_flood_summaries_eat_the_protected_reserve`.
  - Montaje: espacio general lleno y reserva P0 de 2048 B. El atacante manda un `identity.failed` por ventana durante 2 h.
  - Resultado: `by_class['protected'] == 1689`. Después, `config.applied` recibe `REFUSED` (lo comprobé aparte: `STATUS refused`).
- Contradicción en los documentos:
  - ADR-0012, tabla de decisión: "salvo los tipos que se pueden disparar desde afuera sin límite (`identity.failed` y `tamper.detected`), que no pueden ocupar ninguna de las dos."
  - MODELO_AMENAZAS T25: "`identity.failed` y `tamper.detected` no pueden usar ninguna."
  - SPRINT-02-PLAN §5.4 y ADR-0014 §11: "El resumen entra con el límite `PROTECTED`."
  - El test de spec `test_flood_by_reason_keeps_both_sub_reserves_intact` dimensiona la reserva protegida incluyendo el resumen (`p0_reserve_bytes=p + s + 2 * c`). Por eso "las sub-reservas quedan intactas" se cumple solo porque el test les hizo lugar.
- Impacto:
  - Con el general lleno, un atacante externo consume la reserva protegida a ritmo de motivos × ventanas. Bastan unas pocas ventanas por motivo, sin necesidad de un volumen grande.
  - Cuando la consume, `config.applied`, `maintenance.*`, `security.state_changed`, `evidence.ready` e `identity.authenticated` reciben REFUSED.
  - La crítica queda intacta solo porque está anidada.
- Corrección propuesta: dar a los resúmenes un cupo propio y acotado fuera de las dos sub-reservas, o el espacio general con el resumen pendiente y `degraded`. Hay que decidir y alinear la ADR, el plan y el test de spec. La ambigüedad la resuelve ian.

### ADV-0005-02: una colisión con el `event_id` del resumen deja el store inservible (receive, process_inbox y open fallan)

- Severidad: Alta
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `_retention.py:55` (`_SUMMARY_NAMESPACE`, una constante pública) y `_retention.py:392` (`event_id = uuid5(NS, first.event_id)`), más el `INSERT` en `inbox` (UNIQUE `event_id`).
- Mecanismo:
  - El `event_id` lo elige la fuente.
  - Una fuente puede enviar antes un evento cualquiera con `event_id = uuid5(NS, X)`, donde X es el `event_id` de un evento que después se agrega.
  - Al cerrar la ventana, el `INSERT` del resumen viola la UNIQUE (`IntegrityError` → `StoreError`).
  - Como cada transacción de `receive`, `receive_many` y `process_inbox` empieza cerrando ventanas, **todas** fallan desde ahí.
- Reproducción, tres tests:
  - `test_adv_0005_02_…`: la colisión está en el inbox. Un `panic.pressed` posterior da `StoreError('error de SQLite: IntegrityError')`.
  - `test_adv_0005_02b_…`: la colisión ya está en el journal. El resumen entra al inbox, pero `process_inbox` choca con la UNIQUE del journal y el inbox queda trabado.
  - `test_adv_0005_02c_…`: un reinicio con la ventana abierta hace que `SqliteEventStore.open()` lance `IntegrityError`. El edge no arranca.
- Impacto: un evento con un id elegido bloquea el journal de forma permanente. No se puede guardar ni un pánico hasta que alguien intervenga la base a mano. Las fuentes que eligen ids incluyen `sensor_board`, `camera` y `simulation`.
- Corrección propuesta:
  - Que el `event_id` del resumen no sea predecible desde la entrada (por ejemplo, derivado con un secreto del dispositivo o con `boot_id` más un contador interno).
  - Y, sobre todo, que una colisión al emitir un resumen no aborte la transacción del evento entrante: tratarla como anomalía o reintentar con otro id. `open()` nunca debería fallar por esto.

### ADV-0005-03: `budget().degraded` se enciende solo por el paso del tiempo, sin presupuesto y sin ningún resumen fallido

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `_retention.py:264` (`blocked = any(row[5] > 0 and not _within(...))`). `budget()` no cierra ventanas.
- Reproducción: `test_adv_0005_03_…`. Con `total_bytes=None`, un agregado y el reloj avanzado 600 s sin ninguna transacción, `degraded` es `True`.
- Contradicción: §5.4 dice que `degraded` es "`True` si el espacio general está agotado … o si hay un resumen que no cupo". Ningún resumen se intentó.
- Impacto: un DEGRADED falso para el reducer del Sprint 3 en cualquier camión con poco tráfico después de una ráfaga.
- Corrección propuesta: llevar un indicador persistido de "resumen no cupo" que se fije en `close_windows`, o cerrar las ventanas vencidas antes de calcular.

### ADV-0005-04: una fuente puede inyectar un `payload.aggregate` falsificado

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `sqlite_store.py` `_admit` y `_receive_one`. No hay ningún control sobre `payload.aggregate` en la entrada.
- Reproducción: `test_adv_0005_04_…`. Un `tamper.detected` 1.1 de `source=simulation` (el schema admite también `sensor_board` y `camera`) con `aggregate.count=1e9` recibe `ACCEPTED`. En el journal no se distingue de un resumen del edge.
- Contradicción: el schema dice "Lo emite el edge al cerrar la ventana o al arrancar" (`guardian-event.v1.schema.json:1737`), pero nada lo hace cumplir. Además, `first_occurred_at > last_occurred_at` es válido en el schema (lo comprobé).
- Impacto: el "resumen sin pérdida" de ADR-0012 se puede falsificar (conteos inflados o en cero, ventanas inventadas) y contamina la evidencia del reducer.
- Corrección propuesta: rechazar `payload.aggregate` en eventos que llegan desde una fuente, con CONFLICT o anomalía. Solo el store emite resúmenes.

### ADV-0005-05: `JournalChecks` no detecta ACK `AGGREGATED` sin resumen (calidad de los tests del runner)

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/runner.py:194` y `:270`.
- Reproducción: `test_adv_0005_05_…`. Un recorrido real con 25 `identity.failed` y la ventana abierta al terminar produce:
  - 20 ACCEPTED y 5 AGGREGATED;
  - un journal sin resumen;
  - `journal_checks.ok == True`.
- La resta `acked - aggregated` no hace nada: los dos conjuntos son disjuntos por construcción (`elif`). Ningún check compara los agregados con `aggregate.count`.
- Impacto: un store que devolviera AGGREGATED y nunca emitiera el resumen pasaría el E2E del runner. Es justo la pérdida que ADR-0012 quiere impedir.
- Corrección propuesta: un check `aggregated_unsummarized`, que compare los AGGREGATED con la suma de `aggregate.count` en el journal tras reabrir y drenar, y que forme parte de `ok`.

### ADV-0005-06: con el espacio general lleno, el primer `tamper.detected` no es visible como evidencia

- Severidad: Media (podría ser Alta según cómo se lea ADR-0012)
- Enfoque: A
- Veredicto: CONFIRMADO (el comportamiento). La lectura está en disputa y la decide ian.
- Ubicación: `sqlite_store.py` `_admit`: `stored >= N or not self._fits(cls, raw)` → AGGREGATED.
- Reproducción: `test_adv_0005_06_…`. Con el general lleno, el único tamper de la ventana va a AGGREGATED y el journal queda en `['door.opened']`. El tamper solo aparecería al cerrar la ventana (hasta 86 400 s después) y nunca si el resumen no cabe (ver ADV-0005-01).
- Contradicción:
  - ADR-0012: "Un `tamper.detected` agregado sigue contando como evidencia para el reducer igual que uno individual" y "los primeros N eventos … se guardan individualmente".
  - §5.4, en cambio, exige que el evento quepa en el general.
- Impacto: en el escenario de disco presionado, la evidencia de manipulación llega tarde o no llega.
- Corrección propuesta: guardar el primero de cada ventana (o los N) con un cupo acotado en la reserva, o que el reducer consuma `open_flood_windows()`. Si ian elige la segunda, este test se declara inválido.

### ADV-0005-07: `aggregated_ranges` crece con lo que haga el atacante y queda fuera del presupuesto

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `_retention.py:333` (`_mark_range`). La tabla no se poda y no se cobra en `usage`.
- Reproducción: `test_adv_0005_07_…`. Con 300 pares (P1 REFUSED, `identity.failed` AGGREGATED) dentro de una sola ventana y un solo motivo, quedan **300 filas** en `aggregated_ranges` y `used_bytes` no cambia.
- Contradicción: ADR-0012 dice "el volumen máximo queda acotado por el tiempo (motivos × ventanas) y no por el atacante".
- Impacto: crecimiento de disco sin tope e invisible para `budget()`.
- Corrección propuesta: acotar o podar los rangos (por ejemplo, que la deduplicación de agregados viejos se apoye en `next_sequence`) y cobrar su tamaño.

### ADV-0005-08: `IngestPipeline.persisted` cuenta los REFUSED como persistidos (fuera de zona, relacionado)

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `apps/edge/src/guardian_edge/ingest.py:199` (`self._persisted += len(receipts)`).
- Reproducción: `test_adv_0005_08_…`. Un P1 sin espacio da un recibo `REFUSED` y aun así `persisted == 1`.
- Contradicción: el docstring de `persisted` dice "Eventos con commit y ACK entregado". El PR no actualizó `ingest.py` para los dos estados nuevos.
- Corrección propuesta: contar por estado (`persisted` solo para ACCEPTED, DUPLICATE y AGGREGATED, más un contador `refused`).

### ADV-0005-09: compactar latidos no libera disco real; las lápidas quedan fuera del presupuesto

- Severidad: Media
- Enfoque: A y H
- Veredicto: CONFIRMADO
- Ubicación: `_retention.py:127` (`UPDATE journal SET raw = X''`). No hay VACUUM y las filas nuevas van al final por AUTOINCREMENT.
- Reproducción: `test_adv_0005_09_…`. Con `total_bytes=20 000` y 2000 latidos compactados de forma automática, la base tiene **1 835 008 B en páginas en uso**, 91 veces el presupuesto.
- Medición aparte (2000 latidos):

| Caso | Bytes lógicos | Páginas en uso |
|---|---|---|
| Sin compactar | 999 780 B | 1 970 176 B |
| Compactados | 5 010 B | 1 835 008 B |

  La compactación libera alrededor del 7 % del disco real, es decir unos 917 B por lápida.
- Contradicción:
  - ADR-0014 dice "lápidas de unos 150 B por latido".
  - perf/REFERENCIA.md dice "La base ocupa unas 2 veces los bytes lógicos" y "`total_bytes` … como mucho un tercio". Esa regla no acota el disco cuando hay compactación.
  - R23 menciona las lápidas, pero no que los bytes del latido se quedan en disco.
- Impacto: con un latido cada 30 s (QUALITY_GATES), son unos 2,6 MB/día de disco real que el presupuesto no ve. El final es un `StorageFull` real mientras `budget()` informa que hay espacio.
- Corrección propuesta: mover las lápidas a otra tabla o hacer `incremental_vacuum` (`auto_vacuum=INCREMENTAL`), cobrar en el presupuesto los bytes reales de la lápida, y corregir el "150 B" de ADR-0014.

### ADV-0005-10: la agregación pierde el `sensor_id` (y la `source`) de un tamper real

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: la clave de la ventana es `(event_type, kind)` (`reason_of` en `_retention.py:281`), y el resumen copia el payload del primer agregado.
- Reproducción: `test_adv_0005_10_…`. Un atacante inunda `enclosure_open` en `enclosure-1`. Un `enclosure_open` real en `enclosure-cam`, dentro de la misma ventana, queda agregado. En el journal solo aparece `{'enclosure-1'}`.
- Contradicción: ADR-0012 promete "agregación sin pérdida" y que un tamper agregado cuenta "igual que uno individual". El plan reconoce la pérdida del `device_id`, pero no la del `sensor_id` ni la de `source`.
- Impacto: un tamper barato tapa uno real en otro sensor, y el reducer y el operador no saben qué gabinete se abrió.
- Corrección propuesta: guardar en el resumen los `sensor_id` distintos (lista acotada) o incluir `sensor_id` en la clave, con la cantidad de sensores acotada por el aprovisionamiento.

### ADV-0005-11: mutantes que ningún test detecta (calidad de los tests)

- Severidad: Media (M14, M18); Baja (M03, M06)
- Enfoque: B
- Veredicto: CONFIRMADO
- Método: 30 mutantes manuales sobre `_retention.py`, `sqlite_store.py`, `retention.py` y `runner.py`. Cada uno se corrió contra los tests de retención, journal, contrato, unit adapters, runner, integración, `faults/test_flood_kill9.py` y `load/test_retention_load.py`.
- Script: `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/mut.py`. Hay que correrlo con `PYTHONPATH` apuntando a los `src` de la copia; sin eso, pytest importa el árbol original.
- Resultado: 26 detectados y 4 sobreviven.

| Mutante | Cambio | Por qué importa |
|---|---|---|
| **M14** (Media) | `_retention.py` `aggregated_slot`: `int(row[0]) >= key[2]` → `>` | Ningún test cubre la re-entrega tardía del agregado que es el `high` de su rango. Con el mutante, esa re-entrega se trata como un evento nuevo y **se vuelve a sumar al conteo**, justo lo que §5.2 prohíbe ("Nunca infla el conteo"). |
| **M18** (Media) | `_store_summary` cobra el resumen en el bucket `flood` en vez de `protected` | Ningún test mira `by_class['protected']` después de un resumen. Es el mismo punto ciego que esconde ADV-0005-01. |
| **M03** (Baja) | `budget()`: `row[5] > 0` → `>= 0` | Una ventana vencida sin agregados marca `degraded`. Ningún test consulta `budget()` con una ventana vencida sin transacción (es el mismo vacío que ADV-0005-03). |
| **M06** (Baja) | `_merge_heartbeat`: `min/max` de `first_sequence` y `last_sequence` → primero procesado y último procesado | Ningún test compacta latidos que llegaron desordenados (S11 los produce). |

- Corrección propuesta: un test por mutante. Por ejemplo, para M14: agregados 5 a 9, podar los recibos, re-entregar el 9 y exigir CONFLICT sin cambio de `aggregated`.

### ADV-0005-12: PROTOCOLO_EVENTOS §3 no documenta AGGREGATED ni REFUSED

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Cita: PROTOCOLO §3.1 dice "El adaptador valida el evento, lo escribe en el inbox y responde ACK a la fuente **solo después del commit**." Un `AGGREGATED` es un ACK sin escritura en el inbox, y un `REFUSED` (sin ACK, la fuente reintenta) no aparece en el contrato. Las fuentes no tienen especificado qué hacer con un REFUSED.
- Corrección propuesta: actualizar §3 con los cinco estados y lo que debe hacer la fuente en cada uno.

---

## Lo que intenté y no encontró problema

- **`RetentionPolicy`:**
  - Rechaza tipos `bool` y no-`int`.
  - Aplica los límites duros.
  - Exige el orden `0 ≤ critical ≤ p0 ≤ total`, y con `None` exige reservas en 0.
  - `limit()` es correcto para cada clase. M27 (PROTECTED con la reserva p0) muere.
- **Schema 1.1:**
  - `aggregate` en 1.0 es inválido.
  - Los campos extra, `count` bool, `count` 0 y `window_s` 59 son inválidos.
  - `aggregate` en un tipo no permitido (`door.opened`) es inválido.
  - Un 1.1 sin `aggregate` es válido.
  - Solo falta exigir `first ≤ last`, que está documentado.
- **Deduplicación de agregados recientes** (DUPLICATE, `event_id_reused`, `sequence_reused`), poda de los 4096 recibos y unión de rangos: M15, M24 y M29 mueren.
- **Borde de la ventana** (`ahora < inicio + ventana`, `ahora ≥ inicio`), cierre en `open()` y en `process_inbox`, y cierre por salto de reloj: M04, M12 y M21 mueren.
- **Integridad:** una lápida que no es latido, y lápidas que no coinciden con los resúmenes, dan `JournalCorrupted`. Los agregados cuentan en la marca de agua y `_SQL_LAST_KEPT` incluye los rangos. M08, M09 y M13 mueren.
- **Uso:** `free_usage` al compactar, el relleno de la migración 4 y las anomalías que solo cobran si se insertan. M07, M19 y M23 mueren.
- **Tests sin aserciones:** ninguno en los archivos de test nuevos (busqué con AST).
- **REFUSED** no avanza `next_sequence` (M16 muere) y no rompe `_verify_last_sequences`.
- **Kill -9 a mitad de ventana:** está cubierto por los tests de spec y de faults y no lo ataqué más (es del enfoque D).

## Lo que no pude revisar y por qué

- **mutmut completo** (`tools/mutation.py`) sobre los archivos cambiados: tarda demasiado para esta sesión. Usé 30 mutantes manuales dirigidos. Los puntajes de mutación oficiales los tiene que reportar el autor.
- **Cobertura de líneas y ramas** del diff: no la medí. Es la compuerta del autor.
- **El comportamiento real en el SSD y el WAL** (U-11): solo medí páginas de SQLite en el contenedor.
- **Invariantes INV-01 a INV-07, persistencia bajo fallas y concurrencia:** son de los enfoques C, D y F. Solo toqué INV-04 de forma indirecta (el resumen es determinista).
- **El consumo de `budget().degraded` y de los resúmenes por el reducer:** el reducer todavía no existe (Sprint 3).
