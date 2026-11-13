# Informe de Sprint 0: Fundación

- Estado: en revisión (PR abierto, pendiente de aprobación de ian)
- Objetivo: metodología, MVP, roadmap, arquitectura y contratos escritos y revisados antes de escribir código.

## Entregado

- Metodología, protocolo adversarial, prompts de agentes, compuertas de calidad (`docs/metodologia/`).
- MVP y criterios de salida por fase, PRD (`docs/producto/`).
- Roadmap sprint por sprint e incógnitas (`docs/roadmap/`).
- Arquitectura y ADRs 0001–0012 (`docs/arquitectura/`).
- Schema de evento v1 (25 tipos) y de escenarios con ejemplos válidos e inválidos (`packages/contracts/`), escenario S06 (`scenarios/`), script `tools/check-invalid-examples.sh`.
- Modelo de amenazas y registro de riesgos (`docs/seguridad/`).
- Hardware, auditoría TruckBI, IA y mantenimiento.
- `CLAUDE.md`, `CONTRIBUTING.md`, `SECURITY.md`, plantilla de PR, CODEOWNERS.
- CI de documentación: G14 (gitleaks), G18 (contratos), G23 (markdownlint y enlaces).

## Pruebas

- Unitarias, integración, E2E: no aplica (sin código de aplicación).
- Contratos: 6 eventos válidos y 1 escenario pasan; 21 eventos inválidos y 11 escenarios inválidos fallan, cada uno con su error esperado.
- Seguridad: gitleaks con reglas propias y su propio test de regresión (20 positivos con su regla y 3 negativos); acciones del CI fijadas por SHA; modelo de amenazas con 26 amenazas; ataque adversarial a los schemas.
- Carga: no hay código que medir. Exención **solicitada** en el PR; pendiente de la aprobación de ian.

## Revisión adversarial

Ver [docs/revisiones/PR-0001.md](../revisiones/PR-0001.md).

## Incógnitas

Todas abiertas; ver [INCOGNITAS.md](../roadmap/INCOGNITAS.md). Nuevas: U-11 (plan de GitHub y máquina de referencia), U-16 (canal de reporte de vulnerabilidades).

## Siguiente

Sprint 1: esqueleto, contratos y reloj virtual.
