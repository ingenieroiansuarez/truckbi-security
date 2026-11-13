# Verificación independiente de ADV-0004-01 a 06, ADV-0003-58 y N2 (rama fix/sprint-02-adv58-r21, commit f259e87)

Soy verificador independiente: no escribí el código ni encontré los hallazgos. No modifiqué código de producción ni tests, no hice push y no marqué nada como Rechazado. Mis sondas están en el scratchpad, fuera del repo, y `git status` del worktree queda limpio.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| ADV-0004-01 | **NO VERIFICADO.** La reproducción literal pasa, pero basta un `touch` para saltarse el arreglo (ver N-02). |
| ADV-0004-02 | **VERIFICADO.** |
| ADV-0004-03 | **VERIFICADO.** |
| ADV-0004-04 | **NO VERIFICADO (parcial).** El `DELETE` queda cerrado. La sustitución que el propio hallazgo menciona sigue abierta y sin documentar (ver N-01). |
| ADV-0004-05 | **VERIFICADO.** |
| ADV-0004-06 | **VERIFICADO.** Se resolvió alineando la documentación, no con `damaged` por dispositivo; la justificación está escrita. |
| ADV-0003-58 | **VERIFICADO.** El reemplazo del test no es más débil que lo que exige la decisión de ian. |
| N2 | **VERIFICADO** en sus dos efectos originales. El residual que queda está documentado en R22, y lo reproduje. |

Hay dos hallazgos nuevos, N-01 y N-02, ambos de severidad Media y con reproducción. Encontré además una observación menor: un enlace roto a `PR-0004.md`.

## Comandos y resultados reales

Usé `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS` antes de uv.

| Comando | Resultado real |
|---|---|
| `git fetch origin fix/sprint-02-adv58-r21 main` y `git checkout --detach origin/fix/sprint-02-adv58-r21` | HEAD en f259e87. Contra origin/main (a9575ef) hay 3 commits: 882f049, bffc92a y f259e87. |
| `uv run pytest -q tests/adversarial/test_adv_0004_cde.py -v` | 9 passed |
| `uv run pytest -q -p no:cacheprovider --cov --cov-report=term` (suite completa) | 2375 passed y 1 failed. Cobertura TOTAL 100.00 % (líneas y ramas); `sqlite_store.py` tiene 550 líneas y 146 ramas, sin ninguna falta. |
| El fallo de la suite completa | `tests/load/test_validation_smoke.py::test_validation_throughput_meets_threshold_and_regression_rule`. Corrido aparte, `uv run pytest -q tests/load` da 12 passed. Atribuyo el fallo al trazado de coverage, que frena `parse_event`: este diff no toca `contracts`. |
| `uv run ruff check .` | All checks passed! |
| `uv run ruff format --check .` | 161 files already formatted |
| `uv run mypy` | Success: no issues found in 19 source files |
| `uv run lint-imports` | Contracts: 4 kept, 0 broken. INV-01 (a) KEPT, con 1 import ignorado: `sqlite_store -> fcntl`. |
| Mutación de `sqlite_store.py`, como en CI: `tools/mutation.py run 'guardian_adapters.sqlite_store.*'` y luego `tools/check_mutation.py --only …/sqlite_store.py`, en una copia `git archive` en el scratchpad | `guardian_adapters: 92.05 % (787/855, umbral 80 %)`. Supera el umbral. |
| Mutantes sobrevivientes en código nuevo | Revisé `_save_high_water__mutmut_2` (`or` cambiado por `and`), `p0_conflicts__mutmut_12` (`damaged = 1`) y `__init__` 9, 11 y 12 (valores iniciales que `open` sobrescribe). Los de `__init__` son equivalentes. Para el de `damaged`, ningún test usa dos anomalías dañadas a la vez. Es menor. |

## Por hallazgo

### ADV-0004-01. NO VERIFICADO

- **Lo que sí funciona:** la reproducción literal pasa. `open(alias)` da `UnsafePath("la base tiene otro nombre (enlace duro)")`, porque el alias no tiene `.writer` (`known_name=False`).
- **Copiando también el `.writer`:** probé el caso con `cp journal.sqlite3.writer alias.sqlite3.writer` (sonda `test_p2`). La marca de agua copiada detecta la vuelta atrás: `rolled_back=True` y `replay` da `JournalCorrupted`.
- **Lo que falla:** basta crear un `.writer` **vacío** para el alias y la misma pérdida de 5 ACK vuelve a ocurrir, sin crash de por medio, tanto en el mismo directorio como en otro. El detalle está en N-02.
- **Contradicción documental:** ADR-0014 §2 dice textualmente "Un WAL viejo repuesto, por cualquier nombre, lo detecta la marca de agua (§10)". No es cierto para un nombre nuevo. Por eso R21 no debería figurar como "Mitigado".

### ADV-0004-02. VERIFICADO

- El test pasa: reponer el WAL viejo sobre `<base>-wal` deja `rolled_back` activo y `replay` da `JournalCorrupted("la base volvió a un estado anterior…")`.
- **La detección no se borra con tráfico nuevo** (sonda `test_p5`). Tras la vuelta atrás se reciben 20 eventos nuevos y se cierra. Al reabrir sigue `rolled_back=True` y el replay sigue fallando, porque la marca no se reemplaza.
- **Sin falsos positivos** (sonda `test_p4`). Seis ciclos legítimos de apertura y cierre, con inbox sin procesar, conflictos P0 y reaperturas, nunca dan `rolled_back`, y al final el journal tiene todos los eventos.
- **Lo que no detecta:** borrar `<base>.writer` hace olvidar la marca (sonda `test_p6`). Eso está documentado como residual R22, "quien reescriba también `<base>.writer`".

### ADV-0004-03. VERIFICADO

- El test pasa. `FORBIDDEN_ATTRS` ahora incluye `__self__`, `__objclass__`, `__wrapped__` y `__func__`. Además, `_fcntl_offenses` rechaza cualquier atributo tomado de `fcntl.<x>`.
- Probé 17 variantes con `scratchpad/probe/inv01_probe.py`, aplicando los mismos tres chequeos estáticos. Todas las vías hacia otra función de `fcntl` quedan detectadas:
  - `getattr(...)`, `vars(fcntl)`, `fcntl.__dict__`, `[fcntl][0]`;
  - `fcntl.flock.__reduce__`, `fcntl.flock.__getattribute__('__self__')`, `f = fcntl.flock; f.__self__`, `functools.partial(fcntl.flock).func.__self__`;
  - `sqlite_store.fcntl`, `sqlite_store._take_inode_lock.__globals__`, `s.__dict__['fcntl']`, `from guardian_adapters.sqlite_store import fcntl`.
- La única variante que no se detecta es `type(fcntl.flock)`. Es inocua: desde ahí no se llega al módulo sin `__self__` ni `__dict__`, que están prohibidos.
- La ampliación de INV-01 a `fcntl` sigue cerrada:
  - import-linter solo ignora `sqlite_store -> fcntl`;
  - `RESTRICTED_MODULES` limita `fcntl` al store;
  - la auditoría en ejecución solo admite `fcntl.flock` sobre archivos de `guardian-run-*`, y sus controles nuevos ("flock fuera del run" e "ioctl") están en verde dentro de la suite.

### ADV-0004-04. NO VERIFICADO (parcial)

- **El `DELETE` sí queda cerrado.** El test pasa: tras `DELETE FROM anomalies`, la cuenta de filas de `anomalies` en la marca baja, así que `rolled_back=True` y el replay da `JournalCorrupted`.
- **La sustitución sigue abierta.** El hallazgo también decía, literalmente: "reemplazar `raw` por un evento no P0 válido con su sha256 recalculado también pasa sin detección". La corrección mínima que proponía era "guardar … una cuenta de P0 en conflicto". El arreglo cuenta todas las filas de `anomalies`, no las P0. Una sola sentencia `UPDATE`, sin calcular ningún hash, borra la evidencia sin dejar rastro (N-01).
- **No está documentado:** T29 y ADR-0014 §10 solo dicen que "un `DELETE` de la evidencia … sí se detecta".

### ADV-0004-05. VERIFICADO

- `test_hard_link_alias_with_a_live_writer_hits_the_inode_lock` ahora usa un alias en otro directorio, con `.writer` y copia del WAL, y exige `pytest.raises(StoreLocked, match="misma base")`. En 882f049 aceptaba `(StoreLocked, UnsafePath)`, lo comprobé con `git show`.
- Se agregó `test_same_directory_alias_with_a_live_writer_hits_the_inode_lock`, con la misma exigencia.
- En el código, el `flock` va antes de `_check_hard_links`.
- **El control corregido por el adversario** coincide exactamente con lo que dice `adversario-C-D-E-correccion-tests.md`. Comparé el archivo actual con `adversario-C-D-E-tests-original.py.txt`: solo cambian el nombre del test, el docstring y `UnsafePath "dos nombres"` por `StoreLocked "misma base"`. No hay otros cambios.

### ADV-0004-06. VERIFICADO

- `damaged` sigue siendo global. ADR-0014 §4 explica por qué: "del store entero: el `device_id` de una fila dañada no es confiable".
- El ROADMAP del Sprint 3 ahora dice que `damaged > 0`, `rolled_back` o una fila en cuarentena marcan `DEGRADED` la salud de **todos** los dispositivos, y que un P0 en conflicto marca la de su propio dispositivo.
- El código y los docs coinciden: `PriorityEvidence(events, damaged, rolled_back)`.
- Nota: se eligió la alternativa documental y no la de devolver `damaged` por dispositivo. Es coherente, pero la elección es de ian.

### ADV-0003-58. VERIFICADO (el reemplazo no es más débil que la decisión)

- **El original se conservó literal.** `docs/revisiones/PR-0004/test_adv58_original.py.txt` es idéntico al bloque de `origin/main:tests/adversarial/test_adv_0003_cde.py` (líneas 255–277), y en el archivo queda un comentario que apunta al reemplazo.
- **La decisión** fue que la fuente numera y que el store expone el P0 en conflicto para el reducer.
- **El reemplazo exige más que el original en todo lo que no cambió el contrato.** En concreto, exige:
  - el recibo `CONFLICT` para los dos pánicos, tanto por `receive` como por `receive_many`;
  - que los bytes exactos estén en `p0_conflicts()` una sola vez, y que no estén en el journal;
  - `damaged == 0`;
  - que una re-entrega no duplique nada;
  - el orden de detección;
  - que todo sobreviva a reabrir con otro `boot_id` (`PriorityEvidence((panic, second), 0)`);
  - que el resultado vuelva a pasar por `parse_event`;
  - la vía `event_id_reused`;
  - y un control de que un pánico con secuencia libre se acepta y llega al journal.
- Lo único que se dejó de exigir es "el pánico está en el journal", que es justo lo que la decisión cambió.
- La exigencia de que el reducer marque `DEGRADED` es del Sprint 3 y no se puede probar todavía.

### N2. VERIFICADO (con el residual R22 reproducido)

Volví a correr los scripts del verificador anterior:

- `scratchpad/exp/e3_live.py` da `alias rechazado: StoreLocked ya hay otro escritor abierto sobre la misma base`. Antes daba "SEGUNDO ESCRITOR ABIERTO".
- `scratchpad/exp/e2_walcopy.py` (kill -9 y luego alias con copia del WAL) da `alias rechazado: UnsafePath la base tiene otro nombre (enlace duro)`. Antes el alias aceptaba un evento y su ACK se perdía.

Con el `flock` y la regla de "nombre que nunca abrió el store", los dos efectos de N2 quedan cerrados.

**Residual que reproduje:** variante `scratchpad/probe/e2_otherdir_writer.py`. Tras el crash, el atacante crea el alias en otro directorio y hace `touch` de su `.writer`. Resultado: `alias receipt accepted journal 41`, después `orig next_sequence 40` y `ACK del alias conservado: False journal 40`. Encaja en R22 ("o hacerlo después de un crash"), así que no lo cuento como hallazgo nuevo. Su raíz es la misma que la de N-02.

## Tests del autor cambiados (`git diff origin/main -- tests/`)

- **`test_sqlite_store_hardening.py`: no se debilitó.** `_filled` ahora borra la marca de agua, y `test_chain_is_read_in_chunks` la vuelve a borrar después de un replay intermedio. Ninguna aserción ni ningún `match` cambió. Lo comprobé con una copia en `scratchpad/hard/test_hard_with_mark.py`, donde `_forget_high_water` no hace nada:
  - fallan 6 tests: `deleted_middle_row`, `deleted_last_row`, `head_removed`, `chain_is_read_in_chunks`, `truncated_tail_with_adjusted_head` y `whole_device_removed`;
  - fallan porque la manipulación se detecta **antes**, con `JournalCorrupted('la base volvió a un estado anterior a su último cierre')`, en lugar del mensaje de cadena o de última secuencia;
  - es decir: con la marca presente, esas manipulaciones se detectan. Borrar la marca solo sirve para que esos tests sigan ejercitando la defensa de fondo, que es la que actúa tras un kill -9. Los casos con la marca presente los cubre `test_sqlite_store_r21_adv58.py` (`deleted_evidence`, `old_copy`, `lost_inbox_rows_or_a_changed_marked_link`, `mark_with_rows_beyond_the_journal`).
- **`test_hard_linked_database_opens_under_the_name_with_the_wal`:** solo se adaptó a la firma nueva, `known_name=True`. Las aserciones son las mismas.
- **`tests/invariants`:** solo se agregaron controles, ninguno se quitó.
- **`test_adv_0003_cde.py`:** se eliminó adv58 por la decisión de ian, como se describe arriba.

## Documentación frente al código

- **Coinciden con el código:**
  - ADR-0014 §4, §9 y §10;
  - el comentario de `pyproject.toml`;
  - R18;
  - el ROADMAP del Sprint 3.
- **No coinciden:**
  - **ADR-0014 §2:** la frase "por cualquier nombre, lo detecta la marca de agua" es falsa (N-02).
  - **ADR-0014 §10 y T29:** dicen que se detecta "un `DELETE` de la evidencia", pero no mencionan que la sustitución por `UPDATE` no se detecta (N-01).
  - **R21 "Mitigado":** es prematuro mientras siga abierto N-02.
  - **R22:** describe bien la vía tras un crash y la de reescribir el `.writer` de la base, pero no la de crear un `.writer` para un nombre nuevo con un cierre limpio de por medio.
- **Observación menor:** `docs/sprints/SPRINT-02.md` enlaza `../revisiones/PR-0004.md`, que no existe todavía; falta el consolidado.

## Hallazgos nuevos

### N-01. Media. Sustituir la evidencia P0 con un solo `UPDATE`, sin calcular hashes

- **Reproducción:** `PYTHONPATH=<repo>/tests uv run pytest -q -p no:cacheprovider -s --rootdir=. /tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/probe/test_probe.py -k p1`
- **Resultado:** falla con `assert PriorityEvidence(events=(), damaged=0, rolled_back=False) != PriorityEvidence((), 0, False)`, y el replay entrega 1 evento sin error.
- **Pasos:**
  1. Un pánico queda en `CONFLICT` y se cierra limpio.
  2. Con la base cerrada se ejecuta `UPDATE anomalies SET raw = (SELECT raw FROM journal LIMIT 1), raw_sha256 = (SELECT raw_sha256 FROM journal LIMIT 1)`.
  3. Se reabre.
- **Por qué pasa:** la cuenta de filas de `anomalies` no baja y la huella copiada es válida para un evento no P0. Ni `damaged` ni `rolled_back` cambian, y la evidencia del pánico desaparece.
- **Impacto:** la misma pérdida silenciosa de evidencia P0 que ADV-0004-04, con la misma facilidad: una sentencia.
- **Corrección posible** (la decide ian):
  - guardar en la marca la cuenta, o un digest acumulado, de las anomalías **P0**;
  - o encadenar `anomalies`;
  - como mínimo, documentarlo en T29 y R22 como residual hasta el MAC del Sprint 7.

### N-02. Media. ADV-0004-01 se salta con un `touch` del `.writer` del alias, sin crash

- **Reproducción:** `PYTHONPATH=<repo>/tests uv run pytest -q -p no:cacheprovider -s --rootdir=. /tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/probe/test_probe.py -k p7`
- **Resultado:** 2 failed (`same_dir` y `other_dir`). En los dos casos la sonda imprime `replay 40 evidence PriorityEvidence(events=(), damaged=0, rolled_back=False)` y falla con `AssertionError: 5 ACK perdidos sin rastro`.
- **Pasos:**
  1. Se aceptan 40 eventos.
  2. Se copia el WAL fuera.
  3. Se aceptan 5 eventos más y se cierra **limpio**, así que la marca queda en 45 en `journal.sqlite3.writer`.
  4. Se hace `os.link(db, alias)` y `touch alias.sqlite3.writer` (un archivo vacío), y se copia el WAL viejo como `alias.sqlite3-wal`.
  5. `open(alias)` funciona y `replay` entrega 40 de 45 eventos.
- **Por qué pasa:**
  - `known_name` solo mira si existe `.writer`, así que un archivo vacío basta;
  - el `.writer` del alias no tiene marca, `mark is None`, y entonces `_rolled_back` devuelve `False`;
  - la regla de "dos nombres" no ve nada, porque el WAL del nombre original ya no existe tras el cierre limpio.
- **Relación con lo documentado:** no es "reescribir el `.writer` de la base", que es lo que dice R22, ni ocurre "después de un crash".
- **Corrección posible** (la decide ian): si `st_nlink > 1`, exigir que el `.writer` de ese nombre tenga marca, o que la marca esté ligada al inodo; o tratar `mark is None` con una base no vacía y con varios nombres como `UnsafePath`. Si no se arregla, corregir ADR-0014 §2 ("por cualquier nombre"), R21 y R22.

## Riesgos que quedan

- **R22** sigue abierto y documentado: reescribir o borrar el `.writer` de la base, o una vuelta atrás tras un crash.
- **N-01 y N-02**, hasta que ian decida.
- **El fallo de carga bajo coverage** conviene confirmarlo como ruido en CI, donde la carga corre por separado.
- **No verifiqué** `flock` sobre NFS ni sobre 9p.
