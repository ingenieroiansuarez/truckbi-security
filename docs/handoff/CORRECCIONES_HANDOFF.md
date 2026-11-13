# Procedencia y correcciones al handoff

Este repositorio parte del documento *TRUCKBI GUARDIAN — ENGINEERING HANDOFF V1.0* (2026-11-12), generado con otra herramienta de IA. Se trató como **insumo, no como verdad**. Su contenido útil se tradujo e integró en `docs/`. Esta es la lista de lo que se cambió y por qué.

| # | Handoff decía | Problema | Corrección | Dónde |
|---|---|---|---|---|
| C01 | `schema_version` con `const: "1.0"` | Contradice la regla de cambios aditivos de ADR-008: un evento 1.1 sería inválido | Patrón `^1\.[0-9]+$` | ADR-0008, schema |
| C02 | `payload` como objeto libre | Permite cualquier campo, incluso PIN o UID (contra la propia regla de no incluirlos) | Payload tipado por `event_type` con `additionalProperties: false` | Schema, INV-07 |
| C03 | `event_type` con patrón libre | Cualquier cadena con punto pasaba, incluso `engine.stop` | Lista cerrada de tipos | Schema |
| C04 | `format: uuid` / `date-time` como única validación | En JSON Schema 2020-12 `format` es anotación y muchos validadores no lo aplican | Patrones explícitos además de `format`; timestamps solo UTC con `Z` | Schema |
| C05 | `sequence` monótono sin más detalle | No define reinicios, reemplazo de almacenamiento ni orden con reloj desfasado | `boot_id`, secuencia persistida, época de dispositivo | ADR-0011 |
| C06 | Estados NORMAL…RECOVERY sin transiciones | No define `RECOVERY` ni quién cierra un incidente; el PRD pide "falla de sensor" sin estado | Cuarta dimensión de salud; cierre solo por humano autenticado | ADR-0010 |
| C07 | "Nunca borrar eventos no sincronizados" + "cuota de disco" | Chocan cuando el disco se llena | Prioridades P0/P1/P2 con reserva | ADR-0012 |
| C08 | Ejemplo S06 sin transiciones ni conteos, distinto del formato descrito | Formato inconsistente | Schema de escenarios y S06 reescrito | `scenarios/`, schema |
| C09 | `source: sentinel` | Nunca se define qué es | Renombrado a `sensor_board` (placa ESP32) | Schema |
| C10 | `DriverIdentitySource` y `IdentityVerifier` | Dos nombres para el mismo puerto | Se unifica en `IdentityVerifier` | HARDWARE.md |
| C11 | Lector "PN532-class" sin tipo de credencial | MIFARE Classic y UID solo son clonables | Reto-respuesta (DESFire EV3 / NTAG 424 DNA) | U-13, HARDWARE.md |
| C12 | Roadmap de 12 semanas para un ingeniero | No incluye la metodología de ian (100 % cobertura, mutación, adversarial, seguridad y carga por sprint) ni Fase 2/3 | Roadmap por sprints como unidades de alcance, con 3 fases | ROADMAP.md |
| C13 | Mantenimiento en la ruta crítica (W11) | Depende de datos que no existen aún | Línea paralela M que no bloquea la Fase 1 | ROADMAP.md |
| C14 | Visión en la ruta crítica (W8) | Es un experimento | S10 no bloquea la salida de Fase 1 | ROADMAP.md |
| C15 | Fuente de banco 5,1 V/5 A como alimentación | Sirve en banco, no en el camión | DC-DC automotriz con protección contra transitorios para Fase 3 | HARDWARE.md |
| C16 | Sin mención a la ley colombiana concreta | Solo "Colombia data protection framework" | Ley 1581 de 2012, a validar con abogado | U-06, MODELO_AMENAZAS.md |
| C17 | `$id` en `truckbi.example` | Dominio que podría existir | Sin `$id` hasta definir el dominio real; las referencias son relativas | Schemas |
| C18 | Faltaban tipos para ignición, falla de sensor y batería baja | El PRD y los escenarios S10, S17 los necesitan | `ignition.changed`, `device.sensor_fault`, `power.low_battery` | Schema |
| C19 | Estados sin acciones humanas ni cierre explícito | Un agresor podía obligar al conductor a cerrar un incidente | `incident.action`; el conductor nunca cierra, solo el operador por canal remoto firmado | ADR-0010, schema |
| C20 | "Sin otra evidencia" sin definir | Permitía que la pérdida de señal escalara con señales débiles | Lista cerrada de evidencia independiente; INV-02 prohíbe ALERT además de INCIDENT, también en la nube | ADR-0010, METODOLOGIA §9 |

Las correcciones C19 y C20, y la mayoría de los ajustes de schema, salieron de la revisión adversarial del PR del Sprint 0 ([PR-0001](../revisiones/PR-0001.md)).

Los documentos originales no se copian al repo para no tener dos fuentes de verdad. ian conserva el zip original.
