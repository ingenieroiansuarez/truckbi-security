# ADR-0010: Modelo de estados ortogonales y salida de incidentes

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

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
2. **Pérdida de señal.** La pérdida de GNSS, celular o ambas cambia **solo** la conectividad y deja la seguridad como estaba. Nunca lleva a `ALERT` ni a `INCIDENT` por sí sola (INV-02). Solo puede elevar la seguridad a `SUSPICIOUS` si en la misma ventana configurable hay **evidencia independiente** de esta lista cerrada:
   - `door.opened` sin conductor autenticado con el vehículo estacionado.
   - `tamper.detected` (excepto `camera_occluded` cuando la cámara también perdió enlace).
   - `power.main_lost`.
   - `identity.failed` repetido (umbral configurable).
   - `panic.pressed` (que de todos modos lleva a `INCIDENT` por la regla 1).

   No cuentan como evidencia: otros eventos `connectivity.*`, la ausencia de latidos, `device.sensor_fault` con falla `missing` y cualquier evento que sea consecuencia de la propia pérdida de enlace. Pasar de `SUSPICIOUS` a `ALERT` exige además una segunda evidencia independiente de la lista. La nube aplica la misma regla: la ausencia de latidos de un dispositivo se muestra como conectividad `OFFLINE` o desconocida, nunca como tamper ni robo.
3. Puerta abierta sin conductor autenticado lleva a `ALERT` solo si se cumplen condiciones de contexto configurables (vehículo estacionado, fuera de una ventana de mantenimiento abierta con `maintenance.window_opened`, etc.).
4. Un sensor en falla (`STUCK`, `MISSING`) cambia la salud del dispositivo y **no** genera alertas de seguridad por sí mismo; sus lecturas se marcan como no confiables.
5. **Salida de `INCIDENT` y protección contra coacción.** El sistema nunca cierra un incidente solo, y **el conductor nunca lo cierra**. Así, quien coaccione al conductor no puede obligarlo a borrar la alerta.
   - El conductor, autenticado con NFC + PIN, solo puede emitir `incident.action` con `acknowledge` o `request_recovery`. Eso queda registrado y se envía al operador, pero el incidente sigue abierto y se sigue reportando.
   - Solo un **operador** autenticado, por un canal remoto firmado (`channel: remote_signed`), puede emitir `close`. El incidente pasa a `RECOVERY`.
   - De `RECOVERY` a `NORMAL` se pasa solo por una segunda acción del operador (`close` confirmado) o al vencer un plazo configurable **sin** evidencia nueva. El plazo solo corre después del cierre del operador, nunca antes.
   - Sin nube, un incidente sigue abierto. Ese es el lado seguro, y no contradice INV-06: ninguna decisión de seguridad depende de la nube, y la única excepción de INV-06 es justamente esta, en la dirección segura (cerrar requiere al operador; sin nube, el incidente sigue abierto).
   - El canal de acciones remotas firmadas se define con una ADR en el Sprint 4. El PIN de coacción (U-12) es una protección adicional que no se necesita para que esta regla sea segura.
6. Cada transición emite `security.state_changed` con la regla que la causó y los `event_id` fuente (INV-03). Cada cierre referencia su `incident.action` (`action_event_id`).
7. Toda la configuración que afecta a estas reglas (umbrales, ventanas, contexto) llega firmada y versionada (`config.applied`). El edge tiene **límites duros** que la configuración no puede relajar: por ejemplo, no se puede desactivar la regla 1, ninguna ventana de mantenimiento puede durar más de 12 horas *(provisional)*, y ningún umbral puede convertir la pérdida de señal en evidencia.

## Consecuencias

- El reducer es puro: `(estado, evento) → (estado nuevo, decisiones)`. Fácil de probar con propiedades.
- La tabla de transiciones completa (incluidas las prohibidas) se versiona en el código y se prueba exhaustivamente.

## Cómo se verifica

Tests unitarios de cada transición; propiedades de INV-02/03/04; escenarios S01–S21.
