# ADR-0009: Sin microservicios prematuros

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Decisión

Un proceso en el edge (con trabajadores supervisados si hace falta para video y cifrado), un servicio mock-cloud y una UI web simple. Se divide en servicios solo con una necesidad medida y una ADR.

## Cómo se verifica

Revisión de arquitectura en cada sprint; las métricas de carga justifican cualquier división.
