# Especificador 5 de PR-0013

- Fecha: 2026-12-03
- Rol: especificador independiente (no escribió el código de producción ni leyó su razonamiento).
- Requisito: decisión de ian del 2026-12-03 (`docs/revisiones/PR-0013.md`, línea 24): "ADV-0013-01/-54: se sincroniza el P0 en conflicto, con un `event_id` derivado si repite uno."
- Alcance: alinear con ese requisito los specs de `tests/spec/` que lo contradicen y agregar los que faltan. No se tocó `tests/adversarial`, `tests/unit`, `tests/invariants` ni código de producción. No hay commits.

## Propiedades que se fijan (salen del requisito)

1. Un P0 en conflicto (`panic.pressed`) entra al outbox. Un evento en conflicto que no es P0 (`door.opened`, `ignition.changed`) nunca entra.
2. Entra una sola vez, aunque se reentregue (antes y después de sincronizarse) y aunque se reabra el store.
3. Si su `event_id` no lo usa otra fila, sale con el suyo y con sus bytes sin cambios.
4. Si lo repite (con una fila del journal o del inbox, o con otro P0 en conflicto), sale con otro `event_id`: distinto del suyo, que no choca con ninguna fila, determinista (el mismo en otro store con la misma historia y al reabrir) y con el resto del evento igual.
5. El incidente y sus derivados citan exactamente ese `event_id` (`causation_id`, `source_event_ids`). Todo lo que cita un derivado del outbox también está en el outbox.
6. El P0 en conflicto sale antes que los derivados que lo citan.

Nombre de API tomado de la API pública del store (solo nombre y firma): `ConflictMark.cited_id`, el `event_id` con que el reducer y la nube citan el P0. No se fija la fórmula del ID derivado (`uuid5(NS_CONFLICT_SYNC, ...)` en PROTOCOLO §3.5). El requisito solo pide que sea derivado y determinista. Tampoco se fija que el P0 salga "antes que las filas del journal del mismo lote", que PROTOCOLO §3.5 sí dice: el requisito solo pide que salga antes que lo que lo cita.

## Cambios en specs existentes

### `tests/spec/test_outbox_spec.py`

- **Docstring de cabecera.**
  - Antes: "nunca por el inbox, duplicados ni conflictos".
  - Ahora: "nunca por el inbox, duplicados ni conflictos de eventos que no son P0; un P0 en conflicto también entra, una sola vez (decisión de ian ...), con su `event_id` si no lo usa otra fila y si no con otro, determinista y que no choca con ninguna fila".
  - También se agregó `ConflictMark.cited_id` a la lista de API esperada.
- **`test_migration_7_from_a_version_5_store`** (fallaba):
  - Aserción vieja: `_ids(migrated.outbox_batch()) == [ids del journal]` y `_state == (3, 0, 0, 0)`. El docstring decía "los conflictos nunca entran al outbox".
  - Aserción nueva:
    - Las marcas P0 son los dos `panic.pressed` (e001, e004).
    - El lote tiene 5 ids distintos: las 3 filas del journal, en el orden del journal, y los dos pánicos.
    - Cada pánico sale con su propio `event_id` (`cited_id == event.event_id`) y `parse_event(item.raw) == mark.event`.
    - El `door.opened` en conflicto (e005, no es P0) no está.
    - `_state == (5, 0, 0, 0)`.
  - No se relajó ninguna otra aserción (`schema_version == 7`, secuencias `[0, 1, 2]`).
- **`test_duplicates_and_conflicts_never_create_outbox_entries`**, renombrado a `test_duplicates_and_non_p0_conflicts_never_create_outbox_entries`.
  - Se le agregó un docstring: los dos conflictos que usa (`ignition.changed` con la secuencia reusada, `door.opened` con el `event_id` reusado) no son P0.
  - Las aserciones no cambian.

### `tests/spec/test_projection_spec.py`

- **Docstring de cabecera.** Para un P0 en conflicto, `cause` (que entra en `causation_id` y en `uuid5(NS_DERIVED, f"{cause}:conflict:{mark_id}:{i}")`) es `ConflictMark.cited_id`, y el P0 sale por el outbox antes que los derivados que lo citan.
- **Helper `_steps_with_causes`.**
  - Antes: la causa de un paso en conflicto era `event.event_id` del `InputEvent`, y la marca se emparejaba solo por `m.event.event_id`.
  - Ahora: la causa es `mark.cited_id`. La marca se empareja si el `event_id` del `InputEvent` es el del evento o el `cited_id`, porque el requisito no fija con cuál de los dos lo entrega `reduction_stream`.
  - `_check_derived` sigue exigiendo lo mismo con esa causa: el ID del derivado, `causation_id == cause`, payload exacto y derivados ni de más ni de menos.
- **`test_panic_reusing_the_event_id_of_a_reduced_event_still_gets_its_derived` (S3B-17)** (fallaba):
  - Aserción vieja: `created.event_id in {uuid5(ns, f"{door.event_id}:conflict:{mark.mark_id}:{i}") for i in range(8)}`.
  - Aserciones nuevas:
    - `mark.cited_id != door.event_id`.
    - `created.causation_id == cited_id`.
    - `source_event_ids == [str(cited_id)]`.
    - `created.event_id in {uuid5(ns, f"{cited_id}:conflict:{mark.mark_id}:{i}") for i in range(8)}`.
  - Se mantienen `INCIDENT`, los tipos `["panic", "unauthorized_entry"]`, la unicidad de IDs y `_check_derived`.

### `tests/spec/test_projection_properties_spec.py`

- **`_check_inv03`.** Las entradas válidas de un P0 en conflicto eran `m.event.event_id`; ahora son `m.cited_id`, porque el requisito dice que los derivados citan el P0 con el id con que sale.
  - En esa propiedad solo hay conflictos `sequence_reused`, donde los dos ids coinciden, así que nada se debilita.
  - El docstring se actualizó.

Otros specs revisados que no contradicen el requisito y quedan igual:

- `test_store_projection_spec.py::test_has_event_is_false_for_a_conflict`: el P0 sigue fuera del journal y del inbox.
- `test_projection_hardening_spec.py`: sus conflictos son `sequence_reused` y lo que fijan sigue siendo cierto. ADV-0011-57 no fija cómo se cita el pánico.
- `test_projection_spec.py::test_panic_in_conflict_live_opens_incident_and_degrades` y `test_stream_places_each_conflict_mark_after_its_row`: son `sequence_reused`, donde `cited_id == event_id`.

## Specs nuevos

En `tests/spec/test_outbox_spec.py`, sección "P0 en conflicto":

1. **`test_p0_in_conflict_enters_the_outbox_once_with_its_own_event_id`** (propiedades 1, 2 y 3). Pánico con la secuencia reusada:
   - Entra con su `event_id` y sus bytes; `pending == 2`.
   - Una reentrega no agrega nada.
   - `mark_synced` lo saca del lote; una reentrega después de sincronizar no lo vuelve a `pending`.
   - Al reabrir el store, el estado se conserva.
2. **`test_p0_in_conflict_reusing_an_event_id_goes_out_with_a_derived_one[journal|inbox]`** (propiedades 2 y 4). Pánico que reusa el `event_id` de un `ignition.changed` que está en el journal o todavía en el inbox:
   - Sale con `cited_id` distinto del suyo, que no está en el journal y que `has_event` no conoce.
   - Es el único id nuevo del lote y el resto del evento (sin `event_id`) es igual.
   - Una reentrega no agrega nada y `mark_synced(cited_id)` lo saca del lote.
   - El mismo `cited_id` aparece al reabrir y en otro store con la misma historia.
3. **`test_two_p0_in_conflict_reusing_the_same_event_id_get_distinct_ids`** (propiedad 4). Dos pánicos distintos que reusan el mismo `event_id`: salen los dos, con ids distintos entre sí y distintos del reusado, sin repetidos en el lote.

En `tests/spec/test_projection_spec.py`:

4. **`test_panic_in_conflict_leaves_through_the_outbox_before_what_cites_it[sequence_reused|event_id_reused]`** (propiedades 2, 3, 4, 5 y 6). Con `LiveProjection` y `catch_up`:
   - El pánico está una sola vez en el outbox con `cited_id` (el suyo en `sequence_reused`, otro en `event_id_reused`).
   - El `incident.created` de pánico tiene `source_event_ids == [cited_id]`.
   - Cada derivado que cita `cited_id` sale después del pánico.
   - Todo id citado por un derivado del outbox (`causation_id`, `cause_event_ids`, `source_event_ids`, `action_event_id`) está en el outbox.
   - Una reentrega del pánico no agrega entradas.
   - Cierra con `_check_derived`.

Cada spec nuevo tiene un docstring con el requisito que fija.

## Comandos y resultados reales

- Antes de los cambios: `uv run pytest -q -p no:randomly tests/spec` dio **2 failed, 3397 passed, 1 skipped** (los dos specs indicados).
- Después de los cambios:
  - `uv run pytest -q -p no:randomly tests/spec` dio **3405 passed, 1 skipped** en 176,69 s. Es 3397 + 2 corregidos + 6 nuevos (contando parámetros). No hay `xfail`.
  - `uv run ruff check tests/spec/`: sin errores. `uv run ruff format --check tests/spec`: 45 archivos ya formateados.
  - `uv run mypy` sobre los tres archivos tocados: queda 1 error, `test_outbox_spec.py`, `Need type annotation for "clock"` en `test_store_emitted_flood_summary_also_enters_the_outbox`. Es preexistente: esa línea no se tocó. Los errores de tipos que introduje se corrigieron.
- Solo como información: los tres tests adversariales objetivo (`test_adv_0013_01_conflict_panic_incident_reaches_the_cloud`, `test_panic_incident_in_conflict_reaches_the_cloud` y `test_panic_in_conflict_is_traceable_in_the_cloud`) pasan con el código actual.

## Discrepancias

Ninguna contra el código: todos los specs nuevos y corregidos pasan, y no hizo falta marcar ninguno `xfail`.

Observaciones para el verificador y para ian:

- El requisito no fija la fórmula del `event_id` derivado del P0 ni la de los IDs de sus derivados. Los specs fijan que los derivados usan `cited_id` como `cause` en la fórmula de §6.5 (SPRINT-03-PLAN), por coherencia con `causation_id = cause`. SPRINT-03-PLAN §6.5 todavía no dice que `cause` sea `cited_id` en un P0 en conflicto `event_id_reused`: conviene actualizarlo (el autor o quien corresponda; este especificador no toca la documentación de diseño).
- El nombre `ConflictMark.cited_id` lo tomé de la API pública; el requisito no lo nombra.
- No fijé el residual que describe PROTOCOLO §3.5: un evento posterior de la fuente con el mismo `event_id` con que ya salió un P0 en conflicto queda `held_invalid` en la nube. El requisito no habla de ese caso.
