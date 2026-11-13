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
| P0 Crítico | `panic.pressed`, `incident.created`, `incident.updated`, `incident.action`, `evidence.ready`, `tamper.detected`, `identity.authenticated`, `identity.failed`, `security.state_changed`, `maintenance.window_opened`, `maintenance.window_closed`, `config.applied`, y el registro de auditoría | **Nunca se borra sin sincronizar.** Tiene espacio reservado, con una **sub-reserva protegida** para todos los tipos P0 salvo `identity.failed`: ningún `identity.failed` puede ocuparla. Los `identity.failed` tienen además una **agregación sin pérdida en la entrada** (ver abajo). Nada de lo que ya se escribió se borra. |
| P1 Contexto | `door.opened`, `door.closed`, `power.main_lost`, `power.main_restored`, `power.low_battery`, `connectivity.cellular_lost`, `connectivity.gnss_lost`, `connectivity.restored`, `motion.changed`, `ignition.changed`, `device.sensor_fault`, `camera.person_detected` | Nunca se borra sin sincronizar mientras haya espacio fuera de la reserva P0. |
| P2 Telemetría | `device.heartbeat` | Se compacta en un resumen por ventana (conteo, primer y último latido, estados) cuando hace falta espacio. El resumen conserva lo necesario para medir disponibilidad (F3-02). La compactación queda registrada. |
| Evidencia | Clips | Se borra por retención configurada solo si ya se sincronizó o si venció su retención legal; los clips de incidentes abiertos no se borran. |

Cada valor del enum `event_type` tiene una prioridad en esta tabla. Un test del Sprint 2 verifica que no haya tipos sin prioridad.

- **Agregación de `identity.failed` (T25).** El bloqueo progresivo de PIN (T08) no acota este volumen: los motivos `unknown_credential`, `challenge_failed`, `replay_detected` y `locked_out` no consumen intentos, y cada intento durante el bloqueo emite un `locked_out`. Por eso, por cada motivo y por ventana (por ejemplo, 10 minutos), los primeros N eventos (por ejemplo, 20) se guardan individualmente. Los siguientes no se guardan uno a uno: al cerrar la ventana se guarda **un** `identity.failed` de resumen, P0 y auditable, con el conteo, el primer y el último instante y el motivo. N y la ventana son configurables con límites duros en el edge (ADR-0010). Así el volumen máximo queda acotado por el tiempo (motivos × ventanas) y no por el atacante, y nunca se borra un evento escrito. El contrato del resumen (campo opcional en el payload, compatible según ADR-0008) se define en el Sprint 2.
- El presupuesto (por ejemplo, 70 % del SSD para datos, 10 % reservado para P0) se configura y se dimensiona con la tasa medida en Sprint 2: debe cubrir al menos 30 días offline de P0+P1 al ritmo nominal.
- Si aun así se agota el espacio, el sistema sigue aceptando P0 en la reserva, deja de grabar clips nuevos, cambia la salud del dispositivo a `DEGRADED` y lo reporta. Nunca descarta P0 en silencio.

## Cómo se verifica

Tests de disco lleno en el harness de fallas; P3 (72 h offline); prueba de 30 días simulados (criterio F1-05); un test de inundación de `identity.failed` **por cada motivo** (`unknown_credential`, `challenge_failed`, `replay_detected`, `locked_out`, y PIN incorrecto) que verifica que la sub-reserva protegida queda intacta, que `panic.pressed`, `incident.*`, `tamper.detected`, `config.applied` y `maintenance.*` se siguen guardando, y que el resumen cuenta exactamente los eventos agregados.
