# ADR-0017: Proyección viva del reducer en el edge

- Estado: Propuesto (PR del Sprint 3, PR B)
- Fecha: 2026-11-18
- Decisores: ian
- Revisión adversarial: PR-0011 (pendiente)

## Contexto

El PR A dejó un reducer puro y un runner que reduce el journal al final. El edge vivo necesita reducir mientras llegan los eventos, escribir los derivados en el journal y dar el mismo resultado que un replay del mismo store, también después de un reinicio. Tres cosas no están en el journal como filas comunes:

- los eventos P0 que recibieron `CONFLICT`;
- la evidencia de las ventanas de inundación abiertas;
- las señales de daño del store (cuarentena, presupuesto, vuelta atrás).

Además, sin eventos no vence nada (ADR-0016 decisión 2), y los latidos no sirven de reloj porque la compactación los borra (ADV-0010-05).

## Decisión

1. **Un solo orden de reducción** (`reduction_stream`), igual en vivo y en replay:
   - las filas del journal en orden de commit (`position`), no por dispositivo;
   - cada P0 en conflicto justo después de la fila que era la última cuando se registró (`after_position`, migración 6);
   - al final, la evidencia viva de las ventanas de inundación abiertas.

   No se espera una secuencia que falta: un hueco es una anomalía del store (ADR-0011) y un P0 nunca espera.
2. **Reloj: `clock.tick`**, un evento de entrada nuevo del edge (schema 1.2, P1, no compactable). El edge lo escribe solo cuando hay un plazo que produce una decisión (`next_deadline`), así el journal no crece con ticks vacíos y el replay lo reproduce igual. *Decidido por ian el 2026-11-18.*
3. **Derivados con ID determinista** (`uuid5` sobre el evento causa y el índice de la decisión) y escritos juntos por paso, en una transacción. Al reiniciar, la proyección reduce todo de nuevo y salta los pasos cuyos derivados ya están (`has_event`). Un `kill -9` entre el commit de un evento y sus derivados deja el paso sin escribir, y el reinicio lo escribe una vez.
4. **Un P0 en conflicto entra al reducer** con `conflict=True`:
   - un pánico aplica R-001 y R-042 (salud `DEGRADED`, con el evento en la traza); *decidido por ian el 2026-11-17*;
   - otro tipo P0 en conflicto solo aplica R-042.
5. **Las señales del store no entran al estado:**
   - `store_health` da `DEGRADED` por cuarentena, evidencia P0 dañada o presupuesto degradado, y `FAULT` si la base volvió atrás;
   - la salud que informa el edge es la peor entre la del reducer y esta;
   - sale del mismo store, así que un replay la recalcula igual, y no entra en `state_hash`.
6. **Topes del PR A rediseñados:**
   - Ventanas de mantenimiento: el total concedido en 24 h no pasa de `maintenance_max_s`, y un `window_id` ya concedido no se renueva. *Decidido por ian el 2026-11-18.*
   - Puertas: con `doors_open` lleno sale la más vieja, como en el PR A, y la salud queda `DEGRADED` (R-043) mientras siga lleno. Un atacante con identificadores inventados ya no oculta una puerta pegada sin dejar rastro. El reinicio de `since` de una puerta que sale y vuelve (V2-0010-03) queda abierto para ian.

## Consecuencias

- La evidencia de una ventana de inundación abierta se aplica al final del orden. En vivo se aplica cuando la proyección la ve, que puede ser antes de filas que llegan después. Mientras la ventana siga abierta, el estado vivo y el de un replay pueden diferir en el orden de esas evidencias; al cerrarse la ventana, su resumen queda en el journal. Se registra como riesgo para la revisión adversarial.
- `clock.tick` es un cambio menor del schema: el receptor (mock de nube, Sprint 4) se actualiza antes que los emisores.
- Las señales del store no tienen derivado en el journal: no hay evento causa que citar. Quedan en el estado que informa el edge.

## Cómo se verifica

Los tests de especificación del PR B (`tests/spec/test_projection_*`, `tests/spec/test_clock_tick_*`), las propiedades de estado vivo igual a replay, el L4 de `kill -9` en medio de una decisión y los escenarios S11 y S12.
