# TruckBI Guardian

Sistema local-first de detección de incidentes y custodia de evidencia para camiones de carga pesada (Kenworth/Peterbilt) en Colombia.

Guardian **detecta y documenta**; nunca actúa sobre el vehículo. No corta el motor, no bloquea puertas, no interfiere señales y no escribe en el bus CAN.

## Estado

**Fase 1, Sprint 0: Fundación.** Todavía no hay código de aplicación. El primer código llega en el Sprint 1.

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

## Validar los contratos localmente

```bash
uvx check-jsonschema --check-metaschema packages/contracts/schemas/*.json
uvx check-jsonschema --schemafile packages/contracts/schemas/guardian-event.v1.schema.json packages/contracts/examples/valid/*.json
uvx check-jsonschema --schemafile packages/contracts/schemas/scenario.v1.schema.json scenarios/*.json
```
