# Revisión adversarial PR-0011 (Sprint 3, PR B): enfoques A, B y H

- Rama revisada: `feat/sprint-03-reducer-journal` (HEAD `9e98c9d`). La base real del PR es `e16a2c8` (merge del PR #10), no la `main` local, que está atrasada (`bd6189d`). Por eso el diff que revisé es `git diff e16a2c8..HEAD` (57 archivos).
- Rama adversarial: `adv/0011-abh`, en el worktree `/tmp/claude-0/adv-0011-abh`. Sin push.
- Commit de los tests: `9492089ee624c26788c9680d685348360ba6ac36`.
- Tests: `/tmp/claude-0/adv-0011-abh/tests/adversarial/test_adv_0011_abh.py`. Hay 9 `xfail(strict=True)` y 1 test de control que pasa.

## Comandos y resultados reales

Antes de cada comando: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

```
uv run pytest tests/adversarial/test_adv_0011_abh.py -q --no-cov
-> 1 passed, 9 xfailed in 1.22s

uv run pytest tests/adversarial/test_adv_0011_abh.py -q --no-cov --runxfail -p no:randomly
-> 9 failed, 1 passed (cada uno falla en la aserción del hallazgo, no en la preparación):
   01 assert RECOVERY is INCIDENT
   02 JournalCorrupted: la base volvió a un estado anterior a su última apertura o cierre
   03 ContractViolation: $.sequence: entero fuera del rango admitido
   04 assert 'incident.created' in ['security.state_changed']
   05 assert True == (0 > 0)
   06 assert 'cellular' in ()
   07 assert None == T0 + 36h
   08 assert '.tick(' in <fuente de projection_child.py>
   09 assert NORMAL is SUSPICIOUS

uv run ruff format / ruff check tests/adversarial/test_adv_0011_abh.py -> All checks passed!

uv run pytest tests/unit/edge tests/spec/test_projection_spec.py tests/spec/test_projection_properties_spec.py \
  tests/spec/test_runner_live_spec.py tests/spec/test_clock_tick_spec.py tests/spec/test_deadline_spec.py \
  tests/spec/test_reducer_live_rules_spec.py tests/spec/test_store_projection_spec.py \
  tests/integration/test_projection_integration.py tests/e2e/test_cli_scenarios.py -q --no-cov -p no:randomly
-> 465 passed in 57.94s (los tests del autor y del especificador pasan: ninguno detecta estos hallazgos)
```

`mypy` sobre el archivo de tests da los mismos errores de `_support` que ya tienen los adversariales anteriores, por ejemplo `test_adv_0010_ab.py`. No es un error nuevo.

---

### ADV-0011-01: un P0 en conflicto se reduce antes que eventos que llegaron antes; un pánico posterior a un cierre queda absorbido

- Severidad: Alta
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación:
  - `packages/adapters/src/guardian_adapters/sqlite_store.py:187-191`: `_SQL_INSERT_ANOMALY` calcula `after_position` con `max(seq)` de `sqlite_sequence` en el momento de `receive`.
  - `apps/edge/src/guardian_edge/projection.py` `_ordered`.
  - ADR-0017 decisión 1.
- Reproducción: `test_adv_0011_01_conflict_panic_after_close_in_same_batch_opens_incident`.
  - Un pánico abre `INCIDENT`.
  - En un solo `receive_many`, como hace `IngestPipeline._persist`, llegan el `close` del operador (`remote_signed`) y luego un `panic.pressed` con la secuencia ya usada (`CONFLICT`).
  - La marca queda con `after_position` igual a la última fila del journal. El `close` todavía estaba en el inbox, así que recibe una posición mayor.
  - `reduction_stream` reduce primero el pánico, que se suma al incidente abierto, y después el `close`. Estado final: `RECOVERY`.
  - El control `test_adv_0011_01_control_same_batch_without_conflict` usa el mismo lote con un pánico sin conflicto y queda en `INCIDENT`.
  - El fixture `tests/spec/fixtures/store_v5/regenerate.py` tiene la misma inversión: un pánico "registrado con el journal vacío" mientras `ignition` seq 0 seguía en el inbox.
- Impacto:
  - Un pánico real que llega después de un cierre, en el mismo lote o con filas pendientes en el inbox, no abre incidente. El vehículo pasa a `RECOVERY` y R-009 lo lleva a `NORMAL`.
  - Esto contradice la decisión de ian del 2026-11-17: un pánico en conflicto abre `INCIDENT`.
  - La propiedad "vivo = replay" no lo detecta porque los dos ordenan igual de mal. Su oráculo es el mismo store, no el orden de llegada.
- Corrección propuesta: registrar la marca después de mover el inbox, o guardar la posición de llegada (`arrival`) y ordenar las marcas por llegada respecto de las filas pendientes. Agregar al oráculo de la propiedad el orden de ACK.
- Estado: Abierto

### ADV-0011-02: con la base vuelta atrás, la proyección viva no arranca; el reducer queda detenido y FAULT nunca se informa

- Severidad: Alta
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación:
  - `sqlite_store.py` `journal_since`: `if self._rolled_back: raise JournalCorrupted`.
  - `projection.py` `LiveProjection.__init__`, que llama a `catch_up`.
  - ADR-0017 decisión 5 y SPRINT-03-PLAN §6.6.
- Reproducción: `test_adv_0011_02_rolled_back_store_still_projects_and_reports_fault`.
  - Se arma una copia vieja de la base, como en `test_an_old_copy_of_the_base_is_a_rollback`.
  - `store_health` devuelve `(FAULT, ('rolled_back',))`.
  - `LiveProjection(...)` lanza `JournalCorrupted`, y lo hace también después de recibir un pánico nuevo.
- Impacto:
  - La señal `FAULT` que define §6.6 no se puede observar por `LiveProjection.health`.
  - El edge vivo queda sin reducer: ningún pánico posterior produce decisión. Es una falla abierta, la misma clase que ADV-0010 C-01 marcó como inaceptable.
  - Los tests de `store_health` con `rolled_back` usan un `FakeStore` (spec) o `store._rolled_back = True` sin construir la proyección (unit). Ninguno ejercita el camino real.
- Corrección propuesta: que la proyección reduzca lo que hay (o al menos lo nuevo) aunque la base esté vuelta atrás, con salud `FAULT`. Un pánico nunca debe quedar sin reducir. Agregar un test L2 con una copia vieja real de la base.
- Estado: Abierto

### ADV-0011-03: un evento con el `device_id` del edge y la secuencia máxima detiene el reducer para siempre

- Severidad: Alta
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `projection.py` `_write`, `derived_events` (`"sequence": first_sequence + len(out)` con `first_sequence = store.next_sequence(edge.device_id)`) y `tick`.
- Reproducción: `test_adv_0011_03_spoofed_edge_sequence_does_not_stop_the_reducer`.
  - Se recibe un `ignition.changed` con `device_id="sim-edge-01"` y `sequence=9007199254740991` (el máximo del schema). El store lo acepta (`ACCEPTED`).
  - El pánico siguiente hace que `catch_up` lance `ContractViolation: $.sequence: entero fuera del rango admitido`.
  - Al reiniciar, `LiveProjection(...)` lanza lo mismo.
- Impacto:
  - Un solo evento de cualquier fuente que conozca el `device_id` del edge deja al reducer muerto en un bucle de caídas. Ningún pánico vuelve a procesarse.
  - Una variante: una secuencia del edge cercana al máximo agota el espacio de los derivados y los tics.
  - Nada impide que una fuente use el `device_id` del edge.
- Corrección propuesta:
  - Que la secuencia del edge salga de un contador propio persistido y no de `next_sequence` sobre datos que entran desde afuera.
  - Rechazar en el store o el ingest las entradas con el `device_id` del edge que no vienen del propio edge.
  - Que `catch_up` nunca deje un paso a medias por una excepción de `validate_event`.
- Estado: Abierto

### ADV-0011-04: `has_event` toma cualquier evento con el `event_id` del derivado como "ya escrito" y suprime `incident.created`

- Severidad: Media (el mecanismo está confirmado; explotarlo exige predecir el `event_id` de la causa)
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `projection.py` `_write` (`missing = [e for e in events if not self._store.has_event(e.event_id)]`) y `sqlite_store.has_event`.
- Reproducción: `test_adv_0011_04_foreign_event_with_derived_id_does_not_suppress_derived`.
  - `NS_DERIVED` es público, así que `uuid5(NS_DERIVED, f"{cause}:{i}")` es predecible.
  - Una fuente (`attacker-01`) escribe 4 `connectivity.gnss_lost` con esos IDs.
  - Después, el pánico con `event_id` `cause` deja el estado en `INCIDENT`, pero el journal no tiene ningún `incident.created` ni el `security.state_changed` de seguridad del edge. El único derivado del edge es el de la conectividad que causaron los eventos plantados.
  - Los IDs de los tics (`uuid5(NS_TICK, device:boot:seq)`) también son predecibles.
- Impacto: un incidente queda sin rastro en el journal, lo que rompe INV-03 y §6.1 ("un derivado perdido rompe la auditoría"). En silencio: no se registra ninguna anomalía.
- Corrección propuesta: considerar "ya escrito" solo si la fila existente es del edge (`device_id`, `source`, `event_type` y `causation_id` coinciden). Si no coincide, es una anomalía con salud `DEGRADED`.
- Estado: Abierto

### ADV-0011-05: `tick()` devuelve `True` aunque el store rechazó el `clock.tick`

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `projection.py` `tick`: ignora el `Receipt` de `self._store.receive(tick)` y devuelve `True`. También `runner.py` `tick_until`.
- Reproducción: `test_adv_0011_05_tick_reports_false_when_the_store_refuses_it`.
  - Con `RetentionPolicy(total_bytes=8000)` y el espacio de contexto (P1) lleno, `tick(due)` devuelve `True`.
  - En el journal quedan 0 `clock.tick`, el estado sigue `SUSPICIOUS` y `next_deadline()` no cambia.
- Impacto:
  - Contradice §6.5 ("Devuelve si escribió").
  - Con el store lleno no vence ningún plazo (R-006, R-040, R-009) mientras no lleguen eventos.
  - En el runner, `tick_until` repite 1024 veces el mismo tic, con el mismo `event_id` porque la secuencia no avanza, y lanza `RuntimeError("... el reducer no quita sus plazos")`. El mensaje atribuye mal la causa.
- Corrección propuesta:
  - Devolver según el recibo.
  - Decidir dónde se guarda un tic sin espacio (por ejemplo, una reserva o un tic no persistido con su derivado).
  - Agregar un test con presupuesto lleno.
- Estado: Abierto

### ADV-0011-06: `link_seen` usa el `occurred_at` del evento de señal; uno fechado en el futuro congela el enlace

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación:
  - `packages/domain/src/guardian_domain/reducer.py` `_connectivity` (`if link in seen and at < seen[link]: return`).
  - SPRINT-03-PLAN §6.3, "Eventos de enlace fuera de orden".
- Reproducción: `test_adv_0011_06_future_signal_does_not_freeze_the_link`.
  - Un `connectivity.restored` de `cellular` con fecha del año 9000 seguido de un `cellular_lost` en t=10.
  - El reloj de reglas sigue en T0, porque las señales no lo mueven (ADV-0010-57).
  - `lost_links == ()`: la pérdida real se ignora, y lo mismo pasará con todas las siguientes.
- Impacto:
  - La dimensión de conectividad queda fija para siempre (en `ONLINE`, o en `DEGRADED`/`OFFLINE` si el envenenado es un `*_lost`).
  - R25 no lo cubre: dice expresamente que "un evento de señal no mueve el reloj". Esta es una nueva palanca para fijar el estado con la hora de la fuente.
  - INV-02 no se viola.
- Corrección propuesta: comparar contra un orden que la fuente no controle, como `sequence` por dispositivo o la posición de commit, o acotar `at` al reloj de reglas (`min(at, state.clock + tolerancia)`).
- Estado: Abierto

### ADV-0011-07: el tope acumulado de mantenimiento niega ventanas que caben en todo periodo de 24 h

- Severidad: Media (falla en la dirección segura, pero produce falsas alarmas R-002/R-005 en un uso rutinario)
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `reducer.py` `_maintenance` (`used = sum(g.until - max(g.start, horizon))` con `horizon = t - 24h`, y la concesión nueva se suma hacia adelante).
- Reproducción: `test_adv_0011_07_daily_maintenance_that_fits_every_24h_period_is_granted`.
  - Hay una ventana de 00:00 a 12:00 del día 1 y otra pedida a las 00:00 del día 2 por 12 h.
  - Ningún periodo de 24 h suma más de 12 h, pero la segunda no se concede: `state.maintenance` queda vacío.
- Impacto:
  - Contradice §6.3: "en cualquier periodo de 24 h, la suma de lo concedido … no pasa de `maintenance_max_s`. Una apertura que no cabe se concede recortada". Esta sí cabe.
  - Un mantenimiento diario a la misma hora se niega un día sí y otro no. Con el camión estacionado sin conductor, eso genera alarmas de entrada no autorizada.
- Corrección propuesta: calcular el máximo deslizante sobre los periodos que contienen la nueva concesión, o redefinir el tope en el plan y que ian lo decida.
- Estado: Abierto

### ADV-0011-08: el L4 de `kill -9` no ejercita tics, marcas de conflicto ni pasos con varios derivados

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación:
  - `tests/_support/projection_child.py`: `KINDS = ("power.main_lost", "power.main_restored")`, sin `tick`.
  - `tests/faults/test_projection_kill9.py`: llama a `derived_events(cause, step, edge(boot), 0)` sin `mark_id`.
- Reproducción: `test_adv_0011_08_l4_child_exercises_ticks_conflicts_and_multi_derived_steps`, que falla en `'.tick(' in source`.
- Impacto:
  - Cada paso del hijo produce un solo `security.state_changed`. Con eso, el L4 no puede detectar:
    - un fallo en la escritura parcial o la renumeración (`_renumber`);
    - el `kill -9` entre el commit del tic y su `catch_up`, que §6.7 exige;
    - la fórmula de ID con `mark_id` (S3B-17).
  - Si el hijo produjera marcas, el oráculo del padre calcularía IDs equivocados.
  - La fila de MATRIZ.md atribuye al L4 "reinicio sin derivados repetidos" sin que cubra esos casos.
- Corrección propuesta: un hijo que mezcle pánicos (pasos con varios derivados), conflictos `sequence_reused` y `tick`, y un oráculo que pase `mark_id`.
- Estado: Abierto

### ADV-0011-09: un P0 en conflicto "no confiable" mueve igual el reloj de reglas y aplica vencimientos

- Severidad: Baja (R25 ya registra el adelanto del reloj por fuentes; aquí se suma un evento que el propio plan declara no confiable)
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `reducer.py` `reduce`: el conflicto pasa por `replace(clock=max(...))` y `_expire` antes de `_damage`. SPRINT-03-PLAN §6.3: "Otro tipo P0 en conflicto solo aplica R-042 (su contenido no es confiable)".
- Reproducción: `test_adv_0011_09_untrusted_conflict_event_does_not_move_the_rule_clock`. Un `identity.authenticated` en conflicto con +2 h lleva `SUSPICIOUS` a `NORMAL` por R-006.
- Impacto: "solo aplica R-042" no se cumple, porque también aplica R-006, R-009 y R-040 por vencimiento.
- Corrección propuesta: no mover el reloj con un P0 en conflicto que no es pánico, o documentarlo en R25 y en §6.3.
- Estado: Abierto

### ADV-0011-10: ADR-0017 "Consecuencias" contradice a la implementación, y la propiedad excluye el caso por esa frase

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: ADR-0017 §Consecuencias, docstring de `apps/edge/src/guardian_edge/projection.py` y docstring de `tests/spec/test_projection_properties_spec.py`.
- Reproducción, las frases que se contradicen:
  - ADR-0017: "En vivo se aplica cuando la proyección la ve, que puede ser antes de filas que llegan después. Mientras la ventana siga abierta, el estado vivo y el de un replay pueden diferir en el orden de esas evidencias".
  - `projection.py`: "La evidencia de las ventanas abiertas es provisional: se aplica sobre el estado confirmado cada vez que se lee … Así el estado vivo es siempre el de reducir `reduction_stream` del mismo store."
  - Comprobación con una ventana de `tamper.detected` abierta (25 eventos y luego un `door.opened`): `state_hash(fold(initial, reduction_stream(store)))` es igual a `state_hash(live.state)` (`True`, `ALERT`). La implementación cumple el docstring, no el ADR.
  - Aun así, la propiedad "vivo = replay" se mantiene "por debajo del umbral de agregación … cuyo orden vivo puede diferir del de replay (ADR-0017, Consecuencias)". Queda sin cubrir con propiedades justo el caso que la implementación sí garantiza.
- Corrección propuesta: corregir el ADR y quitar la exclusión de la propiedad.
- Estado: Abierto

### ADV-0011-11: el plan §6.5 describe un salto de paso distinto del implementado

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: SPRINT-03-PLAN §6.5 y `projection.py` `_write`.
- Reproducción, las frases que se contradicen:
  - Plan: "Los derivados de un paso se escriben juntos … Si el primero ya está (`has_event`), el paso ya se escribió y se salta."
  - Código: comprueba cada derivado, escribe solo los que faltan y los renumera (`_renumber`). El propio `test_partly_written_step_writes_only_the_missing` describe el comportamiento del código.
- Impacto: el contrato del especificador y el código no coinciden. Junto con ADV-0011-04, el plan sugiere una garantía de atomicidad ("juntos") que el reintento por `REFUSED` rompe.
- Estado: Abierto

### ADV-0011-12: la migración 6 pone los pánicos en conflicto históricos al final y abre un `INCIDENT` al arrancar tras actualizar

- Severidad: Baja (dirección segura; todavía no hay datos de producción)
- Enfoque: A/H
- Veredicto: CONFIRMADO
- Ubicación: `sqlite_store.py` migración 6 (`UPDATE anomalies SET after_position = max(seq)`) y SPRINT-03-PLAN §6.4.
- Reproducción: copiar `tests/spec/fixtures/store_v5/journal.db*` a un directorio temporal, abrir el store y construir `LiveProjection`. Script: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/probe8.py`.
  - Las marcas quedan `[(3, panic e001), (3, panic e004)]`.
  - El estado vivo queda `INCIDENT DEGRADED`.
- Impacto: un pánico en conflicto de hace meses, ya atendido por otra vía, vuelve como incidente nuevo con la hora actual al actualizar el edge. El plan documenta el lugar de las filas viejas, pero no esta consecuencia.
- Corrección propuesta: documentarlo en ADR-0017 o en las notas de migración, o reducir las marcas viejas con su `occurred_at` en un tramo propio.
- Estado: Abierto

---

## Lo que intenté y no encontró problema

- **Divergencia vivo/replay por la compactación de latidos:** `device.heartbeat` está en `DERIVED_TYPES` y el reducer lo ignora. La compactación no borra filas que el reducer haya visto. Solo se borran latidos (`_SQL_DELETE_ROW` en `_retention.py`).
- **`journal_since` mientras `catch_up` escribe derivados:** el generador lee por bloques con `position > última`. Los derivados nuevos se ven como `_SKIPPED` y el cursor avanza. Lo comprobé leyendo el código; los tests del autor también lo cubren.
- **Marca con `after_position` menor que el cursor:** no puede ocurrir. `after_position` es el `max(seq)` del momento en que se registra, y el cursor nunca pasa de ese valor. `catch_up` es de un solo hilo y una escritura de derivados no crea anomalías, salvo el caso de ADV-0011-04.
- **Choque de IDs entre la marca `event_id_reused` y la fila original:** está resuelto con el prefijo `conflict:{mark_id}` (S3B-17).
- **Bucle infinito de tics por `next_deadline` sin decisión:**
  - Las fronteras de R-006 (`t - at < window`), R-040 (`>= limit`) y R-009 (`<`) coinciden con los plazos de `next_deadline`.
  - Con saturación en `END_OF_TIME` el tic no decide, pero `tick_until` sale porque `due >= before`.
- **Overlay de inundación:** el estado vivo es igual al de replay con una ventana abierta (ver ADV-0011-10).
- **R-043:** el desalojo solo ocurre con 32 puertas y un sensor nuevo, no con la reapertura del mismo sensor. Se limpia en `door.closed` y cuando el tope de fallas saca puertas. Sigue abierto V2-0010-03, ya registrado: un atacante llena el tope, cierra una puerta falsa y la salud vuelve a `HEALTHY` sin la puerta desalojada. El rastro queda en el journal y se borra del estado. No lo reporto como nuevo.
- **R-042:** `damage_event_ids` está acotado (64), no se vacía y `_update_health` lo respeta. Es el único camino a `HEALTHY`.
- **Tope de mantenimiento:**
  - No encontré cómo saltarlo con `existing`, con un `granted` vencido ni con la ventana inicial (`window_id=None`).
  - Encontré el problema opuesto, que concede de menos: ADV-0011-07.
- **El runner y el CLI:** `deterministic` exige `live_hashes == state_hashes`, y con `StoreError` al reabrir da `False`. Los escenarios S10 (t=130) y S11 son coherentes con el plan §6.3 y §6.7.
- **INV-01:** `projection.py` no tiene puerto de salida. Solo escribe en el store.

## Lo que no pude revisar y por qué

- **Mutación y cobertura:** no corrí mutmut ni la cobertura del 100 %, por el tiempo y porque no son de mi enfoque. La suite completa tampoco: corrí solo los 465 tests de la zona.
- **Carga (`tools/perf/journal_load.py`, `reducer_load.py`):** no la medí. Sí noté un costo posible: el arranque de `LiveProjection` vuelve a reducir todo el journal y llama a `validate_event` y `has_event` por cada derivado de cada paso. Con 1 millón de eventos eso puede pesar en el tiempo de arranque del edge. No lo medí, así que no lo reporto como hallazgo.
- **El L4 con 100 iteraciones:** no lo corrí, porque mi hallazgo ADV-0011-08 es sobre lo que el hijo no ejercita.
- **El bucle real de tics del edge, fuera del runner:** no existe en este PR (solo `tick_until` del runner), así que no hay nada que revisar.
