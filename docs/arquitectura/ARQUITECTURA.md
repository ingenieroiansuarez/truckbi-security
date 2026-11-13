# Arquitectura

## Flujo en tiempo de ejecución

```text
Sensores / Teltonika / video ─► adaptador ─► evento normalizado (schema v1)
      ─► inbox durable ─► reducer determinista + motor de reglas
      ─► incidentes / evidencia / outbox ─► adaptador de nube ─► mock-cloud o TruckBI
```

- El simulador produce **exactamente** los mismos eventos normalizados que los adaptadores reales.
- La UI lee proyecciones; nunca muta el estado del núcleo directamente.
- La nube nunca es dependencia para decidir (INV-06).

## Puertos

| Puerto | Implementación simulada (Fase 1) | Implementación física (Fase 2+) |
|---|---|---|
| `Clock` | `VirtualClock` | Reloj del sistema + RTC + hora GNSS |
| `SensorSource` | `SimulatedSensorSource` (solo tipos de sensor; rechaza acciones, configuración, mantenimiento e identidad, ADV-0002-53) | ESP32-S3 por serial autenticado |
| `VideoSource` | Archivo de video | Cámara |
| `PowerStatusSource` | Simulada | Medición de energía |
| `PositionSource` | Simulada (coordenadas marcadas) | GNSS / Teltonika |
| `TelemetrySource` | Simulada | Teltonika / J1939 solo lectura |
| `IdentityVerifier` | Reto-respuesta simulado (Sprint 1: `SimulatedPortInputs`, que también hace de doble de `ConfigurationProvider` y `OperatorActionSource`) | Lector NFC + elemento seguro |
| `KeyStore` | En software (solo desarrollo) | Elemento seguro / TPM |
| `EventStore` | SQLite WAL | SQLite WAL en SSD |
| `EvidenceStore` | Disco local cifrado | SSD cifrado |
| `IncidentPublisher` | mock-cloud | TruckBI (tras TB-2) |
| `ConfigurationProvider` | Archivo / mock-cloud (firmada) | Nube (firmada, con límites duros en el edge) |
| `OperatorActionSource` | mock-cloud (`/actions` firmadas) | Nube (canal definido por ADR en el Sprint 4) |
| `OutboundPort` | Instrumentado: registra todo mensaje saliente para el test de INV-01 (b) | Mismo puerto; toda salida HTTP, serial o socket pasa por aquí |

No existe ningún puerto de actuación (ADR-0007). Toda salida del edge pasa por `OutboundPort`, que solo admite una lista cerrada de tipos de mensaje que no actúan.

## Decisiones

Ver [adr/README.md](adr/README.md).

## Despliegue

Windows → WSL2 → Docker Compose para pruebas Linux. CI construye imágenes linux/amd64 y linux/arm64. El hardware requiere benchmarking, pruebas térmicas, watchdog, cortes de energía y validación EMC automotriz (Fase 2).

## Escala

| Flota | Necesidad principal |
|---|---|
| 0–5 | Piloto local, aprovisionamiento manual |
| 5–50 | Identidad y aprovisionamiento de dispositivos |
| 50–250 | Colas, almacenamiento de objetos, aislamiento de tenants |
| 250–1 000 | Ingesta horizontal, OTA por anillos, monitoreo, SLOs, recuperación ante desastres |

La capacidad se planea por eventos/s y carga de clips, no solo por número de vehículos.

## Estructura de los tests (desde el Sprint 1)

ADR-0006 lista `tests/` con `e2e/`, `security/`, `load/`, `architecture/` y `faults/`. El Sprint 1 usa:

| Carpeta | Nivel (METODOLOGIA §2) | Quién la escribe |
|---|---|---|
| `tests/unit/` | L1 | Autor |
| `tests/spec/` | L1, tests de especificación (§3.1) | Especificador; el autor no la modifica |
| `tests/integration/` | L2 | Autor |
| `tests/e2e/` | L3 (CLI de punta a punta) | Autor |
| `tests/invariants/` | G13: INV-01 (a), INV-06 (arquitectura), INV-07 (schema); hace de `architecture/` | Autor |
| `tests/security/` | L6 | Autor |
| `tests/load/` | L7 (humo) | Autor |
| `tests/tools/` | Tests `bats` de los scripts de `tools/` | Autor |

`tests/faults/` llega con el harness de fallas del Sprint 2.
