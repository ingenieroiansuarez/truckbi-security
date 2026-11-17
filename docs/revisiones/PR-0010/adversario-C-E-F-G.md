# Revisión adversarial PR #10 (feat/sprint-03-reducer-reglas), enfoques C, E, F y G

- Revisor: adversario C/E/F/G (sesión nueva, no soy el autor)
- Rama de tests: `adv/0010-cegf`, commit `ae1bd16`, archivo `tests/adversarial/test_adv_0010_cegf.py` (sin push)
- Comando: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; uv run pytest -q -p no:cacheprovider tests/adversarial/test_adv_0010_cegf.py`. Resultado real: **12 failed in 7.63s** (todos rojos a propósito).
- Diff revisado: `git diff a90dff4..HEAD`, que son los commits del Sprint 3 desde el merge de #9. `main...HEAD` arrastra 83 commits de sprints anteriores que no son de este PR.

---

### ADV-0010-51: un `occurred_at` del año 9999 envenena el journal (OverflowError en el reducer)

- Severidad: Alta
- Enfoque: E (y C)
- Veredicto: CONFIRMADO
- Ubicación: `packages/domain/src/guardian_domain/reducer.py`, `_identity_authenticated` (`run.t + timedelta(seconds=driver_session_s)`) y `_maintenance` (`run.t + timedelta(seconds=maintenance_max_s)`). El reloj se fija en `reduce` con `max(state.clock, event.occurred_at)`.
- Reproducción: `test_adv_0010_51_far_future_occurred_at_must_not_crash_the_reducer` y `test_adv_0010_51_schema_accepts_the_poison_timestamp`. Un `door.closed` desde `sensor_board` con `occurred_at: "9999-12-31T23:59:59Z"` pasa el schema (`$defs/utc` solo exige el formato) y el ingest, que no acota el futuro. Como `t = max(...)`, el reloj queda en 9999 para siempre. El siguiente `identity.authenticated` o `maintenance.window_opened` lanza `OverflowError: date value out of range` dentro de `fold`/`reduce_journal`.
- Impacto: un solo evento de una fuente con acceso al bus deja el journal envenenado sin vuelta atrás. Ningún replay vuelve a calcular el estado, tampoco el de un `panic.pressed` posterior. En el runner el escenario revienta; en el edge vivo (PR B) es un crash loop o un reducer detenido, es decir, una falla abierta. R25 registra el adelanto del reloj, pero solo por las ventanas que vencen antes; no cubre la caída del reducer.
- Corrección propuesta: acotar `occurred_at` en el ingest contra la hora de recepción y `clock_uncertainty_ms`. En el dominio, saturar las sumas de fechas (`min(datetime.max, ...)`) o rechazar en el borde los `occurred_at` fuera de rango. Agregar el caso a R25 y a T32.

### ADV-0010-52: el estado no está acotado (`doors_open`, `maintenance`, `sensors`) y el costo por evento es cuadrático

- Severidad: Media
- Enfoque: F
- Veredicto: CONFIRMADO
- Ubicación: `reducer.py`, `_door`, `_maintenance`, `_set_sensor` y `_detect_stuck_doors`. ADR-0016 §4 dice: "Así el estado está acotado (un replay de 1 millón de eventos no crece en memoria)".
- Reproducción: tres tests `test_adv_0010_52_*`. Con 5000 `door.opened` de `sensor_id` distintos (el patrón `id` no los limita), `len(doors_open) == 5000`, y `doors_open` nunca vence. Lo mismo con 5000 `window_id` distintos en `maintenance`. Tiempos medidos de `fold`: 2000/4000/8000 puertas tardan 0,16/0,58/3,47 s y 2000/4000/8000 ventanas tardan 0,41/1,57/7,05 s. Con 8000 puertas abiertas, un `reduce` más cuesta unas 147 veces lo que cuesta con 10 (medición ruidosa por la corrida de mutación concurrente).
- Impacto: una fuente comprometida o defectuosa degrada la evaluación de reglas hasta salirse de P1 (p95 ≤ 500 ms) y hace crecer la memoria sin límite, sin que la carga actual lo detecte (ver ADV-0010-60). Contradice ADR-0016 §4.
- Corrección propuesta: un límite duro de sensores y ventanas distintos en el estado (como `ASSOCIABLE_LIMIT` y `CLOSED_LIMIT`), que el exceso cuente como anomalía de salud y que una puerta abierta venza. Agregar al perfil `replay` una mezcla con identificadores distintos.

### ADV-0010-53: reabrir el mismo `window_id` alarga la ventana de mantenimiento sin límite

- Severidad: Media
- Enfoque: C
- Veredicto: CONFIRMADO
- Ubicación: `reducer.py`, `_maintenance`: quita la ventana con el mismo `window_id` y crea otra con `until = min(expires_at, t + maintenance_max_s)`.
- Reproducción: `test_adv_0010_53_reopening_the_same_window_cannot_exceed_12_hours`. Se abre la ventana `wid` en t=0 h y se reabre en t=11, 22 y 33 h. En t=40 h un `door.opened` desatendido deja la seguridad en `NORMAL`; se esperaba `ALERT`.
- Impacto: ADR-0010 regla 7 dice: "ninguna ventana de mantenimiento puede durar más de 12 horas". Con esto, una ventana dura indefinidamente y suprime R-002 y R-005 (puerta y corte de energía desatendidos). La firma del canal no existe hasta el Sprint 4, así que basta con poder emitir `maintenance.window_opened` (source `edge`).
- Corrección propuesta: guardar la apertura original por `window_id` y medir el límite desde ella. Definir aparte si se permite encadenar ventanas distintas y con qué tope acumulado.

### ADV-0010-54: una evidencia de otra clase en `ALERT` o `INCIDENT` se pierde sin ninguna decisión

- Severidad: Media
- Enfoque: C
- Veredicto: CONFIRMADO
- Ubicación: `reducer.py`, `_escalate`, rama `elif run.state.security in (ALERT, INCIDENT)`. Si no hay un incidente abierto de esa clase, no hace nada. SPRINT-03-PLAN §4.4 dice: "En `ALERT` e `INCIDENT` la evidencia nueva se agrega como fuente del incidente abierto de su clase (o abre uno de otra clase)".
- Reproducción: `test_adv_0010_54_new_evidence_of_other_class_in_incident_is_not_dropped`. Pánico en t=1 da `INCIDENT`. Un `tamper.detected` `wire_cut` en t=700, con la evidencia del pánico ya vencida, devuelve `decisions == ()` y ningún incidente lo lleva como fuente.
- Impacto: el operador nunca ve el tamper. En `NORMAL` el mismo evento sí deja traza (sube a `SUSPICIOUS`); en el estado más grave desaparece. Después del cierre del pánico el plazo de `RECOVERY` corre como si no hubiera pasado nada, porque esa evidencia ya venció.
- Corrección propuesta: abrir un incidente de la clase nueva, o al menos emitir un `IncidentUpdated` sobre el incidente abierto con la fuente nueva, como dice el plan.

### ADV-0010-55: un tamper agregado con `sensor_ids` de dos sensores cuenta como una sola evidencia

- Severidad: Media
- Enfoque: C, G
- Veredicto: CONFIRMADO
- Ubicación: `reducer.py`, `_tamper`: la clave es `("tamper", sensor_id)` del sobre; `aggregate.sensor_ids` se ignora.
- Reproducción: `test_adv_0010_55_aggregated_tamper_from_two_sensors_is_two_evidences`. Con un `aggregate_tamper` que trae `sensor_ids: ["enc-1","enc-2"]` y `other_sensor_events: 20`, la seguridad queda en `SUSPICIOUS`; se esperaba `ALERT` por R-004, que pide dos evidencias independientes.
- Impacto: justo en una inundación de tamper (ataque probable), la agregación del store junta dos fuentes independientes en una y baja la severidad. El plan deja para el PR B "un `tamper.detected` agregado cuenta como evidencia desde su ventana (ADV-0005-56)", pero el reducer de este PR ya reduce journals con agregados y la regla de clave no los contempla.
- Corrección propuesta: una clave por cada `sensor_id` de `aggregate.sensor_ids`, con su test de especificación, o declarar explícitamente la exclusión en SPRINT-03-PLAN §4.4 con un test que la fije.

### ADV-0010-56: `identity.failed.attempt_count` (obligatorio en el contrato) se ignora

- Severidad: Baja
- Enfoque: G
- Veredicto: PLAUSIBLE. El comportamiento está reproducido, pero el significado de `attempt_count` no está definido en PROTOCOLO_EVENTOS.
- Ubicación: `reducer.py`, `_attempts`: solo usa `aggregate.count`, y si no viene cuenta 1.
- Reproducción: `test_adv_0010_56_locked_out_with_attempt_count_counts_as_repeated_failure`. Un `identity.failed` con `reason: locked_out` y `attempt_count: 1000000` deja la seguridad en `NORMAL`.
- Impacto: un lector que avisa una sola vez con el conteo acumulado (o con `locked_out`) nunca llega al umbral de ADR-0010 regla 2.
- Corrección propuesta: definir en el contrato si `attempt_count` es acumulado u ordinal y usarlo en el reducer, o retirarlo del contrato.

### ADV-0010-57: la pérdida de señal baja la seguridad y queda como causa de un cierre (contradice ADR-0010 regla 2 y el plan §5); el test de INV-02 congela el tiempo

- Severidad: Media
- Enfoque: C (y test que no verifica lo especificado)
- Veredicto: CONFIRMADO
- Ubicación: `reducer.py`, `_expire`, que corre R-006 y R-009 con la causa `[event.event_id]` sea cual sea el tipo. El test está en `tests/invariants/test_reducer_invariants.py::test_inv02_signal_loss_never_changes_security_or_evidence`: genera `delta` y lo descarta (`del delta`), con el comentario "Sin tiempo nuevo: los vencimientos no se mezclan con la señal".
- Reproducción: hay dos tests.
  - `test_adv_0010_57_signal_loss_alone_does_not_change_security`: un tamper en t=1 da `SUSPICIOUS`; un `connectivity.cellular_lost` en t=700 da `NORMAL` y cambia la evidencia.
  - `test_adv_0010_57_signal_event_is_never_the_cause_of_closing_an_incident`: después del primer `close`, un `gnss_lost` en t=5000 aparece en `cause_event_ids` del `incident.updated` `closed` (R-009).
- Frases que se contradicen:
  - ADR-0010 regla 2: "cambia **solo** la conectividad y deja la seguridad como estaba".
  - SPRINT-03-PLAN §5: "ninguna secuencia de `connectivity.*` (en cualquier orden y número, desde cualquier estado alcanzable) cambia la seguridad ni la evidencia". El test de propiedades no prueba esa frase.
- Impacto: no lleva a `ALERT`, así que no rompe INV-02 en su lado peligroso. Pero la traza INV-03 atribuye bajadas y cierres a eventos de señal, y el test de propiedades da una cobertura que no existe. Con R25, un evento de señal con hora adelantada desarma un `SUSPICIOUS`.
- Corrección propuesta: atribuir los vencimientos a un tic o vencimiento explícito (latido, PR B) y no al evento de señal, o reescribir regla 2 y §5. En cualquier caso, que el test use `delta`.

### ADV-0010-58: ADR-0016 contradice el plan y el código sobre la acción sobre un incidente cerrado

- Severidad: Baja
- Enfoque: G
- Veredicto: CONFIRMADO (cita)
- Ubicación y cita:
  - ADR-0016 §Decisión 4: "una acción sobre un incidente cerrado es `unknown_incident`".
  - SPRINT-03-PLAN §4.4: "`incident_id` de un incidente ya `closed`: `ActionRejected(incident_not_open)` … Un `incident_id` que nunca existió, o un cerrado más viejo que esos 64: `ActionRejected(unknown_incident)`".
  - El código (`_action`, que consulta `closed_ids`) hace lo del plan.
- Corrección propuesta: corregir ADR-0016 §4.

### ADV-0010-59: el reducer mezcla eventos de otro tenant, vehículo o dispositivo; un `close` ajeno cierra el incidente propio

- Severidad: Media
- Enfoque: E (cruce de tenant)
- Veredicto: CONFIRMADO a nivel de `reduce_journal`. El efecto en el edge vivo es PLAUSIBLE.
- Ubicación: `apps/edge/src/guardian_edge/reduction.py`, `to_input_event`, que descarta `tenant_id`, `vehicle_id` y `device_id`; `InputEvent` no los tiene. El ingest tampoco los verifica: `grep vehicle_id apps/edge/src/guardian_edge/ingest.py` no da resultados.
- Reproducción: `test_adv_0010_59_events_of_another_vehicle_do_not_close_this_incident`. Un pánico de `veh-a` da `INCIDENT`. Dos `incident.action` `close` de `tenant-veh-b`/`veh-b` con el `incident_id` de `veh-a` (predecible: uuid5 del `event_id`) dejan el estado final en `NORMAL`.
- Impacto: cualquier evento de otra identidad que llegue al journal (fuente comprometida, error de aprovisionamiento) actúa sobre el estado de este vehículo, incluido el cierre. R23 ya reconoce que una fuente con varios dispositivos existe "si está comprometida", pero ninguna defensa del dominio ni del puente lo filtra, y T32 no lo menciona.
- Corrección propuesta: fijar la identidad del vehículo en `GuardianState.initial` (o en el puente) y rechazar o ignorar, con una anomalía, los eventos de otro `tenant_id`/`vehicle_id`; un `incident.action` debería exigirlo sí o sí.

### ADV-0010-60: la carga del reducer no aplica la regla de regresión de G19, su umbral es irreal y la mezcla no ejercita el crecimiento

- Severidad: Media
- Enfoque: F
- Veredicto: CONFIRMADO (cita y medición)
- Ubicación: `tests/load/test_reducer_load.py` y `tools/perf/reducer_load.py`
- Evidencia:
  - QUALITY_GATES §0 dice: "**Regresión:** se compara la mediana de 5 repeticiones contra la línea base; falla si empeora más de 10 %…", y G19 exige "Umbrales de la §3 ×2 … ; regla de regresión de la §0". `test_reducer_load.py` no lee `perf/baselines/reducer-rules.json` ni `reducer-replay.json`. `tests/load/test_validation_smoke.py` sí aplica la regla.
  - El umbral es p95 ≤ 1,0 s (500 ms ×2) para un `reduce` puro, cuya línea base es p95 = 0,000107 s: unas 9000 veces de margen. Una regresión de tres órdenes de magnitud pasa en verde.
  - `_MIX` usa siempre `door-1`, `enc-1` y `panic-1`, así que nunca toca las colecciones que crecen (ADV-0010-52). `evidence_in_state <= 256` y la RSS acotada se cumplen por construcción de la mezcla.
- Corrección propuesta: aplicar la regla de la §0 contra las líneas base y agregar un perfil con identificadores distintos y ventanas reabiertas.

---

## Lo que intenté y no encontró problema

- **Cierre sin operador, coacción y transiciones prohibidas.** Corrí un fuzzer propio, sin hypothesis: 8000 semillas × 150 eventos, con mezcla de puertas, pánico, tamper, energía, identidad, movimiento, mantenimiento, conectividad y acciones `incident.action` aleatorias (actor, canal, sesión, ids existentes, cerrados o inventados), con saltos de tiempo de 0 a 2000 s. Comprobé:
  - que ningún `closed` deja de apuntar a un `close` de operador por `remote_signed`;
  - que ningún `recovery` o `closed` nace de una acción de conductor;
  - que no hay bajada desde `ALERT`/`INCIDENT` salvo a `RECOVERY` por una `incident.action`;
  - que no hay `RECOVERY` con incidentes abiertos, ni `ALERT`/`INCIDENT` sin incidente abierto;
  - que ninguna causa es un evento inexistente, y que no hay excepciones con payloads válidos.

  No apareció ningún contraejemplo. `TransitionForbiddenError` nunca se disparó.
- **Derivados inyectados** (`security.state_changed`, `incident.*`, `device.*`): se ignoran.
- **`close` duplicado**: da `duplicate_action`. **`close` por `local` o de conductor**: da `not_authorized`, en el schema y en el dominio.
- **Límites duros de `RuleConfig`**: tipos `bool` y valores fuera de rango se rechazan. No hay forma de desactivar R-001.
- **Números `2.0` en el payload** (`config_version`, `count`): `validate_event` los normaliza a `int`, así que no envenenan `_config` ni `_attempts`.
- **`state_hash`**: escape de cadenas, `bool` frente a `int`, `None` frente a `"null"`, fechas siempre UTC. No encontré colisiones construibles.
- **`security_never` del runner**: solo mira el estado al final de cada paso. Comprobé que los estados intermedios dentro de un paso solo pueden ser `NORMAL` (R-006 y R-009 se aplican antes del evento), y `NORMAL` siempre está en `seen` por el estado inicial. No hay falso verde.
- **INV-01**: el reducer no tiene decisiones de actuación. `EXPECT_CONSTANTS` sale del schema y el runner no escribe el nombre de la clave.
- **Orden del journal**: `replay()` va por `position`, y el inbox ya reordena por secuencia.

## Lo que no pude revisar y por qué

- No corrí la suite completa, la mutación ni la carga de 1 millón de eventos: hay otra corrida de mutación en la máquina, las mediciones salen ruidosas y la de ADV-0010-52 está tomada con ese ruido. Tampoco corrí SAST o auditoría con semgrep ni osv, porque la red está bloqueada.
- No revisé el canal firmado del operador (Sprint 4), el edge vivo ni la proyección con derivados (PR B), salvo lo que se deduce del puente `reduction.py`.
- No verifiqué escenario por escenario que S01–S21 tengan las expectativas correctas frente a ESCENARIOS.md (es enfoque del otro adversario).
- La semántica de `attempt_count` (ADV-0010-56) no está documentada; por eso queda como PLAUSIBLE.
