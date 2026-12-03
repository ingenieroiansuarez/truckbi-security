# Registro de decisiones de arquitectura (ADR)

Las ADRs 0001–0009 vienen del handoff de diseño (2026-11-12), traducidas y corregidas. Las ADRs 0010–0012 son nuevas y cierran huecos que encontró la revisión del handoff. Pasaron a **Aceptado** cuando ian fusionó el PR del Sprint 0 (#1) el 13 de noviembre de 2026. Las ADRs nuevas quedan en **Propuesto** hasta que ian fusione su PR.

Una ADR aceptada no cambia su contenido: se reemplaza con una nueva que la referencia. El único cambio permitido sobre una ADR aceptada es su campo *Estado* (por ejemplo, a "Reemplazado por ADR-XXXX"). Usa [PLANTILLA.md](PLANTILLA.md).

| ADR | Título | Estado |
|---|---|---|
| [0001](0001-python-edge.md) | Python 3.12 en el edge | Aceptado |
| [0002](0002-simulador-react.md) | Simulador en React + TypeScript + Vite | Aceptado |
| [0003](0003-sqlite-wal.md) | SQLite en modo WAL para persistencia local | Aceptado |
| [0004](0004-frontera-nube.md) | Frontera con la nube y TruckBI | Aceptado |
| [0005](0005-reglas-antes-que-ml.md) | Reglas antes que ML | Aceptado |
| [0006](0006-monorepo-modular.md) | Monorepo modular | Aceptado |
| [0007](0007-aislamiento-actuadores.md) | Aislamiento de actuadores | Aceptado |
| [0008](0008-versionado-eventos.md) | Versionado de eventos | Aceptado |
| [0009](0009-sin-microservicios-prematuros.md) | Sin microservicios prematuros | Aceptado |
| [0010](0010-modelo-de-estados.md) | Modelo de estados ortogonales y salida de incidentes | Aceptado |
| [0011](0011-identidad-y-orden-de-eventos.md) | Identidad, secuencia y orden de eventos | Aceptado |
| [0012](0012-presupuesto-disco-y-retencion.md) | Presupuesto de disco y retención sin perder eventos críticos | Aceptado |
| [0013](0013-validacion-de-contratos.md) | Validación de contratos en Python: el schema manda | Aceptado |
| [0014](0014-journal-sqlite.md) | Diseño del journal local en SQLite | Propuesto |
| [0015](0015-ci-en-runner-propio.md) | CI en un runner propio en WSL | Aceptado |
| [0016](0016-reglas-v1-y-tiempo-del-reducer.md) | Reglas v1 del reducer y el tiempo de las reglas | Propuesto |
| [0017](0017-proyeccion-viva-del-reducer.md) | Proyección viva del reducer en el edge | Propuesto |
| [0018](0018-credencial-de-dispositivo.md) | Credencial de dispositivo y firma de peticiones a la nube | Aceptado |
| [0019](0019-apps-android-y-panico-desde-el-telefono.md) | Apps Android del operador y del conductor, y el pánico desde el teléfono | Propuesto |
