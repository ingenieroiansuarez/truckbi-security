# Adversario 5 de PR-0014: enfoques A, B y H sobre 95ccc55 y e9fbf49

**Revisor:** adversario nuevo, sin contexto del autor. **Fecha:** 24 de noviembre de 2026.
**Zona:** `apps/investor-site`, que incluye la barra de mando "año 5000", el índice de pantallas angostas, la numeración de capítulos y la reserva del gabinete 3D (`git diff c176296..e9fbf49`).
**Rama de tests:** `adv/0014-ABH`, commit local `2a4f572` (sin push). Los tests están en `apps/investor-site/tests/adv5/`:

- `adv5.spec.ts`: tests rojos ADV-0014-110, -111 y -112, y los controles -113 y -114.
- `adv5-nowebgl.spec.ts`: control del respaldo sin WebGL.
- `axe-open.spec.ts`: control de axe con el índice abierto y con la barra compacta.
- `playwright.adv5.config.ts` (solo los specs nuevos y los adv5) y `playwright.all.config.ts` (toda la carpeta `e2e/`). Las dos apuntan a `http://localhost:4381`, sin webServer.
- Sondas que miden y no son tests: `probe-slot.mjs`, `probe-dock.mjs`, `probe-dock2.mjs` y `probe-ovf.mjs`.

**Cómo se corrió:**
- `npx astro build`, luego `node tests/e2e/support/headers-server.mjs 4381` (ya detenido).
- `npx playwright test -c tests/adv5/playwright.adv5.config.ts adv5/`: **14 fallan, 6 pasan, 2 omitidos**. Los 14 rojos son ADV-0014-110, -111 y -112 en los proyectos escritorio y móvil.
- Los E2E del autor (`nav.spec.ts` y `y5000.spec.ts`): **11 pasan, 3 omitidos**.
- La suite E2E completa, excepto los 3 tests que usan el puerto 4322 (`--grep-invert "CSP|cabeceras|cinco descargas"`): **102 pasan, 4 omitidos**.

Ningún hallazgo toca INV-01 a INV-07: el cambio es solo del sitio estático y no tiene rutas a actuadores ni datos del camión.

---

### ADV-0014-110: La reserva del gabinete 3D solo funciona en los dos anchos que prueba el autor; en otros el contenido sigue saltando hasta 65 px

- Severidad: Media
- Enfoque: A (y B por la prueba)
- Veredicto: CONFIRMADO
- Ubicación: `apps/investor-site/src/pages/index.astro:1396-1398` (`.asm-slot > astro-island { min-height: calc(85cqw + 24px + max(575px, 1419px - 212cqw)) }` y la variante `@media (min-width: 900px)`). También `tests/e2e/y5000.spec.ts:23` y `DESIGN.md` («su lugar se reserva con el alto medido a cada ancho»).
- Reproducción:
  - `npx playwright test -c tests/adv5/playwright.adv5.config.ts adv5/adv5.spec.ts -g "ADV-0014-110"` falla en los 4 anchos y en los 2 proyectos. Salto medido (alto de `.asm-slot` antes y después de hidratar): **64 px a 1120, 38 px a 1080, 31 px a 480 y 65 px a 280**.
  - La sonda `node tests/adv5/probe-slot.mjs` barre de 280 a 1920 px en pasos de 8 px. Contenido menos reserva: **hasta +65,7 px** (falta reserva, el contenido salta: 280, 456-544 y 1032-1200 px) y **hasta -66,6 px** (sobra reserva, queda un hueco vacío: 336-424 y 696-896 px). Solo cuadra dentro de 2 px en torno a 412, 900-1024 y 1280 o más. El test del autor corre justo en 412 (Pixel 7) y 1280 (Desktop Chrome).
- Impacto:
  - Entre 1032 y 1200 px (portátiles pequeños, tabletas en horizontal) y entre 456 y 544 px, el contenido bajo el gabinete se desplaza al cargar. Es la misma clase de defecto que el commit dice corregir («en móvil empujaba 1.024 px»).
  - En otros anchos queda un hueco vacío de hasta 66 px.
  - DESIGN.md afirma una propiedad («a cada ancho») que solo se cumple en algunos tramos.
- Corrección propuesta:
  - Reservar a partir de la geometría real y no de constantes ajustadas: el escenario con `aspect-ratio` en el HTML del servidor (un marcador del mismo tamaño que el lienzo) y la lista de piezas renderizada en el servidor, sin `client:only` para la lista.
  - Si se mantiene la fórmula, el E2E tiene que barrer varios anchos (por ejemplo 280, 360, 480, 768, 1080, 1120 y 1440) y comprobar a la vez que no hay salto ni hueco.

### ADV-0014-111: Sin script, en pantallas angostas la cápsula se sale del alto fijo de la barra y tapa el contenido

- Severidad: Baja
- Enfoque: A y H
- Veredicto: CONFIRMADO
- Ubicación: `index.astro:1062` (`.topbar { box-sizing: content-box; height: 3.6rem; … }`) con `index.astro:1080` (`@media (max-width:1279px) { .dock { flex-wrap: wrap } }` y `.topbar nav { order: 5; width: 100% }`). Contradice DESIGN.md: «La barra tiene alto fijo: al compactarse no mueve el contenido» y «Sin script, el menú es una fila que se desliza».
- Reproducción: `npx playwright test -c tests/adv5/playwright.adv5.config.ts adv5/adv5.spec.ts -g "ADV-0014-111"`, con `javaScriptEnabled: false` y 412 px. Recibido: el borde inferior de `.dock` está en **111,0 px** y el inicio de `main` en **67,6 px**. La sonda da lo mismo a 375 y a 1024 px.
- Impacto:
  - Sin JS (o antes de que corra el módulo, cuando el HTML es grande), en cualquier ancho menor de 1280 la barra pegajosa mide visualmente 111 px y el diseño solo le reserva 67,6 px. La fila del menú queda 43 px encima de la portada y de cada capítulo al pasar.
  - Lo intenté y no se cumple: el salto a `/#costos` sí deja libre el encabezado (control dentro del mismo test).
  - No tapa texto en el estado inicial porque la portada tiene relleno superior.
- Corrección propuesta: con `html:not([data-js])`, dejar `height: auto` en `.topbar`, o reservar las dos filas. Además, un E2E sin script.

### ADV-0014-112: Con la letra base del navegador en 18 o 20 px, los últimos capítulos de la barra quedan bajo la pausa o fuera de la pantalla

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación:
  - `index.astro:1080`, `:1110` y el script `matchMedia("(max-width: 1279px)")`: el corte está en px y los enlaces miden en rem (`.topbar nav a { font-size: .86rem; padding: .62rem .6rem }`).
  - Commit 95ccc55: «Los once capítulos caben en la barra desde 1280 px».
- Reproducción:
  - `npx playwright test -c tests/adv5/playwright.adv5.config.ts adv5/adv5.spec.ts -g "ADV-0014-112"` (1280 px, `html{font-size:Npx}` para emular el ajuste de tamaño de letra del navegador).
  - Con 18 px, el enlace tapado es `["11Documentos"]`, bajo `#hero-pause`.
  - Con 20 px, `["09MVP","10Avance","11Documentos"]`. La sonda `probe-dock2.mjs` da a 20 px: «11Documentos:1331-1446» (fuera de un viewport de 1280) y «09MVP: TAPADO(hero-pause)».
  - `probe-dock.mjs` da un desborde de `nav` de 247 px con 20 px. Con la fuente propia bloqueada (letra de respaldo), 52 px a 1280.
- Impacto: un usuario que agranda la letra base del navegador (un ajuste de accesibilidad habitual) no puede pulsar los últimos capítulos con el puntero en anchos de 1280 a unos 1450 px. Además, los enlaces se pintan sobre el botón de pausa. Afecta a WCAG 1.4.4 (cambio de tamaño del texto) y 1.4.10 (reflujo). El test del autor solo mide el desborde con 16 px.
- Corrección propuesta:
  - Cortes en `em` (`max-width: 79.99em`), que siguen la letra base del usuario, tanto en el CSS como en `matchMedia`.
  - O pasar al índice cuando `nav.scrollWidth > nav.clientWidth`, con un `ResizeObserver`.
  - Un E2E con letra base de 20 px.

### ADV-0014-113: Los tests del autor no detectan 8 mutantes evidentes del código nuevo

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `tests/e2e/nav.spec.ts` y `tests/e2e/y5000.spec.ts`.
- Reproducción: apliqué las 8 mutaciones juntas a `src/pages/index.astro` en mi copia (después lo restauré y reconstruí), ejecuté `npx astro build` y corrí los dos specs del autor: **11 pasan, 0 fallan**. La suite E2E completa (102 tests) tampoco mata ninguna. Mutaciones:
  1. `outside()` devuelve solo `"main"`: pie, marca y pausa quedan enfocables con el índice abierto. El test solo afirma `main.inert`.
  2. Se quitan los oyentes `pointerenter` y `focus` de la lente. DESIGN dice que la lente va «al que tiene el puntero o al que tiene el foco»; el test solo mira el capítulo actual.
  3. `min-height: 3000px` en las dos reglas de `.asm-slot`. El test de CLS solo compara el slot consigo mismo, así que una reserva enorme, con un hueco de unos 2.400 px, pasa.
  4. `.section-head::before { display: none }`: el número de capítulo desaparece. El test lee `getComputedStyle(...,"::before").content`, que no cambia con `display:none`.
  5. Se quita `toggleAttribute("data-nav-open")`: ya no se bloquea el scroll de fondo.
  6. Se quita `toggleAttribute("data-compact")`: la lectura del capítulo nunca aparece. El test afirma `.dock-name` con `toHaveText("Roadmap")` y no que se vea.
  7. Se quita el `--p` de la barra: el anillo de avance y la línea de luz quedan en 0.
  8. Esta mutación se aplicó junto con las 7 anteriores y la suite siguió en verde.
- Mis controles matan dos de ellos: con la build mutada, `ADV-0014-113 (control)` y `ADV-0014-114 (control)` fallan (2 failed). Con la build original pasan.
- Impacto: el comportamiento que DESIGN.md describe (lo de atrás inerte, la lente que sigue al puntero y al foco, la lectura que aparece al bajar, el anillo de avance, el bloqueo del scroll) puede romperse sin que la CI se entere.
- Corrección propuesta:
  - Adoptar los controles `adv5.spec.ts` -113 y -114.
  - Afirmar `toBeVisible()` o la opacidad de `.dock-readout` con `data-compact`, el `overflow` de `html` con el índice abierto, el `stroke-dashoffset` del anillo tras bajar y que el `::before` tiene caja (`display` distinto de `none`, o el alto de `.section-head` antes y después).
  - Y la reserva contra el contenido real (ADV-0014-110).

### ADV-0014-114: PR-0014.md no registra los dos commits ni sus E2E

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `docs/revisiones/PR-0014.md`. `git diff --stat c176296..e9fbf49` no lo toca. `grep -n "5000\|nav.spec\|y5000\|barra de mando" docs/revisiones/PR-0014.md` no devuelve nada.
- Reproducción: la última cifra que da el registro es «`pnpm e2e` 97 pasan y 1 omitido a propósito» (PR-0014.md:200). Con estos commits la suite tiene 109 tests (102 pasan, 4 omitidos y 3 que no corrí por usar el puerto 4322). Los nuevos `nav.spec.ts` y `y5000.spec.ts` no figuran en el registro.
- Impacto: va contra METODOLOGIA §6 y la regla de CLAUDE.md de reportar resultados reales. El registro consolidado no permite contrastar el estado del PR después del rediseño.
- Corrección propuesta: añadir a PR-0014.md el alcance de 95ccc55 y e9fbf49, los resultados reales de `pnpm e2e` y esta revisión.

### ADV-0014-115: La altura reservada para la portada no coincide con la barra

- Severidad: Info
- Enfoque: A y H
- Veredicto: CONFIRMADO, por cálculo y medida
- Ubicación: `index.astro:1145` (`.hero { min-height: calc(100svh - 4.75rem) }`) frente a `.topbar`, que mide 3,6 rem más `max(10px, safe-area)`: 67,6 px, unos 4,225 rem (medido con `getBoundingClientRect`).
- Impacto: unos 8 px del capítulo siguiente asoman en la primera pantalla. Antes del cambio coincidían exactamente (3,75 rem).
- Corrección propuesta: una variable `--bar-h` compartida por `.topbar`, `.hero` y `scroll-padding-top`.

---

## Lo que intenté y no encontró problema

Cada punto pasó en las dos vistas, escritorio y móvil:

- **Foco en el índice móvil.** Sonda y control -113: con el índice abierto, el Tab recorre los 11 capítulos y el botón Cerrar, sale al navegador y vuelve al primero. No escapa a `main`, al pie, a la marca ni a la pausa. Esc cierra y devuelve el foco.
- **Paso de móvil a escritorio con el índice abierto.** `syncNarrow` cierra el índice y quita los `inert`; lo revisé leyendo el código.
- **Lente en escritorio.** Sigue al foco y al puntero, y se apaga sin capítulo actual (control -114).
- **axe WCAG 2.2 AA dentro de `.topbar`,** con el índice abierto (móvil) y con la barra compacta (escritorio): 0 violaciones (`axe-open.spec.ts`).
- **Sin WebGL,** el respaldo del gabinete ocupa exactamente el lugar reservado: ni salto ni hueco (`adv5-nowebgl.spec.ts`).
- **Contraste.** Calculé el degradado de `.key-v` (#c3c9fa, #a7b0f4 y #9ed0b1 sobre `--night-86`), el número de capítulo y `--marking-ink` (#151830) sobre el degradado del botón principal: todo claro sobre oscuro u oscuro sobre claro, holgado. El E2E de contraste por píxel pasa.
- **Movimiento.** `rim-spin` (infinito) solo corre con `prefers-reduced-motion: no-preference` y se detiene con `data-motion-paused`. El brillo de la cápsula y el del botón son de una vez o por interacción. La regla global de movimiento reducido anula las transiciones nuevas. El borde de los capítulos está atado al scroll, no al tiempo.
- **Colores literales fuera de `:root` en el CSS nuevo:** no hay (busqué `#hex`, `rgb(`, `hsl(` y `black`/`white` en las líneas añadidas).
- **Desborde horizontal de la página** a 280, 320, 360, 412, 768 y 1279 px: `scrollWidth` es igual a `innerWidth`. La lectura del capítulo no se monta sobre el botón Índice (como mucho 1 px de contacto a 280 y 320).
- **Numeración.** Once `.section-head` en el orden del menú, `counter-reset` en `main` y el texto alternativo vacío del contador. El test del autor lo cubre, salvo lo de `display:none` de ADV-0014-113.
- **Nombre accesible de la pausa con la etiqueta de opacidad 0:** se conserva y cambia al pulsar.
- **Invariantes de seguridad física:** el cambio no añade puertos, endpoints, datos ni texto que afirme capacidades del camión. No hay ruta a actuadores (enfoque C, fuera de mi asignación; solo lo verifiqué de paso).

## Lo que no pude revisar y por qué

- **Los 3 E2E que usan `http://localhost:4322`** (CSP real con `vercel.json` y descargas de PDF): el puerto es de otra sesión y las direcciones están escritas en los tests. No los corrí.
- **Safari, Firefox y lectores de pantalla reales.** Solo hay Chromium. Quedan sin verificar, en Safari y Firefox reales, el soporte de `content: … / ""`, de `@property` en `--rim-a` y de `animation-timeline: view()`, y lo que anuncia un lector de pantalla con el índice abierto: no es un `dialog` ni lleva `aria-modal`, y depende solo de `inert`.
- **El ajuste real de tamaño de letra del navegador.** ADV-0014-112 lo emula con `html{font-size}`. El ajuste de Chrome debería comportarse igual con rem y cortes en px, pero no lo probé con el ajuste de verdad.
- **El parpadeo del menú en fila antes de que corra el script** (pantallas angostas, HTML grande): es plausible pero no lo medí con una traza de pintado. No lo cuento como hallazgo.
- **Mutación automática (Stryker):** solo cubre los módulos TS de `src/lib` y el cambio está en `index.astro` y CSS. Por eso la mutación de ADV-0014-113 es manual.
