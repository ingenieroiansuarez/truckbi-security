# Documentación de TruckBI Guardian

Orden de lectura para alguien nuevo (persona o agente):

1. [CLAUDE.md](../CLAUDE.md): reglas de trabajo.
2. [metodologia/METODOLOGIA.md](metodologia/METODOLOGIA.md): cómo se trabaja, pruebas, DoD, invariantes.
3. [producto/MVP_Y_FASES.md](producto/MVP_Y_FASES.md): qué se construye y cuándo se pasa de fase.
4. [roadmap/ROADMAP.md](roadmap/ROADMAP.md): sprint activo y lo que sigue.
5. [seguridad/MODELO_AMENAZAS.md](seguridad/MODELO_AMENAZAS.md).
6. [arquitectura/ARQUITECTURA.md](arquitectura/ARQUITECTURA.md) y [arquitectura/adr/](arquitectura/adr/README.md).
7. [contratos/PROTOCOLO_EVENTOS.md](contratos/PROTOCOLO_EVENTOS.md).
8. [simulador/ESCENARIOS.md](simulador/ESCENARIOS.md).

| Carpeta | Contenido |
|---|---|
| `metodologia/` | Metodología, protocolo adversarial, prompts de agentes, compuertas de calidad |
| `producto/` | PRD, MVP y fases |
| `roadmap/` | Roadmap sprint por sprint, incógnitas |
| `arquitectura/` | Arquitectura y ADRs |
| `contratos/` | Protocolo de eventos y API |
| `simulador/` | Escenarios y simulador |
| `seguridad/` | Modelo de amenazas, registro de riesgos |
| `hardware/` | BOM candidata, puertos, migración |
| `integracion/` | Auditoría de TruckBI |
| `ia/` | Estrategia de modelos |
| `mantenimiento/` | Línea de mantenimiento |
| `revisiones/` | Registros de revisión adversarial por PR |
| `handoff/` | Procedencia y correcciones al handoff original |
| `sprints/` | Informes de cierre de sprint (desde el Sprint 0) |
| `trazabilidad/` | Matriz requisito → tests (desde el Sprint 1) |

## Material para inversionistas

El sitio informativo para inversionistas vive en [`apps/investor-site/`](../apps/investor-site/README.md). Su contenido sale de esta documentación (roadmap, arquitectura, hardware) y su modelo de costos declara sus supuestos en ese README. Si cambia el roadmap, la BOM o el avance de un sprint, se actualiza también `apps/investor-site/src/data/content.ts`.
