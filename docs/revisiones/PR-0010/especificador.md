# Especificador del Sprint 3 (PR A)

Todo está en el worktree `/tmp/claude-0/spec-s3`, rama `spec/sprint-03`, en 4 commits (`580bc63`, `8fee4e9`, `3f89f42`, `e2e5837`). No hice push. Escribí los tests desde la documentación, sin mirar ninguna implementación del reducer ni del runner.

**Lo más importante primero:** a mitad del trabajo me llegaron cuatro "precisiones del autor" al contrato. No las incorporé a los tests; el detalle está en la última sección.

## Estado de los tests

- **Sin implementación:** los 7 archivos del dominio fallan al recolectar con `ModuleNotFoundError` (`guardian_domain.state` / `.reducer`). Es lo esperado.
- **Los dos archivos del runner** se recolectan, pero fallan porque el runner todavía no tiene `passed`, `state_hashes`, `final_state`, etc.
- **Specs de los Sprints 1 y 2 actualizados:** hoy fallan 10 tests de `test_journal_runner_spec.py` y `test_journal_scenarios_spec.py`, porque el runner actual todavía informa `expect: ... pendientes (Sprint 3, reducer)`. Es el cambio pedido.
- **El resto de `tests/spec`** pasa contra el código actual.

**Comprobación con una implementación de referencia.** Para encontrar errores en mis propios tests escribí un reducer de referencia descartable. Está solo en el scratchpad, `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/ref/`, nunca en el repo.
- Contra esa referencia pasan los 364 tests deterministas del dominio y las 7 propiedades.
- Las 11 expectativas de escenario coinciden con un `fold` de la referencia.
- Probé 5 mutaciones de la referencia: el conductor cierra con `request_recovery`, la conectividad cuenta como evidencia, la cámara cuenta como evidencia, un `closed` sin `action_event_id` y los derivados reducidos. Las propiedades atrapan las cinco.
- Esto solo muestra que los tests son coherentes con mi lectura. No los valida.

**Comandos (resultados reales):**
- `uv run ruff check tests/spec`: All checks passed.
- `uv run ruff format --check tests/spec`: 30 files already formatted.
- `uv run guardian scenario validate scenarios/*.json`: ok en los 11 escenarios.

Los imports de `guardian_domain.*` llevan `# isort: split`. Sin eso, ruff los ordena distinto antes y después de que existan los módulos; lo probé en los dos casos.

## Archivos

**Tests nuevos, nivel L1 contra el dominio:**
- `tests/spec/test_reducer_state_spec.py`: enums, `Context`, `GuardianState.initial` y sus `ValueError`, `state_hash`.
- `tests/spec/test_reducer_rules_spec.py`:
  - `RULES` y `EVIDENCE_TYPES`.
  - `RuleConfig`: valores por defecto, límites inclusivos y `TypeError`/`ValueError`.
  - Los 20 pares de `SECURITY_TRANSITIONS`, incluidos los 8 prohibidos, con un testigo contra el reducer para cada par y regla.
- `tests/spec/test_reducer_security_spec.py`:
  - R-001 a R-006.
  - Contexto y vencimientos de la sesión del conductor y de la ventana de mantenimiento.
  - Claves de evidencia, ventana y umbral de `identity.failed` con `aggregate.count`; un sensor `STUCK` no cuenta.
- `tests/spec/test_reducer_incidents_spec.py`:
  - R-007 a R-010 y el `incident_id` como `uuid5`.
  - Los tres `ActionRejected`: `unknown_incident`, `incident_not_open`, `driver_session_mismatch`.
  - El plazo de RECOVERY y el conductor que nunca cierra.
- `tests/spec/test_reducer_dimensions_spec.py`: R-020, R-030, R-040 y R-041, y que `FAULT` no se alcanza.
- `tests/spec/test_reducer_time_spec.py`: `t = max(...)`, vencimientos perezosos, derivados ignorados, `fold`, `camera.person_detected` y `config.applied`.
- `tests/spec/test_reducer_properties_spec.py`: propiedades con hypothesis para INV-02 (tres propiedades), INV-03, INV-04 (200 ejemplos), INV-06 y coacción.

**Tests nuevos, niveles L1/L3 contra el runner:**
- `tests/spec/test_reducer_runner_spec.py`:
  - 16 mutaciones de `expect`; cada una falla sola, también con código 1 en la CLI.
  - `initial` no representable da `ContractViolation` en `$.initial`, y la CLI sale con 1.
  - Cubre además: `initial` y `context` aplicados, `pending`, `outbox_count` y G10.
- `tests/spec/test_reducer_scenarios_spec.py`:
  - Cada escenario pasa, es determinista y tiene el mismo hash en 3 replays.
  - Coincide con un `fold` independiente del journal.
  - S11 es igual a su secuencia limpia y S12 tiene el mismo recorrido que la suya.
  - Cada escenario pasa también por la CLI.

**Archivos modificados:**
- `tests/spec/conftest.py`: agregué el fixture de sesión `rk` (kit del reducer, que importa el dominio en forma diferida) y `ReducerFeed`.
- `tests/spec/test_journal_runner_spec.py` y `tests/spec/test_journal_scenarios_spec.py`: ya no exigen `PENDING_EXPECT`, `PENDING_INITIAL` ni `PENDING_CONTEXT`.
- Las versiones anteriores de los tres están en `docs/revisiones/PR-0010/{conftest,test_journal_runner_spec,test_journal_scenarios_spec}.py.antes-sprint3.py.txt`.
- `tests/spec/test_retention_saturation_spec.py`: solo texto (V12-01 en las líneas 53, 1516 y 1545; V12-02 alineado con §5.5). Las aserciones no cambian.

**Escenarios:**
- Nuevos: `scenarios/S01_normal_driving.json`, `S02_authorized_driver_opens_door.json`, `S03_unauthorized_entry_parked.json`, `S04_cellular_loss_only.json`, `S05_gnss_loss_only.json`, `S07_main_power_cut_backup.json`, `S10_door_sensor_stuck_open.json` y `S21_person_detected_only.json`.
- S11: le agregué las `transitions` exactas (conectividad: DEGRADED@10, ONLINE@12, DEGRADED@20, ONLINE@25).
- S12: le agregué `transitions: []`.
- S06 ya coincidía con el plan y no lo cambié.
- No hay PIN ni UID en ningún escenario; los seudónimos y las sesiones son sintéticos.

## Cómo correr

```bash
cd /tmp/claude-0/spec-s3 && export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS
uv run pytest -q tests/spec/test_reducer_*_spec.py              # Sprint 3
uv run pytest -q tests/spec                                     # todo el especificador
uv run guardian scenario validate scenarios/*.json
uv run ruff check tests/spec && uv run ruff format --check tests/spec
```

## Ambigüedades: lo que fijé y lo que pregunto a ian

Todas las ambigüedades son preguntas para ian. Las marcadas con **(ian)** son las que cambian el comportamiento de seguridad.

1. **S3-01:** `initial()` no recibe config. Fijé que la sesión del contexto vence con el `driver_session_s` por defecto; solo lo pruebo con la config por defecto.
2. **S3-02:** el instante `t` del estado entra en el hash, así que estados que solo difieren en `at` tienen hashes distintos.
3. **S3-03 (ian):** si R-004 vale desde NORMAL, en el caso de una evidencia que quedó vigente tras R-008. Fijé `(NORMAL, ALERT) = {R-002, R-004, R-005}` y que R-008 deja NORMAL sin aplicar R-003. También pregunto si la evidencia ya usada como fuente de un incidente cerrado vuelve a contar. Mis tests lo esquivan dejando vencer esa evidencia.
4. **S3-04:** cualquier valor de `RuleConfig` que no sea `int` da `TypeError`, también `600.0`, `str` y `None`.
5. **S3-05 (ian):** desde SUSPICIOUS, una puerta o un corte desatendidos disparan a la vez R-002/R-005 y R-004. No se dice qué regla gana ni si se abren dos incidentes. Solo exijo una regla permitida; esos dos pares no tienen testigo estricto.
6. **S3-06:** un evento produce como mucho una transición de seguridad propia: R-001 va directo a INCIDENT y R-002/R-005 directo a ALERT, sin pasar por SUSPICIOUS.
7. **S3-07:** los bordes. Fijé la evidencia vigente si `t − t0 ≤ ventana`; la sesión y la ventana de mantenimiento vencen cuando `t ≥ fin`; R-040 y R-009 disparan cuando `≥ plazo`. Los tests dejan siempre al menos 1 s de margen, así que no fijan el borde exacto.
8. **S3-08:** no se dice qué pasa con la fuente número 257; solo exijo tener entre 1 y 256 fuentes, sin repetidas.
9. **S3-09:** un `window_opened` con `expires_at` ya pasado se trata como ventana vencida.
10. **S3-10:** excluir `camera_occluded` con el sensor `MISSING` no se puede alcanzar en el PR A.
11. **S3-11:** repetir la misma clave renueva su vigencia.
12. **S3-12:** si una fuente nueva sobre un incidente `acknowledged` lo devuelve a `open`. Acepto los dos.
13. **S3-13:** el espacio de nombres del `uuid5` no está documentado. Solo pruebo la versión 5 y que el id dependa solo del evento y la regla.
14. **S3-14:** no se dice si `sensors` arranca vacío; solo exijo que ninguno esté en falla.
15. **S3-15:** fijé que `request_recovery` también deja el incidente en `acknowledged`.
16. **S3-16:** no se dice si el tiempo en marcha se acumula entre paradas para R-040. Solo fijo que detenerse antes del límite no marca el sensor.
17. **S3-17:** asumo que `guardian_domain.reducer` reexporta `DEFAULT_CONFIG`.
18. **S3-18:** la detección de persona cambia el estado y el hash sin producir decisiones; no se fija dónde se guarda.
19. **S3-19:** no se dice qué tipos lleva `InputEvent.payload`. Los tests usan los del JSON (UUID como `str`); por eso el oráculo independiente no compara hashes, solo lo observable.
20. **S3-20:** asumo que `ExpectationResult.name` es la clave de `expect`.
21. **S3-21:** si falta `transitions` en el escenario, no se evalúa.
22. **S3-22 (ian):** el orden de las transiciones dentro de un mismo evento. Fijé primero los vencimientos y después el evento; en cada grupo, por dimensión (security, connectivity, power, health). S07 depende de esto: seguridad antes que energía.
23. **S3-23:** "en `$.initial`" lo leo como una ruta que empieza por `$.initial`.
24. **S3-24:** exijo un `pending` que nombre `vehicle_actuator_commands` y el Sprint 4, sin que eso haga fallar `passed`.
25. **S3-25 (ian):** `outbox_count` pendiente no hace fallar `passed`, pero tampoco se da por cumplido.
26. **S3-26 (ian), sin test:** no se fija la clase de un `identity.failed` en ALERT/INCIDENT. El acknowledge de un incidente en `recovery` lo rechaza mi referencia con `incident_not_open`, pero ningún test lo fija.

## Precisiones del autor que no incorporé (para ian)

El coordinador me reenvió cuatro precisiones del autor al contrato:
- `ActionRejected` con las razones `not_authorized` y `duplicate_action`.
- `GuardianState.initial(..., driver_session_s=28800)`.
- `TypeError` para un payload de tipo incorrecto y `ValueError` para valores fuera de regla.
- La prioridad de R-004 con `panic` al final.

No están en SPRINT-03-PLAN. METODOLOGIA §3.1 pide que los tests salgan de la documentación y no del autor, así que no los usé como fuente. Ningún test las contradice:
- No pruebo acciones fuera de schema, el mismo `close` dos veces, payloads con tipo incorrecto ni R-004 con pánico.
- S3-01 queda abierta.

Si ian las acepta, hay que escribirlas en el §4 del plan y yo agrego los tests que correspondan.

## Riesgos que quedan

- Los tests del runner no se corrieron contra ninguna implementación; solo los escenarios se contrastaron con mi `fold` de referencia.
- La CLI `--json` se lee solo por las claves de nivel superior (`passed`, `state_hashes`, `deterministic`, `scenario_id`).
- Estos tests no hacen seguridad ni carga; eso queda para el autor y los adversarios.

**Siguiente paso del roadmap:** el autor implementa el PR A contra estos tests, y después vienen los dos adversarios de zona crítica.
