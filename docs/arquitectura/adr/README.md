# Registro de decisiones de arquitectura (ADR)

Las ADRs 0001–0009 vienen del handoff de diseño (2026-11-12), traducidas y corregidas. Las ADRs 0010–0012 son nuevas y cierran huecos que encontró la revisión del handoff. Todas quedan en estado **Propuesto** hasta que ian fusione el PR del Sprint 0; al fusionarse pasan a **Aceptado**.

Una ADR aceptada no cambia su contenido: se reemplaza con una nueva que la referencia. El único cambio permitido sobre una ADR aceptada es su campo *Estado* (por ejemplo, a "Reemplazado por ADR-XXXX"). Usa [PLANTILLA.md](PLANTILLA.md).

| ADR | Título | Estado |
|---|---|---|
| [0001](0001-python-edge.md) | Python 3.12 en el edge | Propuesto |
| [0002](0002-simulador-react.md) | Simulador en React + TypeScript + Vite | Propuesto |
| [0003](0003-sqlite-wal.md) | SQLite en modo WAL para persistencia local | Propuesto |
| [0004](0004-frontera-nube.md) | Frontera con la nube y TruckBI | Propuesto |
| [0005](0005-reglas-antes-que-ml.md) | Reglas antes que ML | Propuesto |
| [0006](0006-monorepo-modular.md) | Monorepo modular | Propuesto |
| [0007](0007-aislamiento-actuadores.md) | Aislamiento de actuadores | Propuesto |
| [0008](0008-versionado-eventos.md) | Versionado de eventos | Propuesto |
| [0009](0009-sin-microservicios-prematuros.md) | Sin microservicios prematuros | Propuesto |
| [0010](0010-modelo-de-estados.md) | Modelo de estados ortogonales y salida de incidentes | Propuesto |
| [0011](0011-identidad-y-orden-de-eventos.md) | Identidad, secuencia y orden de eventos | Propuesto |
| [0012](0012-presupuesto-disco-y-retencion.md) | Presupuesto de disco y retención sin perder eventos críticos | Propuesto |
