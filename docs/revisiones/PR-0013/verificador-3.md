## Informe del verificador 3 del PR #13

Las dos correcciones resuelven los casos que se pidió verificar. Encontré 3 hallazgos nuevos: uno Media y dos Baja. Uno de los Baja lo introdujo la propia corrección de V2-0013-01. Están en `tests/adversarial/test_verif3_0013.py`, marcados `xfail(strict=True)`.

**Rama y commit:** trabajé en `worktree-agent-a470e9a3a195e5306`. Al empezar, ab07c71 no era ancestro de HEAD (la rama estaba en d1630dd), así que hice `git merge --no-edit ab07c71`, que fue fast-forward.
- **Commit:** `10bc247`, "test(adversarial): verificador 3 del PR #13", con las dos líneas de atribución. Sin push.
- **Archivo nuevo:** `/home/claude/truckbi-security/.claude/worktrees/agent-a470e9a3a195e5306/tests/adversarial/test_verif3_0013.py`.
- No cambié código de producción ni otros tests. Borré los archivos de sondeo temporales antes del commit.

### Integridad del test original
`diff` entre `test_verif2_0013.original.py.txt` y `test_verif2_0013.py`: la única diferencia es que se quitaron los dos bloques `@pytest.mark.xfail(...)`. Ninguna aserción cambió. En ab07c71, `tests/unit/edge/test_sync.py` solo suma un test (`test_another_store_error_backs_off_and_counts_as_a_failure`); no se quitó ni se debilitó nada. El spec `test_a_tampered_journal_row_is_journal_corrupted` (`tests/spec/test_outbox_spec.py`) sigue pasando.

### Veredicto por hallazgo

| Hallazgo | Veredicto | Evidencia |
|---|---|---|
| V2-0013-01 | **VERIFICADO, para lo que pide el hallazgo.** Queda el residual V3-0013-02. | El test pasa. Probé variantes con `SyncClient` real, `Random(1)` y tiempo virtual, hasta que sale un `panic.pressed` que está detrás:<br>• 1200 filas dañadas con `batch_limit` 500: 4 intentos, 1,7 s.<br>• 1200 filas alternando dañadas y válidas: 12 intentos, 4,5 s, `held_invalid=600` y `pending=0`.<br>• 60 filas dañadas con `batch_limit` 1: 29 s.<br>Las filas dañadas con `held_version` presente ya las cubría el verificador 2. El cambio de `_SQL_PENDING` no les afecta.<br>Fallas al escribir la retención:<br>• `SQLITE_FULL` o `SQLITE_IOERR` van por `StoreError` y hacen backoff exponencial (correcto).<br>• `SQLITE_CORRUPT` se traduce a `JournalCorrupted`, entra en bucle de 1 s o menos sin retener nada y sin contar la falla: es V3-0013-02. |
| V2-0013-02 | **VERIFICADO.** Queda la variante V3-0013-01. | Pasan los 3 casos del test. ALERT/INCIDENT/RECOVERY → SUSPICIOUS y un incidente con `security_state` SUSPICIOUS dan `close_not_supported`. RECOVERY→ALERT, que el reducer permite, se sigue aceptando.<br>Efecto sobre un edge correcto: `tests/e2e/test_sync_e2e.py` sincroniza los 11 escenarios de `scenarios/` contra la nube mock y exige `pending=held_invalid=held_version=0`. Pasa. |

### Hallazgos nuevos

**V3-0013-01 (Media): variante de V2-0013-02, ADR-0010 regla 5.**
- **Qué pasa:** la regla nueva exige que un incidente declare ALERT o INCIDENT, pero no compara con el incidente que ya existe. La nube acepta tres cosas sobre un incidente de pánico `critical`/`INCIDENT`:
  - un `incident.updated` del mismo `incident_id` con `security_state: ALERT`;
  - uno con `severity: low`;
  - un `incident.created` que reusa el `incident_id` con otra clase, `low` y `ALERT`.
- **Por qué un edge correcto no lo emite:** el reducer nunca cambia `kind`, `severity` ni `security_state` de un incidente abierto. `_add_source` solo suma fuentes, R-007/R-008/R-010 solo cambian `status`, y `_new_incident_id` nunca reusa un id.
- **Test:** `test_v3_0013_01_an_incident_is_not_lowered_without_operator`, 3 casos. Fallan con `assert 'accepted' == 'rejected'`.
- **Decisión para ian:** puede considerarse de la misma familia que la observación Info del verificador 2 ("la nube no guarda el estado"). La diferencia es que aquí la nube ya tiene guardado el `incident.created`.

**V3-0013-02 (Baja): regresión introducida por la corrección de V2-0013-01.**
- **Qué pasa:** `SyncClient` trata todo `JournalCorrupted` como "las filas dañadas ya quedaron retenidas". Pero `_translate` también convierte `SQLITE_CORRUPT` (una página dañada, no una fila) en `JournalCorrupted`. En ese caso no se retuvo nada y el cliente reintenta cada `base_backoff_s` o menos para siempre, sin contar la falla. Antes de ab07c71 este caso iba por el backoff de V-0013-01.
- **Reproducción real:** dañé 16 bytes de la página raíz de `outbox_by_state` con el store abierto. Los 30 intentos esperaron como mucho 0,945 s y `_failures` quedó en 0.
- **Test:** `test_v3_0013_02_a_damaged_page_with_nothing_held_still_backs_off`. Falla con `assert 0.945271 > 1.0`.

**V3-0013-03 (Baja): variante de ADV-0013-03.**
- **Qué pasa:** si `journal.raw` de una fila deja de ser BLOB (daño en la cabecera del registro), `pending_rows` hace `bytes(str)`. El `TypeError` sale de `outbox_batch` y de `run_once` en cada llamada, la fila nunca queda retenida y el pánico de detrás no sale. Con un `raw` NULL sería también `TypeError`; con un INTEGER enorme intentaría reservar memoria gigante (no lo ejecuté).
- **Alcance:** `integrity_check` lo detecta ("non-BLOB value in journal.raw"), pero solo al abrir. Tras reiniciar, el store no abre (`JournalCorrupted`).
- **Test:** `test_v3_0013_03_a_row_whose_raw_is_not_a_blob_is_held_and_does_not_escape`. Simula el daño quitando `STRICT` con `writable_schema` y está marcado con `raises=TypeError`. Falla con `TypeError: string argument without an encoding`.

**Observación sin test (Info):** tras retener filas dañadas, el cliente espera hasta `base_backoff_s` por cada ventana de `batch_limit` filas. Con `batch_limit=1` y 2000 filas dañadas, el pánico sale a los 1004,6 s, más que `max_backoff_s` (900 s). Con el límite por defecto (500) hace falta del orden de un millón de filas dañadas para llegar ahí.

### Comandos y salida real
Corrí todo con `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif2_0013.py tests/adversarial/test_verif_0013.py tests/adversarial/test_adv_0013_abdf.py tests/adversarial/test_adv_0013_ceg.py` → `28 passed, 5 xfailed`. Los xfail son ADV-01, -03, -06 y los dos de -54. Los 4 de `test_verif2_0013.py` dan PASSED.
- `tests/adversarial/test_verif3_0013.py` → `5 xfailed`. Con `--runxfail` → 5 fallos, por las razones citadas arriba.
- Unitarios, specs, E2E, integración y seguridad del PR (`tests/unit/adapters`, `tests/unit/edge`, `tests/unit/mock_cloud`, los specs `test_outbox`, `test_mock_cloud`, `test_sync_client`, `test_cloud_transport` y `test_cloud_properties`, `tests/e2e/test_sync_e2e.py`, `tests/integration/test_sync_integration.py`, `tests/security/test_cloud_abuse.py`) → `982 passed in 67.77s`.
- `tests/adversarial` completo → `289 passed, 26 xfailed in 299.44s`.
- `tests/invariants tests/security` → `3 failed, 189 passed`. Los 3 son los de INV-01 en `test_inv01_no_actuation.py`, ya conocidos: ADV-0013-50, pendiente de ian.
- `uv run ruff check .` → `All checks passed!`. `uv run ruff format --check .` → `340 files already formatted`.
- **Lo que no corrí:** la suite completa de una vez, cobertura, mutación ni carga. mypy no cubre `tests/` según su configuración.

### Lo que queda pendiente
Este informe tiene que guardarse literal en `docs/revisiones/PR-0013/verificador-3.md` y consolidarse en `PR-0013.md`. Hay que copiar el test sin cambios a `test_verif3_0013.original.py.txt`. Mientras tanto:
- V2-0013-01 y V2-0013-02 pasan a VERIFICADO.
- V3-0013-01 (Media), V3-0013-02 (Baja) y V3-0013-03 (Baja) quedan abiertos.