# Adversario 3, PR-0014: rediseño del sitio (commit 5d1e527, diff contra 23997ff)

- Zona: `apps/investor-site` (escena 3D `JourneyScene.tsx`, `src/lib/journey.ts`, `index.astro`, estilos, datos, tests) y los documentos que lo describen.
- Enfoques: A (robustez y casos borde), B (calidad de los tests), H (consistencia con la documentación), con seguridad web, accesibilidad (WCAG 2.2, movimiento reducido, pausa) y rendimiento.
- Copia de trabajo: worktree desacoplado en `5d1e527`, rama local `adv/0014-abh-3` (sin push). Servidores propios: `astro preview --port 4341` y `headers-server.mjs 4342`. Chromium 158 headless (WebGL por software).
- Tests y registros: `/tmp/claude-0/adv3-0014/` (`tests/adv3-0014.spec.ts`, `tests/adv3-0014.test.ts`, `tests/orig-adv72.spec.ts`, configuraciones, `*.log`, `mutante.diff`, `movil-construccion.png`).

## Línea base (comandos reales)

| Comando | Resultado |
|---|---|
| `pnpm install --frozen-lockfile --offline` | OK |
| `pnpm test` | 130/130 pasan; 100 % sentencias (169/169), ramas (108/108), funciones (39/39), líneas (150/150) |
| `pnpm build` | OK, 1 página |
| E2E del autor (copia de `tests/e2e`, puerto de cabeceras 4342), escritorio y móvil | 50/52 en la primera corrida: los 2 rojos eran mi servidor de cabeceras caído (`ERR_CONNECTION_REFUSED`). Después de reiniciarlo, `robustness.spec.ts` 10/10. Total: 52/52 (`e2e-autor.log`, `e2e-autor-csp.log`) |

## Hallazgos

### ADV-0014-87: la calidad adaptable mide el tiempo entre scrolls como si fuera lentitud y baja la resolución de la escena para siempre

- Severidad: Baja
- Enfoque: A (rendimiento, movimiento reducido)
- Veredicto: CONFIRMADO
- Ubicación: `src/components/JourneyScene.tsx`, `AdaptiveQuality` (fps = `a.n / a.t` cada 40 cuadros) junto con `frameloop={moving ? "always" : "demand"}`.
- Reproducción: `tests/adv3-0014.spec.ts`, test "ADV-0014-87". Con `reducedMotion: "reduce"` (modo `demand`), 130 scrolls de 20 px, uno cada 120 ms.
  - Escritorio: `antes {"buffer":1280,"css":1280,"dpr":1,"ratio":1}` y `después {"buffer":640,"css":1280,"dpr":1,"ratio":0.5}`.
  - Pixel 7: `antes {"buffer":618,"css":412,"dpr":2.625,"ratio":1.5}` y `después {"buffer":206,"css":412,"dpr":2.625,"ratio":0.5}`.
  - Comandos: `PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers pnpm exec playwright test -c tests/adv3/pw.adv3.config.ts -g ADV-0014-87`. Registros: `e2e-run1.log`, `e2e-87-90-movil.log`.
- Causa: en R3F 9.8 el `delta` de `useFrame` es `clock.getDelta()`, es decir, el tiempo desde el cuadro anterior (`events-e51d7528.esm.js:17520`). En modo `demand` solo se dibuja al invalidar (scroll, resize), así que 40 cuadros separados por pausas de lectura dan menos de 30 "fps" aunque cada cuadro cueste poco. `dpr.current` nunca sube otra vez. Pasa igual con la escena pausada.
- Aclaración honesta: en este entorno el WebGL es por software. La prueba no aísla el costo por cuadro. Lo demuestran el código y el patrón: el tiempo entre cuadros lo fija el `waitForTimeout(120)`.
- Impacto: quien pide movimiento reducido, o pausa la escena (WCAG 2.2.2), termina con la escena a un tercio de su resolución en móvil, aunque su equipo sea rápido. Es justo el público al que el diseño quería cuidar. Además, al cambiar la prop `frameloop` (pausar o reanudar) R3F recalcula `calculateDpr([1, 1.5])` y pisa el dpr reducido, mientras el ref de `AdaptiveQuality` sigue en el valor viejo: los dos estados se desincronizan.
- Corrección propuesta: medir solo con `frameloop="always"` (no montar `AdaptiveQuality` si `!moving`), o descartar los `delta` mayores de ~100 ms. Mejor aún, usar `PerformanceMonitor` de drei, que ya trae ambas cosas. Agregar un E2E como el de este hallazgo.

### ADV-0014-88: ninguna animación atada al scroll llega al navegador: el minificador las fusiona en un shorthand que Chrome descarta

- Severidad: Baja
- Enfoque: H y B
- Veredicto: CONFIRMADO
- Ubicación: `src/pages/index.astro`, bloque `@supports (animation-timeline: view())`. El CSS construido en `dist/_astro/index.*.css` queda así:
  - `.section-head h2{animation:linear both head-wipe view();...}`
  - `.arch-node,...{animation:linear both arch-on --arch}`
- Reproducción:
  - `tests/adv3-0014.spec.ts`, test "ADV-0014-88" (escritorio, sin movimiento reducido). `CSS.supports("animation-timeline: view()")` es `true`, pero `animationName` vale `"none"` en `#arquitectura-title`, `.section-head .lede`, `.benefits li` y `.arch-node`. Lo esperado era `head-wipe`, `lede-in`, `panel-in` y `arch-on` (`e2e-88.log`).
  - `tests/probe2.mjs` (`probe-shorthand.log`). En Chromium 158, `animation: linear both foo view()` se descarta entero (`"(declaración descartada)"`), y la forma larga `animation: foo linear both; animation-timeline: view()` sí aplica (`"foo / view()"`).
  - La fuente está bien escrita (shorthand más `animation-timeline` en forma larga). La fusión la hace la minificación del build.
- Contradicción con la documentación:
  - DESIGN.md, Motion: «Con `animation-timeline: view()` (dentro de `@supports` y desde 40rem): titulares con barrido, ledes y paneles que entran. La arquitectura es un capítulo fijado.»
  - README (stack 3D) y la cabecera de `global.css`: «every pattern is structural ... and all of it stops under reduced motion».
  - En el build no hay barrido, ni entrada de paneles, ni encendido secuencial de la arquitectura. El capítulo de 230vh queda fijado (`position: sticky`) sin nada que ocurra durante 1,3 pantallas de scroll.
- Calidad de los tests: ningún E2E comprueba que estas animaciones existan sin movimiento reducido. El test "los paneles y titulares se ven completos sin animación" (`journey.spec.ts`, movimiento reducido) pasa en vacío: también pasaría sin `prefers-reduced-motion`, porque las animaciones nunca aplican.
- Impacto: la documentación de diseño y el informe del PR describen un comportamiento que no se publica. No hay riesgo de seguridad física.
- Corrección propuesta:
  - Escribir `animation-name`, `animation-duration`, `animation-fill-mode`, `animation-timing-function` y `animation-timeline` en forma larga, o excluir esas reglas de la minificación de lightningcss.
  - Agregar un E2E que verifique `animationName` en el build real, sin movimiento reducido.
  - Al reactivarlas, revisar el contraste: `arch-on` parte de `opacity: .12`, y el aviso «Ninguna flecha vuelve al vehículo» se leería al 12 % mientras está en pantalla.

### ADV-0014-89: el E2E de ADV-0014-72 pasa con el defecto reintroducido: en modo `demand` mover el puntero no dibuja ningún cuadro

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `tests/e2e/journey.spec.ts`, test «la cámara no viaja con el scroll ni con el puntero (ADV-0014-72)».
- Reproducción:
  1. Mutante (`mutante.diff`): en `CameraRig`, `const px = pointer.current.x * 1.6; const py = pointer.current.y * 0.9;`, sin la condición `moving`. Es exactamente el defecto de ADV-0014-72.
  2. `pnpm build`, y luego la copia literal del test del autor (`tests/orig-adv72.spec.ts`): **2 passed** (escritorio y móvil, `mutante-adv72.log`). Después restauré el archivo original y reconstruí.
  3. Por qué: test "ADV-0014-90" de `adv3-0014.spec.ts`. Envolví `gl.drawElements` y `gl.drawArrays`: tras dos movimientos del puntero, `drawsAfterPointer: 0`; tras un scroll de 5 px, 91 (escritorio) o 56 (móvil). Con movimiento reducido el lienzo está en `demand` y `onMove` no llama a `invalidate()`, así que las dos capturas son idénticas con o sin el arreglo.
- Impacto: el hallazgo ADV-0014-72 figura como «Corregido» con un E2E que no lo protege. Con el mutante, el desplazamiento del puntero sí se aplica en el siguiente cuadro que provoca un scroll.
- Corrección propuesta: mover el puntero, luego provocar un cuadro (un scroll mínimo o un `resize`) y comparar la cámara antes y después. También se puede exponer la posición de la cámara (como `data-shot`) y verificar que no cambió con el puntero.

### ADV-0014-90: texto de lectura directamente sobre la escena con contraste por debajo de 4,5:1 (WCAG 1.4.3)

- Severidad: Media
- Enfoque: A (accesibilidad)
- Veredicto: CONFIRMADO, con el método de medición aclarado abajo
- Ubicación: `.section-head .lede` y `h2` de cada capítulo. No van en panel de vidrio: los cubre solo `text-shadow` y el degradado de `.hero-canvas::after`, que en móvil es 0 % en el tercio superior, justo donde `setViewOffset` sube el camión.
- Reproducción: `tests/adv3-0014.spec.ts`, test "ADV-0014-91b" (`e2e-91b.log`).
  - Método: oculto solo los glifos (`color: transparent`; la sombra se mantiene), capturo la caja de la lede y tomo el percentil 98 de luminancia contra el color real del texto.
  - Escritorio 1280×720: que-es 4,28:1; presupuesto-hardware 3,63:1; costos 3,90:1; avance 3,16:1.
  - Pixel 7: construccion **2,36:1**; presupuesto-hardware 2,92:1.
  - Captura: `movil-construccion.png`. La lede «Del software al tornillo…» queda sobre el gabinete despiezado en holograma claro.
- Limitaciones: render por software, percentil 98 (no el píxel máximo) y una sola posición de scroll por capítulo. La escena se mueve, así que el contraste varía con el tiempo. Eso no lo arregla: WCAG exige el mínimo en todas las condiciones.
- Impacto: inversionistas con baja visión, o en un móvil con brillo alto al aire libre, no leen las ledes de los capítulos de construcción y presupuesto. El test axe del autor no lo detecta (ver ADV-0014-91).
- Corrección propuesta: dar a `.section-head` un fondo de vidrio como a los paneles, o oscurecer el velo de la escena detrás de la columna de texto (también en móvil). Agregar un test de contraste por píxel como este, por capítulo.

### ADV-0014-91: el test axe declara 0 violaciones de contraste, pero axe no pudo evaluar 151 a 371 nodos sobre el lienzo

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `tests/e2e/site.spec.ts`, test «accesibilidad: sin violaciones serias de axe»: solo filtra `results.violations`.
- Reproducción: test "ADV-0014-91" (`e2e-run1.log`, `e2e-run2.log`). `color-contrast` queda en `incomplete` con 371 nodos en escritorio y 151 en móvil. Motivos: `imgNode`, `elmPartiallyObscured`, `bgOverlap`, `pseudoContent`.
- Impacto: README dice «axe con WCAG 2.2 AA después de hidratar todas las islas», pero con un fondo WebGL fijo detrás de toda la página axe no puede medir el contraste del texto. El test aprueba lo que no evaluó (y ADV-0014-90 muestra que falla).
- Corrección propuesta: hacer fallar o reportar los `incomplete` de `color-contrast`, y complementar con una medición por píxel, o medir con la escena oculta y el peor fotograma conocido.

### ADV-0014-92: la pausa de la escena solo está en la portada y la escena ahora anima detrás de toda la página

- Severidad: Baja
- Enfoque: A (WCAG 2.2.2)
- Veredicto: PLAUSIBLE
- Ubicación: `#hero-pause` en `.hero-in` de `index.astro`. La escena (`.hero-canvas`) pasó de `position: absolute` en la portada a `position: fixed` detrás de todo el sitio, con la vía, las líneas y el polvo animándose sin fin en `frameloop="always"`.
- Reproducción: test "ADV-0014-92". Tras `goTo(page, "costos")`, el botón de pausa no está en el viewport, en escritorio ni en móvil (`e2e-run2.log`).
- Impacto: el criterio 2.2.2 se cumple formalmente (el mecanismo existe), pero quien empieza a leer en un capítulo interior, o llega por un enlace con ancla, no tiene a la vista cómo detener el movimiento sin volver arriba. Antes la animación vivía solo en la portada, junto al botón.
- Corrección propuesta: poner el control de pausa en la barra fija (`.topbar`), o en el indicador de avance, que hoy es `aria-hidden` y `pointer-events: none`.

### ADV-0014-93: «con firma del dispositivo desde el Sprint 7» no está en el Sprint 7 del roadmap y la documentación habla de un MAC

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `src/data/content.ts` (beneficio para la aseguradora), cambiado en este diff por ADV-0014-85.
- Las frases que se contradicen:
  - Sitio: «El registro local está encadenado (con firma del dispositivo desde el Sprint 7) y la evidencia irá cifrada.»
  - ADR-0014 §10: «la garantía completa llega con el MAC del Sprint 7, y el diseño lo decide ian».
  - SPRINT-02-PLAN: «Esa garantía llega con la firma del journal (MAC del Sprint 7, R23).»
  - ROADMAP, Sprint 7, Entregables: «`VideoSource` desde archivo; búfer circular de pre-evento; extracción de clip; cifrado AES-256-GCM … escenario S09». No incluye firma ni MAC del journal.
- Impacto: ante un inversionista, el sitio promete un entregable con fecha (Sprint 7) que el roadmap no tiene y cuyo diseño está pendiente de ian. Además, un MAC con llave simétrica no es una «firma del dispositivo».
- Corrección propuesta: decir «con una clave del dispositivo prevista (MAC del journal, R23; diseño pendiente)», o agregar el MAC del journal a los entregables del Sprint 7 en ROADMAP por PR de documentación.

### ADV-0014-94: `measureAnchors` no garantiza anclas crecientes: compara contra el arreglo sin ajustar

- Severidad: Info
- Enfoque: A y B
- Veredicto: CONFIRMADO en la expresión; PLAUSIBLE en el sitio real, porque hoy las secciones están en orden en el DOM
- Ubicación: `JourneyScene.tsx`, `measureAnchors`: `.map((v, i, all) => (i === 0 ? 0 : Math.max(v, all[i - 1]! + 1)))`. `all` es el arreglo antes del ajuste.
- Reproducción: `tests/adv3-0014.test.ts`, con una copia literal de la expresión (`vitest-adv3.log`). `[0, 500, 100, 50, 900]` da `[0, 500, 501, 101, 900]`, que no es creciente. `chapterProgress` lo tolera sin NaN, pero salta las tomas 1 y 2.
- Impacto: bajo. Solo con dos anclas seguidas fuera de orden: secciones ocultas (`getBoundingClientRect` da 0) o un reordenamiento con CSS. Es lógica fuera de cobertura (ADV-0014-82): no la cubre ningún test unitario.
- Corrección propuesta: acumular el máximo (`reduce`), mover `measureAnchors` a `src/lib/journey.ts` como función pura que recibe las posiciones, y probarla.

### ADV-0014-95: `shotAt([], …)` lanza `TypeError`

- Severidad: Info
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `src/lib/journey.ts`, `shotAt`. Con `shots` vacío, `a` es `undefined` y `a.id` falla.
- Reproducción: `tests/adv3-0014.test.ts`. Da `TypeError: Cannot read properties of undefined (reading 'id')`. En cambio, `chapterProgress([])` tiene caso explícito y test.
- Impacto: hoy ninguno (`SHOTS` es constante y no vacío). Es una inconsistencia de contrato entre dos funciones vecinas de la misma lib, que dice ser 100 % de ramas.
- Corrección propuesta: documentar la precondición (`shots.length > 0`) o tiparla (tupla no vacía).

### ADV-0014-96: DESIGN.md dice «Fuera de `:root` no hay colores literales» y el gabinete 3D los tiene en su CSS

- Severidad: Info
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `src/components/Assembly3D.tsx`, bloque `<style>`: `.asm-stage { … background: #12151f; }` y `.asm-slider { … background: rgb(16 19 28 / 0.82); }`. Este diff los cambió y los dejó literales.
- Frase de DESIGN.md: «Todos en `src/styles/global.css` (`:root`). Fuera de `:root` no hay colores literales.»
- Corrección propuesta: usar `var(--asphalt)` y `var(--glass)` o `var(--night-86)`, o acotar la regla de DESIGN.md al CSS de páginas y dejar fuera los colores de materiales WebGL.

## Lo que intenté y no encontró problema

- **Viaje completo de cámara.** El E2E del autor salta `arquitectura` y `costos` en el bucle de `data-shot`. Mi test "ADV-0014-89" (en el spec; no es hallazgo) recorre las 8 tomas y pasa en escritorio y móvil.
- **`chapterProgress` con anclas desordenadas, repetidas, vacías o con y fuera de rango.** El tramo nunca mide ≤ 0: si el bucle se detiene en `i`, se cumple `anchors[i] ≤ y < anchors[i+1]`. No encontré NaN ni t negativo.
- **Capítulo de arquitectura con opacidad baja al llegar por el menú.** Falso hoy: la opacidad es 1 en todas las posiciones (27 muestras), justamente porque la animación no aplica (ADV-0014-88).
- **Indicador de avance sobre el texto a 1260 px.** Borde derecho del HUD en 38,09 px y texto desde 38 px. Se tocan, pero no se pisan. Descartado.
- **CSP de `vercel.json` con la escena nueva** (`CanvasTexture`, shaders inline, atributos `style="--i:n"`, `el.style.setProperty`). `robustness.spec.ts` pasa con 0 violaciones en escritorio y móvil.
- **Pausa antes de la hidratación (ADV-0014-70)** y **pausa del SVG y de la barra (ADV-0014-71).** Los tests del autor sí discriminan: en `always` las capturas cambiarían.
- **Movimiento reducido con `data-shot`.** Sigue en `inicio` tras el scroll; el scroll invalida, así que esa parte del test de ADV-72 sí prueba algo.
- **Cambios de texto H** (Teltonika «si el modelo lo permite», «dos acciones firmadas», Sprint 7B, F1-16 en PRD, objetivo USD 350–700 y R11). Coinciden con MVP_Y_FASES (F1-16), ROADMAP (Sprint 7B), HARDWARE.md §31 e INCOGNITAS U-04.
- **Título del hero partido en palabras con `aria-hidden` y `aria-label` en el `h1`.** El nombre accesible es la frase completa. No vi problema de lectura.
- **Rutas hacia actuadores o datos reales.** El sitio no importa `packages/`, no hace peticiones (CSP `connect-src 'self'`) y la escena no carga modelos externos.

## Lo que no pude revisar y por qué

- **Rendimiento en GPU real** (fps, batería y temperatura de un móvil con lienzo fijo a pantalla completa en `frameloop="always"` durante toda la lectura). El Chromium headless renderiza por software. No pude separar el costo por cuadro del efecto de ADV-0014-87, ni medir el consumo.
- **Safari y Firefox.** Solo hay Chromium instalado. Firefox no soporta `animation-timeline` (el `@supports` lo excluye). No sé si Safari acepta el shorthand fusionado de ADV-0014-88.
- **Pérdida de contexto WebGL a mitad de sesión** (frecuente en móviles con lienzos grandes). `WebGLGuard` solo cubre el fallo al crear el contexto. No lo forcé con `WEBGL_lose_context`.
- **Lector de pantalla real** (NVDA o VoiceOver) sobre el `h1` partido y el `aria-current` del menú. Solo revisé el árbol de accesibilidad de forma indirecta, con axe.
- **Stryker.** No volví a correr la mutación del autor (98,88 %), porque mis hallazgos B son sobre E2E y sobre código fuera del alcance de Stryker.

## Notas de proceso

- Para ADV-0014-89 modifiqué temporalmente `JourneyScene.tsx` en mi worktree (mutante, ver `mutante.diff`). Lo restauré desde la copia `JourneyScene.orig.tsx` y reconstruí `dist/`. `git status` mostraba solo `tests/adv3/` sin seguimiento.
- No hice push ni toqué `/home/claude/wt-site`. Detuve solo los servidores que inicié (puertos 4341 y 4342) y eliminé mi worktree al terminar.
