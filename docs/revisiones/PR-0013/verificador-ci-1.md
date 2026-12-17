# Verificación ADV-0013-CI (PR #13): CI de G08 en trozos y G19 P3

- Verificador: subagente nuevo e independiente. No escribí el código ni encontré los hallazgos.
- Commit verificado: `b350df3` en la rama `feat/sprint-04-outbox-sync`. Diff de las correcciones: `git diff 51a6063 b350df3`.
- Copia de trabajo: worktree `/tmp/verif-ci`, con HEAD separado en b350df3. Para la línea base usé un worktree temporal en 51a6063, que ya borré. No hice push ni edité `/home/claude/truckbi-security`.
- Entorno: 4 vCPU, git 2.43.0, Python 3.12.3.

## Resumen

| Hallazgo | Severidad | Veredicto |
|---|---|---|
| ADV-0013-CI-01 | Alta | **VERIFICADO** |
| ADV-0013-CI-02 | Baja | **VERIFICADO** |
| ADV-0013-CI-03 | Media | **VERIFICADO** |
| ADV-0013-CI-04 | Media | **VERIFICADO** en la mecánica (simulada en local). No se corrió en GitHub. Ver V1-0013-CI-03 y V1-0013-CI-05 |
| ADV-0013-CI-05 | Media | **VERIFICADO**, con un residuo de documentación (ver abajo) |
| ADV-0013-CI-06 | Baja | **VERIFICADO** |
| ADV-0013-CI-08 | Baja | **VERIFICADO**. Queda un mutante vivo en el test nuevo (V1-0013-CI-02) |
| ADV-0013-CI-09 | Baja | **VERIFICADO** según la corrección propuesta. Queda el residuo que el adversario ya anotó |
| ADV-0013-CI-10 | Baja | **VERIFICADO** |
| ADV-0013-CI-11 | Info | **VERIFICADO** por inspección. No pude reproducir el síntoma original en local |

ADV-0013-CI-07 no estaba en la lista y no lo verifiqué. Sigue *Abierto, pendiente de ian*.

Hallazgos nuevos: 5, todos Baja o Info (V1-0013-CI-01 a 05). Ninguno reabre un hallazgo verificado.

## Comandos generales y resultados reales

1. Tests adversariales del CI y unitarios de las herramientas, en b350df3:
   ```
   uv run pytest tests/adversarial/test_adv_0013_ci.py tests/unit/test_check_mutation.py tests/unit/test_g08_shards.py -q -p no:cacheprovider
   ```
   - Resultado: `30 passed in 0.70s`.
2. El mismo `test_adv_0013_ci.py`, en la línea base 51a6063:
   - Resultado: `6 failed, 1 passed`.
   - Fallan 01, 02, 03 (las dos entradas de EXEMPT), 04 y 05. Pasa el 06.
   - Coincide con lo que reporta el adversario.
3. Comparé el test con su original: `diff test_adv_0013_ci.original.py.txt test_adv_0013_ci.py`.
   - Hay una sola diferencia, la regex de `_plan_diff_command`: pasó de `git diff --name-only.*?\)` a `git (?:-c \S+ )*diff --name-only.*?\)`.
   - No cambia ninguna aserción.
   - El `.original.py.txt` es idéntico al archivo de 51a6063.
4. Comprobé que el cambio de regex no debilita el test:
   - El test modificado, corrido contra el `ci.yml` de la línea base, sigue en rojo por la misma razón que el original:
     - Test 01: `assert [] == ['packages/ad.../store_v2.py']`.
     - Test 02: `'"packages/.../se\\303\\261al.py"' != '.../señal.py'`.
   - El original, corrido contra b350df3, falla solo porque su regex ya no encuentra el comando (`assert None is not None`). No es una regresión.
5. Estático:
   ```
   uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports
   ```
   - Resultado: código de salida 0, y `Contracts: 6 kept, 0 broken`.
6. Suites completas:
   ```
   uv run pytest tests/unit tests/adversarial -q -p no:cacheprovider -x
   ```
   - Resultado: `1507 passed, 53 xfailed in 513.84s`.
   - Los xfail son los preexistentes que lista PR-0013.md.

## Detalle por hallazgo

### ADV-0013-CI-01: renombrado y modificado se salta G08 — VERIFICADO

- `test_adv_0013_ci_01` está en verde en b350df3 y en rojo en 51a6063.
- Además, extraje el script del paso `plan` de `ci.yml` (hasta el `echo files=`) y lo corrí en un repo temporal, con `store.py → store_v2.py` modificado y un `señal.py` nuevo.
  - Resultado: `rc=0`, y `files=["packages/adapters/src/guardian_adapters/señal.py","packages/adapters/src/guardian_adapters/store_v2.py"]`.
- `--no-renames` solo amplía lo que se muta: un renombrado puro también se muta, que es el lado seguro.
- No rompe nada más: la suite completa pasa.
- Problema relacionado en la misma línea, anterior a la corrección: un fallo de `git diff` dentro del `< <(...)` se traga y da verde (V1-0013-CI-04).

### ADV-0013-CI-02: nombre no ASCII citado — VERIFICADO

- `test_adv_0013_ci_02` está en verde. `mutant_glob("…/señal.py")` devuelve un patrón, no `None`.
- Probé nombres que git sigue citando con `core.quotePath=false`. En los dos casos el plan falla, que es el lado seguro, en vez de descartar el archivo:
  - Comilla en el nombre: `::error::nombre de archivo citado por git: "packages/.../we\"ird.py"` y `rc=1`.
  - Tabulador en el nombre: `::error::... "packages/.../tab\tx.py"` y `rc=1`.

### ADV-0013-CI-03: `load` y `load-p3` a la vez — VERIFICADO

- `test_adv_0013_ci_04_f` está en verde.
- `ci.yml`: `load-p3.needs` ahora incluye `load` y mantiene `if: ${{ !cancelled() }}`. Así P3 corre aunque `load` falle, pero nunca al mismo tiempo.
- El job `load` existe y su `needs` no cambió.
- La misma contención existe en `long-runs.yml`, y la corrección de -04 la agranda (V1-0013-CI-03).

### ADV-0013-CI-04: mutación completa en un solo job y sin tope de memoria — VERIFICADO (mecánica en local; sin corrida en GitHub)

- `test_adv_0013_ci_05_f` está en verde: el job `mutation` de `long-runs.yml` tiene `ulimit -v 2097152`.
- Simulé el plan de `long-runs.yml` con los scripts literales del workflow:
  1. Generación de mutantes, igual que en el plan:
     - Comando: `tools/mutation.py run "g08-plan-sin-mutantes.*"`.
     - Tardó 9 min 53 s (user 8 min 51 s; casi un solo hilo).
     - Salió con rc=1 y el mensaje esperado "Filtered for specific mutants, but nothing matches". `git status` quedó limpio.
  2. Plan sobre los archivos fuente:
     - Comando: `g08_shards.py plan` sobre los 33 archivos de `git ls-files 'packages/*/src/*.py' 'apps/*/src/*.py'`.
     - Resultado: **40 trozos**, muy por debajo del límite de 256 de la matriz. Ninguno supera 600 mutantes: `sqlite_store.py` va en 3 trozos (1 777 mutantes) y `reducer.py` en 3 (1 500).
     - La suma de mutantes de todos los `.meta` es **9 306**, lo que coincide con el comentario del workflow.
  3. Trozos: corrí el script literal del paso "G08 mutmut sobre el trozo" para tres archivos.
     - `rules.py`: `rc=0`, `.meta` generado.
     - `_env.py`: `rc=0`, `.meta` generado.
     - `guardian_edge/__init__.py`: "no tiene mutantes", sin `.meta`.
  4. Compuerta: `g08_shards.py merge` en un directorio nuevo y `check_mutation.py` sin `--only`.
     - Con esas partes calcula los umbrales y falla de verdad: `guardian_domain: 88.89 % < 90 %`, rc=1.
     - Sin ninguna parte (y con el glob `g08-parts/*/` sin expandir) falla con "no hay resultados de mutmut", rc=1.
- Referencias de `needs`: `mutation-gate` depende de `[mutation-plan, mutation]`, `mutation` depende de `mutation-plan`, y los jobs existen. Ningún otro job de `long-runs.yml` dependía del antiguo `mutation`.
- Límite de lo verificado: el workflow no se corrió en GitHub, y el autor lo declara así ("sin correr: es a demanda").
- La compuerta completa no compara el resultado con el plan (V1-0013-CI-05).

### ADV-0013-CI-05: tiempos calibrados para 4 vCPU — VERIFICADO, con residuo

- `load-p3` pasó a `timeout-minutes: 90`. La proyección del adversario a 2 vCPU es de unos 48 min, así que cabe.
- Medí P3 recortado (ver -06): 7 200 eventos con armado de 21,3 s y drenaje de 17,9 s (402 ev/s). Escalado a 72 h da unos 12,6 min de armado y unos 10,7 min de drenaje en 4 vCPU. Coincide con el comentario (~10 + ~11 min).
- El comentario de `load-p3` en `ci.yml:171-172` y el ADR-0015 ahora dicen de qué visibilidad depende cada medida.
- Residuo, de severidad Info:
  - `tools/g08_shards.py:3` sigue diciendo "Un runner alojado tiene 4 vCPU", sin la visibilidad. Ese archivo está en la Ubicación del hallazgo original.
  - `ci.yml:348` dice "~24 min en 4 vCPU", también sin la visibilidad.
- Observación sin medir en 2 vCPU: `mutation-plan` en `ci.yml` tiene `timeout-minutes: 15`, y la generación aquí tardó 9 min 53 s. Como es casi de un solo hilo, no debería duplicarse con 2 vCPU, pero el margen es de unos 5 min.

### ADV-0013-CI-06: el drenaje de P3 sin plazo — VERIFICADO

- Importé el módulo con `importlib` en un test temporal, que después borré, y cambié `HOURS` y `DRAIN_LIMIT_S` con `monkeypatch`:
  - `HOURS=2`, umbral de 900 s: pasa, con `{"profile": "P3", "events": 7200, "batches": 15, "build_s": 21.3, "drain_s": 17.9, "drain_events_per_s": 402}`.
  - `HOURS=2`, umbral de 1 s: falla con `AssertionError: drenaje de 2 s > 1 s con 6700 eventos pendientes`. Falla con la medida y no por el timeout del job.
- El test no se debilitó:
  - `DRAIN_LIMIT_S = 15 * 60` no cambió.
  - Se conserva la aserción final `assert drain_s <= DRAIN_LIMIT_S`, igual que las de 0 pérdidas y 0 duplicados.
  - Si el bucle se corta por tiempo, `drain_s` es por fuerza mayor que el umbral, así que no puede pasar con pendientes.
  - El exceso sobre el umbral es como mucho un `run_once`, que aquí tarda unos segundos.

### ADV-0013-CI-08: un PR que solo toca archivos de EXEMPT queda en rojo — VERIFICADO

- `test_adv_0013_ci_03` está en verde para las dos entradas de `EXEMPT`, y los dos tests unitarios nuevos pasan.
- La compuerta no se debilitó: con un archivo en alcance y sin resultados sigue fallando (`test_an_in_scope_file_without_results_still_fails`).
- Mutación manual de la condición nueva en `tools/check_mutation.py`:

  | Mutación | Resultado con la suite |
  |---|---|
  | Quitar `mutant_glob(...) is not None` | 1 test falla (muere) |
  | Quitar `source not in EXEMPT` | 3 tests fallan (muere) |
  | Quitar `not in_scope` | 1 test falla (muere) |
  | Quitar `and not result` | `20 passed` (**sobrevive**, V1-0013-CI-02) |

### ADV-0013-CI-09: no se fija el tamaño de trozo por omisión — VERIFICADO

- `test_adv_0013_ci_06` sigue en la suite.
- Con `DEFAULT_PER_SHARD = 6000`, la suite queda en `1 failed, 16 passed`: el mutante muere.
- Residuo que el adversario ya anotó y la corrección no aborda: `Path("mutants") → Path("mutantz")` sigue sin test, y `tools/` sigue fuera de cobertura y de mutación. El adversario solo propuso el test, así que lo doy por cerrado según su propuesta. ian decide si el residuo merece otro hallazgo.

### ADV-0013-CI-10: documentación desactualizada — VERIFICADO

- `RUNNER_LOCAL.md:51` ahora dice: trozos de 600, `timeout-minutes: 340`, unos 1 800 mutantes de `sqlite_store.py` en 3 trozos y 117 min.
  - Lo comprobé con el plan local: 1 777 mutantes, y ceil(1777/600) = 3.
- `ci.yml:171-172` dice "5 336 mutantes" para el PR, y `long-runs.yml:27` dice 9 306 para la corrida completa. Coincide con mi suma local (9 306).
- El ADR-0015 tiene la nota del 2026-12-15 sobre la visibilidad pública.
- La línea histórica "El repo es privado" (línea 10) queda como contexto del 2026-11-14, y la nota nueva la aclara.
- Ver V1-0013-CI-01, un defecto de formato en la propia tabla de corrección.

### ADV-0013-CI-11: gen.log en el árbol de trabajo — VERIFICADO (por inspección)

- `grep -rn "gen\.log" .github/` solo encuentra usos de `"$RUNNER_TEMP/gen.log"`: dos en `ci.yml` y dos en `long-runs.yml`. No queda ninguna escritura de `gen.log` en el árbol.
- Después de generar y correr los trozos en local, `git status --porcelain` queda vacío.
- No pude reproducir en local el aviso original de mutmut ("1 non-Python file(s) changed"): no apareció ni con un `gen.log` en el árbol. Lo doy por cerrado porque la causa (escribir en el árbol) desapareció.

---

## Hallazgos nuevos

### V1-0013-CI-01: las filas ADV-0013-CI de PR-0013.md quedan fuera de la tabla

- Severidad: Info
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `docs/revisiones/PR-0013.md:119-130`
- Reproducción: `sed -n 116,121p docs/revisiones/PR-0013.md` muestra una línea en blanco entre la última fila de la tabla anterior (`| V4-0013-02 ...`) y `| ADV-0013-CI-01 ...`.
- Impacto: en GitHub, las 11 filas nuevas no tienen fila de encabezado ni separador, así que no se ven como tabla sino como párrafos con barras. Eso dificulta contrastar el registro consolidado.
- Corrección propuesta: quitar la línea en blanco, o darles su propio encabezado y separador.
- Estado: Abierto

### V1-0013-CI-02: el test de ADV-0013-CI-08 no fija la condición `not result`

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `tools/check_mutation.py`, `if args.only and not in_scope and not result:`, frente a `tests/unit/test_check_mutation.py`.
- Reproducción:
  ```
  sed -i 's/if args.only and not in_scope and not result:/if args.only and not in_scope:/' tools/check_mutation.py
  uv run pytest tests/unit/test_check_mutation.py tests/adversarial/test_adv_0013_ci.py -q
  ```
  - Resultado: `20 passed`.
- Impacto:
  - Con ese mutante, un PR que solo toca `packages/domain/src/guardian_domain/retention.py` saldría con "G08 no aplica" sin aplicar el umbral del 90 %. Ese archivo está en `EXEMPT`, pero tiene 106 mutantes que sí se miden y suben `.meta`.
  - El código actual hace lo correcto. El problema es que ningún test lo protege, y `tools/` no entra en la mutación de CI.
- Corrección propuesta: un test unitario con `--only <retention.py>` y un `.meta` con mutantes vivos bajo el umbral que espere rc=1.
- Estado: Abierto

### V1-0013-CI-03: long-runs.yml corre la mutación repartida a la vez que G11 y G19, con contención en el runner propio

- Severidad: Baja
- Enfoque: F
- Veredicto: CONFIRMADO por lectura
- Ubicación: `.github/workflows/long-runs.yml`. Los jobs `faults` y `load` no tienen `needs`.
- Reproducción:
  - `grep -n "needs" .github/workflows/long-runs.yml` solo muestra los `needs` de `mutation` y `mutation-gate`.
  - `load` corre `pytest tests/load`, que incluye P3 y P1 de 600 s, a la vez que hasta 40 trozos de mutación y G11 con 1 000 kill -9.
- Impacto:
  - Con `CI_RUNNER=self-hosted` es el mismo modo de falla de ADV-0013-CI-03 y del ADR-0015 (822 y 878 ev/s frente a 1 375): rojos falsos de G19 en el cierre de sprint.
  - La contención entre los tres jobs ya existía. La corrección de -04 la agranda de 1 a 40 jobs de mutación.
  - En runners alojados no ocurre, porque cada job tiene su VM, y el workflow se declara orientativo.
- Corrección propuesta: `load: needs: [mutation-gate, faults]` con `if: ${{ !cancelled() }}`, como en `ci.yml`.
- Estado: Abierto

### V1-0013-CI-04: si `git diff` falla en el plan de G08, la compuerta da verde ("no aplica")

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `.github/workflows/ci.yml`, paso `plan`, en `mapfile -t files < <(git -c core.quotePath=false diff ...)`. Es la misma línea que reescribió la corrección de -01 y -02, pero el defecto ya estaba antes.
- Reproducción: el script extraído del paso, en un repo con un `BASE_SHA` inexistente.
  ```
  GITHUB_OUTPUT=out BASE_SHA=deadbeef...deadbeef bash plan.sh
  ```
  - Resultado:
    ```
    fatal: Invalid symmetric difference expression deadbeef...HEAD
    rc=0
    files=[]
    ```
  - El job `mutation` ve `files=[]` e imprime "sin código fuente cambiado: G08 no aplica en este PR". La compuerta queda en verde.
- Impacto:
  - `set -e` y `pipefail` no ven el código de salida de una sustitución de proceso.
  - Hoy es poco probable, porque el checkout usa `fetch-depth: 0` y `base.sha` existe. Pero si la base no se puede resolver (historia reescrita, checkout superficial en el futuro), G08 se salta sin aviso.
- Corrección propuesta:
  ```
  list=$(git -c core.quotePath=false diff ... ) ; mapfile -t files <<<"$list"
  ```
  La sustitución de comando sí propaga el error con `set -e`. Otra opción es escribir la salida a un archivo y luego hacer `mapfile`.
- Estado: Abierto

### V1-0013-CI-05: la compuerta completa de long-runs.yml no comprueba que cada archivo del plan tenga resultado

- Severidad: Info
- Enfoque: A
- Veredicto: PLAUSIBLE. El mecanismo está reproducido; el disparador real no.
- Ubicación: el job `mutation-gate` de `long-runs.yml`, que corre `check_mutation.py` sin `--only`.
- Reproducción:
  - `merge` solo con la parte de `_env.py`, más `check_mutation.py --mutants <dir>`: da `guardian_mock_cloud: 100.00 %` y rc=0, aunque el plan incluía `rules.py`.
  - Un archivo cuyos trozos no aportan ningún `.meta` desaparece del cálculo sin aviso.
  - En `ci.yml` esto lo cubre `--only` con `files_without_mutants`. En la corrida completa no hay equivalente, y pasar `--only` con todos los archivos fallaría por los `__init__.py` sin mutantes que no están en `EXEMPT`.
- Impacto: solo ocurre si un trozo termina en `success` sin subir su artefacto. El `test -f "$meta"` y el paso de subida lo hacen improbable. Antes de la corrección (un solo job) este caso no existía.
- Corrección propuesta (opcional): en la compuerta, comparar el conjunto de archivos con mutantes del plan con los `.meta` mezclados.
- Estado: Abierto

## Riesgos que quedan

- **ADV-0013-CI-07 (Alta)** sigue abierto y pendiente de ian. Mientras el repo sea público, los runners del PC deben estar detenidos. No lo verifiqué.
- La versión repartida de `long-runs.yml` no se corrió nunca en GitHub. Solo verifiqué la mecánica en local, con los scripts literales del workflow.
- No corrí P3 de 72 h completo. Lo verifiqué con `HOURS=2`, como permitía el encargo.

## Para la memoria del proyecto (sugerencia)

En este entorno, generar los mutantes de todo el repo (`tools/mutation.py run "g08-plan-sin-mutantes.*"`) tarda unos 10 min y casi no usa más de un hilo. El plan completo da 40 trozos y 9 306 mutantes. Lo medí en esta verificación.
