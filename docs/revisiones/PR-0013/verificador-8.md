# Verificador 8 de PR-0013

**Fecha:** 2026-12-03
**Rama:** `feat/sprint-04-outbox-sync`, HEAD 4ac004a (corrección de V7-0013-01 y V7-0013-02). Revisé `git show 4ac004a` completo.
**Rol:** verificador independiente. No escribí el código ni encontré los hallazgos. No toqué código de producción ni tests existentes, y no hice commits.
**Tests nuevos:** `tests/adversarial/test_verif8_0013.py` (sin commit): 10 pasan y 9 son `xfail(strict=True)`. Comprobé con `--runxfail` que cada xfail falla en la aserción del defecto y no antes.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V7-0013-01 | **VERIFICADO** el defecto. El test de precondición del verificador 7 está en rojo (ver abajo). La corrección no tiene test L1/L2 de la proyección: el mutante que la quita sobrevive a todo menos `tests/adversarial` (V8-0013-03) |
| V7-0013-02 | **VERIFICADO** en los 7 casos del verificador 7. Siguen sin verse otras cargas automáticas (V8-0013-02) |
| R29 | El texto nuevo coincide con lo que propuso el verificador 7. Aceptarlo lo decide ian |

Hallazgos nuevos:

- **V8-0013-01 (Baja, CONFIRMADO).** `_free_tick_id` tampoco mira `outbox_marks`: el `clock.tick` del edge toma el id de una marca, recibe `CONFLICT event_id_reused`, deja una anomalía a nombre del edge y pierde una secuencia. Sin bucle.
- **V8-0013-02 (Baja, CONFIRMADO en el test; el sitio actual cumple).** El chequeo de red del sitio sigue siendo una lista negativa. No ve 8 formas de carga automática, entre ellas un `<link>` después de un `<a>` en la misma línea y `src={"https://…"}` de Astro.
- **V8-0013-03 (Baja, CONFIRMADO).** Ningún test L1 ni L2 cubre el cambio de `_resolve`. El mutante sin `and candidate_id not in marks` pasa las 4704 pruebas de unit, spec, integration, e2e, invariants y security. Solo lo matan los tests adversariales.

Ninguno abre un camino a actuadores.

## Comandos ejecutados y resultados reales

Antes de cada `uv run` ejecuté `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run pytest tests/adversarial/test_verif7_0013.py tests/adversarial/test_verif6_0013.py tests/invariants/test_inv01_no_actuation.py tests/unit/adapters/test_sqlite_store_outbox.py -rxXf` | **1 failed**, 148 passed, 3 xfailed. Falla `test_v7_0013_01_precondition_the_mark_holds_the_derived_id` (`assert reused`, recibe `[]`). Los 3 xfail son los de V6 ya conocidos |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-report=term-missing:skip-covered --cov-fail-under=100 -p no:randomly` | 4456 passed, 1 skipped. Cobertura **100,00 %** (4575 líneas, 1212 ramas, 0 sin cubrir) |
| `uv run pytest tests/integration tests/e2e tests/invariants tests/adversarial tests/security` | **1 failed**, 597 passed, 30 xfailed. El fallo es el mismo test de precondición. Cuadra con el verificador 7 (579 passed, 30 xfailed): +8 tests de V7 que dejaron de ser xfail y pasan, +10 pasan y +9 xfail de este verificador, y 1 test de V7 que antes pasaba y ahora falla |
| `uv run pytest tests/adversarial/test_verif8_0013.py` | 10 passed, 9 xfailed |
| `uv run pytest tests/adversarial/test_verif8_0013.py --runxfail` | 9 failed, 10 passed. Cada fallo es la aserción del defecto (detalle en cada hallazgo) |
| Mutante 1 (scratchpad, sin tocar el repo): `occupied` devuelve las marcas vacías. `pytest tests/adversarial/test_verif8_0013.py -k v7_01` | Fallan los 5 tests de V7-0013-01 de este verificador: detectan si se quita la corrección |
| Mutante 2 (scratchpad): `_resolve` sin `and candidate_id not in marks`. `pytest tests/unit tests/spec tests/integration tests/e2e tests/invariants tests/security` | **4704 passed, 1 skipped**: el mutante sobrevive (V8-0013-03) |
| `uv run ruff check`, `ruff format --check` en `test_verif8_0013.py` | sin errores |
| `uv run mypy tests/adversarial/test_verif8_0013.py` | solo `import-not-found` de `_support.events`, el mismo que dan `test_verif6_0013.py` y `test_verif7_0013.py` desde la raíz |

Los mutantes se aplicaron en tiempo de ejecución con un plugin de pytest en el scratchpad (`-p`, con `PYTHONPATH` al scratchpad), sin modificar archivos del repo. No corrí mutmut completo ni carga: no forman parte de esta verificación.

**Los tests no se debilitaron.** En `tests/`, el diff de 4ac004a:

- En `test_verif7_0013.py` solo quita los 5 decoradores `xfail` de V7-0013-01 y -02, con sus motivos. No cambia ninguna aserción.
- En `test_inv01_no_actuation.py` amplía `NETWORK_CALL`: las alternativas anteriores siguen y se agregan otras. También ancla `ALLOWED_SITE_LOADS`, que ahora borra menos que antes, y agrega aserciones a `test_static_site_check_detects_a_network_call`. La alternativa `<link\b[^>]*\bhref…` se reemplaza por `^(?:(?!<a\b).)*?\bhref…`. Una línea con `<link … href=//…>` y sin `<a` antes sigue marcándose. El caso de un `<a>` antes del `<link>` en la misma línea tampoco lo veía la versión anterior, porque exigía `<link` y `href` sin `>` entre ellos, así que no es una regresión. Es V8-0013-02.
- Agrega 2 tests unitarios del store.

`test_verif6_0013.py`, `test_adv_0013_abdf.py` y `test_adv_0013_ceg.py` no cambian.

## Verificación por hallazgo

### V7-0013-01: VERIFICADO el defecto

**El defecto está cerrado.** Pasan los dos tests que eran xfail:

- `test_v7_0013_01_the_incident_is_written_when_a_mark_holds_its_id`;
- `test_v7_0013_01_anomalies_do_not_grow_with_each_catch_up`.

Lo confirmé además con tests propios, que pasan:

- `test_v8_v7_01_the_mark_holds_the_derived_id_and_the_incident_moves_on`:
  - la única marca tiene el id `uuid5(NS_DERIVED, f"{A}:0")`, el candidato 0, así que el escenario sigue ocurriendo;
  - hay un solo `incident.created` de A, con el candidato 1;
  - no hay anomalías a nombre del edge;
  - no aparece `edge_sequence_exhausted` y sí `derived_id_taken` (DEGRADED);
  - las anomalías no crecen tras 3 `catch_up`.
- `test_v8_v7_01_the_outbox_drains_and_the_cloud_gets_one_incident`: el lote no repite ids. Tras sincronizar con la nube mock real por HTTP queda `pending=0` y `held_invalid=0`, sin `protocol_error`, y llega un solo `incident.created` con causa A.
- `test_v8_v7_01_marks_on_several_candidates[2, 7]`: con marcas en los primeros 2 o 7 candidatos, el derivado toma el siguiente libre.
- `test_v8_v7_01_all_candidates_marked_is_derived_id_exhausted`: con los 8 candidatos (`_ID_ATTEMPTS`) tomados por marcas, el derivado no se escribe y queda `derived_id_exhausted` (FAULT), sin bucle ni anomalías del edge. Es el mismo comportamiento que con 8 filas del journal (V4-0011-02), no algo nuevo.

Revisé también:

- `present()` cambió de semántica: ahora incluye marcas. En producción no lo llama nadie, solo los tests (`grep`).
- Para la base sin outbox, `_SQL_PRESENT_IDS` pasó a parámetros con nombre. La cubren los tests unitarios: cobertura al 100 %.
- Si una marca aparece entre `_resolve` y `receive`, `_again` vuelve a llamar a `_resolve`, que ahora la ve y pasa al candidato siguiente.

**El test de precondición del verificador 7 está en rojo.** `test_v7_0013_01_precondition_the_mark_holds_the_derived_id` afirmaba `assert reused`, que hubiera anomalías `event_id_reused` del edge. Eso era un síntoma del defecto, no una precondición del escenario. Con la corrección no hay anomalías y el test falla en `assert reused` (`assert []`). La parte de la precondición que sí importa, `marks == 1`, se sigue cumpliendo, y la compruebo con más precisión en `test_v8_v7_01_the_mark_holds_the_derived_id_and_the_incident_moves_on` (`_mark_ids == {candidato 0}`). Ese test podría reemplazarlo. Con ese test en rojo la suite adversarial no está verde. Solo ian puede declararlo inválido (METODOLOGIA §3.3). No lo cierro ni lo marco.

**Lo que no se hizo:** las defensas que proponía el verificador 7 para V7-0013-01:

- no reintentar con el mismo id un derivado que recibe `event_id_reused`;
- poner tope a las anomalías `event_id_reused` del propio edge.

Hoy no hacen falta para este camino, pero el `clock.tick` muestra que el mismo patrón sigue abierto en otro lugar (V8-0013-01).

### V7-0013-02: VERIFICADO en los 7 casos

- Pasan sin `xfail`:
  - `test_v7_0013_02_multiline_link_is_seen`;
  - los 2 casos de `test_v7_0013_02_allowed_host_prefix_does_not_hide_another_host`;
  - los 4 de `test_v7_0013_02_other_automatic_loads_are_seen`.
- Pasan `test_static_site_makes_no_network_calls` con el sitio actual y `test_static_site_check_detects_a_network_call` con las aserciones nuevas.
- El anclaje del host funciona: `fonts.googleapis.com.x`, `fonts.gstatic.com@x` y `fonts.googleapis.com:443@x` no se borran, porque `:` y `@` no están en el lookahead. `?` y `#` sí se borran, pero en ese caso el host sigue siendo Google.
- `test_v8_v7_02_cases_of_verifier_7_and_neighbours_are_seen`: una carga permitida seguida de otra no permitida en la misma línea, `url()` sin comillas y `@import url(…)` se detectan.
- No es la inversión a lista positiva que propusieron los verificadores 6 y 7 ("fallar ante toda URL absoluta cuyo host no sea exactamente Google, salvo `<a href>`…"). Sigue siendo una lista negativa, más larga. Los huecos que quedan están en V8-0013-02.

### R29

El texto nuevo de `docs/seguridad/REGISTRO_RIESGOS.md` coincide palabra por palabra con la propuesta del verificador 7. Solo agrega "(Sprint 3, solo simulación)" y la referencia "(V6-0013-03, texto según el verificador 7)", y en la columna de tests cita `test_verif7_0013.py`. Los dos tests que lo describen pasan:

- `test_v7_r29_event_id_reused_upgrade_leaves_two_held_and_no_panic_in_the_cloud`;
- `test_v7_r29_also_covers_a_sequence_reused_p0_whose_id_was_taken_later`.

Queda igual que antes:

- el motivo del xfail `test_v6_0013_03_upgrade_syncs_one_traceable_incident` sigue viejo (la I1 del verificador 7);
- la probabilidad y el impacto (Baja/Baja) siguen igual;
- el estado sigue "Pendiente de ian". No me corresponde aceptarlo.

### Camino a actuadores

La corrección cambia una consulta de lectura del store, la elección de id en `_resolve`, una expresión regular de un test y documentación. No agrega actuación, órdenes al Teltonika, escrituras CAN ni llamadas a inmovilización. INV-01 está en verde.

## Hallazgos nuevos

### V8-0013-01: el `clock.tick` del edge toma el `event_id` de una marca

- **Severidad:** Baja.
- **Enfoque:** fallas de persistencia, órdenes de eventos adversos.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `apps/edge/src/guardian_edge/projection.py`, `_free_tick_id`. Solo mira `has_event` (`_SQL_HAS_EVENT`, que lee journal e inbox) e `is_aggregated`, no `outbox_marks`.
- **Mecanismo:**
  1. El id del tic es público y determinista: `uuid5(NS_TICK, f"{device_id}:{boot_id}:{sequence}")`.
  2. Una fuente manda un P0 con ese id y una secuencia ya usada. Queda una marca que sale con ese id.
  3. `tick()` elige ese id (lo ve libre), y `receive` responde `CONFLICT event_id_reused`. Queda una anomalía con el `device_id` del edge y el tic se salta a la secuencia siguiente (`continue`).
  4. Para la secuencia siguiente el id es otro, así que el tic se escribe. No hay bucle ni crecimiento sin tope. Cada marca plantada cuesta una anomalía y una secuencia.
- **Reproducción:** `tests/adversarial/test_verif8_0013.py`.
  - `test_v8_0013_01_precondition_the_tick_is_written_after_skipping` pasa: el tic queda con la secuencia `s+1`.
  - `test_v8_0013_01_the_tick_does_not_take_the_id_of_a_mark`, `xfail(strict=True)`. Con `--runxfail` falla en `assert _own_anomalies(store) == []` y recibe `['event_id_reused']`.
- **Impacto:**
  - El plazo se cumple igual.
  - Queda en `anomalies` un `event_id_reused` atribuido al propio edge, que confunde la revisión humana: parece que el edge repitió un id.
  - Es la misma incoherencia que V7-0013-01 corrigió solo para los derivados.
  - Hacen falta 64 marcas plantadas en secuencias consecutivas para llegar a `edge_sequence_exhausted` en un tic.
- **Corrección propuesta:** que `_free_tick_id` use la misma lectura que `_resolve` (`occupied`) o una `has_event` que, con outbox, también mire `outbox_marks`.

### V8-0013-02: el chequeo de red del sitio no ve otras cargas automáticas

- **Severidad:** Baja.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO en el test. El sitio actual no carga nada fuera de Google Fonts.
- **Ubicación:** `tests/invariants/test_inv01_no_actuation.py`, `NETWORK_CALL`.
- **Reproducción:** `test_v8_0013_02_other_automatic_loads_are_seen`, 8 casos, todos `xfail(strict=True)`. Uso la misma lectura que el test de INV-01: línea a línea, con las fuentes de Google quitadas. Con `--runxfail` los 8 fallan en `assert _flags(line)` (`False`):
  1. `<a href="/">Inicio</a><link rel="stylesheet" href="https://example.invalid/s.css">`: el lookahead negativo `(?!<a\b)` apaga la regla de `href` para todo lo que viene después de un `<a` en la misma línea.
  2. `<img src={"https://example.invalid/p.gif"} alt="" />`: la expresión de Astro/JSX. La regla de `src` no admite `{`, la de `href` sí.
  3. `srcset="/a.png 1x, https://example.invalid/b.png 2x"`: la URL absoluta no es la primera.
  4. `background-image: image-set("https://example.invalid/a.png" 1x)`, sin `url()`.
  5. `new Audio("https://example.invalid/a.mp3")`.
  6. `new Worker("https://example.invalid/w.js")`.
  7. `<script>location.replace("https://example.invalid/")</script>`: una navegación automática, equivalente al `meta refresh`, que sí se detecta.
  8. `<body background="https://example.invalid/p.gif">`.
- **Impacto:** el sitio está fuera del camino del vehículo y no es Python. Lo que se pierde es que el test cumpla la decisión de ian ("su código no puede hacer ninguna llamada de red"). Cada ronda de verificación encontró formas nuevas (V6-0013-04, V7-0013-02, esta), lo que muestra que una lista negativa no converge.
- **Corrección propuesta:** la de los verificadores 6 y 7. Fallar ante toda URL absoluta (`https?://` o `//host`) en el texto completo del archivo, salvo dos excepciones:
  - que el host, analizado como URL, sea exactamente `fonts.googleapis.com` o `fonts.gstatic.com`;
  - que esté en una lista explícita de excepciones (`<a href>` de una línea, datos de texto declarados, como `costs.ts`).

  Mantener además la lista negativa de API (`fetch`, `WebSocket`…), que no lleva URL literal.

### V8-0013-03: la corrección de `_resolve` no tiene test L1 ni L2

- **Severidad:** Baja.
- **Enfoque:** tests que no verifican nada (METODOLOGIA §2, G08).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `apps/edge/src/guardian_edge/projection.py`, `_resolve`, la condición `and candidate_id not in marks`;
  - `pyproject.toml` `[tool.mutmut]`, donde la selección de tests es `tests/unit` y `tests/spec`.
- **Reproducción:** mutante aplicado en tiempo de ejecución (plugin en el scratchpad, sin tocar el repo) que quita esa condición:
  - `pytest tests/unit tests/spec tests/integration tests/e2e tests/invariants tests/security`: 4704 passed, 1 skipped. Sobrevive.
  - Solo lo matan los tests adversariales (`test_verif7_0013.py` y `test_verif8_0013.py`, 5 de este archivo).
  - Los 2 tests unitarios nuevos solo prueban `SqliteEventStore.occupied`/`present`, no la proyección.
- **Impacto:**
  - mutmut (G08) contaría este mutante como sobreviviente;
  - la cobertura al 100 % no lo detecta, porque la línea y la rama se ejecutan igual;
  - una regresión de V7-0013-01 solo la vería la suite adversarial.
- **Corrección propuesta:** un test L1 en `tests/unit/edge` (proyección con un store real y una marca en el candidato 0, que espere el candidato 1) y uno L2 de proyección más sincronización, sin depender de los archivos adversariales.

## Observaciones (Info, sin test)

- **I1.** En `docs/revisiones/PR-0013.md`, la sección nueva "Test que falla y espera a ian" se insertó en medio de la lista "Tests que siguen `xfail`". Con eso, `test_adv_0013_03_…` y `test_adv_0013_06_…` (que siguen xfail) quedan bajo el título equivocado.
- **I2.** La fila de V7-0013-02 en `PR-0013.md` dice que `ALLOWED_SITE_LOADS` "exige que el host termine en `.com`". Lo que hace el código es exigir que después de `.com` venga uno de `/ " ' ` ? # espacio ) >` o el fin de línea. El efecto es el buscado, pero la descripción no es exacta.
- **I3.** Siguen sin implementarse las defensas en profundidad del outbox que pidieron los verificadores 6 y 7: un lote sin `event_id` repetidos y marcas por fila.

## Lo que intenté y no encontró problema

- Marcas en 1, 2, 7 y 8 candidatos de un derivado: con 1 a 7 se elige el siguiente libre, y con 8 queda `derived_id_exhausted`, sin bucle.
- Que el outbox repita un id tras la corrección: no ocurre, y se vacía contra la nube real sin `protocol_error`.
- Que la corrección dependa de algo distinto de la marca: el mutante 1 (`occupied` sin marcas) hace fallar los 5 tests de V7-0013-01 de este archivo.
- Un host permitido seguido de `:`, `@` o `.` para saltar el anclaje: se detecta.
- La cobertura del store sin outbox (`_SQL_PRESENT_IDS` con parámetros con nombre): 100 %.

## Lo que no pude revisar

- mutmut completo y carga: no forman parte de esta verificación. El mutante de V8-0013-03 lo construí a mano.
- El sitio compilado (`dist/`): el test de INV-01 solo mira `src/`, y yo también.

## Riesgos que quedan

- La suite adversarial tiene un test en rojo (`test_v7_0013_01_precondition_…`) hasta que ian decida.
- V8-0013-01: anomalías atribuidas al edge por marcas plantadas en ids de tic.
- V8-0013-02: el chequeo de red del sitio sigue prometiendo más de lo que comprueba.
- V8-0013-03: una regresión de V7-0013-01 solo la detecta la suite adversarial, no la mutación.
- R29, pendiente de ian.

## Archivos

- `tests/adversarial/test_verif8_0013.py` (nuevo, sin commit)
- `docs/revisiones/PR-0013/verificador-8.md` (este informe)
