# ADR-0012: Presupuesto de disco y retención sin perder eventos críticos

- Estado: Propuesto
- Fecha: 2026-11-13
- Decisores: ian

## Contexto

El handoff pide dos cosas que chocan cuando el disco se llena: "nunca borrar eventos no sincronizados solo por antigüedad" y "política de cuota de disco". Hay que decidir qué pasa si el camión pasa semanas sin señal.

## Decisión

Los datos se clasifican por prioridad:

| Prioridad | Ejemplos | Política al llegar al presupuesto |
|---|---|---|
| P0 Crítico | `panic.pressed`, `incident.*`, `tamper.detected`, `identity.*`, cambios de estado de seguridad, auditoría | **Nunca se borra sin sincronizar.** Tiene espacio reservado. |
| P1 Contexto | `door.*`, `power.*`, `connectivity.*`, `motion.changed` | Nunca se borra sin sincronizar mientras haya espacio fuera de la reserva P0. |
| P2 Telemetría | `device.heartbeat`, muestras periódicas | Se compacta (resumen por ventana) cuando hace falta espacio. La compactación queda registrada. |
| Evidencia | Clips | Se borra por retención configurada solo si ya se sincronizó o si venció su retención legal; los clips de incidentes abiertos no se borran. |

- El presupuesto (por ejemplo, 70 % del SSD para datos, 10 % reservado para P0) se configura y se dimensiona con la tasa medida en S2: debe cubrir al menos 30 días offline de P0+P1 al ritmo nominal.
- Si aun así se agota el espacio, el sistema sigue aceptando P0 en la reserva, deja de grabar clips nuevos, cambia la salud del dispositivo a `DEGRADED` y lo reporta. Nunca descarta P0 en silencio.

## Cómo se verifica

Tests de disco lleno en el harness de fallas; P3 (72 h offline) y un test de 30 días simulados al cierre de Fase 1.
