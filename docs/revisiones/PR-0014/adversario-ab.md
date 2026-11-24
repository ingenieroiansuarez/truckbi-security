# Revisión adversarial PR-0014, enfoques A y B (más seguridad web y accesibilidad)

- Rama / commit revisado: `claude/project-thread-isg1np`, `a17029e`. Durante la revisión apareció encima `fcef717` (README del sitio y `docs/README.md`); también se revisó.
- Zona: `apps/investor-site` completo, `pnpm-workspace.yaml` y `pnpm-lock.yaml`.
- Contexto leído: CLAUDE.md, METODOLOGIA §5 y §9, PRUEBAS_ADVERSARIALES §4–6, MVP_Y_FASES, ADR-0006, ADR-0010, ADR-0016, SPRINT-03-PLAN §4 (tabla R-001…R-043), QUALITY_GATES, `.github/workflows/ci.yml`, y `packages/domain/src/guardian_domain/{rules,reducer}.py` para ver qué hace de verdad el reducer v1.
- No se modificó código de producción. Los tests se copiaron un momento a `apps/investor-site/tests/{unit,e2e}/`, se corrieron y se borraron. `git status` quedó limpio en `apps/`. Los mutantes manuales se aplicaron y revirtieron, y se comprobó con `diff` que no quedaron cambios.

## Comandos base (resultados reales)

| Comando | Resultado |
|---|---|
| `cd apps/investor-site && pnpm test` | 57 de 57 pasan; v8 100 % en líneas, ramas, funciones y sentencias, **solo sobre `src/lib` y `src/data`** |
| `pnpm build` | OK, 1 página |
| `pnpm check` | 0 errores, 0 advertencias, 0 sugerencias |
| `PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers pnpm exec playwright test --trace off` | 16 de 16 pasan (escritorio y móvil) |
| Tests adversariales unitarios (`tests/unit/adv-0014-ab.test.ts`) | **11 fallan, 1 pasa** |
| Tests adversariales E2E (`tests/e2e/adv-0014-ab*.spec.ts`, escritorio) | **5 fallan, 1 pasa** (CSP) |

---

### ADV-0014-51: un evento de señal sube la seguridad, al revés de lo que dice la etiqueta de la regla que muestra el propio sitio (INV-02 / ADR-0016 d3)

- Severidad: Alta
- Enfoque: A (y B)
- Veredicto: CONFIRMADO
- Ubicación: `apps/investor-site/src/lib/guardian-sim.ts`, `escalate` (`if (connectivity(state) === "ONLINE") return state;`) y `signalChange`. Test que fija el comportamiento: `tests/unit/guardian-sim.test.ts`, "la evidencia previa sube la seguridad cuando luego cae la señal".
- Reproducción: `step(step(INITIAL_STATE,"power_main_lost").state, "gnss_lost")` deja `security: "SUSPICIOUS"` (antes estaba en `NORMAL`). En la misma entrada del registro, `rule` dice `"Pérdida de señal solo cambia la conectividad (INV-02)"` y `outcome` dice `"Conectividad DEGRADED. Con evidencia independiente ya registrada, la seguridad pasa a SUSPICIOUS."` Los tests adversariales `ADV-0014-51 power_main_lost y luego gnss_lost` (Expected "NORMAL", Received "SUSPICIOUS") y `la etiqueta de la regla no contradice el resultado` fallan. Contradicción con la documentación:
  - ADR-0016, decisión 3: "**La evidencia es la misma con o sin pérdida de señal.** […] La señal no entra nunca a la lista, así INV-02 se cumple por construcción y no por una excepción en la regla."
  - SPRINT-03-PLAN §4, paso 1: "Un evento de señal (`connectivity.*`) no mueve `t` ni aplica vencimientos […]: pasa directo al paso 3." El reducer real (`reducer.py:435`, R-003) sube a SUSPICIOUS con la evidencia, no con la señal.
  - Base del modelo de la demostración: la señal funciona como *amplificador* de la evidencia. Es justo el diseño que ADR-0016 descartó.
- Impacto: la sección "Pruebe las reglas usted mismo" se presenta como "una versión simplificada de las reglas v1 del sistema". Muestra a inversionistas que perder la señal puede elevar la seguridad, y lo etiqueta como INV-02. La propiedad exhaustiva de INV-02 en los tests solo parte de `INITIAL_STATE` con acciones de señal. Por eso no puede detectar la escalada causada por la señal desde un estado con evidencia previa. Y el test unitario citado afirma el comportamiento contrario a ADR-0016.
- Corrección propuesta: que `escalate` no dependa de la conectividad (que la evidencia escale cuando llega) y que los cuatro casos de señal devuelvan la seguridad sin cambios. Agregar una propiedad: "desde cualquier estado alcanzable (por ejemplo, búsqueda hasta 4 pasos con `ALL_ACTIONS`), una acción de señal no cambia `security`". Cambiar o eliminar el test que fija el comportamiento actual.
- Estado: Abierto

### ADV-0014-52: la demostración contradice R-005 y R-003 con señal completa

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `guardian-sim.ts`, `case "power_main_lost"` + `escalate`. Página: `src/pages/index.astro:179` ("versión simplificada de las reglas v1 del sistema").
- Reproducción: `step(INITIAL_STATE, "power_main_lost").state.security === "NORMAL"`, con el texto "Queda registrado como evidencia; la seguridad sigue en NORMAL." Los tests `ADV-0014-52 R-005…` (Expected "ALERT", Received "NORMAL") y `R-003…` fallan. Cita de SPRINT-03-PLAN §4: "| R-005 | security | `power.main_lost` desatendido | → `ALERT`; incidente `power_cut`, `high` |" y "| R-003 | security | primera evidencia independiente vigente, desde `NORMAL` | → `SUSPICIOUS` |". En `rules.py:45`: `"corte de energía principal desatendido lleva a ALERT"`.
- Impacto: el sitio muestra un sistema menos sensible que el real ante un corte de energía, que es uno de los escenarios de robo más típicos. No hay `IncidentKind` `power_cut`. El estado "dos evidencias → ALERT" de `escalate` no se puede alcanzar desde la interfaz, porque la puerta ya lleva directo a ALERT. Esa rama solo se cubre con estados construidos a mano.
- Corrección propuesta: modelar R-005 (corte desatendido → ALERT con incidente `power_cut`, y con conductor autenticado solo evidencia) y R-003 sin depender de la señal. Agregar `power_cut` a `IncidentKind`.
- Estado: Abierto

### ADV-0014-53: el operador "cierra" un SUSPICIOUS sin incidente y deja RECOVERY sin incidente (estado imposible)

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `guardian-sim.ts`, `case "operator_close"`: solo excluye `NORMAL` y `RECOVERY`, no mira `state.incident`.
- Reproducción: `run(["power_main_lost","gnss_lost","operator_close"])` termina en `{ security: "RECOVERY", incident: null }`. El test `ADV-0014-53` falla. En el reducer real, un `close` sin incidente abierto es `ActionRejected(unknown_incident)` (SPRINT-03-PLAN §4, R-007: "`close` de operador […] sobre un incidente `open`/`acknowledged`"), y SUSPICIOUS baja solo por R-006.
- Impacto: la demostración enseña un "cierre de incidente" cuando no hay ningún incidente, con el mensaje "Seguridad en RECOVERY. Falta la confirmación…". En la interfaz se ve "Incidente: Ninguno" junto a "Recuperación".
- Corrección propuesta: `operator_close` con `incident === null` debe responder "No hay incidente abierto" sin cambiar el estado. Agregar un test que verifique que `security === "RECOVERY"` implica `incident !== null`, como propiedad sobre todos los estados alcanzables.
- Estado: Abierto

### ADV-0014-54: en RECOVERY la evidencia nueva se ignora y la confirmación del operador la borra; la puerta en RECOVERY conserva el tipo "pánico"

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `guardian-sim.ts`: `escalate` excluye `RECOVERY`; `operator_confirm` hace `evidence: []`; `door_opened` usa `incident: marked.incident ?? "unauthorized_entry"`.
- Reproducción:
  - `run(["panic_pressed","operator_close","power_main_lost","operator_confirm"])` termina en `NORMAL`, `evidence: []` y `power: "BACKUP"`. El corte ocurrido durante RECOVERY desaparece. El test falla.
  - `run(["panic_pressed","operator_close","door_opened"])` termina en `ALERT` con `incident: "panic"`. El test falla (Expected "unauthorized_entry"). Cita de SPRINT-03-PLAN §4: "En `RECOVERY`, una evidencia sola reinicia el plazo y no cambia el estado; R-001, R-002, R-004 y R-005 abren un incidente nuevo."
- Impacto: la demostración contradice la regla de salida de ADR-0010 (regla 5: el plazo corre "**sin** evidencia nueva"). En RECOVERY, una puerta escala pero un corte de energía no deja rastro. Además, la interfaz muestra "Incidente: Pánico" para una alerta de entrada no autorizada.
- Corrección propuesta: en RECOVERY, que la evidencia se conserve y abra un incidente nuevo de su clase (R-002/R-005); que `operator_confirm` no borre la evidencia posterior al cierre.
- Estado: Abierto

### ADV-0014-55: el formato de moneda muestra US$0 para costos reales y acepta una tasa infinita

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `src/lib/format.ts`, `formatUsdThousands` (redondeo a miles enteros) y `copMillionsToUsdThousands` (`!(copPerUsd > 0)` deja pasar `Infinity`).
- Reproducción: `formatMoney(1.8, "USD", 4000) === "US$0 mil"`. Es la fila "Datos celulares del piloto" (escenario bajo) con la tasa **por defecto**. `formatMoney(3, "USD", 10000) === "US$0 mil"`. `copMillionsToUsdThousands(1, Infinity) === 0`, sin `RangeError`. Los tres tests `ADV-0014-55` fallan. En COP, `1.8 → "$2 M"` y `7.5 → "$8 M"` (error de hasta 28 %).
- Impacto: en la tabla de detalle aparece un costo de cero dólares para un rubro con costo. Infinity no llega desde la interfaz, que limita la tasa a 1.000–10.000, pero la función pública lo acepta.
- Corrección propuesta: usar un decimal por debajo de 10 (por ejemplo `maximumFractionDigits: 1` si `|x| < 10`) o mostrar "< US$1 mil". Usar `Number.isFinite(copPerUsd) && copPerUsd > 0`.
- Estado: Abierto

### ADV-0014-56: las filas de la tabla no suman el total de fase que se muestra

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `src/components/CostExplorer.tsx`: cada fila se redondea con `money(...)` y el total sale de `phaseTotals` sin redondear.
- Reproducción: el test `ADV-0014-56 por fase…` falla con `["F3.low: filas=420 total=419", "F3.high: filas=803 total=802"]`. El README fija "Fase 3 | $419 M | $802 M" bajo el título "calculado por el código y fijado por test", pero el único test (`costs.test.ts:76`) fija solo `total.low` y `total.high` del proyecto. Las fases, el subtotal y la contingencia del README no están fijados por ningún test.
- Impacto: un inversionista que sume la tabla obtiene un millón más que el total. Es un detalle menor, pero el README afirma algo que ningún test sostiene.
- Corrección propuesta: mostrar una nota de redondeo o redondear de forma consistente (redondeo por mayor resto). Fijar en un test cada cifra que publica el README.
- Estado: Abierto

### ADV-0014-57: la tasa de cambio editable elimina el separador decimal sin avisar

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `CostExplorer.tsx`, `onChange={(e) => setRateText(e.target.value.replace(/[^\d]/g, ""))}`.
- Reproducción (E2E `ADV-57`): con `fill("999.9")` el campo queda en `9999`, se acepta como válido (no aparece "Escriba una tasa entre 1.000 y 10.000") y todo se recalcula a 9.999 COP/USD. Con `"4200.50"` se convierte en `420050`, que es inválido y vuelve a 4.000 sin explicar por qué.
- Impacto: una tasa con decimales, habitual en las tasas oficiales (TRM 4.012,35), se multiplica por 10 o 100, o se descarta. Los límites 1.000/10.000 y la lógica `rateValid` viven en el componente, fuera de la cobertura v8. El E2E solo prueba `"0"`, así que el mutante `rate >= 1000 → rate > 0` sobrevive a toda la suite.
- Corrección propuesta: llevar el análisis de la tasa a `src/lib/format.ts` (`parseRate`), aceptar coma o punto decimal y probarlo en L1 con los bordes 999, 1000, 10000 y 10001.
- Estado: Abierto

### ADV-0014-58: el hardware cotizado en USD está fijo en COP, así que cambiar la tasa falsea su valor en dólares

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `src/data/costs.ts`, extras con nota en USD ("USD 600 a 1.000 por kit", "USD 600 a 1.200 por unidad") guardados como 7,2/12 y 12/24 millones COP, convertidos a 4.000.
- Reproducción: con la tasa en 2.000, `formatMoney(7.2,"USD",2000) = "US$4 mil"` y `formatMoney(12,"USD",2000) = "US$6 mil"`, mientras la nota de la misma fila dice 3 × USD 600–1.000 = US$1,8–3 mil. En COP, cambiar la tasa no mueve el costo del hardware importado.
- Impacto: la tasa editable solo cambia la moneda de presentación, pero la interfaz dice "Cambie la tasa para recalcular en dólares", y la columna USD contradice la nota de su propia fila.
- Corrección propuesta: guardar esos rubros en USD (`currency: "USD"`) y convertirlos con la tasa elegida en ambos modos, o aclarar que la tasa no reprecia el hardware.
- Estado: Abierto

### ADV-0014-59: mutantes que sobreviven, sin Stryker y sin job de CI para el sitio (G08)

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `apps/investor-site/package.json` (sin Stryker), `.github/workflows/ci.yml` (`grep -n "investor\|pnpm" .github/workflows/*.yml` no devuelve nada) y `vitest.config.ts` (`coverage.include` excluye `src/components/*.tsx`).
- Reproducción (mutantes manuales, aplicados uno por uno con `sed`, `npx vitest run`, y luego revertidos):
  1. `format.ts`: `Math.round` → `Math.floor` (ambos): **57/57 pasan (sobrevive)**. Las entradas de los tests (1692.4, 423.1, 1250, 4000) no distinguen entre redondear y truncar. El E2E (3500 → 483,4) tampoco.
  2. `guardian-sim.ts`: `alreadyHigh = …INCIDENT || …ALERT` → `…INCIDENT`: **57/57 pasan (sobrevive)**. Ningún test abre la puerta dos veces.
  3. `costs.ts`: `fte: reduce((acc,s)=>acc+s.fte)` → `reduce((_acc,s)=>s.fte)`: **57/57 pasan (sobrevive)**. El test usa un equipo de un solo integrante, y la interfaz muestra "equipo de N personas equivalentes" con ese valor.
  4. Matados (para que se vea que se intentó): `count>=2 → SUSPICIOUS`, `incident: marked.incident ?? … → "unauthorized_entry"`, quitar `NORMAL` de `operator_close` y borrar la evidencia en `power_restored`.
  3 de 7 sobreviven, aproximadamente un 57 % de mutantes muertos, por debajo del ≥ 80 % de G08. Ningún gate corre `pnpm test`, `check`, `build` ni `e2e` del sitio en CI. El 100 % de cobertura que muestra el PR no incluye la lógica de los componentes (`rateValid`, `effectiveRate`, `pct`, `reducer`/`runScript` de SimDemo).
- Impacto: el "100 %" del README no sostiene la regla de CLAUDE.md ("mutation testing sobre el umbral") y nada impide que se fusione una regresión del sitio.
- Corrección propuesta: agregar Stryker sobre `src/lib` y `src/data` con umbral de 80 %, un job de CI (`check`, `test`, `build`, `e2e`), y llevar la lógica pura de los componentes (tasa, reducer del modelo) a `src/lib` para que quede cubierta.
- Estado: Abierto

### ADV-0014-60: el E2E "no hay scroll horizontal ni errores de JavaScript" mide antes de que hidraten las islas

- Severidad: Media
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `tests/e2e/site.spec.ts:23-33`.
- Reproducción (E2E `ADV-61`): con la misma secuencia del test (`scrollIntoViewIfNeeded` por sección y medición inmediata), al momento de medir quedan **1 de 5 `astro-island` con `ssr`** (sin hidratar; es la isla `client:only` de Assembly3D, con un bloque de 900 KB). El test termina antes de que esa isla se monte, así que no puede ver sus errores ni el desborde que cause.
- Impacto: el test promete "sin errores de JavaScript", pero no espera la hidratación de las islas que más JavaScript tienen.
- Corrección propuesta: esperar `expect(page.locator("astro-island[ssr]")).toHaveCount(0)` antes de medir el desborde y los errores, y escuchar también `console` de tipo `error`.
- Estado: Abierto

### ADV-0014-61: Assembly3D gira siempre, también con `prefers-reduced-motion`; contradice el README y WCAG 2.2.2

- Severidad: Media
- Enfoque: A (accesibilidad)
- Veredicto: CONFIRMADO
- Ubicación: `src/components/Assembly3D.tsx:94`, `<OrbitControls … autoRotate autoRotateSpeed={0.6} />` sin consultar el movimiento reducido. README: "Escena del camión […] y gabinete explosionado en Ensamblaje […]. **Respetan `prefers-reduced-motion`**."
- Reproducción (E2E `ADV-62`, `test.use({ reducedMotion: "reduce" })`): dos capturas del `<canvas>` de `.asm-stage` tomadas con 1,5 s de diferencia son distintas (`cuadros iguales: false`). HeroScene sí respeta la preferencia; Assembly3D no. No hay control de pausa.
- Impacto: un movimiento automático de más de 5 s sin pausa falla el criterio WCAG 2.2.2 (nivel A), y el README afirma lo contrario.
- Corrección propuesta: reutilizar `usePrefersReducedMotion` y pasar `autoRotate={!reduced}`. Agregar un botón de pausa. Agregar el E2E de movimiento reducido.
- Estado: Abierto

### ADV-0014-62: axe excluye WCAG 2.2 y corre antes de montar las islas `client:only`; con hidratación completa aparece `target-size`

- Severidad: Baja
- Enfoque: B (accesibilidad)
- Veredicto: CONFIRMADO
- Ubicación: `tests/e2e/site.spec.ts:87-91` (tags `wcag2a`, `wcag2aa`, `wcag21aa`; analiza justo después de `goto`). Puntos `.spot` de `src/pages/index.astro:343`.
- Reproducción (E2E `ADV-60`, todas las islas hidratadas y `wcag22aa`): `serious target-size` sobre `button[aria-label="Sensores de puerta"]` en escritorio ("smallest space is 28.9px by 18.9px"). En móvil, además, sobre "Botón de pánico discreto" (26,6 × 9,1 px) y "Lector NFC y PIN" (17,2 × 28 px): los puntos se tapan entre sí.
- Impacto: en el Pixel 7, los puntos de instalación se superponen y cuesta tocarlos. El test de axe nunca ve las islas `client:only` (Assembly3D y HeroScene).
- Corrección propuesta: agregar `wcag22aa`, hidratar todo antes de llamar a `analyze()` y separar los puntos en pantallas angostas (o mostrar una lista en vez de puntos).
- Estado: Abierto

### ADV-0014-63: sin WebGL, la isla de Ensamblaje se cae entera, incluida la lista de capas, que es contenido de texto

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `src/components/Assembly3D.tsx` y `HeroScene.tsx`, sin `ErrorBoundary` ni detección de WebGL.
- Reproducción (E2E `ADV-63`, `launchOptions.args: ["--disable-3d-apis","--disable-webgl"]`): `pageerror` dos veces "THREE.WebGLRenderer: Error creating WebGL context." y `#ensamblaje .asm-list button` cuenta **0**. La lista con nombre y detalle de cada capa del gabinete desaparece junto con el canvas.
- Impacto: en equipos con WebGL desactivado (políticas corporativas, GPU en lista negra, algunos lectores de pantalla en máquinas virtuales), el visitante pierde contenido informativo, no solo la decoración.
- Corrección propuesta: envolver el `<Canvas>` en un `ErrorBoundary` con respaldo estático y renderizar la lista `asm-list` fuera de la parte que depende de WebGL.
- Estado: Abierto

### ADV-0014-64: ningún test verifica las cabeceras de `vercel.json`; CSP con `'unsafe-inline'` en `script-src`

- Severidad: Baja
- Enfoque: B (seguridad web)
- Veredicto: CONFIRMADO (falta de verificación). Hoy la CSP no se rompe.
- Ubicación: `vercel.json`; `playwright.config.ts` usa `astro preview`, que no aplica `vercel.json`.
- Reproducción: con un servidor propio (`/tmp/claude-0/adv-0014-ab/csp-server.mjs`) que sirve `dist/` con las cabeceras de `vercel.json`, el E2E `ADV-58` hidrata todas las islas y escucha `securitypolicyviolation`. Resultado: **0 violaciones y 0 errores de consola**. La CSP es compatible con lo que carga el HTML (3 `<script>` en línea + 1 `type="module"`, fuentes de Google y bloques en `/_astro`; sin `eval`, `new Function`, workers ni `blob:` en los bloques). Pero ese resultado no lo sostiene ningún test del PR: un cambio futuro que, por ejemplo, cargue un HDR de drei desde un CDN se rompería en producción sin que el E2E lo note. `script-src 'unsafe-inline'` anula la protección contra XSS de la CSP. Hoy no hay ningún punto de inyección, porque el contenido es estático y React escapa, pero se podría usar hashes. Google Fonts envía la IP de cada visitante a Google (sin consentimiento; Ley 1581 está en U-06). `preload` en un subdominio de `vercel.app` no tiene efecto.
- Corrección propuesta: un E2E con las cabeceras reales (servidor de prueba que lea `vercel.json`, o `vercel dev`) que falle ante cualquier `securitypolicyviolation`. Hashes CSP para los scripts en línea. Fuente servida desde el propio sitio.
- Estado: Abierto

### ADV-0014-65: la explicación de cada decisión no se anuncia a lectores de pantalla; `aria-pressed` del gabinete sigue al hover

- Severidad: Baja
- Enfoque: A (accesibilidad)
- Veredicto: CONFIRMADO (por lectura del código)
- Ubicación: `SimDemo.tsx`: `aria-live="polite"` está en `.sim-state`, que relee la escalera, las dimensiones y el estado completos en cada clic, mientras que `.sim-log` ("Qué decidió Guardian y por qué") no es región viva. `Assembly3D.tsx:114-120`: `aria-pressed={focus === i}` con `onFocus → setFocus(i)` y `onClick → setFocus(focus===i ? null : i)`.
- Reproducción: con teclado, Tab sobre una capa la deja con `aria-pressed="true"` sin pulsarla. Al pulsar Enter queda en `false`, al revés de lo que el usuario espera. En la demostración, el lector de pantalla anuncia todos los estados pero no la regla que causó el cambio, que es el objetivo de la sección.
- Corrección propuesta: `aria-live="polite"` solo sobre la línea de estado y la primera entrada del registro. Separar el resaltado por hover del estado presionado.
- Estado: Abierto

### ADV-0014-66: la duración de Fase 1 no se sigue del supuesto que la justifica

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO (contradicción documental)
- Ubicación: `apps/investor-site/README.md` §Supuestos y `costs.ts` (`months: [5, 6]`).
- Reproducción: el README dice "Fase 1, 5 a 6 meses (12 sprints de 1 a 2 semanas)". 12 × 1–2 semanas son 12–24 semanas, unos 2,8 a 5,5 meses. El mínimo del modelo (5 meses) está casi en el máximo que permite su propio supuesto, y el máximo (6) lo supera. ROADMAP §principios: "Las duraciones se recalibran con la velocidad medida al cerrar los Sprints 2 y 4", y los Sprints 0 a 3 se cerraron entre el 13 y el 18 de noviembre.
- Impacto: el costo de Fase 1 (la mayor parte del total) tiene una duración que no justifica su propia nota.
- Corrección propuesta: explicar por qué la duración supera 12 sprints (por ejemplo, con un factor de empresa externa o un equipo distinto) o ajustar el rango.
- Estado: Abierto

---

## Tests adversariales (contenido literal)

### `tests/unit/adv-0014-ab.test.ts` (copia en `/tmp/claude-0/adv-0014-ab/adv-0014-ab.test.ts`)

Comando: `cp /tmp/claude-0/adv-0014-ab/adv-0014-ab.test.ts apps/investor-site/tests/unit/ && cd apps/investor-site && npx vitest run tests/unit/adv-0014-ab.test.ts`. Resultado: 11 fallan, 1 pasa (la segunda parte de ADV-56, suma de fases = subtotal redondeado).

```ts
import { describe, expect, it } from "vitest";
import { INITIAL_STATE, step, type SimAction, type SimState } from "../../src/lib/guardian-sim";
import { PHASES, PROFILES, findProfile, phaseTotals, projectTotals } from "../../src/data/costs";
import { copMillionsToUsdThousands, formatMoney } from "../../src/lib/format";

const run = (a: readonly SimAction[], s: SimState = INITIAL_STATE) => a.reduce((x, y) => step(x, y).state, s);
const SIGNAL: readonly SimAction[] = ["cellular_lost", "cellular_restored", "gnss_lost", "gnss_restored"];

describe("ADV-0014-51: un evento de señal nunca cambia la seguridad (ADR-0016 decisión 3, INV-02 por construcción)", () => {
  it("power_main_lost y luego gnss_lost", () => {
    const before = run(["power_main_lost"]);
    const r = step(before, "gnss_lost");
    expect(r.state.security).toBe(before.security); // falla: NORMAL -> SUSPICIOUS
  });
  it("la etiqueta de la regla no contradice el resultado", () => {
    const r = step(run(["power_main_lost"]), "cellular_lost");
    // falla: rule dice "solo cambia la conectividad (INV-02)" y outcome dice "la seguridad pasa a SUSPICIOUS"
    expect(r.entry.rule.includes("solo cambia la conectividad") && r.state.security !== "NORMAL").toBe(false);
  });
});

describe("ADV-0014-52: reglas v1 reales R-005 y R-003 con señal completa", () => {
  it("R-005: corte de energía desatendido con señal completa lleva a ALERT", () => {
    expect(step(INITIAL_STATE, "power_main_lost").state.security).toBe("ALERT"); // falla: NORMAL
  });
  it("R-003: una evidencia sin pérdida de señal lleva al menos a SUSPICIOUS", () => {
    expect(step(INITIAL_STATE, "power_main_lost").state.security).not.toBe("NORMAL"); // falla
  });
});

describe("ADV-0014-53: RECOVERY sin incidente (estado imposible según R-007)", () => {
  it("el operador no puede 'cerrar' un SUSPICIOUS sin incidente", () => {
    const s = run(["power_main_lost", "gnss_lost", "operator_close"]);
    expect(s.incident).toBeNull();
    expect(s.security).not.toBe("RECOVERY"); // falla: RECOVERY con incident null
  });
});

describe("ADV-0014-54: evidencia nueva en RECOVERY se ignora y luego se borra", () => {
  it("corte de energía en RECOVERY no deja rastro tras confirmar", () => {
    const s = run(["panic_pressed", "operator_close", "power_main_lost", "operator_confirm"]);
    expect(s.power).toBe("BACKUP");
    // R-005 abriría un incidente nuevo; aquí termina en NORMAL sin evidencia aunque sigue en respaldo
    expect(s.security === "NORMAL" && s.evidence.length === 0).toBe(false); // falla
  });
  it("puerta en RECOVERY reabre ALERT pero etiqueta el incidente como pánico", () => {
    const s = run(["panic_pressed", "operator_close", "door_opened"]);
    expect(s.security).toBe("ALERT");
    expect(s.incident).toBe("unauthorized_entry"); // falla: 'panic'
  });
});

describe("ADV-0014-55: formato de moneda pierde costos pequeños", () => {
  it("1,8 M COP a 4.000 COP/USD no puede mostrarse como US$0", () => {
    expect(formatMoney(1.8, "USD", 4000)).not.toBe("US$0 mil"); // falla
  });
  it("la fila de datos celulares del piloto en USD", () => {
    const e = PHASES[2]!.extras.find((x) => x.name.startsWith("Datos celulares"))!;
    expect(formatMoney(e.low, "USD", 4000)).not.toMatch(/US\$0 mil/); // falla
  });
  it("tasa Infinity se acepta y da 0", () => {
    expect(() => copMillionsToUsdThousands(1, Number.POSITIVE_INFINITY)).toThrow(RangeError); // falla
  });
});

describe("ADV-0014-56: las filas mostradas no suman el total mostrado", () => {
  it("por fase, suma de filas redondeadas = total redondeado (COP)", () => {
    const bad: string[] = [];
    for (const phase of PHASES) {
      const t = phaseTotals(phase);
      for (const k of ["low", "high"] as const) {
        const months = k === "low" ? phase.months[0] : phase.months[1];
        const rows = [
          ...phase.team.map((s) => Math.round(s.fte * findProfile(s.profile)[k] * months)),
          ...phase.extras.map((e) => Math.round(e[k])),
        ];
        const sum = rows.reduce((a, b) => a + b, 0);
        if (sum !== Math.round(t.total[k])) bad.push(`${phase.id}.${k}: filas=${sum} total=${Math.round(t.total[k])}`);
      }
    }
    expect(bad).toEqual([]);
  });
  it("suma de fases mostrada + contingencia = total mostrado", () => {
    const p = projectTotals();
    const shown = p.phases.reduce((a, r) => a + Math.round(r.total.low), 0);
    expect(shown).toBe(Math.round(p.subtotal.low));
    void PROFILES;
  });
});
```

### `tests/e2e/adv-0014-ab.spec.ts` y `adv-0014-ab-nowebgl.spec.ts` (copias en `/tmp/claude-0/adv-0014-ab/`)

Comando: `node /tmp/claude-0/adv-0014-ab/csp-server.mjs dist &` (desde `apps/investor-site`, puerto 4322), y después `cp /tmp/claude-0/adv-0014-ab/adv-0014-ab*.spec.ts tests/e2e/ && PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers pnpm exec playwright test --trace off --project=escritorio adv-0014-ab`. Resultado: ADV-58 (CSP) pasa; ADV-57, 60, 61, 62 y 63 fallan. ADV-60 falla también en `movil`. Los números de test de este archivo siguen una numeración interna previa: ADV-60 del archivo corresponde a ADV-0014-62 del informe, ADV-61 a ADV-0014-60, ADV-62 a ADV-0014-61 y ADV-58 a ADV-0014-64.

```ts
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

async function hydrateAll(page: Page) {
  for (const id of ["proyecto", "pruebelo", "arquitectura", "hardware", "ensamblaje", "roadmap", "costos"]) {
    await page.locator(`#${id}`).scrollIntoViewIfNeeded();
    await page.waitForTimeout(300);
  }
  await expect(page.locator("astro-island[ssr]")).toHaveCount(0, { timeout: 20_000 });
}

test("ADV-58: CSP de vercel.json frente a lo que carga el HTML", async ({ page }) => {
  const violations: string[] = [];
  const consoleErrors: string[] = [];
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => {
      (window as unknown as { __v: string[] }).__v ??= [];
      (window as unknown as { __v: string[] }).__v.push(`${e.violatedDirective} ${e.blockedURI}`);
    });
  });
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  const resp = await page.goto("http://localhost:4322/");
  expect(resp?.headers()["content-security-policy"]).toContain("default-src 'self'");
  await hydrateAll(page);
  const v = await page.evaluate(() => (window as unknown as { __v?: string[] }).__v ?? []);
  console.log("CSP violations:", JSON.stringify(v), "console errors:", JSON.stringify(consoleErrors));
  expect(v).toEqual([]);
});

test("ADV-57: la tasa '999.9' se acepta en silencio como 9.999", async ({ page }) => {
  await page.goto("/");
  const costs = page.locator("#costos");
  await costs.scrollIntoViewIfNeeded();
  await expect(costs.locator("astro-island").first()).not.toHaveAttribute("ssr", { timeout: 15_000 });
  await costs.getByRole("button", { name: "Dólares (USD)" }).click();
  const input = costs.getByLabel("Tasa de cambio supuesta, COP por USD");
  await input.fill("999.9");
  console.log("valor en el campo:", await input.inputValue(), "total:", await costs.getByTestId("cost-total").innerText());
  await expect(costs.getByText("Escriba una tasa entre 1.000 y 10.000")).toBeVisible(); // falla: se acepta 9999
});

test("ADV-60: axe con todas las islas hidratadas (incluye client:only)", async ({ page }) => {
  await page.goto("/");
  await hydrateAll(page);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const all = r.violations.map((v) => `${v.impact} ${v.id}: ${v.nodes.length}`);
  console.log("axe hidratado:", JSON.stringify(all));
  const serious = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => v.id)).toEqual([]);
});

test("ADV-61: el test 'sin errores de JS' mide antes de que hidraten las islas", async ({ page }) => {
  await page.goto("/");
  for (const id of ["pruebelo", "arquitectura", "ensamblaje", "costos"]) await page.locator(`#${id}`).scrollIntoViewIfNeeded();
  const pending = await page.locator("astro-island[ssr]").count();
  const total = await page.locator("astro-island").count();
  console.log(`islas sin hidratar al medir: ${pending} de ${total}`);
  expect(pending).toBe(0);
});

test.describe("ADV-62: movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });
  test("Assembly3D sigue girando con prefers-reduced-motion", async ({ page }) => {
    await page.goto("/");
    const stage = page.locator(".asm-stage canvas");
    await stage.scrollIntoViewIfNeeded();
    await expect(stage).toBeVisible({ timeout: 20_000 });
    await page.waitForTimeout(1500);
    const a = await stage.screenshot();
    await page.waitForTimeout(1500);
    const b = await stage.screenshot();
    console.log("cuadros iguales:", a.equals(b));
    expect(a.equals(b)).toBe(true);
  });
});
```

```ts
// adv-0014-ab-nowebgl.spec.ts
import { expect, test } from "@playwright/test";
test.use({ launchOptions: { args: ["--disable-3d-apis", "--disable-webgl"] } });
test("ADV-63: sin WebGL las escenas 3D no tienen respaldo", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await page.locator("#ensamblaje").scrollIntoViewIfNeeded();
  await page.waitForTimeout(4000);
  const asm = await page.locator("#ensamblaje .asm-list button").count();
  console.log("errores:", JSON.stringify(errors.map((e) => e.slice(0, 120))), "botones de capas:", asm);
  expect(errors).toEqual([]);
});
```

Salidas relevantes: `valor en el campo: 9999`; `islas sin hidratar al medir: 1 de 5`; `cuadros iguales: false`; `errores: ["THREE.WebGLRenderer: Error creating WebGL context.", …] botones de capas: 0`; `axe hidratado: serious target-size: button[aria-label="Sensores de puerta"] … (28.9px by 18.9px)` en escritorio y tres botones en móvil; `CSP violations: [] console errors: []`.

El servidor con cabeceras está en `/tmp/claude-0/adv-0014-ab/csp-server.mjs`: lee `../vercel.json` y aplica cada regla `source` como expresión regular.

---

## Lo que intenté y no encontró problema

- **INV-02 desde el estado inicial**: ninguna secuencia de hasta 6 acciones solo de señal sale de NORMAL. Se cumple; el problema es desde estados con evidencia (ADV-0014-51).
- **El conductor no cierra**: desde INCIDENT, ninguna secuencia de hasta 5 acciones sin operador sale de INCIDENT. `driver_requests_close` nunca cambia el estado.
- **Sin nube el incidente sigue abierto**: `operator_close` y `operator_confirm` sin celular no cambian nada. Es el lado seguro.
- **Ninguna acción de actuación (INV-01)**: ni en `guardian-sim`, ni en `PORTS`, ni en el texto visible; el E2E de texto y `content.test.ts` lo cubren. Revisé también los textos de `index.astro`, que repiten "No corta el motor ni inhibe el arranque".
- **CSP frente a lo que carga el HTML**: 0 violaciones con las cabeceras reales (ADV-0014-64 solo pide que se pruebe). Los bloques no usan `eval`, `new Function`, `Worker`, `blob:` ni CDN; `connect-src 'self'` alcanza.
- **XSS**: no hay entradas de usuario que lleguen al DOM salvo la tasa, que se filtra a dígitos y React la escapa; no hay `set:html`, `dangerouslySetInnerHTML` ni `innerHTML`. El script en línea de `index.astro` solo cambia atributos.
- **Formato es-CO en Node (ICU 78.3)**: `1692 → "1.692"`, `9999 → "9.999"` (sin `minimumGroupingDigits` que quite el separador en 4 cifras); `0,3`, `5,8` con coma decimal.
- **Totales**: 1.691,995 → $1.692 M; 3.442,92 → $3.443 M; 1.692/4 = US$423 mil; contingencia de 15 y 20 %; meses de 15 a 18. Todo coincide con el README.
- **Cifras del repo en `content.ts`**: 4.023 tests (SPRINT-03 dice "4023 pasan, 1 omitido"), 17 ADRs (17 archivos), Sprint 4 activo (coincide con ROADMAP). F1-13, F2-07, U-02 y U-06 existen.
- **Guiones de la demostración** (`runScript`): `reset` y las acciones despachadas en el mismo evento se procesan en orden con `useReducer`; los E2E de pánico e INV-02 hacen clic de verdad después de la hidratación.
- **Mutantes que mueren**: 4 de 7 (ver ADV-0014-59).
- **`pnpm-workspace.yaml`**: agrega solo `apps/investor-site`; no toca `apps/simulator`.

## Lo que no pude revisar y por qué

- **Stryker real**: no está instalado y no agregué dependencias. El 57 % de mutantes muertos sale de 7 mutantes manuales, no de una corrida completa.
- **`pnpm audit` y licencias (G16/G17) de las dependencias nuevas del lockfile** (4.163 líneas): no corrí `pnpm audit` porque no confirmé salida de red al registro desde el sandbox. Por versión, three, R3F, drei, Astro y React son MIT, pero no revisé las dependencias transitivas.
- **Despliegue real en Vercel**: no verifiqué que Vercel aplique `vercel.json` con el directorio raíz `apps/investor-site`, ni el comportamiento de `cleanUrls`. Simulé las cabeceras con un servidor propio.
- **Navegadores distintos de Chromium** (Safari/iOS, Firefox): solo están los proyectos de Playwright de Chromium (escritorio y Pixel 7). No probé WebKit, donde `font-stretch` y WebGL se comportan distinto.
- **Contraste de los colores de estado dentro del canvas 3D y del SVG animado**: axe no analiza el canvas.
- **Rendimiento y carga (L7)**: el bloque de R3F pesa 900 KB sin comprimir, con `chunkSizeWarningLimit` subido a 1.200. No medí LCP ni TBT.
