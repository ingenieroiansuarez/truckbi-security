# ADR-0016: Reglas v1 del reducer y el tiempo de las reglas

- Estado: Propuesto (PR del Sprint 3, PR A)
- Fecha: 2026-11-17
- Decisores: ian
- Revisión adversarial: [PR-0010](../../revisiones/PR-0010.md)

## Contexto

ADR-0010 fija las cuatro dimensiones y las reglas base, y deja "el detalle exacto" para los tests de especificación del Sprint 3. Para escribir el reducer hay que decidir cuatro cosas que ADR-0010 no dice: con qué reloj corren las ventanas y plazos, cuándo se evalúan, qué hace una evidencia sola cuando no hay pérdida de señal y qué pasa con los incidentes cerrados.

## Decisión

1. **El reloj de las reglas es `occurred_at`**, con `t = max(t_anterior, occurred_at)`. El journal no guarda la hora de recepción, así que es lo único que el replay puede reproducir (INV-04). Nunca retrocede.
2. **Evaluación perezosa.** Los vencimientos (evidencia, sesión del conductor, mantenimiento, sensor pegado, `SUSPICIOUS` sin evidencia y el plazo de `RECOVERY`) se evalúan al llegar el siguiente evento, antes de aplicarlo. En el edge vivo los latidos harán de tic (PR B del Sprint 3); en replay el resultado es el mismo porque los latidos están en el journal.
3. **La evidencia es la misma con o sin pérdida de señal.** Una evidencia de la lista cerrada de ADR-0010 regla 2 lleva a `SUSPICIOUS`, dos independientes dentro de la ventana a `ALERT` con incidente. La señal no entra nunca a la lista, así INV-02 se cumple por construcción y no por una excepción en la regla. Pánico (R-001), puerta desatendida (R-002, ADR-0010 regla 3) y corte de energía desatendido (R-005) no necesitan una segunda evidencia.
4. **Los incidentes `closed` salen del estado.** Quedan en el journal por su `incident.updated`. Así el estado está acotado (un replay de 1 millón de eventos no crece en memoria) y una acción sobre un incidente cerrado es `unknown_incident`.

La tabla completa de reglas, transiciones y límites está en [SPRINT-03-PLAN §4](../../sprints/SPRINT-03-PLAN.md#4-api-pública-contrato-para-el-especificador).

## Consecuencias

- Una fuente que pone un `occurred_at` en el futuro adelanta el reloj de las reglas (R25). El pánico y la puerta desatendida no dependen de ventanas, y el plazo de `RECOVERY` exige antes el cierre del operador. La deriva de reloj es del Sprint 8 (S16).
- Sin eventos no vence nada: un `SUSPICIOUS` sigue así hasta el próximo evento.
- Agregar una regla o cambiar un plazo es una versión nueva de la regla (`rule_version`) y un cambio de esta tabla con sus tests.

## Cómo se verifica

`tests/unit/domain/test_reducer.py`, los tests de especificación del Sprint 3 (`tests/spec/test_reducer_*`), las propiedades de `tests/invariants/test_reducer_invariants.py` y los escenarios S01–S07, S10, S11, S12 y S21.
