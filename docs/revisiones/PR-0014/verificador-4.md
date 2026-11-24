# Verificador 4 de PR-0014, commit `45be7fd`

**Resultado:** de los 17 hallazgos marcados "Corregido", los 17 quedan **VERIFICADOS**. Ninguno queda NO VERIFICADO. Hay residuos menores, todos documentales salvo uno, que no reabren ningún hallazgo; se listan al final.

Cómo trabajé: copia propia con `git worktree add /home/claude/wt-verif4 45be7fd` y `pnpm install --frozen-lockfile` (OK). Levanté mis propios servidores en los puertos 4341 (astro preview) y 4342 (headers-server) y los detuve al terminar. No toqué los puertos 4321, 4322 y 4600, ni `/home/claude/wt-site`. No hice commits ni push. `git diff --stat HEAD` está vacío; solo queda sin seguimiento la carpeta `verif4/`.

## Línea base

| Comando | Resultado |
|---|---|
| `pnpm test` | 136/136 pasan. Cobertura 100 %: sentencias 176/176, ramas 112/112, funciones 41/41, líneas 154/154 |
| `pnpm build` | OK |
| E2E del autor (copia de `tests/e2e` con 4322→4342), escritorio y móvil | **57 passed, 1 skipped** (5,2 min). El skip es ADV-0014-88 en móvil: el Pixel 7 mide 412 px y la regla aplica desde 640 px, así que es correcto. Registro: `verif4/e2e-autor.log` |
| `pnpm mutation` (Stryker) | 98,90 % en total (el corte es 80). `journey.ts` 99,10 %, `costs.ts` 100 %. El mutante de `journey.ts` que sobrevive (`last < 0` → `<=`, línea 66) es equivalente y estaba antes de este commit. Los mutantes de `monotonicAnchors` y del `RangeError` mueren. Registro: `verif4/mutation.log` |
| `pnpm check` | Sale con 4 errores, pero los 4 están en `adv/adv-0014-hc2.test.ts`, la copia del test del adversario que puse para correrlo. El código del PR no da errores. Borré esa copia al terminar |

## Hallazgos del adversario hc2

### ADV-0014-74: VERIFICADO (en lo documental, que es el alcance que declara la tabla)
- Corrí el test original del adversario (`npx vitest run -c adv/vitest.adv.config.ts`): "ADV-0014-74" **pasa**, porque el README de los ADR ya menciona Android.
- Existe ADR-0019 y fija lo que pedía el hallazgo:
  - el pánico del teléfono llega al edge por un enlace local firmado;
  - la fuente es `driver_app`, y el schema sube en el Sprint 7B (ADR-0008);
  - lo decide R-001 en el edge y el journal es la fuente de verdad;
  - la nube solo recibe una copia de aviso (cumple INV-06);
  - la identidad del teléfono nunca marca el vehículo como atendido;
  - no hay ninguna ruta de cierre.
- Revisé además:
  - T33, T34 y T35 en `MODELO_AMENAZAS.md`, y U-18, U-19 y U-20 en `INCOGNITAS.md`;
  - el ROADMAP §7B, que enlaza ADR-0019;
  - en el sitio, `content.ts` MODULES dice "Pánico que llega al camión por un enlace local, sin depender de la nube… (ADR-0019)".
- El schema sigue con `{sensor_board, simulation}`, como declara la tabla.

### ADV-0014-75: VERIFICADO
- El test original del adversario pasa: encuentra ADR-0019 al buscar "android|kotlin|móvil" en `docs/arquitectura/adr`.
- El ADR cubre lo que se pedía: Kotlin con Compose, alternativas (React Native, una sola app con dos roles), consecuencias, la relación con ADR-0002 y ADR-0006, y un PR de metodología previo para Kotlin.

### ADV-0014-77: VERIFICADO
- El test original pasa.
- `AUTOMOTIVE_ADDONS` tiene ahora la fila `backup-power`: "Batería de respaldo certificada, cargador y BMS", USD 130 a 330, marcada como supuesto.
- Recalculé las cifras con un test propio (`verif4/verif4-0014.test.ts`, 6/6 pasan):
  - suma de la unidad: 672 a 1.349;
  - por el factor de importación (×1,15 y ×1,35): USD 773 a 1.821;
  - compra del MVP: USD 3.658 a 9.652.
- Coinciden con el README, con `REGISTRO_RIESGOS` R11 y con los E2E (`US$3.658 a US$9.652`, `$1.548 M`, `$3.858 M`, que pasan en los dos proyectos).
- La Fase 3 usa `automotiveUnitUsd() × 5`. Lo comprobé en el test.

### ADV-0014-78: VERIFICADO
- El test original pasa: una sola fila con "gabinete".
- `io-protection` bajó a USD 40 a 100 y salió la fila `bench-case` (USD 20 a 50, `benchOnly`), que `automotiveUnitUsd()` excluye.
- El kit de banco no cambió de precio: sigue en 487 a 819, como antes. Lo verifiqué en mi test.
- Los tests del autor solo cambiaron sus cifras esperadas y agregaron aserciones. No se debilitó ninguno.

### ADV-0014-80: VERIFICADO
- El test original **falla**, pero eso no indica un defecto. El test fija el texto viejo (`/Desarrollo, pruebas HIL y repuesto/`) y exige `qty 3`. La corrección eligió la otra opción que el hallazgo dejaba abierta ("unificar el criterio y la nota").
- El MVP dice ahora "Un solo kit para desarrollar y probar en HIL; no incluye repuesto. En la Fase 2 se pasa a tres, uno por uso". La Fase 2 dice "Tres kits de banco, uno por uso: desarrollo, HIL dedicado y repuesto". Ya no se contradicen. Lo comprobé con mi test.

### ADV-0014-83: VERIFICADO
- Busqué "Teltonika" en `src`. Ahora están condicionados:
  - el nodo de arquitectura (`index.astro:284`);
  - `SPOTS` (`:89`);
  - el MVP 2 (`content.ts:278`);
  - el rótulo del esquema de conexiones ("Lectura si el modelo lo permite; nunca órdenes", `:458`) y su `aria-label` (`:424`), que eran el residuo del verificador 3.
- Lo que queda sin condicionar se describe en el último apartado.

## Hallazgos del adversario 3

### ADV-0014-87: VERIFICADO
- Test original del adversario contra el build corregido: pasa. Escritorio, antes y después `ratio 1`; móvil, antes y después `ratio 1.5`.
- Mi test con la escena **pausada** (no con movimiento reducido): también pasa, 1→1 y 1,5→1,5.
- Mutante (`verif4/mutante-87.diff`: quité `{moving && …}` y `if (delta > 0.1) return;`): el test del adversario **falla** con 1→0,5 en escritorio y 1,5→0,5 en móvil (`e2e-mutante-87.log`). El test discrimina y la corrección es la que lo hace pasar.
- Al pausar y reanudar, el componente se vuelve a montar con el valor inicial, así que la desincronización entre el valor de R3F y el ref ya no ocurre.
- El autor no agregó ningún E2E de regresión para este hallazgo (detalle en el último apartado).

### ADV-0014-88: VERIFICADO
- El CSS construido usa formas largas (`animation-name:head-wipe;…;animation-timeline:view()`) y no quedan shorthands de `animation` con timeline.
- Test original del adversario, en escritorio: **pasa** con `{"h2":"head-wipe","lede":"lede-in","panel":"panel-in","arch":"arch-on"}`.
- El E2E nuevo del autor pasa, y el de movimiento reducido ahora exige `animation-name: none`.
- Mutante (devolví el shorthand al `h2`): el E2E del autor **falla** con `Expected "head-wipe" Received "none"` (`e2e-mutante-88.log`).
- `animation-range` del panel es válido después de minificar (`entry` / `entry 75%`).
- Revisé el contraste de la arquitectura apagada que temía el adversario: la opacidad es 1 y el `p` de `.arch-node` al inicio de `arch-on` da 6,74:1 medido por píxel.

### ADV-0014-89: VERIFICADO
- Apliqué el mutante del adversario (el parallax sin la condición `moving`, `verif4/mutante-89.diff`), reconstruí y corrí el E2E del autor de ADV-0014-72.
- **Falla en los dos proyectos**: `Expected "13.63,6.33,21.90" Received "14.63,5.70,21.90"` y `Expected "14.30,6.00,21.90" Received "13.89,6.34,21.90"` (`e2e-mutante-89.log`).
- Con el código original pasa.
- Mi test comprueba además que `data-cam` sí cambia cuando hay movimiento: 2/2 (`e2e-datacam.log`).
- El test del adversario "ADV-0014-90" sigue fallando (`drawsAfterPointer: 0`). Es lo esperado: mide el mecanismo (el puntero no dibuja en modo `demand`), que no cambió. La corrección lo esquiva forzando un cuadro.

### ADV-0014-90: VERIFICADO
- Test original del adversario (91b): pasa.
  - Escritorio: entre 7,32 y 8,23:1.
  - Móvil: entre 7,54 y 8,30:1 (construcción, que daba 2,36, ahora da 7,54).
- El E2E del autor, con `h2` y `.lede` y sin sombra de texto, pasa.
  - Escritorio: mínimo 7,06.
  - Móvil: mínimo 7,30.
- Mutante (`.section-head` con fondo transparente):
  - el test del adversario **falla**: escritorio 2,06 a 7,88:1, móvil 2,59 a 7,08:1 (`e2e-mutante-90c.log`);
  - el E2E del autor también falla, pero por agotar su `setTimeout(120_000)` fijo y no por la aserción (`e2e-mutante-90.log` y `-90b.log`). Más sobre esto en el último apartado.

### ADV-0014-92: VERIFICADO
- Test original del adversario: pasa en escritorio y en móvil.
- Mi test pasa en los dos proyectos. Recorre los 9 capítulos, incluidos beneficios y arquitectura, y comprueba que:
  - el botón está a la vista y mide al menos 24×24 px;
  - al pulsarlo desde "costos" pone `aria-pressed="true"` y `data-motion-paused`;
  - el lienzo queda idéntico en dos capturas separadas por 1,5 s.
- ADV-0014-70 y ADV-0014-71 siguen pasando con el botón en la barra fija.

### ADV-0014-93: VERIFICADO
- El texto dice ahora "una clave del dispositivo para que no se pueda reescribir está prevista, con diseño pendiente". Ya no promete el Sprint 7 ni una "firma".
- Es coherente con ADR-0014 §10 ("el diseño lo decide ian") y con R23.
- No quedan otras menciones de "firma del dispositivo" en el sitio.

### ADV-0014-94: VERIFICADO
- `monotonicAnchors` acumula sobre el valor ya ajustado.
- Mi test lo comprueba con el caso del adversario y con otros tres arreglos: las anclas son estrictamente crecientes y `chapterProgress` nunca retrocede en y = −10 a 1.200.
- Incluye un control: la expresión vieja no era creciente, así que el test discrimina.
- El test original falla, como era de esperar: es una copia literal de la expresión vieja.

### ADV-0014-95: VERIFICADO
- `shotAt([])` lanza `RangeError("shotAt necesita al menos una toma")`. La precondición quedó documentada, que es una de las opciones que proponía el hallazgo.
- El test del autor y el mío pasan. El test original falla porque exigía `not.toThrow()`, que es otra opción de corrección.

### ADV-0014-96: VERIFICADO
- `.asm-stage` usa `var(--asphalt)` (`#10131c`) y `.asm-slider` usa `var(--night-86)` (`rgb(16 19 28 / .86)`, igual al literal anterior).
- No encontré colores literales en los bloques CSS fuera de `:root`. Los que quedan son materiales WebGL, y DESIGN.md los cubre ahora de forma explícita.
- Hay un cambio visual mínimo: el fondo del lienzo pasó de `#12151f` a `#10131c`.

## Problemas nuevos o residuos (ninguno reabre un hallazgo)

1. **ADV-0014-87, falta un test de regresión (Baja, B).** El repositorio no tiene ningún test que lo cubra: buscar `AdaptiveQuality`, `clientWidth`, `devicePixelRatio` o `ADV-0014-87` en `tests/` no da nada. El mutante que quita las dos guardas pasa toda la suite del autor sin ser detectado. El adversario había pedido "Agregar un E2E como el de este hallazgo".
2. **ADV-0014-90, timeout fijo (Info, B).** El E2E del autor tiene `test.setTimeout(120_000)` y en este entorno tarda 1,5 a 1,6 min cuando pasa. Con el mutante se queda sin tiempo antes de llegar a la aserción. Sigue en rojo, pero el mensaje no dice que el contraste es bajo, y el margen es poco en un runner lento.
3. **ADV-0014-77, nota de la Fase 3 (Info, H).** En `costs.ts:399`, la nota de "Equipos automotrices para 5 camiones" sigue diciendo "Kit de banco más DC-DC automotriz, gabinete sellado y arnés". No nombra la batería ni el BMS (que sí suma) y no dice "sin la caja de banco". La cifra está bien; el texto describe menos de lo que cuesta.
4. **ADV-0014-74, residuos documentales (Info, H).**
   - `content.ts:266` (entregables del MVP 1) dice todavía "App Android del conductor: identidad y pánico", sin la salvedad del enlace local.
   - `MVP_Y_FASES.md:29` no cita ADR-0019.
   - El E2E del ROADMAP §7B no incluye el caso sin red, que sí está en "Cómo se verifica" de ADR-0019.
   - ADR-0019 cita "el canal de acciones firmadas del Sprint 4 (ADR-0018)". ADR-0018 no existe en esta rama: solo está en `origin/feat/sprint-04-outbox-sync`, con el título "Credencial de dispositivo y firma de peticiones a la nube".
5. **ADV-0014-83, una tabla sin condicionar (Info).** `content.ts:113`, en la tabla de puertos, dice "Teltonika o J1939 solo lectura" sin condicionarlo al modelo. El adversario no la citó; la menciono por completitud.

Los hallazgos que no estaban en mi lista siguen fallando en la reproducción original, como dice la tabla: ADV-0014-91 (Parcial; axe deja 376 nodos `incomplete` en escritorio y 151 en móvil) y ADV-0014-76 (Abierto).

## Archivos de apoyo, en `/home/claude/wt-verif4/verif4/`
- **Tests:**
  - `verif4-0014.test.ts`, con `vitest.v4.config.ts`. Unitarios para -77, -78, -80, -94 y -95.
  - `verif4-0014.spec.ts`. E2E para -87 con pausa, -92 en los 9 capítulos y con pausa operable, `data-cam` de -89, y rango y contraste de `arch-on` para -88.
  - `pw.config.ts`. Configuración temporal con los puertos 4341 y 4342.
  - Para correrlos, cópialos a `apps/investor-site/v4/` (los spec a `v4/own/`): ahí los encontré y ahí resuelven sus imports.
- **Registros:** `e2e-autor.log`, `e2e-adv3-y-propio.log`, `e2e-datacam.log`, `e2e-mutante-87.log`, `-88.log`, `-89.log`, `-90.log`, `-90b.log`, `-90c.log`, `vitest-verif4.log`, `mutation.log`, `check.log`, `preview.log`, `headers.log`.
- **Mutantes:** `mutante-87.diff` y `mutante-89.diff`. Los mutantes de -88 y -90 fueron un `sed` de una línea sobre `index.astro`.
- Después de cada mutante restauré el original y reconstruí. `git diff HEAD` queda vacío.
