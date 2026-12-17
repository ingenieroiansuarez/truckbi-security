# Verificación 2 del CI de PR #13: V1-0013-CI-01 a 05 y el cambio del E2E de CLS

- Verificador: subagente nuevo e independiente. No escribí el código, no encontré los hallazgos y no fui el verificador CI 1.
- Commit verificado: `156549b`, rama `feat/sprint-04-outbox-sync`. Diff de las correcciones: `git diff b350df3 156549b`.
- Copia de trabajo: worktree `/tmp/verif-ci2` en 156549b, con HEAD separado. Ya lo borré con `git worktree remove`.
- No hice push ni edité `/home/claude/truckbi-security`.
- Los scripts de sonda que usé quedan en `/tmp/vci2-scripts/`.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V1-0013-CI-01 | **VERIFICADO** |
| V1-0013-CI-02 | **VERIFICADO** |
| V1-0013-CI-03 | **VERIFICADO**, por lectura y por el grafo de `needs`. No se corrió en GitHub |
| V1-0013-CI-04 | **VERIFICADO**, en `ci.yml` y en `long-runs.yml` |
| V1-0013-CI-05 | **VERIFICADO**, con el plan real en local y la compuerta simulada |
| Cambio del E2E "control del adversario 4 ... (CLS)" | La medida nueva no pierde sensibilidad frente a la vieja. Pero el test **no detecta** un salto causado por la cuenta, ni antes ni después del cambio, porque nunca llega a ver la cuenta (V2-0013-CI-01). La explicación que el autor escribió en el comentario no coincide con lo que medí. |

Hallazgos nuevos: V2-0013-CI-01 (Media) y V2-0013-CI-02 (Info).

## Comandos generales y resultados reales

1. Tests de las herramientas y adversariales del CI, en 156549b:
   ```
   uv run pytest tests/adversarial/test_adv_0013_ci.py tests/unit/test_check_mutation.py tests/unit/test_g08_shards.py -q -p no:cacheprovider
   ```
   - Resultado: `31 passed in 0.77s`. Son 30 de la verificación anterior más el test nuevo de -02.
2. Estático:
   - `uv run ruff check .` da `All checks passed!`.
   - `uv run ruff format --check .` da `382 files already formatted`.
   - `uv run mypy` da `Success: no issues found in 34 source files`.
3. Sitio: `pnpm install --frozen-lockfile` y `pnpm build` en `apps/investor-site` dan `6 page(s) built`.
   - `NO_PROXY=localhost,127.0.0.1 npx playwright test --trace off tests/e2e/adv4.spec.ts` da `26 passed (1.1m)`, en escritorio y móvil.
   - Lo corrí sobre el build limpio, después de deshacer mis regresiones de prueba.
4. Los dos workflows parsean como YAML. El grafo de `needs` de `long-runs.yml` queda así:
   - `mutation → mutation-plan`
   - `mutation-gate → [mutation-plan, mutation]`, con `!cancelled()`
   - `load → [mutation-gate, faults]`, con `!cancelled()`
   - `faults` no depende de nada.
   - No hay `actionlint` en el entorno.

## Detalle por hallazgo

### V1-0013-CI-01: filas fuera de la tabla — VERIFICADO

- El diff de `PR-0013.md` quita la línea en blanco.
- Lo comprobé renderizando el archivo con `markdown-it` (tablas activadas):
  - Los 11 `ADV-0013-CI-*` y los 5 `V1-0013-CI-*` aparecen como celdas `<td>` de la misma tabla, bajo el encabezado de la línea 90.
  - La tabla tiene 44 filas, todas con 5 columnas.

### V1-0013-CI-02: `not result` sin test — VERIFICADO

- Apliqué el mutante de la reproducción original:
  ```
  sed -i 's/if args.only and not in_scope and not result:/if args.only and not in_scope:/' tools/check_mutation.py
  uv run pytest tests/unit/test_check_mutation.py tests/adversarial/test_adv_0013_ci.py -q
  ```
  - Antes daba `20 passed`. Ahora da `1 failed, 20 passed`, y falla `test_an_exempt_file_with_measured_mutants_still_gets_the_threshold`. El mutante muere. Después restauré el archivo.
- Comprobé que el test falla por el umbral y no por otra cosa. Usé una sonda con el mismo `_meta` y `retention.py`:
  - Con 10/10 detectados da rc=0 (`guardian_domain: 100.00 %`).
  - Con 8/10 da rc=1 (`80.00 % < 90 %`).
- No se tocó ningún test existente: el diff de `tests/` solo agrega uno.

### V1-0013-CI-03: G19 a la vez que la mutación y G11 en `long-runs.yml` — VERIFICADO (por lectura)

- `load` ahora tiene `needs: [mutation-gate, faults]` y `if: ${{ !cancelled() }}`.
- `mutation-gate` también tiene `!cancelled()`. Así, si el plan o un trozo falla, la compuerta corre (y falla), y `load` corre después igualmente. No queda omitido.
- No cambia ningún paso de `load`.
- Límite: no se corrió en GitHub.
- `faults` (G11) sigue corriendo a la vez que los trozos de mutación. El hallazgo solo pedía separar la carga, así que eso no reabre nada.

### V1-0013-CI-04: un `git diff` que falla da "no aplica" — VERIFICADO

- Extraje el script literal del paso `plan` de `ci.yml`, cortado antes de la generación de mutantes.
- Lo corrí en un repo temporal con `store.py → store_v2.py` modificado y un `señal.py` nuevo, frente a la versión de b350df3:

  | Versión | `BASE_SHA` | rc | Salida |
  |---|---|---|---|
  | b350df3 | `deadbeef…` (no existe) | **0** | `files=[] shards=[]`, y la compuerta queda en verde |
  | 156549b | `deadbeef…` | **128** | `fatal: Invalid symmetric difference expression`, sin escribir salidas |
  | 156549b | base real | 0 | `files=["…/señal.py","…/store_v2.py"]` |
  | 156549b | base = HEAD (sin cambios) | 0 | `files=[] shards=[]`. La guarda `[ -n "$listed" ] \|\| files=()` evita el elemento vacío de `mapfile <<<""` |
  | 156549b | nombre con comilla | 1 | `::error::nombre de archivo citado por git: "…/we\"ird.py"` |

- Las correcciones de ADV-0013-CI-01 y -02 siguen funcionando.
- `test_adv_0013_ci.py` sigue en verde.
- `long-runs.yml` usa la misma construcción y, si `ls-files` no devuelve nada, falla con `::error::sin archivos fuente`.

### V1-0013-CI-05: la compuerta completa no comprueba cada archivo — VERIFICADO

- Corrí el script literal del paso `plan` de `long-runs.yml` (generación real de mutantes) en el worktree:
  - Resultado: `rc=0` en 610 s.
  - `shards` tiene **40 trozos de 33 archivos**.
  - `measured` tiene **27 archivos**. Los 6 restantes (`__init__.py`, `__main__.py` y similares) no tienen mutantes.
- Los 27 archivos de `measured` dan un glob no vacío con `check_mutation.py --globs`. Por tanto, ningún trozo de esos archivos sale por "no es código mutado" sin `.meta`, y la comprobación nueva no da rojos falsos.
- Simulé la compuerta con el script literal del paso, en un directorio sin `mutants/` (como en un checkout limpio). Usé los `.meta` del plan como partes y quité la última línea, `check_mutation.py`, para aislar la comprobación nueva:
  - Con las 27 partes: rc=0.
  - Sin la parte de `rules.py`: `::error::packages/domain/src/guardian_domain/rules.py tiene mutantes en el plan y ningún trozo trajo su resultado`, rc=1.
- Un trozo que falta dentro de un archivo partido ya lo detectaba `check_mutation.py`: el `.meta` mezclado deja esos mutantes con resultado `null`.
- Observación, no es hallazgo: con `MEASURED=""` la comprobación pasa sin comprobar nada (rc=0). Solo pasaría si el plan terminara bien sin escribir `measured`. Con `set -euo pipefail` y `jq -cs`, el plan siempre escribe al menos `[]`. Además, sin ningún resultado, `check_mutation.py` ya falla con "no hay resultados de mutmut".

## Cambio del E2E `adv4.spec.ts`, test "control del adversario 4 ... (CLS)"

### Qué cambió

La posición de la lede pasa a medirse respecto de la cifra (`lede.top - key.top`) y no respecto de la ventana. La altura de la cifra (`hs`) se sigue midiendo igual, y la aserción `expect(report).toEqual([])` no cambia.

### ¿La medida nueva es menos sensible? No, según lo medido

- La lede está debajo de `.key` (un `<p>` con `display: grid`) dentro de `.section-head`. Por eso, cualquier movimiento de la lede que cause el texto de la cifra pasa por un cambio de la caja de la cifra.
- Lo medí con una sonda que calcula las dos medidas sobre las mismas muestras: la vieja (`ya`, respecto de la ventana) y la nueva (`yr`, respecto de la cifra). La sonda hace el mismo recorrido que el test, pero con desplazamiento instantáneo.
- Corrí unas 100 muestras de cifra, en escritorio y móvil, con el sitio sano y con regresiones inyectadas.
- **El veredicto de la medida vieja y el de la nueva coincidieron en todas las filas**, incluidas las rojas. Por ejemplo, con una regresión en el bucle de la cuenta: `mvp: textos=5 hs=1 ya=2 yr=2 … OLD=ROJO NEW=ROJO`.

### ¿El test detecta un salto causado por la cuenta? No, ni antes ni después del cambio

- `global.css:93` tiene `html { scroll-behavior: smooth; }`. El test llama a `el.scrollIntoView({ block: "start" })` y enseguida a `window.scrollBy(0, -120)`, ambos sin `behavior`, así que los dos son desplazamientos suaves. El segundo corta el primero, y la página queda sin bajar.
- Medido con la sonda y el mismo código de desplazamiento del test (3 repeticiones, escritorio y móvil, 60 muestras de cifra):
  - En **todas**, la cifra queda entre 15 205 y 33 311 px por debajo del borde superior de la ventana (`kt0=15209`, `kt0=23986` y similares). `scrollY` no cambia.
  - En **todas**, el texto de la cifra tiene un solo valor (`textos=1`, `firstTextChangeIdx=-1`): la cuenta nunca corre durante la ventana de 1,8 s.
- Con el mismo recorrido y desplazamiento instantáneo (`behavior: "instant"`), la cifra queda a 203 px y la cuenta corre (`textos` entre 2 y 59).
- Regresión en el build: agregué `el.style.display = t < 1 ? "block" : ""` al bucle de la cuenta en `index.astro`, reconstruí el sitio y corrí 2 repeticiones por proyecto.
  - La sonda instantánea la detecta, aunque no en todas las corridas (1 de 4): `mvp … OLD=ROJO NEW=ROJO`.
  - El test de 156549b da `✓` en las 4 corridas.
  - El test de b350df3 (medida vieja) también da `✓` en las 4.
  - Antes, con una regresión de CSS (`width: 3ch`, `word-break: break-all`), ambos tests ya habían dado `12 passed` en 3 repeticiones.
- Conclusión: el test es **vacuo en este entorno** desde antes del cambio. El cambio no le quita sensibilidad, pero elimina la única señal que delataba el problema.
- Las cifras del fallo de CI que cita el comentario (`lede.top 17165/15599`, altura fija en 207) encajan con una página que todavía se desplazaba de forma suave: la lede estaba a unos 17 000 px de la ventana y se acercaba. No encajan con "una isla de más arriba que termina de montarse". No pude ver la corrida de CI. Esto es una inferencia a partir de mis medidas.

Veredicto sobre el cambio:

- **No debilita la medida.**
- **No es cierto que el test "siga detectando"** un salto causado por la cuenta: no lo detectaba en b350df3 y no lo detecta en 156549b.
- El cambio hace que el test pase en verde en el caso en que, en CI, delataba que no estaba viendo la cuenta (V2-0013-CI-01).

---

## Hallazgos nuevos

### V2-0013-CI-01: el E2E de CLS del sitio nunca ve contar la cifra y pasa en verde con una regresión

- Severidad: Media. Es el único control E2E del salto de contenido de las cifras, y el cambio de 156549b oculta el síntoma que lo delataba en CI.
- Enfoque: B (tests que no prueban lo que dicen).
- Veredicto: CONFIRMADO.
- Ubicación: `apps/investor-site/tests/e2e/adv4.spec.ts:81-108`, frente a `apps/investor-site/src/styles/global.css:93` (`scroll-behavior: smooth`).
- Reproducción:
  1. Una copia del bucle del test que además registre `el.getBoundingClientRect().top`, `scrollY` y el número de textos distintos de `.key-v`.
     - Resultado: `kt0` entre 15 205 y 33 311 px, `textos=1` en las 5 cifras, en escritorio y móvil.
  2. La misma copia con `{ block: "start", behavior: "instant" }` y `scrollBy({ top: -120, behavior: "instant" })`.
     - Resultado: `kt0=203` y la cuenta corre.
  3. Agregar `el.style.display = t < 1 ? "block" : "";` después de `el.textContent = figureAt(...)` en `src/pages/index.astro`, y correr `npx playwright test tests/e2e/adv4.spec.ts -g CLS --repeat-each 2`.
     - Resultado: el test pasa en las 4 corridas.
     - La sonda con desplazamiento instantáneo marca `mvp … ROJO` en una de 4. La regresión es débil, pero el test no puede verla de ninguna forma, porque nunca ve la cuenta.
- Impacto:
  - Un salto de contenido causado por la cuenta pasaría el E2E sin aviso.
  - En CI, la medida vieja fallaba de forma intermitente porque la página todavía se movía. La medida nueva normaliza ese movimiento y el test queda en verde sin haber visto la cuenta.
  - El comentario nuevo atribuye el fallo a una isla que se monta. Mis medidas apuntan al desplazamiento suave.
- Corrección propuesta:
  - Desplazar con `behavior: "instant"`, o esperar a que `scrollY` se estabilice.
  - Afirmar que la cifra está en la ventana antes de muestrear.
  - Afirmar que hubo más de un texto durante el muestreo, para que el test no pueda pasar sin ver la cuenta.
  - La aserción del adversario no cambia.
- Estado: Abierto.

### V2-0013-CI-02: el encabezado de `adv4.spec.ts` dice que las aserciones no cambian, pero la medida del test de CLS sí cambió

- Severidad: Info.
- Enfoque: H.
- Veredicto: CONFIRMADO.
- Ubicación: `apps/investor-site/tests/e2e/adv4.spec.ts:1-3`, frente a `docs/revisiones/PR-0014/adv4/e2e/adv4-0014.spec.ts:89`.
- Reproducción:
  ```
  diff docs/revisiones/PR-0014/adv4/e2e/adv4-0014.spec.ts apps/investor-site/tests/e2e/adv4.spec.ts
  ```
  - El diff muestra que `y` pasó de `lede.getBoundingClientRect().top` a `lede.getBoundingClientRect().top - box.top`.
  - El encabezado sigue diciendo que solo cambiaron el puerto y los títulos y que "Las aserciones no cambian".
- Impacto:
  - Es un test adoptado del adversario 4 de PR-0014. PRUEBAS_ADVERSARIALES.md §1 no permite al autor modificar tests de especificación o tests rojos del adversario.
  - El `expect` es el mismo, pero lo que se compara cambió, y el registro no lo dice.
  - El cambio no aparece en la tabla de `PR-0013.md` como corrección de ningún hallazgo; solo se menciona en el mensaje del commit.
  - ian decide si este cambio era admisible.
- Corrección propuesta: actualizar el encabezado y anotar el cambio en el registro consolidado. Lo que se haga con el test depende de V2-0013-CI-01.
- Estado: Abierto.

## Riesgos que quedan

- ADV-0013-CI-07 (Alta) sigue abierto y pendiente de ian. No estaba en mi encargo.
- Los cambios de `long-runs.yml` (V1-0013-CI-03 y -05) no se han corrido en GitHub. Solo verifiqué la mecánica en local, con los scripts literales de los pasos.
- El control E2E de CLS del sitio no protege nada hasta que se corrija V2-0013-CI-01.

## Para la memoria del proyecto (sugerencia)

- En este entorno, el plan completo de `long-runs.yml` (generación de mutantes, plan y `measured`) tardó 610 s. Da 40 trozos de 33 archivos, y 27 de esos archivos tienen mutantes.
- En el sitio, `html { scroll-behavior: smooth }` hace que cualquier E2E que llame a `scrollIntoView` o `scrollBy` sin `behavior: "instant"` pueda quedar sin desplazar.

Las dos cosas las medí en esta verificación.
