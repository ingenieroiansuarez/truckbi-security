# Verificador 5 de PR-0015

- PR: #15, rama `claude/project-thread-lfnzfr`, commit `2789861`.
- Rol: verificador nuevo. No soy el autor ni ninguno de los adversarios o verificadores anteriores. No recibí el razonamiento del autor. Leí `CLAUDE.md`, `PRUEBAS_ADVERSARIALES.md` (formato y severidades), el registro `docs/revisiones/PR-0015.md`, el informe literal del verificador 4 y `git diff 92e64b1..HEAD`. Los archivos de código que cambiaron desde `92e64b1` son `count-clock.ts`, `headers-server.mjs`, `same-build.mjs`, `adv4.spec.ts` y `adv-0015.spec.ts`. `playwright.config.ts`, `index.astro`, `figure-box.ts`, `figures.ts` y `vercel.json` no cambiaron desde `92e64b1`.
- Copia de trabajo: `/tmp/wt-v5` (worktree en `2789861`).
- No cambié código de producción de forma permanente. Para las mutaciones edité `src/pages/index.astro` de forma temporal y lo restauré desde una copia: md5 `ac4a552d…` al principio y al final. El `dist/index.html` del arreglo tiene md5 `ebc61960…` antes y después de las mutaciones. `vercel.json` se restauró después de cada cambio (md5 `02c41430…`). `git diff` vacío al terminar.
- Fecha: 2026-12-15.

## Entorno

- 4321 y 4322 estaban libres (`curl` → `000`).
- Arranqué `pnpm build`, `pnpm preview` (astro en el PID 6229) y `node tests/e2e/support/headers-server.mjs 4322` (PID 6182). El 6182 murió en la prueba de V5-0015-03. Después usé el 21632 (nuevo), el 21665 (servidor "viejo", copia de la sonda del verificador 4) y el 21728 (nuevo).
- Todas las corridas de Playwright usaron la config del repo, con su `globalSetup` (`same-build.mjs`). Antes de cada corrida comprobé que el md5 del `/` servido en 4321 fuera igual al de `dist/index.html`.
- Al terminar detuve por PID solo mis procesos: 6229, 21728, 21632 y 21665. El 6182 ya estaba muerto. Borré los `dist/`, `coverage/` y `test-results/` que generé. Queda `apps/investor-site/.astro/`, que git ignora.
- Sondas en `docs/revisiones/PR-0015/verif5/`. Están fuera de `apps/investor-site` porque `astro check` las incluiría.
  - `e2e/v5-realclock-ro.spec.ts`: reloj real, `ResizeObserver` sobre la cabecera. Registra cada tamaño que el navegador pinta y no escribe en la página.
  - `e2e/v5-race.spec.ts` y `support/v5-count-clock.ts`: copia de `count-clock.ts` cuya espera previa de 300 ms se fija con `V5_WAIT`. Es la única diferencia (`diff`: línea 42).
  - `support/v5-zero-check.mts`: compara el estado de t=0 del test con `figureAt(parseFigure(x), 0)` en cada `[data-count]` del build.
  - Para correr los specs hay que copiarlos con `v5-count-clock.ts` a `apps/investor-site/tests/e2e/v5/`.

## Resumen

| Fila | Veredicto |
|---|---|
| V3-0015-05 | **VERIFICADO** (junto con V4-0015-04). |
| V4-0015-01 | **VERIFICADO** en lo que describe: la mutación M1 del verificador 4 da 24 de 24 en rojo. La corrección introduce un rojo falso (V5-0015-01) y una carrera que no está documentada (V5-0015-02). |
| V4-0015-02 | **VERIFICADO** para el caso del hallazgo (JSON inválido o archivo ausente). Queda un caso vecino: V5-0015-03. |
| V4-0015-03 | **VERIFICADO**. |
| V4-0015-04 | **VERIFICADO**. |
| V4-0015-05 | **VERIFICADO**. |

Hallazgos nuevos:

| ID | Severidad | Enfoque | Veredicto | Título |
|---|---|---|---|---|
| V5-0015-01 | Baja | B | CONFIRMADO | El estado de t=0 escrito antes del primer cuadro deja en rojo una implementación sin salto: reservar la caja al empezar el primer cuadro, antes de escribir el texto. |
| V5-0015-02 | Baja | B | CONFIRMADO (mecanismo) / PLAUSIBLE (frecuencia en CI) | Si el `IntersectionObserver` dispara mientras el test tiene la cifra en 0, la página cuenta de 0 a 0 y se queda en 0. El test da "no contó", un mensaje que culpa al sitio. Esta ventana no está en el límite documentado. |
| V5-0015-03 | Info | A | CONFIRMADO | `headers-server.mjs` todavía se cae con un `vercel.json` que es JSON válido pero no tiene `headers`, que es un `vercel.json` válido para Vercel. |

## Evidencia por fila

### V4-0015-01: VERIFICADO (con hallazgos nuevos)

- Con el arreglo, 32 de 32 en verde:

  ```text
  $ NO_PROXY=localhost,127.0.0.1 npx playwright test --trace off -g "CLS|ADV-0015" --workers 4 --reporter=line
    32 passed (1.8m)
  ```

- Mutación M1, la misma del verificador 4: reservar la caja dentro del primer cuadro, después de escribir el texto. El build servido tiene md5 `65d9fe6d…`.

  ```text
  $ NO_PROXY=localhost,127.0.0.1 npx playwright test --trace off -g "CLS, (costos|presupuesto)|ADV-0015-01.*(costos|presupuesto)" --repeat-each 3 --workers 4
    24 failed
  ```

  Ejemplos de mensajes:
  - `presupuesto-hardware: alturas 137/207 lede.top 369/439 textos US$0 a US$0 | …`
  - `costos: alturas 104/141 lede.top 470/507 …`
  - `costos: ancho 1184 alto 514/584 siguiente 16665 key.h 137/207 …`

  El registro dice 24 de 24 y se reproduce. El verificador 4 había visto 2 de 32.
- El límite documentado ("si el observador dispara entre la medida y el paso, el resultado es rojo") es correcto pero está incompleto: ver V5-0015-02.
- La corrección mide un estado que la página no puede pintar en ciertas implementaciones correctas: ver V5-0015-01.

### V4-0015-02: VERIFICADO

Con el servidor nuevo en 4322 (PID 6182):

```text
$ echo '{ "headers": [' > vercel.json; curl -s --noproxy '*' -w " [%{http_code}]\n" http://localhost:4322/
vercel.json no se puede leer: Unexpected end of JSON input [500]
$ curl … http://localhost:4322/_astro/x.js
vercel.json no se puede leer: Unexpected end of JSON input [500]
$ mv vercel.json /tmp/…; curl … http://localhost:4322/
vercel.json no se puede leer: ENOENT: no such file or directory, open '…/vercel.json' [500]
$ cp /tmp/v5-vercel.orig vercel.json; curl -D - … http://localhost:4322/
HTTP/1.1 200 OK
Content-Security-Policy: default-src 'self'; … frame-ancestors 'none'; …
```

El proceso siguió vivo (`ps -p 6182`) después de las tres respuestas 500. Caso vecino que sigue tumbando el servidor: V5-0015-03.

### V4-0015-03: VERIFICADO

Con el `same-build.mjs` real del PR, sin copia ni cambios, y un servidor viejo en 4322. El servidor viejo es la sonda del verificador 4, `verif4/support/v4-old-headers-server.mjs`, que lee `vercel.json` solo al arrancar (PID 21665).

```text
--- sin cambios:
same-build: OK, no aborta
--- Cache-Control de /_astro/ cambiado a no-store:
same-build ABORTA: http://localhost:4322/_astro/Assembly3D.5J2ji5Nk.js no sirve la cabecera cache-control del vercel.json actual: reinicia headers-server.mjs y vuelve a correr
--- regla /_astro/(.*) quitada:
same-build ABORTA: http://localhost:4322/_astro/Assembly3D.5J2ji5Nk.js manda la cabecera cache-control, que el vercel.json actual no declara: reinicia headers-server.mjs y vuelve a correr
```

Comando: `node -e 'import("./tests/e2e/support/same-build.mjs").then(m=>m.default()).then(()=>console.log("same-build: OK, no aborta"),e=>console.log("same-build ABORTA:",e.message))'`. Al final restauré `vercel.json` (md5 `02c41430…`).

### V4-0015-04: VERIFICADO

- `adv-0015.spec.ts:1-11` y `adv4.spec.ts:4-12` dicen "cada 32 ms (dos cuadros)" y describen el estado `zero` que escribe el test. `adv-0015.spec.ts` ya no dice "Lo que se mide y la aserción no cambian". Ahora dice que no cambian las magnitudes medidas ni la aserción.
- `counted` se calcula solo con `samples`, en `adv4.spec.ts:108-109` y en `adv-0015.spec.ts:35-36`. `zero` se agrega solo a los conjuntos de alturas, anchos y posiciones. Por eso la condición del 10 % vuelve a depender de valores que escribió la página.
- Con la cuenta desactivada (`if (false && !calm && …)`, build md5 `4f318670…`):

  ```text
  $ npx playwright test --trace off -g "CLS, costos|ADV-0015-01.*costos" --workers 4 --reporter=list
    "costos: la cifra no contó mientras se medía"  (x2)
    "costos: no contó"                              (x2)
    4 failed, entre 1.0m y 1.1m cada uno
  ```

  Fallan con su mensaje, no por timeout. El tope de "~60 s" del comentario (`count-clock.ts:43`) coincide: 60 a 66 s, dentro de los 90 s de `test.slow()` en local. El margen es de unos 24 s. En una máquina más cargada este camino de fallo podría terminar en timeout en vez de mensaje, pero seguiría en rojo.
- `grep` de las frases viejas ("una por cuadro", "único cambio", "Lo que se mide y la aserción", "25 a 30 s") en `tests/` y en `PR-0015.md`: ya no aparecen.

### V4-0015-05: VERIFICADO

La sonda `v5-zero-check.mts` (`node --experimental-strip-types …`) recorre los 13 `[data-count]` de `dist/index.html`:

```text
igual  "US$3.658" -> test "US$0" página "US$0"
igual  "$1.548 M" -> test "$0 M" página "$0 M"
igual  "18 meses" -> test "0 meses" página "0 meses"
igual  "4 de 26" -> test "0 de 26" página "0 de 26"
igual  "4.023" -> test "0" página "0"
…
13 cifras, 0 distintas
```

`mvp` queda en "0 de 26", no en "0 de 0". Con decimales en formato colombiano también coincide: `"2,5"` da `"0,0"` y `"US$3.658,5 M"` da `"US$0,0 M"` en los dos lados. Solo difiere en formatos que el sitio no usa (`"12.5"`, `"15."`, `"v2.0"`): ver "Lo que intenté".

### V3-0015-05: VERIFICADO

- `test.slow()` está en los dos tests partidos por cifra (`adv4.spec.ts`, `adv-0015.spec.ts:32`) y en ADV-0015-02.
- Los comentarios de tiempos coinciden con lo medido (ver V4-0015-04).
- Lo que el verificador 4 dejó en PARCIAL se completó con V4-0015-04.

## Hallazgos nuevos

### V5-0015-01: el estado de t=0 escrito antes del primer cuadro deja en rojo una implementación sin salto

- Severidad: Baja. Es un rojo falso, no un verde falso. Pero es en un test adoptado del adversario, con V2-0015-02 abierto (decide ian), y contradice lo que promete `count-clock.ts:5`: "No depende de cómo el sitio evita el salto".
- Enfoque: B.
- Veredicto: CONFIRMADO.
- Ubicación: `apps/investor-site/tests/e2e/support/count-clock.ts:44-53`. El estado `zero` se escribe y se mide después de que dispara el `IntersectionObserver` pero antes del primer `requestAnimationFrame` de la página.
  - Antes del primer cuadro, la página real siempre muestra la cifra final.
  - El primer texto corto aparece dentro del primer cuadro.
  - Por eso, una página que reserva la caja al empezar ese cuadro, antes de escribir, nunca pinta un estado corto sin reservar. El test, en cambio, sí lo fabrica.
- Reproducción. Mutación M2 en `index.astro`: igual a M1 pero reservando antes de escribir el texto.

  ```diff
  -        if (box) reserveBox(box);
  +        let first = true;
           const start = performance.now();
           const frame = (now: number) => {
             const t = (now - start) / 1400;
  +          if (first && box) { reserveBox(box); first = false; }
             el.textContent = figureAt(parts, …);
  ```

  - E2E del PR, build md5 `d147f97b…`, con `-g "CLS, (costos|presupuesto)|ADV-0015-01.*(costos|presupuesto)" --repeat-each 3 --workers 4`: `24 failed`. Ejemplos de mensajes: `presupuesto-hardware: alturas 137/207 lede.top 369/439 textos US$0 a US$0 | …` y `costos: ancho 1184 alto 514/584 …`.
  - Navegador real con la misma M2 (`v5-realclock-ro.spec.ts`, reloj real, `--repeat-each 4 --workers 1`): en 16 de 16 corridas, el `ResizeObserver` registró solo el tamaño inicial (`alturas=207 n=1` en escritorio, `alturas=141 n=1` en móvil). En ese tiempo la cuenta pasó por `US$0 a US$0` y `$0 M a $0 M`:

    ```text
    V5RO escritorio presupuesto-hardware alturas=207 n=1 textos=7 [US$3.658 a US$9.652 | US$0 a US$0 | US$321 a US$847 | …]
    V5RO movil costos alturas=141 n=1 textos=10 [$1.548 M a $3.858 M | $0 M a $0 M | $102 M a $254 M | …]
    16 passed
    ```

  - Control de sensibilidad de la sonda, con M1 y el mismo comando: `V5RO movil costos alturas=141/104 n=3` en 4 de 4 corridas. La sonda sí ve un salto real, así que la ausencia de cambios con M2 no se debe a que la sonda sea ciega.
- Impacto: una corrección legítima y sin salto en un navegador real (reservar la caja de forma perezosa, en el primer cuadro) queda en rojo de forma determinista, con un mensaje que afirma que la lede se movió. M1 y M2 difieren solo en el orden de dos líneas dentro del mismo cuadro, y el test no los distingue.
- Corrección propuesta: no fabricar un estado anterior al primer cuadro. Una opción que no depende del mecanismo del sitio:
  1. Medir la cabecera antes de que arranque la cuenta, con la cifra final, en un estado que pinta la página, y agregarla al conjunto que se compara.
  2. Medir justo después del primer cuadro de la página, sin escribir nada.

  M1 da rojo porque el primer cuadro pinta una caja corta distinta de la medida previa. M2 da verde porque el primer cuadro conserva la caja. Hay que comprobar que M1 sigue en rojo en 24 de 24 con este cambio, y que la regresión de `main` sigue en rojo en 8 de 8.

### V5-0015-02: la ventana en que la cifra está en 0 puede hacer que la página cuente de 0 a 0

- Severidad: Baja. Da rojo, no verde falso. Pero el mensaje culpa al sitio ("la cifra no contó"), y el escenario más probable es el de V1-0015-03: un runner cargado donde el navegador tarda en procesar el observador.
- Enfoque: B.
- Veredicto: CONFIRMADO el mecanismo, forzándolo. PLAUSIBLE su frecuencia en CI con la espera de 300 ms, que no medí allí.
- Ubicación: `count-clock.ts:44-56`, y el límite documentado en `count-clock.ts:16-17`.
  - Mientras el test tiene los `[data-count]` en 0 (entre la primera y la tercera `evaluate`), el navegador sigue corriendo pasos de renderizado reales.
  - Si en esa ventana el `IntersectionObserver` dispara, `run()` (`index.astro:1048`) hace `parseFigure("US$0")`, con valor 0.
  - La tercera `evaluate` devuelve el texto final, pero el primer cuadro de la página escribe `US$0` y, como `"US$0"` es igual a `formatFigure(parts, 0)`, la cuenta termina ahí y suelta la caja.
  - La cifra queda en 0 para siempre.
  - El comentario solo documenta otra ventana: que el observador dispare entre la medida y el paso.
- Reproducción con el arreglo (build `ebc61960…`), forzando la ventana: la copia `v5-count-clock.ts` con `V5_WAIT=0`, sin la espera previa.

  ```text
  $ V5_WAIT=0 NO_PROXY=localhost,127.0.0.1 npx playwright test --trace off tests/e2e/v5 --repeat-each 8 --workers 4
  V5RACE escritorio costos ROJO no-contó zero=$0 M a $0 M|137 first=$0 M a $0 M last=$0 M a $0 M
  V5RACE escritorio presupuesto-hardware ROJO no-contó zero=US$0 a US$0|137 first=US$0 a US$0 last=US$0 a US$0
  V5RACE escritorio costos ROJO no-contó zero=$0 M a $0 M|137 first=$0 M a $0 M last=$0 M a $0 M
  ```

  - En una corrida anterior de 24 (`--repeat-each 6`) salió 1 rojo: `movil costos ROJO no-contó`.
  - En total, 4 de 56 corridas en rojo, con la página correcta.
  - `last=` muestra que la cifra nunca vuelve a la final.
  - Con la espera de 300 ms del PR no lo vi en las corridas de arriba: 32 de 32 y 186 de 186.
- Impacto: en una máquina donde el observador tarda más de 300 ms, cada iteración del bucle abre otra vez la ventana. Un test de CLS correcto puede caer con "no contó" sin un defecto del sitio. Es la misma clase de rojo sin medir que motivó V1-0015-03.
- Corrección propuesta:
  1. Antes de escribir nada en la página, saber si la cuenta ya arrancó sin depender del mecanismo de la caja. Por ejemplo, registrar en el test, después de `goto` y antes del scroll, un `IntersectionObserver` propio con el mismo `threshold: 0.6` sobre los `[data-count]` de la cifra. Los observadores se notifican en orden de creación, así que, cuando el del test ve la intersección, el de la página ya corrió `run()`.
  2. Solo entonces escribir `zero`, si se conserva tras V5-0015-01.
  3. Documentar esta ventana en el límite del encabezado.

### V5-0015-03: `headers-server.mjs` se cae con un `vercel.json` válido sin `headers`

- Severidad: Info. Da rojo, no verde falso. El código del `for` ya existía en `origin/main`, pero la corrección de V4-0015-02 solo atrapa `readConfig()`.
- Enfoque: A.
- Veredicto: CONFIRMADO.
- Ubicación: `apps/investor-site/tests/e2e/support/headers-server.mjs:38`. El `for (const rule of config.headers)` y el `rule.headers` interior están fuera del `try`. Lo mismo pasa en `same-build.mjs:24`, que aborta con un `TypeError` sin explicación.
- Reproducción, con el servidor nuevo (PID 6182):

  ```text
  $ echo '{}' > vercel.json; curl -s --noproxy '*' -w " [%{http_code}]\n" http://localhost:4322/
   [000]
  $ ps -p 6182 -o pid,cmd
   6182 [node] <defunct>
  $ head /tmp/v5-headers.log
  TypeError: config.headers is not iterable
      at Server.<anonymous> (file:///tmp/wt-v5/apps/investor-site/tests/e2e/support/headers-server.mjs:38:29)
  ```

  `vercel.json` restaurado (md5 `02c41430…`) y servidor reiniciado (PID 21632).
- Impacto: un `vercel.json` sin `headers`, o con una regla sin `headers`, es una configuración válida para Vercel. Con ella, el servidor de 4322 muere a mitad de corrida y los tests de cabeceras fallan con conexión rechazada, lejos de la causa. Es justo lo que V4-0015-02 quería evitar.
- Corrección propuesta:
  - Meter la iteración de reglas dentro del `try`, o validar la forma con `Array.isArray(config.headers)`, y tratar una regla sin `headers` como vacía.
  - En `same-build.mjs`, usar `config.headers ?? []` o abortar con un mensaje claro.

## Otros comandos y resultados

- `pnpm check` (sin sondas dentro de `apps/investor-site`): `0 errors, 0 warnings, 2 hints`.
- `pnpm test`: `Test Files 8 passed (8)`, `Tests 164 passed (164)`.
- E2E completo con la config del repo y sus `globalSetup`, 4 workers: `186 passed, 6 skipped (4.9m)`. Coincide con el registro.
- `git status` al terminar: solo `apps/investor-site/node_modules` (el enlace previo) y `docs/revisiones/PR-0015/verif5/`.

## Lo que intenté sin encontrar problema

- M1 en rojo 24 de 24 (el registro dice lo mismo).
- La cuenta desactivada no deja ningún test en verde ni lo corta por timeout en local (60 a 66 s con 90 s de tope).
- `same-build.mjs` con un servidor viejo: aborta si cambia o desaparece la regla de `/_astro/`, y no aborta si no hay cambios.
- `headers-server.mjs` con JSON truncado o sin archivo: 500 con la causa, sin caerse; al restaurar, 200 con la CSP completa.
- El estado `zero` coincide con `figureAt(parts, 0)` en las 13 cifras del build y en decimales de formato colombiano.
  - Difiere en formatos que el sitio no usa: `"12.5"` → test `"0"`, página `"0.5"`; `"15."` → `"0"` y `"0."`; `"v2.0"` → `"v0"` y `"v0.0"`.
  - Ocurre porque la regex de `count-clock.ts:49` (`\d[\d.]*`) es más amplia que `NUMBER` de `figures.ts:14`. Hoy no afecta a ninguna cifra, así que no lo registro como hallazgo.
- El límite documentado (observador entre la medida de `zero` y el paso) da rojo, como dice el comentario. La otra ventana es V5-0015-02.
- El texto de las cabeceras de los specs y de las filas V4-0015-04 y V2-0013-CI-01 coincide con el código.

## Lo que no pude probar

- El comportamiento en un runner de GitHub y el CI de `2789861`. No medí con qué frecuencia el observador tarda más de 300 ms allí (V5-0015-02).
- Stryker: no lo volví a correr. `figure-box.ts` no cambió desde el verificador 1.
- Una mutación con un salto de menos de dos cuadros (límite documentado de V3-0015-02).
- No reconstruí la versión de `origin/main` de `index.astro` para repetir el 8 de 8: los verificadores 3 y 4 ya lo hicieron, y las correcciones de este tramo no tocan esa parte.
- No tengo el informe del verificador 3. Para V3-0015-05 me basé en la fila del registro y en el informe del verificador 4.
