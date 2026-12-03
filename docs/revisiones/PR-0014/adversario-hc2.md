# Revisión adversarial PR #14 (commit 23997ff): enfoques H, C, A y B

- Revisor: subagente adversarial nuevo, sin el razonamiento del autor.
- Copia de trabajo: `/home/claude/adv-0014-hc2` (worktree en 23997ff). No modifiqué código de producción. Mis tests están en `apps/investor-site/adv/` de esa copia y en `/tmp/claude-0/adv2-0014/`.
- Diff revisado: `git diff 42dfa4b 23997ff` (26 archivos).

## Comandos ejecutados y resultados reales

| Comando (desde `apps/investor-site` de mi copia) | Resultado |
|---|---|
| `pnpm install --frozen-lockfile --offline` (raíz) | OK |
| `pnpm test` | 105 de 105 pasan; cobertura 100 % en líneas, ramas, funciones y sentencias, **solo sobre `src/lib` y `src/data`** |
| `pnpm mutation` | Puntaje 98,86 % (1213 muertos, 14 sobreviven). El README dice 98,21 % |
| `pnpm build` | OK, 1 página |
| `npx astro preview --port 4510` + `PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers npx playwright test -c adv/pw.config.ts --trace off` | 3 de 3 de mis E2E **fallan** (ADV-0014-70, -71, -72) |
| `npx vitest run -c adv/vitest.adv.config.ts` | 9 de mis tests **fallan** (ADV-0014-73 a -81) y 2 pasan (controles) |

## Hallazgos

### ADV-0014-70: la pausa de la portada se pierde si se pulsa antes de que hidrate la escena

- Severidad: Baja
- Enfoque: A, B (accesibilidad, WCAG 2.2.2)
- Veredicto: CONFIRMADO
- Ubicación: `src/pages/index.astro`, script de `#hero-pause` (envía `guardian:hero-motion` una sola vez); `src/components/HeroScene.tsx`, `useState(false)` y el listener que se registra solo al montar la isla `client:only`.
- Reproducción: `adv/adv-0014-hc2.spec.ts`, test "ADV-0014-70". Retraso el chunk `HeroScene.*.js` 2,5 s, que es lo que pasa en una red móvil lenta, y pulso el botón en cuanto carga el DOM. El botón queda en `aria-pressed="true"` con el texto "Reanudar animación", pero dos capturas del canvas tomadas con 0,6 s de diferencia difieren en **39 677 píxeles**. El E2E del autor (`robustness.spec.ts`, "V-0014-05: la escena de portada se puede pausar") espera a que el canvas sea visible antes de pulsar, así que no puede ver este caso.
- Impacto: el control dice que la animación está detenida y no lo está. Hay que pulsar dos veces para pausar de verdad. Afecta justo a quien más necesita la pausa.
- Corrección propuesta: que la isla lea al montar el estado actual (`aria-pressed` del botón o un `data-paused` en `<html>`) en vez de depender solo del evento. Agregar un E2E que pulse antes de hidratar.

### ADV-0014-71: el flujo SVG y la barra del sprint activo se mueven sin fin y nada los detiene

- Severidad: Baja
- Enfoque: B (accesibilidad, WCAG 2.2.2, nivel A)
- Veredicto: CONFIRMADO
- Ubicación: `src/pages/index.astro`: tres `<animateMotion … repeatCount="indefinite">` en `.flow-svg`, y `.phase-progress span[data-status="active"] { animation: blink 1.6s ease-in-out infinite; }`.
- Reproducción: `adv/adv-0014-hc2.spec.ts`, test "ADV-0014-71". Después de pulsar "Pausar animación", `svg.animationsPaused()` da `false` y el primer punto avanza de x=294,9 a x=482,1 en 0,7 s. `figure.flow` no tiene ningún botón. El sprint activo tiene la animación `blink:Infinity`. Solo `prefers-reduced-motion` las detiene. El README dice "axe con WCAG 2.2 AA", pero axe no detecta esto.
- Impacto: hay contenido que se mueve más de 5 s, empieza solo, se muestra junto a texto y no tiene mecanismo de pausa. Es un incumplimiento de 2.2.2 (nivel A) en un sitio que dice cumplir AA. El botón de pausa nuevo solo cubre la escena 3D.
- Corrección propuesta: que el mismo botón (o un control global) llame a `pauseAnimations()` en `.flow-svg` y quite el `blink`, o reproducir las animaciones un número finito de veces (menos de 5 s).

### ADV-0014-72: con movimiento reducido, mover el puntero sigue moviendo la cámara 3D

- Severidad: Baja
- Enfoque: B (accesibilidad), H (el README dice "Respetan `prefers-reduced-motion`")
- Veredicto: CONFIRMADO
- Ubicación: `src/components/HeroScene.tsx`, `CameraRig`: el `pointermove` se registra sin condición, y con `moving=false` se usa `k = 1`, así que la cámara salta de inmediato a la posición que marca el puntero.
- Reproducción: `adv/adv-0014-hc2.spec.ts`, test "ADV-0014-72", con `reducedMotion: "reduce"`. Al mover el ratón de (10,10) a (1200,700), dos capturas difieren en **52 931 píxeles**. El E2E del autor con movimiento reducido no mueve el puntero, así que no lo detecta.
- Impacto: el parallax es justo el tipo de movimiento que pide evitar quien activa `prefers-reduced-motion` (WCAG 2.3.3, AAA). El README promete que se respeta. También pasa con la escena en pausa: la pausa congela el tiempo, pero la escena sigue moviéndose con el puntero.
- Corrección propuesta: no registrar el `pointermove`, o ignorarlo, cuando `moving` es `false`.

### ADV-0014-73: PRD.md sigue fijando la aceptación del MVP en F1-01 a F1-15

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `docs/producto/PRD.md` §"Aceptación del MVP" frente a `docs/producto/MVP_Y_FASES.md` (nueva fila F1-16) y `docs/roadmap/ROADMAP.md` §Sprint 11.
- Reproducción: test "ADV-0014-73". Las dos frases que se contradicen:
  - PRD.md: "Los criterios F1-01 a F1-15 de [MVP_Y_FASES.md](MVP_Y_FASES.md)."
  - ROADMAP.md (cambiado en este PR): "**Objetivo:** demostrar todos los criterios F1-01 a F1-16."
- Impacto: la aceptación del MVP queda definida de dos formas distintas. Además, la sección "Capacidades del MVP" del PRD no menciona las apps Android, y METODOLOGIA §6 pide actualizar la documentación afectada.
- Corrección propuesta: actualizar PRD.md (rango F1-01 a F1-16 y capacidades).

### ADV-0014-74: el pánico desde la app del conductor no tiene fuente en el contrato ni un canal definido hacia el edge

- Severidad: Media
- Enfoque: H, C (INV-06, regla 4 de MVP_Y_FASES)
- Veredicto: CONFIRMADO en la contradicción documental; PLAUSIBLE en el riesgo de seguridad
- Ubicación: `docs/roadmap/ROADMAP.md` §Sprint 7B y `docs/producto/MVP_Y_FASES.md` (alcance y F1-16) frente a `packages/contracts/schemas/guardian-event.v1.schema.json`.
- Reproducción: test "ADV-0014-74". El schema limita `panic.pressed` a `source ∈ {sensor_board, simulation}`, y ningún ADR menciona Android. En cambio:
  - ROADMAP 7B, E2E: "el conductor presiona pánico y el incidente aparece en la app del operador".
  - MVP_Y_FASES: "app del conductor (identidad y pánico; …)".
  - Contraste: MVP_Y_FASES §Reglas, regla 4: "Ninguna decisión de seguridad depende de la nube (INV-06)". El sitio (BENEFITS) dice: "Pedir ayuda sin que nadie pueda obligarlo a retirarla".
- Impacto: no está decidido si el pánico del teléfono llega al edge por un enlace local o a través de la nube. Si pasa por la nube, el pánico no funciona sin señal, que es justo cuando el sitio dice que el sistema sigue decidiendo. Además, el incidente dependería de la nube y no se registraría en el journal del camión. La identidad desde el teléfono ("complemento de NFC + PIN") puede marcar el vehículo como atendido y suprimir R-002 y R-005, una superficie nueva que no aparece en MODELO_AMENAZAS. METODOLOGIA §6 pide contrato y schema si cambia un evento, y ADR si cambia la arquitectura.
- Corrección propuesta: un ADR antes del Sprint 7B que fije el canal entre la app del conductor y el edge, la fuente de `panic.pressed` y si la app puede autenticar o solo complementar. Actualizar el schema y MODELO_AMENAZAS.md. Mientras tanto, el sitio no debería prometer "pánico" desde la app sin esa salvedad.

### ADV-0014-75: el stack nuevo (Kotlin y Android) no tiene ADR

- Severidad: Media
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `docs/arquitectura/adr/` (ningún ADR menciona Android, Kotlin ni móvil); ROADMAP §Sprint 7B; `index.astro`: "Kotlin para las dos apps Android".
- Reproducción: test "ADV-0014-75" (`readdirSync` de los ADR: 0 coincidencias). METODOLOGIA §6: "Decisión de arquitectura, librería nueva, cambio de stack → ADR nuevo en `docs/arquitectura/adr/`". El PR agrega un lenguaje, dos apps y el Android Keystore, y además el sitio ya los presenta a inversionistas como parte del MVP 1.
- Impacto: una decisión de stack y de arquitectura queda registrada solo como una línea de roadmap, sin alternativas, consecuencias ni revisión. También choca con ADR-0002, que eligió React y TypeScript para las interfaces, y con ADR-0006 (monorepo).
- Corrección propuesta: un ADR con la decisión de ian sobre las apps Android y el lenguaje, o dejarlo marcado como pendiente antes del Sprint 7B.

### ADV-0014-76: el roadmap exige G06 y G07 en Kotlin, pero QUALITY_GATES no tiene herramienta para Kotlin y no menciona G08

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: ROADMAP §Sprint 7B, "Unitarios: … (cobertura G06/G07 en Kotlin)", frente a QUALITY_GATES.md G06 y G07 ("coverage.py / v8") y G08 ("mutmut / Stryker").
- Reproducción: test "ADV-0014-76". QUALITY_GATES no contiene JaCoCo, Kover ni PIT. El Sprint 7B no menciona G08, aunque es una zona crítica y G08 está vigente desde el Sprint 2.
- Impacto: un sprint crítico, el que hace cumplir "el conductor nunca cierra", queda sin un gate de mutación definido.
- Corrección propuesta: agregar a QUALITY_GATES las herramientas para Kotlin (Kover o JaCoCo, y PIT) y su umbral, en un PR de metodología con dos adversarios, como pide §7.

### ADV-0014-77: el presupuesto de la unidad para camión no incluye el BMS, el cargador ni la batería de respaldo

- Severidad: Media
- Enfoque: H (el sitio subestima un costo ante inversionistas)
- Veredicto: CONFIRMADO
- Ubicación: `src/data/costs.ts` `AUTOMOTIVE_ADDONS` (solo "DC-DC automotriz…" y "Gabinete sellado, arnés y fusibles") frente a `src/data/content.ts` BOM, "Alimentación en camión: DC-DC automotriz, fusibles, **BMS y batería certificada**", y HARDWARE.md §2: "cargador y BMS con batería certificada". El esquema de conexiones del sitio también dibuja "Fusible, DC-DC, BMS".
- Reproducción: test "ADV-0014-77". Ninguna fila con costo nombra BMS, cargador ni batería de respaldo (la única "batería" es la del RTC).
- Impacto: la batería es la que sostiene las 72 h sin energía principal (NFR-04, F2-06). Es una pieza cara y no está en "Unidad para el primer camión", ni en los "Equipos automotrices para 5 camiones", ni en el total del MVP. El total que se publica (US$3.531 a US$9.274) está subestimado.
- Corrección propuesta: agregar la fila (marcada como supuesto si no hay fuente) o decir de forma explícita que queda fuera.

### ADV-0014-78: la unidad para camión cobra el gabinete dos veces

- Severidad: Baja
- Enfoque: H, A
- Veredicto: CONFIRMADO
- Ubicación: `src/data/costs.ts`: `BENCH_KIT` "Protección de E/S, conectores, cableado y **gabinete**" (USD 60 a 150) y `AUTOMOTIVE_ADDONS` "**Gabinete** sellado, arnés y fusibles" (USD 60 a 150). `automotiveUnitUsd()` suma las dos.
- Reproducción: test "ADV-0014-78" (dos filas con "gabinete").
- Impacto: hasta USD 150 × 1,35 por unidad de más, que se multiplica por 5 en la Fase 3. Junto con ADV-0014-77, la cifra por unidad no es confiable en ninguna dirección.
- Corrección propuesta: separar el gabinete de banco del sellado, o restar el de banco en la unidad automotriz.

### ADV-0014-79: la estimación del propio sitio supera el objetivo de USD 350 a 700 (R11), y el sitio lo presenta como "meta a escala"

- Severidad: Media
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `index.astro` §presupuesto-hardware: "La meta de costo por unidad a escala es USD 350 a 700, sin instalación ni certificación" frente a la fila "Unidad automotriz puesta en Colombia: US$646 a US$1.443" de la misma sección. Documentos: HARDWARE.md §2, "El objetivo de USD 350–700 por unidad no está validado y excluye instalación y certificación (R11)"; REGISTRO_RIESGOS R11, "Costo por unidad muy por encima de USD 350–700".
- Reproducción: test "ADV-0014-79": `automotiveUnitUsd()` = 646 a 1443 USD, y el techo es 2,06 veces el objetivo. La expresión "a escala" no aparece en ningún documento.
- Impacto: el sitio agrega un calificativo que no está en la documentación y que concilia en silencio dos cifras contradictorias. Ante un inversionista, el riesgo R11 se ve materializado por los propios números del sitio, y ni el sitio ni el registro de riesgos lo dicen.
- Corrección propuesta: quitar "a escala" o sustentarlo, decir explícitamente que la estimación actual supera el objetivo, y actualizar R11 con la evidencia.

### ADV-0014-80: un kit de banco "para desarrollo, HIL y repuesto" en el MVP y tres kits para lo mismo en la Fase 2

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `costs.ts` `MVP_PURCHASE` bench: qty 1, "Desarrollo, pruebas HIL y repuesto de piezas", frente a `PHASES` F2: "Tres kits de banco (desarrollo, HIL y repuesto)".
- Reproducción: test "ADV-0014-80".
- Impacto: las dos secciones del presupuesto se contradicen. O el MVP está subdimensionado, o la Fase 2 está sobredimensionada.
- Corrección propuesta: unificar el criterio y la nota.

### ADV-0014-81: sin señal celular, la demostración dice que la solicitud del conductor "se envía al operador"

- Severidad: Baja
- Enfoque: A, C (mismo defecto que ADV-0014-04, corregido solo para el pánico)
- Veredicto: CONFIRMADO
- Ubicación: `src/lib/guardian-sim.ts`, caso `driver_requests_close`.
- Reproducción: test "ADV-0014-81": `panic_pressed` → `cellular_lost` → `driver_requests_close` da "Se registra la solicitud de recuperación y se envía al operador. El incidente sigue abierto."
- Impacto: la demostración afirma una entrega que no puede ocurrir sin enlace, mientras el texto del pánico en el mismo estado sí lo distingue.
- Corrección propuesta: condicionar el texto a `state.cellular`, como en `panic_pressed`.

### ADV-0014-82: la cobertura del 100 % y la mutación excluyen los componentes que este PR más cambia

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `vitest.config.ts` (`coverage.include: ["src/lib/**/*.ts", "src/data/**/*.ts"]`) y `stryker.config.json` (`mutate` igual). El diff cambia `HeroScene.tsx` (+191/−), `index.astro` (+727) y `HardwareArt.astro` (+172 nuevo).
- Reproducción: `pnpm test` dice "4 files fully covered": `guardian-sim.ts`, `format.ts`, `content.ts` y `costs.ts`. Ninguna línea de `HeroScene.tsx` (pausa, `MotionContext`, suavizado) ni de las funciones de `index.astro` (`usd`, `copM`, `pct`, la búsqueda `COST_PHASES[m.phase - 1]` y el conteo de sprints hechos) tiene test unitario ni mutación. Las reglas que se incumplen:
  - QUALITY_GATES G06: "**100 %** en código de producción".
  - G08: "En PR se corre sobre los archivos cambiados".
  - CLAUDE.md: "Toda línea de código tiene test unitario".
  - ADV-0014-59 ya lo señalaba ("El 100 % de cobertura que muestra el PR no incluye la lógica de los componentes"), y PR-0014.md lo da por corregido con Stryker sin ampliar el alcance.
- Impacto: ADV-0014-70 y -72 están en código sin tests unitarios. El "100 %" que publica el README no describe el código del PR.
- Corrección propuesta: llevar la lógica de los componentes a `src/lib` (el estado de pausa y los formatos de `index.astro`) o ampliar `include` y `mutate`. Si el sitio queda fuera de G06, que ian lo decida por escrito.

### ADV-0014-83: el sitio afirma capacidades del Teltonika que la documentación deja condicionadas

- Severidad: Baja
- Enfoque: H (CLAUDE.md: "No inventes … capacidades del Teltonika")
- Veredicto: CONFIRMADO (cita)
- Ubicación: `index.astro`, nodo de arquitectura: "El Teltonika instalado se reutiliza solo para leer". `SPOTS`: "Se reutiliza solo para leer". El esquema dibuja un enlace del Teltonika a la Pi. `content.ts` MVP 2: "Inspección del camión y lectura del Teltonika, sin enviarle órdenes".
- Contradicción:
  - ROADMAP §H5: "adaptador de solo lectura **si el modelo lo permite**".
  - MVP_Y_FASES §Fase 2: "Integración de banco con el Teltonika (lectura solamente) **si el modelo lo permite**".
  - INCOGNITAS U-02: abierta.
- Impacto: ante inversionistas se presenta como hecho una capacidad que depende de una incógnita abierta.
- Corrección propuesta: agregar "si el modelo lo permite (U-02)" donde se afirma.

### ADV-0014-84: "Solo él cierra un incidente, con una acción firmada" contradice el cierre en dos pasos

- Severidad: Baja
- Enfoque: H, C
- Veredicto: CONFIRMADO (cita)
- Ubicación: `index.astro` §arquitectura, nodo "Operador humano".
- Contradicción: ADR-0010 regla 5, "De `RECOVERY` a `NORMAL` se pasa solo por una segunda acción del operador". El mismo sitio, en `content.ts` MODULES, dice "los cierra en dos pasos firmados".
- Impacto: el sitio describe de dos maneras la garantía central contra la coacción. Es menor, pero es justo la regla que el enfoque C protege.
- Corrección propuesta: "con dos acciones firmadas".

### ADV-0014-85: "Evidencia que se puede auditar: el registro local está encadenado" omite que la cadena no tiene clave

- Severidad: Baja
- Enfoque: H
- Veredicto: PLAUSIBLE (es un juicio sobre cómo se presenta)
- Ubicación: `content.ts` BENEFITS, "La aseguradora o el cliente de la carga".
- Cita: ADR-0014 §5, "La cadena no tiene clave: protege contra daño y manipulación ingenua, no contra quien reescriba la cadena entera (MAC con clave del dispositivo en el Sprint 7)", con los residuales R22 y R23 abiertos.
- Impacto: ante una aseguradora, "encadenado" sugiere que el registro resiste manipulación. Hoy no la resiste frente a quien escriba en la base.
- Corrección propuesta: "encadenado (con firma del dispositivo desde el Sprint 7)".

### ADV-0014-86 (Info): el puntaje de mutación del README no es el del commit

- Severidad: Info
- Enfoque: H
- Veredicto: CONFIRMADO
- `pnpm mutation` en 23997ff da 98,86 %. El README dice "Resultado al 24 de noviembre de 2026: 98,21 %". La diferencia está a favor, pero la cifra publicada no corresponde al commit revisado.

## Lo que intenté y no encontró problema

- **INV-02 en la demostración:** mi test recorre todos los estados alcanzables en 5 pasos con las 12 acciones, y ninguna acción de señal cambia la seguridad (también lo cubre la propiedad del autor).
- **Regla citada frente a la tabla real:** leí `SECURITY_TRANSITIONS` directamente de `rules.py`, sin usar la copia del test del autor. Comprobé que cada cambio de seguridad alcanzable cita una regla permitida para ese par. Pasa: la copia en TS coincide hoy con el dominio. El riesgo de que se desincronicen queda, porque el test del autor usa una copia escrita a mano.
- **V-0014-01 (confirmar lleva a NORMAL):** coincide con `reducer.py` `_close` (R-008 → NORMAL aunque haya evidencia vigente). No encontré otra transición prohibida.
- **El conductor no cierra:** ninguna acción del conductor saca de INCIDENT o ALERT en la demostración. El Sprint 7B del roadmap mantiene "ninguna pantalla, API ni intent para cerrar".
- **Actuación (INV-01):** el sitio no promete ninguna salida al vehículo. La frase "un test de arquitectura lo verifica en cada cambio" está respaldada por el contrato import-linter "INV-01 (a)" en `pyproject.toml` sobre los cuatro paquetes y por `tests/invariants/test_inv01_*`. ADR-0007 queda citado como proyecto aparte.
- **Cifras de avance:** 4.023 tests (SPRINT-03.md: "4023 pasan"), 17 ADR en main (`ca862ff`), 21 escenarios (ESCENARIOS.md), "Sprint 4, el quinto de 13" (13 sprints en `PHASES[0]`, con el índice del activo en 4) y la duración de 1 a 2 semanas por sprint (ROADMAP línea 9). Todo coincide.
- **Aritmética del presupuesto:** kit de banco 487 a 819 USD de lista, ×1,15 y ×1,35 = 560 a 1.106 USD, y la compra del MVP 3.531 a 9.274 USD. Coinciden con el README y el E2E. Los errores son de alcance (ADV-0014-77, -78), no de cálculo.
- **CI:** la comprobación de Node coincide con `engines.node: ">=22.23.4"` de Astro 7.4.7. Los casos 22.23.3, 22.23.4 y 23.x se evalúan bien.
- **Seguridad web:** los enlaces externos nuevos llevan `rel="noopener noreferrer"`. `HardwareArt` no agrega recursos externos ni scripts. Las SVG decorativas tienen `aria-hidden`.

## Lo que no pude revisar y por qué

- **El job `investor-site` en los runners reales:** no puedo ejecutar GitHub Actions. Si el runner tiene Node 25 o más, que ya no trae corepack, el paso `corepack enable` fallaría antes de la comprobación de versión. No lo pude reproducir: aquí hay Node 22.23.5.
- **La "decisión de ian del 24 de noviembre de 2026" de incluir las apps Android:** no hay registro de esa decisión fuera de este PR (por ejemplo, en un SPRINT-NN.md o en un hilo del PR). No puedo confirmarla ni negarla. Queda para ian.
- **Las fuentes de precios y salarios (URL de `SOURCES`):** no las consulté en línea. Estaban fuera de mi enfoque y no quise sacar datos del proyecto a servicios externos.
- **La vista móvil (Pixel 7) de mis E2E:** solo corrí el proyecto de escritorio. No corrí `pnpm e2e`, según las reglas del entorno.
- **Assembly3D, CostExplorer y PortsSwap:** no cambiaron en este diff, así que no los ataqué a fondo.

## Archivos de prueba

- `/tmp/claude-0/adv2-0014/adv-0014-hc2.spec.ts` (E2E: ADV-0014-70, -71, -72). Configuración: `/tmp/claude-0/adv2-0014/pw.config.ts`.
- `/tmp/claude-0/adv2-0014/adv-0014-hc2.test.ts` (unitarios: ADV-0014-73 a -81, más dos controles que pasan). Configuración: `/tmp/claude-0/adv2-0014/vitest.adv.config.ts`.
- Salida de vitest: `/tmp/claude-0/adv2-0014/vitest-output.txt`.
- Copias que corrí: `/home/claude/adv-0014-hc2/apps/investor-site/adv/`.
- Para reproducir, desde `/home/claude/adv-0014-hc2/apps/investor-site`:
  - `npx vitest run -c adv/vitest.adv.config.ts`
  - `pnpm build && npx astro preview --port 4510 &`
  - `PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers npx playwright test -c adv/pw.config.ts --trace off`
