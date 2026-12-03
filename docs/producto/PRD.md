# Requisitos de producto (PRD)

Base: handoff de diseño V1 (2026-11-12), traducido y corregido. El alcance por fase está en [MVP_Y_FASES.md](MVP_Y_FASES.md); si hay diferencia, manda ese documento.

## Misión

Sistema local-first de detección autónoma de incidentes y custodia de evidencia para camiones Kenworth/Peterbilt en Colombia. Se desarrolla primero en simulación y luego se despliega en un computador de borde Linux ARM64. Se integra con TruckBI y reutiliza el Teltonika instalado cuando sea posible.

## Actores

Conductor, despachador de flota, operador de seguridad, administrador de flota, jefe de mantenimiento, técnico instalador, operador de plataforma.

## Capacidades del MVP

- Vehículo virtual con sesión de conductor, puertas, pánico, tamper, energía, celular, GNSS, ignición, movimiento y contexto de viaje.
- Motor de incidentes basado en reglas que distingue falla de sensor, sospecha, alerta e incidente reportado por una persona (ADR-0010).
- Journal local append-only con deduplicación y replay ordenado; clips de incidente cifrados con retención.
- Cámara simulada y video desde archivo; detecciones de visión solo como evidencia revisada por humanos; sin identificación biométrica.
- Pánico discreto; autenticación simulada NFC + PIN con anti-replay y almacenamiento seguro; nunca confianza solo en el UID.
- Sincronización con nube mock y luego adaptador TruckBI; ingesta idempotente y separación de tenants.
- Diagnóstico del dispositivo, versión de configuración, línea de tiempo de incidentes, consola de simulación.
- Dos apps Android (Sprint 7B, F1-16): la del operador, que cierra y confirma incidentes con acciones firmadas, y la del conductor, que no tiene forma de cerrar un incidente. El canal de la app del conductor hacia el edge y su stack quedan pendientes de ADR (ADV-0014-74 y -75).

## Requisitos no funcionales (provisionales, se verifican por test)

| ID | Requisito | Verificación |
|---|---|---|
| NFR-01 | Evento de sensor persistido en ≤ 2 s p95 bajo carga de laboratorio | P1 |
| NFR-02 | Evaluación de reglas ≤ 500 ms p95 para eventos sin video | P1 |
| NFR-03 | Replay tras reinicio produce el mismo estado; duplicados en la nube sin doble efecto | INV-04, INV-05 |
| NFR-04 | 72 h offline simuladas sin pérdida de eventos (la autonomía energética se mide aparte en hardware) | P3, F2-06 |
| NFR-05 | 100 % de acciones de alta severidad auditables; 0 comandos inseguros al vehículo | Sprint 6, INV-01 |
| NFR-06 | Cifrado en tránsito; clips cifrados en reposo con llaves gestionadas; retención configurable | Sprint 4, Sprint 7 |

## Aceptación del MVP

Los criterios F1-01 a F1-16 de [MVP_Y_FASES.md](MVP_Y_FASES.md). Ninguna afirmación de desempeño en campo sin datos de campo.
