# ADR-0006: Monorepo modular

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Decisión

Un solo repositorio con esta estructura:

```text
apps/
  edge/          proceso del edge (composición, API local)
  simulator/     UI web React + TS
  mock-cloud/    nube mock (FastAPI)
packages/
  domain/        dominio puro: reloj, estados, reglas, incidentes (sin E/S)
  contracts/     JSON Schemas, modelos generados, ejemplos
  adapters/      implementaciones de puertos: simuladas y físicas
  vision/        experimento de visión (opcional)
  maintenance/   línea M
scenarios/       escenarios S01–S21 (JSON)
tests/           e2e/, security/, load/, architecture/, faults/
perf/baselines/  líneas base de carga
docs/            esta documentación
```

Las dependencias permitidas se declaran en `import-linter` (G04): `domain` no depende de nada del repo salvo `contracts`; `adapters` dependen de `domain` y `contracts`; `apps` componen todo. No existe `packages/actuators` ni equivalente (INV-01).

## Consecuencias

Una sola CI, versionado conjunto de contratos y código, refactors atómicos.

## Cómo se verifica

G04.
