# Simulador y escenarios

## 1. Formato de escenario

Schema: [`packages/contracts/schemas/scenario.v1.schema.json`](../../packages/contracts/schemas/scenario.v1.schema.json). Los escenarios viven en [`scenarios/`](../../scenarios/) como `SNN_nombre.json`. Ejemplo completo: [`S06_dual_signal_loss_not_theft.json`](../../scenarios/S06_dual_signal_loss_not_theft.json).

Cada escenario define: semilla, estado inicial de las 4 dimensiones, contexto (estacionado, ventana de mantenimiento, conductor autenticado), eventos con desplazamiento en segundos de reloj virtual (y falla inyectada opcional), y expectativas: estado final, estados prohibidos en todo el recorrido, transiciones, incidentes, conteo de outbox y `vehicle_actuator_commands: 0` (obligatorio en todos).

El runner completa el sobre de cada evento (IDs deterministas por semilla, secuencia, `boot_id`, `occurred_at` a partir del reloj virtual) para que el escenario solo describa lo que importa.

## 2. Biblioteca de escenarios

Las expectativas exactas se fijan con tests de especificación en el sprint indicado. "Nunca" significa en ningún momento del recorrido.

| ID | Nombre | Expectativa principal | Invariantes | Sprint |
|---|---|---|---|---|
| S01 | Conducción normal | Seguridad `NORMAL` todo el recorrido; 0 incidentes | 01, 04 | 3 |
| S02 | Conductor autorizado abre la puerta | Autenticación válida + puerta abierta: sin alerta | 01, 07 | 3 |
| S03 | Entrada no autorizada estacionado | Puerta abierta sin autenticación, estacionado, fuera de mantenimiento → `ALERT`; incidente `unauthorized_entry` | 01, 03 | 3 |
| S04 | Solo pérdida de celular | Conectividad `DEGRADED`; seguridad nunca `ALERT`/`INCIDENT` | 01, 02 | 3 |
| S05 | Solo pérdida de GNSS | Conectividad `DEGRADED`; seguridad nunca `ALERT`/`INCIDENT` | 01, 02 | 3 |
| S06 | Pérdida de ambas señales | Conectividad `OFFLINE`; seguridad nunca `ALERT`/`INCIDENT` | 01, 02, 04 | 3 |
| S07 | Corte de energía principal, respaldo activo | Energía `BACKUP`; incidente `power_cut` según contexto; eventos durables | 01, 03 | 3 |
| S08 | Pánico bajo coacción | `INCIDENT` inmediato, modo silencioso, no cerrable sin acción humana autenticada | 01, 03 | 6 |
| S09 | Cámara no disponible | Salud `DEGRADED`; incidente sin clip marca evidencia faltante explícita | 01, 03 | 7 |
| S10 | Sensor de puerta pegado abierto | Sensor `STUCK`, salud `DEGRADED`; no genera alertas de seguridad por sí solo | 01 | 3 |
| S11 | Eventos duplicados y desordenados | Mismo estado final que la secuencia limpia; duplicados sin efecto | 01, 04, 05 | 2 |
| S12 | Crash durante escritura SQLite | Tras reinicio: 0 eventos confirmados perdidos, journal íntegro, estado igual al de replay | 01, 04 | 2 |
| S13 | 72 h offline y luego sincronización | 0 pérdidas, 0 duplicados en nube | 01, 05 | 4 |
| S14 | Tamper más puerta abierta | `ALERT` o `INCIDENT` según reglas; ambas fuentes en la traza | 01, 03 | 6 |
| S15 | Sin cobertura satelital prolongada | Igual que S05 en duración larga; nunca `INCIDENT` por sí solo | 01, 02 | 8 |
| S16 | Deriva del reloj | El orden lo da la secuencia; incertidumbre reflejada en los eventos | 01, 04 | 8 |
| S17 | Batería de respaldo baja | Energía `LOW_POWER`; P0 protegido; salud reportada | 01 | 8 |
| S18 | Mock-cloud responde 429/500 | Reintentos con backoff, sin pérdida ni duplicado | 01, 05 | 4 |
| S19 | Visita de mantenimiento legítima | Ventana de mantenimiento autorizada: puertas abiertas sin alerta, auditado | 01, 03 | 6 |
| S20 | Sin conectividad con conductor válido | Conductor autenticado offline; operación normal, sin alerta | 01, 02 | 6 |

## 3. Interfaz del simulador web (Sprint 5)

Panel de estado de las 4 dimensiones, controles de eventos, línea de tiempo, mapa con coordenadas marcadas como **simuladas**, gráficas de energía y señal, cola de incidentes, panel de evidencia, velocidad de reproducción, reset/replay y exportación de traza. Muestra incertidumbre y fallas de sensores. La API de inyección de eventos solo existe con el edge en modo simulación.

## 4. Invariantes que el runner verifica siempre

Todas las de METODOLOGIA §9, en cada escenario, aunque el escenario no las liste. La lista `invariants` del escenario indica cuáles son el **foco** del escenario.
