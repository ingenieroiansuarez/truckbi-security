# Revisión adversarial PR-0011 (Sprint 3, PR B): enfoques C, E, F y G

- Rama revisada: `feat/sprint-03-reducer-journal` (HEAD `9e98c9d`). El `main` local está en `bd6189d`, muy por detrás, así que `git diff main...` trae 330 archivos. El diff propio del PR B es `git diff e16a2c8...feat/sprint-03-reducer-journal` (57 archivos), donde `e16a2c8` es el merge del PR #10. Revisé ese.
- Worktree: `/tmp/claude-0/adv-0011-cefg`, rama `adv/0011-cefg`, **commit `362e74d`**. No hice push.
- Tests: `/tmp/claude-0/adv-0011-cefg/tests/adversarial/test_adv_0011_cefg.py`, 9 tests, todos `xfail(strict=True)`.
- No modifiqué código de producción.

## Comandos ejecutados y resultados reales

Antes de cada `uv`: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run --frozen pytest tests/unit/edge/test_projection.py -q -x -p no:cacheprovider --no-cov` | `39 passed in 2.35s` (base sana) |
| `uv run --frozen ruff format --check tests/adversarial/test_adv_0011_cefg.py && uv run --frozen ruff check tests/adversarial/test_adv_0011_cefg.py` | `1 file already formatted` / `All checks passed!` |
| `uv run --frozen mypy` | `Success: no issues found in 25 source files` |
| `uv run --frozen pytest tests/adversarial/test_adv_0011_cefg.py -p no:cacheprovider --no-cov -q` | `9 xfailed in 37.50s` |
| `uv run --frozen pytest tests/adversarial/test_adv_0011_cefg.py -p no:cacheprovider --no-cov -q --runxfail --tb=line` | 9 failed, cada uno en la aserción prevista (detalle en cada hallazgo) |

No corrí la suite completa ni la mutación.

---

### ADV-0011-51: un evento ajeno con el `device_id` del edge y `sequence` máxima detiene la proyección viva y no la deja volver a arrancar
- Severidad: **Crítica**
- Enfoque: E (también C)
- Veredicto: CONFIRMADO
- Ubicación:
  - `apps/edge/src/guardian_edge/projection.py:322`: `"sequence": first_sequence + len(out)`, con `first_sequence = store.next_sequence(edge.device_id)`.
  - `projection.py:403-420`: `catch_up` asigna `_committed` antes de `_write`.
  - `projection.py:424-449`: `tick` usa la misma secuencia.
- Reproducción: `test_adv_0011_51_foreign_event_with_edge_device_and_max_sequence_stalls_projection`. Con `--runxfail`: `guardian_contracts.errors.ContractViolation: $.sequence: entero fuera del rango admitido`.
  - Una fuente cualquiera manda un `connectivity.gnss_lost` válido con `device_id="sim-edge-01"` y `sequence=9007199254740991`. El schema lo admite: "`source`/`device_id` son coherencia, no autenticación".
  - Desde entonces `next_sequence(edge)` vale 2^53. El siguiente `derived_events` (el de un `panic.pressed`) no pasa la validación y `catch_up` lanza.
  - Al reiniciar, `LiveProjection.__init__` vuelve a llamar `catch_up` y lanza igual: el edge no arranca.
- Impacto:
  - Un solo evento deja al edge sin proyección viva. Un pánico posterior nunca genera `incident.created` en el journal ni se ve en vivo.
  - La secuencia propia del edge es un recurso que cualquier fuente puede ocupar. Lo mismo vale para `tick` (no se escriben más tics).
  - Con secuencias no máximas, el atacante también puede intercalar eventos falsos con el `device_id` del edge, indistinguibles de sus derivados.
- Corrección propuesta:
  - El store rechaza (y registra como anomalía) cualquier evento recibido por la ingesta con el `device_id` del edge, o con tipo derivado o `clock.tick` desde un canal que no sea el del edge.
  - La proyección no debe morir por un derivado inválido: tiene que fallar cerrado de forma visible (salud `FAULT`) y seguir reduciendo.

### ADV-0011-52: `has_event` solo mira el `event_id`, así que un evento ajeno con el ID de un derivado suprime el `incident.created` de un pánico
- Severidad: **Alta**
- Enfoque: E (también C, por INV-03)
- Veredicto: CONFIRMADO (el mecanismo). Explotarlo exige conocer el `event_id` de la causa antes de que se reduzca: es trivial si la causa la manda el propio atacante, y en otro caso hay que olfatear el bus y ganar una carrera.
- Ubicación: `projection.py:462-467`. `missing = [e for e in events if not self._store.has_event(e.event_id)]; if not missing: return`. El ID es `uuid5(NS_DERIVED, f"{cause}:{i}")` y `NS_DERIVED` es una constante pública.
- Reproducción: `test_adv_0011_52_preempted_derived_ids_suppress_incident_created`. Antes del pánico se envían 6 eventos de `evil-01` con `event_id = uuid5(NS_DERIVED, f"{panic_id}:{i}")`. El estado queda en `INCIDENT`, pero el journal no tiene ningún `incident.created`. Falla en `AssertionError: el incidente abierto en el estado no tiene incident.created en el journal`.
- Impacto:
  - Hay un incidente abierto en el edge sin registro en el journal: viola INV-03 y nunca llega a la nube.
  - Con un solo ID adelantado, el resto se renumera y sí se escribe. Con todos, se suprime todo.
- Corrección propuesta: dar el paso por escrito solo si la fila encontrada es del edge (`device_id` y `source` del edge) y tiene `causation_id == cause`. Si no, registrar una anomalía o salud `DEGRADED`, y escribir los derivados con otro ID (por ejemplo, con un secreto por instalación en el namespace).

### ADV-0011-53: el ID del `clock.tick` es predecible; adelantarlo bloquea todos los plazos y `tick()` dice que escribió
- Severidad: **Alta**
- Enfoque: E (también C)
- Veredicto: CONFIRMADO. Hace falta conocer `device_id`, `boot_id` y la secuencia siguiente del edge. Los tres aparecen en cualquier derivado ya escrito. En el runner, además, el `boot_id` del edge es el de los sensores (`store.boots()[-1]`).
- Ubicación: `projection.py:424-449`, `uuid5(NS_TICK, f"{device}:{boot}:{sequence}")`. `self._store.receive(tick)` no revisa el recibo y devuelve `True` siempre.
- Reproducción: `test_adv_0011_53_preempted_tick_id_blocks_every_deadline`.
  - Hay una puerta abierta en marcha (plazo R-040 en t=120 s). Un `ignition.changed` de `evil-01`, sin efecto en las reglas, llega con el ID del tic siguiente.
  - Tres `tick()` devuelven `[True, True, True]`, pero el sensor nunca pasa a `STUCK`: falla en `assert None is <SensorStatus.STUCK>`.
  - Cada tic queda como anomalía `event_id_reused` y la secuencia no avanza, así que el ID se repite para siempre.
  - En el runner, `tick_until` daría las 1024 vueltas y lanzaría `RuntimeError`.
- Impacto: sin eventos nuevos no vence nada (R-040, R-006 ni R-009). Es justo lo que el `clock.tick` venía a resolver (ADR-0017 decisión 2). Además el que llama recibe un `True` falso.
- Corrección propuesta: comprobar `ReceiptStatus` en `tick` y devolver `False` o señalar salud ante un `CONFLICT`. Con un `CONFLICT`, consumir la secuencia o derivar el ID de algo que no se pueda adelantar. Reservar el `device_id` del edge (ver ADV-0011-51).

### ADV-0011-54: un `connectivity.*` con `occurred_at` futuro envenena `link_seen` y ciega el enlace
- Severidad: Media
- Enfoque: C (también E)
- Veredicto: CONFIRMADO
- Ubicación: `packages/domain/src/guardian_domain/reducer.py:575`, `if link in seen and at < seen[link]: return`.
- Reproducción: `test_adv_0011_54_future_dated_signal_event_blinds_the_link`. Llega un `connectivity.restored` (celular) con fecha 2099, y luego un `cellular_lost` con el reloj de reglas ya en t=20 s. La conectividad queda `ONLINE`: falla en `assert <ConnectivityState.ONLINE> is <ConnectivityState.DEGRADED>`.
- Impacto:
  - Basta un módem con el RTC adelantado, o un atacante, para que ninguna pérdida real de ese enlace se aplique más. Con un `*_lost` futuro pasa lo contrario: ningún `restored` se aplica.
  - ADV-0010-57 decidió que un evento de señal no mueve el reloj justamente para acotar el daño de un `occurred_at` futuro. `link_seen` reabre ese vector, fuera de lo que R25 describe ("adelanta el reloj del reducer").
  - No rompe INV-02: no escala nada.
- Corrección propuesta: comparar con un orden que el emisor no controle (posición de commit o secuencia por dispositivo), o acotar `seen[link]` con el reloj de reglas (`min(at, state.clock + tolerancia)`). Además, registrarlo en R25.

### ADV-0011-55: `catch_up` y `health` decodifican todas las anomalías en cada llamada; una inundación de P0 en conflicto (sin tope) pasa el presupuesto de P1
- Severidad: **Alta**
- Enfoque: F (también E)
- Veredicto: CONFIRMADO
- Ubicación:
  - `projection.py:407`: `self._store.p0_conflict_marks()` en cada `catch_up`, que decodifica toda la tabla `anomalies` (`sqlite_store.py:1218`).
  - `projection.py:200`: `store.p0_conflicts()` en cada lectura de `health`.
  - `sqlite_store.py`, `_anomaly`: los P0 que no son de inundación no tienen `ANOMALY_FULL_LIMIT`.
- Reproducción: `test_adv_0011_55_conflict_flood_makes_every_catch_up_slow`. Con 1500 `panic.pressed` que reusan un `event_id`, un `catch_up` sin nada nuevo más una lectura de `health` tardan **1876 ms** y **1950 ms** (dos corridas), contra un umbral de 500 ms. En una sonda aparte (no queda en la rama):

  | Anomalías | `catch_up` sin nada nuevo | `health` |
  |---|---|---|
  | 500 | 302 ms | 306 ms |
  | 2500 | 1691 ms | 1614 ms |
  | 7500 | 4662 ms | 4714 ms |

- Impacto:
  - El costo es lineal en las anomalías y lo paga cada lote. Un atacante sin credenciales lo hace crecer hasta llenar el espacio general.
  - Un pánico real llega con segundos de demora a la proyección. P1 (QUALITY_GATES) exige evaluación de reglas p95 ≤ 500 ms y evento persistido p95 ≤ 2 s.
- Corrección propuesta:
  - Leer solo las marcas nuevas (`WHERE id > ?` con el cursor) y llevar contadores incrementales para `store_health`.
  - Dar a los P0 en conflicto que no son pánico un tope por tipo, contado como desborde.

### ADV-0011-56: `catch_up` lee las marcas y el journal en dos lecturas sin instantánea común; con un escritor concurrente, el estado vivo difiere del replay (INV-04)
- Severidad: **Alta**
- Enfoque: F (también C)
- Veredicto: CONFIRMADO con una intercalación simulada. Que ocurra en producción depende de que la ingesta escriba en otro hilo. El store lo admite (`check_same_thread=False` con mutex) e `IngestPipeline` tiene su propio hilo escritor.
- Ubicación: `projection.py:407-408`. Primero `p0_conflict_marks()`, después `journal_since(...)`, cada una en su propia lectura.
- Reproducción: `test_adv_0011_56_mark_registered_between_reads_breaks_live_equals_replay`.
  - Un envoltorio del store confirma, entre las dos lecturas, un `tamper.detected` en conflicto (t=30 días) y después un `door.opened` con conductor en sesión.
  - En vivo se reduce la puerta antes que la marca: estado `NORMAL`.
  - El replay de `reduction_stream` pone la marca antes: la sesión ya venció, la puerta es desatendida y el estado es `ALERT`.
  - Falla en `assert <SecurityState.NORMAL> is <SecurityState.ALERT>`.
- Impacto: el edge vivo puede perder un `ALERT` que el replay del mismo store sí da. Rompe ADR-0017 decisión 1 ("igual en vivo y en replay") e INV-04, y los derivados escritos en vivo no coinciden con el replay.
- Corrección propuesta: leer marcas y filas en una sola transacción de lectura, o acotar la lectura del journal a `position <= max(seq)` tomado junto con las marcas.

### ADV-0011-57: un pánico en conflicto abre un incidente con el `incident_id` de un incidente ya cerrado
- Severidad: Media
- Enfoque: C (también G)
- Veredicto: CONFIRMADO. El impacto en la nube es PLAUSIBLE: el mock de nube llega en el Sprint 4.
- Ubicación: `reducer.py:454`, `incident_id=uuid5(INCIDENT_NAMESPACE, f"{run.event.event_id}:{rule_id}")`, junto con ADR-0017 decisión 4 (el pánico en conflicto aplica R-001).
- Reproducción: `test_adv_0011_57_conflict_panic_reuses_incident_id_of_closed_incident`. Pánico, el operador lo cierra dos veces (R-007 y R-008) y el estado vuelve a `NORMAL`. Después llega un pánico de otro botón con el mismo `event_id` y queda `INCIDENT`. El journal tiene dos `incident.created` con `incident_id` `8d6d739e-…` repetido, y ese ID también está en `closed_ids`.
- Impacto:
  - Un botón que reinicia su generador de IDs (como `DeterministicIdGenerator`), o un atacante, produce un `incident.created` para un incidente que la nube ya tiene cerrado.
  - Con la idempotencia de INV-05, un receptor puede descartarlo como duplicado y perder el pánico.
- Corrección propuesta: derivar el `incident_id` de un evento en conflicto incluyendo la marca (`mark_id`), como ya se hace con los IDs de sus derivados (S3B-17).

### ADV-0011-58: `LiveProjection` guarda todos los `Step` para siempre (memoria sin tope)
- Severidad: **Alta**
- Enfoque: F
- Veredicto: CONFIRMADO
- Ubicación: `projection.py:419`, `self._steps.append(step)`, y la propiedad `steps`, que copia todo a una tupla en cada lectura.
- Reproducción: `test_adv_0011_58_live_projection_memory_grows_with_every_event`.
  - Con tracemalloc, de 1000 a 2500 `ignition.changed` reducidos: `246736 -> 764564 bytes`, contra un umbral de crecimiento menor al 5 %.
  - La sonda dio unos **330 bytes retenidos por evento**, lineal.
- Impacto: a 50 eventos/s durante 72 h (unos 13 M eventos) son del orden de 4 GB. Viola "RAM estable (crecimiento < 5 % tras calentamiento)" de P1.
- Corrección propuesta: no retener los pasos (o solo un anillo acotado). El replay ya da los pasos cuando hacen falta.

### ADV-0011-59: `flood_evidence` no filtra por identidad; una inundación de `tamper.detected` de otro vehículo pone en `ALERT` al vehículo del edge
- Severidad: **Alta**
- Enfoque: E (cruce de identidad; también C)
- Veredicto: CONFIRMADO
- Ubicación: `projection.py:150-170`. Recorre `store.open_flood_windows()` sin ningún `owner`, y `FloodWindow` no guarda `tenant_id` ni `vehicle_id` (`_retention.py:263`).
- Reproducción: `test_adv_0011_59_foreign_vehicle_tamper_flood_becomes_local_evidence`. Llegan 40 `tamper.detected` de `other-tenant/other-vehicle-99`. El estado confirmado queda `NORMAL`, porque las filas sí se filtran por `owner`. El estado vivo, `live.state`, queda **`ALERT`**: falla en `AssertionError: ALERT`.
- Impacto:
  - `LiveProjection.state` y `health` dan una alerta falsa a partir de eventos de otra identidad, contra ADV-0010-59, que filtra eventos de otra identidad.
  - El replay del runner también aplica `flood_evidence` al final, y el filtro `owner` no la cubre.
- Corrección propuesta: guardar la identidad en la ventana (o una ventana por `(tenant, vehicle)`) y filtrar en `flood_evidence` con el mismo `owner` que `_reducible`.

---

## Lo que intenté y no encontró problema

- **INV-01:** `projection.py` no importa nada de red, serie ni Teltonika, y no tiene puerto de salida. `clock.tick` y los derivados solo van al store.
- **INV-02:**
  - `next_deadline` solo considera R-006 (baja de nivel), R-040 (salud) y R-009 (cierre tras el `close` del operador). Ningún tic escala la seguridad.
  - Los eventos de señal siguen sin mover el reloj.
  - Con un conflicto, solo un pánico escala; los demás tipos P0 solo pesan en la salud (R-042).
- **El conductor no cierra:** R-007 y R-008 siguen exigiendo `operator` y `remote_signed`. R-009 sigue exigiendo el `close` previo, y la causa del cierre por plazo ahora es el tic.
- **Fronteras de `next_deadline` contra `_expire`:** R-006 (`<` contra vencido), R-009 (`<`) y R-040 (`>=`) son coherentes. Un tic exactamente en el plazo produce decisión.
  - Excepción no explotable: con el reloj en `END_OF_TIME`, el plazo saturado no se alcanza. Solo ocurre si `now >= END_OF_TIME`.
- **Tope acumulado de mantenimiento:** la suma en cualquier periodo de 24 h queda ≤ `maintenance_max_s`. Revisé el argumento del horizonte deslizante; reabrir no alarga y 32 concesiones bloquean.
- **R-043 / V2-0010-03:** coincide con lo que el plan declara abierto para ian.
- **Orden de las marcas en un solo hilo:** `after_position` se toma de `sqlite_sequence`, así que no baja con la compactación. Una marca con `after_position` igual al cursor va en el mismo lugar en vivo y en replay.
- **Kill -9 entre un tic y su reducción:** el tic queda en el journal y el reinicio lo reduce.
- **Kill -9 entre la recepción y `process_inbox`:** se escribe un tic de más, sin efecto.
- **G (contratos):**
  - `clock.tick` exige versión ≥ 1.2 (patrón `^1\.(0|[1-9][0-9]{0,2})$` y `not enum [1.0, 1.1]`), solo fuente `edge` y payload cerrado.
  - El schema de escenarios lo admite con fuente `edge`.
  - ADR-0012 y PROTOCOLO_EVENTOS se actualizaron; `link` sigue siendo un enum de dos valores.
  - La migración 6 asigna a las anomalías viejas la última posición, como dice el plan.

## Lo que no pude revisar y por qué

- **Mutación:** no la corrí; tarda horas en este entorno, según las notas operativas.
- **Suite completa y carga oficial:** no las corrí. Verifiqué que **ningún test de carga ni `tools/perf` usa `LiveProjection`**: `grep -rln LiveProjection tests/load tools` no devuelve nada. Así, el gate P1 (QUALITY_GATES, "seguridad y carga en cada sprint") no mide el camino nuevo, lo que agrava ADV-0011-55 y ADV-0011-58.
- **Incidentes provisionales de inundaciones locales:** cuando la inundación es del propio vehículo, el estado vivo puede mostrar `ALERT` sin `incident.created` en el journal durante hasta `flood_window_s` (600 s). Al cerrarse la ventana, el incidente confirmado nace con otro `incident_id`, porque el evento causa es distinto. ADR-0017 solo registra la diferencia de orden. Lo dejo como PLAUSIBLE (Baja/Media) sin test, para que ian decida si es aceptable bajo INV-03.
- **Concurrencia real con `IngestPipeline` más proyección en hilos distintos:** no existe todavía el cableado del edge real. ADV-0011-56 se reprodujo con una intercalación determinista.