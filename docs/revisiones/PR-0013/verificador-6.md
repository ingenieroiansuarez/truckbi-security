# Verificador 6 de PR-0013

**Fecha:** 2026-12-03
**Rama:** `feat/sprint-04-outbox-sync`. Revisé los commits e296ecc, 8addb00, bc50c2b y a343e45. Al terminar, HEAD es 63a7cae: entraron dos commits del sitio que solo cambian textos y PDF, y volví a correr INV-01 y los tests citados sobre esa versión.
**Rol:** verificador independiente. No escribí el código ni encontré los hallazgos. No toqué código de producción ni tests existentes, y no hice commits.
**Tests nuevos:** `tests/adversarial/test_verif6_0013.py` (sin commit): 14 pasan y 12 son `xfail(strict=True)`.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| ADV-0013-01 | **VERIFICADO** |
| ADV-0013-54 (2 tests) | **VERIFICADO** |
| ADV-0013-50 | **VERIFICADO** |
| Cambio aprobado por ian: exclusión de `apps/investor-site/src` en INV-01 y test sin red | **VERIFICADO**, con V6-0013-04 (Baja) |

La corrección de ADV-0013-01/-54 introduce problemas nuevos:

- **V6-0013-01 (Media, CONFIRMADO).** Un derivado P0 del propio edge que choca en la secuencia queda dos veces en el outbox con el mismo `event_id`. La sincronización de esos eventos se traba para siempre y el cliente queda en backoff de hasta 900 s.
- **V6-0013-02 (Media, CONFIRMADO).** Pasa lo mismo cuando una fuente reusa el `event_id` con que ya sale un P0 en conflicto.
- **V6-0013-03 (Baja, CONFIRMADO).** Una base v6 con un pánico en conflicto `event_id_reused` que ya estaba proyectado termina, tras la migración 7, con dos `incident.created` (dos `incident_id`) para el mismo pánico.

## Comandos ejecutados y resultados reales

Antes de cada `uv run`: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run pytest tests/adversarial/test_adv_0013_abdf.py::test_adv_0013_01_conflict_panic_incident_reaches_the_cloud tests/adversarial/test_adv_0013_ceg.py::test_panic_incident_in_conflict_reaches_the_cloud tests/adversarial/test_adv_0013_ceg.py::test_panic_in_conflict_is_traceable_in_the_cloud tests/invariants/test_inv01_no_actuation.py` | 77 passed |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-report=term-missing --cov-fail-under=100` | 4452 passed, 1 skipped; cobertura 100,00 % (4556 líneas, 1210 ramas, 0 sin cubrir) |
| `uv run pytest tests/integration tests/e2e tests/invariants tests/adversarial tests/security` | 561 passed, 30 xfailed (incluye los 12 xfail de este verificador) |
| Sobre HEAD 63a7cae: `uv run pytest tests/invariants` + los 3 tests citados + `test_verif6_0013.py` | 143 passed, 12 xfailed |
| `uv run ruff check` / `ruff format --check` en `test_verif6_0013.py` | sin errores |
| `uv run mypy tests/adversarial/test_verif6_0013.py` | solo `import-not-found` de `_support.events`, el mismo error que da `test_verif4_0013.py` desde la raíz |

No corrí mutación ni carga: no forman parte de esta verificación.

## Verificación por hallazgo

### ADV-0013-01: VERIFICADO

- `test_adv_0013_01_conflict_panic_incident_reaches_the_cloud` pasa.
- Comparé el archivo con `test_adv_0013_abdf.original.py.txt` (`diff`). La única diferencia en este test es que se quitó el `xfail`; la aserción no cambió.
- El incidente del pánico en conflicto llega a la nube y no queda nada `held_invalid`.
- Con un test propio comprobé que el pánico en conflicto llega a la nube **exactamente una vez**: tres reentregas, reinicio con otro `boot_id`, una cuarta reentrega y dos rondas de sincronización (`test_a_p0_in_conflict_reaches_the_cloud_exactly_once`, pasa).
- Un no-P0 en conflicto nunca entra al outbox. Lo probé con `door.opened`, `ignition.changed`, `connectivity.gnss_lost`, `connectivity.cellular_lost` y `motion.changed`, cada uno con `sequence_reused` y con `event_id_reused` (10 casos, pasan): `outbox_marks` queda vacío y el lote lleva solo la fila del journal.

### ADV-0013-54: VERIFICADO

- `test_panic_incident_in_conflict_reaches_the_cloud` y `test_panic_in_conflict_is_traceable_in_the_cloud` pasan.
- El `diff` contra `test_adv_0013_ceg.original.py.txt` muestra que solo se quitaron los `xfail`.
- En la nube, el `incident.created` de pánico cita un `panic.pressed`, que sale con un `event_id` derivado porque el suyo lo usaba el `door.closed`.

### ADV-0013-50: VERIFICADO

- Los 74 tests de `test_inv01_no_actuation.py` pasan. `tests/invariants` completo da 126.
- Revisé el diff de `test_inv01_no_actuation.py` contra la propuesta y sus dos ajustes descritos en `propuesta-inv01.md`:
  - `os` queda fuera de la lista positiva. Su única excepción es `_env.py`, con `test_os_is_only_environ`.
  - `starlette.requests` y `starlette.responses` entran a la lista positiva y `starlette` queda en `RESTRICTED_MODULES`, solo para `guardian_mock_cloud.app`.
  - No se quitó ninguna comprobación ni se relajó `FORBIDDEN_CALLS` o `FORBIDDEN_ATTRS`.
- **Prueba de que el test sigue mordiendo.** En una copia del repo en el directorio temporal (no en el repo), apliqué una mutación a la vez y corrí INV-01:

| Mutación | INV-01 |
|---|---|
| M1 `import os` en `_outbox.py` | rojo |
| M2 `os.system(...)` en `_env.py` | rojo |
| M3 `import httpx` en `guardian_edge/sync.py` | rojo |
| M4 cadena `'relay'` fuera de la tupla en `cloud.py` | rojo |
| M5 `def cut_engine()` en un `.py` dentro de `apps/investor-site/src` | rojo |
| M6 `fetch('/x')` en `apps/investor-site/src/lib/format.ts` | rojo |
| M7 `from starlette import requests` en `guardian_edge` | rojo |
| M8 `import cryptography.exceptions` en `sqlite_store.py` | rojo |
| M9 otra `NEGATIVE_WORDS` en `cloud.py` | rojo |
| M10 `import sqlite3` en `guardian_mock_cloud._ingest` | rojo |
| M11 `evil.pth` en `apps/investor-site/src/lib` | verde (ver Info I4) |

### Cambio aprobado por ian (2026-12-03): VERIFICADO, con V6-0013-04

- `test_src_trees_contain_only_inspected_files` salta solo `apps/investor-site/src`.
- Los `.py` de ese directorio siguen dentro de `_python_sources()`: un `.py` con identificadores de actuación pone INV-01 en rojo (M5).
- `test_static_site_makes_no_network_calls` existe, pasa con el sitio actual y detecta un `fetch(` agregado (M6).
- Los commits 9bf3f8c y 63a7cae (posteriores) no agregan llamadas de red al `src` del sitio.

### Otros puntos que pidió el coordinador

- **Caché de eventos conocidos (`_decode_known` en `journal_rows`): correcto.**
  - Antes de usar el caché, compara `sha256(raw)` con la huella guardada.
  - La clave es la huella de los bytes que `serialize_event` ya revalidó contra el schema.
  - `GuardianEvent` es inmutable (`frozen`, `model_construct` deshabilitado).
  - Probé dos ataques y los dos dan `JournalCorrupted`: un byte cambiado en `journal.raw` (`test_known_event_cache_does_not_hide_a_changed_journal_row`) y bytes más huella reemplazados por otro evento válido (`test_known_event_cache_does_not_hide_a_row_swapped_with_its_digest`). Pasan.
- **Migración 7 sobre bases viejas.**
  - El spec cubre la base v5: `test_migration_7_from_a_version_5_store` pasa.
  - Una base v7 creada por un commit intermedio del PR, sin `outbox_marks`, falla al abrir con `MigrationError` ("una migración aplicada no coincide"). Es fallo cerrado (Info I3).
  - Una base v6 real con un pánico `event_id_reused` ya proyectado da V6-0013-03.
- **Camino a actuadores.** Ningún commit revisado agrega actuación, órdenes al Teltonika, escrituras CAN ni llamadas a inmovilización. Lo nuevo que sale a la nube son bytes de eventos P0 de fuentes que ya pasaron por el schema. INV-01 (los tres archivos), el audit hook y el autorizador de SQLite están en verde.

## Hallazgos nuevos

### V6-0013-01: un derivado P0 del edge que choca en la secuencia sale dos veces con el mismo `event_id` y traba la sincronización

- **Severidad:** Media.
- **Veredicto:** CONFIRMADO. Lo introduce e296ecc.
- **Ubicación:** `packages/adapters/src/guardian_adapters/sqlite_store.py`, `_anomaly`: encola toda anomalía P0 con `_outbox.enqueue_mark`. También `_outbox.enqueue_mark`, `_SQL_MARK_SYNCED`/`_SQL_HOLD` (por `event_id` en las dos tablas) y `SqliteEventStore.outbox_batch` (marcas más filas del journal sin deduplicar).
- **Mecanismo:**
  1. La proyección escribe sus derivados con la secuencia que cree libre.
  2. Si otra fuente declaró el `device_id` del edge (ADV-0011-03/-51, caso previsto), o si al reiniciar la proyección no reconoce derivados viejos (V6-0013-03, V8-0011-02), el store responde `CONFLICT sequence_reused`.
  3. Con e296ecc, si el derivado es P0 (`incident.created`, `incident.updated`, `security.state_changed`), queda `pending` en `outbox_marks` con su propio `event_id`, porque todavía nadie lo usa.
  4. `_store_derived` lo reintenta con la secuencia siguiente y **el mismo `event_id`**: `_resolve` no mira `anomalies` ni `outbox_marks`. Entra al journal y a `outbox`.
  5. `outbox_batch` devuelve ese `event_id` dos veces, con bytes distintos (otra `sequence`).
  6. La nube acepta el primero y rechaza el segundo `event_id_reused`.
  7. `SyncClient._apply` ve el ACK repetido, no marca ninguno de los dos (PROTOCOLO §3.5) y devuelve `protocol_error` con `_backoff()`. En cada intento pasa lo mismo: los dos quedan `pending` para siempre y `_failures` crece sin volver a 0.
- **Reproducción:** `tests/adversarial/test_verif6_0013.py::test_v6_0013_01_outbox_batch_has_unique_event_ids` y `::test_v6_0013_01_the_outbox_drains_after_a_derived_sequence_clash`, los dos `xfail(strict=True)`.
  - El lote sale `[a4d4…, …51, …52, 9a8a…, a4d4…]`.
  - Tras 8 intentos (reloj +1000 s por intento): `OutboxState(pending=2, synced=3, …)` y `protocol_error=True`.
  - El test `test_v6_0013_01_precondition_the_derived_incident_was_rewritten` (pasa) confirma la precondición: anomalía `sequence_reused` del edge y un solo `incident.created` en el journal.
- **Impacto:**
  - El outbox nunca se vacía y la salud muestra error de protocolo permanente.
  - La espera del cliente sube hasta `max_backoff_s` (900 s) y se queda ahí. Todo lo que viene detrás, incluidos los pánicos nuevos, llega a la nube con hasta 15 min de retraso por intento.
  - Ninguna decisión del edge depende de la nube (regla 5), pero el objetivo del sprint (los incidentes llegan a la nube una y solo una vez) no se cumple.
  - Una fuente que declare el `device_id` del edge lo puede provocar a voluntad.
- **Corrección propuesta:**
  - No encolar en `outbox_marks` los derivados del propio edge (tipos de `DERIVED_EVENT_TYPES`, o `source == "edge"` con el `device_id` del edge). La proyección los reescribe y salen por el journal.
  - Como defensa: `outbox_batch` nunca debe poner dos ítems con el mismo `event_id` en un lote, y `mark_synced`, `hold` y `hold_corrupted` deben apuntar a la fila de su tabla (por `mark_id` o `position`), no a todo `event_id` de las dos tablas.

### V6-0013-02: una fuente reusa el `event_id` con que ya sale un P0 en conflicto

- **Severidad:** Media.
- **Veredicto:** CONFIRMADO. Lo introduce e296ecc.
- **Ubicación:** `sqlite_store.py`, `_SQL_SEEN_EVENT_ID` (solo mira `inbox` y `journal`), más los mismos puntos de V6-0013-01.
- **Mecanismo:**
  1. Un `panic.pressed` en conflicto por secuencia sale con su propio `event_id` X.
  2. Antes de que se sincronice (vehículo sin enlace), llega otro evento con `event_id` X y secuencia libre. Puede ser una reentrega del mismo pánico con otra secuencia, una fuente con fallas o una maliciosa.
  3. `_receive_one` no ve X en `inbox` ni en `journal` y lo acepta.
  4. X queda en `outbox_marks` y en `outbox`, y la sincronización se traba como en V6-0013-01.
  - El residual que documenta PROTOCOLO §3.5 ("la nube rechaza el segundo `event_id_reused` y queda `held_invalid`") solo describe el caso en que el P0 ya se había sincronizado. Si los dos están `pending` a la vez, salen en el mismo lote y se trabán.
- **Reproducción:** `test_v6_0013_02_outbox_batch_has_unique_event_ids` y `test_v6_0013_02_the_outbox_drains`, los dos `xfail(strict=True)`. El lote sale `[…02, …01, …02]` y queda `OutboxState(pending=2, synced=1, …)`.
- **Impacto:** el mismo que V6-0013-01. Además, si X se marcara `synced` por el ACK del P0, `_SQL_MARK_SYNCED` marcaría también la fila del journal con X sin haberla enviado; hoy no pasa solo porque el ACK repetido se descarta. Y una marca X dañada (`hold_corrupted`) retiene también la fila sana del journal con X.
- **Corrección propuesta:** que `_SQL_SEEN_EVENT_ID` también consulte `outbox_marks.event_id` (y su huella en `anomalies`). Un evento con un X ya tomado por una marca sería `event_id_reused`, o `DUPLICATE` si son los mismos bytes. Más las defensas de V6-0013-01: lote sin `event_id` repetidos y marcas por fila.

### V6-0013-03: tras la migración 7, una base v6 con un pánico `event_id_reused` ya proyectado abre un segundo incidente

- **Severidad:** Baja.
- **Veredicto:** CONFIRMADO. Lo introduce e296ecc: `ConflictMark.cited_id` y `_backfill_marks`.
- **Ubicación:**
  - `sqlite_store._backfill_marks`: da `uuid5(NS_CONFLICT_SYNC, …)` a una marca `event_id_reused` vieja.
  - `projection._conflict_input`: cita `mark.cited_id`, y el prefijo de los `event_id` derivados sale de ese id.
  - `projection._resolve`: no reconoce los derivados viejos.
- **Mecanismo:**
  1. En `main` (v6), el incidente del pánico se escribió citando el `event_id` original X, que es el del `door.closed`.
  2. Tras la migración 7, el pánico se cita con el id derivado D.
  3. Al reiniciar, la proyección espera derivados con base `D:conflict:…`, no encuentra los viejos (base `X:conflict:…`) y escribe un segundo `incident.created`, con otro `incident_id`, y sus `security.state_changed`.
  4. Los nuevos chocan en la secuencia con los viejos, que no se reconocieron, y caen en V6-0013-01.
- **Reproducción con el código real de `main`:**
  1. Creé con `origin/main` (8859833, en un worktree temporal ya borrado) una base v6: `door.closed` X, `panic.pressed` con X y otra secuencia (`conflict`), `catch_up` y estado `INCIDENT`.
  2. La abrí con la rama y la sincronicé con la nube mock.
  3. Resultado:
     - El journal quedó con dos `incident.created`: `be8baea2-…` (fuente X) y `b9bfb1f3-…` (fuente D).
     - La nube rechazó el viejo `inv02_weak_sources`, que quedó `held_invalid`.
     - Los derivados nuevos quedaron dos veces en el lote, también en `outbox_marks`.
     - Estado final: `OutboxState(pending=6, synced=3, held_invalid=2, …)`.
- **Test:** `test_v6_0013_03_upgrade_does_not_open_a_second_incident` y `test_v6_0013_03_upgrade_syncs_one_traceable_incident`, `xfail(strict=True)`. Reproducen la base v6 con el reducer citando el id original, como en `main`, y deshaciendo la migración 7 como los tests unitarios del PR. Dan los mismos `incident_id` y el mismo `OutboxState` que la base real.
- **Impacto:**
  - Solo afecta a bases v6 (Sprint 3, simulación) que ya tienen un P0 en conflicto `event_id_reused` proyectado.
  - Quedan dos incidentes en el edge para un pánico y dos `held_invalid` para revisión humana.
  - La nube recibe el incidente correcto, pero la sincronización se traba (V6-0013-01).
- **Corrección propuesta:** una de dos, a decidir por ian.
  - En `_backfill_marks`, mantener el `event_id` original como id citado de las marcas ya reducidas (`reduce_after` no nulo) y salir solo con el derivado.
  - Que `_resolve` reconozca también los derivados con base en el id original. Esta opción es más invasiva.
  - Si no, aceptarlo como riesgo documentado: la base v6 solo existe en simulación.

### V6-0013-04: el chequeo de red del sitio estático es una lista negativa con huecos

- **Severidad:** Baja.
- **Veredicto:** PLAUSIBLE. El sitio actual no usa ninguna de estas formas; el hueco está en el test que trajo 8addb00.
- **Ubicación:** `tests/invariants/test_inv01_no_actuation.py`, `NETWORK_CALL` y `test_static_site_makes_no_network_calls`.
- **Reproducción:** `test_v6_0013_04_static_site_check_sees_other_network_calls`, 6 casos `xfail(strict=True)`. `NETWORK_CALL` no detecta:
  - `globalThis["fetch"](…)`
  - `const f = window.fetch; f(url)`
  - `new Image().src = 'https://…'`
  - `import x from "https://…"` (import estático de una URL)
  - `<script src="https://…">`
  - `<form action="https://…">`
  - Tampoco detecta `fetch` y su paréntesis en líneas distintas, porque lee línea a línea. Ese caso no tiene test.
- **Impacto:** el sitio está fuera del camino del vehículo, no tiene credenciales y no es Python. Lo que se pierde es que el test cumpla lo que promete ("prohíbe toda llamada de red").
- **Corrección propuesta:** completar la lista, o mejor, invertirla: una lista positiva de orígenes de red permitidos en el `src` del sitio (ninguno, o solo los de las fuentes) y fallar ante cualquier URL absoluta o `fetch`/`import()` fuera de ella.

## Observaciones (Info, sin test)

- **I1.** `outbox_batch` usa `pending_rows(c, limit - len(marks))`. Con `limit` marcas `pending` el lote no lleva filas del journal. En operación normal las marcas se sincronizan solas y no es una inanición, pero conviene saberlo al corregir V6-0013-01/-02.
- **I2.** `mark_synced`, `hold` y `hold_corrupted` actúan por `event_id` sobre `outbox` y `outbox_marks` a la vez. Con un `event_id` compartido (V6-0013-01/-02) una acción sobre una fila toca la otra.
- **I3.** Una base v7 de un commit intermedio del PR, sin `outbox_marks`, no abre (`MigrationError`, la huella de la migración 7 cambió). Es fallo cerrado y solo afecta a bases locales de commits no publicados.
- **I4.** La exclusión de `apps/investor-site/src` en `test_src_trees_contain_only_inspected_files` es total: un `.pth`, `.so` o `.pyc` ahí no se reporta (M11). No es explotable porque ese directorio no es miembro del workspace de uv ni está en `sys.path`.
- **I5.** El sitio ya carga Google Fonts (`<link rel="preconnect">` y la hoja de estilos de `fonts.googleapis.com` en `Base.astro` y `DocLayout.astro`). El test no lo cuenta como llamada de red. Si eso cumple la decisión ("prohíbe llamadas de red") lo decide ian.

## Riesgos que quedan

- V6-0013-01 y -02 dejan la sincronización trabada con backoff máximo ante un conflicto que el diseño ya contempla (otra fuente con el `device_id` del edge) o ante un `event_id` reusado. Tienen que corregirse antes de fusionar.
- V6-0013-03 depende de que haya bases v6 con P0 en conflicto `event_id_reused`. Hace falta una decisión de ian (corregir o aceptar el riesgo).
- Ninguno de los hallazgos abre un camino a actuadores.

## Archivos

- `tests/adversarial/test_verif6_0013.py` (nuevo, sin commit)
- `docs/revisiones/PR-0013/verificador-6.md` (este informe)
