## Informe del verificador 5 del PR #13

Las dos correcciones cierran lo que piden sus hallazgos. No encontré ningún hallazgo nuevo que necesite test, así que **no creé `tests/adversarial/test_verif5_0013.py` ni hice commit**: no había nada que cambiar en el repo. Dejo dos observaciones Info sin test y una nota de proceso para ian.

**Rama y commit.** Trabajé en la rama `worktree-agent-a2f717749aa82af55`. Al empezar, 8e608d7 no era ancestro de HEAD (estaba en d1630dd), así que hice `git merge --no-edit 8e608d7`, que fue fast-forward. HEAD queda en `8e608d7`, el árbol está limpio y no hice push. Los scripts de sondeo están fuera del repo:
- `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/test_probe_v5.py`
- `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/test_probe_v5b.py`

### Integridad del test original
- `diff tests/adversarial/test_verif4_0013.original.py.txt tests/adversarial/test_verif4_0013.py`: la única diferencia es que se quitaron los 2 bloques `@pytest.mark.xfail(...)`. Ninguna aserción cambió.
- Restauré un momento desde 88d07c6, el commit anterior a la corrección, los 4 archivos de producción: `_ingest.py`, `_store.py`, `_outbox.py` y `sqlite_store.py`. Con ellos, `test_verif4_0013.py` vuelve a fallar por las razones originales:
  - V4-0013-01: `('rejected', 'invalid', 'incident_id_reused') != ('accepted', None, None)`.
  - V4-0013-02: `assert 0.945271 > 1.0`.
  - Resultado: `2 failed`. Después restauré HEAD.
- Tests que la corrección tocó, además del de V4:
  - `tests/unit/mock_cloud/test_mock_cloud.py::test_an_incident_id_of_another_vehicle_is_reused` pasó a llamarse `test_another_vehicle_may_use_the_same_incident_id` y ahora afirma lo contrario. El propio autor había creado ese test unitario en 20f02d3; no es un spec ni un test adversarial. El cambio sigue la nueva semántica y ningún spec de `tests/spec`, `e2e`, `integration`, `security` ni `invariants` afirmaba el rechazo entre vehículos.
  - `tests/unit/adapters/test_sqlite_store_outbox.py` tiene un test nuevo, que hace que `hold_corrupted` devuelva 0 y exige un `JournalCorrupted` que no sea `JournalRowsHeld`. No se debilitó nada.

### Veredicto por hallazgo

| Hallazgo | Veredicto | Evidencia |
|---|---|---|
| V4-0013-01 | **VERIFICADO** | Pasa el test. La vista y su clave primaria son ahora `(tenant_id, vehicle_id, incident_id)`. Variantes cercanas con el kit de la nube mock:<br>• **Ocupar el id con un `incident.updated`:** el vehículo ajeno lo manda primero, con ALERT y severidad low. El `created` de la víctima se acepta y su `updated` también.<br>• **El ajeno escribe después del `created` de la víctima:** usa el mismo id con INCIDENT y critical. No toca la vista de la víctima, y el `updated` correcto de la víctima se sigue aceptando.<br>• **Una víctima que cita la fuente ajena** da `missing_source`.<br>• **El ajeno baja su propia vista:** da `incident_lowered`. |
| V4-0013-02 | **VERIFICADO** | Pasa el test. `hold_corrupted` devuelve la suma de los `rowcount`, y `outbox_batch` lanza `JournalRowsHeld` solo si es mayor que 0; si no, lanza `JournalCorrupted`, que va con backoff. `_write` y `_transaction` no reintentan el cuerpo, así que `held[0]` es fiable.<br>Variante mixta: una fila con el índice desfasado, ya retenida, y otra dañada nueva. La secuencia es `['held', 'corrupt', 'corrupt', 'corrupt']`: un solo reintento rápido, el que de verdad retuvo, y después backoff. Ningún otro código llama a `outbox_batch` ni captura `JournalRowsHeld`, aparte de `SyncClient`. |

**V3-0013-01 no se reabre.** Lo comprobé así:
- Los 3 casos de `test_verif3_0013.py` siguen pasando.
- En el mismo vehículo, después de que otro vehículo ocupara el id:
  - recrear el incidente da `incident_id_reused`;
  - bajarlo de INCIDENT a ALERT da `incident_lowered`.
- La consulta nueva devuelve un subconjunto de lo que devolvía la de antes: la misma fila, pero solo si es del mismo vehículo. Las reglas de rechazo dentro del vehículo no cambiaron, y la única que se quitó es el rechazo entre vehículos. Por eso la corrección solo puede rechazar menos que antes, y no puede rechazar nada nuevo de un edge correcto.

**Un edge correcto no recibe rechazos.** Lo comprueban, por el pipeline real, las suites de E2E, integración y specs del PR, que dan 986 passed (abajo). En los escenarios legítimos no hay ids repetidos entre vehículos, porque `event_id` es único por tenant y el id se deriva con `uuid5` a partir de él.

### Observaciones nuevas (Info, sin test)
1. **Una base de la nube mock con el schema anterior deja de aceptar incidentes.** `CloudStore.open` usa `CREATE TABLE IF NOT EXISTS` y no tiene migraciones. Una base creada con 20f02d3–88d07c6 conserva `PRIMARY KEY (tenant_id, incident_id)`, y `put_incident` falla con `OperationalError: ON CONFLICT clause does not match any PRIMARY KEY or UNIQUE constraint`; lo reproduje. Eso revierte el lote, así que ningún incidente se acepta. Solo pasa con bases de commits intermedios no publicados, porque los tests usan rutas temporales.
2. **Dos vehículos del mismo tenant pueden tener ahora incidentes con el mismo `incident_id`.** Hoy nada en la nube busca un incidente solo por id. Pero cuando llegue el cierre del PR C, que pide un `incident.action` "con el mismo incident_id", ese cruce tendrá que filtrar también por vehículo. Si no, un edge comprometido podría crear un señuelo con el id derivable de la víctima.

**Nota de proceso para ian.** El verificador 4 dejó V4-0013-01 como "Decisión para ian", porque PROTOCOLO_EVENTOS decía literalmente que la nube rechaza reusar el `incident_id` en otro vehículo. El autor cambió ese texto del contrato él mismo en 8e608d7. Técnicamente la corrección es coherente, pero corresponde a ian confirmar el cambio de contrato.

### Comandos y salida real
Corrí todo con `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- `uv run pytest -q --no-cov -p no:cacheprovider` sobre `test_verif4_0013`, `test_verif3_0013`, `test_verif2_0013`, `test_verif_0013`, `test_adv_0013_abdf` y `test_adv_0013_ceg` → `35 passed, 5 xfailed in 3.71s`. Los 5 xfail son los ya conocidos: ADV-0013-01/-54, -03 y -06.
- `test_verif4_0013.py` con la producción de 88d07c6 → `2 failed`, por las razones originales.
- Sondeos: `test_probe_v5.py` → `3 passed`; `test_probe_v5b.py` → `1 passed`.
- Unitarios, specs, E2E, integración y seguridad del PR → `986 passed in 68.18s`. Corrí:
  - `tests/unit/adapters`, `tests/unit/edge` y `tests/unit/mock_cloud`;
  - los specs `test_outbox`, `test_mock_cloud`, `test_sync_client`, `test_cloud_transport` y `test_cloud_properties`;
  - `tests/e2e/test_sync_e2e.py`, `tests/integration/test_sync_integration.py` y `tests/security/test_cloud_abuse.py`.
- `tests/invariants` → `3 failed, 119 passed in 49.81s`. Los 3 son los de INV-01 en `test_inv01_no_actuation.py` (ADV-0013-50, pendiente de ian), así que no son regresiones.
- `uv run ruff check .` → `All checks passed!`. `uv run ruff format --check .` → `343 files already formatted`.
- **Lo que no corrí:** la cobertura y la mutación del proyecto completo, la carga, ni `tests/adversarial` entero. Solo corrí cobertura de los unitarios de adapters y de la nube mock, como referencia: con solo esos tests, la línea 273 de `_ingest.py` (`incident_id_reused`) no queda cubierta, pero la cubren los tests adversariales y los specs.

### Estado
- V4-0013-01 y V4-0013-02 pasan a **VERIFICADO**.
- No hay hallazgos nuevos con test. No hay commit, porque no hubo cambios en el repo. Rama `worktree-agent-a2f717749aa82af55`, en HEAD 8e608d7.
- Falta guardar este informe literal en `docs/revisiones/PR-0013/verificador-5.md` y consolidarlo en `PR-0013.md`.