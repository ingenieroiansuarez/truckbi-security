# Verificación 1 de PR-0015: correcciones en `a34a3fa`

- **Verificador:** subagente nuevo e independiente. No escribí el código, no encontré los hallazgos y no soy el adversario.
- **Commit verificado:** `a34a3fa`, rama `claude/project-thread-lfnzfr`. Las correcciones están en `4c3a62d`, y hay dos commits de CI: `bc6827c` y `a34a3fa`.
- **Copia de trabajo:** worktree `/tmp/verif-15`, con HEAD separado. Sigue ahí.
  - Usé dos worktrees auxiliares, `/tmp/verif-15-4c` (en `4c3a62d`) y `/tmp/verif-15-main` (en `origin/main`). Ya los quité con `git worktree remove`.
  - No toqué el checkout ni la rama de `/home/claude/truckbi-security`.
- **No hice** commits, push, PRs ni comentarios en GitHub.
- **Archivos míos** en `/tmp/verif-15/verif/`:
  - `verif.playwright.config.ts`: puertos 4351/4352, sin webServer.
  - `orig-vci2.md`: el informe original de V2, para el diff.
  - Los logs de los servidores.
- **Servidores que levanté:** PIDs 14432 (4351), 14386 (4352), 18589 (4321, dist de main), 19065 (4321, dist propio) y 18620 (4322). Los detuve todos por PID. Al terminar, 4321, 4322, 4351 y 4352 no responden. No había servidores ajenos en esos puertos.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V2-0013-CI-01 | **Verificado** |
| V2-0013-CI-02 | **Verificado** |
| ADV-0015-01 | **Verificado** |
| ADV-0015-02 | **Verificado**. El test adoptado ADV-0015-01 es inestable: ver V1-0015-03 |
| ADV-0015-03 | **Parcial**: cubre el caso reportado, pero solo compara `/` (V1-0015-02) |
| ADV-0015-04 | **Verificado** |
| ADV-0015-05 | **Verificado** |
| ADV-0015-06 | **Verificado** |

Hallazgos nuevos:

- V1-0015-01 (Media): `pnpm check` falla. Es la causa del rojo del CI del sitio en `a34a3fa`.
- V1-0015-02 (Baja).
- V1-0015-03 (Baja).
- V1-0015-04 (Info).

**Commits de CI:**

- `bc6827c` es correcto.
- `a34a3fa` no cambia ninguna aserción. Pero introduce uno de los 4 errores de V1-0015-01 y no quedó registrado en `PR-0015.md`.

## Evidencia por hallazgo

### V2-0013-CI-01: el E2E de CLS nunca veía contar la cifra — Verificado

Lo que cambió en `adv4.spec.ts:87-120`:

- El desplazamiento es `behavior: "instant"` y va dentro del mismo `evaluate` que mide.
- "Contó" exige ver un valor menor al 10 % del final.
- Hay hasta 3 intentos con página nueva.
- Si no contó en 3 intentos, se agrega al `report`, así que el test ya no puede pasar sin medir.

Corridas (`-g "CLS|ADV-0015"`, con mis servidores):

| Build | Resultado |
|---|---|
| Con el arreglo (`a34a3fa`), `--repeat-each 3` | **18 passed** |
| `index.astro` de `origin/main` (sin arreglo), `--repeat-each 3` | CLS **✘ 6 de 6** (escritorio y móvil). Ejemplo: `presupuesto-hardware: alturas 207/137 lede.top 439/369 …` y `costos: alturas 141/104 lede.top 507/470 …`. ADV-0015-01 **✘ 6 de 6**. ADV-0015-02 ✓, como se espera |
| Regresión débil del propio V2 (`el.style.display = t < 1 ? "block" : ""` en el bucle), con el arreglo, `--repeat-each 2` | CLS **✘ 4 de 4** (ej.: `roadmap: alturas 137/277 …`). ADV-0015-01 ✘ 4 de 4. Antes pasaba 4 de 4 |
| Cuenta desactivada (`if (false && !calm && …)`) | CLS ✘ y ADV-0015-01 ✘ (`que-es: no contó`, … `avance: no contó`). Ya no da verde sin medir. Nota: en local el CLS falla por `Test timeout of 30000ms exceeded` y no por su mensaje (ver V1-0015-03) |

Comprobé que cada build era el servido: el md5 de `curl localhost:4351/` es igual al de `dist/index.html` en cada caso.

### V2-0013-CI-02: el encabezado de `adv4.spec.ts` — Verificado

- El encabezado (`adv4.spec.ts:4-9`) ahora describe los cambios del test de CLS:
  - desplazamiento instantáneo;
  - exigencia de ver el arranque, con 3 intentos;
  - `offsetTop` en vez de `getBoundingClientRect`.
- `PR-0015.md` anota el cambio.
- La línea 3 conserva "Las aserciones no cambian", pero está acotada por el párrafo siguiente ("La aserción final no cambia").
- Sigue siendo una modificación de un test adoptado de adversario. Decide ian.

### ADV-0015-01: la caja queda con min-width en px para siempre — Verificado

- `releaseBox` limpia `minWidth` y `minHeight` cuando termina la última cuenta de la caja.
- El script llama `else if (box) releaseBox(box)` cuando `t >= 1`, cuando el texto ya es el final, o cuando se pausa (con la pausa, `figureAt(…,1)` da el final).
- Test ADV-0015-02 (contar a 1280 px y achicar a 375 px):
  - Con `a34a3fa`: ✓ en 6 de 6.
  - Con el `index.astro` de `7c5e5f9` (reserva sin soltar): **✘ 4 de 4** (escritorio y móvil, `--repeat-each 2`). El test detecta la regresión y el arreglo la quita.
- Con el arreglo, CLS y ADV-0015-01 siguen en verde en esas mismas corridas (8 de 8).

### ADV-0015-02: el E2E de CLS es poco fiable y no mide la cabecera — Verificado

- Punto 1, falso verde en escritorio:
  - Sin el arreglo, el CLS fallaba en 6 de 6 en mis corridas, y 3 de esas 6 eran de escritorio.
  - El adversario observó 1 verde de 3 en escritorio.
- Punto 2: la condición ahora es "valor < 10 % del final".
- Puntos 3 y 4: ADV-0015-01 se adoptó sin cambios. Lo comprobé con `diff docs/revisiones/PR-0015/adv1/e2e/adv-0015.spec.ts apps/investor-site/tests/e2e/adv-0015.spec.ts`: solo difiere en la línea de comentario añadida. Mide el ancho y el alto de `.section-head` y la posición del elemento siguiente, en las 10 cifras.
- Punto 5: ADV-0015-02 adoptado.
- Lo que queda abierto: el ADV-0015-01 adoptado conserva la condición débil `texts.size > 1` y no reintenta. Produce rojos falsos bajo carga (V1-0015-03). Es un fallo en la dirección segura, pero hace al E2E inestable.

### ADV-0015-03: el E2E corre contra el servidor de otro árbol — Parcial

- Playwright 1.63 corre los plugins de webServer antes de los `globalSetup`. Lo vi en `lib/runner/index.js:6321-6327`: `createPluginSetupTasks` va antes que `globalSetups`. Así que la comprobación ve el servidor ya levantado.
- Prueba con un servidor ajeno: `astro preview --port 4321` desde `/tmp/verif-15-main` (dist de main) y mi `headers-server` en 4322. Con la config del repo, `playwright test … -g CLS` aborta con `Error: http://localhost:4321 no sirve el dist/ de …/dist: detén el servidor que quedó abierto…`. **Lo corrige.**
- Con mis servidores sirviendo mi dist en 4321/4322, `globalSetup` pasa y el E2E completo corre (abajo).
- Límite (V1-0015-02): solo compara `/`. Lo cambié así:
  - Agregué `<p>VERIF-MUT</p>` a `src/pages/documentos/[slug].astro` y reconstruí.
  - `dist/documentos/roadmap/index.html` cambió (de `773fdd01…` a `d3a4d4a6…`), pero `dist/index.html` quedó igual (`0b8efce6…`).
  - Un servidor ajeno con documentos distintos pasa la comprobación.
  - Al revés, un cambio en `src/lib/figure-box.ts` sí cambia `index.html`, porque cambia el hash del script (`BqscGDHJ` → `CDRkbzr9`).

### ADV-0015-04: la lógica nueva no tiene test unitario — Verificado

- La lógica está en `src/lib/figure-box.ts`, dentro de `coverage.include`.
- `pnpm test`: **164 passed**. Cobertura: Statements 100 % (257/257), Branches 100 % (144/144), Functions 100 % (63/63) y Lines 100 % (222/222).
- `pnpm exec stryker run --mutate src/lib/figure-box.ts`: **25 mutantes, 25 muertos, 100.00 %**.
- Las 3 líneas que quedan en `index.astro` (import, `reserveBox`, `releaseBox`) no tienen test unitario, pero las cubre el E2E: ADV-0015-02 detecta la falta de `releaseBox`.

### ADV-0015-05: la trazabilidad apuntaba a un informe fuera de `main` — Verificado

- Comparé `git show origin/feat/sprint-04-outbox-sync:docs/revisiones/PR-0013/verificador-ci-2.md` (en `cfa04e5`) con `docs/revisiones/PR-0015/verificador-ci-2-pr0013.md`: **son idénticos**.
- `PR-0015.md` existe y enlaza la copia.
- El registro no menciona `bc6827c` ni `a34a3fa` (V1-0015-04).

### ADV-0015-06: el comentario no describía lo medido — Verificado

- El comentario de `index.astro:1050-1051` ahora dice "un número más corto ocupaba una línea menos (en escritorio y en móvil) y la lede subía".
- Coincide con lo que medí sin el arreglo:
  - Escritorio: ancho de la cabecera 1184 constante y `key.h 207/137`.
  - Móvil: ancho 380 constante y `key.h 141/104`.

## Hallazgos nuevos

### V1-0015-01: `pnpm check` falla con 4 errores; el job del sitio en CI se corta en "Tipos (astro check)"

- **Severidad:** Media. Bloquea toda la compuerta del sitio: unitarios, Stryker y E2E no llegan a correr en CI. Además, el registro afirma algo falso.
- **Ubicación:** `apps/investor-site/tests/e2e/support/same-build.ts:4,5,7` (de `4c3a62d`) y `apps/investor-site/playwright.config.ts:11` (de `a34a3fa`), frente a `tsconfig.json` (`include: ["**/*"]`, sin tipos de Node).
- **Reproducción:**
  - `pnpm check` en `a34a3fa`: `Result (54 files): - 4 errors`. Son estos:
    - `playwright.config.ts:11:12 ts(2591) Cannot find name 'process'`
    - `same-build.ts:7:34 ts(2339) Property 'dirname' does not exist on type 'ImportMeta'`
    - `same-build.ts:5:31 Cannot find name 'node:path'`
    - `same-build.ts:4:30 Cannot find name 'node:fs'`
  - En `4c3a62d`: 3 errores (los de `same-build.ts`).
  - En `origin/main`: `0 errors`.
  - En GitHub, la corrida `49575415451` (headSha `a34a3fa…`), job "Sitio de inversionistas", falla en el paso **"Tipos (astro check)"** con esos mismos 4 errores. Los pasos siguientes quedan omitidos.
- **Impacto:**
  - `PR-0015.md` dice "`pnpm astro check`: 0 errores", y no se corresponde con el head.
  - El CI del sitio no puede ponerse en verde.
  - Lo que el registro presenta como comprobado en CI (unitarios, Stryker, E2E) no ha corrido allí.
- **Corrección propuesta (no la apliqué):**
  - Dar tipos de Node a esos archivos: `@types/node` con `types`, o un tsconfig propio para `tests/e2e`.
  - O excluirlos de `astro check` sin debilitar la comprobación del resto.

### V1-0015-02: `same-build.ts` solo compara `/`

- **Severidad:** Baja.
- **Problema:** un servidor que sirve otro build cuya única diferencia está en `/documentos/*` pasa la comprobación. La prueba está en el detalle de ADV-0015-03.
- **Además:** tampoco detecta un `dist/` propio desactualizado respecto de `src/`. Con `reuseExistingServer` no se reconstruye.
- **Corrección propuesta:** comparar todas las páginas de `dist/`, o un hash del build expuesto por el servidor.

### V1-0015-03: el ADV-0015-01 adoptado da rojos falsos bajo carga, y los tests nuevos van justos con el presupuesto local de 30 s

- **Severidad:** Baja. Falla en la dirección segura (rojo falso), pero vuelve inestable el E2E.
- **Reproducción:**
  - E2E completo (`pnpm e2e`, 2 workers en 4 CPU), 2 corridas:
    - 1.ª: **1 failed, 159 passed, 6 skipped**. ADV-0015-01 [escritorio] falló con `"que-es: no contó"`.
    - 2.ª: **160 passed, 6 skipped**.
  - Con `-g "ADV-0015-01|CLS" --repeat-each 5` (2 workers): 20 passed.
  - Con `--workers 4 --repeat-each 4`, 2 corridas:
    - Primera: 7 failed de 16.
    - Segunda: 9 failed de 16. La mayoría por timeout de 30 s, más `arquitectura: no contó` en 2 de móvil, y `presupuesto-hardware: la cifra no contó mientras se medía en 3 intentos` en el CLS.
  - Duraciones sin carga:
    - ADV-0015-01: unos 22 s.
    - ADV-0015-02: unos 27 s en móvil.
    - El CLS, si una cifra no cuenta, pasa de 30 s y falla por timeout antes de dar su mensaje (visto con la cuenta desactivada).
- **Corrección propuesta:**
  - Dar a ADV-0015-01 el mismo reintento y la misma condición de "contó" que el CLS.
  - O ajustar el presupuesto local de esos tests (`test.slow()`) en lugar de depender del de CI.

### V1-0015-04: `PR-0015.md` no registra los commits de CI ni refleja el estado del head

- **Severidad:** Info.
- **Problema:**
  - `bc6827c` (workflow) y `a34a3fa` (presupuesto de tiempo de 90 s en CI) no aparecen en el registro.
  - Los resultados de "Comandos y resultados" no corresponden a `a34a3fa`: ver V1-0015-01.

## Revisión de los commits de CI

- **`bc6827c`** (`mkdir -p "$RUNNER_TEMP/bin"` antes de `corepack enable`): correcto y sin efecto sobre tests.
  - En local, `corepack enable --install-directory /tmp/…/inexistente/bin` da `Internal Error: ENOENT … lstat`, rc=1.
  - Con `mkdir -p` antes: rc=0 e instala `pnpm`, `pnpx`, `yarn` y `yarnpkg`.
  - En la corrida `49575415451`, el paso de corepack sale ✓.
- **`a34a3fa`** (`timeout: process.env["CI"] ? 90_000 : 30_000`):
  - No cambia aserciones ni el `expect.timeout`. Solo sube el presupuesto por test en CI. No vi que esconda un defecto funcional.
  - Pero introduce uno de los errores de V1-0015-01 (`process` sin tipos).
  - No quedó registrado (V1-0015-04).
  - No pude comprobar la causa que da el mensaje ("9 cortes" en la corrida `49564732968`): `gh run view --log-failed` responde "run … is still in progress". Solo vi que el paso E2E de ese job está en ✘.
  - Si los tests "esperan a que el capítulo quede quieto" más de 30 s en hardware modesto, eso merece mirarse aparte. Es una observación, no un hallazgo.

## Fallos de CI ajenos a este PR (observados, no son hallazgos de PR-0015)

- **G13**, `tests/invariants/test_inv01_no_actuation.py::test_src_trees_contain_only_inspected_files`, falla también en `origin/main` en local (`1 failed`). Marca todos los archivos de `apps/investor-site/src`. Este PR agrega uno más (`src/lib/figure-box.ts`).
- **G23**, markdownlint (corrida `49575415307`): los errores son de `docs/revisiones/PR-0014.md` y `apps/investor-site/.design/referencias.md`. Los dos llegaron a main por última vez en `2f6e95e` (PR #14) y este PR no los toca. No hay errores en los archivos de PR-0015.

## Lo que no pude revisar

- No corrí el CI en GitHub. Solo leí las corridas `49575415451` y `49575415307` sobre `a34a3fa`.
- No pude ver el log de la corrida `49564732968` (sigue en curso).
- Solo usé Chromium de Playwright, sin Safari, Firefox ni un giro físico de dispositivo.
- No corrí Stryker completo del sitio, solo `figure-box.ts`.
- No tenía markdownlint en local.

## Comandos ejecutados (resultados reales)

1. `git worktree add /tmp/verif-15 a34a3fa`: OK.
2. `pnpm install --frozen-lockfile`: OK.
3. `pnpm check` en `a34a3fa`: **4 errors**. En `4c3a62d`: 3 errors. En `origin/main`: 0 errors.
4. `pnpm test`: 164 passed; cobertura 100 % en las cuatro métricas.
5. `pnpm build`: `6 page(s) built`.
6. `pnpm exec stryker run --mutate src/lib/figure-box.ts`: 25/25 muertos, 100.00 %.
7. Con `verif.playwright.config.ts` (4351), `-g "CLS|ADV-0015"`:
   - `a34a3fa`, `--repeat-each 3`: 18 passed.
   - `index.astro` de main, `--repeat-each 3`: 12 failed (CLS 6/6, ADV-0015-01 6/6) y 6 passed (ADV-0015-02).
   - `index.astro` de `7c5e5f9`, `--repeat-each 2`: 4 failed (ADV-0015-02 4/4) y 8 passed.
8. Con la config del repo, servidor ajeno (dist de main) en 4321: aborta en `globalSetup` con "no sirve el dist/ de …".
9. Con la config del repo y mis servidores en 4321/4322:
   - Regresión de V2 (`display: block`), `--repeat-each 2`: 8 failed de 8.
   - Cuenta desactivada: 4 failed (`no contó` y timeout de 30 s).
10. Regresión en `[slug].astro`: `dist/index.html` sin cambios (md5 `0b8efce6…`), `documentos/roadmap/index.html` cambiado.
11. `pnpm e2e` completo, 2 corridas: 1 failed / 159 passed / 6 skipped, y luego 160 passed / 6 skipped.
12. `-g "ADV-0015-01|CLS" --workers 4 --repeat-each 4`, 2 corridas: 7 failed de 16 y 9 failed de 16. Con 2 workers y `--repeat-each 5`: 20 passed.
13. `diff` del informe original de V2 frente a la copia: idénticos. `diff` del spec del adversario frente al adoptado: solo una línea de comentario.
14. `corepack enable --install-directory` sin el directorio: rc=1, ENOENT. Con `mkdir -p` antes: rc=0.
15. `gh run view 49575415451` y `49575415307` (headSha `a34a3fa`): sitio ✘ en "Tipos (astro check)", G13 ✘ y G23 ✘ (causas arriba).
16. `uv run pytest tests/invariants/test_inv01_no_actuation.py -k test_src_trees_contain_only_inspected_files`: 1 failed en `a34a3fa` y 1 failed en `origin/main`.
17. Todos los `index.astro` y `[slug].astro` modificados se restauraron con `git checkout` y se reconstruyó `dist`. `git status` en `/tmp/verif-15` muestra solo `?? verif/`.

## Para la memoria del proyecto (sugerencia)

- `astro preview` admite una sola instancia por proyecto. Un segundo arranque en otro puerto responde "Preview server already running at … 4351". Medido en esta sesión.
- `pnpm check` del sitio incluye `tests/**` y `playwright.config.ts`, y el tsconfig no tiene tipos de Node. Cualquier uso de `process`, `node:*` o `import.meta.dirname` en esos archivos rompe el paso "Tipos" del CI. Medido en esta sesión.
- En memoria del proyecto no leí nada que afecte a esta tarea.
