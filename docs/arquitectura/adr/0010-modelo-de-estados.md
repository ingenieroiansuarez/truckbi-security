# ADR-0010: Modelo de estados ortogonales y salida de incidentes

- Estado: Propuesto
- Fecha: 2026-11-13
- Decisores: ian

## Contexto

El handoff define tres dimensiones de estado (seguridad, conectividad, energía) pero no define las transiciones, no dice qué significa `RECOVERY` ni quién saca al sistema de `INCIDENT`, y el PRD pide distinguir "falla de sensor" sin que exista un estado para eso.

## Decisión

Cuatro dimensiones independientes, cada una con su propia máquina de estados:

| Dimensión | Estados |
|---|---|
| Seguridad | `NORMAL`, `SUSPICIOUS`, `ALERT`, `INCIDENT`, `RECOVERY` |
| Conectividad | `ONLINE`, `DEGRADED`, `OFFLINE` |
| Energía | `MAIN`, `BACKUP`, `LOW_POWER` |
| Salud del dispositivo (nueva) | `HEALTHY`, `DEGRADED`, `FAULT` (por sensor: `OK`, `STUCK`, `MISSING`, `UNKNOWN`) |

Reglas base (el detalle exacto se fija con tests de especificación en el Sprint 3):

1. `panic.pressed` lleva a `INCIDENT` (incidente reportado por persona).
2. Pérdida de GNSS, celular o ambas cambia **solo** la conectividad. Puede contribuir a `SUSPICIOUS` combinada con otra evidencia según reglas configurables, pero nunca lleva sola a `ALERT` ni a `INCIDENT` (INV-02).
3. Puerta abierta sin conductor autenticado lleva a `ALERT` solo si se cumplen condiciones de contexto configurables (vehículo estacionado, fuera de ventana de mantenimiento, etc.).
4. Un sensor en falla (`STUCK`, `MISSING`) cambia la salud del dispositivo y **no** genera alertas de seguridad por sí mismo; sus lecturas se marcan como no confiables.
5. **Salida de `INCIDENT`:** solo por acción humana autenticada (operador o conductor con credencial válida, no bajo coacción) que pasa a `RECOVERY`; de `RECOVERY` a `NORMAL` tras condiciones configurables. El sistema nunca cierra un incidente solo.
6. Cada transición registra la regla que la causó y los `event_id` fuente (INV-03).

## Consecuencias

- El reducer es puro: `(estado, evento) → (estado nuevo, decisiones)`. Fácil de probar con propiedades.
- La tabla de transiciones completa (incluidas las prohibidas) se versiona en el código y se prueba exhaustivamente.

## Cómo se verifica

Tests unitarios de cada transición; propiedades de INV-02/03/04; escenarios S01–S20.
