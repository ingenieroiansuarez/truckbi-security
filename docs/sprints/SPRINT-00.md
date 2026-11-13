# Informe de Sprint 0: Fundación

- Estado: en revisión (PR abierto, pendiente de aprobación de ian)
- Objetivo: metodología, MVP, roadmap, arquitectura y contratos escritos y revisados antes de escribir código.

## Entregado

- Metodología, protocolo adversarial, prompts de agentes, compuertas de calidad (`docs/metodologia/`).
- MVP y criterios de salida por fase, PRD (`docs/producto/`).
- Roadmap sprint por sprint e incógnitas (`docs/roadmap/`).
- Arquitectura y ADRs 0001–0012 (`docs/arquitectura/`).
- Schema de evento v1 y de escenarios con ejemplos válidos e inválidos (`packages/contracts/`), escenario S06 (`scenarios/`).
- Modelo de amenazas y registro de riesgos (`docs/seguridad/`).
- Hardware, auditoría TruckBI, IA y mantenimiento.
- `CLAUDE.md`, `CONTRIBUTING.md`, `SECURITY.md`, plantilla de PR, CODEOWNERS.
- CI de documentación: G14 (gitleaks), G18 (contratos), G23 (markdownlint y enlaces).

## Pruebas

- Unitarias, integración, E2E: no aplica (sin código de aplicación).
- Contratos: 3 ejemplos válidos y 1 escenario pasan; 6 ejemplos inválidos son rechazados.
- Seguridad: gitleaks; modelo de amenazas inicial.
- Carga: no aplica (sin código). Exención solicitada en el PR.

## Revisión adversarial

Ver [docs/revisiones/PR-0001.md](../revisiones/PR-0001.md).

## Incógnitas

Todas abiertas; ver [INCOGNITAS.md](../roadmap/INCOGNITAS.md). Nueva: U-11 (plan de GitHub sin protección de ramas).

## Siguiente

Sprint 1: esqueleto, contratos y reloj virtual.
