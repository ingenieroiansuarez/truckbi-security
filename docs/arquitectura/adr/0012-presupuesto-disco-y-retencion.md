# ADR-0012: Presupuesto de disco y retención sin perder eventos críticos

- Estado: Propuesto
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

El handoff pide dos cosas que chocan cuando el disco se llena: "nunca borrar eventos no sincronizados solo por antigüedad" y "política de cuota de disco". Hay que decidir qué pasa si el camión pasa semanas sin señal.

## Decisión

Los datos se clasifican por prioridad:

| Prioridad | Tipos de evento | Política al llegar al presupuesto |
|---|---|---|
| P0 Crítico | `panic.pressed`, `incident.created`, `incident.updated`, `incident.action`, `evidence.ready`, `tamper.detected`, `identity.authenticated`, `identity.failed`, `security.state_changed`, `maintenance.window_opened`, `maintenance.window_closed`, `config.applied`, y el registro de auditoría | **Nunca se borra sin sincronizar.** Tiene espacio reservado, con una **sub-reserva exclusiva para `panic.pressed` e `incident.*`** que ningún otro tipo puede usar. Los `identity.failed` no se agregan ni se borran: su volumen ya está acotado porque el bloqueo progresivo de intentos (T08) limita cuántos puede generar el teclado, y la sub-reserva de pánico no la pueden usar. El test de inundación del Sprint 2 lo verifica. |
| P1 Contexto | `door.opened`, `door.closed`, `power.main_lost`, `power.main_restored`, `power.low_battery`, `connectivity.cellular_lost`, `connectivity.gnss_lost`, `connectivity.restored`, `motion.changed`, `ignition.changed`, `device.sensor_fault`, `camera.person_detected` | Nunca se borra sin sincronizar mientras haya espacio fuera de la reserva P0. |
| P2 Telemetría | `device.heartbeat` | Se compacta en un resumen por ventana (conteo, primer y último latido, estados) cuando hace falta espacio. El resumen conserva lo necesario para medir disponibilidad (F3-02). La compactación queda registrada. |
| Evidencia | Clips | Se borra por retención configurada solo si ya se sincronizó o si venció su retención legal; los clips de incidentes abiertos no se borran. |

Cada valor del enum `event_type` tiene una prioridad en esta tabla. Un test del Sprint 2 verifica que no haya tipos sin prioridad.

- El presupuesto (por ejemplo, 70 % del SSD para datos, 10 % reservado para P0) se configura y se dimensiona con la tasa medida en Sprint 2: debe cubrir al menos 30 días offline de P0+P1 al ritmo nominal.
- Si aun así se agota el espacio, el sistema sigue aceptando P0 en la reserva, deja de grabar clips nuevos, cambia la salud del dispositivo a `DEGRADED` y lo reporta. Nunca descarta P0 en silencio.

## Cómo se verifica

Tests de disco lleno en el harness de fallas; P3 (72 h offline); prueba de 30 días simulados (criterio F1-05); test de inundación de `identity.failed` que no afecta la sub-reserva de pánico.
