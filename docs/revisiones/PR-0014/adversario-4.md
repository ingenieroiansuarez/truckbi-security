# Informe adversarial: PR #14, diff `45be7fd..ce51e29`, enfoques A, B y H

**Revisor:** adversario 4 (subagente nuevo). **Copia de trabajo:** `/home/claude/wt-adv4` (worktree en `ce51e29`). **Tests y registros:** `/home/claude/wt-adv4/adv4/`. No hice commits ni push, y no toqué código de producción. Los PDF que regeneré para compararlos se devolvieron a su versión con `git checkout`.

## Comandos ejecutados y resultados reales

| Comando (en `apps/investor-site`) | Resultado |
|---|---|
| `pnpm install --frozen-lockfile` | OK |
| `pnpm test` | 6 archivos, 152 tests en verde. 100 % de líneas, ramas, funciones y sentencias en 9 archivos |
| `pnpm check` | 0 errores, 0 advertencias, 2 sugerencias (`adv4/check.log`) |
| `pnpm build` | OK (`adv4/build.log`) |
| `PDF_PORT=4353 pnpm docs:pdf` | OK. Huella `1334eca24e4c0c`, igual a la de `stamp.json`. El texto de los 5 PDF regenerados (`pdftotext -layout`) es **idéntico** al de los PDF del commit |
| `pnpm mutation` | 97,90 % global (umbral de 80 %). Por archivo: `figures.ts` 87,76 % (6 sobreviven), `doc-stamp.ts` 82,76 % (5 sobreviven), `highlights.ts` y `documents.ts` 100 % (`adv4/mutation.log`) |
| E2E del autor, copiados con el puerto 4352 (`adv4/pw.author.config.ts`) | 71 en verde, 1 omitido (`adv4/e2e-autor.log`) |
| E2E del adversario (`adv4/pw.adv4.config.ts`, `adv4/e2e/adv4-0014.spec.ts`) | Fallan los de los hallazgos ADV-0014-99, -100 y -101; pasan los controles (`adv4/e2e-adv4.log`) |

Servidores usados: 4351 (preview) y 4352 (cabeceras). Quedaron detenidos al terminar.

---

## Hallazgos

### ADV-0014-97 — Media — H — CONFIRMADO
**El sitio y los PDF afirman "1 sola dirección" y "0 órdenes enviadas al camión", pero la documentación define tres flujos firmados que van de la nube al equipo del camión.**

- **Ubicación:**
  - `src/data/highlights.ts:37`: `"0" … "órdenes enviadas al camión"`.
  - `src/data/highlights.ts:40`: `"1" … "sola dirección: las señales salen del camión y ninguna orden vuelve"`.
  - `DocBody.astro:168` y `index.astro:265`: "una sola dirección… ninguna orden vuelve a él".
  - Las cifras salen en la portada del Resumen ejecutivo y del Dossier (verificado con `pdftotext public/documentos/resumen-ejecutivo.pdf`).
- **Reproducción (cita contra cita):**
  - Sitio: «Cuatro piezas, y una sola dirección: las señales salen del camión, ninguna orden vuelve a él.»
  - ADR-0010, regla 5: «Solo un **operador** autenticado, por un canal remoto firmado (`channel: remote_signed`), puede emitir `close`. El incidente pasa a `RECOVERY`.» Ese cierre lo aplica el reducer del edge (ROADMAP, Sprint 3: «incluido el flujo de `incident.action` de ADR-0010 regla 5 en el edge»).
  - ADR-0010, regla 7: «Toda la configuración que afecta a estas reglas … llega firmada y versionada (`config.applied`)».
  - MVP_Y_FASES.md:86: «diseño de actualizaciones firmadas (OTA)».
  - El propio MVP 1 del sitio lista «Nube de prueba con ingesta idempotente y acciones firmadas».
- **Impacto:** la cifra principal de dos capítulos y de los PDF presenta como propiedad de la arquitectura algo que la arquitectura documentada no cumple: cierres del operador, configuración y OTA bajan al camión. Lo verdadero, y verificable en el núcleo, es más estrecho: no hay salida de actuación hacia el vehículo. Un inversionista técnico o un auditor lo detecta en la primera lectura de las ADR.
- **Corrección propuesta:** reformular como "0 salidas de actuación hacia el vehículo". Decir que hacia el equipo solo bajan acciones firmadas del operador, configuración firmada y actualizaciones firmadas, y que nada de eso puede actuar sobre el motor, las puertas, el CAN ni el Teltonika. Agregar una instantánea o un E2E que impida volver a escribir "una sola dirección".

### ADV-0014-98 — Media — H — CONFIRMADO
**Los PDF quitan la salvedad de ADV-0014-07 sobre el alcance de los tests y afirman en presente capacidades que todavía no existen.**

- **Ubicación:** `src/components/doc/DocBody.astro:177` y `:84-88` (resumen).
- **Reproducción (cita contra cita):**
  - Sitio, `index.astro`, bloque "Lo que Guardian nunca hace": «Hoy los tests verifican que el núcleo no tiene puertos de actuación; las verificaciones del puente con el Teltonika y del canal con la nube llegan con sus sprints.»
  - PDF "Arquitectura y seguridad" y Dossier: «El código no contiene un puerto para enviarle órdenes al camión, y un test de arquitectura lo verifica en cada cambio.» Ninguna parte de `DocBody` reproduce la salvedad (`grep -n "puente" DocBody.astro` no devuelve nada).
  - PDF "Resumen ejecutivo": «Decide en la cabina, sin depender de la nube, y avisa a un operador humano.» En presente, aunque la nube es la meta del Sprint 4, en curso, y la app del operador es del Sprint 7B (los propios PILLARS dicen «deberá llegar… meta del Sprint 4»).
- **Impacto:** reabre en el documento que se reenvía el hallazgo que el sitio ya corrigió. Un PDF circula sin el contexto del sitio.
- **Corrección propuesta:** sacar la salvedad a `content.ts` (por ejemplo `NEVER_NOTE`), usarla en `index.astro` y en `DocBody`, y pasar a futuro o a meta el "avisa a un operador". Agregar un test que exija la salvedad en `/documentos/arquitectura-y-seguridad` y en `/documentos/dossier-completo`.

### ADV-0014-99 — Baja — B (movimiento) — CONFIRMADO
**El gabinete 3D ignora la pausa global si el visitante la pulsa antes de que la escena cargue. Es el mismo defecto que ADV-0014-70, en código nuevo.**

- **Ubicación:** `src/components/Assembly3D.tsx:114-122`. `pagePaused` empieza en `false` y solo escucha el evento `guardian:hero-motion`. No lee `html[data-motion-paused]` ni el `aria-pressed` del botón al montar.
- **Reproducción:**
  - Comando: `npx playwright test -c ../../adv4/pw.adv4.config.ts --trace off -g "ADV-0014-99"`.
  - El test retrasa 2,5 s el chunk de `Assembly3D`, pulsa "Pausar animación" y compara dos capturas del lienzo separadas 1,5 s.
  - Con pausa antes de cargar: 8.662 píxeles cambian en escritorio y 21.608 en móvil.
  - Control con la pausa pulsada después de cargar: menos de 1.000 píxeles, el ruido del lienzo quieto, que en la medición directa fue de 134. Con la escena girando sin pausa: unos 6.000.
  - El botón local sigue diciendo "Pausar giro", sin pulsar.
- **Impacto:** la pausa global de WCAG 2.2.2 (ADV-0014-71/-92) no detiene este giro. El botón local sí permite pararlo, por eso la severidad es Baja.
- **Corrección propuesta:** iniciar `pagePaused` con `document.documentElement.hasAttribute("data-motion-paused")`, como se hizo en ADV-0014-70, y adoptar el E2E del adversario.
- **Defecto del test del autor:** el E2E "el giro del gabinete se puede pausar" (`robustness.spec.ts:53`) solo comprueba `aria-pressed`, no que el lienzo se detenga. La comparación exacta de capturas tampoco serviría: aun en pausa, el lienzo cambia unos 100 a 1.200 píxeles por ruido. Hace falta un umbral.

### ADV-0014-100 — Media — A y H — CONFIRMADO
**El caso guiado "Corte de energía sin conductor" enseña una regla falsa.**

- **Ubicación:** `src/components/SimDemo.tsx`, `STORIES[3].lesson`.
- **Reproducción (E2E `-g "ADV-0014-100"`, falla en escritorio y en móvil):**
  - Lección mostrada: «Dos evidencias independientes, sin conductor, escalan a alerta. La pérdida de señal sola no cuenta.»
  - El paso 1 del mismo caso dice: «Se pierde la señal celular: no cuenta como evidencia.» Queda una sola evidencia, el corte de energía.
  - El registro muestra R-005.
  - ADR-0016 §3: «Pánico (R-001), puerta desatendida (R-002…) y corte de energía desatendido (R-005) **no necesitan una segunda evidencia**.»
- **Impacto:** el simulador, que se presenta como demostración de las reglas reales, enseña lo contrario de R-005. Es la misma clase de error que ADV-0014-01/-02, que se trataron como Alta y Media.
- **Corrección propuesta:** «Con el vehículo desatendido, un corte de energía basta para escalar a alerta (R-005). La pérdida de señal no suma.» Agregar un test que compare la lección con la regla registrada.

### ADV-0014-101 — Baja — B (accesibilidad) — CONFIRMADO
**Los cinco PDF publicados no están etiquetados, y la página imprimible de la que salen no tiene landmarks.**

- **Ubicación:** `scripts/build-pdfs.mjs` (`page.pdf` sin `tagged: true` ni `outline: true`) y `src/layouts/DocLayout.astro:30-32` (`<body><slot/></body>`, sin `<main>`).
- **Reproducción:**
  - `pdfinfo public/documentos/*.pdf` da `Tagged: no` en los 5.
  - Las fuentes del texto principal son Type 3 (`pdffonts`).
  - axe con `best-practice` sobre `/documentos/dossier-completo` da `landmark-one-main (moderate): 1` y `region (moderate): 7`. El test `ADV-0014-101b` falla.
  - axe con WCAG 2.2 AA estricto sobre los otros 4 documentos: 0 violaciones.
- **Impacto:** las tablas de presupuesto y del roadmap del PDF llegan a un lector de pantalla sin estructura de encabezados ni de tablas (criterio 1.3.1 aplicado a documentos descargables). Faltan los marcadores del PDF.
- **Corrección propuesta:** `page.pdf({ …, tagged: true, outline: true })`, envolver el slot en `<main>` y agregar un test de artefacto que exija `/MarkInfo << /Marked true >>` en cada PDF.

### ADV-0014-102 — Baja — A — CONFIRMADO
**DESIGN.md dice que la cifra de cada capítulo nunca se escribe a mano. Tres están escritas a mano.**

- **Reproducción (cita contra cita):**
  - DESIGN.md (nuevo): «La cifra sale siempre de los datos (`highlights.ts`), nunca se escribe a mano.»
  - El comentario de `highlights.ts`: «Todas salen de content.ts y costs.ts».
  - Pero `highlights.ts:37,40,41` tiene `from: "0"`, `from: "1"` y `from: "6"` literales.
- **Impacto:**
  - "6 niveles" no está ligado a los `<h3>Nivel N` de `index.astro`: si se agrega o quita un nivel, ningún test falla. La instantánea solo congela el literal.
  - El PDF "Resumen ejecutivo" afirma «6 niveles, del software al tornillo», pero ningún PDF contiene esos seis niveles (`grep "Nivel" DocBody.astro` no devuelve nada).
- **Corrección propuesta:** derivar los niveles de una constante compartida (`LEVELS`) que usen `index.astro` y `highlights`, o corregir DESIGN.md y el comentario. En el resumen, no citar niveles que el documento no trae.

### ADV-0014-103 — Baja — H — CONFIRMADO
**"17 decisiones de arquitectura registradas" está desactualizado y ahora sale en los PDF.**

- **Ubicación:** `src/data/content.ts:183`, que se publica en el capítulo Avance y en los PDF Dossier y Roadmap.
- **Reproducción:** `ls docs/arquitectura/adr | grep -c '^00'` da **18** (0001 a 0017 y 0019; la 0018 se publica con el Sprint 4).
- **Corrección propuesta:** 18, o derivar la cifra con un test que cuente los archivos de `docs/arquitectura/adr`.

### ADV-0014-104 — Baja — H — CONFIRMADO
**"0 líneas de reglas cambian" contradice el roadmap de la Fase 3.**

- **Ubicación:** `src/components/PortsSwap.tsx`, `.ports-same`. Se muestra también con el modo «Fase 2 y 3: hardware real».
- **Reproducción (cita contra cita):** ROADMAP, Sprint C2: «ajuste de reglas con datos de modo sombra (cada cambio por PR, con escenario nuevo que reproduzca el caso real)».
- **Impacto:** promete a inversionistas que las reglas no cambiarán, cuando el plan prevé cambiarlas en la Fase 3. Lo defendible es que cambiar de adaptadores no cambia las reglas.
- **Corrección propuesta:** «Cambiar de adaptador no cambia ninguna regla».

### ADV-0014-105 — Baja — B — CONFIRMADO
**Ningún test del autor verifica que las cifras animadas respeten el movimiento reducido o la pausa.**

- **Ubicación:** `index.astro:929-953` (las guardas `!calm` y `data-motion-paused`).
- **Reproducción:**
  - `grep -rn "data-count\|key-" tests/e2e` solo encuentra "cada capítulo abre con su cifra, que termina en el valor real". Ese test pasa aunque el contador no corra nunca (el HTML ya trae el valor final) y no usa `reducedMotion`.
  - Por análisis: quitar `!calm &&` o la comprobación de `data-motion-paused` deja toda la suite del autor en verde. No ejecuté ese mutante.
  - Mis tests `ADV-0014-97a` y `-97b` vigilan el texto con un `MutationObserver` y **pasan** con el código actual. El comportamiento hoy es correcto; lo que falta es la regresión. El control `-97c` confirma que, sin reducción, las cifras sí cuentan.
- **Corrección propuesta:** adoptar `ADV-0014-97a/b/c` (`adv4/e2e/adv4-0014.spec.ts`).

### ADV-0014-106 — Baja — B — CONFIRMADO
**El test de frescura de los PDF no prueba que los PDF estén frescos. Solo prueba que `stamp.json` corresponde a las fuentes.**

- **Ubicación:**
  - `tests/artifacts/pdf-freshness.test.ts` y `src/lib/doc-stamp.ts` (`STAMP_PATHS`).
  - README: «un test unitario falla si los PDF quedaron viejos».
  - `scripts/build-pdfs.mjs:3` cita `tests/unit/documents.test.ts`, que no existe.
- **Reproducción:**
  - `STAMP_PATHS` no incluye `scripts/build-pdfs.mjs`, que tiene el pie de página y las opciones de impresión, ni la fuente remota de Google Fonts.
  - Cambiar el pie o las opciones deja el test en verde con PDF viejos.
  - Nada liga los bytes de los PDF a la huella: `stamp.json` se puede regenerar sin regenerar los PDF.
- **Verificación hecha:** hoy los 5 PDF corresponden al build actual. Los regeneré y el texto coincide byte a byte con `pdftotext`.
- **Corrección propuesta:**
  - Agregar `scripts/build-pdfs.mjs` a `STAMP_PATHS`.
  - Guardar en `stamp.json` el SHA-256 de cada PDF y comprobarlo en el test.
  - Corregir el comentario y el README.

### ADV-0014-107 — Info — B — CONFIRMADO
**Mutantes que sobreviven en código nuevo y muestran huecos de los tests de `figures.ts`** (`adv4/mutation.log`).

- `NUMBER = /(\d(?:\.\d{3})+|\d+)…/` sobrevive. Ningún test usa una cifra con 2 o 3 dígitos antes del primer punto, como «US$12.000». Con el mutante, esa cifra se leería como 12 y sufijo ".000".
- `toLocaleString("es-CO", {})` sobrevive. No hay caso con ceros decimales finales, como «4,50».
- `t >= 1` → `t > 1` o `false` sobreviven, porque son casi equivalentes.
- En `doc-stamp.ts`, los mutantes del comparador del `sort` son equivalentes mientras las rutas sean únicas.
- **Corrección propuesta:** agregar casos «US$12.345», «$123.456 M» y «4,50».

---

## Lo que intenté y no dio hallazgo

- **Veracidad de las cifras derivadas:** US$3.658 a 9.652, $1.548 M a $3.858 M (1.346 × 1,15 y 3.215 × 1,20), 15 a 18 meses, «4 de 26» sprints (13 + 7 + 6 contra ROADMAP; terminados: 0 a 3), 4.023 tests (SPRINT-03.md:29), 4 beneficios y 5 de 7 capacidades (cuenta correcta según la tabla del autor).
- **Formato y animación de las cifras:** `parseFigure` y `figureAt` con los 10 valores reales. Es-CO en Node y en Chromium da «3.658». Sin desplazamiento de diseño durante la cuenta (`ADV-0014-98`, el test pasa en escritorio y en móvil). La pausa y el movimiento reducido detienen las cifras.
- **Correspondencia de los PDF:** coinciden con el build. Las 6 dependencias de `DocBody` están dentro de `STAMP_PATHS`.
- **Páginas de documentos:** cero violaciones de la CSP real en el servidor con cabeceras (`ADV-0014-102`, mi test, pasa). axe WCAG 2.2 AA sin violaciones en los 4 documentos que el autor no probaba.
- **Marca "Hoy: Sprint 4" en móvil:** mi test detectó una superposición, pero la captura (`adv4/hoy-movil.png`) muestra que no hay superposición visual: el `<strong>` es de bloque y ocupa todo el ancho. Descarté el test y no lo reporto. Su fallo sigue en `e2e-adv4.log`, que es de la corrida anterior a quitarlo.
- **Contraste de las cifras nuevas:** fog y fog-dim sobre vidrio `--night-86`, aproximadamente 8:1 o más.
- **Simulador:** las otras tres lecciones coinciden con R-001/R-010, R-002 y la regla de la señal.
- **Reglas no negociables:** ningún texto nuevo afirma actuación sobre el vehículo, cierre por el conductor ni robo por pérdida de señal.
- **`headers-server.mjs`:** el arreglo de `cleanUrls` no abre una vía de recorrido de directorios (se sigue comprobando `startsWith(dist)` después de normalizar).

## Lo que no pude revisar

- No ejecuté el mutante de `!calm` en E2E. La conclusión de ADV-0014-105 sale del análisis de cobertura de los tests.
- No revisé pieza por pieza la exactitud física de `asm-parts.tsx` contra HARDWARE.md. Solo revisé los textos de las capas, que no cambiaron de fondo.
- No probé Safari ni Firefox (`::details-content`, `interpolate-size`). Solo Chromium.
- No evalué los PDF con un lector de pantalla real. Solo `pdfinfo` y `pdffonts`.
- **Riesgo de los tests del autor:** `site.spec.ts:202` y `robustness.spec.ts:20` fijan el puerto 4322. Con `reuseExistingServer: true`, en una máquina compartida el E2E puede probar el `dist/` de otra copia del repo.
