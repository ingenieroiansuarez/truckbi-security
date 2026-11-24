# Verificación independiente de PR-0014 (`apps/investor-site`)

- Rama y commit: `claude/project-thread-isg1np`, `42dfa4b`.
- Verificador: sesión nueva. No escribí el código ni encontré los hallazgos.
- Lo que leí: CLAUDE.md, METODOLOGIA §3.3, PROMPT_ADVERSARIO (prompt del verificador), `docs/revisiones/PR-0014.md`, `adversario-hc.md` y `adversario-ab.md`.
- Fuentes de verdad del dominio:
  - `docs/arquitectura/adr/0010-modelo-de-estados.md` (regla 5).
  - `docs/arquitectura/adr/0016-reglas-v1-y-tiempo-del-reducer.md` (decisiones 2 y 3).
  - SPRINT-03-PLAN §4.4.
  - `packages/domain/src/guardian_domain/rules.py` (`_ALLOWED`) y, para R-007/R-008, `reducer.py` (`_close`).
- Mis tests están fuera del repo, en `/tmp/claude-0/verif-0014/`:
  - `verif-0014.test.ts`: 52 tests unitarios. Recorren todo el espacio de estados alcanzable de la demostración, sin límite de profundidad.
  - `verif-0014.spec.ts`: 15 tests E2E.
  - `verif-0014-pause.spec.ts` y `verif-0014-hero.spec.ts`: miden cuántos píxeles cambian entre cuadros.
- Cómo los corrí: los copié un momento a `tests/unit` o `tests/e2e`, los corrí y los borré. `git status` quedó limpio. No modifiqué ningún archivo del repo.
- Incidente durante la revisión: a las 17:30:46 apareció un cambio en `src/data/costs.ts`. No lo hice yo. El orquestador avisó que era trabajo nuevo, ajeno a la revisión, y que ya lo restauró.
  - Mis corridas unitarias y E2E principales son anteriores a esa hora.
  - Para descartar contaminación, repetí la suite unitaria completa sobre `git archive 42dfa4b`, extraído en `/tmp/claude-0/verif-0014/wt`. Dio el mismo resultado (ver abajo).
  - Al terminar, el árbol está limpio en `42dfa4b`.

## Comandos y resultados reales

| Comando (desde `apps/investor-site`) | Resultado |
|---|---|
| `pnpm test` | 3 archivos, **96 de 96 pasan**. v8: 100 % en sentencias (135/135), ramas (93/93), funciones (30/30) y líneas (122/122). Salida 0 |
| `pnpm check` | 0 errores, 0 advertencias, 0 sugerencias. Salida 0 |
| `pnpm build` | 1 página, completo. Salida 0 |
| `pnpm mutation` (Stryker 10.1.1) | **98,63 %**: 1.009 mutantes muertos, 14 sobreviven, umbral de corte 80 %. `guardian-sim.ts` 99,46 %. Duró 1 min 1 s. Salida 0. Los sobrevivientes están en `format.ts` (regex de `parseRate`, `< 10` por `<= 10`) y son casi todos equivalentes o de muy bajo valor |
| `PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers pnpm exec playwright test --trace off` | **28 de 28 pasan** (escritorio y móvil) en 1,3 min. Salida 0 |
| Tests adversariales unitarios originales (`adv-0014-hc.test.ts` y `adv-0014-ab.test.ts`, copiados a `tests/unit`) | **15 pasan, 4 fallan**: ab-53, ab-56, hc-03 y hc-06. Coincide con lo que dice el autor; abajo explico cada uno |
| E2E adversariales originales (`adv-0014-ab.spec.ts` y `adv-0014-ab-nowebgl.spec.ts`), escritorio y móvil | **10 pasan, 2 fallan**: ADV-61 en los dos proyectos, con «islas sin hidratar al medir: 1 de 5» |
| Mis unitarios (`verif-0014.test.ts`) | **49 pasan, 3 fallan**: dos de V-0014-01 y el de ADV-0014-56 adaptado |
| Mis unitarios más la suite del autor sobre `git archive 42dfa4b` | **145 pasan, 3 fallan**, los mismos tres de la fila anterior |
| Mis E2E (`verif-0014.spec.ts`), escritorio y móvil | 22 pasan y 8 fallan. Detalle en la lista siguiente |
| `verif-0014-pause.spec.ts` (escritorio) | Girando cambian 5.148 píxeles en 0,5 s. Después de pausar: 146, 4 y **0** píxeles distintos a los 0,5, 1,5 y 3 s. El último tramo excedió el timeout de 30 s, así que el test termina en rojo, pero la medición ya estaba hecha |
| `verif-0014-hero.spec.ts` (escritorio, movimiento reducido) | 50.185, 3.467 y **72** píxeles distintos a 1, 3 y 5 s |

Detalle de los 8 rojos de mis E2E (4 por proyecto):
- **V-0014-01 en la UI.** Es un defecto real.
- **«Pausar giro detiene de verdad el giro».** Fue un falso positivo de mi test: comparé los bytes exactos de dos capturas, y el amortiguamiento de OrbitControls todavía deja diferencias mínimas. Con la medición por píxeles, la pausa funciona.
- **La escena del inicio con movimiento reducido.** Ver V-0014-05.
- **Control de pausa de la escena del inicio.** Ver V-0014-05.

## Estado de cada hallazgo

| Id | Estado | Evidencia |
|---|---|---|
| ADV-0014-01 / -51 | **Verificado** | Propiedad sobre **todos** los estados alcanzables de la demostración (búsqueda en anchura sin límite de profundidad): ninguna de las 4 acciones de señal cambia algo fuera de `cellular`/`gnss` (seguridad, incidente, evidencia, energía, conductor). `power_main_lost > gnss_lost` deja la seguridad igual. Con solo acciones de señal, 6 pasos desde el inicio, la seguridad sigue en NORMAL. Los tests hc-01 y ab-51 pasan |
| ADV-0014-02 / -52 | **Verificado** | Sin conductor: ALERT con `power_cut`. Con conductor: SUSPICIOUS sin incidente. El resultado no cambia sin celular ni sin las dos señales. El E2E del caso guiado «Corte de energía sin conductor» llega a ALERT |
| ADV-0014-03 / -53 | **Verificado**. Los tests originales: **No aplica el test** | Propiedades: `operator_close` no cambia el estado desde NORMAL, SUSPICIOUS ni RECOVERY. ALERT, INCIDENT y RECOVERY siempre tienen incidente, y NORMAL y SUSPICIOUS nunca. En la UI, autenticar, cortar la energía y cerrar deja SUSPICIOUS. hc-03 y ab-53 fallan en su preparación (perder señal y cortar la energía sin conductor), que con el código correcto (R-005) ya lleva a ALERT y no a SUSPICIOUS. No pueden pasar con un código correcto |
| ADV-0014-04 | **Verificado** | Sin celular (con o sin GNSS), el texto del pánico no contiene «operador recibe» y dice «queda guardado en el camión». En la UI, la región viva lo anuncia |
| ADV-0014-05 | **No verificado** (parcial) | Ya no se atribuyen precios a HARDWARE.md. Pero el sitio afirma «Los componentes sin precio consultado están marcados como supuesto» (`index.astro` §Supuestos) y ninguna parte del sitio lista los componentes del kit. La fila «Tres kits de banco» muestra tres referencias [n] sin ninguna marca de supuesto, aunque **31 % (bajo) y 46 % (alto)** del costo del kit no tiene fuente (150 de 487 USD y 375 de 819 USD en `BENCH_KIT`). Lo mismo pasa con «Equipos automotrices». Ver V-0014-02 |
| ADV-0014-06 / -58 | **Verificado**. hc-06: **No aplica el test** | Con las tasas 1.000, 2.000, 3.500, 5.000 y 10.000, cada rubro en USD muestra en la vista USD su propio valor en dólares. En COP, el kit sube al pasar de 3.500 a 5.000. E2E con tasa 5.000 en USD: la fila de kits muestra «US$1,7 mil» y «US$3,3 mil». hc-06 pasa `kits.low` (ahora en USD) como si fueran millones de COP: lee la forma anterior de los datos |
| ADV-0014-07 | **No verificado** (parcial) | Se corrigieron «Documenta», «Reporta», «Lo que Guardian nunca hace» y la batería. Siguen en presente: (a) la entradilla de la portada, «guarda la evidencia cifrada dentro del vehículo», que el adversario citó textualmente (`index.astro:81`); (b) el nodo de arquitectura «Decide, guarda y cifra … evidencia cifrada. Funciona sin red.» (`index.astro:205-206`); (c) el paso del flujo «Clip cifrado» (`index.astro:23`). El cifrado es del Sprint 7, `pending` en `content.ts` |
| ADV-0014-08 | **No verificado** | Sigue sin existir una vista de «costo restante». La nota «incluye la Fase 1 completa, aunque los Sprints 0 a 3 ya están hechos» está en el sitio y en el README. Lo decide ian |
| ADV-0014-66 | **Verificado** | El README ya no deriva los meses de «12 sprints de 1 a 2 semanas». Ahora declara la duración como supuesto: «pensada para un equipo contratado… no el ritmo de sprints». Ya no hay contradicción textual |
| ADV-0014-09 | **No verificado** | `index.astro:431` sigue diciendo «la misma exigencia de pruebas» y no hay un rubro de revisión independiente. Abierto, para ian |
| ADV-0014-10 | **Verificado** | `content.ts:157,160,161` coincide textualmente con HARDWARE.md §2: lector «Clase PN532 o lector compatible con DESFire EV3 / NTAG 424 DNA», enfriamiento «Activo» y fuente de banco «5,1 V / 5 A certificada» |
| ADV-0014-11 / -59 | **No verificado** (Stryker sí lo verifiqué localmente) | Stryker corre y da 98,63 %, por encima del 80 %. `rateValid` pasó a `parseRate` en `src/lib`. Pero el job `investor-site` de `ci.yml` nunca corrió, y tiene riesgos de configuración que pueden ponerlo en rojo (V-0014-06). Mientras no haya una corrida verde, la compuerta no está demostrada |
| ADV-0014-54 | **Verificado**, con una regresión | En RECOVERY, la puerta sin conductor abre ALERT con `unauthorized_entry`, y el corte sin conductor abre ALERT con `power_cut`. Después de `operator_confirm`, la evidencia se conserva. Pero la corrección introdujo la transición prohibida RECOVERY → SUSPICIOUS (V-0014-01) |
| ADV-0014-55 | **Verificado** | `formatMoney(1.8,"USD",4000)` = «US$0,5 mil». Ninguna fila del modelo se muestra como «US$0 mil» ni «$0 M» con tasas de 1.000 a 10.000 en pasos de 250. `copMillionsToUsdThousands` lanza RangeError con Infinity, NaN, 0 y −1. 999,4 da «US$999 mil» y 999,6 da «US$1,00 millones» |
| ADV-0014-56 | **No verificado** | Con el modelo actual, el test adaptado da 5 diferencias de ±1 M: F1 bajo 555/556, F2 bajo 347/346, F2 alto 869/868, F3 bajo 373/372 y F3 alto 856/855. La nota visible lo explica, pero el defecto sigue. Un código correcto podría pasar el test (con redondeo por mayor resto), así que el test sí aplica. Lo decide ian |
| ADV-0014-57 | **Verificado** | Probé `parseRate` con 22 entradas, incluidos los bordes 999, 1.000, 10.000 y 10.001, más «999.9», «4.012.35», «4,012.35», «1e3», «-3500», «3500.» y «,5». Todas dan lo esperado. E2E: «999.9» queda tal cual en el campo, con `aria-invalid="true"` y el mensaje. «4.012,35» y «4200.50» se aceptan. El ADV-57 original pasa |
| ADV-0014-60 | **Verificado**. ADV-61 E2E: **No aplica el test** | `site.spec.ts` espera `astro-island[ssr]` en 0 y escucha `console.error`. Pasa en los dos proyectos. El ADV-61 original repite el procedimiento anterior por su cuenta (`scrollIntoViewIfNeeded` y cuenta inmediata) y no mira el sitio: falla por construcción |
| ADV-0014-61 | **Verificado** | Con movimiento reducido, dos capturas del gabinete separadas 1,5 s son idénticas (pasan el ADV-62 original y el mío). Con movimiento, «Pausar giro» lleva la diferencia entre cuadros a 0 píxeles en unos 3 s; antes, girando, eran 5.148 por cada 0,5 s |
| ADV-0014-62 | **Verificado** | axe con `wcag2a`, `wcag2aa`, `wcag21aa` y `wcag22aa`, con todo hidratado: `[]` en escritorio y en móvil, en el ADV-60 original y en el mío. Los `.spot` tienen `aria-hidden="true"` y la lista de botones mide al menos 44 px |
| ADV-0014-63 | **Verificado** | Con `--disable-webgl --disable-3d-apis`: 0 `pageerror`, 8 botones de capas y el respaldo de texto visible, en escritorio y móvil |
| ADV-0014-64 | **No verificado** (parcial) | El E2E con las cabeceras reales existe y pasa. Mi versión, que además usa las islas, da 0 violaciones. Pero la CSP servida sigue teniendo `script-src 'self' 'unsafe-inline'` y la tipografía sigue viniendo de fonts.googleapis.com / fonts.gstatic.com. Lo decide ian |
| ADV-0014-65 | **Verificado** | La región `aria-live` (`data-testid="announce"`) contiene «Alerta. R-005 …» y el texto del pánico. En la lista de capas, el foco deja `aria-pressed="false"` y `data-highlight="true"`, y Enter alterna `aria-pressed` entre true y false |

## Hallazgos nuevos

### V-0014-01: la corrección de ADV-0014-54 introduce la transición prohibida RECOVERY → SUSPICIOUS

- Severidad: **Media**.
- Veredicto: CONFIRMADO.
- Ubicación: `src/lib/guardian-sim.ts`, `case "operator_confirm"`, rama `state.evidence.length > 0`, que devuelve `security: "SUSPICIOUS"` con la regla «R-008 y R-003: cierre con evidencia nueva vigente».
- Reproducción:
  - Unitario: `run(["driver_authenticated","panic_pressed","operator_close","power_main_lost"])` deja RECOVERY. Después, `operator_confirm` lleva a **SUSPICIOUS**.
  - La propiedad sobre todas las transiciones alcanzables encuentra 12 caminos con «PROHIBIDA RECOVERY->SUSPICIOUS por operator_confirm».
  - E2E en escritorio y móvil: Autenticar conductor, Presionar pánico, Cerrar incidente, Cortar energía y Confirmar cierre. Se esperaba `data-value="NORMAL"` y se recibe `"SUSPICIOUS"`.
- Contraste con la documentación:
  - `rules.py` `_ALLOWED` no tiene `(RECOVERY, SUSPICIOUS)`: «los que no están arriba son prohibidos».
  - R-008 (SPRINT-03-PLAN §4.4): «el incidente pasa a `closed`; si todos están cerrados, → `NORMAL`».
  - `reducer.py` `_close` aplica R-008 y pasa directo a NORMAL sin mirar la evidencia vigente.
  - R-003 solo dispara «desde `NORMAL`», al llegar una evidencia. No dispara en un cierre.
- Impacto: la demostración, presentada como «versión simplificada de las reglas v1», enseña una transición que el sistema real prohíbe, y la etiqueta con dos reglas que no la permiten. Es el mismo tipo de defecto que ADV-0014-03: una transición fuera de la tabla.
- Lo que propongo: que `operator_confirm` en RECOVERY lleve siempre a NORMAL (R-008). Si se quiere mostrar la evidencia que sigue vigente, que sea en el texto y sin cambiar la seguridad. Agregar a los tests del sitio la propiedad «toda transición alcanzable está en `_ALLOWED` y cita una regla que la permite».

### V-0014-02: el sitio dice que los componentes sin precio están «marcados como supuesto», pero el kit aparece como si todo tuviera fuente

- Severidad: Baja.
- Veredicto: CONFIRMADO.
- Ubicación:
  - `index.astro`, §Supuestos: «Los componentes sin precio consultado están marcados como supuesto».
  - `CostExplorer.tsx`: la fila de un extra muestra `<Refs>` si `sources.length > 0`.
  - `costs.ts`: `BENCH_KIT`, las filas «Tres kits…» y «Equipos automotrices…».
- Reproducción:
  - `grep -n "BENCH_KIT\|AUTOMOTIVE" src/components src/pages` no devuelve nada: el sitio no muestra el detalle del kit.
  - La fila del kit muestra «BOM candidata con precios de lista, puesta en Colombia [12][16][14]», sin ninguna marca de supuesto.
  - En `BENCH_KIT`, 7 de los 10 componentes no tienen fuente: el 31 % del costo bajo y el 46 % del alto. El factor de importación de 1,15 a 1,35 también es supuesto.
- Impacto: el visitante lee como precios de lista consultados una parte importante del costo, que en realidad es supuesto. Es el residuo de ADV-0014-05.

### V-0014-03: el techo de las tarifas no coincide con lo que el sitio dice ni con su propia fuente de contraste

- Severidad: Baja.
- Veredicto: CONFIRMADO, por aritmética y por cita.
- Ubicación: `index.astro` §Supuestos; `costs.ts` (`NEARSHORE_SENIOR_USD_PER_HOUR = {40, 90}` y la base del perfil `arch`).
- Reproducción:
  - El sitio dice: «El techo coincide con las tarifas nearshore publicadas para sénior en Colombia, USD 40 a 70 por hora».
  - Con 160 h al mes y 3.500 COP/USD, la tarifa alta da: arquitectura USD 86,9 por hora, seguridad 73,8, software sénior y gerencia 65,1.
  - La constante del código es 40 a 90, no 40 a 70.
  - El perfil `arch` dice «contrastado con la tarifa nearshore de arquitecto», y esa fuente (DX Clouditive, que consulté) da «Líder / Arquitecto 55-60». El techo del modelo queda un 45 % por encima.
- Impacto: un supuesto publicado que el propio modelo no cumple.

### V-0014-04: tres fuentes no dicen exactamente lo que el código afirma

- Severidad: Baja.
- Veredicto: CONFIRMADO para (a) y (b), PLAUSIBLE para (c).
- Consulté 21 de las 22 fuentes el 24 de noviembre de 2026. Coinciden: alegra (COP 1.750.905; +58 %), TRM 3.505,92, CanaKit USD 175, Didácticas COP 809.200, Adafruit USD 38,50, Platinum USD 68,99, Waveshare USD 111,99, RobotShop USD 117,67, DragonJAR USD 2.000 a 20.000, TI Rescue «desde $5.000.000 COP + IVA», Integratr EUR 1.250 a 2.500 por 2 o 3 días, Com-Power «$3000 to $8000», 4Geeks COP 9,6 M, beBee COP 29,1 a 46,3 M, Computrabajo COP 2.430.044, DX 45-50 y 55-60, Sourcefit 40-70 y Kore 50-90.
- Las discrepancias:
  - (a) **Levels.fyi sénior Colombia.** La página dice «COP 17,291,735» al mes (compensación total). `SOURCES` dice «≈ COP 17,0 M».
  - (b) **dcdc-amazon.** La página lista convertidores *buck* de consumo de USD 7,99 a 15,99. En el modelo respaldan «DC-DC automotriz con protección contra transitorios», con un alto de USD 100. La fuente no sostiene la protección automotriz (load dump).
  - (c) **pi5-colombia.** Es un precio de venta al público en Colombia (COP 809.200; la página no dice si incluye IVA). Se usa como cota alta en USD y además se multiplica por el factor de importación de hasta 1,35. Si ya incluye importación e IVA, el costo se cuenta dos veces y contradice «Todo antes de IVA».
- No pude verificar: Indeed (pide iniciar sesión) ni Levels.fyi embebidos LATAM (la página devolvió «kr 282,740», en otra moneda).

### V-0014-05: la escena del inicio se anima sin control de pausa, y sus sensores siguen pulsando con movimiento reducido

- Severidad: Baja.
- Veredicto: CONFIRMADO. Es **anterior a las correcciones**, no lo introdujeron.
- Ubicación: `src/components/HeroScene.tsx`. `SensorNode` escala en `useFrame` sin mirar `moving`, y `HeroScene` no tiene control de pausa. README: «Respetan `prefers-reduced-motion`».
- Reproducción:
  - Sin movimiento reducido, la animación no para y `section.hero` no tiene ningún botón de pausa. Mi E2E falla en escritorio y móvil.
  - Con movimiento reducido, todavía cambian 72 píxeles cada 0,4 s después de 5 s. Son los 6 sensores que pulsan.
- Impacto: WCAG 2.2.2 (nivel A). El `aria-hidden` no exime el contenido en movimiento. El README afirma más de lo que se cumple. Es menor, porque la animación es pequeña y decorativa.

### V-0014-06: el job `investor-site` de CI depende del Node que traiga el runner y nunca corrió

- Severidad: Baja.
- Veredicto: PLAUSIBLE.
- Ubicación: `.github/workflows/ci.yml`, job `investor-site`.
- Reproducción:
  - El job no tiene `setup-node` ni fija la versión de Node: depende del Node del runner, sea `ubuntu-latest` o `vars.CI_RUNNER`.
  - `astro@7.4.7` exige `"node": ">=22.23.4"`, y `vitest` exige `^22.12.0 || ^24.0.0 || >=26.0.0`.
  - `corepack` ya no viene en Node 25 o superior.
  - `playwright install chromium` corre sin `--with-deps`.
  - Es el primer job de Node del workflow: los demás usan `uv`.
- Impacto: el job puede quedar en rojo por el entorno y no por el código. Además, el job de carga ahora lo espera (`needs`). Falla en voz alta, no en silencio, pero hoy G08 y el E2E del sitio no están demostrados en CI.

## Observaciones sin severidad

- Cuando dos acciones seguidas producen exactamente el mismo texto, la región viva no lo vuelve a anunciar (por ejemplo, «Perder celular» dos veces). El registro visual sí agrega la entrada.
- Varias simplificaciones están declaradas en la cabecera de `guardian-sim.ts` («ni varios incidentes a la vez»):
  - Un pánico sobre una ALERT `power_cut` reemplaza el incidente por `panic`.
  - Una puerta sin conductor dentro de un incidente de pánico se suma como evidencia en lugar de abrir otro incidente.
  - Las dos difieren del reducer real (`_open_or_update` abre uno por clase). No las cuento como hallazgo porque están declaradas.
- Stryker no muta `src/components`: la lógica que queda en `CostExplorer` (`pct` y la condición de `Refs`) no la cubre la mutación. Las instantáneas del texto matan muchos mutantes de cadenas; eso es válido, pero infla un poco la puntuación.

## Riesgos que quedan

- V-0014-01 está abierto y es el único que contradice una regla del dominio.
- Son decisiones de ian: ADV-0014-08, -09, -56 y -64.
- Siguen parciales, con texto o datos por corregir: ADV-0014-05 y -07.
- El job de CI está sin una corrida real (ADV-0014-11/-59, V-0014-06).
