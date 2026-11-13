# Informe de Sprint 0: Fundación

- Estado: cerrado. PR #1 fusionado por ian el 13 de noviembre de 2026; las 8 decisiones del PR fueron aprobadas por ian ese mismo día.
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
- Carga: no hay código que medir. Exención aprobada por ian el 13 de noviembre de 2026.

## Revisión adversarial

Ver [docs/revisiones/PR-0001.md](../revisiones/PR-0001.md).

## Decisiones de ian (aprobadas el 13 de noviembre de 2026)

1. Exención de la prueba de carga del Sprint 0.
2. Interpretación de "toda función que funciona tiene test de integración" (METODOLOGIA §2.2).
3. Aceptar como riesgo el residual 51b (`id` libres que podrían contener datos personales).
4. Diferir los tests `bats` de `tools/check-invalid-examples.sh` al Sprint 1.
5. U-11: mantener el control de `main` por proceso más el job `main-via-pr` mientras no haya protección de ramas.
6. Redacción de INV-06 con la excepción del cierre por operador.
7. Relajación de G19 a 2 veces el umbral en runner alojado.
8. Fusionar con squash. El PR #1 se fusionó con merge commit, así que el commit `2cd7aa0` quedó en `main` (silenciado en `.gitleaksignore` por su huella exacta, ver A-01 en PR-0001). Se recomienda dejar solo squash en los ajustes del repositorio.

## Incógnitas

Todas abiertas; ver [INCOGNITAS.md](../roadmap/INCOGNITAS.md). Nuevas: U-11 (plan de GitHub y máquina de referencia), U-16 (canal de reporte de vulnerabilidades).

## Siguiente

Sprint 1: esqueleto, contratos y reloj virtual.
