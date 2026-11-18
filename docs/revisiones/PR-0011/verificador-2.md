# Verificación de PR-0011 (Sprint 3, PR B): verificador 2

- Worktree: `/tmp/claude-0/verif-0011b`, rama `verif/0011b`, sin push. Revisé el commit `3894de5`. No toqué código de producción ni tests existentes.
- Mi commit: `29c82e9` test(adversarial): verificador 2 de las correcciones del PR-0011. Agrega solo `tests/adversarial/test_verif2_0011.py`.
- Antes de cada `uv`: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- Para comparar con el código anterior extraje `42f838f` con `git archive` al scratchpad (`apps/edge/src` y `packages/domain/src`, los únicos paquetes que cambian) y corrí los mismos tests con `PYTHONPATH` apuntando ahí. No creé otro worktree.

**Resumen:**
- V0011-01, -03 y -04: VERIFICADO.
- V0011-02: NO VERIFICADO. La reproducción del verificador 1 pasa, pero el defecto sigue cuando el reloj de reglas va atrasado, que es el caso del vehículo estacionado.
- Problemas nuevos: 5. Tres son regresiones de estas correcciones (V2-0011-01, -03 y -04). V2-0011-02 es el residual de V0011-02 y también falla con `42f838f`. V2-0011-05 es de documentación.
- Los tests del adversario y del especificador no se debilitaron.

## Integridad de los tests

| Comando | Resultado |
|---|---|
| `diff docs/revisiones/PR-0011/test_verif_0011.original.py.txt tests/adversarial/test_verif_0011.py` | Solo faltan los dos bloques `@pytest.mark.xfail(...)` de V0011-01 (líneas 252–258 del original) y de V0011-02 (305–310). No cambió ninguna aserción ni ninguna otra línea. |
| `git diff 42f838f..3894de5 --stat -- tests/spec tests/adversarial` | `tests/adversarial/test_verif_0011.py \| 13 -------------`: solo esos dos marcadores. `tests/spec` no cambia. |
| `git show 42f838f:tests/adversarial/test_verif_0011.py \| diff - docs/revisiones/PR-0011/test_verif_0011.original.py.txt` | Idénticos: la copia original es fiel. |
| `git diff 42f838f 1b13881` | Vacío. `1b13881` (en esta rama) tiene el mismo árbol que el `42f838f` del verificador 1. |

## Comandos y resultados reales

| Comando | Resultado |
|---|---|
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial tests/unit/edge tests/unit/domain tests/spec/test_reducer_live_rules_spec.py tests/spec/test_projection_spec.py tests/spec/test_projection_hardening_spec.py` (sobre 3894de5, antes de mi archivo) | `757 passed, 10 xfailed in 177.51s`. Los dos xfail del PR-0011 son -53 y -58; los otros 8 son riesgos previos ya registrados (V2-0010-02, -03, etc.). |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/faults/test_projection_kill9.py tests/e2e` | `22 passed in 225.37s` |
| `uv run pytest -q --no-cov -p no:cacheprovider tests/adversarial/test_verif2_0011.py` | `2 passed, 4 xfailed in 90.95s` |
| `uv run pytest -q --no-cov -p no:cacheprovider --runxfail tests/adversarial/test_verif2_0011.py` | `4 failed, 2 passed in 91.35s`. Cada uno falla en la aserción del defecto (detalle abajo). |
| Los mismos 4 con `--runxfail` y el código de `42f838f` (`PYTHONPATH=<old>/packages/domain/src:<old>/apps/edge/src`) | V2-0011-01, -03 y -04 pasan (son regresiones); V2-0011-02 falla igual (residual anterior). |
| `uv run ruff format` y `uv run ruff check` sobre `tests/adversarial/test_verif2_0011.py` | `1 file left unchanged` / `All checks passed!` |
| `MYPYPATH=tests uv run mypy tests/adversarial/test_verif2_0011.py` | `Success: no issues found in 1 source file`. Sin `MYPYPATH` da el mismo error de `_support` sin stubs que `test_verif_0011.py`. |

No corrí mutación ni `tools/perf`.

## Veredicto por hallazgo

| Id | Veredicto | Evidencia |
|---|---|---|
| V0011-01 | VERIFICADO | `test_v0011_01_...` pasa sin `xfail` (dentro de la corrida de 757). El código escribe los derivados al final del `catch_up`: `projection.py:513` `pending`, `:524` `pending.extend(self._derived(...))`, `:526` `self._store_derived(pending)`. Lo que queda por secuencias agotadas pasa a `_unwritten` (`:663`). Mi `test_verif2_0011_restart_after_refused_is_idempotent_and_matches_next_sequence` pasa. Hace dos reinicios: el primero escribe el `security.state_changed` pendiente una vez y sin anomalías propias; el segundo no escribe nada. Tras cada arranque, `_sequence == next_sequence(edge)` y `reasons == ()`. Las correcciones abrieron dos regresiones, V2-0011-03 y -04. |
| V0011-02 | NO VERIFICADO | `test_v0011_02_...` pasa, porque en esa reproducción un `motion.changed` en t=1001 pone el reloj de reglas al día justo después de la pérdida. `_credible_link` (`reducer.py:592-599`) solo manda si `seen <= clock + LINK_REORDER_WINDOW`. Con el vehículo quieto el reloj no avanza: los eventos de señal y `device.heartbeat` no lo mueven (`reducer.py:876`). Entonces una pérdida real que llega más de 5 min después del último evento de reloj la sigue tapando, sin plazo, un `restored` atrasado más de 5 min. Pasa con 3894de5 y con 42f838f (V2-0011-02). PR-0011.md lo menciona en Riesgos ("si durante mucho tiempo solo llegan eventos de enlace…"), pero "mucho tiempo" son 5 min de vehículo estacionado. Que se acepte como riesgo lo decide ian. |
| V0011-03 | VERIFICADO | `runner.py:280-282`: si `tick()` devuelve `False`, `tick_until` lanza `RuntimeError("el store no aceptó el clock.tick de …")` antes de leer `last_tick`. Así no se atribuye el tic anterior ni hay `AttributeError`. `test_a_tick_the_store_does_not_accept_is_an_error` (unitario del autor) pasa. Con el plazo vencido, `tick(due)` solo devuelve `False` por REFUSED, `derived_id_exhausted` o `edge_sequence_exhausted`. El runner solo existe en la simulación, así que cortar la corrida es aceptable. Los 22 E2E/L4 pasan: ningún escenario cae en ese error. |
| V0011-04 | VERIFICADO | §6.5 ya no afirma lo que el verificador 1 encontró falso: dice `event_json` sin revalidar, que la secuencia ocupada deja un hueco, que coincide con `next_sequence` "al terminar un `catch_up`" y que se renumera "desde la secuencia propia más alta". Lo comprobé con mi test de reinicio (arriba). §6.3 describe la regla nueva de enlace tal como está en el código. Queda una contradicción en ADR-0017, que §6.5 no cubre: V2-0011-05. |

## Problemas nuevos

### V2-0011-01: `_credible_link` confía en el reloj de reglas, que un evento fechado en el futuro adelanta; con él, un `restored` fechado en el futuro vuelve a congelar el enlace sin plazo

- Severidad: Baja. Requiere un evento que no es de señal fechado en el futuro, que ya daña el reloj de otras formas. Pero reabre exactamente ADV-0011-54/-06.
- Enfoque: A/C
- Veredicto: CONFIRMADO
- Ubicación: `packages/domain/src/guardian_domain/reducer.py:599` (`seen <= clock + LINK_REORDER_WINDOW`) y `:606`.
- Reproducción: `test_v2_0011_01_future_clock_lets_a_future_restored_freeze_the_link`.
  - Secuencia: `motion.changed` en el año 9000, `connectivity.restored` en el año 9000, `cellular_lost` en T0+20 y `motion.changed` en T0+30.
  - Con `--runxfail` falla en `AssertionError: assert 'cellular' in ()` (conectividad `ONLINE`).
  - Con 42f838f pasa: la pérdida se aplicaba, porque estaba fuera de la ventana.
- Impacto:
  - La garantía de §6.3 ("Si el último sí está adelantado (fechado en el futuro)… ese evento no congela el enlace más de la ventana") depende de que el reloj de reglas no esté adelantado.
  - Nada acota el reloj frente al tiempo real (`clock = max(clock, occurred_at)`, `reducer.py:883`).
  - Una fuente con reloj adelantado o falsificado deja el enlace en `ONLINE` para siempre ante pérdidas reales.
- Corrección propuesta: juzgar la credibilidad con un instante que la fuente no controla, por ejemplo la hora del edge al recibir o un `clock.tick` del edge. Otra opción es acotar el reloj de reglas frente al último tic del edge más una tolerancia.

### V2-0011-02: con el vehículo estacionado, V0011-02 sigue abierto: un `restored` atrasado más de 5 min tapa sin plazo una pérdida real

- Severidad: Media. No viola INV-02: la conectividad solo alimenta su dimensión (R-020; no hay reglas de escalamiento que usen `lost_links`). Pero la dimensión que ve el operador queda mal sin límite, justo en el caso típico de un vehículo quieto.
- Enfoque: A/C
- Veredicto: CONFIRMADO. Es el residual de V0011-02: falla igual con 42f838f y 3894de5.
- Ubicación: `reducer.py:592-606`, junto con `reducer.py:876` (señales y latidos no mueven el reloj).
- Reproducción: `test_v2_0011_02_parked_clock_lag_lets_a_late_restored_hide_a_loss`.
  - Secuencia: `motion` quieto en t=900 (último evento de reloj), `restored` en t=800, `cellular_lost` en t=1300 y un `restored` tardío fechado en t=950.
  - Una hora después (`motion` en t=4900) la conectividad sigue `ONLINE`.
  - Con `--runxfail` falla en `assert 'cellular' in ()`.
- Impacto: igual que V0011-02, pero solo hace falta que pasen más de 5 min sin eventos que muevan el reloj antes de la pérdida. Eso es lo normal con el vehículo estacionado.
- Corrección propuesta: la misma raíz que V2-0011-01. El edge necesita un "ahora" confiable propio. Por ejemplo, que `next_deadline` incluya "hay un `link_seen` adelantado al reloj" para que el edge escriba un `clock.tick` con su hora. O comparar con la hora de recepción del edge en vez del `occurred_at` de la fuente.

### V2-0011-03: un error del store a mitad de un `catch_up` descarta en silencio los derivados de los pasos ya reducidos

- Severidad: Media. El `incident.created` de un pánico no llega al journal mientras el proceso siga vivo, y la salud dice `HEALTHY` (INV-03, §6.5).
- Enfoque: D (fallas de persistencia)
- Veredicto: CONFIRMADO, con inyección de fallo: un `StoreError` pasajero, que es lo que `_translate` da para un `SQLITE_IOERR`.
- Ubicación: `apps/edge/src/guardian_edge/projection.py:513-526`. El cursor (`:516`) y `_committed` avanzan por cada paso, pero los derivados solo existen en la lista local `pending`. Una excepción en `_derived`/`_resolve` (`event_json`) o en la lectura del journal pierde la lista entera. No pasa a `_unwritten` ni agrega un motivo de salud.
- Reproducción: `test_v2_0011_03_store_error_mid_catch_up_loses_earlier_derived`.
  - Un lote con un pánico y un `door.opened`. `SqliteEventStore.event_json` lanza `StoreError` en la tercera llamada, que es la del primer derivado de la puerta, después de resolver los dos del pánico.
  - El `catch_up` siguiente, con el store sano, no escribe nada: estado `INCIDENT`, `unwritten == 0`, `health HEALTHY` y ningún `incident.created`.
  - Con `--runxfail` falla en `AssertionError: el incidente no está en el journal y la salud es HEALTHY`.
  - Con 42f838f pasa: los derivados del pánico ya estaban escritos (`incident.created` y `security.state_changed`).
  - Los derivados del paso que falla se pierden en las dos versiones: eso ya existía. La corrección amplía la pérdida a todo el tramo.
- Impacto: hasta el siguiente reinicio, que sí los reescribe, el journal no tiene el incidente ni el cambio de estado. Todavía no hay bucle de producción que decida si una excepción reinicia el proceso.
- Corrección propuesta: hacer el `catch_up` atómico frente a excepciones. Una opción: guardar `_committed`, el cursor, `_steps` y `_sequence` al empezar y restaurarlos si algo lanza, para que el reintento vuelva a reducir el tramo. Otra: en un `except`, pasar `pending` a `_unwritten`, agregar un motivo `FAULT` y volver a lanzar.

### V2-0011-04: el arranque junta en memoria todos los derivados que faltan y los escribe en una sola transacción; el pico crece con lo que falta

- Severidad: Baja. Solo importa en un arranque con muchos derivados faltantes: un journal escrito sin proyección (la actualización desde el PR A) o un periodo largo con derivados `REFUSED`. Hoy no hay datos de producción.
- Enfoque: G (carga y recursos)
- Veredicto: CONFIRMADO
- Ubicación: `projection.py:513`, `:524` y `:526`, más `_store_derived` con un solo `receive_many`.
- Reproducción: `test_v2_0011_04_restart_peak_memory_grows_with_missing_derived`.
  - Con tracemalloc, una proyección nueva sobre 500 y sobre 1500 entradas `power.main_lost`/`main_restored`. Las dos pasan de `STEPS_KEPT`, así que los pasos retenidos y las cachés ya llenaron su tope.
  - Con `--runxfail` falla en `AssertionError: pico 9327104 -> 14897646 bytes`.
  - Con 42f838f pasa (`1 passed`), con el pico casi plano.
  - Con mi sonda: el código nuevo da 9,1 MB para 751 derivados y 17,1 MB para 2257; el anterior, 2,4 MB y 1,8 MB. Son unos 5 KB por derivado pendiente; con un millón de filas, varios GB en el edge.
  - Advertencia de medición: con menos de 256 pasos el código anterior también crece (calentamiento de `_steps` y de las cachés, el mismo efecto que ADV-0011-58). Por eso el test usa 500 y 1500.
- Impacto: riesgo de quedarse sin memoria en el arranque, que es justo cuando el edge tiene que recuperarse. Además, una transacción gigante.
- Corrección propuesta: escribir `pending` en tandas acotadas, por ejemplo cada N derivados o cada M filas recorridas. Para no volver a abrir V0011-01, al reiniciar se puede hacer primero una pasada que solo reconozca los derivados y tics propios, y escribir lo que falta en la segunda.

### V2-0011-05: ADR-0017 decisión 3 sigue diciendo "escritos juntos por paso"

- Severidad: Baja (Info)
- Enfoque: H
- Veredicto: CONFIRMADO, por lectura.
- Ubicación: `docs/arquitectura/adr/0017-proyeccion-viva-del-reducer.md:27`: "Derivados con ID determinista (…) y escritos juntos por paso, en una transacción."
- Contradice al plan §6.5: "Los derivados que faltan se escriben juntos al final de cada `catch_up` (…) después de recorrer todo el tramo". También contradice al código (`projection.py:526`). Falta la consecuencia: un `kill -9` o un error pierde todo el tramo, no un paso (V2-0011-03).
- Corrección propuesta: alinear la decisión 3 del ADR con §6.5.

## Lo que revisé sin encontrar problema

- **Orden y vivo = replay con escritura diferida.** Los derivados nunca alimentan al reducer (se saltan) y se escriben con posición mayor que `last`, así que el orden de reducción no cambia. Las propiedades del especificador (vivo = replay, con `restart`) pasan.
- **Choques de `event_id` dentro de un mismo `pending`.** Las bases son `uuid5(cause:i)` o `uuid5(cause:conflict:mark:i)`, distintas por paso. Una fila no se reduce dos veces en un `catch_up`.
- **`kill -9`.** Los derivados de un `catch_up` van en un `receive_many` y un `process_inbox`. Si el proceso muere entre los dos, los derivados quedan en el inbox. `event_json` también los encuentra ahí, así que el reinicio los reconoce como propios y no los repite. El L4 (`tests/faults/test_projection_kill9.py`) pasa.
- **Tics.** `tick()` escribe el tic con `_sequence` y luego `catch_up()` escribe sus derivados al final. `_note_own_tick` reconoce al reiniciar los tics de cualquier arranque. Con escritura diferida, la secuencia del reinicio llega al máximo propio antes de escribir.
- **`unwritten` con secuencias agotadas.** Antes se descartaban y ahora se reintentan en cada `catch_up`. Contra un rango largo de secuencias del edge ocupado por otra fuente, se avanza hasta 64 por intento, igual que antes por lote: no empeora.
- **INV-02 con `_credible_link`.** `test_verif2_0011_inv02_link_events_alone_never_alert` pasa: una propiedad con hypothesis, 200 ejemplos, solo eventos de enlace (fechas atrasadas, adelantadas o en el año 9000) y tics, estacionado o no. Siempre queda `NORMAL` y sin incidentes. Ignorar un evento de enlace solo puede dejar la conectividad como estaba, y la conectividad no participa en el escalamiento.
- **Borde de la regla de enlace.** El caso `at == seen` se aplica. Con `seen` muy adelantado al reloj, el evento más viejo se aplica (ADV-0011-06 y -54 pasan).
- **Runner.** El `RuntimeError` no aparece en ningún escenario E2E.

## Lo que no pude revisar

- Mutación y `tools/perf` (por indicación). No medí el arranque con millones de filas; extrapolo V2-0011-04 desde 2257 derivados.
- Errores de E/S reales de SQLite: V2-0011-03 usa un doble que lanza `StoreError`. No provoqué un `SQLITE_IOERR` del motor.
- Qué hará el futuro bucle de producción del edge ante una excepción de `catch_up` (reiniciar o seguir). Ese bucle no existe todavía, y de él depende cuánto dura la pérdida de V2-0011-03.
- La concurrencia real entre la ingesta y la proyección (cableado inexistente) y la migración desde bases escritas por versiones anteriores de la proyección.

Archivos:
- `/tmp/claude-0/verif-0011b/tests/adversarial/test_verif2_0011.py`, en el commit `29c82e9` de la rama `verif/0011b`, sin push.
- Sondas auxiliares, fuera del repo: `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/probes/link.py`, `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/probes/exc.py` y `/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/probes/mem.py`.
