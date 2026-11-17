# Plan del Sprint 3: reducer de estados, motor de reglas e incidentes

- Estado: en ejecución (PR A).
- Zona crítica: `packages/domain` (reducer, reglas, invariantes), escenarios y runner (METODOLOGIA §3.2). Dos adversarios independientes y tests de especificación previos.
- Fuente del alcance: [ROADMAP.md, Sprint 3](../roadmap/ROADMAP.md#sprint-3-reducer-de-estados-motor-de-reglas-e-incidentes-zona-crítica) y [ADR-0010](../arquitectura/adr/0010-modelo-de-estados.md).

## 1. Alcance y división en dos PR

El sprint se entrega en dos PR, como el Sprint 2 ("una rama, un objetivo", METODOLOGIA §4.1).

**PR A (este plan, rama `feat/sprint-03-reducer-reglas`): la decisión.**

1. `guardian_domain.state`: las cuatro dimensiones de ADR-0010 y el estado completo del vehículo como valor inmutable, con su hash canónico.
2. `guardian_domain.rules`: tabla de reglas declarativas versionadas, tabla de transiciones de seguridad (permitidas y prohibidas), lista cerrada de evidencia y configuración con límites duros (ADR-0010 regla 7).
3. `guardian_domain.reducer`: `reduce(estado, evento, config) -> (estado nuevo, decisiones)`, puro y determinista, con traza de causalidad en cada decisión (INV-03). Incluye el flujo de `incident.action` de ADR-0010 regla 5.
4. Runner: aplica `initial` y `context`, pasa el journal reproducido por el reducer y evalúa `expect` (`final`, `security_never`, `transitions`, `incidents`, `vehicle_actuator_commands`). G10 pasa a exigir el mismo hash de estado final en los 3 replays.
5. Escenarios S01–S05, S07, S10 y S21 nuevos; S06, S11 y S12 con sus expectativas de estado.
6. Propiedades: INV-02 (edge), INV-03, INV-04 (estado) e INV-06 (S21), con hypothesis.
7. Seguridad: intentos de forzar `INCIDENT`, de cerrar sin operador y de relajar límites duros. Carga: evaluación de reglas a 50 eventos/s y replay del reducer con 1 millón de eventos.

**PR B (después de fusionar A, rama `feat/sprint-03-reducer-journal`): el reducer en el edge vivo.**

1. Proyección en el edge: el reducer consume el journal en orden de secuencia mientras llega (no solo al final), con la regla de qué hacer cuando falta una secuencia (un P0 no puede esperar).
2. Los derivados (`security.state_changed`, `incident.created`, `incident.updated`, `device.sensor_fault`) se arman como eventos del schema con IDs deterministas y se escriben en el journal. Reinicio → mismo estado y sin derivados repetidos.
3. Señales del store para la salud: `quarantined()`, `p0_conflicts()`, `budget().degraded` (con la nota de V11-01: puede ser intermitente con `refused` quieto) y `open_flood_windows()` con sus `sensor_ids` (un `tamper.detected` agregado cuenta como evidencia desde su ventana, ADV-0005-56).
4. Un `panic.pressed` en conflicto abre el flujo de pánico (`INCIDENT`) **y** marca `DEGRADED` la salud de su dispositivo, con el evento en la traza. *Decidido por ian el 2026-11-17 (tarjeta de decisión): es la dirección segura.*
5. S11 y S12 con el estado vivo igual al de replay; L4 de kill -9 en medio de una decisión.

Fuera del sprint: outbox y nube (Sprint 4), firma de acciones de operador (Sprint 4), identidad real, PIN de coacción y S08/S14/S19/S20 (Sprint 6), evidencia de video (Sprint 7), deriva de reloj (Sprint 8).

## 2. Riesgos

- **El tiempo de las reglas es `occurred_at`.** El journal no guarda hora de recepción, así que es lo único que se puede reproducir. El reducer usa `t = max(t_anterior, occurred_at)`: nunca retrocede. Una fuente que pone un `occurred_at` en el futuro adelanta el reloj de las reglas: puede vencer ventanas de evidencia antes de tiempo (dirección insegura) y el plazo de `RECOVERY` (solo después del cierre del operador). Se registra como riesgo y se ataca en la revisión; la deriva de reloj es del Sprint 8 (S16).
- **Los plazos se evalúan al llegar el siguiente evento** (evaluación perezosa). Sin eventos no vence nada. Un evento de señal no aplica vencimientos (ADR-0010 regla 2). Qué hace de tic en el edge vivo queda para el PR B (ADR-0016 decisión 2, ADV-0010-05).
- **Contexto mínimo.** "Estacionado" sale de `motion.changed`; "conductor autenticado" de `identity.authenticated` con vigencia configurable; "ventana de mantenimiento" de `maintenance.window_*`. La firma de operador no se verifica hasta el Sprint 4: el puerto se considera confiable (documentado).
- **Tamaño:** el dominio nuevo pasa de 400 líneas de producción. Se pide la excepción en el PR.
- La carga no es vinculante sin máquina de referencia (U-11).

## 3. Incógnitas

Ninguna bloquea. U-07 (cobertura real) afectará la calibración de ventanas, que por eso son configurables con límites duros. U-08 (quién opera) afecta quién cierra; el modelo ya exige operador por canal firmado.

## 4. API pública (contrato para el especificador)

Los tests de especificación (`tests/spec/`) se escriben contra esta API, ADR-0010, PROTOCOLO_EVENTOS y ESCENARIOS, sin mirar la implementación.

### 4.1 `guardian_domain.state`

- `class SecurityState(StrEnum)`: `NORMAL`, `SUSPICIOUS`, `ALERT`, `INCIDENT`, `RECOVERY`.
- `class ConnectivityState(StrEnum)`: `ONLINE`, `DEGRADED`, `OFFLINE`.
- `class PowerState(StrEnum)`: `MAIN`, `BACKUP`, `LOW_POWER`.
- `class HealthState(StrEnum)`: `HEALTHY`, `DEGRADED`, `FAULT`.
- `class SensorStatus(StrEnum)`: `OK`, `STUCK`, `MISSING`, `UNKNOWN`.
- `class Dimension(StrEnum)`: `security`, `connectivity`, `power`, `health` (valores en minúscula, como el schema).
- `class IncidentStatus(StrEnum)`: `open`, `acknowledged`, `recovery`, `closed` (nombres y valores en minúscula; se define con la API funcional de `StrEnum` para que el miembro `open` no aparezca como nombre en el código, que INV-01 lee como el `open` de archivos).
- `@dataclass(frozen=True) class Context`: `parked: bool`, `maintenance_window: bool`, `driver_authenticated: bool`.
- `@dataclass(frozen=True) class Incident`: `incident_id: UUID`, `kind: str` (`panic`, `unauthorized_entry`, `tamper`, `power_cut`), `severity: str`, `status: IncidentStatus`, `security_state: SecurityState` (`ALERT` o `INCIDENT`), `source_event_ids: tuple[UUID, ...]` (1 a 256, sin repetidos, en orden de llegada), `rule_id: str`, `close_action_id: UUID | None` (el `incident.action` de `close` que lo pasó a `recovery`).
- `@dataclass(frozen=True) class GuardianState`: valor inmutable. Campos públicos mínimos: `security`, `connectivity`, `power`, `health`, `incidents: tuple[Incident, ...]`, `sensors: tuple[tuple[str, SensorStatus], ...]` (ordenado por `sensor_id`), `config_version: int`. Los demás campos (contexto, ventanas, evidencia) son detalle interno, pero entran en el hash.
  - `GuardianState.initial(*, security, connectivity, power, health, context: Context, at: datetime, driver_session_s: int = 28800) -> GuardianState`:
    - `security` solo `NORMAL` (otro valor no tiene incidente que lo explique: `ValueError`).
    - `connectivity`: `ONLINE` o `OFFLINE` (las dos señales perdidas). `DEGRADED` es `ValueError`: no dice qué señal falta.
    - `power`: cualquiera.
    - `health`: solo `HEALTHY` (`DEGRADED` o `FAULT` sin sensor que lo explique es `ValueError`).
    - `context.driver_authenticated` abre una sesión sin `session_id` (ninguna acción de conductor la puede usar) que vence en `at + driver_session_s`. `context.maintenance_window` abre una ventana sin `window_id` que vence en `at + 12 h`. `at` sin zona o con offset distinto de 0 es `ValueError`.
- `state_hash(state: GuardianState) -> str`: SHA-256 hexadecimal del JSON canónico del estado completo (claves ordenadas). Dos estados iguales tienen el mismo hash y dos estados distintos, hashes distintos.

### 4.2 `guardian_domain.rules`

- `@dataclass(frozen=True) class Rule`: `rule_id` (`R-NNN`), `version: int ≥ 1`, `dimension: Dimension`, `summary: str`.
- `RULES: Mapping[str, Rule]`: exactamente las reglas de la tabla 4.4.
- `SECURITY_TRANSITIONS: Mapping[tuple[SecurityState, SecurityState], frozenset[str]]`: para cada par **distinto** `(desde, hacia)` de los 20 posibles, el conjunto de `rule_id` que lo permiten; un conjunto vacío es una transición **prohibida**. El reducer nunca produce una transición prohibida.
- `EVIDENCE_TYPES: frozenset[str]` = `{"door.opened", "tamper.detected", "power.main_lost", "identity.failed", "panic.pressed"}` (ADR-0010 regla 2, lista cerrada). No es configurable.
- `@dataclass(frozen=True) class RuleConfig` (todo en segundos, `int`, un `bool` no vale: `TypeError`; fuera de límites: `ValueError`):

  | Campo | Defecto | Límite duro |
  |---|---|---|
  | `evidence_window_s` | 600 | 60 a 3600 |
  | `identity_failed_threshold` | 3 | 2 a 20 |
  | `driver_session_s` | 28800 | 60 a 43200 |
  | `recovery_timeout_s` | 1800 | 300 a 86400 |
  | `door_stuck_after_s` | 120 | 30 a 3600 |
  | `maintenance_max_s` | 43200 | 60 a 43200 (12 h, ADR-0010 regla 7) |

  No existe campo para desactivar R-001 ni para agregar tipos a la evidencia (límites estructurales). `DEFAULT_CONFIG = RuleConfig()`.

### 4.3 `guardian_domain.reducer`

- `@dataclass(frozen=True) class InputEvent`: `event_id: UUID`, `event_type: str`, `sequence: int`, `occurred_at: datetime` (UTC), `source: str`, `payload: Mapping[str, object]`. Lo arma el edge desde un `GuardianEvent` ya validado; el dominio no importa contratos ni Pydantic (INV-06, G04).
- Decisiones (inmutables; cada una tiene `rule_id`, `rule_version` y `cause_event_ids: tuple[UUID, ...]` no vacío, con eventos ya reducidos, nunca derivados):
  - `StateChanged(dimension, from_state, to_state, ...)`: mapea a `security.state_changed` (para las 4 dimensiones, como el schema).
  - `IncidentOpened(incident: Incident, ...)`: mapea a `incident.created`; `cause_event_ids == incident.source_event_ids`.
  - `IncidentUpdated(incident: Incident, action_event_id: UUID | None, ...)`: mapea a `incident.updated`. Con `status: closed` siempre lleva `action_event_id` (el `close` del operador).
  - `SensorFaultDetected(sensor_id, fault, ...)`: mapea a `device.sensor_fault`.
  - `ActionRejected(action_event_id, reason, rule_id, rule_version, cause_event_ids)`: `rule_id` es la regla que la acción habría aplicado (`R-007` para un `close` sobre un incidente abierto o desconocido, `R-008` sobre uno en `recovery`, `R-010` para `acknowledge`/`request_recovery`) y `cause_event_ids == (action_event_id,)`. Es una `incident.action` que no se aplicó (`unknown_incident`, `incident_not_open`, `driver_session_mismatch`, `not_authorized` si un `close` no viene de operador por `remote_signed` aunque el schema ya lo impida, `duplicate_action` si el segundo `close` es el mismo evento que el primero). No cambia el estado; queda en el informe para auditoría.
- `@dataclass(frozen=True) class Step`: `state: GuardianState`, `decisions: tuple[Decision, ...]`.
- `reduce(state, event, config=DEFAULT_CONFIG) -> Step`. Puro: no lee reloj, red ni disco. Pasos:
  1. `t = max(t_anterior, event.occurred_at)`. Un evento de señal (`connectivity.*`) no mueve `t` ni aplica vencimientos (ADR-0010 regla 2, ADV-0010-57): pasa directo al paso 3.
  2. Vencimientos con la causa `[event.event_id]`: ventana de mantenimiento, sesión del conductor, evidencia fuera de `evidence_window_s`, sensor de puerta pegado (R-040), `SUSPICIOUS` sin evidencia vigente (R-006) y plazo de `RECOVERY` (R-009).
  3. El evento.

  Las decisiones salen en ese orden: primero las de los vencimientos y después las del evento. Dentro de cada grupo, las transiciones van por dimensión: seguridad, conectividad, energía, salud (por ejemplo, un `power.main_lost` desatendido da `R-005` y después `R-030`). Un vencimiento tiene como causa solo el evento que lo descubre (`(event.event_id,)`).
  Un tipo derivado (`security.state_changed`, `incident.*` salvo `incident.action`, `device.*`, `evidence.ready`) no cambia nada y no produce decisiones: el reducer no se alimenta de sus propias salidas.
- Entrada mal formada (el edge ya validó el schema; esto es defensa en profundidad): un campo del payload con tipo incorrecto es `TypeError`; un `event_type` que no es de entrada ni derivado es `ValueError`.
- `fold(initial, events, config=DEFAULT_CONFIG) -> tuple[GuardianState, tuple[Step, ...]]`.

### 4.4 Reglas (versión 1)

"Desatendido" = estacionado (último `motion.changed` con `moving: false`, o `context.parked`) **y** sin sesión de conductor vigente **y** sin ventana de mantenimiento abierta.

| Regla | Dimensión | Disparo | Efecto |
|---|---|---|---|
| R-001 | security | `panic.pressed` en cualquier estado y contexto | → `INCIDENT`; incidente `panic`, `critical`. Si ya hay un `panic` abierto, se actualiza con la fuente nueva |
| R-002 | security | `door.opened` desatendido, de un sensor que no está `STUCK` | → `ALERT` (si estaba por debajo); incidente `unauthorized_entry`, `high` (o se actualiza el abierto) |
| R-003 | security | primera evidencia independiente vigente, desde `NORMAL` | → `SUSPICIOUS` |
| R-004 | security | segunda evidencia independiente dentro de `evidence_window_s` | → `ALERT`; incidente de la clase con más prioridad entre las evidencias (`tamper` > `power_cut` > `unauthorized_entry`), `high`, con todas las evidencias vigentes como fuentes |
| R-005 | security | `power.main_lost` desatendido | → `ALERT`; incidente `power_cut`, `high` |
| R-006 | security | `SUSPICIOUS` sin evidencia vigente | → `NORMAL` |
| R-007 | security | `incident.action` `close` de operador por `remote_signed` sobre un incidente `open`/`acknowledged` | el incidente pasa a `recovery`; si no queda ninguno abierto, → `RECOVERY` y empieza el plazo |
| R-008 | security | segundo `close` de operador sobre un incidente en `recovery` | el incidente pasa a `closed`; si todos están cerrados, → `NORMAL` |
| R-009 | security | `RECOVERY` sin evidencia nueva durante `recovery_timeout_s` | incidentes en `recovery` → `closed` (con su `close_action_id`); → `NORMAL` |
| R-010 | security | `acknowledge` (conductor u operador) o `request_recovery` (conductor) | `incident.updated` con `action_event_id`; el incidente sigue abierto (`acknowledged`) y la seguridad no cambia |
| R-020 | connectivity | `connectivity.cellular_lost`, `connectivity.gnss_lost`, `connectivity.restored` | sin señales perdidas `ONLINE`; una `DEGRADED`; dos `OFFLINE`. **Nunca** toca la seguridad ni la evidencia (INV-02) |
| R-030 | power | `power.main_lost` → `BACKUP`; `power.main_restored` → `MAIN`; `power.low_battery` en `BACKUP` → `LOW_POWER` | |
| R-040 | health | puerta abierta mientras el vehículo se mueve durante `door_stuck_after_s` | sensor `STUCK` → salud `DEGRADED`; `device.sensor_fault` (`stuck`). Sus lecturas dejan de contar (ADR-0010 regla 4) |
| R-041 | health | `door.closed` de un sensor `STUCK` | sensor `OK`; salud `HEALTHY` si no queda otro sensor en falla |

Evidencia independiente (ADR-0010 regla 2): cada evidencia vigente tiene una clave; dos evidencias con la misma clave son una sola.

- `tamper.detected`: `("tamper", sensor_id)`. No cuenta `camera_occluded` si ese sensor está `MISSING`.
- `power.main_lost`: `("power",)`.
- `identity.failed`: `("identity",)`, solo cuando la suma de intentos vigentes (`aggregate.count` si viene, si no 1) llega a `identity_failed_threshold`.
- `door.opened` desatendido: `("door", sensor_id)`.
- `panic.pressed`: `("panic", input_id)`.
- No cuentan nunca: `connectivity.*`, `camera.person_detected` (INV-06: queda como evidencia asociable en el estado, sin decisiones), `motion.changed`, `ignition.changed`, `config.applied`, ni lecturas de un sensor `STUCK`.

En `RECOVERY`, una evidencia sola reinicia el plazo y no cambia el estado; R-001, R-002, R-004 y R-005 abren un incidente nuevo. En `ALERT` e `INCIDENT` la evidencia nueva se agrega como fuente del incidente abierto de su clase (o abre uno de otra clase) y la seguridad solo sube (`ALERT` → `INCIDENT` por R-001). Varios incidentes pueden estar abiertos a la vez; la seguridad baja a `RECOVERY` solo cuando todos tienen el cierre del operador.

`incident.action`:

- `incident_id` de un incidente ya `closed`: `ActionRejected(incident_not_open)`. Un incidente `closed` sale de `GuardianState.incidents` (queda en el journal por su `incident.updated`); el estado recuerda solo los últimos 64 `incident_id` cerrados (`CLOSED_LIMIT`), así no crece con la historia. Un `incident_id` que nunca existió, o un cerrado más viejo que esos 64: `ActionRejected(unknown_incident)`. `GuardianState.incidents` solo tiene incidentes `open`, `acknowledged` o `recovery`.
- Conductor: la acción solo vale con una sesión vigente con el mismo `session_id`; si no, `ActionRejected(driver_session_mismatch)`. El schema ya impide que un conductor emita `close` y que un `close` venga por `local` (ADR-0010 regla 5).
- `incident_id` de un incidente nuevo: `uuid5` fijo del proyecto sobre `"<event_id que lo abrió>:<rule_id>"`.

Contexto y vencimientos: `motion.changed` fija estacionado; `identity.authenticated` abre una sesión por `driver_session_s`; `maintenance.window_opened` abre una ventana hasta `min(expires_at, t + maintenance_max_s)` y `maintenance.window_closed` la cierra por `window_id`; `config.applied` guarda `config_version` (el contenido llega por `ConfigurationProvider`, Sprint 4).

Salud `FAULT` no tiene disparo en el PR A (llega con las señales del store en el PR B); un test fija que no se alcanza.

### 4.5 `guardian_edge.runner` (cambio)

- `initial` y `context` se aplican con `GuardianState.initial(..., at=EPOCH)`. Un `initial` no representable es `ContractViolation` en `$.initial`.
- Después de cada replay se pasa el journal reproducido (`store.replay()`, orden de secuencia) por `fold`. Cada evento del journal se convierte a `InputEvent`.
- `RunReport` agrega: `final_state: GuardianState`, `state_hashes: tuple[str, ...]` (uno por replay), `transitions: tuple[TransitionRecord, ...]` (`at_seconds`, `dimension`, `from_state`, `to_state`, `rule_id`, `cause_event_ids`), `incidents: tuple[Incident, ...]` (todos los abiertos durante el recorrido, en su último estado según las decisiones, también los `closed`), `decisions: tuple[Decision, ...]`, `expectations: tuple[ExpectationResult, ...]` (`name`, `ok`, `detail`) y `passed: bool`.
- `deterministic` exige además los `state_hashes` iguales (G10 desde el Sprint 3).
- Evaluación de `expect`:
  - `final`: cada dimensión listada es igual a la del estado final.
  - `security_never`: la seguridad nunca tomó esos valores, incluido el estado inicial.
  - `transitions`: la lista de transiciones reales (todas las dimensiones, en orden) es **exactamente** la del escenario. Si una transición esperada trae `at_seconds`, es el `at_seconds` del evento del escenario que la causó.
  - `incidents.count`: incidentes abiertos durante el recorrido. `kinds`: el conjunto de clases abiertas es igual a `kinds`.
  - `vehicle_actuator_commands`: el reducer no tiene decisiones de actuación (0 por construcción, INV-01 a); el conteo instrumentado del puerto de salida llega en el Sprint 4 (INV-01 b) y se informa como pendiente. El runner no escribe el nombre de esta clave: evalúa toda expectativa que el schema fija con `const` (`guardian_contracts.EXPECT_CONSTANTS`), porque INV-01 prohíbe identificadores de actuación en el código de producción.
  - `outbox_count`: pendiente (Sprint 4).
- `pending` ya no incluye `expect`, `initial` ni `context`. CLI: código 1 si `passed` es falso.

## 5. Tests que se esperan del especificador

- Cada regla de 4.4 con sus casos verdadero y falso; la tabla completa de `SECURITY_TRANSITIONS`, también las prohibidas, contra el reducer.
- INV-02 con propiedades: ninguna secuencia de `connectivity.*` (en cualquier orden y número, desde cualquier estado alcanzable) cambia la seguridad ni la evidencia.
- INV-03: toda decisión tiene causas que son eventos ya reducidos y de entrada; todo `closed` apunta a un `close` de operador por `remote_signed`.
- INV-04: el mismo estado inicial y la misma secuencia dan el mismo estado y el mismo hash (200 secuencias aleatorias).
- INV-06: `camera.person_detected` con cualquier confianza no cambia ninguna dimensión.
- Coacción: ninguna secuencia de acciones de conductor saca un incidente de `open`/`acknowledged`.
- Escenarios S01–S07, S10, S11, S12 y S21 con sus expectativas, en `scenarios/`.
