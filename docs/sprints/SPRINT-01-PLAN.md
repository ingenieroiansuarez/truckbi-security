# Plan del Sprint 1: esqueleto, contratos y reloj virtual

- Estado: en ejecución (PR del Sprint 1)
- Zona crítica: `packages/domain`, `packages/contracts`, escenarios, `tools/` y CI (METODOLOGIA §3.2). Dos adversarios independientes y tests de especificación previos.
- Fuente del alcance: [ROADMAP.md, Sprint 1](../roadmap/ROADMAP.md#sprint-1-esqueleto-contratos-y-reloj-virtual-zona-crítica).

## 1. Alcance

Dentro:

1. Monorepo según ADR-0006 con `uv` workspace (Python 3.12) y estructura `pnpm` vacía para TS.
2. `packages/contracts` (`guardian_contracts`): carga de los schemas, validación con aserción de `format`, modelo Pydantic v2 del sobre validado contra el schema, validación de escenarios.
3. `packages/domain` (`guardian_domain`): puerto `Clock`, `VirtualClock` con agenda determinista, generador de IDs determinista por semilla.
4. `packages/adapters` (`guardian_adapters`): `SimulatedSensorSource`.
5. `apps/edge` (`guardian_edge`): runner de escenarios mínimo y CLI `guardian scenario validate|run`.
6. CI: G01, G02, G04–G07, G09, G10, G13–G18, G23, además de la línea base de carga G19.
7. Tests de arquitectura INV-01 (a) e INV-06; test de schema INV-07; tests `bats` del script de inválidos.
8. Matriz de trazabilidad inicial y documentación de las decisiones de ian del PR #1.

Fuera (no se hace en este sprint): journal, reducer, reglas, outbox, nube, UI, identidad real. Las expectativas de estado (`expect`) y las fallas inyectadas (`fault`) se informan como pendientes, nunca como cumplidas.

## 2. Riesgos

- El schema JSON y el modelo Pydantic pueden divergir: el schema manda, se valida primero con `jsonschema` y un test compara campos y requeridos.
- `format` es solo anotación en 2020-12: si falta `rfc3339-validator`, `jsonschema` deja pasar fechas imposibles en silencio. El validador hace una autoprueba al construirse y falla si la aserción no está activa.
- JSON hostil (claves duplicadas, `NaN`, anidamiento profundo, tamaño > 16 KiB): se rechaza como violación de contrato, nunca como excepción no controlada.
- El PR supera las 400 líneas de producción por ser el esqueleto completo del sprint; se justifica en el PR.

## 3. Incógnitas

Ninguna de U-01 a U-16 bloquea este sprint. Los identificadores de simulación (`sim-tenant`, `sim-device-01`, `sim-vehicle-01`) son sintéticos.

## 4. API pública (contrato para el especificador)

Los tests de especificación (`tests/spec/`) se escriben contra esta API y la documentación del repo, sin mirar la implementación.

### 4.1 `guardian_domain.clock`

- `class Clock(Protocol)`: `now() -> datetime`. Siempre UTC con zona (`tzinfo` UTC).
- `class VirtualClock(Generic[T])`:
  - `VirtualClock(start: datetime)`. `start` debe tener zona y ser UTC (offset 0); si no, `ValueError`. La resolución es de microsegundos.
  - `now() -> datetime`.
  - `advance(delta: timedelta) -> list[Scheduled[T]]`: avanza el reloj; `delta` negativo es `ValueError`. Devuelve los elementos agendados con `at <= nuevo now`, en orden.
  - `advance_to(t: datetime) -> list[Scheduled[T]]`: igual, hasta `t`. `t < now()` es `ValueError` (el reloj virtual nunca retrocede). `t` sin zona es `ValueError`.
  - `schedule_at(at: datetime, item: T) -> int`: agenda `item`; devuelve un número de orden creciente. `at < now()` o sin zona es `ValueError`. `at == now()` se permite y sale en el siguiente `advance`, incluso con `delta` cero.
  - `step() -> Scheduled[T] | None`: avanza hasta el siguiente elemento agendado, lo entrega y deja `now()` en su `at`. Sin elementos, devuelve `None` y no mueve el reloj.
  - `pending() -> int`: cuántos elementos quedan agendados.
  - Orden de entrega: `at` ascendente; los empates salen en orden de agenda (FIFO).
- `class Scheduled(Generic[T])` (inmutable): `at: datetime`, `order: int`, `item: T`.
- `format_utc(dt: datetime) -> str`: `AAAA-MM-DDTHH:MM:SSZ` si el microsegundo es 0; si no, con 6 decimales (`.ffffffZ`). Un `dt` sin zona o con offset distinto de 0 es `ValueError`. La salida cumple el patrón `utc` del schema.

### 4.2 `guardian_domain.ids`

- `class IdGenerator(Protocol)`: `next_uuid() -> UUID`.
- `class DeterministicIdGenerator`: `DeterministicIdGenerator(seed: int)`. `seed` debe ser `int` (no `bool`) y `>= 0`; si no, `ValueError` o `TypeError`. `next_uuid()` devuelve UUID versión 4, variante RFC 9562, nunca nil. La misma semilla produce la misma secuencia en cualquier proceso y plataforma; semillas distintas producen secuencias distintas; dentro de una secuencia no se repiten.

### 4.3 `guardian_contracts`

- `class ContractViolation(Exception)`: atributo `issues: tuple[Issue, ...]`, nunca vacío.
- `class Issue` (inmutable): `path: str` (ruta JSON estilo `$.payload.link`, `$` para la raíz) y `message: str`.
- `MAX_EVENT_BYTES = 16384`.
- `validate_event(obj: object) -> GuardianEvent`: valida un objeto Python ya decodificado contra `guardian-event.v1.schema.json` con aserción de `format`. Cualquier entrada inválida (de cualquier tipo de Python) lanza `ContractViolation`, nunca otra excepción.
- `parse_event(raw: bytes | str) -> GuardianEvent`: decodifica JSON y valida. Rechaza con `ContractViolation`: más de `MAX_EVENT_BYTES` bytes en UTF-8, UTF-8 inválido, JSON inválido, claves duplicadas, `NaN`/`Infinity`, anidamiento excesivo.
- `serialize_event(event: GuardianEvent) -> bytes`: JSON canónico (claves ordenadas, sin espacios, UTF-8). `parse_event(serialize_event(e)) == e`.
- `GuardianEvent`: modelo Pydantic v2 inmutable con los campos del sobre (`schema_version`, `event_id: UUID`, `tenant_id`, `device_id`, `vehicle_id`, `boot_id: UUID`, `sequence: int`, `occurred_at: str`, `clock_uncertainty_ms: int`, `event_type: str`, `source: str`, `payload`, `correlation_id: UUID | None`, `causation_id: UUID | None`).
- `INPUT_EVENT_TYPES` y `DERIVED_EVENT_TYPES`: `frozenset[str]` disjuntos cuya unión es el enum del schema. Los de entrada son exactamente los que admite el schema de escenarios.
- `allowed_sources(event_type: str) -> frozenset[str]`: fuentes permitidas según el schema; tipo desconocido es `KeyError`.
- `validate_scenario(obj: object) -> Scenario` y `load_scenario(path: Path) -> Scenario`: validan contra `scenario.v1.schema.json` y además exigen `expect.incidents.count >= len(kinds)` (lo que el schema no puede expresar). Errores como `ContractViolation`.
- `Scenario` (inmutable): `id`, `name`, `seed`, `invariants`, `events: tuple[ScenarioEvent, ...]`, `expect` (mapeo) y `raw` (el objeto validado). `ScenarioEvent`: `index`, `at_seconds`, `event_type`, `payload`, `source: str | None`, `fault: str | None`.

### 4.4 `guardian_adapters.simulated`

- `DeviceIdentity` (inmutable): `tenant_id`, `device_id`, `vehicle_id`. `SIMULATION_IDENTITY` = `sim-tenant`, `sim-device-01`, `sim-vehicle-01`.
- `SimulatedSensorSource(identity, clock, ids, boot_id: UUID | None = None)`. Si `boot_id` es `None`, lo toma de `ids`.
- `emit(event_type, payload, source=None, correlation_id=None) -> GuardianEvent`: arma el sobre (`schema_version` `1.0`, `event_id` de `ids`, `sequence` desde 0 de uno en uno, `occurred_at` = `format_utc(clock.now())`, `clock_uncertainty_ms` 0) y lo valida. Sin `source`, usa `simulation` si el tipo lo permite y si no `edge`. Un tipo derivado o un evento inválido lanza `ContractViolation` y **no consume** número de secuencia.

### 4.5 `guardian_edge`

- `run_scenario(scenario, replays=3, start=EPOCH) -> RunReport`. `EPOCH` = `2026-01-01T00:00:00Z`. Cada replay usa reloj, IDs y fuente nuevos con la semilla del escenario y entrega los eventos por el reloj virtual (orden por `at_seconds`, empates por orden en el archivo).
- `RunReport`: `scenario_id`, `delivered` (tupla de eventos del primer replay), `sequence_hashes` (uno por replay: SHA-256 del JSON canónico de la secuencia entregada), `deterministic: bool`, `pending: tuple[str, ...]` (expectativas y fallas no evaluadas, con el sprint en que se activan).
- CLI `guardian scenario validate <ruta>...` y `guardian scenario run <SNN|ruta> [--replays N] [--json] [--scenarios-dir DIR]`. Código de salida 0 si todo valida y es determinista, 1 si un escenario es inválido o no determinista, 2 si el uso es incorrecto o no se encuentra el escenario.
