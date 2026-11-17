# Informe adversarial PR-0010, enfoques A (corrección), B (calidad de los tests) y H (documentación)

- Revisor: adversario A+B+H (subagente nuevo; no soy el autor)
- Rama revisada: `feat/sprint-03-reducer-reglas` (PR #10). El diff efectivo del Sprint 3 es `a90dff4..HEAD`. `main...HEAD` incluye también los Sprints 1 y 2, que no ataqué.
- Rama de tests: `adv/0010-ab`, commit `814ba36` en el worktree `/tmp/claude-0/adv-ab`, sin push.
- Archivo de tests: `/tmp/claude-0/adv-ab/tests/adversarial/test_adv_0010_ab.py`. Tiene 12 tests, todos `xfail(strict=True)`.
  - `uv run pytest -q -p no:cacheprovider tests/adversarial/test_adv_0010_ab.py` → `12 xfailed`.
  - Con `--runxfail` → `12 failed`. Cada uno falla en la aserción del hallazgo; revisé cada traza.
  - `ruff check` y `ruff format --check` limpios.
  - `pytest tests/invariants tests/unit/domain tests/unit/edge tests/spec/test_reducer_*.py tests/adversarial/test_adv_0010_ab.py` → código de salida 0, con mi archivo incluido.
- `uv run guardian scenario run SNN` para S01–S07, S10, S11, S12 y S21: todos devuelven código 0.

## Hallazgos

### ADV-0010-01: una sola lectura repetida en RECOVERY vuelve a abrir ALERT
- Severidad: Media. Enfoque: A y H. Veredicto: CONFIRMADO.
- Ubicación: `packages/domain/src/guardian_domain/reducer.py`, en `_escalate` (rama `_distinct_keys(run) >= 2`) y `_close`. La evidencia vigente no se toca al cerrar.
- Reproducción: `test_adv01_single_repeat_evidence_in_recovery_does_not_reopen`.
  1. Un tamper de s1 en t=0 y otro de s2 en t=10 llevan a `ALERT` por R-004.
  2. El `close` del operador lleva a `RECOVERY`.
  3. Un tamper repetido del **mismo** s1 en t=30 vuelve a `ALERT` por R-004 y abre un incidente nuevo. Resultado real: `[ALERT]`.
- Contradicción con el plan. SPRINT-03-PLAN §4.4 dice: «En `RECOVERY`, una evidencia sola reinicia el plazo y no cambia el estado». La clave `("tamper","s1")` ya estaba vigente, así que la lectura no es evidencia independiente nueva. Lo que reabre el incidente son las evidencias de antes del cierre, que siguen contando. Pasa lo mismo después de R-008 → `NORMAL`.
- El especificador lo preguntó a ian (S3-03: «si la evidencia ya usada como fuente de un incidente cerrado vuelve a contar»). Sus tests lo esquivan dejando vencer la evidencia. No hay respuesta de ian registrada, y el código eligió una respuesta sin documentarla.
- Impacto: durante toda la ventana de evidencia (600 s), el cierre del operador se puede deshacer con cualquier relectura de un sensor que ya estaba en el incidente. Va en la dirección segura, pero genera alertas repetidas, `RECOVERY` pierde sentido y contradice el contrato.
- Corrección propuesta: que ian responda S3-03. Si la respuesta es «no vuelve a contar», el cierre (R-007) consume o marca la evidencia vigente, y R-004 en `RECOVERY`/`NORMAL` exige al menos una clave nueva posterior al cierre.

### ADV-0010-02: con `context.parked = false`, R-040 no corre hasta el primer `motion.changed`
- Severidad: Media. Enfoque: A. Veredicto: CONFIRMADO.
- Ubicación: `GuardianState.initial` en `packages/domain/src/guardian_domain/state.py`. Fija `parked=context.parked`, pero deja `moving_since=None`. `_detect_stuck_doors` sale si `moving_since is None`.
- Reproducción:
  - `test_adv02_initial_context_driving_detects_stuck_door`: con contexto en marcha, una puerta abierta en t=10 y otro evento en t=600 dejan el sensor `OK` y la salud `HEALTHY`.
  - `test_adv02_unreliable_stuck_door_reading_counts_after_parking`: la misma puerta sin marcar, después de estacionar en t=600 y con una relectura en t=700, da `ALERT` e incidente `unauthorized_entry`. S10 da `NORMAL` porque su escenario trae un `motion.changed` explícito en t=5.
- Contradicción: §4.4 define «estacionado» como el último `motion.changed` «o `context.parked`», es decir, el contexto equivale a un `motion.changed`. ADR-0010 regla 4 dice que las lecturas de un sensor en falla no cuentan.
- Impacto: no se detecta el sensor pegado y aparece una falsa `ALERT` con incidente por un sensor que debió quedar `STUCK`.
- Corrección propuesta: `moving_since = at` cuando `not context.parked`, más un test de especificación con S10 sin el `motion.changed` inicial.

### ADV-0010-03: un `tamper.detected` agregado ignora `aggregate.sensor_ids`
- Severidad: Baja. Enfoque: A. Veredicto: CONFIRMADO; el impacto es acotado.
- Ubicación: `_tamper` en `reducer.py`. La clave solo usa `payload.sensor_id`.
- Reproducción: `test_adv03_aggregated_tamper_from_two_sensors_is_two_evidences`. Un resumen con `sensor_ids: ["s1","s2"]` cuenta como una clave y el estado queda `SUSPICIOUS`.
- Contexto: el schema `aggregate_tamper` y SPRINT-02-PLAN §5.5 definen `sensor_ids` como «los `sensor_id` distintos de los agregados». Por ADV-0005-55 el primer evento de cada sensor entra uno a uno. Por eso el `ALERT` inicial sí ocurre.
- Impacto: si la inundación dura más que `evidence_window_s`, el resumen solo renueva la evidencia de un sensor y los demás vencen. SPRINT-03-PLAN PR B (punto 3) solo habla de `open_flood_windows()`, no del resumen ya escrito en el journal.
- Corrección propuesta: una clave por cada `sensor_id` de `aggregate.sensor_ids`, o decidir en el plan del PR B que el resumen no renueva claves y documentarlo.

### ADV-0010-04: el tamper de un sensor `STUCK` sigue contando
- Severidad: Baja. Enfoque: A y H. Veredicto: CONFIRMADO.
- Ubicación: `_tamper`. Solo excluye `camera_occluded` con el sensor `MISSING`.
- Reproducción: `test_adv04_tamper_from_stuck_sensor_does_not_count`. El sensor `x-1` queda `STUCK` por R-040 y un `tamper.detected` de `x-1` da `SUSPICIOUS`.
- Contradicción: §4.4 dice «No cuentan nunca: … ni lecturas de un sensor `STUCK`», y ADR-0010 regla 4 dice que las lecturas de un sensor en falla «se marcan como no confiables». Es poco probable que un `sensor_id` de puerta mande tamper, pero la regla del plan es general.
- Corrección propuesta: comprobar `run.state.sensor(sensor_id) is SensorStatus.OK` en todo lo que agrega evidencia, o acotar la frase del plan a las puertas.

### ADV-0010-05: «los latidos harán de tic» es falso con el reducer de este PR y choca con la compactación
- Severidad: Media. Enfoque: H y A. Veredicto: CONFIRMADO.
- Ubicación:
  - ADR-0016 decisión 2: «En el edge vivo los latidos harán de tic (PR B del Sprint 3); en replay el resultado es el mismo porque los latidos están en el journal».
  - SPRINT-03-PLAN §2 dice lo mismo.
  - `reduce()`: `device.heartbeat` está en `DERIVED_TYPES` y devuelve `Step(state, ())` sin avanzar el reloj ni correr `_expire`.
- Reproducción: `test_adv05_heartbeat_advances_rule_clock`. Con `SUSPICIOUS` y un latido en t=5000, el estado sigue `SUSPICIOUS`.
- Primera contradicción (con la compactación): SPRINT-02-PLAN §5.5 dice: «la fila del latido se borra del journal. Por cada tramo de posiciones borradas queda una fila en `journal_gaps`». Los latidos compactados **no** están en el journal, así que un replay después de la compactación no puede reproducir los tics que vio el edge vivo.
- Segunda contradicción (con el propio reducer): para que el latido sirva de tic, el PR B tendría que cambiar `reduce()`. Eso cambia el resultado del replay de journals existentes y del hash de estado (INV-04 entre versiones).
- Corrección propuesta: corregir ADR-0016 y el plan. El tic no puede venir de los latidos si se compactan, salvo que la compactación conserve su efecto (por ejemplo, un evento de tic o el último `occurred_at` del tramo). Dejar la decisión a ian antes del PR B.

### ADV-0010-06: `security_never` no ve los estados intermedios de un paso
- Severidad: Baja. Enfoque: B y A. Veredicto: CONFIRMADO.
- Ubicación: `run_scenario` en `apps/edge/src/guardian_edge/runner.py`. Arma `seen` con `(initial, *(s.state.security for s in steps))`, es decir, solo el estado al final de cada paso.
- Reproducción: `test_adv06_security_never_sees_intra_step_states`. Las transiciones reales son `INCIDENT, RECOVERY, NORMAL, INCIDENT` (R-009 y luego R-001 en el mismo paso), pero `seen` vale `('INCIDENT','RECOVERY','INCIDENT')` y `security_never: ["NORMAL"]` da ok. Lo mismo ocurre con R-006 seguido de R-003 en un paso.
- Contradicción: §4.5 dice «la seguridad nunca tomó esos valores». El schema admite `NORMAL` y `RECOVERY` en `security_never`.
- Corrección propuesta: calcular `seen` con los `to_state` de las `StateChanged` de seguridad, más el inicial.

### ADV-0010-07: evidencia nueva en ALERT/INCIDENT con una sola clave vigente se pierde sin decisión
- Severidad: Media. Enfoque: A y H. Veredicto: CONFIRMADO.
- Ubicación: `_escalate`, rama `ALERT`/`INCIDENT`. Solo actualiza un incidente abierto de la **misma** clase; si no hay, no hace nada.
- Reproducción: `test_adv07_new_evidence_during_incident_is_attached_or_opens`. Pánico en t=0 lleva a `INCIDENT`. Un `wire_cut` en t=700, cuando la evidencia del pánico ya venció, da `decisions == ()`: no se agrega como fuente a ningún incidente ni abre uno.
- Contradicción: §4.4 dice «En `ALERT` e `INCIDENT` la evidencia nueva se agrega como fuente del incidente abierto de su clase (o abre uno de otra clase)». Si llega en t=10 sí abre un incidente `tamper` (R-004); en t=700 desaparece. El resultado depende solo de la ventana.
- Impacto: un sabotaje durante un incidente activo no aparece en ningún `incident.created`/`incident.updated`, y el operador no lo ve como parte del incidente. Solo queda el evento crudo en el journal.
- Corrección propuesta: en `ALERT`/`INCIDENT`, una evidencia de una clase sin incidente abierto lo abre o se agrega como fuente del incidente abierto de más prioridad. Fijarlo en el plan (S3-26 ya lo señala para `identity.failed`).

### ADV-0010-08: `identity.failed.attempt_count` se ignora
- Severidad: Baja. Enfoque: A y H. Veredicto: PLAUSIBLE (la semántica no está documentada).
- Ubicación: `_attempts`. Usa `aggregate.count` o 1. El schema exige `attempt_count` (1..1 000 000) y PROTOCOLO_EVENTOS §2 no define qué significa.
- Reproducción: `test_adv08_identity_failed_attempt_count_is_used`. Un único evento con `attempt_count: 5` y `reason: locked_out`, con el vehículo desatendido, deja `NORMAL`.
- Impacto: si `attempt_count` son intentos reales, el umbral de ADR-0010 regla 2 («`identity.failed` repetido») no salta con un bloqueo. Si es un contador acumulado, sumarlo contaría de más. En los dos casos, falta la definición.
- Corrección propuesta: definir `attempt_count` en PROTOCOLO_EVENTOS (o como incógnita) y usarlo en la regla, o documentar en §4.4 que se ignora.

### ADV-0010-09: el estado no está acotado por la cantidad de `sensor_id` y el costo crece de forma cuadrática
- Severidad: Media. Enfoque: A y H. Veredicto: CONFIRMADO.
- Ubicación: `doors_open` y `sensors` en `GuardianState`, sin tope. `_door`, `_set_sensor` (con `sorted`) y `_detect_stuck_doors` recorren la tupla completa en cada evento.
- Reproducción:
  - `test_adv09_state_bounded_with_many_door_sensors`: 600 sensores distintos dejan `doors_open=600` y `sensors=600`.
  - Medido en este entorno: 2 000 aperturas en 1,06 s, 4 000 en 4,28 s y 8 000 en 18,99 s.
- Contradicción: ADR-0016 decisión 4 dice: «Así el estado está acotado (un replay de 1 millón de eventos no crece en memoria)». `tools/perf/reducer_load.py` y `tests/load/test_reducer_load.py` usan **un solo** `sensor_id`, así que el test de carga no puede ver esto (enfoque B).
- Impacto: una placa de sensores defectuosa o comprometida que rota `sensor_id` degrada el reducer hasta no cumplir 50 eventos/s. El journal no agrega `door.opened`.
- Corrección propuesta: un tope (como `ASSOCIABLE_LIMIT`) con una política explícita, por ejemplo `UNKNOWN` o salud `DEGRADED` al excederlo, y una carga con N sensores distintos.

### ADV-0010-10: ADR-0016 contradice al plan y al código sobre los incidentes cerrados
- Severidad: Baja. Enfoque: H. Veredicto: CONFIRMADO.
- Las dos frases:
  - ADR-0016 decisión 4: «Los incidentes `closed` salen del estado. […] y una acción sobre un incidente cerrado es `unknown_incident`.»
  - SPRINT-03-PLAN §4.4: «`incident_id` de un incidente ya `closed`: `ActionRejected(incident_not_open)`. […] el estado recuerda solo los últimos 64 `incident_id` cerrados (`CLOSED_LIMIT`)».
- El código sigue al plan (`closed_ids`). El autor cambió el plan y el código en `e80f332`, pero no la ADR.
- Reproducción: `test_adv10_adr0016_matches_closed_incident_rejection`.
- Corrección propuesta: actualizar ADR-0016 decisión 4 (también la parte de «estado acotado», ver ADV-0010-09).

### ADV-0010-11: la expectativa de órdenes al vehículo se da por cumplida con una comparación tautológica
- Severidad: Baja. Enfoque: B y H. Veredicto: CONFIRMADO.
- Ubicación: `_expectations` en `runner.py`: `ExpectationResult(name, expect[name] == value, ...)` para cada clave de `EXPECT_CONSTANTS`. El schema ya obliga a `const: 0`, así que esa comparación no puede fallar. La CLI imprime `expect.vehicle_actuator_commands: ok (0)` y además la línea `pendiente: …`.
- Contradicción:
  - ESCENARIOS §1 (texto nuevo del PR): «`outbox_count` y el conteo instrumentado de comandos de actuación quedan pendientes hasta el Sprint 4 y nunca se dan por cumplidos».
  - Docstring del runner: «Siguen pendientes, y **nunca** se dan por cumplidas, `outbox_count` y el conteo instrumentado de comandos de actuación».
- Reproducción: `test_adv11_actuator_count_is_never_reported_as_passed`. Con S01, `['vehicle_actuator_commands']` aparece con `ok=True`.
- Impacto: un «ok» del invariante INV-01 que no mide nada. El spec S3-24 solo exige `pending` y `passed`, así que no lo detecta.
- Corrección propuesta: no emitir `ExpectationResult` `ok` para las constantes (solo `pending`, como `outbox_count`), o corregir los dos documentos para decir que se dan por cumplidas por construcción.

### ADV-0010-12: el autor cambió el contrato del especificador (SPRINT-03-PLAN §4) sin decisión de ian registrada
- Severidad: Media. Enfoque: H (proceso, METODOLOGIA §3.1). Veredicto: CONFIRMADO: en el repo no hay registro de esa aprobación.
- Evidencia:
  - `git show f9a1591 -- docs/sprints/SPRINT-03-PLAN.md` es el primer commit del autor (17:04). Añade al §4 `driver_session_s` en `initial()`, `not_authorized`, `duplicate_action` y la forma de `unknown_incident`.
  - `e80f332` cambia el §4 otra vez (`ActionRejected` con regla y causas, orden de las transiciones, `TypeError`/`ValueError`).
  - El especificador escribió en `docs/revisiones/PR-0010/especificador.md`: «El coordinador me reenvió cuatro precisiones del autor al contrato […] No están en SPRINT-03-PLAN. […] Si ian las acepta, hay que escribirlas en el §4 del plan».
  - `PR-0010.md` no registra que ian las aceptara. Los commits de especificación (b46ccbf y siguientes, 17:27) son posteriores al primer commit de implementación.
- Contradicción: METODOLOGIA §3.1 dice: «El autor implementa contra esos tests y no puede modificarlos; si cree que un test está mal, lo reporta y decide ian». El autor no tocó los tests, pero sí la fuente de la que salen. Hoy el §4 contiene contrato que ningún test de especificación cubre (el propio especificador: «No pruebo acciones fuera de schema, el mismo `close` dos veces, payloads con tipo incorrecto ni R-004 con pánico»).
- Corrección propuesta: que ian apruebe o revierta cada cambio del §4 hecho por el autor, registrarlo en PR-0010.md, y que el especificador agregue los tests que falten.

## Lo que intenté y no encontró problema
- **Transiciones prohibidas.** Recorrí `_ALLOWED` contra cada `set_dimension` de seguridad del reducer: toda transición que emite el código tiene su regla en la tabla. El INV-03 del autor también lo comprueba.
- **Cierre por conductor o por canal local.** El schema lo impide (`allOf` de `payload_incident_action`) y el dominio lo rechaza con `not_authorized`. El conductor con sesión del contexto (`session_id=None`) siempre recibe `driver_session_mismatch`.
- **El mismo `close` dos veces.** Da `duplicate_action`. Un `close` sobre un incidente cerrado da `incident_not_open`.
- **R-009.** Solo corre en `RECOVERY`, que exige que todos los incidentes tengan `close_action_id`. No encontré un camino a `RECOVERY` con un incidente abierto: abrir uno en `RECOVERY` sube a `ALERT`/`INCIDENT` y limpia `recovery_since`.
- **INV-02.** Con solo eventos `connectivity.*` no hay `StateChanged` de seguridad. Lo comprobé con las propiedades existentes y leyendo `_connectivity`. El índice `len(lost)` está acotado porque el schema solo admite `cellular`/`gnss`.
- **INV-06.** `camera.person_detected` solo agrega a `associable`, con tope de 64.
- **Payloads válidos según el schema que harían fallar al reducer** (`TypeError`/`ValueError` en el runner): `session_id` y `channel` son obligatorios en `incident.action`, `expires_at` cumple el patrón con `Z`, y `aggregate.count >= 1`. No encontré ninguno.
- **`state_hash`.** El codificador propio maneja `bool` antes que `int`, StrEnum y fechas UTC. El autor lo compara con `json.dumps` en un test. No encontré ninguna colisión.
- **Escenarios.** S01–S07, S10, S11, S12 y S21 pasan por la CLI con código 0. Los valores de `expect` coinciden con la tabla de ESCENARIOS §2. S06 existe aunque el plan lo trate como escenario previo.
- **Runner.** `transitions` compara longitud, dimensión, destino y `at_seconds`. El schema no admite `from` ni `rule_id` en las transiciones esperadas, así que no hay campos que se ignoren en silencio.

## Lo que no pude revisar y por qué
- **Enfoques C, E, F y G** (seguridad de INV-01, carga completa, mutación). No son de mi asignación. No corrí `mutmut` ni las cargas de 1 millón de eventos. Solo medí el caso cuadrático de ADV-0010-09.
- **Un posible esquive de invariantes** (el miembro `open` creado con la API funcional, que nadie escriba el nombre de la clave de actuación, `EXPECT_CONSTANTS`). Lo dejo para el adversario C y para ian: el propio PR-0010.md lo marca.
- **El orden fuera de secuencia en el reducer.** El runner reduce el replay en orden de secuencia, así que la falla `out_of_order` de S11 nunca llega al reducer. No hay nada que atacar hasta el PR B.
- **El reloj futuro (R25).** Está registrado como riesgo y pertenece al enfoque C.
- **`main...HEAD` completo.** Incluye los Sprints 1 y 2, ya revisados en PR-0002 a PR-0005. Solo revisé `a90dff4..HEAD`.
