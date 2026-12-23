# TruckBI Guardian

Sistema local-first de detección de incidentes y custodia de evidencia para camiones de carga pesada (Kenworth/Peterbilt) en Colombia.

Guardian **detecta y documenta**; nunca actúa sobre el vehículo. No corta el motor, no bloquea puertas, no interfiere señales y no escribe en el bus CAN.

## Estado

**Fase 1, Sprint 1: esqueleto, contratos y reloj virtual.** Hay validación de contratos, reloj virtual, IDs deterministas, fuente simulada y un runner de escenarios con CLI. Todavía no hay journal, reducer ni reglas (Sprints 2 y 3).

| Fase | Qué es | Estado |
|---|---|---|
| 1. MVP de software | Todo el sistema en simulación con nube mock | En curso |
| 2. Del software al hardware | El mismo software sobre hardware real en banco | Pendiente |
| 3. Del hardware al camión | Piloto en 2 a 5 camiones | Pendiente |

## Por dónde empezar

- [docs/README.md](docs/README.md): índice de la documentación.
- [CLAUDE.md](CLAUDE.md): reglas para agentes de IA (y buenas reglas para personas).
- [CONTRIBUTING.md](CONTRIBUTING.md): cómo contribuir.
- [docs/roadmap/ROADMAP.md](docs/roadmap/ROADMAP.md): qué sigue.

## Desarrollo

Requisitos: [uv](https://docs.astral.sh/uv/) 0.11 o superior (descarga Python 3.12 solo). En Windows, trabajar dentro de WSL2: el paquete de contratos usa un enlace simbólico a `packages/contracts/schemas/`.

```bash
uv sync                                    # entorno con dependencias fijadas en uv.lock
uv run guardian scenario run S06           # reproduce S06 en el reloj virtual, 3 replays
uv run pytest tests/unit tests/spec --cov  # L1 con cobertura (exige 100 %)
uv run pytest tests/integration tests/e2e tests/invariants tests/security
uv run pytest tests/load                   # carga; P4 necesita Docker (k6) y tarda unos 6 min
uv run pytest tests/system                 # sistema: levanta deploy/compose.yaml, necesita Docker
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports
```

Las compuertas completas están en [`.github/workflows/ci.yml`](.github/workflows/ci.yml) y en [QUALITY_GATES.md](docs/metodologia/QUALITY_GATES.md).

## Validar los contratos localmente

```bash
uvx check-jsonschema --check-metaschema packages/contracts/schemas/*.json
uvx check-jsonschema --schemafile packages/contracts/schemas/guardian-event.v1.schema.json packages/contracts/examples/valid/*.json
uvx check-jsonschema --schemafile packages/contracts/schemas/scenario.v1.schema.json scenarios/*.json
```
