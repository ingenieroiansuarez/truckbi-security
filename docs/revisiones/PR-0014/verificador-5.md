# Verificador 5 de PR-0014: hallazgos del adversario 4 y residuos del verificador 4

**Revisor:** verificador 5 (subagente independiente). No escribí el código ni los hallazgos.
**Copia de trabajo:** `/home/claude/wt-verif5`, un worktree en `11e983b`. Corrí `pnpm install --frozen-lockfile`.
**Tests y registros:** `/home/claude/wt-verif5/verif5/`. No hice commits ni push. Al terminar, `git status` solo muestra `verif5/` sin seguimiento: restauré todos los mutantes y los PDF regenerados.
**Puertos:** usé 4361 (preview), 4362 (cabeceras) y 4363 (`docs:pdf`). Quedaron detenidos (curl a los tres da 000).

## Resultado

- **Hallazgos del adversario 4:** de los 11, 10 quedan VERIFICADOS. ADV-0014-97 queda NO VERIFICADO porque la corrección está incompleta en el sitio.
- **Residuos del verificador 4:** V4-0014-01, -02, -03 y -05 quedan VERIFICADOS. V4-0014-04 queda NO VERIFICADO por uno de sus cuatro puntos: la cita a ADR-0018.
- **Problema nuevo de la corrección:** `pnpm check` falla con 4 errores. El informe del autor dice "0 errores".

## Comandos ejecutados y resultados reales (en `apps/investor-site`)

| Comando | Resultado |
|---|---|
| `pnpm test` | 7 archivos, 160 de 160 pasan. 100 % de sentencias (242/242), ramas (138/138), funciones (60/60) y líneas (207/207). Registro: `verif5/test.log` |
| `pnpm check` | **FALLA: 4 errores**, 0 advertencias, 2 sugerencias. Los 4 están en `tests/e2e/adv4.spec.ts`. Registro: `verif5/check.log` |
| `pnpm build` | OK (`verif5/build.log`) |
| E2E originales del adversario (`adv4-0014.spec.ts`, con el 4352 cambiado a 4362) | 26 de 26 pasan en escritorio y móvil (`verif5/e2e-adv4-orig.log`) |
| E2E del autor (`tests/e2e`, con el 4322 cambiado a 4362; 3 workers; carga de la máquina alrededor de 9) | 93 pasan, 1 omitido y 4 fallan (`verif5/e2e-autor.log`). Al repetir los 4 con 1 worker, pasan 5 de 6 ejecuciones y falla 1: axe en móvil da `color-contrast: 1` (`verif5/e2e-autor-reintento.log`). Detalle más abajo |
| `pnpm mutation` | 98,09 %, sobre el umbral de 80. `figures.ts` 93,88 % y `doc-stamp.ts` 82,76 % (`verif5/mutation.log`) |
| `PDF_PORT=4363 pnpm docs:pdf` | La huella es `1d889a4989c129`, igual a la de `stamp.json`. El texto (`pdftotext -layout`) de los 5 PDF regenerados es idéntico al de los PDF del commit. Los bytes cambian en cada generación, como se espera de Chromium. Restauré los PDF con `git checkout` |
| `pdfinfo` y búsqueda de `/Outlines`, `/StructTreeRoot` y `/MarkInfo` en el binario | Los 5 PDF dan `Tagged: yes`, tienen `/Outlines`, `/StructTreeRoot` y `/MarkInfo`. `presupuesto.pdf` tiene 10 etiquetas `/Table`, 87 `/TR` y 16 encabezados |

## Hallazgos del adversario 4

### ADV-0014-97: NO VERIFICADO (corrección incompleta en el sitio)

**Lo que sí quedó corregido:**
- No queda "sola dirección", "ninguna orden vuelve" ni "órdenes enviadas al camión" en `src/`, en `dist/` ni en el texto de los 5 PDF (lo busqué con grep).
- La cifra de Qué es es `NEVER.length` y la de Arquitectura es `ARCH_NODES.length`.
- El lede y el PDF nombran lo que baja (`INBOUND_SIGNED`). "Dos acciones firmadas" coincide con ADR-0010, reglas 5 y 6.
- El test unitario discrimina: si vuelvo a escribir "una sola dirección" en el lede de `index.astro`, falla "no dice que la arquitectura tenga una sola dirección (ADV-0014-97)".

**Lo que no quedó corregido:**
- `src/pages/index.astro:285` (clase `arch-none`, capítulo Arquitectura del sitio) sigue diciendo «Ninguna flecha vuelve al vehículo.» Está justo debajo del lede nuevo, que dice que hacia el camión bajan el cierre del operador, la configuración y las actualizaciones.
- Es la misma afirmación de una sola vía que señaló el hallazgo, y contradice el párrafo de arriba.
- El autor quitó esa misma frase de `DocBody.astro`, que ahora dice «Ninguna salida del equipo actúa sobre el vehículo. {NEVER_NOTE}». En el sitio quedó, y el regex del test no la cubre.
- Lo compruebo en `dist/index.html`: «…Nada de eso puede actuar sobre el vehículo.</p>…<p class="arch-none">…Ninguna flecha vuelve al vehículo. Guardian no tiene salidas de actuación…».

**Observaciones que no reabren el hallazgo:**
- La cifra dice «4 piezas, y ninguna puede actuar sobre … el Teltonika», pero la primera pieza es «El camión: sensores, cámara y Teltonika».
- `INBOUND_SIGNED` dice «solo bajan» tres cosas. SPRINT-03-PLAN:35 y ADR-0010:34 documentan también la ventana de mantenimiento con firma del operador (`maintenance.window_opened`). Se puede leer como "configuración" según ADR-0010, regla 7, pero el plan del Sprint 4 (rama `origin/feat/sprint-04-outbox-sync`) la lista como una acción firmada aparte.

### ADV-0014-98: VERIFICADO
- `NEVER_NOTE` está en `content.ts` y lo usan `index.astro` y `DocBody.astro`.
- Los PDF Arquitectura y Dossier traen «Hoy los tests verifican que el núcleo no tiene puertos de actuación; las verificaciones del puente con el Teltonika y del canal con la nube llegan con sus sprints.»
- El Resumen y el Dossier dicen «Está diseñado para decidir en la cabina … (la nube de prueba es la meta del Sprint 4 y la app del operador, del Sprint 7B)». Coincide con ROADMAP:5 y :162.
- El test discrimina: si quito `{NEVER_NOTE}` de `DocBody`, fallan el test de -98 y el de frescura.

### ADV-0014-99: VERIFICADO
- El E2E del adversario pasa en escritorio y en móvil, igual que sus controles.
- Mutante (`verif5/mutantes-99-87.diff`): con `useState(false)`, el test falla con 7.215 píxeles en escritorio y 17.425 en móvil (límite: menos de 1.000). Los controles siguen en verde (`verif5/e2e-mutantes-99-87.log`).

### ADV-0014-100: VERIFICADO
- La lección dice «Con el vehículo desatendido, un corte de energía basta para escalar a alerta (R-005). La pérdida de señal no suma.» Coincide con ADR-0016 §3.
- El E2E del adversario pasa en los dos proyectos.
- El test unitario discrimina: si restauro la lección vieja, falla.

### ADV-0014-101: VERIFICADO
- Los 5 PDF están etiquetados y tienen marcadores. Tienen árbol de estructura con tablas y encabezados.
- `<main>` envuelve el contenido de las 5 páginas `/documentos/*` del build.
- Los E2E del adversario pasan: axe sin violaciones en los 4 documentos y `-101b` (landmark y dossier).
- El test del regex `/MarkInfo` discrimina: el `roadmap.pdf` de `ce51e29` da `Tagged: no` y no tiene `MarkInfo`.
- Las fuentes siguen siendo Type 3 (`pdffonts`). Es una observación, no reabre el hallazgo.

### ADV-0014-102: VERIFICADO
- `highlights` usa `LEVELS.length`, e `index.astro` titula los 6 niveles con `{LEVELS[n]}`.
- El Resumen ya no cita los niveles: el texto del PDF no trae "niveles" fuera del presupuesto.
- Mutante: si quito un nivel de `LEVELS`, fallan el test de -102, la instantánea y la frescura.
- Observación: el lede todavía escribe a mano «Cuatro piezas».

### ADV-0014-103: VERIFICADO
- `ls docs/arquitectura/adr | grep -c '^0'` da 18, y `content.ts` dice 18.
- Mutante: si vuelvo a 17, fallan el test de `tests/artifacts/repo-figures.test.ts`, la instantánea y la frescura.

### ADV-0014-104: VERIFICADO
- El texto es «Cambiar de adaptador no cambia ninguna regla», también en `dist`.
- Mutante: si restauro «0 líneas de reglas cambian», el test falla.

### ADV-0014-105: VERIFICADO
- Los tests adoptados en `tests/e2e/adv4.spec.ts` no cambian las aserciones: lo comprobé con un `diff` contra el original, que solo cambia el puerto y los títulos.
- Mutante (`verif5/mutante-105.diff`): quité `!calm &&` y las dos comprobaciones de `data-motion-paused` en `index.astro`.
  - Resultado: `-105a` y `-105b` fallan en escritorio y en móvil, y el control `-105c` pasa (`verif5/e2e-mutante-105.log`).
  - Esto cierra lo que el adversario no había ejecutado.

### ADV-0014-106: VERIFICADO
- `scripts/build-pdfs.mjs` está en `STAMP_PATHS`, y `stamp.json` guarda la huella de cada PDF. El comentario y el README están corregidos.
- Discrimina:
  - Si agrego una línea de comentario a `build-pdfs.mjs`, falla «los PDF publicados se generaron con las fuentes actuales».
  - Si agrego un byte a `roadmap.pdf`, falla «cada PDF publicado es el que se generó con esa huella».
- Residuos menores que no reabren el hallazgo:
  - La hoja de Google Fonts, que el adversario citó, sigue fuera de la huella.
  - La huella del PDF usa cyrb53 (53 bits), no SHA-256.
  - Si alguien edita a mano el campo `stamp`, los PDF viejos siguen pasando: la huella de las fuentes no va dentro del PDF.

### ADV-0014-107: VERIFICADO
- Los casos «US$12.345», «$123.456 M» y «4,50» están en `extras.test.ts`.
- En mi corrida de Stryker mueren el mutante del regex `NUMBER` y el de `toLocaleString(..., {})`.
- En `figures.ts` sobreviven 3: `m[1] === undefined` → `false`, `t >= 1` → `false` y `t >= 1` → `t > 1`. Son los casi equivalentes que nombró el adversario.

## Residuos del verificador 4

### V4-0014-01: VERIFICADO
- Hay un E2E nuevo, "ADV-0014-87: leer despacio no baja la resolución de la escena", en `journey.spec.ts:104`, con movimiento reducido. Pasa.
- Con `verif4/mutante-87.diff` falla: en escritorio la proporción pasa de 1 a 0,6 y en móvil de 1,5 a 0,898 (`verif5/e2e-mutantes-99-87.log`).

### V4-0014-02: VERIFICADO
- `test.setTimeout(240_000)`. Pasa en 1,5 min en escritorio y en 1,6 min en móvil.
- Con el mutante del verificador 4 (`.section-head` con fondo transparente, `verif5/mutante-90.diff`), falla por la aserción de contraste, no por tiempo, en 1,2 min (`verif5/e2e-mutante-90.log`).

### V4-0014-03: VERIFICADO
- `costs.ts:399` dice «kit de banco sin la caja de banco, más DC-DC automotriz, batería de respaldo con BMS, gabinete sellado y arnés». Está en `presupuesto.pdf` y en `dossier-completo.pdf`.

### V4-0014-04: NO VERIFICADO (uno de los cuatro puntos)

Tres puntos están corregidos:
- `content.ts:266` nombra el enlace local.
- `MVP_Y_FASES.md:29` cita ADR-0019.
- El E2E del ROADMAP §7B incluye el caso sin red.

El cuarto punto no está corregido. ADR-0019:34 dice «por el canal de acciones firmadas del Sprint 4 (ADR-0018, que se publica con el PR del Sprint 4…)». En `origin/feat/sprint-04-outbox-sync`:
- ADR-0018 es «Credencial de dispositivo y firma de peticiones a la nube». Define cómo el dispositivo firma lo que **sube**, no el canal de acciones del operador hacia el camión.
- `SPRINT-04-PLAN.md:30` asigna ese canal a «ADR-0019: canal de acciones firmadas y forma canónica común (U-17)». Ese número choca con el ADR-0019 de esta rama (apps Android).

La aclaración del autor deja una cita a un ADR que no trata ese tema, y queda un choque de numeración por resolver antes de fusionar las dos ramas.

### V4-0014-05: VERIFICADO
- `content.ts:113` dice «Teltonika (si el modelo lo permite) o J1939 solo lectura».
- No queda «Teltonika o J1939» en `src`, `dist` ni en los PDF.

## Problemas nuevos o diferencias con el informe del autor

1. **`pnpm check` falla (4 errores), y el autor reporta 0.** Es una regresión del commit `11e983b`: al adoptar el spec del adversario en `tests/e2e/adv4.spec.ts`, ese archivo entra en `astro check`.
   - Línea 10: `ts(2591) Cannot find name 'Buffer'`, dos veces.
   - Línea 13: `ts(2345) 'string | undefined' is not assignable to 'string'`, dos veces.
   - El adversario había corrido `check` sobre `ce51e29` con 0 errores, sin este archivo.
2. **La huella del informe no es la del commit.** El informe del autor dice `1c66b2290264b8`, pero `stamp.json` y mi regeneración dan `1d889a4989c129`. La cifra del informe quedó vieja.
3. **Inestabilidad bajo carga** (4 núcleos, carga alrededor de 9). Ninguna de estas fallas está ligada a un hallazgo de esta lista:
   - **Control de CLS del adversario 4 (escritorio):** falló una vez y luego pasó. La altura de la cifra fue constante (137) y lo que se movió fue `lede.top`, de 18.640 a 17.753: la página se desplazó durante la muestra, no hubo desplazamiento de diseño. El test es frágil.
   - **axe WCAG en escritorio y "costos" en móvil:** se quedaron sin tiempo (30 s) en la corrida paralela y pasan solos.
   - **axe en móvil:** falló una vez con `color-contrast: 1` en el reintento. No lo pude reproducir en 15 sondas (`verif5/axe-probe*.log`). No identifiqué el nodo. Queda abierto como intermitente.
4. **Sin cambios, como anotó el adversario:** `site.spec.ts` y `robustness.spec.ts` siguen fijando el puerto 4322, ahora también `adv4.spec.ts`.

## Archivos de apoyo en `/home/claude/wt-verif5/verif5/`

- **Tests:** `tests-v5/`. Contiene `pw.author.config.ts`, `pw.adv4.config.ts` y `pw.own.config.ts` (puerto 4361), las copias de los specs con el puerto 4362 (`author-e2e/`, `adv4-orig/`) y mi sonda `own/axe-probe.spec.ts`. Para correrlos hay que copiar la carpeta a `apps/investor-site/v5/`.
- **Mutantes:** `mutantes-99-87.diff`, `mutante-105.diff` y `mutante-90.diff`. Los mutantes de -97, -98, -100, -102, -103 y -104 fueron un `sed` de una línea, corrido con `vitest` y revertido con `git checkout`.
- **Registros:** `test.log`, `check.log`, `build*.log`, `e2e-*.log`, `mutation.log`, `docs-pdf.log`, `axe-probe*.log`, `preview.log` y `headers.log`. El texto de los PDF del commit está en `pdf-commit/` y el de los regenerados en `pdf-regen/`. También están los `.txt` sueltos y `roadmap-ce51e29.pdf`, para la comparación de -101.
