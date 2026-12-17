# Verificación 2 de PR-0015: correcciones en `80d44bc`

- **Verificador:** subagente nuevo e independiente. No escribí el código, no encontré los hallazgos y no soy el adversario ni el verificador 1.
- **Commit verificado:** `80d44bc` (rama `claude/project-thread-lfnzfr`).
- **Copia de trabajo:** worktree `/tmp/verif2-15`, con HEAD separado. Sigue ahí.
  - Usé un worktree auxiliar, `/tmp/verif2-15-a34` (en `a34a3fa`), y ya lo quité con `git worktree remove --force`.
  - No toqué `/home/claude/truckbi-security`: sigue en `claude/project-thread-lfnzfr`, sin cambios. Tampoco toqué `/tmp/verif-15`.
- **No hice** commits, push ni comentarios en GitHub.
- **Archivos míos** en `/tmp/verif2-15/verif/`:
  - `timeout/`: spec y config para comprobar `--timeout` y `test.slow()`.
  - `foreign/`: copia del `dist/` servida como "servidor ajeno".
  - `ci-sitio-80d44bc.log`: log del job del sitio en CI.
  - Los logs de los servidores.
- **Servidores que levanté:**
  - 4321: `astro preview`, PIDs 10406, 13582 y 22032 (este último desde el worktree de `a34a3fa`).
  - 4321: `headers-server` ajeno, PID 13214.
  - 4322: `headers-server`, PIDs 10359, 13865 y 14345.
  - 4322: `headers-server` ajeno, PID 13446.
  - Un `astro preview` (PID 13492) que, al encontrar 4321 ocupado, se fue en silencio a **4323**.
  - Los detuve todos por PID. Al final, 4321, 4322 y 4323 no responden.
  - Antes de empezar, 4321, 4322 y 4351/4352 estaban libres: no había servidores ajenos.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V1-0015-01 (`pnpm check` falla) | **Verificado** |
| V1-0015-02 (`same-build` solo compara `/`) | **Verificado** |
| V1-0015-03 (ADV-0015-01 inestable; tests justos con 30 s) | **Parcial**: ADV-0015-01 y CLS corregidos; ADV-0015-02 sigue sin `test.slow()` y se corta a 30 s bajo carga |
| V1-0015-04 (registro de commits de CI) | **Verificado**, con una imprecisión en el registro (V2-0015-03) |
| ADV-0015-03 completo | **Parcial**: el caso reportado (servidor de otro árbol) queda cubierto en las 6 páginas. Queda un hueco del mismo tipo en 4322: las cabeceras de `vercel.json` no se comparan (V2-0015-01) |

Hallazgos nuevos:

- **V2-0015-01** (Baja): la comprobación no cubre las cabeceras de 4322. Un `headers-server` reutilizado sirve el `vercel.json` del momento en que arrancó, y el test de la CSP da verde aunque la CSP del árbol esté rota. Reproducido.
- **V2-0015-02** (Info, decide ian): el autor modificó un test adoptado del adversario (ADV-0015-01). Comprobé que sigue detectando la regresión.
- **V2-0015-03** (Info): la fila de ADV-0015-03 en `PR-0015.md` describe el `same-build.ts` viejo, que ya no existe.

**CI de `80d44bc`** (run `49589225304`):

- El job "Sitio de inversionistas" está en **verde**: tipos 0 errores, 164 unitarios, Stryker 98,12 % (umbral 80), E2E 160 passed y 6 skipped.
- Falla G10/G13 (`test_src_trees_contain_only_inspected_files`), el mismo fallo previo que ya tiene `main`.
- En `docs-ci` (`49589225283`) falla G23, solo por `PR-0014.md` y `.design/referencias.md`. No hay errores en los archivos de PR-0015.

## Evidencia por hallazgo

### V1-0015-01: Verificado

- `pnpm check` en `a34a3fa` (worktree auxiliar): `Result (54 files): - 4 errors`. Son los 4 que reportó V1: `process` en `playwright.config.ts:11`, y `node:fs`, `node:path` e `import.meta.dirname` en `same-build.ts`.
- `pnpm check` en `80d44bc`: `- 0 errors - 0 warnings - 2 hints`.
- En CI (job `152701621440`), el paso "Tipos (astro check)" sale ✓ con `Result (54 files): - 0 errors`, y los pasos siguientes ✓.
- **El presupuesto de 90 s sigue vigente en CI.** El log muestra `> playwright test --trace off --timeout=90000`, así que pnpm pasa el argumento al script `e2e`.
- Con mi spec en `verif/timeout/`:
  - `--timeout=90000` → `info.timeout` vale 90000, y tras `test.slow()` vale 270000.
  - Sin la bandera: 30000 → 90000.
- Ninguna aserción ni `expect.timeout` cambia.
- Observación (no es hallazgo): `same-build.mjs`, igual que `headers-server.mjs`, queda fuera de la comprobación de tipos.

### V1-0015-02: Verificado

- `same-build.mjs` recorre las 6 páginas `.html` de `dist/` en 4321 y en 4322.
- **Control:** un servidor ajeno (`headers-server` desde `/tmp/verif2-15/verif/foreign`, PID 13214) sirve en 4321 una copia idéntica del `dist`. El globalSetup pasa (`1 passed`).
- **Mutación solo en `/documentos/roadmap/`** del servidor ajeno (`<p>VERIF2-MUT</p>`), con `/` byte a byte igual (md5 `42d9aeb1…`, el mismo de mi `dist/index.html`):
  - Resultado: `Error: http://localhost:4321/documentos/roadmap/ no sirve el dist/ de /tmp/verif2-15/apps/investor-site/dist: …`.
  - La versión anterior, que solo comparaba `/`, la habría dejado pasar.
- **Límite que el registro reconoce:** un `dist/` propio desactualizado respecto de `src/` no se detecta.
- **Límite que el registro no reconoce:** V2-0015-01.

### V1-0015-03: Parcial

Lo corregido:

- ADV-0015-01 usa la misma condición de "contó" que el CLS (un valor < 10 % del final) y reintenta 3 veces. Los dos tests tienen `test.slow()`.
- Siguen detectando las regresiones (con el `index.astro` de `origin/main`, reconstruido y comprobado por md5 que era el servido, `--repeat-each 2`):
  - **8 failed de 8.** CLS 4/4 y ADV-0015-01 4/4.
  - Ejemplo de mensaje: `presupuesto-hardware: ancho 1184 alto 584/514 siguiente 15643/15574 key.h 207/137 …`.
- Con la cuenta desactivada (`if (false && !calm && …)`), los 4 fallan con su mensaje, no por timeout:
  - `que-es: no contó en 3 intentos` … `avance: …`.
  - `presupuesto-hardware: la cifra no contó mientras se medía en 3 intentos`.
  - El peor caso de ADV-0015-01 tarda 1,2 min, dentro del presupuesto local de 90 s con `slow`.
- Sin carga (2 workers):
  - `-g "CLS|ADV-0015" --repeat-each 3`: **18 passed**.
  - `pnpm e2e` completo, 2 corridas: **160 passed y 6 skipped** las dos veces.

Lo que queda:

- **ADV-0015-02 no recibió `test.slow()`.** V1 lo citó en este mismo hallazgo ("unos 27 s en móvil").
  - Medido sin carga: 27,9 s, 28,4 s y 29,2 s en móvil.
  - En CI: **37,4 s** en móvil y 29,6 s en escritorio, que ya pasan de 30 s y solo caben por los 90 s del CI.
  - Con `--workers 4 --repeat-each 2`: `✘ [movil] ADV-0015-02 … Error: page.waitForTimeout: Test timeout of 30000ms exceeded`. Es un timeout sin mensaje, no una aserción.
- En esa misma corrida, ADV-0015-01 dio 2 ✘ en escritorio (`arquitectura/construccion/mvp: no contó en 3 intentos`) y CLS dio 1 ✘ (`roadmap: …`). Resultado total: 4 failed y 8 passed.
- El registro reconoce el "no contó" con 4 workers, pero no el timeout de ADV-0015-02.
- Una nota: con `easeOutCubic`, el tramo < 10 % dura unos 40-60 ms (2-4 cuadros), sea cual sea la cifra. Por eso la condición es frágil bajo carga. Falla en la dirección segura.

### V1-0015-04: Verificado

- `PR-0015.md` tiene ahora:
  - una sección "Cambios de CI en este PR", con `bc6827c` y `a34a3fa` y el paso a `--timeout=90000`;
  - una sección "Fallos de CI que no son de este PR" (G13 y G23);
  - comandos del "head final".
- Comprobé las afirmaciones del registro:
  - Que G13 y G23 no son de este PR coincide con los logs de CI de `80d44bc`.
  - "E2E completo, dos corridas: 160 pasan y 6 se saltan" coincide con mis 2 corridas.
  - "`pnpm check`: 0 errores" coincide.
- La imprecisión que queda se reporta en V2-0015-03.

### ADV-0015-03: Parcial

- **Caso original reproducido:** un `astro preview --port 4321` lanzado desde otro árbol (`/tmp/verif2-15-a34`, PID 22032) y la config del repo en mi copia. `playwright test -g CLS` aborta: `Error: http://localhost:4321/ no sirve el dist/ de /tmp/verif2-15/apps/investor-site/dist`. **Lo cubre.**
  - Nota: entre worktrees, `dist/index.html` siempre difiere, porque los `uid` de `astro-island` cambian según el árbol, aunque el código sea igual. Las 5 páginas de documentos sí salieron idénticas.
- **Lo que no cubre:**
  - El `dist/` propio desactualizado, que está documentado.
  - Las cabeceras de 4322 (V2-0015-01).
  - Los archivos que no son HTML (PDF de `public/documentos`, `stamp.json`). Esto es menor: el E2E solo comprueba el `%PDF-`.
- El adversario también proponía "anotar con qué servidor y qué build se obtuvieron los resultados". El registro solo dice "en el head final".

## Hallazgos nuevos

### V2-0015-01: `same-build` no comprueba las cabeceras de 4322; un `headers-server` reutilizado da verde a una CSP rota

- **Severidad:** Baja. Solo afecta al entorno local con servidores reutilizados: en CI el servidor es nuevo. Pero es la misma clase de falso verde que ADV-0015-03.
- **Ubicación:**
  - `apps/investor-site/tests/e2e/support/same-build.mjs`: compara solo el cuerpo de los `.html`.
  - `tests/e2e/support/headers-server.mjs:9`: lee `vercel.json` una sola vez, al arrancar.
  - `playwright.config.ts`: `reuseExistingServer: true` en 4322.
- **Reproducción, en el mismo árbol:**
  1. Arranqué `node tests/e2e/support/headers-server.mjs 4322` (PID 14345) con el `vercel.json` correcto, y `astro preview` en 4321.
  2. Quité `frame-ancestors 'none'` de `vercel.json` (`grep -c frame-ancestors vercel.json` → 0).
  3. `pnpm exec playwright test --trace off -g "la CSP no bloquea nada"` → **`2 passed`**: falso verde. El globalSetup pasa porque el HTML es idéntico.
  4. Control: un `headers-server` arrancado con el `vercel.json` roto → `2 failed`, `Expected substring: "frame-ancestors 'none'"`.
  5. También pasa con un servidor de otro árbol que tenga el mismo `dist` y el `vercel.json` correcto: `2 passed` con mi `vercel.json` roto.
- **Impacto:** un cambio que solo toque `vercel.json` (la CSP) puede verificarse en local contra la CSP vieja. Los tests de CSP de `robustness.spec.ts` y `adv4.spec.ts:183` quedan sin valor en ese caso.
- **Corrección propuesta (no la apliqué):**
  - Que `same-build.mjs` compare también las cabeceras de 4322 con las reglas de `vercel.json` leído en el momento.
  - O que `headers-server` lea `vercel.json` en cada petición.
  - O no reutilizar 4322.
  - Y anotar el límite en el registro.

### V2-0015-02: el autor modificó el test adoptado ADV-0015-01 (Info, decide ian)

- `PRUEBAS_ADVERSARIALES.md:9` prohíbe al autor "modificar … tests rojos del adversario", y la línea 44 dice "sin modificar su aserción".
- El `expect(report).toEqual([])` final no cambia. Pero el criterio que decide si una muestra cuenta sí cambió: antes era `texts.size > 1`, ahora es "valor < 10 % del final". Además, se agregaron reintentos y `test.slow()`.
- `diff docs/revisiones/PR-0015/adv1/e2e/adv-0015.spec.ts apps/investor-site/tests/e2e/adv-0015.spec.ts` confirma que es el único bloque cambiado, y que ADV-0015-02 está intacto.
- El encabezado dice "Único cambio" y "Las aserciones no cambian". En realidad son dos cambios (criterio y reintentos, más `test.slow()`), y el criterio de reporte cambió.
- **No lo debilita en la práctica:** sigue rojo 4/4 contra la regresión y rojo con mensaje con la cuenta desactivada (ver V1-0015-03).
- Una pérdida teórica: un salto de layout visto en un intento que no "contó" ya no se reporta. Solo importaría si el defecto fuera intermitente.
- El cambio lo propuso el propio V1. Aun así, según la metodología, lo decide ian.

### V2-0015-03: la fila de ADV-0015-03 en `PR-0015.md` describe código que ya no existe (Info)

- `docs/revisiones/PR-0015.md:26` todavía dice que `tests/e2e/support/same-build.ts` "compara el `/` de 4321 y 4322 con `dist/index.html`".
- El archivo fue borrado y reemplazado por `same-build.mjs`, que compara las 6 páginas.
- La fila de V1-0015-02 sí lo describe bien. La de ADV-0015-03 debería apuntar a esa, o actualizarse.

## Revisión del commit `80d44bc` completo

- **`.github/workflows/ci.yml`:** el único cambio es `pnpm e2e` → `pnpm e2e --timeout=90000`, con su comentario. Es el mismo presupuesto que antes estaba en la config. No toca umbrales ni aserciones. Verificado en el log de CI.
- **`playwright.config.ts`:** sale el `timeout` condicional y el `globalSetup` pasa a apuntar a `.mjs`. En local el presupuesto vuelve a los 30 s por defecto.
- **`adv4.spec.ts`:** solo agrega `test.slow()`. Es presupuesto de tiempo, no una aserción.
- **`adv-0015.spec.ts`:** ver V2-0015-02.
- **`same-build.mjs`:** es correcto para lo que dice hacer. Los límites están en V2-0015-01.
- **Documentación:** `verificador-1.md` es idéntico al informe de V1 tal como lo leí. `verif1/verif.playwright.config.ts` es la config de V1.
- **Resultado:** no encontré que el commit baje un umbral, desactive o salte un test, ni que esconda un defecto funcional.

## Lo que no pude revisar

- No corrí el CI en GitHub. Solo leí las corridas `49589225304` y `49589225283` del head.
- Solo usé Chromium de Playwright.
- No corrí Stryker local. El de CI dio 98,12 %, y `figure-box.ts` 100 % (25/25).
- No tenía markdownlint en local; me basé en el log de G23.
- No investigué por qué el `uid` de `astro-island` depende del árbol. Solo lo observé.

## Comandos ejecutados (resultados reales)

1. `git worktree add /tmp/verif2-15 80d44bc`: OK.
2. `pnpm install --frozen-lockfile`: OK.
3. `pnpm check`:
   - En `80d44bc`: 0 errors, 0 warnings, 2 hints.
   - En `a34a3fa`: 4 errors (los de V1).
4. `pnpm build`: `6 page(s) built`.
5. `playwright test -g "CLS|ADV-0015" --repeat-each 3 --workers 2`, con mis servidores: **18 passed** (3,2 min).
6. Con el `index.astro` de `origin/main` (md5 servido = md5 del `dist`), `-g "ADV-0015-01|CLS" --repeat-each 2`: **8 failed de 8**.
7. Con la cuenta desactivada, `-g "ADV-0015-01|CLS"`: **4 failed**, todos con mensaje "no contó" (ADV-0015-01 en 1,2 min y 1,1 min).
8. Comprobación de `same-build` con servidor ajeno en 4321:
   - Copia idéntica: `1 passed`.
   - Mutación solo en `/documentos/roadmap/`: aborta con `…/documentos/roadmap/ no sirve el dist/…`.
   - `astro preview` desde el worktree de `a34a3fa`: aborta con `http://localhost:4321/ no sirve el dist/…`.
9. V2-0015-01:
   - `headers-server` en 4322 arrancado antes de romper `vercel.json`: `2 passed` (falso verde).
   - Arrancado después: `2 failed`.
   - Ajeno con `vercel.json` correcto: `2 passed`.
10. `pnpm e2e` completo, 2 corridas: **160 passed, 6 skipped** (6,1 min) y **160 passed, 6 skipped** (6,0 min).
11. `-g "ADV-0015|CLS" --workers 4 --repeat-each 2`: **4 failed y 8 passed**. ADV-0015-02 [movil] falló por `Test timeout of 30000ms exceeded`; los otros, por "no contó".
12. `verif/timeout`:
    - `--timeout=90000`: 90000, y 270000 tras `slow`.
    - Sin la bandera: 30000, y 90000 tras `slow`.
13. `gh api …/actions/runs?branch=…`, y los jobs y logs de `49589225304` y `49589225283`:
    - Sitio ✓, con `playwright test --trace off --timeout=90000` y `160 passed (9.5m)`.
    - G10/G13 ✘: `1 failed, 382 passed, 16 xfailed`, el inv01 previo.
    - G23 ✘: errores solo en `PR-0014.md` y `referencias.md`.
14. Restauré con `git checkout` todo lo que modifiqué (`index.astro`, `vercel.json`) y reconstruí el `dist`. `git status` en `/tmp/verif2-15` muestra solo `?? verif/`.

## Para la memoria del proyecto (sugerencia, medido en esta sesión)

- Si 4321 está ocupado, `astro preview --port 4321` arranca en silencio en 4323 (log: `Preview server running at http://localhost:4323`).
- `headers-server.mjs` lee `vercel.json` solo al arrancar. Tras editar `vercel.json` hay que reiniciarlo antes del E2E.
- El HTML de la portada difiere entre worktrees aunque el código sea el mismo, porque cambian los `uid` de `astro-island`. Dentro del mismo árbol, el build es determinista.
- En memoria no leí nada que afecte a esta tarea.
