# Verificación independiente de las correcciones N1 y N3 (commit 2bc5f48)

**Resumen:** N1 y N3 quedan **VERIFICADOS**. N2 sigue reproduciéndose exactamente igual que antes, y R21 lo describe con exactitud. La suite está en verde salvo adv58, que sigue abierto como se esperaba. L1 sigue al 100 %. Encontré dos hallazgos nuevos menores:
- **N4:** el arreglo de N1 se esquiva con una tercera sentencia SQL.
- **N5:** un test del autor cambió lo que cubre; no hay pérdida real de detección.

No modifiqué código de producción ni tests, no hice push y no marqué nada como Rechazado.

Trabajé en el worktree `/home/claude/truckbi-security/.claude/worktrees/agent-ab5bba08e09ba2553`, con HEAD separado en 2bc5f48. `git status` quedó limpio.

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `git fetch origin feat/sprint-02-journal-inbox-replay`; `git checkout 2bc5f48` | HEAD = 2bc5f48 |
| `git diff --stat 06db9f9..2bc5f48 -- tests/spec tests/adversarial` | vacío: no se tocaron |
| `PYTHONPATH=tests uv run python exp/e1_tail.py` (N1) | `detectado: falta el último evento aceptado de un dispositivo`. Antes daba replay `[(0,…)]` sin error. |
| `exp/e2_walcopy.py` (N2) | child rc -9; WAL de 1474992 bytes; el alias ve 40 y acepta un evento (journal 41); al reabrir por el original, `next_sequence` 40, journal 40 y **`ACK del alias conservado: False`**. Idéntico a la verificación anterior. |
| `exp/e3_live.py` (N2) | `SEGUNDO ESCRITOR ABIERTO con el primero vivo` y `accepted`. Idéntico. |
| `exp/e4_anom.py` (N3) | todos `CONFLICT`; **64 anomalías completas y 436 de overflow**. Antes eran 500 y 0. |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-fail-under=100` | **2054 passed**; 100,00 % (1466 líneas y 364 ramas, 0 sin cubrir); rc=0 |
| `uv run pytest --ignore=tests/unit --ignore=tests/spec` | **264 passed, 1 failed**, en 164 s. El que falla es `tests/adversarial/test_adv_0003_cde.py::test_adv58_reused_sequence_does_not_hide_a_panic`, que es el abierto. |
| `ruff check .` / `ruff format --check .` / `mypy` | All checks passed / 155 files already formatted / no issues |
| `tools/mutation.py run 'guardian_adapters.sqlite_store.*' 'guardian_edge.runner.*'`, luego `check_mutation.py --only sqlite_store.py runner.py` | rc=0. guardian_edge **99,66 %** (296/297), guardian_adapters **91,75 %** (634/691); umbral 80 % |

En el código nuevo (`_verify_last_sequences` y el alcance en `_anomaly`) sobrevive un solo mutante: `_anomaly__mutmut_25`, que cambia `Receipt(event.event_id, …)` por `Receipt(None, …)` en la rama de overflow. Esa línea ya existía antes; parece un sobreviviente previo, no uno nuevo.

## Tabla por hallazgo

| Hallazgo | Estado | Evidencia |
|---|---|---|
| **N1** (borrar la cola y ajustar la cabeza no se detecta) | **VERIFICADO** | `e1_tail.py` ahora da `JournalCorrupted`. `_verify_last_sequences` compara, por `(device_id, device_epoch)`, `next_sequence − 1` con la secuencia más alta que queda en journal, inbox o cuarentena. Para eso la cuarentena ahora guarda `device_id`, `device_epoch` y `sequence`. Hay tests nuevos en `test_sqlite_store_hardening.py`: cola truncada, dispositivo entero borrado, última secuencia en inbox o cuarentena, y por dispositivo. No encontré falsos positivos: un conflicto no actualiza `devices` (solo se actualiza al aceptar, línea 612) y nada en producción borra del journal (`grep "DELETE FROM journal"` vacío). Faults, e2e y load pasan. Ver **N4** para el límite. |
| **N2** (enlace duro más copia del WAL) | **NO corregido, se reproduce igual; R21 es exacto** | Se ven los dos efectos que R21 nombra: un segundo escritor con el primero vivo (`e3`) y un ACK perdido (`e2`). Prob. Baja / Impacto Alta. La mitigación que cita es real (un enlace sin WAL con datos da `UnsafePath`) y el cierre propuesto (`fcntl.flock`, que amplía INV-01) es el correcto. ADR-0014 §2 dice lo mismo. Matiz: T29 en MODELO_AMENAZAS sigue diciendo "sin enlaces duros" sin citar R21. Convendría referenciarlo allí. |
| **N3** (tope de anomalías esquivable con `device_id`) | **VERIFICADO** | `e4_anom.py` da 64 completas y 436 en overflow. `event_id_reused` cuenta ahora solo por `kind` y el overflow se registra con `device_id = "*"`. `sequence_reused` sigue contando por dispositivo, lo que está justificado: hace falta un `(device_id, sequence)` ya aceptado, así que cada 64 anomalías cuestan un evento aceptado. La inundación de P0 en conflicto queda documentada en ADR-0014 §4 y T31 como pendiente del PR B. Test nuevo: `test_event_id_reuse_is_capped_whatever_device_the_sender_claims`. |

## Tests del autor cambiados en el diff

- **`test_replay_detects_row_and_event_mismatch`:**
  - Antes cambiaba la columna `sequence`. Ahora cambia `event_id`, porque la nueva verificación de la última secuencia atrapa antes el cambio de secuencia en una fila de la cola. El cambio está justificado, y el caso de la secuencia pasó a `test_replay_detects_a_changed_sequence_column` (mensaje "falta el último evento aceptado").
  - Detalle en **N5**.
- **Tests nuevos:**
  - `test_sqlite_store_hardening.py`: 5 tests para N1 y N3.
  - `test_runner.py::test_quarantined_rows_make_the_journal_not_intact`: el runner ahora da `integrity_ok=False` si hay cuarentena. Es una mejora que cierra la salvedad anterior de que la cuarentena era invisible.
- **Ningún test se debilitó ni se desactivó.** tests/spec y tests/adversarial siguen sin cambios.

## Hallazgos nuevos

**N4 (Baja/Media, A). El arreglo de N1 se esquiva con una tercera sentencia SQL, sin calcular ningún hash.**
- **Reproducción:** `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/exp2/n4_tail_devices.py`. Repite las dos sentencias de `e1_tail.py` y agrega `UPDATE devices SET next_sequence = next_sequence - 1`.
- **Resultado:** `replay: [(0, 'connectivity.gnss_lost')]` y `next_sequence: 1`, sin ningún error. El último evento desapareció sin rastro.
- **Por qué importa:** el residual de T29 y ADR-0014 §5 dice "quien reescriba la cadena entera", lo que sugiere que hace falta recalcular hashes. No hace falta: tres UPDATE/DELETE bastan. La frase "borrar la cola ajustando la cabeza también se detecta" es cierta solo si `devices` no se toca.
- **Corrección sugerida:** decir en T29 y en el ADR que truncar la cola ajustando también `devices` es residual hasta el MAC del Sprint 7. El problema es de documentación; el código hace lo que dice.

**N5 (Baja, cobertura de tests). Ningún test lleva un cambio de la columna `sequence` hasta el chequeo "una fila no coincide con su evento".**
- Después del cambio, el test de desajuste solo ejerce el componente `event_id` de la tupla `(event_id, device_id, sequence)` en `_read_journal`.
- Sin embargo, una fila que no es la cola sí llega a ese chequeo. Reproducción: `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/exp2/n5_seq_mid.py`, con las secuencias 0 y 5 y la 0 cambiada a 3, que da `detectado: una fila no coincide con su evento`.
- La protección funciona, y la mutación no mostró sobrevivientes nuevos en `_read_journal`. Aun así, convendría que el test original usara este caso con hueco, en lugar de cambiar a `event_id`, para conservar lo que cubría.

**Observación (no es hallazgo):** la migración 3 se editó en el lugar (columnas nuevas en `quarantine`). Una base creada con 06db9f9 daría `MigrationError` al abrirla con 2bc5f48. No afecta a `main`, porque la migración 3 no está ahí (`git show origin/main:…sqlite_store.py` no la contiene). Sí rompe la regla de ADR-0014 §1 ("nunca se reescribe una migración aplicada") para cualquier base de prueba de esta rama.

## Lo que no pude revisar

- semgrep, pip-audit y osv: no los corrí (sin red hacia esos servicios en este entorno).
- P1 de 600 s, 1000 kills y `long-runs.yml`: no los corrí.
- Mutación: solo sobre `sqlite_store.py` y `runner.py`; no revisé uno a uno los 57 sobrevivientes de adapters.
- El costo de `_SQL_LAST_KEPT` (subconsultas correlacionadas por dispositivo, en cada replay) en la Pi: no lo medí.
- ADV-58: no lo verifiqué como cerrado, porque depende de la decisión de ian.
