# Verificador 1 del PR #13: informe

**Resumen:** verifiqué 10 de los 11 hallazgos marcados como corregidos. ADV-0013-02 y ADV-0013-03 quedan NO VERIFICADOS, los dos por el mismo hallazgo nuevo (V-0013-01). Encontré además dos problemas nuevos en la nube (V-0013-02 y V-0013-03). Los tres quedaron como tests `xfail(strict=True)` en el commit `ca3461c`, sin push.

**Rama:** `worktree-agent-ae397489e82732b60`. Al principio 9d4d1a3 no era ancestro de HEAD (la rama estaba en `d1630dd`), así que hice `git merge --no-edit 9d4d1a3`, que fue fast-forward. 9d4d1a3 es la punta de `feat/sprint-04-outbox-sync`. No cambié código de producción ni otros tests.

## Integridad de los tests originales

`diff` entre `tests/adversarial/*.original.py.txt` y los `.py` actuales: solo se quitaron los bloques `@pytest.mark.xfail(...)` de ADV-02, -04, -05, -51, -52, -53, -55, -56, -57 y -58. Ninguna aserción cambió.

Los commits de spec posteriores al fix (`985a833` y `a8671d8`) endurecen el spec de INV-02 en la nube en vez de debilitarlo: ahora exige la lista cerrada de evidencia y agrega tipos que no son evidencia.

## Veredicto por hallazgo

| Hallazgo | Veredicto | Evidencia |
|---|---|---|
| ADV-0013-02 | **NO VERIFICADO** | El test original pasa. Cubre fuente y derivado en el mismo lote y en lotes distintos: `_SQL_PENDING` excluye el derivado, y si llega `missing_source` en el mismo lote, `hold` lo deja `pending`. Pero el `json_each` que agrega esta corrección produce la regresión V-0013-01. |
| ADV-0013-03 (parcial) | **NO VERIFICADO** | Ver el detalle más abajo. |
| ADV-0013-04 | VERIFICADO | El test pasa. `_SQL_MARK_SYNCED` usa `state = 'pending'`, así que tampoco pasa `held_version` a `synced`. |
| ADV-0013-05 | VERIFICADO | El test pasa. Con un 401, la espera es exactamente `max_backoff_s` y el `<=` la respeta. Un salto de reloj hacia atrás produce como mucho un envío y la espera se recalcula. |
| ADV-0013-07 | VERIFICADO | ADR-0012, línea 50, dice ahora "1.2". Coincide con `max_schema_version="1.2"` y con `EDGE_SCHEMA_VERSION`. No queda ningún "1.1" en la ADR, el plan ni PROTOCOLO. |
| ADV-0013-51 | VERIFICADO | Los 4 casos pasan. La nube usa el mismo `EVIDENCE_TYPES` del dominio. Probé duplicar `source_event_ids`, `to_state` o `dimension` con la débil primero o al final: siempre da `rejected/contract`. |
| ADV-0013-52 | VERIFICADO para lo que dice el test (escaladas a ALERT/INCIDENT) | El caso de causas inexistentes solo se cerró para escaladas; ver V-0013-02. |
| ADV-0013-53 | VERIFICADO para `status: recovery` | Hay variantes de la misma regla abiertas; ver V-0013-03. |
| ADV-0013-55 | VERIFICADO | El test pasa. `_check_evidence` también comprueba el vehículo en las escaladas. |
| ADV-0013-56 | VERIFICADO | El test pasa. `follow_redirects=False` en cada petición se impone a la opción del cliente. Un 3xx vuelve como `BatchResponse(3xx)` y lleva a backoff. |
| ADV-0013-57 | VERIFICADO | El test pasa. Devuelve `route_denied=True`, espera `max_backoff_s` y el evento sigue `pending`. |
| ADV-0013-58 | VERIFICADO | El test pasa. Una clave duplicada escrita con escape (`"tenant_id":"sim-tenant-b"`) también da 403. |

**Detalle de ADV-0013-03:** con una fila alterada que sigue siendo JSON válido, la corrección funciona: la fila queda `held_invalid` con `journal_corrupted`, la llamada siguiente entrega el resto y `SyncClient` espera con backoff.

Sobre la contradicción con el spec: con los datos exactos de cada test no es lógica, porque el spec daña la fila 2 y el adversario la 1. Pero el adversario solo acepta que **la misma** llamada devuelva el resto, y eso choca con el contrato que fija `test_a_tampered_journal_row_is_journal_corrupted` y que repite PROTOCOLO §3.5: una fila dañada hace que la llamada sea `JournalCorrupted` y el resto sigue "en el próximo intento". Coincido con el autor en que el test, tal como está escrito, contradice el spec. Declararlo inválido lo decide ian.

Aun así el riesgo no está cerrado. Si la fila dañada no es JSON o UTF‑8 válido y hay cualquier `held_version` en el outbox, el outbox se bloquea de nuevo y la fila nunca queda retenida (V-0013-01).

## Hallazgos nuevos (`tests/adversarial/test_verif_0013.py`)

**V-0013-01 (Media, regresión de la corrección de ADV-0013-02 que deja sin efecto la de ADV-0013-03).**
- **Qué pasa:** la consulta `_SQL_PENDING` (`packages/adapters/src/guardian_adapters/_outbox.py`) aplica `json_each(CAST(j.raw AS TEXT), ...)` a cada fila pendiente. Si una fila no es JSON válido (o no es UTF‑8) y existe una entrada `held_version`, SQLite lanza "malformed JSON".
- **Consecuencia:** `outbox_batch()` lanza `StoreError (OperationalError)` en **cada** llamada. La fila nunca queda `held_invalid` y no sale nada más, ni siquiera un `panic.pressed` posterior.
- **Además:** `SyncClient.run_once` no captura `StoreError`, así que la excepción le llega a quien llama.
- **Condición:** sin ninguna entrada `held_version` el planificador no evalúa `json_each` y todo funciona, por eso los tests del autor no lo ven.
- **Test:** `test_v_0013_01_unparseable_row_with_a_held_version_does_not_block_the_outbox[json|utf8]`.

**V-0013-02 (Media, INV-03 en la nube y variante de ADV-0013-52 y -55).**
- **Qué pasa:** `_check_rules` solo resuelve las causas cuando la transición sube a ALERT o INCIDENT. Un `security.state_changed` NORMAL→SUSPICIOUS (R-003) o SUSPICIOUS→NORMAL (R-006) se acepta aunque sus causas no existan o sean de otro vehículo.
- **Por qué es un problema:** PROTOCOLO §1 dice que "los eventos fuente existen", e INV-03 pide que todo cambio de estado de seguridad se pueda rastrear.
- **Test:** `test_v_0013_02_security_change_with_unresolvable_causes_is_rejected` (3 casos).

**V-0013-03 (Media, ADR-0010 regla 5 e INV-06, variante de ADV-0013-53).** La nube acepta tres formas de salir de INCIDENT sin acción del operador:
- un `security.state_changed` INCIDENT→RECOVERY con `rule_id` R-007 y una causa existente;
- un `incident.updated` con `status: open` y `security_state: RECOVERY`;
- el mismo `incident.updated` con `security_state: NORMAL`.

El reducer solo llega a RECOVERY o NORMAL después de una acción del operador (R-007, R-008, R-009), así que un edge correcto nunca emite estos eventos antes del PR C.
- **Test:** `test_v_0013_03_leaving_incident_without_operator_action_is_rejected` (3 casos).

**Observación sin test (Info):** `OutboundPort` sigue sin una lista permitida de hosts. El adversario la proponía en ADV-0013-56; la corrección solo cubrió las redirecciones. Las rutas permitidas son muy estrechas, así que el riesgo es bajo.

## Comandos y salida real

(Con `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.)

- **Tests adversariales del PR, antes de mi archivo:** `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_adv_0013_abdf.py tests/adversarial/test_adv_0013_ceg.py` → `16 passed, 5 xfailed`. Los xfail son ADV-01, -03, -06 y los dos de -54.
- **Mis tests:** `uv run pytest ... tests/adversarial/test_verif_0013.py` → `8 xfailed`. Con `--runxfail` → `8 failed`, cada uno por la razón esperada:
  - V-01: `StoreError: error de SQLite: OperationalError`;
  - V-02: `[('accepted', None, None)] != [('rejected','invalid','missing_source')]`;
  - V-03: `'accepted' == 'rejected'`.
- **Junto con los dos archivos adversariales del PR:** `16 passed, 13 xfailed`.
- **Unitarios y specs del PR:** `uv run pytest ... tests/unit/adapters tests/unit/edge tests/unit/mock_cloud tests/spec/test_outbox_spec.py tests/spec/test_mock_cloud_spec.py tests/spec/test_sync_client_spec.py tests/spec/test_cloud_transport_spec.py tests/spec/test_cloud_properties_spec.py` → `959 passed in 55.08s`.
- **Suites amplias:** `uv run pytest ... tests/adversarial tests/security tests/invariants tests/e2e tests/integration` → `3 failed, 515 passed, 29 xfailed in 384.14s`. Los 3 fallos son los tests de INV-01 de `tests/invariants/test_inv01_no_actuation.py`, que siguen en rojo; ADV-0013-50 sigue abierto y espera la decisión de ian.
- **Lint:** `uv run ruff check .` → `All checks passed!`; `uv run ruff format --check .` → `336 files already formatted`.
- **Lo que no corrí:** la suite completa de una sola vez (la corté a los ~580 s), cobertura, mutación ni carga.

## Archivo y commit

- `/home/claude/truckbi-security/.claude/worktrees/agent-ae397489e82732b60/tests/adversarial/test_verif_0013.py`
- Commit `ca3461c`, "test(adversarial): verificador 1 del PR #13", en la rama `worktree-agent-ae397489e82732b60` (fast-forward sobre 9d4d1a3).

Este informe todavía tiene que guardarse literal en `docs/revisiones/PR-0013/` y consolidarse en `PR-0013.md`.