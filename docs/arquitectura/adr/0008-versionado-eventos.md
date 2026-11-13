# ADR-0008: Versionado de eventos

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Decisión

- Cada evento lleva `schema_version` con formato `MAYOR.MENOR`.
- Cambios aditivos (campo opcional nuevo, tipo de evento nuevo, valor de enum nuevo) suben la versión menor. Son compatibles **para receptores actualizados**, pero no para receptores viejos: como el schema usa `additionalProperties: false` y listas cerradas, un receptor 1.0 rechaza un evento 1.1 que traiga algo nuevo. Por eso:
  - **El receptor se actualiza antes que los emisores** (nube antes que edge; edge antes que placa de sensores).
  - El edge consulta en `GET /v1/devices/{device_id}/config` la versión máxima que acepta la nube y no emite eventos de una versión mayor a esa.
  - Un `rejected` por versión desconocida **no se descarta**: el evento queda en el outbox y se reintenta cuando el receptor anuncia la versión. Ver PROTOCOLO_EVENTOS §3.
- `schema_version` acepta `1.0` a `1.999`.
- Cambios incompatibles crean una versión mayor nueva con su propio schema; el receptor soporta la mayor anterior durante al menos una versión de software.
- Los timestamps son UTC con sufijo `Z`. La incertidumbre del reloj se representa explícitamente (`clock_uncertainty_ms`). El orden por dispositivo lo da la secuencia (ADR-0011), no el timestamp.

## Corrección al handoff

El schema del handoff fijaba `schema_version` con `const: "1.0"`, lo que haría inválido cualquier evento 1.1 y contradice la regla de cambios aditivos. Se cambia a un patrón `^1\.(0|[1-9][0-9]{0,2})$`.

## Cómo se verifica

G18; tests de compatibilidad que validan fixtures de cada versión menor anterior.
