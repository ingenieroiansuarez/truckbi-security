## Informe del verificador 4 del PR #13

Las tres correcciones resuelven lo que piden sus hallazgos. Encontré 2 hallazgos nuevos, los dos Baja. V4-0013-01 lo introdujo la corrección de V3-0013-01: antes no había ese camino. Los dos están en `tests/adversarial/test_verif4_0013.py`, marcados `xfail(strict=True)`.

**Rama y commit:** trabajé en `worktree-agent-a2cadcebb8074aa24`. Al empezar, 20f02d3 no era ancestro de HEAD (la rama estaba en d1630dd), así que hice `git merge --no-edit 20f02d3`, que fue fast-forward.
- **Commit:** `933e09d`, "test(adversarial): verificador 4 del PR #13", con las dos líneas de atribución. Sin push.
- **Archivo nuevo:** `/home/claude/truckbi-security/.claude/worktrees/agent-a2cadcebb8074aa24/tests/adversarial/test_verif4_0013.py`.
- No cambié código de producción ni otros tests. Los scripts de sondeo están en el scratchpad, fuera del repo.

### Integridad del test original
- `diff test_verif3_0013.original.py.txt test_verif3_0013.py`: la única diferencia es que se quitaron los 3 bloques `@pytest.mark.xfail(...)`. Ninguna aserción cambió.
- Con los 5 archivos de producción de 81bbead restaurados un momento, los 5 tests de `test_verif3_0013.py` vuelven a fallar por las razones originales:
  - V3-0013-01: los 3 casos dan `accepted` donde se espera `rejected`.
  - V3-0013-02: `0.945… > 1.0` es falso.
  - V3-0013-03: `TypeError`.
- Luego restauré HEAD.
- En 20f02d3, `tests/unit/edge/test_sync.py` solo cambia el doble `_CorruptStore`, que ahora lanza `JournalRowsHeld` en vez de `JournalCorrupted`. Es la adaptación a la semántica nueva y no lo debilita; el caso de "otro `JournalCorrupted` va con backoff" lo cubre el test de V3-0013-02.
- El spec `test_a_tampered_journal_row_is_journal_corrupted` sigue pasando, porque `JournalRowsHeld` es subclase de `JournalCorrupted`.

### Veredicto por hallazgo

| Hallazgo | Veredicto | Evidencia |
|---|---|---|
| V3-0013-01 | **VERIFICADO, para lo que pide el hallazgo.** Queda V4-0013-01, que introdujo esta corrección. | Pasan los 3 casos del test, con `incident_lowered` o `incident_id_reused`. Variantes cercanas (kit de la nube mock):<br>• Subir ALERT→INCIDENT con un `updated` y luego bajar a ALERT: `incident_lowered`.<br>• Un `created` y un `updated` que lo baja, en el mismo lote: `incident_lowered`.<br>• Un `updated` sin `created` y después otro que baja: `incident_lowered`.<br>• Un `created` rechazado por `inv02_weak_sources` no deja vista; uno válido después con el mismo id se acepta.<br>• El mismo `event_id` con otro contenido: `event_id_reused`.<br>El schema exige UUID en minúsculas, así que no hay forma de evadirlo con mayúsculas.<br>**Un edge correcto no recibe ningún rechazo**, por el pipeline real con nube por uvicorn y SyncClient (detalle abajo). |
| V3-0013-02 | **VERIFICADO, para lo que pide el hallazgo.** Queda la variante V4-0013-02. | El test pasa. Cuando no se retuvo nada, `outbox_batch` ya no lanza `JournalRowsHeld` y el cliente hace backoff exponencial. Pero `JournalRowsHeld` se lanza cuando hay filas dañadas, sin mirar si `hold_corrupted` cambió alguna. Ver V4-0013-02. |
| V3-0013-03 | **VERIFICADO.** | El test pasa. Variantes con `raw` INTEGER enorme, REAL y TEXT, y con `raw_sha256` como BLOB: en todas la fila queda `held_invalid=1`, el pánico sale y no escapa ninguna excepción. Un `raw` NULL no se puede escribir por el `NOT NULL` de la tabla. |

**Qué recibe la nube de un edge correcto con la corrección de V3-0013-01:**
- **Los 11 escenarios de `scenarios/`:** con lotes de 1, 2, 3, 7 y 500, sin perder ACKs y perdiendo 1 de cada 2 o de cada 3 ACKs (la nube guarda pero el cliente recibe `TransportError`), y con 3 reinicios de store y cliente: 165 corridas sin ningún `rejected` y `pending=held_invalid=held_version=0`. Solo S03 y S07 tienen incidentes: 1 `created` y 1 `updated` cada uno.
- **4 flujos hechos a mano** por `run_scenario`, con el journal entrando de a 3 eventos y una sincronización entre cada tanda: lotes de 1, 2 y 7, separación de 1 s y de 400 s, con y sin ACKs perdidos. Son 48 corridas sin ningún `rejected` y con todo el journal en la nube. Cubren:
  - R-004 con 2 a 6 evidencias;
  - incidentes `updated` con fuentes nuevas;
  - incidentes ALERT cuyo `updated` sale con INCIDENT;
  - R-001 después de R-002, R-004 y R-005;
  - el mismo incidente repartido en lotes distintos;
  - reenvíos duplicados tras reiniciar.
- **El reducer no puede emitir un `updated` antes de su `created`:** las fuentes de un `updated` siempre incluyen las de su `created`.

### Hallazgos nuevos

**V4-0013-01 (Baja, PLAUSIBLE; lo introduce la corrección de V3-0013-01; variante de ADV-0013-09)**
- **Qué pasa:** la vista de incidentes usa la clave `(tenant_id, incident_id)` y el primero que llega se queda con el id. El reducer calcula el id como `uuid5(INCIDENT_NAMESPACE, f"{event_id}:{rule_id}")`, y el namespace es público.
- **Cómo se explota:** un edge comprometido de otro vehículo del mismo tenant que conoce el `event_id` del pánico de la víctima (la misma condición que ADV-0013-09) ocupa antes ese id con un incidente propio y válido. Después, el `incident.created` correcto de la víctima se rechaza `incident_id_reused`, queda `held_invalid` en su edge y el operador nunca ve ese incidente de pánico. Todos sus `updated` se rechazarían igual.
- **Comprobado en los dos sentidos:** con `_ingest.py` y `_store.py` de 81bbead el test pasa, y con 20f02d3 falla.
- **Test:** `test_v4_0013_01_a_foreign_vehicle_cannot_take_an_incident_id_first`. Falla con `('rejected', 'invalid', 'incident_id_reused') != ('accepted', None, None)`.
- **Decisión para ian:** PROTOCOLO_EVENTOS, en su versión de 20f02d3, dice literalmente que la nube rechaza "reusar su `incident_id` en otro vehículo". El test pide en cambio que el incidente correcto llegue (INV-02/ADR-0010, ADV-0013-55). Por eso ian decide qué comportamiento vale.

**V4-0013-02 (Baja; variante de V3-0013-02)**
- **Qué pasa:** `outbox_batch` lanza `JournalRowsHeld` cuando `damaged` no está vacía, pero no comprueba cuántas filas cambió el `UPDATE … AND state='pending'` de `hold_corrupted`.
- **Cómo se reproduce:** la consulta de pendientes usa `COVERING INDEX outbox_by_state`. Si ese índice queda desfasado (dice `pending` y la tabla dice `held_invalid`; `integrity_check` lo ve como "row 1 missing from index outbox_by_state", pero solo al abrir), la fila ya retenida vuelve en cada llamada. `hold_corrupted` no cambia nada y la llamada lanza `JournalRowsHeld` otra vez.
- **Reproducción real:** guardé una copia de la página del índice, retuve la fila y volví a escribir la página vieja. En 30 intentos la espera máxima fue 0,945 s y `_failures` quedó en 0. En el sondeo de 200 intentos, el pánico de detrás nunca salió.
- **Antes de 20f02d3:** este caso ya se reintentaba sin backoff, porque `JournalCorrupted` se trataba igual. Lo nuevo es que ahora la promesa de "solo cuando retuvo filas" no se cumple.
- **Test:** `test_v4_0013_02_rows_held_without_anything_held_still_backs_off`. Falla con `assert 0.945271 > 1.0`. La preparación usa `pytest.fail`, no `assert`, para que el xfail no pase por una razón equivocada.

**Observación sin test (Info):** un `incident.updated` sin `created` previo fija la vista, y un `created` que llegue después se rechaza `incident_id_reused`. Un edge correcto no produce ese orden.

### Comandos y salida real
Corrí todo con `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif3_0013.py` → `5 passed`.
- `test_verif4_0013.py` sin el marcador xfail → `2 failed`, por las razones citadas arriba. Con el marcador, junto con `test_verif3_0013`, `test_verif2_0013`, `test_verif_0013`, `test_adv_0013_abdf` y `test_adv_0013_ceg` → `33 passed, 7 xfailed`.
- Unitarios, specs, E2E, integración y seguridad del PR (`tests/unit/adapters`, `tests/unit/edge`, `tests/unit/mock_cloud`, los specs `test_outbox`, `test_mock_cloud`, `test_sync_client`, `test_cloud_transport` y `test_cloud_properties`, `tests/e2e/test_sync_e2e.py`, `tests/integration/test_sync_integration.py`, `tests/security/test_cloud_abuse.py`) → `985 passed in 67.71s`.
- `tests/adversarial tests/invariants` → `4 failed, 412 passed, 23 xfailed in 344.90s`.
  - 3 son los de INV-01 en `test_inv01_no_actuation.py`, ya conocidos: ADV-0013-50, pendiente de ian.
  - El cuarto es `test_verif_0011_58_memory_is_flat_once_the_bounded_caches_are_warm`. Solo falló dentro de la suite completa; corrido aparte da `1 passed in 54.62s`. Parece inestable bajo carga y no tiene relación con los archivos de este cambio.
- `uv run ruff check .` → `All checks passed!`. `uv run ruff format --check .` → `342 files already formatted`.
- **Lo que no corrí:** la suite completa de una vez, cobertura, mutación ni carga.

### Estado
- V3-0013-01, V3-0013-02 y V3-0013-03 pasan a VERIFICADO.
- V4-0013-01 (Baja, PLAUSIBLE) y V4-0013-02 (Baja) quedan abiertos.
- Falta guardar este informe literal en `docs/revisiones/PR-0013/verificador-4.md`, consolidarlo en `PR-0013.md` y copiar el test sin cambios a `test_verif4_0013.original.py.txt`.