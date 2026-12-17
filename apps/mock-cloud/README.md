# guardian-mock-cloud

Nube mock de Guardian: el doble oficial de la nube en la Fase 1 ([ADR-0004](../../docs/arquitectura/adr/0004-frontera-nube.md), [SPRINT-04-PLAN §4.5](../../docs/sprints/SPRINT-04-PLAN.md)). No comparte código con el edge (contrato de import-linter).

- `create_app(registry=..., store=..., clock=...)`: la app FastAPI con `POST /v1/devices/{device_id}/events:batch`.
- `DeviceRecord`: una entrada del registro (llave pública Ed25519, tenant, vehículo y `device_id` autorizados, [ADR-0018](../../docs/arquitectura/adr/0018-credencial-de-dispositivo.md)).
- `CloudStore.open(path)`: su store SQLite (eventos aceptados por tenant, anomalías y nonces).

Todo es sintético: las llaves se generan en cada corrida y nunca se guardan en el repo. `source: simulation` solo se acepta con `GUARDIAN_ENV=simulation`. Sin TLS (R26): en despliegue, TLS siempre.
