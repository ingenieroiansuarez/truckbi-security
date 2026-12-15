# Verificador 4 de PR-0015

- PR: #15, rama `claude/project-thread-lfnzfr`, commit `92e64b1`.
- Rol: verificador nuevo. No soy el autor ni ninguno de los adversarios o verificadores anteriores. No recibí el razonamiento del autor; leí el registro (`docs/revisiones/PR-0015.md`), los informes literales (adversario 1, verificadores 1 y 2) y el diff `origin/main...HEAD`.
- Copia de trabajo: `/tmp/wt-v4` (worktree en `92e64b1`). No modifiqué código de producción de forma permanente. Para las mutaciones cambié `src/pages/index.astro` de forma temporal y lo restauré con `git checkout` (el `dist/index.html` reconstruido al final tiene el mismo md5 que al principio, `a8e1f38c…`).
- Fecha: 2026-12-15.

## Entorno y una nota previa

- El puerto 4321 estaba ocupado por un `astro preview` de otra sesión (PID 9564, cwd `/home/claude/truckbi-security/apps/investor-site`). No lo toqué.
- Por eso levanté mis propios servidores en puertos distintos: `astro preview --port 4341 --ignore-lock` (PID 17000), `headers-server.mjs 4342` (PID 17751) y el `headers-server.mjs` de `origin/main` en 4343 (PID 17097).
- Corrí los E2E con una config propia igual a la del repo salvo `baseURL` en 4341, sin `webServer` ni `globalSetup`. Para `same-build.mjs` usé una copia que solo cambia los dos puertos por variables de entorno (`diff`: líneas 51 y 58). Antes de cada corrida comprobé que el md5 del `/` servido en 4341 fuera igual al de `dist/index.html`.
- Un intento fallido: `pnpm preview --port 4341` agrega un segundo `--port` al script, y `astro preview` arrancó en segundo plano en 4322 (PID 16892, mío). Lo detuve por PID en cuanto lo vi. Dejó `apps/investor-site/.astro/preview.log`, que git ignora.
- Mis sondas quedan en `docs/revisiones/PR-0015/verif4/`: `v4.playwright.config.ts`, `support/v4-same-build.mjs`, `support/v4-old-headers-server.mjs`, `e2e/v4-dump.spec.ts`, `e2e/v4-realclock.spec.ts` y `run-same-build.sh`. Las moví fuera de `apps/investor-site` porque `astro check` las incluye (con ellas daba 2 errores de tipos de `process`). Para volver a correrlas hay que copiarlas a sus rutas originales: la config en `apps/investor-site/`, `support/*` en `tests/e2e/support/` y los specs en `tests/e2e/v4/`.

## Resumen

| Fila | Veredicto |
|---|---|
| ADV-0015-03 | **VERIFICADO**. Con el servidor ajeno real en 4321, el E2E aborta en el `globalSetup`. Queda un hueco menor en las cabeceras de `/_astro/` (V4-0015-03). |
| V1-0015-03 | **VERIFICADO** en local: 32 de 32 en verde con el arreglo, 8 de 8 en rojo sin él y rojo con mensaje si la cuenta no arranca. No lo probé en un runner de GitHub. |
| V2-0015-01 | **VERIFICADO**, con el servidor viejo y con el nuevo. |
| V2-0015-03 | **VERIFICADO**. |
| V3-0015-01 | **VERIFICADO** en lo que describe. Abre un hueco nuevo: el estado de t=0 se mide después del primer cuadro de la página (V4-0015-01). |
| V3-0015-02 | **VERIFICADO**. |
| V3-0015-03 | **VERIFICADO**. Leer `vercel.json` en cada petición introduce V4-0015-02. |
| V3-0015-04 | **VERIFICADO**. |
| V3-0015-05 | **PARCIAL**: quedan comentarios que contradicen a `count-clock.ts` (V4-0015-04). |

Hallazgos nuevos:

| ID | Severidad | Enfoque | Veredicto | Título |
|---|---|---|---|---|
| V4-0015-01 | Baja | B | CONFIRMADO | El estado de t=0 se mide después de que la página ya reservó la caja en su primer cuadro. Una reserva tomada en ese cuadro escapa casi siempre. |
| V4-0015-02 | Info | A | CONFIRMADO | `headers-server.mjs` se cae con un `vercel.json` inválido a mitad de corrida. |
| V4-0015-03 | Info | B | CONFIRMADO | `same-build.mjs` solo compara cabeceras en rutas `.html`; la regla de `/_astro/` (`Cache-Control`) no se comprueba. |
| V4-0015-04 | Info | H | CONFIRMADO | Los encabezados de los specs dicen "una por cuadro" y "lo que se mide no cambia", y el registro dice que "contó" exige ver un valor menor al 10 %. Las tres cosas ya no son ciertas. |
| V4-0015-05 | Info | B | CONFIRMADO | El estado sintético de t=0 pone en 0 todos los números de la cifra, incluido el que la página no cuenta (`mvp`: "0 de 0"). La página nunca muestra ese estado. |

## Evidencia por fila

### ADV-0015-03: VERIFICADO

- Caso original, con el servidor ajeno real (PID 9564, otro árbol) en 4321 y la config del repo, sin cambios:

  ```text
  $ cd /tmp/wt-v4/apps/investor-site && NO_PROXY=localhost,127.0.0.1 npx playwright test --trace off -g "CLS, costos" --project escritorio
  Error: http://localhost:4321/ no sirve el dist/ de /tmp/wt-v4/apps/investor-site/dist: detén el servidor que quedó abierto y vuelve a correr
     at support/same-build.mjs:56
  ```

- Con mis servidores, que sirven este `dist/`, `same-build` no aborta (`bash run-same-build.sh 4341 4342` → `same-build: OK, no aborta`).
- Las cabeceras se cubren en V2-0015-01 y V3-0015-03. Hueco que queda: V4-0015-03.

### V1-0015-03: VERIFICADO (en local)

- Con el arreglo (md5 servido = `dist/index.html` = `a8e1f38c…`):

  ```text
  $ NO_PROXY=localhost,127.0.0.1 npx playwright test -c v4.playwright.config.ts --trace off -g "CLS|ADV-0015" --workers 4
    32 passed (1.7m)
  ```

- Sin el arreglo (`index.astro` de `origin/main`, reconstruido, md5 servido = `dist` = `e38c9ccb…`): `8 failed, 24 passed (1.7m)`. Fallan el CLS y ADV-0015-01 de `costos` y `presupuesto-hardware`, en escritorio y en móvil. Mensajes:
  - `presupuesto-hardware: alturas 207/137 lede.top 439/369 textos US$70 a US$185 | US$0 a US$0 | US$312 a US$823`
  - `costos: alturas 104/141 lede.top 470/507 textos $10 M a $25 M | $0 M a $0 M | …` (móvil)
  - `presupuesto-hardware: ancho 1184 alto 584/514 siguiente 15643/15574 key.h 207/137 …`
- Con la cuenta desactivada (`if (false && !calm && …)`) caen los 4 tests de `costos`, con su mensaje y no por timeout: `costos: la cifra no contó mientras se medía` y `costos: no contó`, en 38 s cada uno, con 4 workers.
- No probado: el runner de GitHub, donde nació el fallo (run 49597273386).

### V2-0015-01: VERIFICADO

Quité `frame-ancestors 'none'` de `vercel.json` (`grep -c frame-ancestors vercel.json` → 0):

- Servidor viejo (el `headers-server.mjs` de `origin/main` en 4343, arrancado antes del cambio): `same-build ABORTA: http://localhost:4343/documentos/arquitectura-y-seguridad/ no sirve la cabecera content-security-policy del vercel.json actual: reinicia headers-server.mjs y vuelve a correr`.
- Servidor nuevo (4342, arrancado antes del cambio): `same-build: OK` porque ya sirve la CSP sin `frame-ancestors` (lo comprobé con `curl -D -`).
- Con un `headers-server.mjs` nuevo en 4322, el test de la CSP da `2 failed` con `Expected substring: "frame-ancestors 'none'"`. Con `vercel.json` restaurado da `2 passed`. Comando: `npx playwright test -c v4.playwright.config.ts --trace off tests/e2e/robustness.spec.ts -g "CSP"`.
- Restauré `vercel.json` y comprobé que su md5 es igual al de la copia original (`02c41430…`); `git diff` vacío.

### V2-0015-03: VERIFICADO

- La fila de ADV-0015-03 en `PR-0015.md` describe `same-build.mjs` y las 6 páginas.
- ADV-0015-02 lleva `test.slow()` (`adv-0015.spec.ts:45`).
- El encabezado del spec ya no dice "único cambio" (`grep "único cambio"` solo lo encuentra en una línea del registro que habla de otra cosa).

### V3-0015-01: VERIFICADO

- `count-clock.ts` mide un estado con los números en 0 antes de avanzar el reloj.
- Sin el arreglo, el caso que el verificador 3 describió (`presupuesto-hardware` en escritorio) ahora falla. La muestra que lo delata es la sintética: `US$70 a US$185` mide 207 y `US$0 a US$0` mide 137.
- El orden del mensaje lo confirma: el conjunto de alturas empieza en 207 (primer cuadro real, `US$70 a US$185`) y el 137 aparece con la muestra sintética.
- Ese estado existe en un navegador de verdad. Con el reloj real (`v4-realclock.spec.ts`), el primer cuadro de la cuenta fue `US$0 a US$0` o `$0 M a $0 M` en 6 de 16 corridas. Esa corrida fue con el build de la mutación M1 de V4-0015-01, que no cambia el texto de la cuenta, solo cuándo se reserva la caja.
- Hueco nuevo: V4-0015-01.

### V3-0015-02: VERIFICADO

- `count-clock.ts:46-55`: pasos de 32 ms, hasta 50, y corta en la segunda muestra igual a la cifra final (`++done > 1`).
- El volcado (`v4-dump.spec.ts`, tomado con el build de M1, cuya liberación de la caja es la misma que la del PR) muestra muestras cada dos cuadros. Por ejemplo, `mvp` da 25 muestras y las dos últimas ya no tienen `min-height` ni `data-counting`. La medida después de soltar la caja existe.
- El límite (un salto de menos de dos cuadros puede no verse) está documentado en el encabezado. No construí una mutación de un solo cuadro.

### V3-0015-03: VERIFICADO

Quité la línea de `Referrer-Policy` de `vercel.json`:

- Servidor viejo (4343): `same-build ABORTA: …/documentos/arquitectura-y-seguridad/ manda la cabecera referrer-policy, que el vercel.json actual no declara: …`.
- Servidor nuevo (4342): no aborta, porque ya no la manda.
- Caso inverso, que no estaba en el registro: agregué `X-Frame-Options: DENY` a `vercel.json`. Con el servidor viejo aborta con `no sirve la cabecera x-frame-options del vercel.json actual`.
- Defecto nuevo de esta corrección: V4-0015-02.

### V3-0015-04: VERIFICADO

- `grep -n "sin cambios\|24/24\|11 fallan\|3 intentos"` en `PR-0015.md` encuentra solo la fila de V3-0015-04, que cita esas frases, y la de V2-0013-CI-01, que dice "los 3 intentos … se cambiaron después".
- Los conteos del registro coinciden con los míos: 32 de 32 con el arreglo y 8 fallan sin él, que son los mismos 8 tests.

### V3-0015-05: PARCIAL

- `test.slow()` está en los dos tests partidos por cifra y en ADV-0015-02. El cálculo "1,4 s a 32 ms: 44 pasos" es correcto.
- Quedan comentarios que contradicen a `count-clock.ts`: ver V4-0015-04.
- El tope que dice `count-clock.ts:31` ("en una máquina cargada, 25 a 30 s") se quedó corto aquí: el test completo con la cuenta desactivada tardó 38 s, con 4 workers. Sigue dentro de los 90 s de `test.slow()`.

## Hallazgos nuevos

### V4-0015-01: el estado de t=0 se mide después de que la página reservó la caja en su primer cuadro

- Severidad: Baja. Es un test del sitio para inversionistas, no del sistema del camión. Pero es la misma clase de defecto que V2-0013-CI-01: un salto real que el E2E no ve.
- Enfoque: B.
- Veredicto: CONFIRMADO.
- Ubicación: `apps/investor-site/tests/e2e/support/count-clock.ts:32-45`.
  - La muestra sintética se escribe y se mide después de que el bucle de detección ya corrió el primer cuadro de la página (`runFor(16)` hasta que el texto cambia).
  - Por eso mide el texto de t=0 con la caja que la página dejó tras ese cuadro, no con la caja que tendría un cuadro de t=0 real.
  - Además, qué texto tiene el primer cuadro depende de en qué punto de los 16 ms del reloj falso disparó el `IntersectionObserver`. No es determinista.
- Reproducción. Mutación M1 en `index.astro`: reservar la caja dentro del primer cuadro, después de escribir el texto, y no antes de la cuenta.

  ```diff
  -        if (box) reserveBox(box);
  +        let first = true;
           const start = performance.now();
           const frame = (now: number) => {
             const t = (now - start) / 1400;
             el.textContent = figureAt(parts, …);
  +          if (first && box) { reserveBox(box); first = false; }
  ```

  - Con el build servido (md5 `9b1998ce…`), primera corrida de `-g "CLS|ADV-0015-01" --workers 4`: `2 failed, 28 passed`. Solo `costos` en móvil.
  - Segunda corrida, `-g "CLS, (costos|presupuesto)|ADV-0015-01.*(costos|presupuesto)" --repeat-each 3 --workers 4`: `24 passed`. Ninguna detección.
  - Con el reloj real (`v4-realclock.spec.ts`, `--repeat-each 4`), la misma mutación sí salta en un navegador: `costos movil alturas=141/104` en 2 de 4 corridas (`$4 M a $11 M|104` y `$0 M a $0 M|104`).
  - En total, el E2E vio la mutación en 2 de 32 corridas de los tests afectados.
- Impacto: una forma plausible de romper el arreglo (tomar la medida de la caja un cuadro tarde) mueve la lede en un navegador real y deja el E2E en verde casi siempre. Con el código actual (`reserveBox` antes de `requestAnimationFrame`) no hay salto. El hueco es de la red de seguridad, no del sitio.
- Corrección propuesta (no la apliqué):
  1. Después de llevar la cifra a la vista, esperar tiempo real a que el `IntersectionObserver` dispare, con el reloj todavía detenido.
  2. Poner los números en 0 y medir antes del primer `runFor`. Así se mide el t=0 con la caja tal como la deja `run()`, antes de cualquier cuadro de la página.
  3. Para saber si el observador ya disparó sin depender del mecanismo del sitio: hacer después un `runFor(16)` y exigir que el texto haya cambiado. Si no cambió, se repite.
  4. Opcional: medir cada 16 ms (un cuadro) en los primeros 100 ms de la cuenta.

### V4-0015-02: `headers-server.mjs` se cae con un `vercel.json` inválido a mitad de corrida

- Severidad: Info. Falla en rojo, no en verde falso.
- Enfoque: A.
- Veredicto: CONFIRMADO.
- Ubicación: `apps/investor-site/tests/e2e/support/headers-server.mjs:11` y `:29`. Es nuevo de V2-0015-01 y V3-0015-03: `readConfig()` corre dentro del manejador de cada petición, sin `try`.
- Reproducción:

  ```text
  $ echo '{ "headers": [' > vercel.json; curl -s --noproxy '*' -o /dev/null -w "%{http_code}\n" http://localhost:4342/
  000
  $ tail /tmp/v4-headers.log
      at JSON.parse (<anonymous>)
      at readConfig (file:///tmp/wt-v4/apps/investor-site/tests/e2e/support/headers-server.mjs:11:31)
      at Server.<anonymous> (file:///tmp/wt-v4/apps/investor-site/tests/e2e/support/headers-server.mjs:29:22)
  ```

  El proceso 16845 murió. Antes del cambio, un `vercel.json` inválido solo fallaba al arrancar.
- Impacto: si un editor guarda `vercel.json` a medias durante una corrida local, el servidor de 4322 muere. Los tests de cabeceras que quedan fallan con conexión rechazada, lejos de la causa.
- Corrección propuesta: atrapar el error de `readConfig()` y responder 500 con un mensaje claro, sin matar el proceso.

### V4-0015-03: `same-build.mjs` no compara las cabeceras de `/_astro/`

- Severidad: Info. Hoy ningún E2E comprueba `Cache-Control` (`grep -rn -i "cache-control\|_astro" tests/e2e/*.ts` → nada), así que no hay un test que quede en verde falso.
- Enfoque: B.
- Veredicto: CONFIRMADO.
- Ubicación: `apps/investor-site/tests/e2e/support/same-build.mjs:49-72`. Solo pide las rutas `.html` del build, y la regla `/_astro/(.*)` de `vercel.json` nunca coincide con ellas.
- Reproducción con el servidor viejo (4343):
  - Quité la regla `/_astro/(.*)` de `vercel.json`: `same-build: OK, no aborta`, y 4343 sigue mandando `Cache-Control: public, max-age=31536000, immutable` en `/_astro/…`.
  - Cambié el valor a `no-store`: `same-build: OK, no aborta`.
- Impacto: queda el mismo hueco de ADV-0015-03 y V2-0015-01 para una regla de cabeceras que no es de páginas. Con `headers-server.mjs` nuevo no pasa, porque lee `vercel.json` en cada petición.
- Corrección propuesta: pedir además un archivo de `dist/_astro/` en 4322 y comparar sus cabeceras con `expectedHeaders`.

### V4-0015-04: comentarios y registro que ya no describen lo que hacen los tests

- Severidad: Info.
- Enfoque: H.
- Veredicto: CONFIRMADO.
- Ubicación y cita:
  - `tests/e2e/adv-0015.spec.ts:2-3` y `tests/e2e/adv4.spec.ts:7-8` dicen que las muestras se toman "una por cuadro". `count-clock.ts:13-14` y `:46` dicen otra cosa: una cada 32 ms, dos cuadros.
  - `adv-0015.spec.ts:6` dice "Lo que se mide y la aserción no cambian". Desde V3-0015-01 el test mide además un estado que escribe el propio test (los números puestos en 0). Ninguno de los dos encabezados lo menciona, y es un cambio a un test adoptado del adversario (V2-0015-02, decide ian).
  - `PR-0015.md`, fila V2-0013-CI-01, y `adv4.spec.ts:6-7` dicen que "contó" exige ver un valor menor al 10 % del final. Con la muestra sintética, `values` siempre tiene un 0 en cuanto el texto cambia una vez, así que esa condición ya no agrega nada. "Contó" pasa a significar "el texto dejó de ser el final al menos una vez". No es un defecto de detección (con la cuenta desactivada los tests siguen en rojo), pero el registro y el encabezado describen una garantía que ya no existe.
- Corrección propuesta: actualizar los dos encabezados y la fila. Si se quiere conservar la garantía del 10 %, calcular `counted` solo sobre las muestras reales.

### V4-0015-05: la muestra sintética crea un estado que la página nunca muestra

- Severidad: Info.
- Enfoque: B.
- Veredicto: CONFIRMADO.
- Ubicación: `count-clock.ts:42-44`. La regex `/\d[\d.,]*/g` pone en 0 todos los números del `[data-count]`. `parseFigure` (`src/lib/figures.ts`) solo cuenta el primero.
- Reproducción (`v4-dump.spec.ts`, `V4_IDS=mvp`), en escritorio: `["0 de 26|105|…", "0 de 0|105|…", "0 de 26|105|…", "1 de 26|105|…", …]`. La página arranca en "0 de 26"; "0 de 0" lo escribe solo el test.
- Impacto: hoy ninguno, porque la reserva de la caja lo absorbe y `mvp` pasa. Pero el test exige estabilidad en un estado que no existe. Una corrección legítima distinta (por ejemplo, reservar solo el ancho del número que cuenta) podría dar rojo falso. Eso contradice lo que promete el encabezado de `count-clock.ts`: "No depende de cómo el sitio evita el salto".
- Corrección propuesta: poner en 0 solo el primer número de cada `[data-count]`, que es lo que hace `figureAt(parts, 0)`.

## Otros comandos y resultados

- `pnpm check` en el árbol del PR, sin mis sondas: `Result (55 files): - 0 errors`.
- `pnpm test`: `Test Files 8 passed (8)`, `Tests 164 passed (164)`.
- `git -C /tmp/wt-v4 diff --stat`: vacío al terminar. Sin seguimiento solo quedan `apps/investor-site/node_modules` (el enlace previo) y `docs/revisiones/PR-0015/verif4/`.
- Procesos detenidos por PID, todos míos: 17000 (astro preview 4341), 17751 (headers 4342), 17097 (headers viejo 4343), 17268 (headers 4322) y 16892 (preview en segundo plano por error). 16845 había muerto en V4-0015-02. El PID 9564 de la otra sesión sigue vivo.

## Lo que intenté sin encontrar problema

- `same-build.mjs` con un servidor de otro árbol en 4321: aborta.
- Quitar una cabecera, quitar una directiva de la CSP o agregar una cabecera nueva en `vercel.json` con un servidor viejo: aborta en los tres casos. Con el servidor nuevo, el cambio llega a los tests y el de la CSP se pone rojo.
- `figure-box.ts` en el flujo real: con el arreglo, la altura no cambia en ninguna cifra (32 de 32). En el volcado, que se tomó con M1, `min-height` y `data-counting` se quitan al terminar.
- El estado de t=0 existe con el reloj real (6 de 16 primeros cuadros en 0, con el build de M1), así que la muestra sintética no inventa ese estado para `costos` y `presupuesto-hardware`. Sí lo inventa para `mvp` (V4-0015-05).
- La cuenta desactivada no deja ningún test en verde ni lo corta por timeout.

## Lo que no pude probar

- El E2E completo con la config del repo: 4321 lo ocupa el servidor de otra sesión, que no detuve. Las corridas de este informe se limitan a los tests de CLS, `adv-0015.spec.ts`, el de la CSP de `robustness.spec.ts` y mis sondas, con config propia en 4341/4342.
- El comportamiento en un runner de GitHub (V1-0015-03 nació allí) y el CI de `92e64b1`.
- Stryker: no lo volví a correr; `figure-box.ts` no cambió desde que lo verificó el verificador 1.
- Una mutación con un salto de menos de dos cuadros (el límite documentado de V3-0015-02).
- No tengo el informe del verificador 3: tomé sus hallazgos de las filas que escribió el autor en el registro.
