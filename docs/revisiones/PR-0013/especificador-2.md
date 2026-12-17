# Especificador 2 del PR A del Sprint 4: specs de la migración 6

Informe literal, sin editar.

Los cuatro tests ya pasan: el comando dio **65 passed in 2.81s** y lo que comprobaban de la migración 6 se sigue comprobando. Hice el commit `d9e0e4f` (`test(spec): la proyección del store sigue comprobando la migración 6 con la 7`), que termina con las dos líneas pedidas.

**Dónde está el commit.** Mi worktree empezaba en `d1630dd` (main), que aún no tiene la migración 7. Moví su rama (`worktree-agent-aa846f08aefd320f1`) a `e3e798c`, el HEAD de `feat/sprint-04-outbox-sync`, y el commit va encima de ese. No está en `feat/sprint-04-outbox-sync`; hay que llevarlo con `git cherry-pick d9e0e4f`. Ruta de trabajo: `/home/claude/truckbi-security/.claude/worktrees/agent-aa846f08aefd320f1`. No hice push.

Solo toqué `/home/claude/truckbi-security/.claude/worktrees/agent-aa846f08aefd320f1/tests/spec/test_store_projection_spec.py`. `ruff check` y `ruff format --check` pasan.

**Cambios en cada test.** La versión exacta del esquema (7) y la migración del outbox ya las fija `tests/spec/test_outbox_spec.py` (`test_latest_version_is_7_with_the_outbox_migration` y `test_new_store_is_at_version_7_with_an_empty_outbox`). Por eso aquí no la repito: comparo con `LATEST_VERSION` y dejo las comprobaciones propias de la migración 6. Añadí un comentario con la fuente (SPRINT-04-PLAN §4.2 y ADR-0014: ninguna migración aplicada se reescribe).

1. `test_latest_version_is_6_with_migration_6` se llama ahora `test_migration_6_adds_the_conflict_positions`.
   - Sigue exigiendo que `MIGRATIONS[5].version == 6`.
   - Antes solo pedía `after_position` en su SQL; ahora pide también `after_arrival` y `reduce_after`. El docstring del módulo (§6.4) dice que la migración 6 crea las tres columnas, así que el test queda más estricto.
   - `LATEST_VERSION == 6` pasa a `LATEST_VERSION > 6`.
2. `test_new_store_is_at_version_6` se llama ahora `test_new_store_is_at_the_latest_version`: `schema_version() == LATEST_VERSION` y sigue `p0_conflict_marks() == ()`.
3. `test_migration_6_marks_old_conflicts_after_the_last_position`: solo cambia `schema_version() == 6` por `== LATEST_VERSION`. Las comprobaciones de las marcas viejas no cambian (`after_position`, `reduce_after`, orden e igualdad con `p0_conflicts()`). La base v5 ahora pasa por las migraciones 6 y 7, y lo de la 6 se sigue verificando igual.
4. `test_migration_6_keeps_data_and_new_conflicts_get_their_position`: el mismo cambio en la reapertura; el resto queda igual.

**Ambigüedades:**
- **S4A-32:** pediste comprobar que la migración 7 existe "con su nombre", pero SPRINT-04-PLAN §4.2 no da el nombre de la migración. No lo comprobé, para no fijarlo desde la implementación. Si ian decide un nombre, se puede añadir a `test_outbox_spec.py`.
- **S4A-33:** en `test_migration_6_adds_the_conflict_positions` puse `LATEST_VERSION > 6` y no `== 7`, porque el valor exacto ya lo fija `test_outbox_spec.py`. Así este archivo no vuelve a romperse con una migración 8. La contrapartida es que la versión exacta queda en un solo test.
