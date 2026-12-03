# Verificador 7 de PR-0014: hallazgos ADV-0014-110 a -115 del adversario 5

**Commit:** `57319d7` de la rama `claude/project-thread-isg1np`, revisado en un worktree aislado y en detached HEAD. **Fecha:** 24 de noviembre de 2026.
**Rol:** verificador independiente. No escribí ni el código ni los hallazgos.

## Resumen

| ID | Veredicto | Residuo |
|---|---|---|
| ADV-0014-110 | **VERIFICADO** | Observación V7-02 sobre el test |
| ADV-0014-111 | **VERIFICADO** | — |
| ADV-0014-112 | **VERIFICADO** (requisito reformulado, ver abajo) | Observación V7-03 |
| ADV-0014-113 | **VERIFICADO** | — |
| ADV-0014-114 | **VERIFICADO** | Observación V7-04 (cifra de cobertura) |
| ADV-0014-115 | **VERIFICADO** en el comportamiento | **V7-01:** no tiene test de regresión |

## Entorno y cómo corrí todo

- `pnpm install --frozen-lockfile --offline` y `npx astro build` en `apps/investor-site`.
- Copié el `dist/` original al scratchpad y lo serví con `headers-server.mjs` en el **4391**. Los mutantes los construí con `astro build --outDir <scratchpad>/mut/dist` y los serví en el **4392**.
- **Tests copiados al scratchpad y direcciones reemplazadas:**
  - En `tests/e2e/*.ts` cambié `localhost:4321` y `localhost:4322` por `localhost:4391`. El servidor del 4391 ya aplica las cabeceras de `vercel.json`, así que los tests de CSP y de descargas sí corrieron.
  - En los tests originales de `docs/revisiones/PR-0014/adv5/` cambié `localhost:4381` por `localhost:4391`.
  - Para los mutantes usé otra copia, con 4392.
- `playwright.config` propio, sin webServer, con 3 workers y los proyectos escritorio (Desktop Chrome) y móvil (Pixel 7).
- No usé los puertos 4321, 4322, 4381, 4610, 4620 ni 4631. Solo detuve los dos servidores que inicié yo. El servidor del 4391 lo cortó una vez el límite de tiempo de segundo plano en mitad de una corrida: la rehíce entera con el servidor reiniciado.
- **No cambié código de producción.** Cada mutante se aplicaba, se construía y se restauraba con `git checkout --` en el mismo script. Después de cada uno, `git status --porcelain -- src` dio `''`, y al final el worktree quedó limpio.
- **Carga de la máquina:** 4 núcleos, carga media de 7 a 8 durante las corridas.

## Corridas generales

| Comando | Resultado real |
|---|---|
| Tests originales del adversario (`adv5/*.spec.ts`) contra `57319d7` | 16 pasan, 2 omitidos y 4 fallan. Los 4 son ADV-0014-112 (18 y 20 px, en los dos proyectos); se explica en ese hallazgo |
| Suite E2E completa del commit (`tests/e2e/`, con los tests del 4322 redirigidos) | **150 pasan, 6 omitidos, 0 fallan** (156 tests, 3,5 min) |
| `pnpm test` (con cobertura) | 160 de 160 pasan. Sentencias al 100 % (243/243) y ramas al 100 % (138/138) |
| `pnpm check` | 0 errores, 0 advertencias, 2 sugerencias |

---

## ADV-0014-110: VERIFICADO

**Qué cambió:** el HTML del servidor trae la misma estructura del gabinete (`AssemblyShell.astro`) como `slot="fallback"` de la isla `client:only`. El CSS de `.asm` pasó a `global.css`, así que lo usan las dos versiones.

**Test original del adversario:** a 1120, 1080, 480 y 280 px pasa en escritorio y en móvil (8 de 8).

**Sonda propia** (`<scratchpad>/vt/probe-slot.mjs`):
- Retrasa 1,5 s el JS del gabinete y mide el alto de `.asm-slot` antes de hidratar (comprobé que todavía no hay `canvas`) y después de que aparece el lienzo.
- También mide la posición de `.install`, que está justo debajo, y el hueco entre `.asm-slot` y `.asm`.
- Escritorio, de 280 a 1920 px en pasos de 8 (206 anchos): **salto máximo 0 px, hueco máximo 0 px, desplazamiento de `.install` máximo 0 px.** Ninguna muestra midió con el lienzo ya montado.
- Pixel 7, de 280 a 1000 px en pasos de 40 (19 anchos): todo en 0.
- Antes de la corrección, el adversario midió hasta +65,7 px y −66,6 px.

**Los mutantes los detectan:**
- **M3** (`min-height: 3000px` en la isla): fallan 18 tests (`y5000.spec.ts` a 9 anchos × 2 proyectos) y los 2 de `adv5-nowebgl`.
- **M3b** (se quita el `slot="fallback"`, vuelve la isla sola): fallan 27 tests.

**Tests que cambiaron:**
- El test viejo del autor, que solo comparaba el slot consigo mismo, se reemplazó por uno más fuerte: 9 anchos y las dos condiciones (sin salto y sin hueco).
- En `robustness.spec.ts` solo se agregó una espera al lienzo antes de tomar el escenario. Las aserciones no cambiaron.

## ADV-0014-111: VERIFICADO

**Qué cambió:** el script de la cabecera pone `html[data-index]`, y para el caso sin script hay una regla en `<noscript>` (`.topbar { height: auto }`, fila con desplazamiento horizontal).

**Test original del adversario:** pasa en escritorio y en móvil.

**Sonda propia sin JS** (`probe-nav.mjs noscript`), a 280, 320, 375, 412, 600, 768, 1024, 1200, 1279, 1280, 1440, 1600 y 1700 px, con la letra del navegador en 16 y en 20 px (`Page.setFontSizes` por CDP):
- En ningún caso el borde inferior de `.dock` pasa del inicio de `main`.
- No hay scroll horizontal de la página.
- Por ejemplo: a 16 px y por debajo de 1280 px, `dock` 111,0 y `main` 117,0. A 1280 px o más, 67,59 y 67,59. A 20 px, por debajo de 1600, 125,3 y 131,3; a 1600 o más, 82 y 82.

**El mutante lo detecta:** M9 quita `height:auto` del `<noscript>` y el test adoptado falla en los 2 proyectos.

## ADV-0014-112: VERIFICADO, con el requisito reformulado

**Qué cambió:** el corte pasa a `79.99em`, en la cabecera y en el módulo. Además, `decideMode` mide `nav.scrollWidth > clientWidth + 1` y vuelve a decidir con un `ResizeObserver` y con `fonts.ready`.

**Por qué el test original sigue fallando:** a 1280 px con 18 y 20 px, la página pasa al índice, y ahí los enlaces cerrados están ocultos e inertes. El test original exige pulsarlos en la barra de escritorio, así que sigue rojo (4 fallos, los 13 capítulos «inalcanzables»).
- La propia corrección propuesta por el adversario incluía «pasar al índice cuando `nav.scrollWidth > nav.clientWidth`», así que el rojo es la consecuencia esperada de la corrección y no un defecto.
- El autor no lo adoptó y lo dejó en `adv5/`. Lo declara en la tabla y en el comentario de `tests/e2e/adv5.spec.ts`.
- **Para ian:** el test original queda rojo a propósito contra el código corregido.

**Comprobé el impacto real:** que cada capítulo se alcance (en la barra, o abriendo el índice) y que ninguno quede tapado.
- **Barrido** (`probe-nav.mjs fonts`): letra de 16, 18, 20 y 24 px; anchos de 1280, 1360, 1440, 1520, 1600, 1680, 1760, 1920 y 2200. Lo hice de dos maneras: con `html{font-size}`, como el adversario, y con el **ajuste real de letra del navegador** por CDP (`Page.setFontSizes`).
  - En los 72 casos: **0 capítulos inalcanzables** (comprobado con `elementFromPoint` sobre el centro de cada enlace, que también detecta lo que tapa la pausa).
  - Con CDP, `matchMedia("(max-width: 79.99em)")` sí sigue la letra real: a 20 px y 1520 px da `em: true`.
- **Con la fuente propia bloqueada** (letra de respaldo), a 1280, 1360 y 1440 px con 16, 18 y 20 px: 0 inalcanzables. A 1280 px con 16 px pasa al índice por medida (el adversario medía 52 px de desborde en ese caso).
- **Cambios en caliente:**
  - De 1700 px con 20 px de letra, a 1400 px: pasa al índice. Al abrirlo, 0 inalcanzables y `main` queda inerte.
  - Luego, con el índice abierto, a 1900 px: el índice se cierra solo, `main` y `nav` dejan de estar inertes y se quita el `overflow` hidden.
  - 0 errores de página o de consola.

**Los mutantes:**
- **M8** (`index = false`, sin la medida): fallan 6 tests de `nav.spec.ts` (18, 20 y 24 px × 2 proyectos).
- **M11** (cortes vuelven a `1279px`): **sobrevive** a todo, pero en Chromium es casi equivalente, porque la medida lo compensa. Ver V7-03.

## ADV-0014-113: VERIFICADO

Apliqué uno por uno los mutantes del informe y corrí `nav`, `y5000`, `adv5`, `adv5-nowebgl` y `adv5-axe-open` contra cada build mutada. **Todos mueren.**

| Mutante | Tests que fallan |
|---|---|
| M1: `outside()` solo devuelve `"main"` | 2: el control -113 adoptado y `nav.spec` del índice con Esc (móvil) |
| M2: sin los oyentes `pointerenter` y `focus` de la lente | 1: el control -114 adoptado (escritorio) |
| M3: reserva de 3000 px | 20 |
| M4: `::before { display: none }` | 2: la numeración en `y5000` |
| M5: sin `toggleAttribute("data-nav-open")` | 1: `nav.spec`, el índice con Esc (`overflow`) |
| M6: sin `toggleAttribute("data-compact")` | 1: `nav.spec`, elegir capítulo (opacidad de la lectura) |
| M7: sin el `--p` de la barra | 2: el anillo y la línea de avance |

- El octavo mutante del informe no está descrito, así que no pude reproducirlo.
- Los tres controles del adversario se adoptaron sin cambiar las aserciones; lo comprobé con `diff`. En `adv5.spec.ts` solo cambió el puerto (4381 → 4321) y se quitaron los dos tests de ADV-0014-112, por la razón de arriba. `adv5-nowebgl` y `axe-open` son idénticos salvo una línea de comentario.
- En `nav.spec.ts`, el test del nombre accesible ahora abre el índice en móvil antes de comprobarlo, y sigue exigiendo el mismo nombre («Presupuesto global»).
- No encontré ningún test debilitado, saltado ni con un umbral más bajo.

## ADV-0014-114: VERIFICADO

`PR-0014.md` registra ahora:
- La sección «Rediseño "año 5000"», con `95ccc55`, `e9fbf49`, `nav.spec.ts` y `y5000.spec.ts`.
- La tabla del adversario 5.
- La corrida del autor: «149 pasan, 6 omitidos y 1 falló una vez».

Mi corrida da 156 tests: 150 pasan y 6 se omiten, lo que coincide con su total. Ver V7-04 sobre la cifra de cobertura.

## ADV-0014-115: VERIFICADO en el comportamiento, sin test de regresión

**Qué cambió:** `--bar-h: calc(3.6rem + max(10px, env(safe-area-inset-top)))` en `:root`. La usan `.topbar` (que pasa a `border-box`), `.hero` y `scroll-padding-top`.

**Medido** (`probe-nav.mjs bar`):

| Viewport | `.topbar` | Inicio de `main` | Fin de `.hero` |
|---|---|---|---|
| 1280×800 | 67,59 px (3,6 rem + 10 px = 67,6) | 67,59 | 799,98 (viewport 800) |
| 412×860 | 67,59 px | 67,59 | 859,98 (viewport 860) |
| 1440×900 | 67,59 px | 67,59 | 899,98 (viewport 900) |

- Ya no asoman los 8 px del capítulo siguiente.
- `scroll-padding-top` es 83,6 px.
- Al bajar, la barra sigue en 67,59 px con `data-compact`.

**Residuo V7-01 (Baja):** el mutante M10 vuelve a poner `.hero { min-height: calc(100svh - 4.75rem) }`, y **sobrevive a la suite E2E completa (150 pasan, 6 omitidos)**. La corrección no tiene test que la vigile. Va contra la regla de METODOLOGIA de que todo tenga test. El autor no afirmó haber puesto uno. No reabro el hallazgo, porque el defecto está corregido, pero hace falta un E2E que compare el fin de `.hero` con `innerHeight` y el alto de `.topbar` con el inicio de `main`.

---

## Observaciones del verificador 7 (sin reabrir hallazgos)

- **V7-01 (Baja):** ADV-0014-115 no tiene test de regresión (detalle arriba).
- **V7-02 (Info):** el test nuevo de `y5000.spec.ts` (ADV-0014-110) puede pasar sin probar nada.
  - Mide el alto «antes» después de `document.fonts.ready`, sin comprobar que la isla todavía no hidrató. Bajo carga, si las fuentes tardan más que el retraso de 1,5 s, compara el gabinete hidratado consigo mismo.
  - Lo vi pasar: con M3b (sin marcador), el caso de 1080 px en escritorio pasó (los otros 17 fallaron).
  - Además, tiene una línea `expect(...).toBeAttached(...).catch(() => undefined)` que no aporta nada.
  - Sugerencia: afirmar `canvas` con conteo 0 en el momento de medir «antes».
  - De paso: el test -110 adoptado del adversario mira `.asm`, que ahora existe desde el HTML. Ya no espera la hidratación, y por sí solo no detecta M3. Lo cubre el test del autor.
- **V7-03 (Info):** M11 (cortes de vuelta a `1279px`) sobrevive. En Chromium la medida del módulo lo compensa, así que el corte en `em` solo evita el primer pintado con la barra equivocada antes de que corra el módulo. Ningún test cubre ese pintado previo. Con letra de 24 px y 1280 px, el índice abierto tiene 13 px de desborde horizontal; no deja capítulos fuera.
- **V7-04 (Info):** la cobertura que mido es 243/243 sentencias; `PR-0014.md` dice 242/242. Las dos están al 100 %.
- **V7-05 (Info):** sin JS, el marcador del servidor muestra la lista de capas como `<button aria-pressed="false">`, que no hacen nada. Un lector de pantalla los anuncia como botones de alternancia inertes. Bastaría con texto o con `<li>` sin botón en el marcador; habría que comprobar que no cambia el alto.
- **No probado:** Safari, Firefox y lectores de pantalla reales. Solo hay Chromium.

## Archivos de esta verificación

Están en el scratchpad y no forman parte del repo:
- `/tmp/claude-0/-home-claude/b52f9693-c0ed-52da-9b2e-622ab1f49cd8/scratchpad/vt/probe-slot.mjs`
- `/tmp/claude-0/-home-claude/b52f9693-c0ed-52da-9b2e-622ab1f49cd8/scratchpad/vt/probe-nav.mjs`
- `/tmp/claude-0/-home-claude/b52f9693-c0ed-52da-9b2e-622ab1f49cd8/scratchpad/vt/probe-nav2.mjs`
- `/tmp/claude-0/-home-claude/b52f9693-c0ed-52da-9b2e-622ab1f49cd8/scratchpad/vt/pw.config.ts`
- `/tmp/claude-0/-home-claude/b52f9693-c0ed-52da-9b2e-622ab1f49cd8/scratchpad/mutate.py`
- `/tmp/claude-0/-home-claude/b52f9693-c0ed-52da-9b2e-622ab1f49cd8/scratchpad/runmut.sh`
- Registros: `.../scratchpad/mut-a.log`, `mut-b.log`, `mut-c.log`, `vt/full1.log` y `vtm/m10.log`
