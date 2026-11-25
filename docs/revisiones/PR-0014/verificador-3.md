# Verificador 3 de PR-0014 (`apps/investor-site`)

- Rama `claude/project-thread-isg1np`, commit `5d1e527`. El verificador 2 y el adversario 2 revisaron `23997ff`.
- Soy una sesión nueva. No escribí el código, no encontré los hallazgos y no hice las correcciones.
- Trabajé solo en mi copia `/home/claude/verif3-0014`, creada con `git worktree add --detach … FETCH_HEAD` y `pnpm install --frozen-lockfile --offline`. No modifiqué código de producción. Al terminar, `git status` quedó limpio en `5d1e527` y borré la copia con `git worktree remove`.
- Mis tests, mi configuración y los registros están en `/tmp/claude-0/verif3-0014/`:
  - `e2e-v3x/verif3-0014.spec.ts`: mis E2E.
  - `e2e-v3x/orig-adv-hc2.spec.ts` y `e2e-v3x/orig-verif2.spec.ts`: las reproducciones originales.
  - `e2e-v3y/verif3-0014-scroll.spec.ts` y `e2e-v3y/orig-verif2-v02-tresestados.spec.ts`: la segunda tanda.
  - `adv/`: los unitarios del adversario 2, sin cambios.
  - `playwright.verif3.config.ts` y `robustness.spec.4352.ts`.
  - Los registros: `test.log`, `check.log`, `build.log`, `mutation.log`, `e2e-repo.log`, `e2e-verif.log`, `e2e-verif-b.log`, `adv-hc2-unit.log` y `verif2-unit.log`.

## Ajustes que hice a los tests originales

- **Puertos.** En 4321 había otro servidor y en 4510 otro más. No los toqué.
  - Usé una copia de `playwright.config.ts` con 4351 y 4352, `reuseExistingServer: false` y un testDir temporal que borré al terminar.
  - El preview corre con `env -u AI_AGENT -u CLAUDECODE`. Sin eso, Astro 7.4.7 lo manda a segundo plano y Playwright dice «exited early». El verificador 2 ya lo había observado.
- **`robustness.spec.ts` del repo** tiene `http://localhost:4322/` escrito en el código. En mi copia lo cambié a 4352. Es el único cambio que le hice a la suite del repo.
- **`adv-0014-hc2.spec.ts`:** `BASE` pasó de `http://localhost:4510/` a `/`, y la ruta retrasada de `/HeroScene\..*\.js$/` a `/JourneyScene\..*\.js$/`. En `5d1e527`, `HeroScene.tsx` ya no existe: la escena es `JourneyScene.tsx` y su chunk es `_astro/JourneyScene.DRVaNbfF.js`.
- **`verif2-0014.spec.ts`:** hice el mismo cambio de ruta, a `**/_astro/JourneyScene*.js`.
  - Corrí una segunda copia con un solo cambio más: la regex de las filas acepta el tercer estado («Consultado en parte, el resto es supuesto»). Ese estado es justo la corrección que pidió el verificador 2.
  - La copia literal también se corrió, y su resultado está abajo.
- **`adv-0014-hc2.test.ts` y `verif2-0014.test.ts`:** los corrí sin cambios.

## Comandos y resultados reales (desde `apps/investor-site`, en 5d1e527)

| Comando | Resultado |
|---|---|
| `pnpm test` | 4 archivos, **130 de 130 pasan**. v8: 100 % en sentencias (169/169), ramas (108/108), funciones (39/39) y líneas (150/150). Salida 0 |
| `pnpm check` | 0 errores, 0 advertencias, 2 sugerencias (*hints*). Salida 0 |
| `pnpm build` | 1 página. Salida 0 |
| `pnpm mutation` (Stryker) | **98,88 %**: 1.321 muertos, 15 sobreviven, 0 sin cobertura y 53 errores. Umbral 80. Salida 0. Coincide con la cifra de PR-0014.md. Por archivo: `guardian-sim.ts` 99,44 % (sobrevive el mismo equivalente `state.incident === null \|\|`, ahora en la línea 212), `journey.ts` 98,99 % (sobrevive `last < 0` → `last <= 0`), `format.ts` 86,17 % y `content.ts`/`costs.ts` 100 %. La rama nueva de ADV-0014-81 no deja sobrevivientes |
| `pnpm e2e` (suite del repo, mi configuración de puertos) | **52 de 52 pasan** en escritorio y móvil. Salida 0 |
| Unitarios del adversario 2 (`adv-0014-hc2.test.ts`) | 4 pasan y 7 fallan. Pasan los dos controles, -73 y -81. Fallan -74, -75, -76, -77, -78 y -80, que están abiertos y no los verifico. También falla -79: el test exige `automotiveUnitUsd().high <= 700` y la corrección es de texto, así que no lo puede pasar. Abajo lo verifico con un E2E propio |
| Unitarios del verificador 2 (`verif2-0014.test.ts`), sin cambios | **9 de 9 pasan** (248 estados alcanzables) |
| E2E tanda 1 (las reproducciones originales y las mías), escritorio y móvil | 34 pasan y 6 fallan. Los rojos están explicados abajo: ninguno es un defecto abierto de lo verificado |
| E2E tanda 2 (aislar el canvas en el scroll y V-0014-02 con tres estados) | **16 de 16 pasan** |

Los 6 rojos de la tanda 1, en los dos proyectos:

- **ADV-0014-71 original, en su segunda aserción.**
  - La primera aserción ya pasa: `animationsPaused()=true` y el punto se queda en x=517,44 → 517,44 en escritorio y 577,64 → 577,64 en móvil.
  - La segunda exige que el `blink` no tenga iteraciones `Infinity`. El autor eligió pausar, no hacer finita la animación, así que la iteración sigue siendo `Infinity` pero la animación está detenida.
  - Mi test mide el efecto real (ver ADV-0014-71). WCAG 2.2.2 acepta un mecanismo de pausa. La aserción mide una forma de corregir, no el defecto.
- **V-0014-02 original del verificador 2.** Su regex `/Precio consultado|Supuesto$/` no acepta el tercer estado que él mismo propuso. Con solo ese cambio pasa entero, en los dos proyectos (tanda 2).
- **Mi ADV-0014-72 con scroll.** Error de mi test: la captura de un elemento `position: fixed` incluye el texto de la página que pasa por encima. En la tanda 2 oculté todo menos el canvas y pasa: 0 px con el puntero y 0 px con el scroll, con `data-shot` en `inicio`.

## Veredicto por hallazgo

| Id | Veredicto |
|---|---|
| ADV-0014-05 | **VERIFICADO** |
| V-0014-02 | **VERIFICADO** |
| ADV-0014-07 | **VERIFICADO** |
| V-0014-03 | **VERIFICADO** |
| V2-0014-01 | **VERIFICADO** (es el mismo defecto que ADV-0014-70) |
| ADV-0014-70 | **VERIFICADO** |
| ADV-0014-71 | **VERIFICADO** |
| ADV-0014-72 | **VERIFICADO** |
| ADV-0014-73 | **VERIFICADO** |
| ADV-0014-79 | **VERIFICADO** en el sitio, con una observación (R11 sin actualizar) |
| ADV-0014-81 | **VERIFICADO** |
| ADV-0014-83 | **NO VERIFICADO** (queda el esquema de conexiones) |
| ADV-0014-84 | **VERIFICADO** |
| ADV-0014-85 | **VERIFICADO** |
| ADV-0014-86 | **VERIFICADO** |

### ADV-0014-05 y V-0014-02: VERIFICADO

- **Código:** `priceBasisLabel` en `costs.ts` devuelve uno de tres estados:
  - «Supuesto» si la pieza no tiene fuentes.
  - «Consultado en parte, el resto es supuesto» si tiene `partial`.
  - «Precio consultado» en el resto de los casos.
- `partial: true` está en `dcdc` y en `camera`, las dos filas que señaló el verificador 2. `index.astro` usa la función en las dos tablas (líneas 596 y 605).
- **E2E en escritorio y móvil:** son 12 filas.
  - «Precio consultado» en 2: la Pi 5 (USD 175 a 231) y el módem SIM7600G-H (USD 112 a 118). Sus fuentes sostienen el rango: 175 de CanaKit y COP 809.200 en Colombia; 111,99 y 117,67.
  - «Consultado en parte, el resto es supuesto» en 2: la cámara con iluminación IR (fuentes de 38,50 y 68,99, solo de la cámara) y el DC-DC (la fuente da 8 a 14 y se rotula como piso).
  - «Supuesto» en las otras 8.
- **Filas agregadas del presupuesto global:**
  - F2: «Tres kits» contiene «supuesto».
  - F3: «Equipos automotrices para 5 camiones … varias piezas son supuesto (ver el detalle por pieza)».
- La sección ya no atribuye precios a HARDWARE.md (comprobado en el texto visible).
- **Test del autor:** hay dos unitarios nuevos en `costs.test.ts` (las tres ramas, más el DC-DC y la cámara) y una aserción nueva en `site.spec.ts` para el DC-DC.
- La V-0014-04 (c) sigue abierta, como declara el autor: el precio de la Pi en Colombia podría contar la importación dos veces. No la verifico.

### ADV-0014-07: VERIFICADO

- El residuo del verificador 2 está corregido. `Assembly3D.tsx:54` dice ahora «Journal y clips (cifrado previsto en el Sprint 7)». La E2E del verificador 2, sin cambios salvo la ruta, pasa en los dos proyectos: el texto ya no contiene «cifrados».
- Revisé todas las líneas visibles con «cifr» en el sitio hidratado:
  - «se cifrarán … (diseño del Sprint 7; hoy el almacén de llaves es simulado)».
  - «la evidencia irá cifrada».
  - «La evidencia se cifrará desde el Sprint 7».
  - «cifrado previsto en el Sprint 7».
  - «Evidencia cifrada / Clips de incidente cifrados…»: es la tarjeta del módulo, con la etiqueta visible «Pendiente» y «Sprint 7».
  - «Evidencia: clips de video cifrados»: es el nombre del Sprint 7 en el roadmap.
- Ninguna de esas líneas afirma cifrado en presente.
- También están corregidas las observaciones menores del verificador 2:
  - Outbox: «Diseñado para esperar la red el tiempo que haga falta (Sprint 4)».
  - Operador: «Desde la app Android del operador, que se construye en el Sprint 7B».

### V-0014-03: VERIFICADO

- El `basis` del perfil `arch` dice ahora «La tarifa alta queda por encima de la referencia nearshore de arquitecto (USD 55 a 60 por hora)». Es cierto, y coincide con la fuente `nearshore-dx` («líder o arquitecto USD 55 a 60»): la tarifa alta calculada es **86,9 USD/h**.
- El texto ya no dice «contrastado con», que era lo engañoso.
- El texto se ve en el sitio, dentro del detalle de perfiles del `CostExplorer` (E2E).
- El supuesto general dice «USD 40 a 90 por hora según la fuente», que coincide con `NEARSHORE_SENIOR_USD_PER_HOUR = {40, 90}`, y dice que la tarifa de arquitectura queda cerca de ese techo. Todas las tarifas altas siguen bajo 90 (del test informativo del verificador 2: arch 86,9, sec 73,8, pm y sw 65,1, fe y mobile 52,1, qa y fw 43,4, ee 39,1 y tech 15,2).

### ADV-0014-70 y V2-0014-01: VERIFICADO

- **Código:** `JourneyScene` inicia `paused` con `useState(() => document.getElementById("hero-pause")?.getAttribute("aria-pressed") === "true")` y después escucha el evento.
- **Reproducción original del adversario 2** (chunk retrasado 2,5 s, clic en `domcontentloaded`): pasa con **0 px** distintos en escritorio y en móvil. Antes daba 39.677.
- **Reproducción original del verificador 2:** pasa con «botón=true, texto="Reanudar animación"; 0 px» en los dos proyectos. Antes daba 39.060 y 70.836.
- **Mis variantes, con el chunk retrasado 4 s:**
  - Compruebo que la ruta capturó `JourneyScene.DRVaNbfF.js` y que el canvas no existía cuando se pulsó. Así el test no puede pasar en falso.
  - Pausa previa: 0, 0 y 0 px a 0,6, 1,5 y 3 s. Al mover el puntero en pausa, 0 px. Al reanudar, 49.264 px en escritorio y 91.372 en móvil: no queda bloqueada.
  - Tres clics antes de hidratar (pausa, reanudar, pausa): 0 px.
  - Dos clics antes de hidratar (pausa y reanudar): la escena se mueve, 65.369 y 73.665 px. El estado no queda invertido.
- **E2E del autor:** `journey.spec.ts` «ADV-0014-70» usa la misma regex que el chunk real y pasa.
- **Queda un riesgo teórico, no reproducido:** un clic entre el render inicial de la isla y el `useEffect` que registra el listener se perdería. Es una ventana de microsegundos y no la cuento como residuo.

### ADV-0014-71: VERIFICADO

- **Código:** el clic en `#hero-pause` alterna `data-motion-paused` en `<html>` y llama a `pauseAnimations()` o `unpauseAnimations()` en `.flow-svg`. El CSS `html[data-motion-paused] .phase-progress span { animation-play-state: paused; }` detiene la barra.
- **Mi E2E, en los dos proyectos:**
  - Después de pausar, el primer punto del flujo no se mueve en 0,9 s (x=708,49 → 708,49 y 726,66 → 726,66).
  - `document.getAnimations()` no tiene ninguna animación con iteraciones `Infinity` en estado `running`.
  - La opacidad de la barra del sprint activo es idéntica a los 0 y 0,7 s (0,6477 → 0,6477 y 0,4893 → 0,4893).
  - Al reanudar, el punto vuelve a moverse (117,99 → 858,38).
- El E2E del autor (`journey.spec.ts`) comprueba lo mismo por estado y pasa.
- La aserción original de «iteraciones ≠ Infinity» falla porque la corrección pausa en lugar de limitar las iteraciones. Lo expliqué arriba: no es un defecto.
- **Observación sin severidad:** el único control está en la portada y no es fijo (`position: static`). Desde el flujo o el roadmap no se ve, y hay que volver arriba. Lo dejo para el próximo adversario de accesibilidad: un mecanismo en la página cumple 2.2.2, pero no es lo más cómodo.

### ADV-0014-72: VERIFICADO

- **Código:** en `CameraRig`, `px` y `py` valen 0 cuando `moving` es `false`. Con movimiento reducido, `travel=false`, así que el scroll tampoco mueve la cámara.
- **Reproducción original del adversario 2** (movimiento reducido, puntero de (10,10) a (1200,700)): **0 px** en los dos proyectos. Antes daba 52.931.
- **Mi E2E con movimiento reducido:**
  - Puntero: 0 px.
  - Puntero y 3 s más: 0 px. Esto también descarta que `AdaptiveQuality` cambie la resolución sola.
  - Scroll hasta la mitad de la página, con el canvas aislado: 0 px, con `data-shot=inicio`.
- La otra mitad del hallazgo también está corregida: «la escena sigue moviéndose con el puntero» en pausa. Con movimiento y en pausa, el puntero da 0 px.
- **Observación sin severidad:** en pausa (sin movimiento reducido), el scroll sí cambia la toma y salta a ella sin suavizado (`data-shot=presupuesto-hardware`, 334.428 px). Es un movimiento que inicia el visitante, no automático, así que no es un incumplimiento de 2.2.2. Pero quien pulsa «Pausar animación» puede esperar una escena quieta.

### ADV-0014-73: VERIFICADO

- PRD.md dice ahora «Los criterios F1-01 a F1-16». Las capacidades del MVP incluyen las dos apps Android, con la salvedad de que el canal y el stack quedan pendientes de ADR (-74 y -75).
- El test original del adversario 2 para -73 pasa, sin cambios.

### ADV-0014-79: VERIFICADO en el sitio, con una observación

- El sitio dice ahora: «El objetivo de costo por unidad es USD 350 a 700, sin instalación ni certificación. La estimación de esta página (la unidad automotriz de arriba) hoy lo supera: ese es el riesgo R11, todavía abierto.»
- La fila de arriba dice «US$646 a US$1.443».
- «a escala» ya no aparece en ninguna parte del texto visible: lo comprueban el E2E del autor y el mío.
- El calificativo que conciliaba en silencio las dos cifras desapareció, y la contradicción queda dicha.
- El test unitario original no puede pasar con una corrección de texto: exige que el techo sea de 700 o menos.
- **Observaciones:**
  - REGISTRO_RIESGOS.md (R11) no se actualizó con esta evidencia, que el adversario también proponía. Ese documento es de ian.
  - «Hoy lo supera» es exacto para el techo (1.443), pero el piso (646) queda dentro del objetivo. Es un matiz de redacción, no un residuo.

### ADV-0014-81: VERIFICADO

- **Código:** `driver_requests_close` condiciona el texto a `state.cellular`.
- El test original del adversario 2 pasa. Los dos unitarios nuevos del autor cubren las dos ramas, y Stryker no deja ningún mutante vivo en ellas.
- **Mi E2E en la interfaz, en los dos proyectos:**
  - Pánico, Perder celular y Conductor intenta cerrar dejan INCIDENT. El registro dice «… Sin enlace celular queda guardada en el camión y sale cuando vuelva la señal. El incidente sigue abierto.», sin «se envía al operador».
  - Con celular, el texto sigue diciendo «se envía al operador».

### ADV-0014-83: NO VERIFICADO (queda el esquema de conexiones)

Lo que sí quedó corregido:
- Los tres textos que cambió el autor dicen ahora «si el modelo lo permite»:
  - Nodo de arquitectura: «El Teltonika instalado se reutiliza solo para leer, si el modelo lo permite».
  - `SPOTS`: «Si el modelo lo permite, se reutiliza solo para leer».
  - MVP 2: «lectura del Teltonika si el modelo lo permite».

Lo que queda:
- El adversario 2 citó también en la ubicación: «El esquema dibuja un enlace del Teltonika a la Pi».
- En `index.astro`, el esquema «Nivel 4. Cómo se conecta» sigue afirmando la lectura sin condición:
  - El rótulo del bloque dice «Teltonika existente — Solo lectura, nunca órdenes» (línea 457), con la flecha hacia la Pi.
  - El `aria-label` del SVG termina en «el Teltonika solo envía datos de lectura» (línea 423). Es lo que oye un lector de pantalla.
- Su leyenda dice «Esquema conceptual» y remite a H5 para pines y cableado, pero no dice que leer el Teltonika depende del modelo (U-02, abierta).
- El texto ya estaba en `23997ff`, así que no es una regresión, pero es parte del hallazgo y no está cerrado.
- **Corrección sugerida:** «Solo lectura si el modelo lo permite (U-02); nunca órdenes», tanto en el rótulo como en el `aria-label`.

### ADV-0014-84: VERIFICADO

- El nodo del operador dice «Solo él cierra un incidente, con dos acciones firmadas».
- En el texto visible no queda «una acción firmada». Las demás menciones dicen «dos pasos firmados», que es coherente con ADR-0010 regla 5.

### ADV-0014-85: VERIFICADO

- BENEFITS dice «El registro local está encadenado (con firma del dispositivo desde el Sprint 7)». Lo comprueban la instantánea de `content.test.ts` (que se actualizó con ese texto) y el texto visible.
- La otra mención, «registro encadenado por hash», es la tarjeta del Sprint 6, con la etiqueta «Pendiente».

### ADV-0014-86: VERIFICADO

- El README ya no fija una cifra. Remite al informe del PR, y PR-0014.md da **98,88 % (1.321 muertos, 15 sobreviven)**.
- Mi corrida de `pnpm mutation` sobre `5d1e527` da exactamente esa cifra.
- La nota del README sobre el sobreviviente equivalente de `journey.ts` (`last < 0` frente a `last <= 0`) coincide con el informe de Stryker.

## Que la corrección no rompa nada ni debilite tests

- `git diff 23997ff 5d1e527` sobre `tests/`, `vitest.config.ts`, `stryker.config.json`, `playwright.config.ts` y `.github/`:
  - Las únicas líneas quitadas de los tests son tres textos de las instantáneas, reemplazados por los textos corregidos.
  - No hay ningún `skip` ni `only`.
  - Los umbrales y el alcance de cobertura y mutación no cambiaron.
  - Se agregaron `journey.test.ts` (unitarios del guion de la cámara), `journey.spec.ts` (E2E de -70, -71 y -72) y aserciones nuevas en `costs.test.ts`, `guardian-sim.test.ts` y `site.spec.ts`.
- Los E2E de V-0014-05 de `robustness.spec.ts` no cambiaron y siguen pasando sobre la escena nueva, con el mismo selector `.hero-canvas canvas`.
- Las reproducciones del verificador 2 para V-0014-01 y V-0014-05 (pausa medida en píxeles, reanudación y movimiento reducido) siguen en verde sobre el rediseño:
  - Hero en movimiento: 46.228 y 87.403 px.
  - En pausa: 0, 0 y 0.
  - Reanudado: 20.973 y 99.066.
  - Con movimiento reducido: 0, 0 y 0.
- La suite del repo da 52 de 52, incluidos axe WCAG 2.2 AA, la CSP real sin violaciones, el caso sin WebGL y el movimiento reducido.

## Resumen

- **VERIFICADO:** ADV-0014-05, ADV-0014-07, V-0014-02, V-0014-03, V2-0014-01, ADV-0014-70, -71, -72, -73, -79, -81, -84, -85 y -86.
- **NO VERIFICADO:** ADV-0014-83. El esquema de conexiones («Solo lectura, nunca órdenes» y el `aria-label` «el Teltonika solo envía datos de lectura») sigue afirmando sin condición la lectura del Teltonika.
- **Observaciones sin severidad, para el próximo adversario:**
  - El único control de pausa (2.2.2) está solo en la portada.
  - En pausa, el scroll sigue cambiando la toma de la cámara.
  - R11 no se actualizó en REGISTRO_RIESGOS.md.
  - `robustness.spec.ts` lleva el puerto 4322 escrito en el código, así que cambiar los puertos de la configuración no basta para aislar una corrida.
- **Resultados reales en 5d1e527:**
  - `pnpm test`: 130 de 130 y 100 % de cobertura.
  - `pnpm check`: 0 errores.
  - `pnpm build`: OK.
  - `pnpm e2e`: 52 de 52.
  - `pnpm mutation`: 98,88 %, sobre el umbral de 80.
