# ADR-0004: Frontera con la nube y TruckBI

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

Existe una plataforma TruckBI cuyo repositorio todavía no se ha auditado (U-01). No se debe construir un ERP paralelo ni asumir APIs que no se han visto.

## Decisión

- Guardian define **puertos** hacia la nube (`IncidentPublisher`, `ConfigurationProvider`, carga de evidencia).
- Hasta la auditoría TB-1 solo existe el adaptador `apps/mock-cloud`.
- Transporte: HTTPS por lotes primero. MQTT/TLS solo después de una evaluación operativa con ADR.
- El `tenant_id` lo determina la credencial del dispositivo en el servidor, nunca el payload.
- Después de TB-1, una ADR de integración define el mapeo a entidades reales de TruckBI, prefiriendo migraciones aditivas y sin duplicar usuarios, vehículos ni viajes.
- Guardian **no** llama endpoints de inmovilización existentes de TruckBI (ver ADR-0007).

## Consecuencias

- La Fase 1 se puede cerrar sin TruckBI.
- El adaptador real debe pasar los mismos tests de contrato que el mock.

## Cómo se verifica

Tests de contrato compartidos entre mock y adaptador real; suite de cruce de tenants (F1-09).
