# Verificador 6 de PR-0015

- PR: #15, rama `claude/project-thread-lfnzfr`, commit `6564f17`.
- Rol: verificador nuevo. No soy el autor ni ninguno de los adversarios o verificadores anteriores. No recibí el razonamiento del autor más allá de lo que dice el registro.
- Leí `CLAUDE.md`, `METODOLOGIA.md`, `PRUEBAS_ADVERSARIALES.md` (formato y severidades), `docs/revisiones/PR-0015.md`, `verificador-5.md`, `verificador-4.md` y sus sondas, `git diff 2789861..HEAD` y `git diff origin/main...HEAD --stat`.
- Desde `2789861` cambiaron `count-clock.ts`, `headers-server.mjs`, `same-build.mjs`, `adv4.spec.ts` y `adv-0015.spec.ts`. `index.astro`, `figure-box.ts`, `figures.ts`, `vercel.json` y `playwright.config.ts` no cambiaron.
- Copia de trabajo: `/tmp/wt-v6` (worktree en `6564f17`).
- No cambié código de producción de forma permanente:
  - Para las mutaciones edité `src/pages/index.astro` de forma temporal y lo restauré desde una copia. Su md5 es `ac4a552d…` al principio y al final.
  - El `dist/index.html` del arreglo tiene md5 `0951f192…` antes y después de las mutaciones.
  - `vercel.json` se restauró después de cada cambio (md5 `02c41430…`).
  - `git status` al terminar: solo `apps/investor-site/node_modules` (el enlace previo) y `docs/revisiones/PR-0015/verif6/`.
- Fecha: 2026-12-15.

## Entorno

- Al empezar, 4321 y 4322 estaban libres (`curl` → `000`).
- `pnpm build`, luego `pnpm preview` (astro en el PID 6557, con su envoltorio `pnpm` en el 6508) y `node tests/e2e/support/headers-server.mjs 4322` (PID 6510).
  - El 6510 murió en la prueba de V6-0015-03, igual que los servidores de una sola prueba que arranqué para cada caso.
  - Para el resto usé el 2294 (murió en otra prueba de V6-0015-03) y el 2437.
- Todas las corridas de Playwright usaron la config del repo, con su `globalSetup` (`same-build.mjs`).
  - Antes de cada corrida comprobé que el md5 del `/` servido en 4321 fuera el de `dist/index.html`.
  - Opciones: `NO_PROXY=localhost,127.0.0.1 npx playwright test --trace off`.
- Al terminar detuve por PID solo mis procesos: 2437, 6557 y 6508. Después de eso, 4321 y 4322 respondían `000`.
- Borré `dist/`, `coverage/` y `test-results/`, que generé yo. Queda `apps/investor-site/.astro/`, que git ignora.
- Sondas en `docs/revisiones/PR-0015/verif6/e2e/`. Para correrlas hay que copiarlas a `apps/investor-site/tests/e2e/v6/`, porque importan `../support/count-clock`. Las borré de ahí al terminar.
  - `v6-trace.spec.ts`: usa el `count-clock.ts` real del PR, sin copia. Envuelve el `IntersectionObserver` de la página solo para anotar en qué tick del reloj falso dispara. Registra el primer cuadro medido (tick, texto, alto, `min-height`), la medida `before` y la última muestra.
  - `v6-realclock.spec.ts`: reloj real, basada en `verif5/e2e/v5-realclock-ro.spec.ts`. Un `ResizeObserver` registra cada alto pintado. También anota el texto y el `min-height` del primer cuadro de la cuenta.
  - `v6-halfshort.spec.ts`: **sí escribe en el DOM**, con movimiento reducido. Mide el alto de `.key-v` con uno o los dos números de un rango cortos.
  - `v6-yield.spec.ts`: comprueba si `page.clock.runFor` cede el hilo entre dos timers.
  - `v6-before.spec.ts`: compara `before` con la última muestra, con las magnitudes de ADV-0015-01 y del test de CLS.
- Mutaciones de `index.astro` usadas, todas en `run()`:
  - **M1** (la del verificador 4): reservar la caja en el primer cuadro, después de escribir el texto.
  - **M2** (la del verificador 5): reservar en el primer cuadro, antes de escribir.
  - **Cuenta apagada**: `if (false && !calm && …)`.
  - **M3** (nueva): `if (box) box.style.marginBottom = "40px";` después de `reserveBox(box)`, y no se quita nunca.
  - **main**: `git show origin/main:apps/investor-site/src/pages/index.astro`.

## Resumen

| Fila | Veredicto |
|---|---|
| V4-0015-01 (parte rehecha) | **VERIFICADO**. Con M1, el E2E da rojo en 6 de 6 corridas de la única cifra y proyecto en que M1 salta en un navegador real (`costos` en móvil). Da verde en las 18 corridas de las cifras y proyectos donde M1 no salta, y con reloj real no saltó en ninguna de esas 12 corridas. |
| V5-0015-01 | **VERIFICADO**. M2 en verde en 159 de 160 corridas del E2E y en 40 de 40 de la sonda; `main` en rojo 8 de 8; la cuenta apagada da rojo con mensaje. **La hipótesis del autor sobre M1 queda refutada** (ver abajo). Dos hallazgos nuevos sobre la corrección: V6-0015-01 y V6-0015-02. |
| V5-0015-02 | **VERIFICADO**. El test ya no escribe en la página, así que la ventana con la cifra en 0 no existe. |
| V5-0015-03 | **VERIFICADO** para lo que describe el hallazgo: un `vercel.json` válido sin `headers`, o con una regla sin `headers`. Una afirmación de la fila sobre `same-build.mjs` no se cumple en el flujo real, y unas formas vecinas siguen tumbando el servidor: V6-0015-03. |

Hallazgos nuevos:

| ID | Severidad | Enfoque | Veredicto | Título |
|---|---|---|---|---|
| V6-0015-01 | Baja | B | CONFIRMADO | La medida previa `before` se toma pero no se compara. Un cambio de layout que la página hace al arrancar la cuenta y no deshace pasa en verde. |
| V6-0015-02 | Info | H (y B) | CONFIRMADO el mecanismo; PLAUSIBLE el impacto | El comentario de `count-clock.ts` dice que `runFor` no cede el hilo, pero sí lo cede entre timers. "Siempre 1 ms después del arranque" no está garantizado. |
| V6-0015-03 | Info | A / H | CONFIRMADO | `headers-server.mjs` todavía se cae con reglas mal formadas. Con `"headers": 5`, `same-build.mjs` culpa al `dist/` en vez de dar el mensaje claro que dice el registro. |

## Evidencia por fila

### Línea base con el arreglo

```text
$ NO_PROXY=localhost,127.0.0.1 npx playwright test --trace off -g "CLS|ADV-0015" --workers 4 --reporter=line
  32 passed (1.6m)
$ … -g "CLS|ADV-0015-01" --repeat-each 3 --workers 4
  90 passed (3.8m)
$ … (E2E completo) --workers 4
  6 skipped
  186 passed (4.9m)
$ pnpm check
- 0 errors
- 0 warnings
- 2 hints
$ pnpm test
 Test Files  8 passed (8)
      Tests  164 passed (164)
```

La sonda de traza confirma lo que dice el encabezado de `count-clock.ts` sobre lo que ocurre en la práctica:

- En las 20 corridas en que imprimí el tick, el observador de la página disparó con `ticks % 16 == 15`. Algunos valores: 1791, 2015, 1439, 1407 y 1615.
- Los dos números de cada rango llegaron en la misma llamada del observador (`io=[1791:US$3.658+US$9.652]`).
- La primera muestra se toma 16 ms después y tiene el texto del primer cuadro: `US$8 a US$21` o `$3 M a $8 M` (t = 1/1400).

```text
V6TRACE escritorio presupuesto-hardware VERDE before.h=207 io=[1791:US$3.658+US$9.652] first=1807|US$8 a US$21|h207|mh139.812px alturas=207 lede=439 n=45
V6TRACE movil costos VERDE before.h=141 io=[1439:$1.548 M+$3.858 M] first=1455|$3 M a $8 M|h141|mh74.2188px alturas=141 lede=507 n=44
```

### V4-0015-01 (parte rehecha): VERIFICADO

Con M1 (build md5 `48e67853…`):

```text
$ … -g "CLS, (costos|presupuesto)|ADV-0015-01.*(costos|presupuesto)" --repeat-each 3 --workers 4
  6 failed
  18 passed (1.4m)
  3 × "costos: alturas 104/141 lede.top 470/507 textos $3 M a $8 M | …"
  3 × "costos: ancho 380 alto 696/733 siguiente 25936 key.h 104/141 …"
```

- Las 6 corridas en rojo son siempre `costos` en móvil (CLS y ADV-0015-01, 3 y 3). Las 18 en verde son las otras tres combinaciones de cifra y proyecto.
- La sonda de traza con M1 (`--repeat-each 3`) muestra lo mismo de forma determinista: en móvil `costos`, la caja queda reservada en 37 px; en las demás, en el alto completo.

  ```text
  V6TRACE movil costos ROJO-salto … first=1423|$3 M a $8 M|h104|mh37.1094px alturas=104/141 lede=470/507
  V6TRACE movil presupuesto-hardware VERDE … first=1519|US$8 a US$21|h141|mh74.2188px alturas=141
  V6TRACE escritorio costos VERDE … first=1503|$3 M a $8 M|h207|mh139.812px alturas=207
  ```

- Con reloj real y M1 (`v6-realclock.spec.ts`, `--repeat-each 4 --workers 1`):
  - Salto solo en `costos` móvil, 3 de 4 (`altos=141/104`, `mh=37.1094px`).
  - Ningún salto en las otras 12 corridas, aunque varias empezaron en `$0 M a $0 M` o `US$0 a US$0`.
  - La corrida de `costos` móvil sin salto empezó en `$11 M a $26 M` (`mh=74.2188px`).

  ```text
  V6REAL movil costos altos=141/104 primer=$0 M a $0 M|mh=37.1094px
  V6REAL movil costos altos=141 primer=$11 M a $26 M|mh=74.2188px
  V6REAL escritorio costos altos=207 primer=$0 M a $0 M|mh=139.812px
  V6REAL movil presupuesto-hardware altos=141 primer=US$0 a US$0|mh=74.2188px
  ```

- Conclusión:
  - M1 solo mueve la lede en un navegador real en `costos` móvil, y allí el E2E la detecta en 6 de 6 corridas.
  - El "24 de 24 en rojo" que el registro daba para la medida anterior incluía 18 rojos falsos: el estado `zero` que fabricaba el test ponía en 0 los dos números antes de reservar la caja, y eso la página no lo pinta con M1.
  - El "6 de 24" de ahora no es una detección intermitente: es el 100 % de los casos en que M1 salta.

### V5-0015-01: VERIFICADO; la hipótesis del autor queda refutada

**M2** (build md5 `9d9d149f…`), `-g "CLS, (costos|presupuesto)|ADV-0015-01.*(costos|presupuesto)" --workers 4`:

| Corrida | Resultado |
|---|---|
| `--repeat-each 3` | `1 failed, 23 passed`. No guardé la salida de esa corrida y no pude reproducir el fallo: ver "Lo que no pude probar". |
| `--repeat-each 3` | `24 passed` |
| `--repeat-each 4` | `32 passed` |
| `--repeat-each 4` | `32 passed` |
| `--repeat-each 6 --workers 8` | `48 passed` |
| Total | 159 de 160 en verde |

- Sonda de traza con M2, `--repeat-each 10`: 40 de 40 `VERDE`.
- Reloj real con M2, `--repeat-each 4`: ningún salto en 16 de 16 corridas (`altos=207` o `141`, `mh` completo), aunque el primer cuadro fue `$0 M a $0 M` o `US$0 a US$0` en 10 de ellas. M2 no salta en un navegador y el test ya no lo marca en rojo.

**`main`** (`index.astro` de `origin/main`, build md5 `8d48f05e…`):

```text
  8 failed
  "costos: alturas 104/141 …", "costos: alturas 137/207 …", "presupuesto-hardware: alturas 104/141 …",
  "presupuesto-hardware: alturas 137/207 …", y los cuatro "ancho … alto 514/584 …" / "… 696/733 …" de ADV-0015-01
```

**Cuenta apagada** (build md5 `36e6844f…`), `-g "CLS, costos|ADV-0015-01.*costos" --workers 4`:

- Resultado: `4 failed` en 40 a 41 s, con `"costos: no contó"` y `"costos: la cifra no contó mientras se medía"`.
- Es rojo con mensaje, no un timeout, y queda por debajo del tope de ~60 s del comentario.

**Hipótesis del autor sobre M1**: "en las cifras de rango dos contadores comparten la caja y M1 solo salta cuando no arrancan en el mismo cuadro". **Refutada**:

1. En todas las corridas trazadas, los dos números del rango llegan en la misma llamada del observador y arrancan en el mismo cuadro, y el resultado es determinista por cifra y proyecto.
2. Lo que decide el salto con M1 es cuántas líneas ocupa la caja cuando `reserveBox` la mide: con el primer número ya corto y el segundo todavía en su valor final. Medido con `v6-halfshort.spec.ts`:

   ```text
   V6HALF escritorio costos: final "$1.548 M a $3.858 M" 140 | primero corto "$3 M a $3.858 M" 140 | los dos cortos "$3 M a $8 M" 70 | solo el segundo corto "$1.548 M a $8 M" 140
   V6HALF escritorio presupuesto-hardware: final 140 | primero corto 140 | los dos cortos 70 | solo el segundo corto 140
   V6HALF movil costos: final "$1.548 M a $3.858 M" 74 | primero corto "$3 M a $3.858 M" 37 | los dos cortos 37 | solo el segundo corto 37
   V6HALF movil presupuesto-hardware: final 74 | primero corto 74 | los dos cortos 37 | solo el segundo corto 74
   ```

   - Solo en `costos` móvil la caja con un número corto ocupa una línea menos, y lo hace sea cual sea el número que arranque primero.
   - En las otras tres combinaciones, cualquier número solo no basta para quitar una línea.
   - Así que el orden o el cuadro de arranque de los dos contadores no cambia el resultado de M1.
3. En el navegador real, la variación de `costos` móvil (3 de 4) depende del valor del primer cuadro (`$11 M a …` ya no quita la línea), no de que los contadores arranquen en cuadros distintos.

Lo que la corrección no cubre se explica en V6-0015-01 y V6-0015-02.

### V5-0015-02: VERIFICADO

- `count-clock.ts` ya no asigna `textContent` ni otra propiedad del DOM.
  - Sus `evaluate` son: `Date.now()`, `performance.now()` (dos veces), `measure` (de solo lectura en los dos specs), y `scrollIntoView` más `scrollBy`.
  - `grep -nE "textContent\s*=|innerHTML|setAttribute|style\." count-clock.ts adv-0015.spec.ts` solo encuentra una lectura de `style.minWidth` en ADV-0015-02.
- La cifra nunca queda en 0 por el test, así que la página no puede contar de 0 a 0.
- En las corridas de arriba no apareció ningún `no contó` con la página correcta: 32, 90, 186 y 40 de la sonda.

### V5-0015-03: VERIFICADO (con un caso vecino en V6-0015-03)

Servidor nuevo en 4322 (PID 6510), una petición a `/` por caso:

```text
--- {}                                         [200]  sin CSP, proceso vivo
--- {"headers":[{"source":"/(.*)"}]}           [200]  sin CSP, proceso vivo
--- {"headers":5}                              [500]  vercel.json no se puede leer: "headers" no es una lista; vivo
--- {"headers":null}                           [200]  vivo
--- {"headers":{"source":"/(.*)"}}             [500]  "headers" no es una lista; vivo
--- vercel.json restaurado (md5 02c41430…)     200, Content-Security-Policy: … frame-ancestors 'none' …
```

`same-build.mjs` real, sin copia, con el servidor nuevo:

```text
--- original                                  same-build: OK, no aborta
--- {}                                        same-build: OK, no aborta
--- {"headers":[{"source":"/(.*)"}]}          same-build: OK, no aborta
```

Comando: `node -e 'import("/tmp/wt-v6/apps/investor-site/tests/e2e/support/same-build.mjs").then(m=>m.default()).then(()=>console.log("same-build: OK, no aborta"),e=>console.log("same-build ABORTA:",e.message))'`, ejecutado desde `apps/investor-site`.

## Hallazgos nuevos

### V6-0015-01: la medida previa `before` se toma pero no se compara

- Severidad: Baja. Es un verde falso en el test de CLS y en ADV-0015-01, pero frente a una regresión que hoy no existe.
- Enfoque: B.
- Veredicto: CONFIRMADO.
- Ubicación: `apps/investor-site/tests/e2e/support/count-clock.ts:9-11` y `:42`; `adv4.spec.ts` (`const all = samples;`); `adv-0015.spec.ts:37` (`const s = samples;`).
  - `before` se mide con la cifra final antes de llevarla a la vista, y solo se usa su texto.
  - El comentario lo justifica así: "fuera de la vista, la animación de entrada de la sección todavía mueve lo que la rodea".
  - El verificador 5 había propuesto agregar esa medida al conjunto comparado (paso 1 de su corrección de V5-0015-01).
- Reproducción:
  1. Con el arreglo, `v6-before.spec.ts` (`--repeat-each 2`, las 5 cifras del test de CLS, en escritorio y en móvil) compara `before` con la última muestra.
     - Ancho y alto de la cabecera, alto de la cifra y `offsetTop` de la lede coinciden en 20 de 20 corridas.
     - Solo difiere `n` (posición del elemento siguiente) en `costos`, que vale 0 en `before`.
     - La razón del comentario se cumple para `n` de `costos`, pero no para las magnitudes del test de CLS ni para `w`/`h` de ADV-0015-01.

     ```text
     V6BEFORE escritorio presupuesto-hardware before=[w1184 hh584 n15643 kh207 y439] last=[w1184 hh584 n15643 kh207 y439] IGUAL
     V6BEFORE movil costos before=[w380 hh733 n0 kh141 y507] last=[w380 hh733 n25936 kh141 y507] DISTINTO
     ```

  2. Mutación M3 en `index.astro`: un cambio de layout que la página hace al arrancar la cuenta y no deshace.

     ```diff
              if (box) reserveBox(box);
     +        if (box) box.style.marginBottom = "40px";
     ```

     Build md5 `146dd697…`:

     ```text
     $ … -g "CLS, (costos|presupuesto)|ADV-0015-01.*(costos|presupuesto)" --workers 4
       8 passed (34.8s)
     V6TRACE escritorio costos VERDE before.h=207 before.y=439 last=247|479|… alturas=247 lede=479
     V6TRACE movil costos VERDE before.h=141 before.y=507 last=181|547|… alturas=181 lede=547
     ```

     Con reloj real (`v6-realclock.spec.ts`, `--repeat-each 2`), el navegador pinta el salto en 8 de 8 corridas: `altos=207/247` en escritorio y `141/181` en móvil.
  3. Control de sensibilidad: con `paddingBottom` en lugar de `marginBottom`, el relleno queda dentro del `min-height` reservado. El salto ocurre al soltar la caja y los 8 tests dan rojo (`alturas 207/247`). El hueco es solo para cambios que persisten durante toda la cuenta y después.
  4. Por lectura, no lo corrí: en `2789861` el estado `zero` se medía después de `run()` y habría incluido el margen. El hueco ya existía; la corrección de V5-0015-01 lo dejó sin tocar y documentó una razón que solo se cumple para `n`.
- Impacto: una regresión que mueve la lede o la cabecera al empezar la cuenta y la deja movida (una clase "contando" que no se quita, un margen o un borde puesto en `run()`) es un salto de layout real visible para el usuario. El test que dice comprobar que "la cuenta de la cifra no mueve el contenido de abajo" queda en verde de forma determinista.
- Corrección propuesta:
  - Agregar `before` al conjunto comparado para las magnitudes que no dependen de la animación de entrada: `h` y `y` en el test de CLS, y `w` y `h` en ADV-0015-01. Dejar fuera `n`, o medir `n` de otra forma.
  - Corregir el comentario de `count-clock.ts:9-11` para que diga qué magnitud de `before` no sirve y por qué.
  - Comprobar después que M3 da rojo y que M2 sigue en verde.

### V6-0015-02: `runFor` sí cede el hilo entre timers; "siempre 1 ms después del arranque" no está garantizado

- Severidad: Info. Es un comentario y una frase del registro que describen mal el mecanismo; no encontré un resultado incorrecto.
- Enfoque: H, con consecuencia posible en B.
- Veredicto: CONFIRMADO que `runFor` cede el hilo. PLAUSIBLE el impacto: no observé al observador de la página disparar dentro de un `runFor`.
- Ubicación:
  - `count-clock.ts:15-16`: "El IntersectionObserver de la página corre entre dos pasos (fuera de runFor, que no cede el hilo)".
  - Fila V5-0015-01 de `PR-0015.md`: "el primer cuadro de la cuenta llega siempre 1 ms después del arranque".
- Reproducción:
  - Fuente de Playwright 1.63 (`playwright-core/lib/coreBundle.js`, `_callFirstTimer`): después de cada timer hace `await new Promise((f) => this._embedder.setTimeout(f))`, que es una tarea real.
  - Sonda `v6-yield.spec.ts`: un timer falso a los 5 ms manda un mensaje por `MessageChannel`, que es una tarea real que el reloj no controla. El mensaje se procesa en el tick 5, dentro de `runFor(16)`, antes del timer de los 10 ms:

  ```text
  V6YIELD escritorio t0%16=4 timer5@5 mensaje@5 timer10@10 raf@12
  V6YIELD movil t0%16=7 timer5@5 mensaje@5 raf@9 timer10@10
  6 passed
  ```

- Impacto:
  - La página tiene sus propios bucles de `requestAnimationFrame`, así que dentro de un `runFor` hay timers y el hilo se cede.
  - Si el paso de renderizado que notifica al observador cae ahí, en un tick X entre T y T+16, `run()` toma `start = X`, y el primer cuadro llega en T+17 con t de hasta 16/1400, no 1/1400.
  - Por el cálculo de `16 - ticks % 16`, ese cuadro sigue cayendo solo en el paso siguiente, así que se mide igual y aislado. Por eso no lo clasifico como más que Info.
  - En la práctica, en las 20 corridas en que imprimí el tick, el observador disparó en la espera de 50 ms, con `ticks % 16 == 15`.
  - En cifras donde un valor de t = 16/1400 ya ocupara las mismas líneas que la final, una reserva tardía tipo M1 podría dejar de verse. No lo encontré en las cifras actuales.
- Corrección propuesta:
  - Corregir el comentario: `runFor` cede el hilo entre timers. Si el observador dispara dentro del paso, el primer cuadro llega en el paso siguiente, con t ≤ 16/1400.
  - Cambiar "siempre" en la fila del registro.
  - Opcional: anotar en el test el `performance.now()` del arranque, por ejemplo con un `IntersectionObserver` propio de solo lectura, y exigir que el primer cuadro medido sea el primero de la cuenta.

### V6-0015-03: `headers-server.mjs` se cae con reglas mal formadas, y `same-build.mjs` no da el mensaje claro que dice el registro

- Severidad: Info. Son configuraciones que Vercel rechaza, y el resultado es rojo, no verde falso.
- Enfoque: A y H.
- Veredicto: CONFIRMADO.
- Ubicación:
  - `apps/investor-site/tests/e2e/support/headers-server.mjs:40-41`: el `for` de reglas está fuera del `try`. Valida solo que `headers` sea una lista, no cada regla.
  - `same-build.mjs:51-61`: compara el cuerpo antes que las cabeceras.
  - Fila V5-0015-03 de `PR-0015.md`: "`same-build.mjs` hace lo mismo y aborta con mensaje claro".
- Reproducción. Un servidor nuevo por caso, `vercel.json` cambiado después de arrancar, una petición a `/`:

  ```text
  {"headers":[{"source":"/(.*)","headers":5}]}        [000] MUERTO  TypeError: number 5 is not iterable (headers-server.mjs:41:64)
  {"headers":[null]}                                  [000] MUERTO  TypeError: Cannot read properties of null (reading 'source')
  {"headers":[{"headers":[{"key":"X-A","value":"1"}]}]} [000] MUERTO TypeError: Cannot read properties of undefined (reading 'split')
  {"headers":[{"source":"/(.*)","headers":[null]}]}   [000] MUERTO  TypeError: Cannot read properties of null (reading 'key')
  {"headers":[{"source":"/(.*)","headers":[{"value":"1"}]}]} [000] MUERTO TypeError [ERR_INVALID_HTTP_TOKEN]: Header name must be a valid HTTP token ["undefined"]
  ```

  - El primer caso es el mismo `"headers": 5` que la corrección ya atiende en el nivel de arriba (500), pero dentro de una regla tumba el proceso.
  - `same-build.mjs` con el servidor nuevo vivo:

  ```text
  --- {"headers":5}
  same-build ABORTA: http://localhost:4322/documentos/arquitectura-y-seguridad/ no sirve el dist/ de /tmp/wt-v6/apps/investor-site/dist: detén el servidor que quedó abierto y vuelve a correr
  --- {"headers":[{"source":"/(.*)","headers":5}]}
  same-build ABORTA: fetch failed            (el servidor de 4322 murió con esa petición)
  ```

  - Con `"headers": 5`, el servidor responde 500 con la causa. Pero `same-build.mjs` compara primero el cuerpo y aborta culpando al `dist/` y a un "servidor que quedó abierto".
  - El mensaje claro de `expectedHeaders` (`vercel.json: "headers" no es una lista`) solo se alcanza con un servidor viejo que no lea `vercel.json` en cada petición.
- Impacto: un `vercel.json` a medio editar con la forma equivocada dentro de una regla hace que el servidor de 4322 muera a mitad de corrida. Es lo que V4-0015-02 quería evitar. Además, el mensaje de `same-build.mjs` manda a buscar la causa en el lugar equivocado.
- Corrección propuesta:
  - En `headers-server.mjs`, meter la iteración de reglas dentro del `try`, o validar cada regla (`source` texto, `headers` lista de `{key, value}`) y responder 500 con la causa.
  - En `same-build.mjs`, si 4322 responde con un estado distinto de 200, abortar con el estado y el cuerpo de la respuesta antes de comparar con `dist/`.
  - Ajustar la fila V5-0015-03.

## Lo que intenté sin encontrar problema

- La alineación del reloj (`ticks % 16 == 15`) se cumplió en todas las corridas: nunca saltó el `throw` de la línea 40.
- El primer cuadro medido es siempre el primero de la cuenta: tick del observador + 16, con t = 1/1400.
- Los dos números de cada rango arrancan en el mismo cuadro con el desplazamiento instantáneo del test.
- Con el arreglo, ninguna corrida dio rojo: 32, 90 (`--repeat-each 3`), 186 (E2E completo, 6 saltados) y 20 + 8 de las sondas.
- `main` en rojo 8 de 8 con los mismos mensajes del registro (`alturas 207/137`, `141/104`).
- La cuenta apagada da rojo con mensaje en ~40 s, sin timeout.
- M3 con `paddingBottom`: los 8 tests dan rojo (el salto ocurre al soltar la caja), así que la medida después de la cifra final sí funciona.
- Con el arreglo, `before` coincide con la última muestra en `w`, `hh`, `kh` e `y` en las 5 cifras y los dos proyectos.
- `headers-server.mjs` con `{}`, `headers: null`, regla sin `headers` o `headers` no lista en el nivel de arriba: responde 200 o 500 y no se cae. `same-build.mjs` no aborta con `{}` ni con una regla sin `headers`.
- `pnpm check`: 0 errores. `pnpm test`: 164 pasan.
- Los encabezados de `adv4.spec.ts` y `adv-0015.spec.ts` coinciden con el código: no mencionan ya `zero`, comparan solo `samples` y "contó" se calcula con `samples`.

## Lo que no pude probar

- **Un fallo de M2 sin explicar**: en la primera corrida con M2 (`--repeat-each 3`) hubo `1 failed, 23 passed`. Filtré la salida solo con el recuento y no guardé cuál falló ni con qué mensaje. En 136 corridas más del E2E (`--repeat-each 3`, 4, 4 y 6 con 8 workers) y 40 de la sonda no se repitió. No sé si fue un rojo por M2 o un fallo de tiempo. Con el arreglo no hubo ningún fallo en 308 corridas.
- El comportamiento en un runner de GitHub y el CI de `6564f17`.
- Que el observador de la página dispare dentro de un `runFor` en el sitio real (V6-0015-02). Solo mostré que `runFor` cede el hilo.
- Una mutación con un salto de menos de dos cuadros (límite documentado de V3-0015-02).
- Stryker: no lo volví a correr. `figure-box.ts` no cambió.
- Un desplazamiento gradual del usuario, en el que los dos números de un rango podrían arrancar en cuadros distintos. El test siempre usa un desplazamiento instantáneo. Según `v6-halfshort.spec.ts`, para M1 el orden no cambia nada en las cifras actuales.
