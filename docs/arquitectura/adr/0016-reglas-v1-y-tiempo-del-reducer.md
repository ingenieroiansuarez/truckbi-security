# ADR-0016: Reglas v1 del reducer y el tiempo de las reglas

- Estado: Propuesto (PR del Sprint 3, PR A)
- Fecha: 2026-11-17
- Decisores: ian
- Revisión adversarial: [PR-0010](../../revisiones/PR-0010.md)

## Contexto

ADR-0010 fija las cuatro dimensiones y las reglas base, y deja "el detalle exacto" para los tests de especificación del Sprint 3. Para escribir el reducer hay que decidir cuatro cosas que ADR-0010 no dice: con qué reloj corren las ventanas y plazos, cuándo se evalúan, qué hace una evidencia sola cuando no hay pérdida de señal y qué pasa con los incidentes cerrados.

## Decisión

1. **El reloj de las reglas es `occurred_at`**, con `t = max(t_anterior, occurred_at)`. El journal no guarda la hora de recepción, así que es lo único que el replay puede reproducir (INV-04). Nunca retrocede.
2. **Evaluación perezosa.** Los vencimientos (evidencia, sesión del conductor, mantenimiento, sensor pegado, `SUSPICIOUS` sin evidencia y el plazo de `RECOVERY`) se evalúan al llegar el siguiente evento, antes de aplicarlo. Un evento de señal (`connectivity.*`) no mueve el reloj de reglas ni aplica vencimientos: cambia solo la conectividad (ADR-0010 regla 2), y lo que venció lo aplica el siguiente evento. `device.heartbeat` es derivado y no avanza el reloj de reglas. Qué hace de tic en el edge vivo queda para el PR B y lo decide ian: la compactación borra latidos del journal (SPRINT-02-PLAN §5.5), así que un tic que dependa de ellos no se reproduciría igual en replay (ADV-0010-05).
3. **La evidencia es la misma con o sin pérdida de señal.** Una evidencia de la lista cerrada de ADR-0010 regla 2 lleva a `SUSPICIOUS`, dos independientes dentro de la ventana a `ALERT` con incidente. La señal no entra nunca a la lista, así INV-02 se cumple por construcción y no por una excepción en la regla. Pánico (R-001), puerta desatendida (R-002, ADR-0010 regla 3) y corte de energía desatendido (R-005) no necesitan una segunda evidencia.
4. **Los incidentes `closed` salen del estado.** Quedan en el journal por su `incident.updated`. El estado recuerda los últimos 64 `incident_id` cerrados (`CLOSED_LIMIT`): una acción sobre uno de ellos es `incident_not_open`, y sobre uno más viejo o desconocido, `unknown_incident`. Las puertas abiertas, las ventanas de mantenimiento y los sensores en falla tienen un tope de 32 cada uno (`STATE_COLLECTION_LIMIT`; se descarta el más viejo). El orden de falla de los sensores se guarda en `fault_order`, que entra en `state_hash`; cuando el tope descarta un sensor, vuelve a OK y su puerta abierta sale de `doors_open`, sin decisión que lo registre (V2-0010-05: es la dirección segura, sus lecturas vuelven a contar). Con más de 32 puertas abiertas, el tope de puertas descarta la más cercana al umbral de R-040 (V2-0010-03, abierto: el diseño lo decide ian). Así el estado está acotado (un replay de 1 millón de eventos no crece en memoria, tampoco con identificadores de sensor inventados: ADV-0010-09 y ADV-0010-52).

La tabla completa de reglas, transiciones y límites está en [SPRINT-03-PLAN §4](../../sprints/SPRINT-03-PLAN.md#4-api-pública-contrato-para-el-especificador).

## Consecuencias

- Una fuente que pone un `occurred_at` en el futuro adelanta el reloj de las reglas (R25). El pánico y la puerta desatendida no dependen de ventanas, y el plazo de `RECOVERY` exige antes el cierre del operador. La deriva de reloj es del Sprint 8 (S16).
- Sin eventos no vence nada: un `SUSPICIOUS` sigue así hasta el próximo evento.
- Agregar una regla o cambiar un plazo es una versión nueva de la regla (`rule_version`) y un cambio de esta tabla con sus tests.

## Cómo se verifica

`tests/unit/domain/test_reducer.py`, los tests de especificación del Sprint 3 (`tests/spec/test_reducer_*`), las propiedades de `tests/invariants/test_reducer_invariants.py` y los escenarios S01–S07, S10, S11, S12 y S21.
