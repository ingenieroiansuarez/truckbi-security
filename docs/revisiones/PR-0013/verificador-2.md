## Informe del verificador 2 del PR #13

**Rama y commit:** trabajé en `worktree-agent-a1262c1fa3cb3953c`. Al empezar, 06d78c0 no era ancestro de HEAD (la rama estaba en d1630dd), así que hice `git merge --no-edit 06d78c0`, que fue fast-forward. 06d78c0 es la punta de `feat/sprint-04-outbox-sync`.

- **Commit:** `66dcff4`, "test(adversarial): verificador 2 del PR #13", con las dos líneas de atribución pedidas. Sin push.
- **Archivo nuevo:** `/home/claude/truckbi-security/.claude/worktrees/agent-a1262c1fa3cb3953c/tests/adversarial/test_verif2_0013.py`.
- No cambié código de producción ni otros tests. Borré los archivos de sondeo temporales antes del commit.

### Integridad de los tests originales
Comparé con `diff` los tres `*.original.py.txt` contra sus `.py`. La única diferencia es que se quitaron los bloques `@pytest.mark.xfail(...)`:
- en `abdf`: ADV-02, -04 y -05;
- en `ceg`: -51, -52 (los dos), -53, -55, -56, -57 y -58;
- en `test_verif_0013`: V-01, V-02 y V-03.

Ninguna aserción cambió. El spec `test_a_tampered_journal_row_is_journal_corrupted` sigue intacto y pasa.

### Veredicto por hallazgo

| Hallazgo | Veredicto | Evidencia |
|---|---|---|
| ADV-0013-02 | **VERIFICADO** | El test original pasa. Probé 8 variantes con la nube mock real anunciando 1.2 y después 1.3 tras `release_version`: (a) un derivado `security.state_changed` a ALERT; (b) uno a SUSPICIOUS, que ahora también resuelve sus causas; (c) un incidente con dos fuentes, una retenida por versión y otra no; (d) un incidente más un cambio de estado que citan la misma fuente retenida. Cada una con `batch_limit` 1 (fuente y derivado en lotes distintos) y 500 (mismo lote). En todas: con 1.2 la fuente queda `held_version` y el derivado `pending`; con 1.3 todo queda `synced` y `held_invalid=0`. |
| ADV-0013-03 (parcial) | **Riesgo de bloqueo cerrado; queda un residual nuevo (V2-0013-01). El test sigue xfail.** | Con `--runxfail` el test adversarial falla así: `assert UUID(...0063) in set()`. Pide que la misma llamada devuelva el resto, y eso contradice el spec, que pasa. Declararlo inválido lo decide ian. Probé 6 formas de dañar una fila, con y sin `held_version`, a través de `SyncClient`: NUL en medio, cuerpo vacío, BOM, anidación de 200 000 niveles con su huella recalculada, JSON válido con 5000 niveles y huella recalculada, y basura no UTF‑8 con huella válida. En los 12 casos ninguna excepción llega a quien llama, la fila queda `held_invalid` y el pánico llega a la nube. El residual es que cada fila retenida dispara el backoff exponencial (ver V2-0013-01). |
| V-0013-01 | **VERIFICADO** | Los 2 casos del test pasan. Las 6 variantes de arriba con `held_version` presente tampoco rompen `_SQL_PENDING` ni `_SQL_WAITS_FOR_VERSION`, gracias al `CASE WHEN json_valid`. Que `SyncClient` capture `StoreError` no debilita ningún spec: los unitarios y specs del PR pasan. |
| V-0013-02 | **VERIFICADO** | Los 3 casos pasan: R-003 y R-006 con causas inexistentes o de otro vehículo dan `missing_source`. Comprobé que la regla nueva no rechaza lo que emite un edge correcto (ver la sección de escenarios). |
| V-0013-03 | **VERIFICADO para lo que dice el test** | Los 3 casos pasan. INCIDENT→NORMAL, INCIDENT→SUSPICIOUS e INCIDENT→ALERT los rechaza el contrato (`contract`). La misma regla sigue abierta por otra vía (ver V2-0013-02). |

### Hallazgos nuevos (en `test_verif2_0013.py`, todos `xfail(strict=True)`)

**V2-0013-01 (Media): variante residual de ADV-0013-03.**
- **Qué pasa:** `SyncClient.run_once` trata el `StoreError` de una fila retenida como una falla de la nube y llama a `_backoff()`, que incrementa `_failures`. `outbox_batch` retiene una sola fila dañada por llamada. Con k filas dañadas delante de un `panic.pressed`, el pánico sale tras k esperas exponenciales.
- **Medido en tiempo virtual con `Random(1)`:** k=1 → 0,1 s; k=5 → 15 s; k=10 → 210 s; k=20 → 4986 s (unos 83 minutos).
- **Cómo pasa:** un daño de disco que alcance una o más páginas de SQLite deja varias filas seguidas dañadas.
- **Por qué es un problema:** PROTOCOLO §3.5 dice que "el resto sigue en el próximo intento", y la fila ya quedó retenida, así que no hay nada que esperar de la nube.
- **Test:** `test_v2_0013_01_damaged_rows_do_not_delay_a_later_panic_by_backoff`. Falla con `assert 4985.74336 <= 900.0`.
- **Corrección posible:** reintentar enseguida tras retener una fila sin contar la falla, o retener todas las filas dañadas del lote en una sola llamada.

**V2-0013-02 (Media): variante de V-0013-03, ADR-0010 regla 5 e INV-06.**
- **Qué pasa:** la corrección dice que "salir de ALERT, INCIDENT o RECOVERY solo lo hace la acción del operador", pero solo bloquea los destinos RECOVERY y NORMAL. La nube acepta:
  - un `security.state_changed` ALERT→SUSPICIOUS (R-006), que está prohibido en `SECURITY_TRANSITIONS` y que el schema no cubre: el schema solo restringe la salida de INCIDENT;
  - un `incident.updated` con `security_state: SUSPICIOUS`, tanto en `status: open` como en `acknowledged`.
- **Test:** `test_v2_0013_02_leaving_alert_or_incident_downwards_without_operator_is_rejected`, 3 casos. Fallan con `assert 'accepted' == 'rejected'`.

**Observaciones sin test (Info):**
- **`rule_id` no se valida contra la transición:** la nube acepta NORMAL→SUSPICIOUS con R-001, ALERT→SUSPICIOUS con R-003 y NORMAL→NORMAL.
- **`from_state` se puede falsificar:** la nube no guarda el estado de cada vehículo, así que un SUSPICIOUS→NORMAL declarado mientras la nube vio INCIDENT se acepta. Solo lo aprovecha un edge comprometido, y es una decisión de diseño.
- **Cadena de derivados:** si un derivado citara a otro derivado que espera una fuente `held_version`, quedaría `held_invalid`, porque `_SQL_WAITS_FOR_VERSION` mira un solo nivel. No lo produce un edge correcto: el reducer solo cita eventos de entrada.
- **El arnés del E2E puede dar un falso fallo:** `test_sync_e2e.py` vuelve a ingerir el journal en un store nuevo, que reaplica el control de inundación y descarta el agregado. Con una ráfaga de 200 `tamper.detected` ese arnés da un `missing_source` falso. Sincronizando la base real que deja `run_scenario` todo llega bien. Hoy ningún escenario dispara este caso.

### Efecto de las reglas nuevas de la nube sobre un edge correcto
Sincronicé contra la nube mock la base real que deja `run_scenario(data_dir=...)` en estos casos:
- los 11 escenarios de `scenarios/`;
- 3 escenarios hechos a mano: R-003 y luego R-006 por un `tamper.detected`; R-003 y luego R-006 por tres `identity.failed`; y una inundación de 200 tamper que pasa por R-003, R-004 y 20 `incident.updated` que citan el agregado.

En todos quedó `held_invalid=0`, `held_version=0` y `pending=0`. Las reglas nuevas no rechazan nada que emita un edge correcto. La excepción conocida es lo que exige al operador (R-007), que el autor deja para el PR C.

### Comandos y salida real
Corrí todo con `unset UV_NATIVE_TLS; export UV_SYSTEM_CERTS=1`.
- `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_adv_0013_abdf.py tests/adversarial/test_adv_0013_ceg.py tests/adversarial/test_verif_0013.py` → `24 passed, 5 xfailed`. Los xfail son ADV-01, -03, -06 y los dos de -54.
- Lo mismo más `test_verif2_0013.py` → `24 passed, 9 xfailed`. Con `--runxfail` sobre mi archivo → `4 failed`, por las razones citadas arriba.
- `--runxfail` sobre ADV-03 más el spec → `1 failed, 1 passed`.
- Unitarios y specs del PR (`tests/unit/adapters`, `tests/unit/edge`, `tests/unit/mock_cloud` y los specs `test_outbox`, `test_mock_cloud`, `test_sync_client`, `test_cloud_transport` y `test_cloud_properties`) → `960 passed in 57.44s`.
- `tests/e2e/test_sync_e2e.py tests/integration/test_sync_integration.py tests/security/test_cloud_abuse.py` → `21 passed`.
- `tests/adversarial tests/security tests/invariants tests/e2e tests/integration` → `4 failed, 522 passed, 25 xfailed in 389.93s`.
  - 3 de los fallos son los de INV-01 en `test_inv01_no_actuation.py`, ya conocidos: ADV-0013-50, pendiente de ian.
  - El cuarto es `test_verif_0011.py::test_verif_0011_58_memory_is_flat_once_the_bounded_caches_are_warm`. Es intermitente y no tiene que ver con este PR. Solo, falló una vez (`(177465 - 168476) < 0.05 * 168476`, un 5,3 % frente a un tope del 5 %) y pasó la siguiente.
- `uv run ruff check .` → `All checks passed!`. `uv run ruff format --check .` → `338 files already formatted`.
- **Lo que no corrí:** la suite completa de una vez, cobertura, mutación ni carga.

### Lo que queda pendiente
Este informe tiene que guardarse literal en `docs/revisiones/PR-0013/verificador-2.md` y consolidarse en `PR-0013.md`. Mientras tanto:
- ADV-0013-02, V-0013-01, V-0013-02 y V-0013-03 pasan a VERIFICADO.
- ADV-0013-03 tiene el bloqueo cerrado, pero el residual V2-0013-01 sigue abierto y su test depende de la decisión de ian.
- V2-0013-01 y V2-0013-02 quedan abiertos, los dos de severidad Media.