# Revisión adversarial de PR #15 (commit 7c5e5f9), enfoques A, B y C (más H)

Revisor: adversario nuevo, sin el razonamiento del autor.
Copia de trabajo: `git worktree add /tmp/adv-15 7c5e5f9`. Los tests nuevos están en la rama local `adv/0015-abc` (commit `a920d59`), sin push:
- `apps/investor-site/tests/e2e/adv-0015.spec.ts`
- `apps/investor-site/adv.playwright.config.ts`: config del adversario. Usa el puerto 4331 y solo `astro preview`; ver ADV-0015-03 para el motivo.

No modifiqué código de producción. Para las pruebas de mutación cambié `index.astro` de forma temporal en mi copia, con `git show origin/main:…`, y lo restauré con `git checkout`.

## Resumen

| ID | Severidad | Enfoque | Veredicto | Título |
|---|---|---|---|---|
| ADV-0015-01 | Media | A | CONFIRMADO | El `min-width`/`min-height` en px queda puesto para siempre. Al achicar la ventana o girar el móvil, la cabecera de los 10 capítulos se desborda y queda cortada. |
| ADV-0015-02 | Media | B | CONFIRMADO | El E2E de CLS solo ve la regresión a veces: pasó en verde 1 de 3 veces en escritorio contra el build sin el fix. Además no mide lo que el fix dice corregir. |
| ADV-0015-03 | Media | C/B | CONFIRMADO | Con `reuseExistingServer: true` y puertos fijos, el E2E corre contra el servidor de otro árbol y da verde sobre código que no es el del PR. |
| ADV-0015-04 | Baja | B | CONFIRMADO | La rama nueva del script (`box && !box.style.minWidth`) no tiene test unitario. La cobertura excluye el script en línea. |
| ADV-0015-05 | Baja | H | CONFIRMADO | El cambio cita V2-0013-CI-01, pero el informe que lo define no está en `main` ni en la rama del PR. Tampoco hay registro consolidado del cambio. |
| ADV-0015-06 | Info | H | CONFIRMADO | El comentario del fix describe un mecanismo que no coincide con lo medido en escritorio. |

---

### ADV-0015-01: las dimensiones mínimas en px no se quitan nunca y desbordan la cabecera al achicar la ventana o girar el móvil

- **Severidad:** Media. Es el sitio de inversionistas, no el sistema del camión. Pero tras un giro de pantalla, el texto de los 10 capítulos queda cortado e ilegible hasta recargar.
- **Enfoque:** A (casos borde).
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `apps/investor-site/src/pages/index.astro:1051-1056`.
- **Qué hace el código:**
  - Pone `box.style.minWidth = ${r.width}px` y `minHeight` la primera vez que cuenta, y nunca los quita: no hay limpieza al terminar la cuenta ni al cambiar el tamaño de la ventana.
  - `.key` es `display: grid` (`KeyFigure.astro:26`), así que `.key-v` es un elemento de grid estirado. Lo que se mide es el ancho de la columna, que dicta el ancho de la cabecera en ese momento, no el ancho de la cifra. Por eso las 10 cifras quedan con el mismo `min-width: 605.078px` en escritorio.
  - El tamaño de letra de la cifra es `clamp(..., 7vw, 4.6rem)`. Al achicar la ventana la cifra se achica, pero su caja no.
- **Reproducción:**
  - Test `ADV-0015-02` en `tests/e2e/adv-0015.spec.ts`: cuenta las 10 cifras a 1280 px, achica a 375 px y afirma que ninguna `.key-v` pasa el borde.
  - Comando: `cd apps/investor-site && pnpm build && NO_PROXY=localhost,127.0.0.1 npx playwright test -c adv.playwright.config.ts tests/e2e/adv-0015.spec.ts -g ADV-0015-02`.
  - Resultado con 7c5e5f9: **falla** en escritorio y en móvil. Las 10 cifras quedan con `minW: "605.078px"` y `right: 637` en una ventana de 375. Las dos de rango quedan además con `minH: "139.812px"`.
  - Sonda de giro (Pixel 7, de 915×412 a 412×915, capítulo `mvp`): `{"vw":412,"headW":380,"headScrollW":621,"minW":"605.078px","ledeRight":637}`. El contenido de la cabecera mide 621 px dentro de una caja de 380.
  - `body`/`html` tienen `overflow-x: clip`, así que no aparece barra de desplazamiento horizontal. El texto queda **cortado** sin aviso.
  - En la captura a 375 px (capítulo costos) se lee "Presupuesto gl…", "$1.548 M a $3.85…" y la lede cortada a la derecha. Debajo de la cifra queda además un hueco vacío por el `min-height` de dos líneas, cuando la cifra ocupa una sola.
  - Contra el build de `main` (sin el fix), el mismo test pasa: la regresión la introduce este PR.
- **Impacto:**
  - Basta girar el teléfono de horizontal a vertical, o achicar la ventana del navegador, después de haber visto las cifras. Las cabeceras quedan con título, cifra, rótulo y lede cortados, y siguen así hasta recargar.
  - Afecta a todos los capítulos que ya contaron.
- **Corrección propuesta:**
  - Quitar `minWidth`/`minHeight` cuando termina la cuenta (`t >= 1`, o al cortarla por la pausa).
  - Alternativa: reservar el espacio sin px absolutos. Por ejemplo, un fantasma invisible con el texto final en la misma celda del grid (`grid-area: 1/1`, `visibility: hidden`), o `min-width: Nch` calculado del texto final. Así la reserva escala con `7vw`.
  - Agregar el test de cambio de tamaño a la suite.

### ADV-0015-02: el E2E de CLS no detecta la regresión de forma fiable y no mide el mecanismo que el fix declara

- **Severidad:** Media. Es el único control E2E de este salto, y es el que el PR presenta como prueba del fix.
- **Enfoque:** B (tests que no prueban lo que dicen).
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `apps/investor-site/tests/e2e/adv4.spec.ts:87-117`.
- **Reproducción (mutación: `index.astro` de `origin/main` en el build, comprobé que `dist` no contiene `style.minWidth`):**
  1. `NO_PROXY=localhost,127.0.0.1 npx playwright test -c adv.playwright.config.ts tests/e2e/adv4.spec.ts -g CLS`, tres corridas:
     - Primera corrida: `✓ [escritorio]` y `✘ [movil]`. **En escritorio pasó en verde contra el build sin fix.**
     - Las dos siguientes: falla en los dos proyectos, con `presupuesto-hardware: alturas 207/137 lede.top 439/369 …`.
     - O sea, en escritorio detecta la regresión 2 de 3 veces.
  2. La condición de "contó" es `new Set(textos).size > 1`. Basta con ver dos textos cualesquiera, por ejemplo el final y uno casi final si el primer cuadro llega tarde. No exige haber visto valores bajos, que son los que cambian el número de líneas. Una cuenta vista a medias pasa como "medida".
  3. La medida es `lede.offsetTop`. Su `offsetParent` es `.section-head` (`position: relative`), así que solo cambia si cambia la altura de `.key`.
     - El comentario del fix dice que la cabecera "es fit-content y la lede se reacomodaba". Un cambio de ancho de la cabecera que reacomode la lede sin cambiar la altura de `.key` no se ve: no se mide ni el ancho ni el alto de `.section-head`, ni nada de lo que está debajo de ella.
     - El test que propongo, `ADV-0015-01` en `adv-0015.spec.ts`, mide `offsetWidth`/`offsetHeight` de la cabecera y la posición del elemento siguiente. Detectó la regresión en las 3 corridas en los dos proyectos (ej.: `costos: ancho 1184 alto 584/514 siguiente 16665 key.h 207/137`). Con el fix, pasa en las 2 corridas.
  4. El test solo recorre 5 de las 10 cifras (`presupuesto-hardware`, `costos`, `roadmap`, `mvp`, `avance`).
  5. No hay ningún test del caso de ADV-0015-01 (cambio de tamaño después de contar).
- **Impacto:**
  - En escritorio, una regresión del salto puede pasar el E2E en una de cada tres corridas.
  - Lo que el comentario dice que se arregló (cabecera fit-content) no está cubierto por ninguna aserción.
- **Corrección propuesta:**
  - Exigir que la muestra incluya el texto inicial de la cuenta: por ejemplo, que algún texto tenga el valor parseado < 10 % del final. Si no, reintentar.
  - Medir alto y ancho de `.section-head` y la posición del elemento siguiente, en las 10 cifras.
  - Adoptar ADV-0015-01 y ADV-0015-02 (de `adv-0015.spec.ts`) o equivalentes.

### ADV-0015-03: el E2E da verde contra el servidor de otro árbol (`reuseExistingServer: true` con puertos fijos)

- **Severidad:** Media. Invalida la evidencia: un "pasa" puede no corresponder al código del PR.
- **Enfoque:** C (fallas del entorno) y B.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `apps/investor-site/playwright.config.ts:10-21` (`reuseExistingServer: true`, puertos 4321 y 4322).
- **Reproducción:**
  1. Puse en mi copia `/tmp/adv-15` el `index.astro` de `main` (sin el fix). Corrí `NO_PROXY=localhost,127.0.0.1 npx playwright test tests/e2e/adv4.spec.ts -g CLS` con la config del repo.
     - Resultado: `2 passed`. Escritorio y **móvil** en verde.
  2. `dist/` de mi copia no se había reconstruido. En el puerto 4321 ya escuchaba el PID 6867, `astro preview --port 4321`, cuyo binario está en `/home/claude/truckbi-security/node_modules/...`, es decir, el árbol principal. Playwright lo reutilizó sin avisar.
  3. Con mi propio servidor (puerto 4331, build mutado), el mismo test **falla en móvil**: `presupuesto-hardware: alturas 141/104 …`.
- **Impacto:**
  - Cualquier corrida del E2E en esta máquina, del autor o de un verificador, mientras otra sesión tenga levantado 4321/4322, prueba el `dist/` de otro árbol, que puede estar en otra rama o desactualizado.
  - El enunciado de esta revisión ya advertía que "si están ocupados por otra corrida, espera o usa reuseExistingServer". Esa segunda opción produce falsos verdes.
- **Corrección propuesta:**
  - `reuseExistingServer: !process.env.CI` no basta en local. Mejor un puerto configurable por variable de entorno, sin reutilizar por defecto.
  - O verificar en un `globalSetup` que el servidor sirve el `dist/` del árbol actual, por ejemplo con un hash del build expuesto en el HTML.
  - Anotar en el PR con qué servidor y qué build se obtuvieron los resultados.

### ADV-0015-04: la lógica nueva no tiene test unitario

- **Severidad:** Baja.
- **Enfoque:** B.
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `index.astro:1051-1056`.
  - `apps/investor-site/vitest.config.ts`: `coverage.include: ["src/lib/**/*.ts", "src/data/**/*.ts"]`.
- **Reproducción:**
  - La rama `if (box && !box.style.minWidth)` está en un `<script>` en línea de la página, fuera del alcance de la cobertura.
  - `grep -rn "minWidth" tests/` no encuentra nada fuera de mis tests.
  - CLAUDE.md dice: "Toda línea de código tiene test unitario". La mutación (Stryker) tampoco la alcanza.
- **Impacto:** un cambio en esa rama, como la que falta en ADV-0015-01, no tiene red unitaria. El patrón ya existía en el resto del script, pero este PR agrega lógica nueva sin cubrirla.
- **Corrección propuesta:** mover la reserva de espacio a una función de `src/lib/` (p. ej. `reserveBox(el)` y `releaseBox(el)`) con test unitario en jsdom, y que el script solo la llame.

### ADV-0015-05: la trazabilidad del cambio apunta a un documento que no está en `main` ni en el PR

- **Severidad:** Baja.
- **Enfoque:** H.
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `apps/investor-site/tests/e2e/adv4.spec.ts:4` cita "V2-0013-CI-01, 2026-12-15".
  - El enunciado remite a `docs/revisiones/PR-0013/verificador-ci-2.md`.
- **Reproducción:**
  - `ls docs/revisiones/` en 7c5e5f9 y en `origin/main`: no existe `PR-0013/` ni `PR-0013.md`.
  - `git grep -l V2-0013-CI-01` en todas las referencias: el informe solo existe en `feat/sprint-04-outbox-sync` (`docs/revisiones/PR-0013/verificador-ci-2.md`, no fusionado).
  - El diff de PR #15 toca solo 2 archivos: no hay `docs/revisiones/PR-0015.md` ni una nota en `PR-0014.md`, que es el registro de origen del test adoptado (fila ADV-0014-105).
  - El propio V2-0013-CI-02 pedía "anotar el cambio en el registro consolidado".
- **Impacto:**
  - Quien lea `main` tras fusionar #15 encuentra un id de hallazgo sin fuente y un test adoptado modificado sin registro.
  - Si #13 no se fusiona, el informe queda huérfano.
- **Corrección propuesta:** registrar el cambio en un `PR-0015.md` (o en `PR-0014.md`), con enlace al informe del verificador CI 2 o una copia literal, y el estado de V2-0013-CI-01 y -02.

### ADV-0015-06: el comentario del fix no describe lo que pasa en escritorio

- **Severidad:** Info.
- **Enfoque:** H.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `index.astro:1049-1050`: "un texto más corto la angostaba (la cabecera es fit-content y la lede se reacomodaba) o le quitaba una línea en móvil".
- **Reproducción:**
  - Con el build sin fix, a 1280 px, la cabecera de `costos` mantiene el ancho (1184, tope `max-width: 100%`).
  - Lo que cambia es la altura de la cifra: `key.h 207/137`, `alto 584/514`. Es decir, también le quitaba una línea en **escritorio**, no solo en móvil.
  - No observé el angostamiento de la cabecera en ninguna de las 10 cifras a 1280 px ni en Pixel 7.
- **Corrección propuesta:** ajustar el comentario al mecanismo medido.

---

## Lo que intenté y no encontró problema

- **Cifras de rango (dos `[data-count]` en la misma `.key-v`):** la segunda llamada no vuelve a medir, por la guarda `!box.style.minWidth`. Las dos spans cuentan dentro de la caja fijada. Sin salto con el fix (ADV-0015-01 en verde en 2 corridas, escritorio y móvil).
- **Medir durante una transformación:** busqué `scale`/`transform` en los ancestros de `.key`. `lede-in` y `head-wipe` se aplican a hermanos, y `panel-in` y la inclinación no alcanzan a `.section-head`. `getBoundingClientRect` de `.key-v` no queda afectado.
- **Medir antes de que carguen las fuentes:** el sitio no descarga archivos de fuente (`document.fonts.status` es `loaded` desde el inicio).
  - En una sola corrida, con una ruta interceptada y retrasada, vi `minW: 666px` frente a 605 natural. No lo pude reproducir en 4 corridas más, con y sin la intercepción, ni con enlace directo `/#costos` antes de `load`. Lo dejo como observación, no como hallazgo.
- **Pausa y movimiento reducido:** con `data-motion-paused` o `prefers-reduced-motion` no se entra en `run`, así que no se fija nada. Los tests ADV-0014-105a/b/c siguen en verde.
- **Regresiones en el resto del E2E:** con mi config (solo 4331), `adv4.spec.ts` y `site.spec.ts` dan 62 pasan y 4 fallan.
  - Las 4 que fallan necesitan el servidor con cabeceras en 4322: "documentos: cinco descargas en PDF…" y "…sirven sin violar la CSP real", en los dos proyectos.
  - Mi config no levanta ese servidor, y no quise reutilizar el ajeno (ver ADV-0015-03). No es atribuible al cambio.
- **Seguridad física (METODOLOGIA §9):** el cambio es solo del sitio estático. No hay rutas hacia actuadores, Teltonika, CAN ni TruckBI, ni secretos o datos personales en el diff.

## Lo que no pude revisar y por qué

- **El cuerpo del PR #15 en GitHub:** `gh api repos/ingenieroiansuarez/truckbi-security/pulls/15` responde 404 y GraphQL no está disponible en esta sesión. No pude contrastar lo que el PR afirma (resultados, plantilla) con lo medido.
- **El comportamiento en Safari o Firefox reales y en un giro físico de un dispositivo:** solo Chromium de Playwright, con cambio de viewport.
- **CI de GitHub:** no corrí nada allí. Los tiempos de la cuenta bajo carga de CI pueden cambiar la frecuencia del falso verde de ADV-0015-02.

## Comandos ejecutados (resultados reales)

1. `pnpm install --frozen-lockfile`: OK.
2. `pnpm build`: `6 page(s) built`.
3. Test CLS con la config del repo, sobre el build sin fix: `2 passed`. Falso verde por el servidor ajeno en 4321 (ADV-0015-03).
4. Test CLS con `-c adv.playwright.config.ts` (4331), sobre el build sin fix, 3 corridas:
   - 1.ª: escritorio ✓, móvil ✘.
   - 2.ª y 3.ª: los dos ✘.
5. `adv-0015.spec.ts` sobre el build sin fix:
   - ADV-0015-01: ✘ en los dos proyectos, en 3 de 3 corridas.
   - ADV-0015-02: ✓ (sin el fix no hay `min-width`).
6. `adv-0015.spec.ts` y el test CLS sobre 7c5e5f9, 2 corridas:
   - Test CLS: ✓.
   - ADV-0015-01: ✓.
   - ADV-0015-02: **✘** en escritorio y móvil, en las 2 corridas.
7. `adv4.spec.ts` y `site.spec.ts` sobre 7c5e5f9 con la config del adversario: 62 pasan y 4 fallan. Las 4 dependen del servidor en 4322, que no levanté.

Detuve el servidor de vista previa que levanté (puerto 4331). No toqué el servidor del árbol principal (PID 6867, puerto 4321).

## Para la memoria del proyecto (sugerencia)

- En esta máquina, otra sesión puede dejar `astro preview` escuchando en 4321 desde `/home/claude/truckbi-security`. Con `reuseExistingServer: true`, el E2E de un worktree prueba ese build y no el propio. Lo observé en esta sesión (PID 6867).
- En este entorno, `astro preview` (Astro 7.4.7) se queda en segundo plano: un segundo arranque responde "Preview server already running". Hay que detenerlo con `astro preview stop` o por PID.
