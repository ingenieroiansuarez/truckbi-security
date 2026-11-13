# Verificación independiente: PR-0005, ADV-0005-60 y N-01

Los dos hallazgos quedan VERIFICADOS. No encontré hallazgos nuevos.

## Entorno
- Hice `git fetch`. El commit de `origin/feat/sprint-02-retention-budget` es `6554aec`, el pedido.
- Trabajé en un worktree aparte, separado (detached), en el scratchpad. Al terminar lo quité con `git worktree remove` y `prune`.
- No modifiqué `/home/claude/truckbi-security`: `git status` está limpio. No hice push.
- Usé `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS` y después `uv sync`.

## Suite sin mutante
`uv run pytest -q -p no:randomly tests/unit tests/spec` da **2735 passed, 1 skipped** en 84,16 s.
- El salto es `tests/spec/test_retention_policy_spec.py:203` (`total_bytes=None` es válido). Ya estaba y es legítimo.

Corrí además otros controles:
- `uv run pytest -q -p no:randomly tests/adversarial` da **1 failed, 111 passed**. El único fallo es `test_adv0005_51_forged_compaction_hides_a_panic_without_trace`: ADV-0005-51 sigue abierto a propósito y espera la decisión de ian.
- `ruff check` pasa. `ruff format --check` dice "5 files already formatted".
- `uv run mypy`, con la configuración de CI, da "Success: no issues found in 20 source files".

## ADV-0005-60: VERIFICADO
- **Docstring de `packages/adapters/src/guardian_adapters/_retention.py` (líneas 14-18).** Ya no habla de lápidas.
  - Dice que la fila del latido se borra, que queda un tramo en `journal_gaps` con la cadena al final y un rango por dispositivo en `compacted_ranges`, y que el conteo va a `heartbeat_summaries`.
  - Menciona el residual de ADV-0005-51 y R23.
  - Lo comparé con el código de `compact()`, `_record_gap()` (`DELETE FROM journal … RETURNING chain`) y `_mark_compacted()`: coincide.
- **ADR-0014 §10 (`docs/arquitectura/adr/0014-journal-sqlite.md:24`).** Ahora tiene un "**Residual (ADV-0005-51, R23)**" explícito:
  - sin clave, se puede borrar cualquier fila metiéndola en un tramo forjado, y la marca no lo ve;
  - "detecta un `DELETE`" vale solo para filas fuera de un tramo;
  - la garantía llega con el MAC del Sprint 7, y el diseño lo decide ian.
  - Esto cubre lo que faltaba según `verificador-1.md`.
- **Búsqueda en el repo.** Busqué `lápida`, `lapida`, `tombstone`, `conserva su huella`, `pierde los bytes`, `raw = X''` y `columna compacted` en todo lo vigente, fuera de `docs/revisiones`, los `.py.txt` y `.venv`.
  - Las únicas apariciones están en tests adversariales y son históricas, rotuladas como tales:
    - `tests/adversarial/test_adv_0005_cde.py:233`, `_hide_panic_as_tombstone`, con el comentario "Diseño de lápidas (commits c88b6e0 y 8c70c1c)";
    - `tests/adversarial/test_adv_0005_ab.py:497`, el nombre del test ADV-0005-09.
  - `docs/sprints/SPRINT-02-PLAN.md:135` menciona la lápida, pero tachada y marcada "Reemplazado en §5.5".
  - ADR-0014 §11, ADR-0012, SPRINT-02-PLAN §5.5 y R23 en `REGISTRO_RIESGOS.md` describen los tramos.
- **Observación menor, no es hallazgo.** `SPRINT-02-PLAN.md:234` (§5.4) todavía dice "`next_sequence`, la cadena y la marca de agua no cambian". No habla de lápidas, y §5.5 aclara que "siguen valiendo". Es redacción heredada; si se quiere, se puede alinear con §5.5.

## N-01: VERIFICADO
- **El test nuevo.** El commit agrega `tests/unit/adapters/test_sqlite_store_retention.py::test_forged_summaries_of_many_devices_share_one_counter`.
  - Envía tres resúmenes forjados con `device_id` distintos.
  - Exige `CONFLICT` en cada uno y exactamente `[("forged_summary", "*", 3)]` en `anomaly_overflow`.
- **El mutante.** Cambié `(_FORGED_SUMMARY, _ANY_DEVICE)` por `(_FORGED_SUMMARY, event.device_id)` en `sqlite_store.py:988` y corrí `uv run pytest -q -p no:randomly tests/unit tests/spec`.
  - Resultado: **1 failed, 2734 passed, 1 skipped**.
  - Falla el test nuevo, con `AssertionError: assert [('forged_sum...evice-02', 1)] == [('forged_summary', '*', 3)]`.
  - El mutante muere en la selección que corre mutmut (`pytest_add_cli_args_test_selection = ["tests/unit", "tests/spec"]` en `pyproject.toml`).
  - El test también mataría un cambio del literal `_ANY_DEVICE = "*"`, porque compara `"*"` exactamente.
- **Restauración.** Volví el archivo con `git checkout`. `git status` quedó limpio.
- **Ningún test se debilitó.** Entre `f465a67` y `6554aec`, el único cambio en `tests/` son 23 líneas agregadas en ese archivo, sin borrados. Tampoco aparecieron `skip` ni `xfail`.

## Riesgos que quedan
- ADV-0005-51 sigue abierto y espera la decisión de ian.
- No corrí mutmut completo: maté el mutante de N-01 a mano, con la reproducción indicada.
