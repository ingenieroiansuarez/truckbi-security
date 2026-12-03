# Verificador 7 de PR-0013

**Fecha:** 2026-12-03
**Rama:** `feat/sprint-04-outbox-sync`, HEAD 9b07eb7 (la corrección de V6-0013-01 a -04). Revisé `git show 9b07eb7` completo.
**Rol:** verificador independiente. No escribí el código ni encontré los hallazgos. No toqué código de producción ni tests existentes, y no hice commits.
**Tests nuevos:** `tests/adversarial/test_verif7_0013.py` (sin commit): 9 pasan y 9 son `xfail(strict=True)`. Comprobé con `--runxfail` que cada xfail falla en la aserción del defecto y no antes.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V6-0013-01 | **VERIFICADO** |
| V6-0013-02 | **VERIFICADO** el defecto descrito. Los dos tests xfail del verificador 6 quedaron **inválidos**. La corrección abre V7-0013-01 |
| V6-0013-03 (parte corregida: segundo incidente) | **VERIFICADO** |
| V6-0013-03 (residual R29) | **NO VERIFICADO**: R29 no describe con exactitud lo que queda |
| V6-0013-04 | **VERIFICADO** en los 6 casos. Quedan huecos, uno de ellos agregado por la corrección (V7-0013-02) |

Hallazgos nuevos introducidos por la corrección:

- **V7-0013-01 (Media, CONFIRMADO).** Un derivado del edge cuyo `event_id` ya es el de una marca de `outbox_marks` nunca se escribe. Además, cada `catch_up` agrega 64 anomalías nuevas y la salud queda en `FAULT`.
- **V7-0013-02 (Baja, CONFIRMADO en el test; el sitio actual cumple).** El chequeo de red del sitio no ve un `<link>` escrito en varias líneas, que es justo la forma que usa el sitio. La lista de fuentes permitidas se puede saltar con un host que empiece igual.

Ninguno abre un camino a actuadores.

## Comandos ejecutados y resultados reales

Antes de cada `uv run` ejecuté `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run pytest tests/adversarial/test_verif6_0013.py tests/adversarial/test_adv_0013_abdf.py tests/adversarial/test_adv_0013_ceg.py tests/invariants/test_inv01_no_actuation.py -rxX` | 116 passed, 5 xfailed. Los xfail son 3 de V6 (`0013_02` ×2 y `0013_03_upgrade_syncs…`) y 2 previos de ADV (`adv_0013_03` y `adv_0013_06`, ya xfail antes de 9b07eb7) |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-report=term-missing --cov-fail-under=100` | 4454 passed, 1 skipped. Cobertura **100,00 %** (4564 líneas, 1212 ramas, 0 sin cubrir) |
| `uv run pytest tests/integration tests/e2e tests/invariants tests/adversarial tests/security` | 579 passed, 30 xfailed. Cuadra con el verificador 6 (561 passed, 30 xfailed): +9 por los xfail que quitó la corrección y +9/+9 por este verificador |
| `uv run pytest tests/adversarial/test_verif7_0013.py` | 9 passed, 9 xfailed |
| `uv run pytest … --runxfail` sobre los xfail de V6-0013-02/-03 y de este archivo | Cada uno falla donde indica la sección correspondiente |
| `uv run ruff check` / `ruff format --check` en `test_verif7_0013.py` | sin errores (lo formateé con `ruff format`) |
| `uv run mypy tests/adversarial/test_verif7_0013.py` | solo `import-not-found` de `_support.events`, el mismo error que dan `test_verif6_0013.py` y `test_verif4_0013.py` desde la raíz |

No corrí mutación ni carga: no forman parte de esta verificación.

**Los tests no se debilitaron.** El diff de 9b07eb7 en `tests/` solo quita decoradores `xfail` y sus motivos de `test_verif6_0013.py`. Fuera de eso:

- reemplaza `NETWORK_CALL` por una expresión que incluye a la anterior (`\bfetch\s*\(` pasa a `\bfetch\b`, y el resto de las alternativas se mantiene);
- aplica `ALLOWED_SITE_LOADS` antes de buscar;
- agrega aserciones a `test_static_site_check_detects_a_network_call`;
- agrega 2 tests unitarios.

`test_adv_0013_abdf.py` y `test_adv_0013_ceg.py` no cambiaron (`git diff f2a139b 9b07eb7`, vacío).

## Verificación por hallazgo

### V6-0013-01: VERIFICADO

- `test_v6_0013_01_outbox_batch_has_unique_event_ids` y `test_v6_0013_01_the_outbox_drains_after_a_derived_sequence_clash` pasan sin `xfail`. Sus aserciones no cambiaron.
- La precondición sigue en pie: `test_v6_0013_01_precondition_the_derived_incident_was_rewritten` pasa, así que el derivado del edge sí choca en la secuencia y la corrección no evita el escenario.
- `_syncs_as_mark` excluye `DERIVED_EVENT_TYPES`. Comprobé que todos esos tipos solo admiten `source: edge` en el schema (`device.heartbeat`, `device.sensor_fault`, `evidence.ready`, `incident.created`, `incident.updated`, `security.state_changed`). Por eso la exclusión no deja fuera ningún P0 de una fuente externa.
- El test unitario nuevo `test_a_derived_event_in_conflict_is_not_a_conflict_mark` pasa.
- **Pendiente, sin defecto propio:** las defensas que proponía el verificador 6 (un lote sin `event_id` repetidos y marcas por fila en lugar de por `event_id`, I1/I2) no se implementaron. Hoy ningún camino que yo encuentre repite un `event_id` en el lote, pero sin esas defensas cualquier hueco nuevo vuelve a trabar la sincronización.

### V6-0013-02: VERIFICADO el defecto; los tests del verificador 6 quedaron inválidos

**El defecto está cerrado.** `_SQL_SEEN_EVENT_ID_OR_MARK` también mira `outbox_marks.event_id`, y con eso el id con que sale una marca. Un evento con otros bytes es `event_id_reused`. Lo comprobé con tests nuevos, que pasan:

- `test_v7_reused_mark_id_is_rejected_and_the_outbox_drains`, con 3 casos: el evento que reusa X es `panic.pressed`, `door.closed` o `ignition.changed`, con secuencia libre. En los 3:
  - el evento recibe `CONFLICT`;
  - las anomalías quedan `[sequence_reused, event_id_reused]`;
  - el lote no repite `event_id`;
  - el outbox se vacía sin `protocol_error` ni `held_invalid`;
  - la nube guarda X una sola vez, como `panic.pressed`.
- `test_v7_reused_mark_id_with_projection_syncs_without_protocol_error`: lo mismo con la proyección viva. Llega a la nube un solo `incident.created`.
- `test_v7_an_event_with_a_derived_sync_id_is_event_id_reused`: el id derivado `uuid5(NS_CONFLICT_SYNC, …)` de una marca se puede calcular, y un evento que llega con ese id también es `event_id_reused`. El lote no repite ids.
- Que ese id se pueda calcular tiene una consecuencia que no queda cubierta: V7-0013-01.

**Los dos tests xfail del verificador 6 son inválidos.** `test_v6_0013_02_outbox_batch_has_unique_event_ids` y `test_v6_0013_02_the_outbox_drains` fallan ahora en la precondición del helper (`test_verif6_0013.py:271`, `assert store.receive(again).status is ReceiptStatus.ACCEPTED`, que recibe `CONFLICT`), no en la aserción del defecto. Así quedan siempre en xfail, pase lo que pase:

- con la corrección, falla la precondición;
- si el defecto volviera, fallaría la aserción.

Esos tests ya no detectan nada. El autor tiene razón en que la precondición ya no se cumple por diseño. Mi propuesta es reemplazarlos por tests sin `xfail` que esperen `CONFLICT` y un outbox que se vacía, como los de `test_verif7_0013.py`. No los cierro ni los marco: eso lo decide ian (METODOLOGIA §3.3).

**La corrección está incompleta en otro punto (V7-0013-01).** Ahora un `event_id` de `outbox_marks` cuenta como ocupado al recibir, pero no para la proyección: `present` y `event_json` solo miran `journal` e `inbox`.

### V6-0013-03: VERIFICADO el segundo incidente; R29 no es exacto

- `test_v6_0013_03_upgrade_does_not_open_a_second_incident` pasa sin `xfail`: tras la migración 7 hay un solo `incident_id`.
- `_backfill_marks` ya no carga las marcas que tendrían que salir con otro id (`own_id_is_free`), y la proyección cita el id original, como en v6.
- `test_v6_0013_03_upgrade_syncs_one_traceable_incident` sigue en xfail. Con `--runxfail` falla en `state.held_invalid == 0` (`held_invalid=2`, `pending=0`, sin `protocol_error`). Su motivo escrito quedó viejo: habla de derivados que "chocan en la secuencia (V6-0013-01)", y eso ya no pasa.

**Qué queda de verdad.** Lo medí en `test_v7_r29_event_id_reused_upgrade_leaves_two_held_and_no_panic_in_the_cloud`, que pasa:

- No hay marca y el pánico no sale a la nube. Esto coincide con R29.
- Quedan `held_invalid` (`inv02_weak_sources`) **dos** derivados: el `incident.created` y el `security.state_changed` de seguridad `NORMAL → INCIDENT`. R29 solo nombra "su incidente viejo".
- El `security.state_changed` de salud (`HEALTHY → DEGRADED`, R-042), que cita el mismo X, la nube lo **acepta**. Ahí queda atribuido al `door.closed`, que es el dueño de X en la nube. La nube recibe un cambio de salud y ningún incidente.

**Un caso que R29 no nombra.** Lo cubre `test_v7_r29_also_covers_a_sequence_reused_p0_whose_id_was_taken_later`, que pasa:

1. En v6, un pánico en conflicto `sequence_reused`.
2. Después llega otro evento con su mismo `event_id` y secuencia libre. v6 lo aceptaba: `_SQL_SEEN_EVENT_ID` no miraba las anomalías.
3. La migración 7 tampoco carga ese pánico, porque su id ya lo tiene una fila del journal.
4. El pánico no sale, y el incidente y su `security.state_changed` quedan `held_invalid` con motivo `missing_source`, no `inv02_weak_sources`.

R29 dice "con un pánico en conflicto `event_id_reused`". Le falta este caso.

**Propuesta para R29**, a decidir por ian:

> Una base v6 con un P0 en conflicto que ya se proyectó y que no puede salir con su propio `event_id` (por `event_id_reused`, o porque después otra fila tomó ese id): tras la migración 7 el P0 no sale; quedan `held_invalid` el `incident.created` y el `security.state_changed` de seguridad (`inv02_weak_sources` o `missing_source`), y la nube puede aceptar otros derivados que citan ese id atribuidos al evento que lo tiene.

La probabilidad y el impacto que propone R29 (Baja/Baja, solo bases de simulación anteriores al Sprint 4) me parecen razonables. No me corresponde aceptarlo.

### V6-0013-04: VERIFICADO en los 6 casos, con huecos (V7-0013-02)

- Los 6 casos de `test_v6_0013_04_static_site_check_sees_other_network_calls` pasan sin `xfail`.
- `test_static_site_makes_no_network_calls` pasa con el sitio actual, y `test_static_site_check_detects_a_network_call` pasa con las aserciones nuevas.
- `\bfetch\b` también cubre el caso de `fetch` y su paréntesis en líneas distintas, que el verificador 6 mencionó sin test.
- Los 74 tests de INV-01 están en verde.
- No es la inversión a lista positiva que proponía el verificador 6: sigue siendo una lista negativa, ahora más larga. Los huecos que quedan están en V7-0013-02.

### ADV-0013-01/-54: no se reabren

Pasan los 3 tests citados: `test_adv_0013_01_conflict_panic_incident_reaches_the_cloud`, `test_panic_incident_in_conflict_reaches_the_cloud` y `test_panic_in_conflict_is_traceable_in_the_cloud`. También pasan `test_a_p0_in_conflict_reaches_the_cloud_exactly_once` y los 10 casos de "un no-P0 en conflicto nunca entra al outbox" del verificador 6.

### Camino a actuadores

La corrección cambia la consulta de ids vistos, la elección de qué P0 en conflicto se marca, el relleno de la migración 7, documentación y tests. No agrega actuación, órdenes al Teltonika, escrituras CAN ni llamadas a inmovilización. INV-01 completo está en verde.

## Hallazgos nuevos

### V7-0013-01: un derivado del edge cuyo `event_id` ya es el de una marca nunca se escribe y llena `anomalies`

- **Severidad:** Media.
- **Veredicto:** CONFIRMADO. Lo introduce 9b07eb7 (V6-0013-02).
- **Ubicación:**
  - `packages/adapters/src/guardian_adapters/sqlite_store.py`: `_SQL_SEEN_EVENT_ID_OR_MARK` (ahora un id de `outbox_marks` es `event_id_reused`), frente a `_SQL_PRESENT_IDS` y `_SQL_EVENT_BY_ID` (`present` y `event_json`), que solo miran `journal` e `inbox`.
  - `apps/edge/src/guardian_edge/projection.py`: `_resolve`, `_again` y `_store_derived`.
- **Mecanismo:**
  1. Los ids de los derivados son públicos y deterministas: `uuid5(NS_DERIVED, f"{causa}:{i}")`.
  2. Una fuente elige la causa A (un `panic.pressed`) y calcula `D = uuid5(NS_DERIVED, f"{A}:0")`.
  3. Manda un P0 con `event_id` D y una secuencia ya usada. Queda marca `sequence_reused` y sale con su propio id D, porque nadie lo usa.
  4. Manda A con secuencia libre. La proyección escribe el primer derivado de A con id D.
  5. El store responde `CONFLICT event_id_reused`, porque D está en `outbox_marks`.
  6. `_again` llama a `_resolve`, y `present`/`event_json` no ven D. El candidato 0 parece libre, así que reintenta D con la secuencia siguiente. Choca otra vez, y así `_SEQUENCE_ATTEMPTS` (64) veces.
  7. Termina con `edge_sequence_exhausted` y el derivado queda pendiente.
  8. En cada `catch_up`, `_retry_unwritten` repite el ciclo. Las anomalías de un tipo P0 que no es de inundación no tienen tope (`capped` es falso), y como cada intento lleva otra secuencia, la huella es otra y el `INSERT OR IGNORE` no deduplica.
- **Reproducción:** `tests/adversarial/test_verif7_0013.py`.
  - `test_v7_0013_01_precondition_the_mark_holds_the_derived_id` pasa: hay 1 marca y anomalías `event_id_reused` del `device_id` del edge.
  - `test_v7_0013_01_the_incident_is_written_when_a_mark_holds_its_id`, `xfail(strict=True)`: en el journal hay 0 `incident.created` de A y la salud es `edge_sequence_exhausted`.
  - `test_v7_0013_01_anomalies_do_not_grow_with_each_catch_up`, `xfail(strict=True)`: 65 anomalías, y 257 tras 3 `catch_up`.
- **Contraste con el código anterior.** Con la consulta de antes de la corrección (`_seen_sql = _SQL_SEEN_EVENT_ID`), el mismo escenario escribía el `incident.created` con id D y trababa el lote (D repetido, `protocol_error`, `pending=2`), que es la forma de V6-0013-02. La corrección cambió un outbox trabado por un incidente que no se escribe.
- **Impacto:**
  - El estado local sigue siendo `INCIDENT`: la decisión de seguridad en el edge no cambia (regla 5).
  - Pero el `incident.created` nunca llega al journal ni a la nube. La nube recibe `incident.updated` y `security.state_changed` de un incidente que no conoce, y los acepta.
  - La salud de la proyección queda `FAULT` (`edge_sequence_exhausted`).
  - `anomalies` crece 64 filas por `catch_up` y consume el espacio general hasta agotarlo.
  - Lo puede provocar a voluntad una fuente que mande P0 con `event_id` y secuencia elegidos. Es el mismo modelo de amenaza de V6-0013-02 ("una fuente maliciosa").
- **Corrección propuesta:**
  - Que la proyección vea como ocupados los ids de `outbox_marks`, en `present`/`event_json` o con un método `id_taken` del store que use la misma consulta que `_receive_one`. Así `_resolve` pasa al candidato siguiente, como ya hace con un id ocupado del journal (V4-0011-02).
  - Como defensa: un derivado que recibe `event_id_reused` no se reintenta con el mismo id, y las anomalías `event_id_reused` del propio `device_id` del edge tienen tope.

### V7-0013-02: el chequeo de red del sitio no ve un `<link>` en varias líneas, y la lista permitida se salta con un prefijo

- **Severidad:** Baja.
- **Veredicto:** CONFIRMADO en el test. El sitio actual no carga nada fuera de Google Fonts.
- **Ubicación:** `tests/invariants/test_inv01_no_actuation.py`, en `NETWORK_CALL`, `ALLOWED_SITE_LOADS` y `test_static_site_makes_no_network_calls`.
- **Reproducción:** `tests/adversarial/test_verif7_0013.py`, todos `xfail(strict=True)`. Usan la misma lectura línea a línea, con las fuentes quitadas, que el test de INV-01.
  - `test_v7_0013_02_multiline_link_is_seen`: un `<link\n rel="stylesheet"\n href="https://…">` no se detecta, porque `<link\b[^>]*\bhref` exige que todo esté en la misma línea. `Base.astro` (líneas 32-35) y `DocLayout.astro` (25-28) ya escriben así la hoja de Google Fonts: con cualquier otro host, el test seguiría en verde.
  - `test_v7_0013_02_allowed_host_prefix_does_not_hide_another_host`, 2 casos. Este hueco lo agrega la corrección: `ALLOWED_SITE_LOADS` borra `https://fonts.googleapis.com` sin anclar el fin del host, así que pasan:
    - `src="https://fonts.googleapis.com.example.invalid/t.js"`, donde el host es otro;
    - `src="https://fonts.gstatic.com@example.invalid/p.gif"`, donde Google queda como userinfo y el host es otro.
  - `test_v7_0013_02_other_automatic_loads_are_seen`, 4 casos: `url(https://…)` en CSS, `@import url(…)`, `setAttribute("src", "https://…")` y `<meta http-equiv="refresh" content="0; url=https://…">`.
- **Impacto:** el sitio está fuera del camino del vehículo y no es Python. Lo que se pierde es que el test cumpla la decisión de ian ("su código no puede hacer ninguna llamada de red").
- **Corrección propuesta:** la que ya sugirió el verificador 6. Invertir el chequeo: leer el archivo completo, no línea a línea, y fallar ante toda URL absoluta (`https?://` o `//host`) cuyo host no sea exactamente `fonts.googleapis.com` o `fonts.gstatic.com`, salvo en `<a href>` y en datos de texto declarados como tales (`costs.ts`). Para el host, usar un análisis de URL, no un prefijo.

## Observaciones (Info, sin test)

- **I1.** El motivo escrito del xfail `test_v6_0013_03_upgrade_syncs_one_traceable_incident` quedó viejo: describe un choque de secuencia que ya no ocurre. El test sigue fallando por `held_invalid=2`, que es el residual R29. No lo edité: no es mi test.
- **I2.** Los dos tests xfail de V6-0013-02 nunca cambian de resultado (ver arriba). Mientras sigan así, la suite muestra dos xfail que parecen un defecto abierto y no lo son.
- **I3.** En `PROTOCOLO_EVENTOS.md` §3.5 ya no está la frase vieja del residual ("si después llega a la fuente un evento distinto con el mismo `event_id`… queda `held_invalid`"), y ahora dice que ese evento es `event_id_reused`. Es coherente con el código. No dice qué pasa con un derivado del edge en ese caso: es V7-0013-01.

## Riesgos que quedan

- V7-0013-01: un derivado propio puede quedar sin escribir y llenar `anomalies` si una fuente planta su id en una marca. Corregir antes de fusionar.
- R29 tiene que describir el residual completo antes de que ian lo decida.
- V7-0013-02: el test del sitio promete más de lo que comprueba.
- Las defensas en profundidad del outbox (lote sin ids repetidos, marcas por fila) siguen sin implementar.

## Archivos

- `tests/adversarial/test_verif7_0013.py` (nuevo, sin commit)
- `docs/revisiones/PR-0013/verificador-7.md` (este informe)
