# Plan del Sprint 3: reducer de estados, motor de reglas e incidentes

- Estado: cerrado. PR A (#10) y PR B (#11) fusionados por ian el 2026-11-18. Informe: [SPRINT-03.md](SPRINT-03.md).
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

## 6. PR B: el reducer en el edge vivo (contrato para el especificador)

Rama `feat/sprint-03-reducer-journal`. Decisiones de ian del 2026-11-18 ("arranca con tus recomendaciones"): un evento de reloj propio que no se compacta; `attempt_count` no se suma; cero órdenes al vehículo "por construcción" hasta el Sprint 4; los cambios al §4 del PR A quedan aprobados; un tope acumulado para las ventanas de mantenimiento. Del 2026-11-17: un pánico en conflicto abre `INCIDENT` y marca `DEGRADED`. Las demás decisiones de este apartado son del autor y se registran en [ADR-0017](../arquitectura/adr/0017-proyeccion-viva-del-reducer.md) para que ian las revise en el PR.

### 6.1 Riesgos

- Lo que el reducer ve en vivo tiene que ser lo mismo que ve el replay del mismo store (INV-04), también después de un `kill -9` entre el commit de un evento y la escritura de sus derivados.
- Un derivado repetido o perdido en el journal rompe la auditoría (INV-03). Los IDs son deterministas y la escritura es atómica por evento.
- El evento de reloj agrega una clase de evento al journal: tiene que estar acotado (solo cuando hay un plazo que produce una decisión) y no debe poder usarse para adelantar el reloj de las reglas más que cualquier otro evento (R25 sigue igual).
- Cambiar el schema (tipo nuevo `clock.tick`) es un cambio menor, 1.1 → 1.2 (ADR-0008): el receptor se actualiza antes que los emisores.

### 6.2 Contratos: `clock.tick` (schema 1.2)

- Tipo de entrada nuevo `clock.tick`, fuente solo `edge`, payload `{ "due_at": utc }` sin campos extra: el plazo que lo motivó (informativo; el reducer usa `occurred_at`). Exige `schema_version` 1.2 o mayor.
- Como todo tipo de entrada, también lo admite el schema de escenarios (fuente `edge`): un escenario puede fijar un tic, y el adaptador simulado lo emite con `schema_version` 1.2. El runner además escribe los tics de los plazos pendientes (6.7).
- Prioridad P1 y clase `context` en la tabla de retención (`guardian_domain.retention`). No es un latido: `compact_heartbeats` no lo toca.
- PROTOCOLO_EVENTOS §2 y el test que compara la tabla de prioridades con el enum del schema se actualizan.

### 6.3 Dominio

- `InputEvent` agrega `conflict: bool = False`: el evento llegó como evidencia P0 en conflicto (`store.p0_conflicts`), no como fila del journal.
- `clock.tick` es de entrada: mueve el reloj (`t = max(t_anterior, occurred_at)`), aplica los vencimientos y no hace nada más. No es evidencia.
- `next_deadline(state, config=DEFAULT_CONFIG) -> datetime | None`: el primer instante en que un vencimiento produciría una decisión con el estado actual, o `None`. Considera R-006 (en `SUSPICIOUS`, cuando vence la última evidencia vigente: el máximo de `e.at + evidence_window_s`), R-040 (cada puerta abierta de un sensor `OK` con el vehículo en marcha: `max(since, moving_since) + door_stuck_after_s`) y R-009 (en `RECOVERY`: `recovery_since + recovery_timeout_s`). Un `reduce` de un `clock.tick` con `occurred_at >= next_deadline(state)` produce al menos una decisión.
- Pánico en conflicto (R-042, nueva, dimensión `health`): un `InputEvent` con `conflict=True` de tipo P0 marca la salud `DEGRADED` con causa ese evento y lo recuerda en el estado (`damage_event_ids`, acotado). Si es `panic.pressed`, además aplica R-001 como un pánico normal. Otro tipo P0 en conflicto solo aplica R-042 (su contenido no es confiable). La salud no vuelve a `HEALTHY` mientras `damage_event_ids` no esté vacío (R-041 la deja `DEGRADED`); nada lo vacía en este sprint.
- Ventanas de mantenimiento con tope acumulado (ADV-0010-53, V0010-04): en cualquier periodo de 24 h, la suma de lo concedido a ventanas (`until − apertura`, recortado al periodo) no pasa de `maintenance_max_s`. Se comprueba en cada periodo que toca la concesión nueva, no sumando las 24 h hacia atrás más la concesión hacia adelante: una ventana diaria de 12 h a la misma hora cabe (ADV-0011-07). Una apertura que no cabe se concede recortada, o no se concede si no queda nada. Un `window_id` ya concedido no se vuelve a conceder mientras su concesión cuente (también si venció o el tope de 32 lo sacó del estado): solo puede acortarse. Con 32 concesiones en las últimas 24 h no se concede otra. La ventana del contexto inicial también cuenta. Cerrar una ventana antes no devuelve lo concedido.
- Tope de puertas abiertas (V2-0010-03): con `doors_open` lleno sale la puerta más vieja, como en el PR A, y la salud queda `DEGRADED` por R-043 (nueva, `health`: tope de puertas) con causa el `door.opened` que lo llenó, mientras `doors_open` siga lleno. Así un atacante con identificadores inventados no oculta una puerta pegada sin dejar rastro. Una puerta que sale por el tope y vuelve sigue entrando con `since` nuevo: V2-0010-03 queda abierto para ian, con R-043 como señal.
  Una puerta STUCK sigue en `doors_open` (como en el PR A; V3-0010-02 lo fija). R-043 es la señal del tope, no un rechazo: la puerta que llega con el tope lleno entra y sale la más vieja.
- Eventos de enlace fuera de orden: la reducción va en orden de commit (6.5), así que un `connectivity.*` que llega tarde puede ser más viejo que el último aplicado del mismo enlace. El reducer recuerda el `occurred_at` del último evento aplicado de cada enlace (`link_seen`, acotado) e ignora uno más viejo hasta por `LINK_REORDER_WINDOW` (5 min): no cambia nada ni produce decisión. Uno más viejo que eso también se ignora si el último no está adelantado al reloj de reglas por más de esa ventana: un reintento muy atrasado no tapa una pérdida real (V0011-02). Si el último sí está adelantado (fechado en el futuro), el más viejo se aplica en orden de llegada, así ese evento no congela el enlace más de la ventana (ADV-0011-06, -54). Los eventos de señal no mueven el reloj de reglas: si solo llegan eventos de enlace durante mucho tiempo, el reloj queda atrás y vale la primera regla. En S11 el `cellular_lost` de t=10 llega después del `restored` de t=12 y no degrada la conectividad.
- Un P0 en conflicto que no es pánico no mueve el reloj de reglas ni aplica vencimientos: solo R-042 (su contenido, también su instante, no es confiable; ADV-0011-09). Un pánico en conflicto sí lo mueve, como cualquier pánico.
- Un incidente nuevo no reusa el `incident_id` de uno que el estado recuerda (abierto o en `closed_ids`): si `uuid5(evento:regla)` ya está, se toma `uuid5(evento:regla:k)` con el primer `k` libre. Pasa con un pánico en conflicto `event_id_reused` (ADV-0011-57).
- El cierre por plazo de R-009 tiene como causa solo el evento que venció el plazo (un `clock.tick` o cualquier otro); el `close` del operador sigue en `action_event_id` y en `close_action_id` (INV-03).

### 6.4 Store (`guardian_adapters.sqlite_store`)

- `journal_since(position: int = 0) -> Iterator[JournalEntry]`: filas del journal con `position > position`, en orden de `position` (orden de commit), revalidadas como `replay()`. `JournalEntry(position: int, event: GuardianEvent)`.
- `p0_conflict_marks() -> tuple[ConflictMark, ...]`: los eventos P0 de `p0_conflicts()` con `after_position`, la última `position` del journal cuando se registró la anomalía, y `reduce_after`, la posición tras la que se reduce. Si al registrarla el inbox estaba vacío, `reduce_after = after_position`. Si no, la marca espera a la última fila que llegó antes que ella: cuando esa fila pasa al journal (o a la cuarentena), `reduce_after` es la última posición asignada en ese momento; mientras tanto es `None` y la marca no se reduce (ADV-0011-01: un pánico en conflicto que llega en el mismo lote después de un cierre se reduce después del cierre). Las anomalías se decodifican una vez por apertura del store (ADV-0011-55).
- Migración 6: columnas `after_position`, `after_arrival` y `reduce_after` en `anomalies`. Las filas viejas quedan con la última `position` del journal al migrar, es decir al final del orden: un pánico en conflicto anterior a la actualización se reduce después de todo lo que había y abre un incidente con el reloj de ese momento (dirección segura, ADV-0011-12).
- `has_event(event_id: UUID) -> bool`: el `event_id` está en el journal o en el inbox. `event(event_id) -> GuardianEvent | None`: ese evento, revalidado.
- `last_position() -> int`: la última `position` asignada. `rolled_back`: la base volvió atrás. `journal_rows(position)`: como `journal_since`, también con la base vuelta atrás.

### 6.5 Edge: `guardian_edge.projection`

- `EdgeIdentity(tenant_id, vehicle_id, device_id, boot_id)`: con qué identidad salen los derivados (`source: edge`).
- `reduction_stream(store) -> Iterator[InputEvent]`: el orden único de reducción, igual en vivo y en replay. Las filas del journal en orden de `position`; cada marca de conflicto va justo después de la fila `reduce_after` (antes de la siguiente; ver 6.4); al final, la evidencia viva de las ventanas de inundación abiertas de `tamper.detected` (un `InputEvent` sintético por sensor de `sensor_ids`, `event_id` determinista sobre la ventana y el sensor, `occurred_at = started_at`). Los derivados del journal se saltan (el reducer no se alimenta de sus salidas) y un evento de otra identidad de vehículo también (ADV-0010-59, como `reduce_journal`).
- `LiveProjection(store, *, initial, edge, config=DEFAULT_CONFIG)`:
  - Al construirse, reduce todo lo que ya hay en el store (reinicio). No reescribe derivados que ya están.
  - `catch_up() -> int`: reduce lo nuevo de `reduction_stream`, arma los derivados de cada paso y los escribe en el store. Devuelve cuántos eventos redujo. Lee primero `last_position()`, después las marcas y las filas hasta esa posición: lo que se confirme mientras tanto va en el `catch_up` siguiente, en el mismo orden que el replay (ADV-0011-56).
  - Con la base vuelta atrás sigue reduciendo lo que hay (`journal_rows`) y la salud es `FAULT` (ADV-0011-02).
  - `state`, `steps` (los últimos `STEPS_KEPT` = 256; el replay da todos, ADV-0011-58), `health` (el peor entre `state.health`, las señales del store, ver 6.6, y `reasons`) y `next_deadline()`.
  - `reasons`: motivos propios. `derived_id_taken` (`DEGRADED`): otro evento ocupaba el `event_id` de un derivado o de un tic y se usó el siguiente candidato. `derived_id_exhausted`, `derived_invalid` y `edge_sequence_exhausted` (`FAULT`): un derivado o un tic no se pudo escribir; la reducción sigue.
  - `tick(now: datetime) -> bool`: si `next_deadline()` no es `None` y es `<= now`, escribe un `clock.tick` (`occurred_at = now`, `due_at` = el plazo) por el store y hace `catch_up`. Devuelve si escribió: `False` también si el store lo rechazó (`REFUSED`, ADV-0011-05). `event_id = uuid5(NS_TICK, f"{device}:{boot}:{sequence}")`, o el siguiente candidato si ese ID ya está.
- Derivados: cada decisión de un paso se convierte en el evento del schema (`StateChanged` → `security.state_changed`, `IncidentOpened` → `incident.created`, `IncidentUpdated` → `incident.updated`, `SensorFaultDetected` → `device.sensor_fault`; `ActionRejected` no tiene tipo en el schema y queda solo en `steps`).
  - `event_id = uuid5(NS_DERIVED, f"{cause}:{i}")`, con `cause` el evento reducido e `i` el índice de la decisión en su paso. Los de un P0 en conflicto llevan además la marca: `uuid5(NS_DERIVED, f"{cause}:conflict:{mark_id}:{i}")`, con `mark_id` el `id` de la anomalía (`ConflictMark.mark_id`). Un conflicto `event_id_reused` repite el `event_id` de una fila ya reducida y sin la marca sus derivados chocarían con los de esa fila (S3B-17). Desde el PR #13 (Sprint 4, ADV-0013-01/-54), en un P0 en conflicto `cause` es `ConflictMark.cited_id`: el `event_id` con que ese P0 sale a la nube (el suyo, o uno derivado si lo repite; PROTOCOLO_EVENTOS §3.5). El `InputEvent` del conflicto, el `causation_id` y las `source_event_ids` usan ese id. En un `incident.updated`, `security_state` es el nivel del vehículo en esa decisión del paso; un cierre sale con RECOVERY o NORMAL (el nivel al que sale el vehículo), aunque en el mismo paso un pánico lleve después a `INCIDENT`. `causation_id = cause`; `correlation_id` es el `incident_id` en los de incidente y `null` en los demás.
  - `occurred_at` = el reloj de reglas del estado después del paso; `clock_uncertainty_ms` = 0.
  - `sequence`: la siguiente de lo que el edge escribió o confirmó como suyo (derivados que coinciden y tics con su `event_id`), no `next_sequence`: otra fuente puede declarar el `device_id` del edge con una secuencia cualquiera, también la máxima (ADV-0011-03, -51). Una secuencia ocupada (`CONFLICT`) se salta y deja un hueco. Al terminar un `catch_up`, sin otras fuentes, coincide con `store.next_sequence(edge.device_id)`; durante el recorrido del reinicio todavía no (V0011-04).
  - Los derivados que faltan se escriben en tandas de hasta `PENDING_LIMIT` (256) en cada `catch_up` (`receive_many` + `process_inbox`, una transacción por tanda). Al reiniciar se escriben después de recorrer todo el journal: así la secuencia ya pasó por los derivados y tics propios posteriores y un derivado que quedó sin escribir no choca con ellos (V0011-01); si faltan más de `PENDING_LIMIT`, una primera pasada solo reconoce lo propio y una segunda escribe en tandas (V2-0011-04). Si algo lanza a mitad de un `catch_up`, el estado, el cursor, los pasos y los derivados pendientes vuelven atrás y el siguiente reduce el tramo de nuevo; mientras falle, la salud da `FAULT` (`catch_up_failed`). Un derivado pendiente está una sola vez por `event_id`, y un `CONFLICT` porque ese mismo derivado ya está escrito cuenta como escrito (V2-0011-03, V3-0011-01 a -03). Un tic escrito cuyo `catch_up` lanzó no se vuelve a escribir para el mismo plazo (V3-0011-04, V4-0011-01), tampoco tras un corte: al arrancar, un tic propio que quedó en el inbox ocupa su secuencia y `tick()` lo pasa al journal y lo reduce (`inbox_of`, V5-0011-02). Un `event_id` que ocupa un evento agregado cuenta como ocupado (`is_aggregated`, V5-0011-01). Antes de elegir un candidato libre se miran todos (`present`, una lectura): si el ocupante de uno anterior desapareció (recibo agregado que rotó, fila en cuarentena), el derivado ya escrito en uno posterior se reconoce (V6-0011-02). `inbox_of` salta una fila dañada, que `process_inbox` aparta (V6-0011-01). Si un tic tomado por propio no cumple el plazo, `tick()` escribe uno (V6-0011-03). Los que no entran por secuencias agotadas quedan pendientes como los `REFUSED`. Cada derivado se busca por su `event_id` (`event_json`, sin revalidar el schema): si la fila es el mismo derivado (dispositivo, fuente, tipo, causa, correlación, instante y payload) ya está escrito; si es otro evento, se prueba el candidato `uuid5(NS_DERIVED, f"{id}:{k}")` (hasta 8) y la salud lo informa (ADV-0011-04, -52). Al reiniciar se escriben solo los que faltan, renumerados desde la secuencia propia más alta (ADV-0011-11).
- `IngestPipeline(store, *, capacity, batch_size, edge=None)`: con `edge`, rechaza (`rejected_foreign`) un evento con el `device_id` del edge o de otro vehículo; la fuente no debe reintentarlo (ADV-0011-51, -59).
- `flood_evidence(store, owner)`: solo las ventanas cuyo primer evento agregado es del vehículo (`FloodWindow.vehicle`), el mismo cuyo resumen entra al journal (ADV-0011-59).
- Ningún derivado ni decisión es una orden al vehículo (INV-01): la proyección no tiene puerto de salida.

### 6.6 Señales del store para la salud

`store_health(store) -> tuple[HealthState, tuple[str, ...]]` (nivel y motivos):

- `DEGRADED`: `quarantined()` no vacío (`quarantine`); `p0_conflicts().damaged > 0` (`p0_damaged`); `budget().degraded` (`budget`, puede ser intermitente con `refused` quieto, V11-01).
- `FAULT`: `p0_conflicts().rolled_back` (`rolled_back`: la base volvió atrás y pudo perderse evidencia).
- Si no, `HEALTHY`. No entra en `state_hash`: sale del mismo store y se recalcula igual en un replay.

### 6.7 Runner

- La entrega pasa por `LiveProjection`: después de cada lote persistido, `catch_up`; en el reloj virtual, `tick` en cada instante de un plazo pendiente.
- El replay reduce `reduction_stream(store)` en un store nuevo. `RunReport` agrega `live_state_hash` y `live_health`; `deterministic` exige además `live_state_hash` igual a los `state_hashes` de replay.
- `RunReport.journal` es el journal reproducido completo: incluye los derivados y los tics del edge (dispositivo propio, `sim-edge-01`). Lo entregado por las fuentes es la parte de entrada del journal.
- Un tic sale en el plazo exacto, no en el evento siguiente: en S10 la puerta se declara pegada en t=130 (10 + 120), no en t=140. Los escenarios fijan la hora del tic. Después del último evento del escenario no se escriben tics.
- S11 y S12 con el estado vivo igual al de replay; L4: `kill -9` entre el commit de un evento y sus derivados (y en medio de `catch_up`) deja, al reiniciar, el mismo estado y sin derivados repetidos ni perdidos.

### 6.8 Tests que se esperan del especificador

- `clock.tick`: schema (fuente, payload, versión), prioridad, y que no cambia nada salvo los vencimientos.
- `next_deadline`: cada plazo, su ausencia y la propiedad "un tick en el plazo produce una decisión".
- R-042, R-043 y el tope acumulado de mantenimiento, con casos verdadero y falso.
- `journal_since`, `p0_conflict_marks` (con la migración) y `has_event`.
- `reduction_stream`: orden, marcas de conflicto, ventanas abiertas, derivados saltados, identidad ajena.
- `LiveProjection`: derivados con IDs deterministas y su mapeo al schema; reinicio sin derivados repetidos; estado vivo igual al de replay (propiedad con hypothesis sobre secuencias de entrada); `tick` solo con plazo vencido.
- `store_health`: cada señal y su nivel.
- INV-01, INV-02, INV-03 e INV-04 sobre la proyección viva.
