# Verificador 2 de PR-0014 (`apps/investor-site`)

- Rama `claude/project-thread-isg1np`, commit `23997ff`. El verificador 1 revisó `42dfa4b`.
- Soy una sesión nueva. No escribí el código, no encontré los hallazgos y no hice las correcciones.
- Trabajé solo en mi copia `/home/claude/verif2-0014`, creada con `git worktree add --detach … 23997ff` y `pnpm install --frozen-lockfile --offline`. Al terminar, `git status` queda limpio en `23997ff`.
- Mis tests y registros están en `/tmp/claude-0/verif2-0014/`:
  - `verif2-0014.test.ts`: unitarios.
  - `verif2-0014.spec.ts`: E2E.
  - `playwright.verif2.config.ts`.
  - Los tests del verificador 1 ajustados: `v1-*.spec.ts`.
  - Los registros: `mutation.log`, `e2e-all.log`, `e2e-rerun.log` y `e2e-repro-*.log`.

## Ajustes que hice a los tests del verificador 1

- `verif-0014.test.ts`: lo corrí **sin cambios**.
- `verif-0014.spec.ts`:
  - `SECTIONS` pasó de `proyecto, pruebelo, arquitectura, hardware, ensamblaje, roadmap, costos` a los ids nuevos: `que-es, beneficios, diferencia, pruebelo, arquitectura, software, hardware, ensamblaje, presupuesto-hardware, costos, roadmap, mvp, avance`. El id `#proyecto` ya no existe en 23997ff.
  - `"$1.465 M"` pasó a `"$1.546 M"`. El total cambió porque el alcance del MVP 1 ahora incluye las apps Android.
  - Los puertos pasaron a 4331 y 4332.
- `verif-0014-pause.spec.ts` y `verif-0014-hero.spec.ts`: solo cambié el puerto, de 4321 a 4331.
- Puertos: en 4321 ya había otro servidor, el preview de `/home/claude/wt-site`, y no lo toqué. Usé una copia de `playwright.config.ts` con 4331 y 4332, con el testDir en una carpeta temporal que borré al terminar.

## Comandos y resultados reales (desde `apps/investor-site`, en 23997ff)

| Comando | Resultado |
|---|---|
| `pnpm test` | 3 archivos, **105 de 105 pasan**. v8: 100 % en sentencias (144/144), ramas (94/94), funciones (32/32) y líneas (130/130). Salida 0 |
| `pnpm check` | 0 errores, 0 advertencias, 0 sugerencias. Salida 0 |
| `pnpm build` | 1 página. Salida 0 |
| `pnpm mutation` (Stryker) | **98,86 %**: 1.213 muertos, 14 sobreviven, 53 errores. Umbral de corte 80. Salida 0. El commit dice 98,21 %, y la diferencia no cambia nada. `guardian-sim.ts` da 99,44 %, con 1 sobreviviente equivalente: `state.incident === null ||` en la línea 210, porque ALERT, INCIDENT y RECOVERY siempre tienen incidente. `stryker.config.json` y `vitest.config.ts` no cambiaron desde 42dfa4b |
| Unitarios del verificador 1, sin cambios | **51 pasan, 1 falla**. Falla el de ADV-0014-56, que es una decisión de ian y no entra en esta verificación. Los dos de V-0014-01, que antes fallaban, ahora pasan |
| Mis unitarios (`verif2-0014.test.ts`) | **9 de 9 pasan** |
| E2E completos con mi configuración (suite del repo, la del verificador 1 y la mía), escritorio y móvil | 69 pasan y 11 fallan. La suite del repo da **40 de 40** (site 28, robustness 10, no-webgl 2). Detalle de los rojos abajo |
| Repetición de mis E2E de V-0014-01 y de la pausa, ya corregidos | 4 pasan y 2 fallan. Los 2 rojos son el defecto nuevo V2-0014-01 |

Los 11 rojos de la corrida completa:

- Del verificador 1, 4 rojos. Son los mismos que él declaró como falso positivo o como timeout de su propio test:
  - «V-ADV-61: Pausar giro», en los dos proyectos. Compara bytes exactos y el amortiguamiento de OrbitControls deja diferencias.
  - `verif-0014-pause.spec.ts`, en los dos proyectos. Excede su timeout de 30 s. Las mediciones son 147, 4 y 2 px en escritorio y 200, 14 y 0 px en móvil, como antes.
- Míos, 7 rojos:
  - V-0014-01 en la UI, en los dos proyectos. **Error de mi test**: con el conductor autenticado, abrir la puerta no es evidencia (R-002), así que no aparece «queda registrada». Lo corregí, lo repetí y pasa en los dos proyectos.
  - La pausa medida en píxeles, en escritorio. Era el timeout de 60 s, porque la captura del canvas es lenta con GL por software. La repetí con 240 s y pasa: 0, 0 y 0 px.
  - «Pausar antes de que la escena cargue», en los dos proyectos. Es un **defecto real**: V2-0014-01.
  - El texto del SSD, en los dos proyectos. Es un **defecto real**: el residuo de ADV-0014-07.

## Veredicto por hallazgo

| Id | Veredicto |
|---|---|
| V-0014-01 | **VERIFICADO** |
| V-0014-02 | **NO VERIFICADO** (queda una fila) |
| V-0014-03 | **NO VERIFICADO** (parcial) |
| V-0014-04 | Parcial, como dice el autor. Lo corregido sí está corregido |
| V-0014-05 | **VERIFICADO** para lo que se reportó, con un defecto nuevo de la corrección (V2-0014-01) |
| V-0014-06 | Parcial, como dice el autor. La comprobación de Node funciona. No se demostró una corrida de CI |
| ADV-0014-05 | **NO VERIFICADO** (el mismo residuo de V-0014-02) |
| ADV-0014-07 | **NO VERIFICADO** (queda un texto visible) |

### V-0014-01: VERIFICADO

- Código: en `guardian-sim.ts`, `operator_confirm` ya no tiene la rama que devolvía SUSPICIOUS. La seguridad pasa siempre a NORMAL con la regla «R-008: segunda acción del operador». Si había evidencia nueva, el texto dice que «queda registrada», y `state.evidence` se conserva.
- Mis pruebas, con las 13 acciones (incluida `power_restored`) y sin límite de profundidad (248 estados alcanzables):
  - Ninguna transición de seguridad está fuera de `_ALLOWED` de `rules.py`.
  - Toda transición cita una regla que la permite.
  - Desde RECOVERY con enlace celular, `operator_confirm` da siempre NORMAL y sin incidente. Comprobé los dos casos, con evidencia y sin ella.
  - La evidencia nunca se borra al confirmar.
- La tabla `ALLOWED_TRANSITIONS` del test nuevo del autor tiene exactamente los 12 pares de `rules.py`. Lo comprobé leyendo los dos archivos.
- Los tests del verificador 1 para V-0014-01 pasan: la propiedad sobre todo lo alcanzable y el caso mínimo.
- En la UI, la secuencia Autenticar, Pánico, Cerrar, Cortar energía, Confirmar deja `data-value="NORMAL"` y el registro muestra R-008. Lo comprobé con el E2E del autor, con el del verificador 1 y con el mío, en escritorio y móvil.
- Tests debilitados: no encontré ninguno. El único test que cambió de expectativa es el que fijaba SUSPICIOUS: ahora exige NORMAL, que cite R-008 y que la evidencia se conserve. Eso es lo que pide el hallazgo, no un debilitamiento. Las otras propiedades se mantienen: solo el pánico produce INCIDENT, RECOVERY, ALERT e INCIDENT siempre tienen incidente, y las acciones de señal no cambian la seguridad.

### V-0014-02 y ADV-0014-05: NO VERIFICADO (queda una fila)

Lo que sí quedó corregido:
- La tabla nueva «Una unidad, pieza por pieza» (`#presupuesto-hardware`) marca 12 filas. La E2E da estos resultados en los dos proyectos:
  - 8 filas como «Supuesto»: enfriamiento y RTC, SSD, ESP32-S3, NFC, elemento seguro, sensores, protección de E/S y gabinete sellado.
  - 4 filas como «Precio consultado»: Pi 5, cámara, módem y DC-DC.
- Las filas agregadas del presupuesto global ahora dicen «varias piezas son supuesto (ver el detalle por pieza)»: la del kit en F2 y la de equipos automotrices en F3.
- Ya no se atribuyen precios a HARDWARE.md.

Lo que queda:
- **La fila del DC-DC** («DC-DC automotriz con protección contra transitorios», USD 15 a 100) se muestra como «**Precio consultado**».
- Su única fuente (`dcdc-amazon`) dice ahora «convertidores … de consumo: USD 8 a 14. Solo da el piso; un DC-DC automotriz … cuesta más (**techo supuesto**)».
- Ni el bajo (15, fuera de 8 a 14) ni el alto (100) salen de la fuente. La regla de `index.astro` (`i.sources.length > 0 ? "Precio consultado" : "Supuesto"`) marca la fila como consultada solo porque tiene alguna fuente.
- Es justo el defecto de V-0014-02: el visitante lee como consultado un precio que es supuesto. Además contradice la frase del §Supuestos: «Los componentes sin precio consultado están marcados como supuesto».
- Lo mismo pasa, en menor grado, con la cámara. La fila «Camera Module 3 Wide NoIR **e iluminación IR**», de USD 50 a 95, aparece como consultada, pero sus fuentes solo dan la cámara (38,50 y 68,99). La iluminación IR es supuesto.
- Corrección sugerida: un tercer estado, «Piso consultado, techo supuesto» (o «Mixto»), o separar la pieza consultada del agregado que es supuesto.

### V-0014-03: NO VERIFICADO (parcial)

Lo que sí quedó corregido:
- El texto dice ahora «USD 40 a 90 por hora según la fuente», que coincide con `NEARSHORE_SENIOR_USD_PER_HOUR = {40, 90}`. Mi test lo comprueba y confirma que desapareció «USD 40 a 70 por hora según».
- Todas las tarifas altas quedan bajo 90 USD/h: arch 86,9, sec 73,8, pm y sw 65,1, fe y mobile 52,1, qa y fw 43,4, ee 39,1 y tech 15,2.

Lo que queda:
- Queda la segunda mitad del hallazgo, «ni con su propia fuente de contraste».
- El perfil `arch` sigue diciendo «contrastado con la tarifa nearshore de arquitecto», con la fuente `nearshore-dx`, que dice «líder o arquitecto USD 55 a 60».
- Su tarifa alta sigue en **86,9 USD/h**, un 45 % por encima de esa fuente.
- El texto nuevo dice que la tarifa de arquitectura queda «por encima de lo que publica Sourcefit (USD 40 a 70)», pero no dice que también supera la fuente que el propio perfil cita como contraste.
- Corrección sugerida: decirlo, o cambiar la base y la fuente del perfil.

### V-0014-04: parcial, como declara el autor

- (a) Levels.fyi: `SOURCES` dice ahora «≈ COP 17,3 M al mes». Coincide con los 17.291.735 que consultó el verificador 1.
- (b) El DC-DC está rotulado como piso con techo supuesto en `SOURCES`. Pero la tabla por pieza lo sigue mostrando como «Precio consultado» (ver V-0014-02).
- (c) La posible doble importación de la Pi queda abierta y anotada en el README (línea 85), para ian. No la verifico como cerrada.

### V-0014-05: VERIFICADO para lo que se reportó, con un defecto nuevo (V2-0014-01)

Lo que se corrigió:
- Con movimiento reducido, la escena queda quieta:
  - Mi medición da 0, 0 y 0 px distintos a 1, 3 y 5 s, en escritorio y móvil.
  - La del verificador 1 da 0, 0 y 0 en los dos proyectos; antes daba 72 px a los 5 s.
  - El E2E del autor, con bytes idénticos, pasa.
  - El botón «Pausar animación» no se muestra.
- Sin movimiento reducido existe el control `#hero-pause` en `section.hero`. El test del verificador 1 que lo buscaba pasa.
  - Con la escena en marcha cambian de 44.249 a 65.317 px cada 0,5 s.
  - Al pausarla con el **teclado** (Espacio), `aria-pressed="true"`, el texto pasa a «Reanudar animación» y la escena queda en **0, 0 y 0 px** a 0,3, 1,5 y 3 s, en escritorio y móvil.
  - Al reanudar vuelve a moverse: de 22.800 a 27.186 px.
- En el código, sensores, ondas, ruedas, vía, cabeceo y cámara dependen de `moving`. La cámara usa `k = 1` cuando está quieta.

**V2-0014-01 (nuevo, Baja, CONFIRMADO): el botón puede decir «pausado» mientras la escena se mueve.**
- Ubicación: el botón y su script están en el HTML estático (`index.astro:138` y `:821-827`) y funcionan desde que carga la página. `HeroScene` es `client:only` y arranca siempre con `paused = false` (`useState(false)`). Solo escucha el evento `guardian:hero-motion` después de montarse. Un clic anterior se pierde y el estado no se vuelve a sincronizar.
- Reproducción (E2E de `verif2-0014.spec.ts`): retrasé 2,5 s el chunk `HeroScene*.js`, como en una red lenta, y pulsé «Pausar animación» antes de que apareciera el canvas.
  - El botón queda en `aria-pressed="true"` con el texto «Reanudar animación».
  - La escena se mueve: **39.060 px** distintos en 0,5 s en escritorio y **70.836** en móvil.
  - Para detenerla hay que pulsar dos veces.
- Impacto: el control anuncia a los lectores de pantalla un estado falso, y la pausa de WCAG 2.2.2 falla justo en redes lentas, cuando el chunk de three.js tarda más en llegar.
- Corrección sugerida: que `HeroScene` lea el estado inicial de `#hero-pause` (`aria-pressed`) al montarse, o que el botón quede deshabilitado hasta que la escena lo confirme.

### V-0014-06: parcial, como declara el autor

- El paso nuevo de `ci.yml` funciona como dice. Probé su expresión con 9 versiones:
  - Rechaza 20.19.0, 22.12.0 y 22.23.3.
  - Acepta 22.23.4, 22.24.0, 23.0.0, 24.1.0, 25.0.0 y 26.0.0.
- Lo que sigue sin resolver:
  - El paso va **después** de `corepack enable`. Si el runner trae Node 25 o superior, que ya no incluye corepack, el job falla antes en corepack. Falla en voz alta, pero con otro mensaje.
  - Acepta Node 23.x y 25.x, que `vitest` excluye en `engines` (`^22.12.0 || ^24.0.0 || >=26.0.0`).
  - Chromium se sigue instalando sin `--with-deps`. Es una decisión declarada.
  - No hay ninguna corrida del job en los runners, así que la compuerta de G08 y el E2E en CI siguen sin demostrarse.
- Observación del entorno, que no es un defecto del sitio. Astro 7.4.7 lanza `astro preview` **en segundo plano** cuando detecta un agente (variables `AI_AGENT` y `CLAUDECODE`). Así, `pnpm build && pnpm preview` sale enseguida.
  - Con la configuración del repo (solo cambié los puertos a 4341 y 4342) y sin ningún servidor previo, Playwright falla con «Process from config.webServer exited early», también con `CI=true`.
  - Sin esas dos variables, la misma prueba pasa (1 de 1), así que en los runners de GitHub no debería pasar.
  - Pero las corridas E2E locales de agentes dependen de un preview que ya esté en segundo plano (`reuseExistingServer`). Hoy el de 4321 es el de `/home/claude/wt-site`. Conviene que cada corrida confirme qué `dist/` sirve el puerto.

### ADV-0014-07: NO VERIFICADO (queda un texto visible)

Lo que sí quedó corregido:
- Los tres textos que citó el verificador 1 ya no afirman cifrado en presente:
  - Portada: «detecta incidentes y guarda su evidencia dentro del vehículo».
  - Nodo de arquitectura: «La evidencia se cifrará desde el Sprint 7. Funciona sin red».
  - Paso del flujo: «Clip de video y traza de causalidad».
- Siguen bien «Documenta» (con «se cifrarán … diseño del Sprint 7»), la meta del Outbox del Sprint 4 y la frase sobre INV-01.

Lo que queda:
- En la lista de capas del gabinete (`Assembly3D.tsx:54`), visible en `#ensamblaje`, el componente «SSD de datos» dice «**Journal y clips cifrados**».
- La E2E lo lee en escritorio y en móvil: «6 SSD de datos Journal y clips cifrados».
- Es la misma afirmación de cifrado en presente; el cifrado es del Sprint 7, `pending`. El texto ya estaba en 42dfa4b y no lo vio nadie, así que no es una regresión, pero el hallazgo no está cerrado.
- Observaciones menores, que no cuento como residuo seguro. Hay frases en presente de piezas de sprints pendientes:
  - El nodo del operador: «Desde la app Android del operador. Solo él cierra un incidente…». La app es del Sprint 7B, `pending`, y el texto es nuevo en 23997ff.
  - El paso «Outbox: Espera la red el tiempo que haga falta». El outbox es del Sprint 4, que está en curso.
  - Conviene redactarlas como diseño.

## Otras comprobaciones (que la corrección no rompa nada)

- La suite del repo da 40 de 40 en E2E, incluidos axe WCAG 2.2 AA sin violaciones serias, la CSP real sin violaciones, el caso sin WebGL y el gabinete con movimiento reducido. La del verificador 1 sigue en verde en todo lo que no depende de ADV-0014-56 ni de su propia comparación por bytes de ADV-61.
- Los tests que cambiaron son de contenido y de alcance: totales nuevos por las apps Android, ids de sección y comparaciones. No se borró ninguna aserción sin reemplazo. Las listas de las instantáneas de `content.test.ts` y `costs.test.ts` son superconjuntos de las anteriores.
- Observación sin severidad: la animación SVG del flujo (`animateMotion … repeatCount="indefinite"`) y el `blink` del sprint activo se repiten sin fin y no tienen control de pausa sin movimiento reducido. Ya estaban en 42dfa4b y no los cubre V-0014-05.

## Resumen

- VERIFICADO: V-0014-01 y V-0014-05. V-0014-05 trae un defecto nuevo de la corrección, V2-0014-01 (Baja).
- NO VERIFICADO:
  - V-0014-02 y ADV-0014-05: la fila del DC-DC, y en menor grado la de la cámara, aparecen como «Precio consultado» con techo supuesto.
  - V-0014-03: la tarifa del arquitecto queda 45 % sobre la fuente que el perfil cita como contraste.
  - ADV-0014-07: «Journal y clips cifrados» en el gabinete.
- Parciales, como declara el autor: V-0014-04 y V-0014-06. Lo que dicen haber corregido está corregido. Lo abierto sigue abierto.
