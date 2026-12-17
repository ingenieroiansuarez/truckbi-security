# ADR-0012: Presupuesto de disco y retención sin perder eventos críticos

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

El handoff pide dos cosas que chocan cuando el disco se llena: "nunca borrar eventos no sincronizados solo por antigüedad" y "política de cuota de disco". Hay que decidir qué pasa si el camión pasa semanas sin señal.

## Decisión

Los datos se clasifican por prioridad:

| Prioridad | Tipos de evento | Política al llegar al presupuesto |
|---|---|---|
| P0 Crítico | `panic.pressed`, `incident.created`, `incident.updated`, `incident.action`, `evidence.ready`, `tamper.detected`, `identity.authenticated`, `identity.failed`, `security.state_changed`, `maintenance.window_opened`, `maintenance.window_closed`, `config.applied`, y el registro de auditoría | **Nunca se borra sin sincronizar.** Tiene espacio reservado con dos niveles anidados: (1) una **sub-reserva exclusiva para `panic.pressed` e `incident.*`**, que ningún otro tipo puede usar; (2) una **sub-reserva protegida** para el resto de los P0, salvo los tipos que se pueden disparar desde afuera sin límite (`identity.failed` y `tamper.detected`), que no pueden ocupar ninguna de las dos. Esos dos tipos tienen además una **agregación sin pérdida en la entrada** (ver abajo). Nada de lo que ya se escribió se borra. |
| P1 Contexto | `door.opened`, `door.closed`, `power.main_lost`, `power.main_restored`, `power.low_battery`, `connectivity.cellular_lost`, `connectivity.gnss_lost`, `connectivity.restored`, `motion.changed`, `ignition.changed`, `device.sensor_fault`, `camera.person_detected`, `clock.tick` (desde 1.2, ADR-0017) | Nunca se borra sin sincronizar mientras haya espacio fuera de la reserva P0. |
| P2 Telemetría | `device.heartbeat` | Se compacta en un resumen por ventana (conteo, primer y último latido, estados) cuando hace falta espacio. El resumen conserva lo necesario para medir disponibilidad (F3-02). La compactación queda registrada. |
| Evidencia | Clips | Se borra por retención configurada solo si ya se sincronizó o si venció su retención legal; los clips de incidentes abiertos no se borran. |

Cada valor del enum `event_type` tiene una prioridad en esta tabla. Un test del Sprint 2 verifica que no haya tipos sin prioridad.

- **Agregación de `identity.failed` y `tamper.detected` (T25).** El bloqueo progresivo de PIN (T08) no acota el volumen de `identity.failed`: los motivos `unknown_credential`, `challenge_failed`, `replay_detected` y `locked_out` no consumen intentos, y cada intento durante el bloqueo emite un `locked_out`. Con `tamper.detected` pasa lo mismo: abrir y cerrar el gabinete o tapar y destapar la cámara se puede repetir sin límite, y el antirrebote solo filtra el rebote. Por eso, por cada tipo, cada motivo (`reason` o `kind`) y cada ventana (por ejemplo, 10 minutos), los primeros N eventos (por ejemplo, 20) se guardan individualmente. Los siguientes no se guardan uno a uno: cada desborde incrementa, **en la misma transacción en que se recibe**, un contador persistido de la ventana (conteo, primer y último instante, motivo). Al cerrar la ventana, o al arrancar si el proceso murió con una ventana abierta, ese contador se emite como **un** evento de resumen P0 y auditable. Así un kill -9 o un corte de energía no pierde el conteo. Un `tamper.detected` agregado sigue contando como evidencia para el reducer igual que uno individual; la agregación solo cambia cómo se guarda. N y la ventana son configurables con límites duros en el edge (ADR-0010). Así el volumen máximo queda acotado por el tiempo (motivos × ventanas) y no por el atacante, y nunca se borra un evento escrito. El contrato del resumen (campo opcional en el payload, compatible según ADR-0008) se define en el Sprint 2.
- El presupuesto (por ejemplo, 70 % del SSD para datos, 10 % reservado para P0) se configura y se dimensiona con la tasa medida en Sprint 2: debe cubrir al menos 30 días offline de P0+P1 al ritmo nominal.
- Si aun así se agota el espacio, el sistema sigue aceptando P0 en la reserva, deja de grabar clips nuevos, cambia la salud del dispositivo a `DEGRADED` y lo reporta. Nunca descarta P0 en silencio.

## Cómo se verifica

Tests de disco lleno en el harness de fallas; P3 (72 h offline); prueba de 30 días simulados (criterio F1-05); un test de inundación **por cada motivo** de `identity.failed` (`unknown_credential`, `challenge_failed`, `replay_detected`, `locked_out`, `bad_pin`) y por cada `kind` de `tamper.detected`, que verifica que las dos sub-reservas quedan intactas, que `panic.pressed`, `incident.*`, `config.applied` y `maintenance.*` se siguen guardando, que el número de `security.state_changed` no crece con la inundación, y que el resumen cuenta exactamente los eventos agregados; y un test L4 que mata el proceso a mitad de una ventana desbordada y comprueba que el resumen emitido al arrancar tiene el conteo completo.

## Implementación del Sprint 2 (PR B)

La API está en [SPRINT-02-PLAN §5.4](../../sprints/SPRINT-02-PLAN.md) y el diseño en [ADR-0014 §11](0014-journal-sqlite.md).

- **Contrato del resumen.** Es el campo opcional `payload.aggregate` de `identity.failed` y `tamper.detected`, con `count`, `first_occurred_at`, `last_occurred_at`, `window_started_at` y `window_s`. Existe desde el schema 1.1 y no es válido en 1.0 (ADR-0008).
- **Reglas.**
  - N va de 1 a 1000 (por defecto 20) y la ventana de 60 a 86 400 s (por defecto 600).
  - La clave es `(tipo, motivo)` para todo el edge.
  - La ventana se mide con el reloj del store.
  - Los agregados reciben `AGGREGATED`, que es un ACK.
  - Un evento que no cabe en su clase recibe `REFUSED`: no se confirma y la fuente lo conserva. Nunca se descarta en silencio.
- **Anomalías.** Solo usan el espacio general. Un pánico en conflicto sin espacio general se cuenta en `anomaly_overflow` y no se guarda completo. Así una inundación de conflictos no llena la sub-reserva exclusiva. Esto lo decide ian (ambigüedad R-04 del especificador). Decisión de ian (2026-11-14, R-04): se queda así, solo se cuenta.
- **Latidos.** La compactación borra la fila del latido y deja un tramo en `journal_gaps` y un rango por dispositivo (ADR-0014 §11): el disco no crece con los latidos. La marca de agua de ADR-0014 §10 cuenta los latidos de los tramos. Cada fila que deja la compactación (resumen, tramo, rango y registro) cuesta 64 B en el bucket `compaction`, así un flujo de latidos sin fin no hace crecer la base fuera del presupuesto (CX-02, revisión externa del PR #5). El residual de ADV-0005-51 (sin clave, un tramo forjado borra cualquier fila) lo aceptó ian como riesgo el 2026-11-14, hasta la firma del Sprint 7.
- **Revisión adversarial.** Los cambios de contrato que salieron de la revisión (resumen en el espacio general, `sensor_ids`, resúmenes falsos, filas cobradas, tope de rangos, cuota tras reiniciar, `degraded`) están en SPRINT-02-PLAN §5.5.
- **Fuera de este PR.**
  - Los clips llegan en el Sprint 6.
  - El reducer lee `budget().degraded` y `open_flood_windows()` en el Sprint 3: un `tamper.detected` agregado cuenta como evidencia desde su ventana abierta, antes de que el resumen llegue al journal (ADV-0005-56). Decisión de ian del 2026-11-13 (ADV-0005-06): con el disco lleno, el tamper agregado se ve en la ventana abierta y no usa reservas.
  - La nube anuncia la versión 1.2 en el Sprint 4 (corregido por ADV-0013-07: el schema ya iba en 1.2, ADR-0017). Hasta entonces el outbox no existe y nada sale del edge.
  - El tamaño del SSD queda pendiente de U-11 y del BOM.
