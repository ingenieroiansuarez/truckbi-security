# Informe del especificador, tercera pasada: Sprint 3, PR B (especificador-3)

Ajusté los tests a la fórmula de los conflictos y al nivel de un cierre derivado que fija SPRINT-03-PLAN §6.5 en 53a061c. Con esos cambios, `tests/spec` pasa entero: `3038 passed, 1 skipped in 180.32s`.

**Commit:** **`e7ebcb8`** `test(sprint-03): fórmula de ID de los derivados de un conflicto y nivel de un cierre derivado`.
- Está sobre `53a061c`, en la rama local `spec/sprint-03-b-3` del worktree `/tmp/claude-0/spec-s3b`, sin push.
- Toca 2 archivos: 62 líneas añadidas y 5 borradas.
- Del plan solo leí el párrafo de los derivados de §6.5 y la línea de `p0_conflict_marks` de §6.4. No leí la implementación.

## Cambios

**`tests/spec/test_projection_spec.py`**
- **Fórmula de ID:** el checker de derivados (`_check_derived`) ahora espera, para un paso que viene de un P0 en conflicto, el ID `uuid5(NS_DERIVED, f"{cause}:conflict:{mark_id}:{i}")`. En los demás pasos sigue esperando `uuid5(NS_DERIVED, f"{cause}:{i}")`.
- **Emparejado de marcas:** `_steps_with_causes` devuelve ahora `(paso, causa, mark_id)`. Cada `InputEvent` con `conflict=True` del orden de reducción se empareja con la primera marca de `p0_conflict_marks()` no usada que tenga el mismo `event_id`.
- **Nivel de un `incident.updated`:** si el paso no tiene ninguna transición de seguridad, el `security_state` tiene que ser el nivel de ese paso. Un cierre debe salir con RECOVERY o NORMAL, como ya se exigía.
- **Caso `event_id_reused` (S3B-17):** `test_panic_reusing_the_event_id_of_a_reduced_event_still_gets_its_derived` comprueba además que el `incident.created` del pánico lleva la marca en el ID, y pasa por el checker completo de derivados.
- **Docstring del módulo:** actualizado con la fórmula y con la regla del nivel.

**`tests/spec/test_store_projection_spec.py`**
- Test nuevo `test_conflict_mark_ids_are_distinct_and_stable`: dos marcas tienen `mark_id` distintos, y no cambian al reabrir el store.

Los dos tests que fallaban ahora pasan: `test_panic_in_conflict_live_opens_incident_and_degrades` y `test_r009_close_of_a_panic_writes_a_valid_incident_updated[panic_in_conflict]`.

## Comandos y resultados reales

No ejecuté mutación ni la suite de carga. Antes de cada `uv` ejecuté `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run ruff check tests/spec` | `All checks passed!` |
| `uv run ruff format --check tests/spec` | `38 files already formatted` |
| `uv run pytest -q tests/spec/test_projection_spec.py tests/spec/test_store_projection_spec.py` | `114 passed in 5.53s` |
| `uv run pytest -q tests/spec` sobre `e7ebcb8` | **`3038 passed, 1 skipped in 180.32s`** |

## Ambigüedad nueva

- **S3B-42 (ian):** no está claro si el `security_state` del cierre por R-009 debe ser RECOVERY o NORMAL.
  - "El nivel del vehículo en esa decisión" apunta a RECOVERY, porque el `IncidentUpdated` va antes de la transición RECOVERY→NORMAL.
  - "El nivel al que sale el vehículo" puede leerse como NORMAL.
  - Intenté fijar NORMAL y la implementación emite RECOVERY, así que el test vuelve a aceptar los dos valores, como permite el plan.
  - Si se quiere un valor exacto, el plan tiene que fijarlo.

Con S3B-40 resuelta, ya no queda ningún fallo pendiente de documentación.
