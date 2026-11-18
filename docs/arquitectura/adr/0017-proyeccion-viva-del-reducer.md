# ADR-0017: Proyección viva del reducer en el edge

- Estado: Propuesto (PR del Sprint 3, PR B)
- Fecha: 2026-11-18
- Decisores: ian
- Revisión adversarial: PR-0011 (hallazgos ADV-0011-01 a -12 y -51 a -59)

## Contexto

El PR A dejó un reducer puro y un runner que reduce el journal al final. El edge vivo necesita reducir mientras llegan los eventos, escribir los derivados en el journal y dar el mismo resultado que un replay del mismo store, también después de un reinicio. Tres cosas no están en el journal como filas comunes:

- los eventos P0 que recibieron `CONFLICT`;
- la evidencia de las ventanas de inundación abiertas;
- las señales de daño del store (cuarentena, presupuesto, vuelta atrás).

Además, sin eventos no vence nada (ADR-0016 decisión 2), y los latidos no sirven de reloj porque la compactación los borra (ADV-0010-05).

## Decisión

1. **Un solo orden de reducción** (`reduction_stream`), igual en vivo y en replay:
   - las filas del journal en orden de commit (`position`), no por dispositivo;
   - cada P0 en conflicto justo después de la última fila que llegó antes que él (`reduce_after`, migración 6). Si esa fila todavía estaba en el inbox, la marca espera a que pase al journal (ADV-0011-01);
   - al final, la evidencia viva de las ventanas de inundación abiertas.

   No se espera una secuencia que falta: un hueco es una anomalía del store (ADR-0011) y un P0 nunca espera.
2. **Reloj: `clock.tick`**, un evento de entrada nuevo del edge (schema 1.2, P1, no compactable). El edge lo escribe solo cuando hay un plazo que produce una decisión (`next_deadline`), así el journal no crece con ticks vacíos y el replay lo reproduce igual. *Decidido por ian el 2026-11-18.*
3. **Derivados con ID determinista** (`uuid5` sobre el evento causa y el índice de la decisión) y escritos en tandas de hasta `PENDING_LIMIT` (256) en cada `catch_up`: cada tanda al llenarse y la última al final, cada una en una transacción. Si algo lanza a mitad de un `catch_up`, el estado, el cursor, los pasos y los derivados pendientes vuelven atrás, la salud da `FAULT` (`catch_up_failed`) hasta que uno termine bien y el siguiente reduce el tramo de nuevo; lo ya escrito se reconoce y no se repite (V2-0011-03, V3-0011-01 a -03). La secuencia del edge no vuelve atrás: nunca se reusa. Un tic escrito cuyo `catch_up` lanzó no se escribe de nuevo para el mismo plazo (V3-0011-04). Al reiniciar, la proyección reduce todo de nuevo y escribe solo los derivados que faltan: uno ya está si la fila con su `event_id` es ese mismo derivado. Como el ID se puede calcular desde afuera, un ID ocupado por otro evento pasa al siguiente candidato y la salud lo informa. La secuencia del edge sale de lo que el edge escribió, no de lo que declaran otras fuentes. Al reiniciar, los derivados que faltan se escriben después de recorrer todo el journal, cuando la secuencia ya pasó por los derivados y tics propios (V0011-01); si faltan más de `PENDING_LIMIT`, la primera pasada solo reconoce lo propio y una segunda los escribe en tandas (V2-0011-04). Un `kill -9` entre el commit de un evento y sus derivados deja ese tramo sin escribir, y el reinicio lo escribe una vez.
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

- La evidencia de una ventana de inundación abierta se aplica al final del orden, sobre el estado confirmado, cada vez que se lee: el estado vivo es igual al de reducir `reduction_stream` del mismo store también con la ventana abierta (ADV-0011-10). Sus decisiones son provisionales y no se escriben; al cerrarse la ventana, su resumen queda en el journal y el incidente que abra tiene la causa del resumen, no la de la evidencia provisional.
- Una marca de conflicto anterior a la migración 6 va al final del orden: un pánico en conflicto viejo abre un incidente al primer arranque después de actualizar (dirección segura, ADV-0011-12).
- Con la base vuelta atrás la proyección sigue reduciendo lo que hay y la salud es `FAULT` (ADV-0011-02).
- `clock.tick` es un cambio menor del schema: el receptor (mock de nube, Sprint 4) se actualiza antes que los emisores.
- Las señales del store no tienen derivado en el journal: no hay evento causa que citar. Quedan en el estado que informa el edge.

## Cómo se verifica

Los tests de especificación del PR B (`tests/spec/test_projection_*`, `tests/spec/test_clock_tick_*`), las propiedades de estado vivo igual a replay, el L4 de `kill -9` en medio de una decisión y los escenarios S11 y S12.
