# Informe del especificador: Sprint 3, PR B (proyección viva del reducer)

## 1. Resumen

He escrito los tests de aceptación del PR B usando solo la documentación:
- SPRINT-03-PLAN §4 y §6;
- ADR-0017, ADR-0016, ADR-0010, ADR-0011, ADR-0012 y ADR-0008;
- PROTOCOLO_EVENTOS, ESCENARIOS y METODOLOGIA §9.

Del código existente solo leí la API pública:
- `guardian_domain.state`, y las firmas y decisiones del reducer;
- `guardian_contracts`;
- las firmas públicas de `sqlite_store` y `runner`;
- los tests de `tests/spec/`, para copiar su estilo.

No leí ninguna implementación de las funcionalidades nuevas.

Lugar de trabajo:
- Worktree: `/tmp/claude-0/spec-s3b`.
- Rama local `spec/sprint-03-b`, creada desde `a5d4744`.
- No hice push.
- No toqué `/home/claude/truckbi-security`.

## 2. Commits

| Commit | Mensaje |
|---|---|
| `9945156` | `test(sprint-03): especificación del PR B, la proyección viva del reducer` |

Base: `a5d4744 docs(sprint-03): plan y ADR-0017 del PR B, la proyección viva del reducer`. En total son 14 archivos, con 3796 líneas añadidas y 5 borradas.

## 3. Archivos

### Nuevos (255 tests)

| Archivo | Tests | Qué especifica |
|---|---:|---|
| `tests/spec/test_clock_tick_spec.py` | 44 | **Contrato del evento `clock.tick`:**<br>- Esquema 1.2, solo con source `edge`. `due_at` es obligatorio, va en UTC y no admite campos extra.<br>- Las versiones 1.0 y 1.1 no son válidas; 1.2, 1.3 y 1.999 sí lo son.<br>- Está en el enum del esquema de escenarios.<br>- Es P1 y la compactación de latidos no lo toca. Tiene su fila en PROTOCOLO_EVENTOS.<br>**Efecto en el reducer:**<br>- No cuenta como evidencia y no hace nada si no hay nada pendiente.<br>- Puede vencer R-006, R-040 o R-009.<br>- Usa `occurred_at`, no `due_at`, y un tick viejo no hace retroceder el reloj.<br>- Al vencer, aplica primero seguridad y después salud, con una sola causa. |
| `tests/spec/test_deadline_spec.py` | 27 | **`next_deadline`:**<br>- Devuelve `None` cuando no hay plazos: estado inicial, ALERT, INCIDENT, sesiones, mantenimiento y puertas cerradas o STUCK.<br>- Fórmulas de R-006, R-040 y R-009, que dependen de la configuración.<br>- Cuando hay varios plazos, devuelve el más temprano. Es una función pura.<br>**Propiedades (hypothesis):**<br>- Un tick en el plazo produce una decisión; un tick 1 ms antes no.<br>- Sin plazo, ningún tick produce decisiones.<br>- Hacer tick en cada plazo termina. |
| `tests/spec/test_reducer_live_rules_spec.py` | 50 | **R-042:**<br>- Un pánico en conflicto aplica R-001 y R-042.<br>- Los demás tipos P0 en conflicto solo aplican R-042.<br>- Un cierre, un mantenimiento, una autenticación o una configuración en conflicto no se aplican.<br>- El daño persiste después de R-041 y está acotado.<br>**R-043:** ocurre al llegar a 32 puertas abiertas.<br>**Puertas STUCK:** una puerta STUCK sale de `doors_open` y deja sitio.<br>**Tope de mantenimiento en 24 h:**<br>- El periodo es deslizante y una ventana que no cabe se recorta.<br>- Casos de 36 h, de ventanas solapadas y de configuración.<br>- Cuenta también las ventanas expulsadas por el límite de 32 y las ventanas ya vencidas. |
| `tests/spec/test_store_projection_spec.py` | 51 | **Migración 6:**<br>- `LATEST_VERSION == 6` y `after_position` aparece en el SQL.<br>- Un store v5 real (fixture) se migra.<br>**`journal_since`:**<br>- Orden de commit, con dispositivos intercalados y filtrado por posición.<br>- Excluye el inbox y sobrevive a reabrir el store y a la compactación.<br>- Un store revertido lanza `JournalCorrupted`. Todos los tipos de evento hacen ida y vuelta.<br>**`p0_conflict_marks`:** `after_position` es 0 si el journal está vacío o la posición de la última fila; también `event_id_reused`, reapertura y objetos frozen.<br>**`has_event`.** |
| `tests/spec/test_projection_spec.py` | 58 | **`reduction_stream`:** marcas de conflicto, evidencia sintética de flood, filas derivadas omitidas y vehículo ajeno.<br>**`LiveProjection`:**<br>- Construcción y `catch_up`.<br>- Sobre de los derivados: fórmula `uuid5`, causa, correlación, reloj y `sequence`.<br>- Mapeo de cada tipo de decisión.<br>- INV-01: solo tipos permitidos; no hay puerto de salida ni imports de red (comprobado con AST).<br>- Reinicio. El derivado que falta se escribe una sola vez.<br>- Fallo antes y después del commit en los pasos 1, 2, 3 y 5.<br>- La proyección viva es igual a la reproducción en un store nuevo.<br>- Pánico en conflicto, colisión de `event_id_reused` y flood en vivo.<br>- Ticks.<br>**`store_health`** con un store de pega y con stores reales: devuelve el peor estado y no entra en el hash. |
| `tests/spec/test_projection_properties_spec.py` | 5 | **Propiedades con hypothesis:**<br>- INV-04: la proyección viva es igual a la reproducción, también con reinicios, ticks, conflictos y cierres.<br>- Las mismas entradas dan el mismo resultado.<br>- INV-02: un sufijo de pérdida de señal nunca produce una alerta; un historial solo de señal no alerta y no escribe ticks.<br>- Los ticks se escriben solo cuando vencen.<br>- Las comprobaciones INV-01 e INV-03 van dentro de cada ejecución. |
| `tests/spec/test_runner_live_spec.py` | 20 | **Runner:**<br>- `RunReport.live_state_hash` y `live_health`.<br>- En cada escenario, la proyección viva es igual a la reproducción y el escenario pasa; S11 y S12.<br>- El runner hace tick en el plazo y no hace tick si no hay plazo.<br>- El journal incluye los derivados; las reproducciones dan el mismo journal.<br>- En S10, un tick detecta la puerta atascada. |
| `tests/spec/fixtures/store_v5/journal.db`, `journal.db.writer`, `regenerate.py` | — | Store v5 generado con el código del PR A, para probar la migración 6. Los `.db` están en `.gitignore` y los añadí con `git add -f`. Su contenido es sintético: tres igniciones, dos pánicos en conflicto (uno con el journal vacío y otro tras tres filas) y un conflicto no P0. |

### Existentes que he modificado (lo pedía el contrato nuevo)

| Archivo | Cambio | Motivo |
|---|---|---|
| `tests/spec/conftest.py` | Añade `VALID_PAYLOADS["clock.tick"]` y `CLOCK_TICK_VERSION = "1.2"`. `make_event` usa 1.2 para `clock.tick`. Añade el kit vivo: fixture `lk`, `LiveFeed` y otros helpers. | Los tests de contratos parametrizados por tipo (`test_contracts_parse_spec`, `test_contracts_inv07_spec`, `test_contracts_fuzz_spec`, `test_contracts_scenario_spec` y `test_journal_store_spec::test_replay_round_trips_every_event_type`) recorren el catálogo del esquema. Necesitan un ejemplo válido de `clock.tick` en 1.2. Con esto **no hizo falta tocar esos archivos**. |
| `tests/spec/test_contracts_event_spec.py` | `test_no_event_type_names_a_vehicle_actuation_inv01` ahora compara por prefijo de palabra, no por subcadena. Añado el test de control `test_actuation_word_check_still_catches_real_names`. | Con la comparación por subcadena, `clock.tick` daba un falso positivo porque contiene "lock". La comprobación **no se debilita**: el control demuestra que `door.lock`, `engine.cut`, `immobilizer.*` y similares se siguen rechazando. |
| `tests/spec/test_journal_priority_spec.py` | La `HAND_TABLE` gana `clock.tick` como P1. | Lo pide el contrato. Ahora falla porque la tabla de ADR-0012 todavía no lista `clock.tick` (ver S3B-19). |
| `tests/spec/test_reducer_rules_spec.py` | `EXPECTED_RULES` gana R-042 y R-043, ambas de salud. | Lo pide el contrato (tabla de reglas del plan §6). |

No he tocado `test_contracts_parse_spec`, `test_contracts_inv07_spec`, `test_contracts_fuzz_spec`, `test_contracts_scenario_spec` ni `test_journal_store_spec`. Se actualizan solos a través del conftest. Con la referencia aplicada pasan todos; el resultado está en la sección 4.

## 4. Comandos y resultados reales

Antes de cada `uv` ejecuté `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`. No ejecuté mutación ni la suite de carga.

| Comando | Resultado |
|---|---|
| `uv run ruff check tests/spec` | `All checks passed!` |
| `uv run ruff format --check tests/spec` | `38 files already formatted` |
| `uv run pytest --collect-only -q tests/spec/<archivo>.py` (por archivo) | 44, 27, 50, 51, 58, 5 y 20 tests (255 en total) |
| `uv run pytest -q -p no:cacheprovider tests/spec` sobre `9945156`, **sin implementación** | **`165 failed, 2757 passed, 1 skipped, 64 errors in 150.56s`** |
| La misma suite, en el estado anterior al ajuste de door-z | `164 failed, 2758 passed, 1 skipped, 64 errors in 146.6s` |

Desglose de fallos y errores de la última ejecución:

| Archivo | Fallos o errores | Por qué |
|---|---|---|
| `test_clock_tick_spec.py` | 25 F + 1 E | El esquema y el reducer todavía no conocen `clock.tick`. |
| `test_deadline_spec.py` | 27 F | `next_deadline` no existe. |
| `test_reducer_live_rules_spec.py` | 40 F | R-042, R-043, STUCK y tope de mantenimiento. Los 10 que pasan son controles que también deben cumplirse en el PR A, por ejemplo: límite de 32, reabrir una puerta ya abierta, segunda ventana corta y ventana rechazada. |
| `test_store_projection_spec.py` | 50 F | Migración 6 y funciones nuevas del store. Pasa el control `test_fixture_is_a_version_5_store`. |
| `test_projection_spec.py` | 58 E | El módulo `guardian_edge.projection` no existe y falla al importarse en la fixture. |
| `test_projection_properties_spec.py` | 5 E | Ídem. |
| `test_runner_live_spec.py` | 18 F | Faltan los campos nuevos de RunReport y los ticks. Pasan 2 controles: sin plazo no hay tick, y las reproducciones dan el mismo journal. |
| `test_journal_priority_spec.py` | 2 F | `test_hand_copy_matches_the_adr_document` y `test_adr_table_covers_exactly_the_schema_enum`. Falta `clock.tick` en ADR-0012 y en el esquema (S3B-19). |
| `test_reducer_rules_spec.py` | 3 F | La tabla de reglas no incluye R-042 ni R-043. |

Ningún test de los archivos que ya existían falla, salvo los dos ficheros actualizados de la tabla anterior.

La diferencia de +1 fallo entre las dos ejecuciones se debe a que reforcé `test_stuck_door_leaves_doors_open_and_makes_room` con una puerta `door-z`. La versión anterior también pasaba en el PR A, así que no distinguía "STUCK sale de `doors_open`" del "desalojo por el límite de 32".

**Comprobación contra una implementación de referencia mía.** La escribí solo en `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/ref-b/`, nunca en el repo. Es parcial:
- esquema y retención de `clock.tick`;
- migración 6 y funciones nuevas del store;
- una `projection.py` de referencia con un `next_deadline` por fuerza bruta;
- en el reducer, `clock.tick` se trata como un evento neutro. No implementa R-042, R-043, STUCK ni el tope.

Resultados:

| Comando | Resultado |
|---|---|
| `pytest tests/spec/test_store_projection_spec.py` | 52 de 52 pasan (la copia de referencia tenía un caso parametrizado más que la versión final) |
| `pytest tests/spec/test_projection_spec.py` | 56 pasan y 2 fallan, ambos esperados: la referencia no tiene R-042 y reproduce la colisión de S3B-17 |
| Specs de contratos y journal parcheados | 1900 pasan |
| `pytest tests/spec/test_projection_properties_spec.py -x` | `5 passed in 30.02s` |

mypy da errores `attr-defined` por las APIs que aún no existen. Es lo esperado, y mypy solo está configurado para los paquetes, no para los tests.

## 5. Ambigüedades (S3B-NN)

Las marcadas con **(ian)** solo las puede decidir ian. En el resto he elegido la lectura que me parece más directa del documento; el test que depende de cada una lo dice en su docstring.

### Con test

- **S3B-01**: `clock.tick` exige `schema_version` ≥ 1.2; con 1.0 y 1.1 no es válido. La nota del autor sobre §6.2 lo confirma. Consecuencia: la fuente simulada emite 1.0, así que los ticks de los escenarios deben ir en 1.2. Los tests lo exigen.
- **S3B-02**: el esquema de escenarios acepta `clock.tick` con source `edge`. También lo confirma la nota del autor.
- **S3B-03**: importo `next_deadline` desde `guardian_domain.reducer`. El plan no dice el módulo exacto; si va en otro, solo cambia el import.
- **S3B-04**: límites del plazo. Supongo que algo vence cuando `t ≥ deadline`: un tick en el plazo exacto decide y uno 1 ms antes no. Esto contradice la lectura S3-07 del PR A, que usaba `>`. Hay que alinear las dos.
- **S3B-05**: reabrir una puerta que ya está abierta no cuenta como puerta nueva para R-043.
- **S3B-06**: cuando `doors_open` deja de estar lleno, la salud vuelve a HEALTHY por R-043. Supongo que lo hace por la propia regla y no por otra.
- **S3B-07**: el periodo de 24 h del tope de mantenimiento es deslizante y mira hacia atrás `(t-24h, t]`, no un día de calendario.
- **S3B-08 (ian)**: dos ventanas de mantenimiento solapadas consumen el tope como **suma** de lo concedido, no como unión del tiempo cubierto. Es la lectura más estricta, la que va en la dirección segura, pero cambia cuánto mantenimiento real se permite.
- **S3B-09**: `JournalEntry` y `ConflictMark` son inmutables (dataclass frozen).
- **S3B-10**: un conflicto que llega con el journal vacío tiene `after_position = 0`.
- **S3B-11**: `has_event` lanza `TypeError` si recibe algo que no es un `UUID`.
- **S3B-12**: `NS_DERIVED` y `store_health` viven en `guardian_edge.projection`.
- **S3B-13 (ian)**: `reduction_stream(store)` no recibe la identidad del vehículo; el primer evento fija el dueño y los eventos de otro vehículo se omiten. Riesgo: si el primer evento del journal es ajeno, la proyección se ata al vehículo equivocado. Una alternativa es pasar la identidad explícitamente.
- **S3B-14 (ian)**: los derivados usan `sequence = next_sequence(edge.device_id)`. Si el `device_id` del edge coincide con el de una fuente, sus secuencias chocan. Los tests usan un `device_id` de edge distinto (`sim-edge-01`) y lo exigen. Hay que decidir si se prohíbe compartirlo o si se define otro espacio de secuencias.
- **S3B-15**: en la evidencia sintética de flood, el `kind` del payload es el motivo de la ventana. El `source` no está especificado y los tests no lo fijan.
- **S3B-16**: no está claro si los derivados que faltan los escribe el constructor de `LiveProjection` o el primer `catch_up`. Los tests solo exigen que después de `catch_up` estén escritos exactamente una vez.
- **S3B-17 (ian)**: un conflicto `event_id_reused` reutiliza el `event_id` de un evento ya proyectado. Con `uuid5(NS_DERIVED, f"{cause}:{i}")`, los derivados del conflicto **colisionan** con los del original, y `has_event` haría saltar el paso. El test exige que el R-042 del conflicto deje rastro de todos modos. La fórmula de ID necesita desambiguarse, por ejemplo incluyendo la posición o un marcador de conflicto.
- **S3B-18**: `store_health` devuelve todos los motivos, sin un orden fijado. Los tests comparan conjuntos.
- **S3B-19 (ian)**: hay que añadir `clock.tick` a la fila P1 de ADR-0012, que es un ADR aceptado. Mientras no se haga, fallan los dos tests de `test_journal_priority_spec.py`. Modificar un ADR aceptado requiere la decisión de ian.
- **S3B-20**: el `event_id` de los `clock.tick` que escribe la proyección o el runner es determinista, porque las reproducciones dan el mismo journal. El plan no da su fórmula; los tests solo exigen ese determinismo.
- **S3B-21 (ian)**: el `at_seconds` de una transición causada por un tick. En S10 el escenario espera 140, pero el tick se dispara en el plazo, que es 130. Hay que decidir si el escenario anota la hora del tick o si ESCENARIOS se corrige. El test `_suspicious_then_quiet` comprueba que el tick sale en el plazo (610).
- **S3B-22**: `RunReport.journal` incluye los derivados y los ticks. Esto afecta a los `journal_checks` de los escenarios del Sprint 2. Los tests de esos escenarios siguen pasando, pero cualquier check que cuente filas puede cambiar.

### Sin test (detectadas, sin especificar)

- **S3B-23**: no está definido qué pasa con un evento que no es P0 y llega con `conflict=True`. Supongo que se ignora, pero no lo exijo.
- **S3B-24 (ian)**: tampoco está definido el caso de un tipo P0 derivado (por ejemplo `incident.opened`) que aparece en conflicto.
- **S3B-25**: no está claro si un evento en conflicto mueve el reloj de reglas.
- **S3B-26 (ian)**: no está claro si la ventana de mantenimiento del contexto inicial cuenta para el tope.
- **S3B-27**: queda abierto si cerrar antes de tiempo una ventana de mantenimiento devuelve tiempo al tope, y qué pasa si se reutiliza un `window_id`.
- **S3B-28**: no está fijado el `security_state` de un `incident.updated` derivado. Solo exijo RECOVERY o NORMAL para los incidentes cerrados.
- **S3B-29 (ian)**: la regla de ingesta `causation_id ∈ source_event_ids` choca con R-009 y con las actualizaciones causadas por acciones, cuya causa no es una evidencia.
- **S3B-30 (ian)**: alcance de la trazabilidad de INV-03 hacia las anomalías y la evidencia sintética de flood.
- **S3B-31**: no está definido el comportamiento de `LiveProjection` sobre un store revertido: si lanza un error o arranca en FAULT.
- **S3B-32 (ian)**: hay que decidir si cambia el `rule_version` de R-002 y R-040 por el tope y el STUCK.
- **S3B-33**: no está definido qué pasa con las marcas de conflicto de una identidad ajena.
- **S3B-34**: el `since` de una puerta antigua usa el reloj de reglas, no `occurred_at`.
- **S3B-35**: el fixture binario está forzado en git a pesar de `.gitignore`. `regenerate.py` permite regenerarlo.
- **S3B-36**: no está fijado el valor que devuelve `catch_up` cuando se omiten filas (derivadas o ajenas).

## 6. Riesgos que quedan

- Algunos tests de R-042, R-043, STUCK y del tope de mantenimiento no se han ejecutado contra ninguna implementación que los cumpla. Podrían tener errores de expectativa que solo aparecerán con la implementación real. Los 10 controles que pasan en el PR A dan cierta confianza en los helpers.
- La implementación de referencia es parcial: sin R-042, R-043, STUCK ni tope, y con un `next_deadline` por fuerza bruta. Solo valida la parte del store, la proyección y las propiedades.
- S3B-17 y S3B-19 harán fallar tests hasta que ian decida.
- Los tests de propiedades tardan unos 30 s; con un `max_examples` mayor podrían acercarse al límite de la CI.

## 7. Siguiente paso

El autor implementa el PR B contra estos tests. Después, verificadores adversariales distintos revisan según METODOLOGIA §3. Antes conviene que ian resuelva las ambigüedades marcadas (ian), sobre todo S3B-08, S3B-13, S3B-14, S3B-17, S3B-19 y S3B-21.
