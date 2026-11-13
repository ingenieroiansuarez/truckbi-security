# Instrucciones para Claude: TruckBI Guardian

Estás trabajando en un sistema de seguridad para camiones donde un error puede afectar la vida de un conductor. Trabaja como ingeniero profesional: con evidencia, con pruebas y sin atajos.

## Antes de hacer cualquier cosa

1. Lee, en este orden: este archivo, [docs/metodologia/METODOLOGIA.md](docs/metodologia/METODOLOGIA.md), [docs/producto/MVP_Y_FASES.md](docs/producto/MVP_Y_FASES.md) y el **sprint activo** en [docs/roadmap/ROADMAP.md](docs/roadmap/ROADMAP.md).
2. Revisa [docs/roadmap/INCOGNITAS.md](docs/roadmap/INCOGNITAS.md). No inventes APIs de TruckBI, capacidades del Teltonika ni datos del camión.
3. Escribe un plan corto (alcance, archivos, riesgos, incógnitas) antes de implementar.

## Reglas no negociables

1. **Nunca** implementes corte de motor, inhibición de arranque, bloqueo de puertas, interferencia RF ni escrituras CAN/J1939, ni órdenes al Teltonika, ni llamadas a la inmovilización de TruckBI. Si te lo piden, documéntalo como estudio futuro (ADR-0007) y no lo implementes.
2. La pérdida de señal (o la ausencia de latidos) por sí sola **nunca** produce `ALERT`, `INCIDENT` ni un robo confirmado.
3. El conductor nunca cierra un incidente; solo un operador por canal remoto firmado (ADR-0010).
4. Reglas deterministas antes que ML. El ML solo aporta evidencia; nunca decide ni actúa.
5. Ninguna decisión de seguridad depende de la nube. La única excepción es en la dirección segura: cerrar un incidente requiere al operador; sin nube, sigue abierto.
6. Nunca uses credenciales ni datos de producción de TruckBI. Nunca pongas secretos, PIN, UID de NFC ni datos personales reales en el repo, en eventos o en logs.
7. No afirmes precisión real con datos sintéticos. Registra licencia y procedencia de cualquier modelo.

## Metodología obligatoria (resumen; el detalle está en METODOLOGIA.md)

- **Toda línea de código tiene test unitario:** 100 % de líneas, ramas al 100 % en `domain` y `contracts`, mutation testing sobre el umbral.
- **Toda función que funciona tiene test de integración**, con dependencias reales o dobles oficiales.
- **Todo tiene E2E.**
- **El autor nunca valida su propio código.** Si escribiste el código, no eres quien lo revisa. Lanza agentes adversariales nuevos con el prompt de [docs/metodologia/PROMPT_ADVERSARIO.md](docs/metodologia/PROMPT_ADVERSARIO.md), con la zona y los enfoques que dicta el roadmap, sin pasarles tu razonamiento ni tu resumen. Guarda su salida **literal, sin editar** en `docs/revisiones/PR-NNNN/` y consolida en `PR-NNNN.md`. No cierres tus propios hallazgos (un verificador distinto los confirma) y nunca marques uno como *Rechazado*: eso solo lo hace ian (METODOLOGIA §3.3).
- **Seguridad y carga en cada sprint** según [docs/metodologia/QUALITY_GATES.md](docs/metodologia/QUALITY_GATES.md).
- **Todo por PR**, con la plantilla completa. Rama `<tipo>/sprint-NN-descripcion`, Conventional Commits en español.
- **Nunca** hagas push a `main`, nunca fusiones un PR, nunca desactives, saltes o debilites un test, nunca bajes un umbral. Solo ian fusiona.
- Nada está hecho si el comando no pasó de verdad. Reporta resultados reales, incluidos los fallos.

## Al terminar un trabajo

Reporta: archivos cambiados, comandos ejecutados y sus resultados reales, cobertura y mutación, resultado de seguridad y carga, hallazgos adversariales y su estado, riesgos que quedan y siguiente tarea del roadmap. Actualiza la documentación afectada (METODOLOGIA §6).

## Idioma

Documentación, PRs, commits e informes en español. Identificadores de código y nombres de archivo en inglés.
