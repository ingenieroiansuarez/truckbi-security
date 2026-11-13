# ADR-0011: Identidad, secuencia y orden de eventos

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

El handoff pide un `sequence` monótono por dispositivo pero no dice qué pasa si el dispositivo se reinicia, si se reemplaza el almacenamiento o si el reloj salta. Un reloj de pared no sirve para ordenar eventos en un dispositivo que puede estar días sin hora de red.

## Decisión

- `event_id`: UUID (v4 en producción; derivado de la semilla en simulación para determinismo). Es la clave de deduplicación en todo el sistema.
- `sequence`: entero monótono por dispositivo, **persistido** en la misma transacción que el evento. Nunca se reinicia en un reinicio normal.
- `boot_id`: UUID nuevo en cada arranque del proceso. Permite detectar reinicios y correlacionar.
- Si el almacenamiento se pierde o se reemplaza, el dispositivo debe re-aprovisionarse con una **época** nueva (`device_epoch`, entero que sube); la nube ordena por `(device_id, device_epoch, sequence)`. La época se agrega al schema en una versión menor cuando llegue el aprovisionamiento (Fase 2); en Fase 1 la época es 0.
- `occurred_at` es la mejor estimación UTC; `clock_uncertainty_ms` dice cuánto confiar en ella. El orden dentro de un dispositivo lo da `sequence`, no `occurred_at`.
- `correlation_id` agrupa eventos de un mismo incidente; `causation_id` apunta al evento que causó este (para eventos derivados como `incident.created`). Ambos son UUID o `null`.
- Un evento con un `event_id` ya visto se descarta sin efecto (idempotencia). ADR-0014 lo precisa: solo si el contenido es el mismo; un `event_id` repetido con otro contenido es una anomalía de integridad (`event_id_reused`). Un evento con `sequence` repetida pero `event_id` distinto es una anomalía de integridad y se registra.

## Cómo se verifica

Tests de propiedades de orden y deduplicación (S11); reinicios en el harness de fallas; deriva de reloj (S16).
