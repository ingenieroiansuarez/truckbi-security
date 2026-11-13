## Informe del especificador: Sprint 2 (journal, inbox, replay, S11 y S12)

Los tests y los escenarios están escritos y confirmados en un commit. Me guié solo por la documentación y la API de SPRINT-02-PLAN §4. No miré ninguna implementación del Sprint 2 ni creé los módulos que faltan.

### (a) Worktree y rama
- Worktree: `/home/claude/truckbi-security/.claude/worktrees/agent-a5e9fbe985deff11e`
- Rama: `worktree-agent-a5e9fbe985deff11e`, commit `07b5b64` (`test(spec): tests de aceptación del Sprint 2 (journal, inbox, replay, S11 y S12)`).
- El worktree arrancó en `3c0d437`, sin `SPRINT-02-PLAN.md`. Lo avancé por fast-forward a `feat/sprint-02-journal-inbox-replay` (`5a7d8d3`) antes de escribir, así que el commit queda encima de esa rama.

### Comandos y resultados reales
- `uv run guardian scenario validate scenarios/S11_*.json scenarios/S12_*.json`: ok en los dos (8 y 6 eventos).
- `uv run ruff check tests/spec` y `uv run ruff format --check tests/spec`: pasan.
- `uv run pytest tests/spec -q`: falla al recolectar 4 archivos (`ImportError` de `sqlite_store`), como se esperaba. Los de runner y escenarios sí se recolectan, pero fallarán al correr hasta que exista la API nueva.
- La suite del Sprint 1 con S11 y S12 ya en `scenarios/` (`tests/spec` menos los archivos nuevos, más `tests/e2e`): 1410 pasan.
- Para comprobar que los tests son coherentes entre sí, escribí un prototipo desechable de la API, fuera del repo, en `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/proto`. No se entrega y no debe tomarse como implementación de referencia:
  - Los 184 tests nuevos pasan contra el prototipo en unos 14 s.
  - Para ver que los tests sí detectan errores, rompí el prototipo a propósito tres veces y en cada caso fallaron: replay por orden de llegada (13 fallos), sin bloqueo de escritor (2) y sin la anomalía `sequence_reused` (6).

### (b) Archivos
- `tests/spec/conftest.py` (modificado): se agregan los helpers `journal_event`, `boot_uuid` y `scenarios_dir` al espacio `spec`.
- `tests/spec/test_journal_priority_spec.py`
- `tests/spec/test_journal_store_spec.py`
- `tests/spec/test_journal_store_errors_spec.py`
- `tests/spec/test_journal_ingest_spec.py`
- `tests/spec/test_journal_runner_spec.py`
- `tests/spec/test_journal_scenarios_spec.py`
- `scenarios/S11_duplicated_and_out_of_order_events.json`
- `scenarios/S12_crash_during_sqlite_write.json`

### (c) Tests por archivo
| Archivo | Funciones | Casos con parámetros |
|---|---|---|
| test_journal_priority_spec | 9 | 39 |
| test_journal_store_spec | 35 | 37 |
| test_journal_store_errors_spec | 27 | 31 |
| test_journal_ingest_spec | 9 | 19 |
| test_journal_runner_spec | 17 | 39 |
| test_journal_scenarios_spec | 13 | 19 |
| **Total** | **110** | **184** |

### (d) Ambigüedades: lo que elegí y lo que debe decidir ian
1. **Cómo provocar `StorageFull`.** Con la API no se puede. El `PRAGMA max_page_count` vale por conexión, así que ponerlo desde otra conexión no sirve. El test reemplaza `sqlite3.connect` con monkeypatch y fija `max_page_count` en las páginas actuales más un margen. Exige que el store llame a `sqlite3.connect` por el atributo del módulo, y falla con un mensaje claro si no lo hace. Si el store fija después su propio `max_page_count` (el presupuesto del PR B), el test deja de provocar el error. **ian:** aceptar esta costura o pedir una explícita (por ejemplo, un parámetro de prueba para el límite de páginas).
2. **`MigrationError` y la migración N→N+1.** Se provocan reemplazando con monkeypatch `sqlite_store.MIGRATIONS` y `LATEST_VERSION`. Doy por hecho que `open` los lee en cada llamada y que `Migration` se construye con `version=`, `name=` y `sql=`. El checksum se altera agregando SQL a la última migración. **ian:** confirmar.
3. **Fila corrupta.** El test busca en el archivo, con el store cerrado y el WAL ya pasado a la base, los bytes `"ignition_on":true` y los cambia por `"ignition_on":"no"` (mismo largo). Doy por hecho que el journal guarda el JSON canónico sin comprimir, lo que se deduce de "se vuelve a validar con `parse_event`". Acepto `JournalCorrupted` al abrir o al hacer replay. **ian:** confirmar que el formato en disco es el JSON canónico.
4. **Un archivo que no es SQLite y páginas dañadas** deben dar `JournalCorrupted`, no `UnsafePath`, y un segundo `open` vuelve a fallar: nunca se "repara" en silencio creando una base vacía. **ian:** confirmar la política (¿se conserva la base corrupta o se pone en cuarentena?).
5. **Store "muerto" por el `fault_hook`.** Interpreté que libera el escritor como un proceso muerto: se abre otro store sin llamar `close()` sobre el viejo, y usar el viejo lanza `StoreError`. **ian:** confirmar la excepción y que el bloqueo se libera.
6. **El `fault_hook` fuera de `receive` y `receive_many`.** El plan no dice si se llama en `open`, en las migraciones o en `process_inbox`. Solo verifico la secuencia exacta `["before_commit", "after_commit"]` durante un `receive` o un `receive_many` (una por transacción).
7. **Un conflicto no avanza `next_sequence`.** El texto dice "la mayor secuencia recibida más 1", pero solo lo ACCEPTED avanza la secuencia. **ian:** decidirlo.
8. **`next_sequence` en el máximo del contrato:** con secuencia 2^53−1 espero 2^53, aunque ese valor ya no es una secuencia válida. **ian:** decidir si debería ser error.
9. **Una apertura bloqueada no cuenta como arranque:** después de un `StoreLocked`, `boots()` no incluye ese `boot_id`.
10. **Rutas no cubiertas por el plan:** directorio padre que es un symlink, `-wal` o `-shm` creados de antemano como symlink, y una base ya existente con modo 0644. No las probé. **ian:** decidir si van al alcance, porque son ataques reales.
11. **`-shm`:** con `locking_mode=EXCLUSIVE` puede no existir. Exijo `-wal` con el store abierto y 0600 en todo archivo `journal.db*` que exista. `synchronous=FULL` no se puede ver desde fuera y no lo verifico. El modo WAL sí se comprueba en la base.
12. **`ATTACH` y carga de extensiones:** ninguna parte de la API pública los expone, así que no hay test de especificación. Quedan para los tests del autor y los adversarios. El abuso se cubre con `--` en los id y con nombres de directorio con comillas, `?mode=`, `#` y `file:`, que deben tratarse como rutas, no como URI.
13. **`IngestPipeline`:** para llenar la cola de forma determinista detengo el hilo escritor dentro del commit con el `fault_hook`. Doy por hecho que el hook corre en el hilo escritor, que con `batch_size=1` se toma un solo evento, que `persisted` cuenta eventos y que el store se puede consultar desde el hilo principal después de `stop()`. Los callbacks se verifican después de un `after_commit`.
14. **`first_sequence`:** todo lo que no es un entero ≥ 0 da `ValueError`, también `"1"`, `None` y `1.0`. No probé valores por encima de 2^53−1.
15. **`out_of_order`:** la secuencia se asigna al emitir, en orden de tiempo, y solo se invierte la entrega. Por eso el journal con `duplicate` y `out_of_order` es byte a byte igual al de la secuencia limpia. Si se asignara al entregar, el store nunca vería el desorden y la falla no probaría nada.
16. **Crashes:**
    - El evento que se vuelve a entregar es el mismo (mismo `event_id` y `boot_id`).
    - El siguiente evento sale con un `boot_id` nuevo.
    - La fuente se recrea con `next_sequence` calculado después de volver a entregar el evento, así que las secuencias son 0..N−1 contiguas. Calcularlo antes produciría un `sequence_reused`.
    - El contenido (secuencia, tipo, fuente, instante, payload) es igual al de la corrida limpia.
    - **ian:** confirmar.
17. **Formato de `faults_applied` y de `pending`:** no está fijado. Pido una entrada por falla inyectada, que contenga el nombre de la falla, y que ninguna entrada de `pending` nombre una falla inyectada. Para `clock_jump`, la entrada pendiente debe contener `clock_jump`, `events[i]` y `Sprint 8`.
18. **Claves del JSON de la CLI:** el plan no las fija. Uso los nombres de los campos de `RunReport`: `journal`, `journal_hashes`, `faults_applied` y `journal_checks` con `{lost, duplicated, in_sequence_order, integrity_ok}`. **ian:** confirmar.
19. **`delivered` en el Sprint 2:** solo exijo que sea igual al journal cuando no hay fallas. Con fallas no lo especifico.
20. **`journal_hashes`:** no está fijado cómo se calcula. Pido que tenga una entrada por replay, que las tres sean iguales y que cambie si cambia el contenido.
21. **Expectativas de Sprint 3 en S11 y S12** (`final` NORMAL/ONLINE/MAIN/HEALTHY, `security_never` ALERT e INCIDENT, 0 incidentes):
    - Son provisionales.
    - S12 asume la regla de S02 (conductor autenticado más puerta abierta, sin alerta).
    - Ninguno de los dos archivos lleva `clock_jump`, para que S11 conserve su expectativa de Sprint 3 ("igual a la secuencia limpia"). Eso se prueba con variantes armadas en memoria y en un archivo temporal.
    - **ian:** el especificador del Sprint 3 debe confirmar estas expectativas.

### Riesgos que quedan
- Los tests de StorageFull, de migraciones y de fila corrupta dependen de las costuras de los puntos 1 a 3. Si ian las rechaza, hay que reescribirlos.
- Los tests de StoreLocked entre procesos y de la CLI abren subprocesos. Hoy son rápidos, pero dependen del entorno.
- gitleaks no está instalado en este entorno, así que no lo corrí. Busqué a mano y no hay PIN, UID ni cédula literales. El `driver_ref` de S12 es un seudónimo `drv-` con 32 hex, que no coincide con la regla de UID.

### Siguiente tarea del roadmap
El autor implementa `guardian_domain.retention`, `guardian_adapters.sqlite_store`, `guardian_edge.ingest`, `first_sequence` y los cambios del runner y la CLI contra estos tests, sin modificarlos. Antes, ian decide las ambigüedades 1, 2, 3, 5, 7, 10, 16 y 18.
