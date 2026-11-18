# Informe del especificador, cuarta pasada: Sprint 3, PR B (especificador-4)

Alineé el test del orden de las marcas de conflicto con `reduce_after` y escribí la especificación de lo que agregaron el plan y el ADR-0017 después de la revisión adversarial. La suite `tests/spec` queda con **1 fallo**: `test_tick_id_taken_uses_another_candidate`. Creo que es un defecto real y no lo debilité.

**Commit:** `57b57f9` `test(sprint-03): especificación de la proyección viva tras la revisión adversarial`
- Está en la rama local `spec/sprint-03-b-4` del worktree `/tmp/claude-0/spec-s3b4`, sin push.
- Toca 5 archivos: 1223 líneas añadidas y 16 borradas.
- Solo cambié `tests/spec/`.

De la implementación solo leí firmas públicas que el plan nombra: los nombres en `projection.py`, el `__init__` y las propiedades de `IngestPipeline`, los campos de `ConflictMark` y `FloodWindow`, y los `def` de `last_position`, `rolled_back`, `event` y `journal_rows`. Para dañar una fila del inbox miré las columnas de la base con `PRAGMA table_info`. No leí el código de las funciones.

## Cambios

**Tarea 1. `tests/spec/test_projection_spec.py`**
- `test_stream_places_each_conflict_mark_after_its_row` espera ahora `[first, early_panic, second, late_panic, third]`.
  - `early_panic` se registró con `first` en el inbox, así que se reduce después de `first`.
  - `late_panic` se registró con el inbox vacío: `reduce_after = after_position`.
- Actualicé el docstring del módulo (`reduce_after`, la secuencia del edge, los candidatos de ID, `reasons`, `STEPS_KEPT`, `flood_evidence`).
- Revisé los demás tests: ninguno más asumía el orden viejo. En los otros conflictos el inbox está vacío al registrar la marca, y las propiedades hacen `flush` antes de cada conflicto.

**Tarea 2. Tests nuevos**
- `tests/spec/test_store_projection_spec.py`:
  - `reduce_after`:
    - igual a `after_position` con el inbox vacío;
    - `None` mientras la fila de antes sigue en el inbox, y su posición al confirmarse; una fila posterior no la mueve;
    - en el mismo lote;
    - con la fila de antes en la cuarentena, con y sin filas en el journal;
    - tras reabrir el store;
    - en la migración 6, en la última posición.
  - El test del journal vacío comprueba ahora `reduce_after` `None` y después la posición.
  - `last_position()`, `event(event_id)`, `rolled_back` y `journal_rows`, también sobre una copia vieja repuesta: lee lo que hay y lo nuevo, mientras `journal_since` sigue dando `JournalCorrupted`.
- `tests/spec/test_reducer_live_rules_spec.py`:
  - Tope de mantenimiento por cada periodo de 24 h (ADV-0011-07):
    - una ventana diaria de 12 h cabe, también tres días seguidos;
    - una ventana a las 23 h no se concede;
    - 4 h y después 12 h a las 20 h caben enteras.
  - `LINK_REORDER_WINDOW` = 5 min:
    - un evento más viejo por 1, 60 o 299 s se ignora;
    - uno más viejo por 301 s, 1 h o 1 día se aplica;
    - un `restored` fechado en el futuro no congela el enlace;
    - la ventana cuenta por enlace.
  - Un P0 en conflicto que no es pánico no mueve el reloj (3 tipos). Un pánico en conflicto sí lo mueve, como uno normal.
  - El `incident_id` no se reusa tras un cierre, y un segundo reuso da otro ID más.
- `tests/spec/test_projection_hardening_spec.py` (nuevo, 21 tests):
  - Orden de reducción:
    - una marca que espera mientras su fila está en el inbox;
    - ADV-0011-01: un pánico en conflicto en el mismo lote después de un `close`;
    - una marca con la fila de antes en la cuarentena;
    - la base v5 migrada: las marcas van al final y abren `INCIDENT`.
  - IDs ocupados:
    - un derivado con el ID ocupado usa un candidato `{id}:{k}`: `derived_id_taken`, `DEGRADED`, y el reinicio no reescribe nada;
    - con todos los candidatos ocupados: `derived_id_exhausted`, `FAULT`, y la reducción sigue.
  - `reasons` vacío, y el presupuesto del store no entra en `reasons`.
  - Secuencia del edge con otra fuente en la secuencia máxima y en la secuencia 0 (se salta).
  - `tick`:
    - la fórmula del `event_id`;
    - un ID ocupado;
    - `False` con el store lleno (`REFUSED`).
  - §6.3 en vivo: el derivado de R-042 lleva el reloj anterior, y el `incident_id` reusado abre un incidente nuevo.
  - `steps` guarda los últimos 256.
  - Con la base vuelta atrás la proyección arranca con `FAULT` y reduce un pánico nuevo.
  - `IngestPipeline(..., edge=...)`: rechaza el `device_id` del edge, otro vehículo y otro tenant (`rejected_foreign` = 3). Sin `edge` sigue aceptando.
  - `flood_evidence(store, owner)` con una ventana de otro vehículo y con una propia.
  - Estado vivo igual al de replay con una ventana de inundación abierta y filas posteriores, también después de reiniciar.

**Tarea 3. `tests/spec/test_projection_properties_spec.py`**
- Quité del docstring la exclusión "por debajo del umbral … cuyo orden vivo puede diferir".
- Propiedad nueva `test_property_live_state_equals_replay_with_open_flood_windows`, con un presupuesto chico. Según las estadísticas de hypothesis, el 58 % de los ejemplos tienen evidencia provisional.
  - Comprueba vivo = replay = proyección nueva = después de reiniciar, sin derivados de la evidencia provisional, con INV-01 e INV-03.
  - Solo se salta la copia en un store nuevo con una ventana abierta: ese store no tiene los eventos agregados, y no es una cuestión de orden.

## Ambigüedades (S3B-43 en adelante)

- **S3B-43:** §6.5 (`reduction_stream`) sigue diciendo "justo después de la fila `after_position`", mientras §6.4 y ADR-0017 decisión 1 dicen `reduce_after`. Seguí `reduce_after`.
- **S3B-44:** "la última posición asignada en ese momento", cuando la fila de antes se confirma en el mismo `process_inbox` que filas posteriores. Lo interpreté como la posición de esa fila, no la del final del lote. La implementación coincide.
- **S3B-45:** la cuarentena no asigna posición. Interpreté la última posición del journal en ese momento, y 0 con el journal vacío.
- **S3B-46:** `last_position()` con el journal vacío es 0, y el inbox no cuenta.
- **S3B-47:** dónde busca `event(event_id)`. Fijé el journal, y `None` para un ID desconocido o para un P0 que solo quedó como anomalía. No fijé el inbox.
- **S3B-48:** no se dice si `k` empieza en 0 o en 1, ni en el `incident_id` (`evento:regla:k`) ni en los candidatos de un derivado (`{id}:{k}`). Los tests aceptan los dos.
- **S3B-49:** la fórmula del "siguiente candidato" de un tic no está escrita. Los tests solo exigen otro ID y `derived_id_taken`. `NS_TICK` se importa de `guardian_edge.projection`, y `boot` es el UUID canónico.
- **S3B-50:** la forma de `owner` y de `FloodWindow.vehicle`. Interpreté `(tenant_id, vehicle_id)`. Además, §6.5 escribe `reduction_stream(store)` sin `owner`.
- **S3B-51:** el plan no dice qué hace la proyección cuando el store rechaza un **derivado** (`REFUSED`); solo lo dice para el tic. No lo probé.
- **S3B-52:** no está claro si `steps` y el valor de `catch_up()` incluyen los pasos provisionales de la inundación, ni si `next_deadline()` usa el estado con la evidencia provisional. Interpreté que `next_deadline()` usa `state`. Los tests de inundación no dependen de `steps`.
- **S3B-53:** el borde exacto de 5 min no está fijado, ni si un evento viejo que se aplica actualiza `link_seen`. No se prueba ninguno de los dos. El plan tampoco nombra el módulo de `LINK_REORDER_WINDOW`; lo importé de `guardian_domain.reducer`.
- **S3B-54 (riesgo para ian):** como la ventana es una por motivo y la decide su primer evento agregado, una inundación de otro vehículo que abre la ventana primero hace que los `tamper.detected` agregados del propio vehículo dejen de contar como evidencia.
- **S3B-55:** interpreté que `offer` devuelve `False` en un rechazo `rejected_foreign`, como con la cola llena, y que otro `tenant_id` cuenta como "otro vehículo". La implementación coincide.
- **S3B-56:** no encontré cómo provocar desde afuera `derived_invalid` ni `edge_sequence_exhausted`. Tampoco probé la lectura en dos fases de `catch_up` (ADV-0011-56), porque necesita un escritor concurrente. Quedan sin test de especificación.

Una nota del store, observada como caja negra: con el presupuesto general lleno, el primer evento de un `device_id` nuevo recibe `REFUSED`, no `AGGREGATED`. Por eso la ventana de otro vehículo se arma con el mismo `device_id` que el relleno.

## Comandos y resultados reales

Antes de cada `uv` ejecuté `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`. No ejecuté mutación ni la suite de carga.

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:randomly tests/spec` antes de los cambios | `1 failed, 3037 passed, 1 skipped in 179.22s` (el fallo era el orden viejo) |
| `uv run ruff format tests/spec` | `2 files reformatted, 37 files left unchanged`; después, `39 files left unchanged` |
| `uv run ruff check tests/spec` | `All checks passed!` |
| `uv run ruff format --check tests/spec` | `39 files already formatted` |
| `uv run pytest -q --no-cov -p no:randomly tests/spec` sobre `57b57f9` | **`1 failed, 3090 passed, 1 skipped in 190.60s`** |

## Test que falla y por qué

- **`tests/spec/test_projection_hardening_spec.py::test_tick_id_taken_uses_another_candidate`**
  - Otro evento ocupa el `event_id` del próximo tic: `uuid5(NS_TICK, f"{device}:{boot}:{sequence}")`, desde otra fuente (`sim-device-66`).
  - La implementación usa otro ID para el tic (bien) y vence el plazo, pero `live.reasons` queda en `()`. Falla en `assert 'derived_id_taken' in ()`.
  - §6.5 dice "`derived_id_taken` (`DEGRADED`): otro evento ocupaba el `event_id` de un derivado **o de un tic** y se usó el siguiente candidato".
  - Para los derivados `reasons` sí informa `derived_id_taken`; para el tic no.
  - Creo que es un defecto de la implementación: el ID ocupado de un tic no llega a la salud (ADV-0011-53).

Siguiente paso sugerido: que un verificador distinto confirme el fallo del tic, y que ian decida S3B-54 y S3B-51.