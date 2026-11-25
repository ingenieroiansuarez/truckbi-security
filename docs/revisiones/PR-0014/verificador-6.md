# Verificador 6 de PR-0014: ADV-0014-97 y V4-0014-04

**Revisor:** verificador 6 (subagente independiente). No escribí el código ni los hallazgos.
**Copia de trabajo:** `/home/claude/wt-verif6`, un worktree en `85c434c`, con `pnpm install --frozen-lockfile` (OK).
**Registros:** `/home/claude/wt-verif6/verif6/`. No hice commits ni push. Al terminar, `git status` solo muestra `verif6/` sin seguimiento. Restauré los mutantes y los PDF regenerados con `git checkout`.
**Puertos:** usé 4371 (preview), 4372 (cabeceras) y 4373 (`docs:pdf`). Los detuve al terminar: `npx astro preview stop` y luego `kill` del servidor de cabeceras. Un curl a los tres da 000.

## Resultado

| Hallazgo | Veredicto |
|---|---|
| ADV-0014-97 | **VERIFICADO** |
| V4-0014-04 | **VERIFICADO** (el choque de numeración de ADR-0019 sigue pendiente de ian, como dice la tabla) |
| `pnpm check` | **0 errores**, 0 advertencias, 2 sugerencias |
| `adv4.spec.ts` contra el original | Las aserciones son las mismas: 16 `expect(` en cada archivo |

## Comandos ejecutados y resultados reales (en `apps/investor-site`)

| Comando | Resultado |
|---|---|
| `pnpm check` | 44 archivos: 0 errores, 0 advertencias, 2 sugerencias (`verif6/check.log`). Se corrigió la regresión de 4 errores que encontró el verificador 5 |
| `pnpm test` | 7 archivos, 160 de 160 pasan. Cobertura del 100 %: sentencias 242/242, ramas 138/138, funciones 60/60 y líneas 207/207 (`verif6/test.log`) |
| `pnpm build` | OK (`verif6/build.log`) |
| E2E originales del adversario 4 (`adv4-0014.spec.ts`, con el 4352 cambiado a 4372) | 26 de 26 pasan en escritorio y móvil (`verif6/e2e-adv4-orig.log`) |
| E2E del autor (`tests/e2e`, con el 4322 cambiado a 4372, 2 workers) | 97 pasan y 1 se omite a propósito. Ninguno falla (`verif6/e2e-autor.log`). Coincide con lo que reporta `PR-0014.md` |
| `PDF_PORT=4373 pnpm docs:pdf` | La huella es `04220c9cdf90e7`, igual a la de `stamp.json`. El texto de los 5 PDF regenerados (`pdftotext -layout`) es idéntico al de los PDF del commit. PDF restaurados con `git checkout` |

## ADV-0014-97: VERIFICADO

**Evidencia de que está cerrado:**
- **La frase que dejó abierta el verificador 5 ya no está.** `index.astro:285` dice ahora «Ninguna salida del equipo actúa sobre el vehículo. Guardian no tiene salidas de actuación…». Lo confirmé en `dist/index.html`, dentro de `p.arch-none`. Esto ya no contradice el lede de arriba.
- **No quedan afirmaciones de una sola vía.** Busqué con grep `sola direcci|ninguna orden vuelve|órdenes enviadas al camión|flecha vuelve|una sola v[ií]a|unidireccional|nada vuelve|nunca vuelve|solo sube|ninguna orden|no vuelve` en `src/`, en `dist/` y en el texto de los 5 PDF. No hubo ninguna coincidencia.
- **La cifra de Arquitectura:** dice «piezas, y Guardian no tiene ninguna salida que actúe sobre el motor, las puertas, el CAN ni el Teltonika». Esto atiende la observación del verificador 5 de que la primera pieza es el propio Teltonika.
- **`INBOUND_SIGNED` incluye ahora la ventana de mantenimiento firmada.**
  - El texto está en el sitio y en los PDF Arquitectura y Dossier (`verif6/pdf-commit/*.txt`).
  - Coincide con el plan del Sprint 4 (`origin/feat/sprint-04-outbox-sync`, `SPRINT-04-PLAN.md:31`): «acciones firmadas (cerrar incidente, abrir ventana de mantenimiento) y configuración firmada».
  - La lista queda así: cierre en dos acciones, configuración, ventana de mantenimiento y OTA en la Fase 2.
- **El test no se debilitó.** El regex de `extras.test.ts` solo agrega la alternativa `|flecha vuelve`. Los únicos cambios de las instantáneas son el nuevo elemento de `INBOUND_SIGNED` y la nueva etiqueta de la cifra, que es el texto corregido.
- **El test discrimina:**
  - *Mutante 1:* restauré «Ninguna flecha vuelve al vehículo» en `index.astro`. Falla «no dice que la arquitectura tenga una sola dirección (ADV-0014-97)» (`verif6/mutante-97-flecha.log`).
  - *Mutante 2:* escribí «una sola dirección» en `DocBody.astro`. Falla el mismo test, y también falla el de frescura de los PDF (`verif6/mutante-97-docbody.log`).
  - Revertí los dos con `git checkout`.
- **Cambio secundario:** el comentario de `JourneyScene.tsx` ya no dice «(y ninguna flecha vuelve)».

## V4-0014-04: VERIFICADO

- **Punto que faltaba (la cita a ADR-0018):** `ADR-0019:34` ya no cita ADR-0018 para el canal de acciones firmadas. Ahora dice:
  - que el canal se define en el PR del Sprint 4, que todavía no está en esta rama;
  - que su plan lo llama «ADR-0019: canal de acciones firmadas», número que choca con este ADR y que hay que renumerar al fusionar;
  - que ADR-0018 (credencial del dispositivo) trata lo que el dispositivo firma al subir.
- **Contraste con la rama del Sprint 4:** todo eso es cierto.
  - En `origin/feat/sprint-04-outbox-sync`, ADR-0018 se titula «Credencial de dispositivo y firma de peticiones a la nube».
  - `SPRINT-04-PLAN.md:30` dice «ADR-0019: canal de acciones firmadas y forma canónica común (U-17)».
- **Ninguna otra cita equivocada.** Busqué `ADR-0018` en `docs/` (sin `revisiones`) y en `src/`: solo aparece en esa línea. Las demás citas a ADR-0019 de esta rama (MVP_Y_FASES:29, MODELO_AMENAZAS T33-T35, ROADMAP:164 y :170, INCOGNITAS U-18 a U-20, `content.ts:142` y `:266`) se refieren todas al ADR de las apps Android, que es el correcto en esta rama.
- **Los otros tres puntos** (enlace local en `content.ts:266`, cita en MVP_Y_FASES:29 y caso sin red en el E2E de ROADMAP §7B) siguen corregidos.
- **Lo que queda abierto no es un defecto de la corrección:** el choque de numeración es una decisión de fusión. Está escalado a ian en `PR-0014.md`: la fila de V4-0014-04 dice «Para ian» y la pregunta pendiente 7 recomienda renumerar el del Sprint 4 como ADR-0020.

## Tests adoptados en `tests/e2e/adv4.spec.ts`

El `diff` contra `docs/revisiones/PR-0014/adv4/e2e/adv4-0014.spec.ts` está en `verif6/adv4-spec.diff`. Solo cambian tres cosas:

1. **Un comentario de cabecera y el puerto:** 4352 pasa a 4322.
2. **Tipos de TypeScript en `changed()`:**
   - `Buffer` se reemplaza por `type Shot = Awaited<ReturnType<Page["screenshot"]>>`;
   - se agrega la anotación `[x, y]: [string, string]` y un `as [string, string]` en el argumento.
   - Son solo de tipos: el cuerpo de la función, el umbral de 15 niveles y la conversión `toString("base64")` no cambian. Es la corrección de los 4 errores de `check`.
3. **Cinco títulos:**
   - `97a/b/c` pasan a llamarse `105a/b/c`, porque esos tests cubren el hallazgo ADV-0014-105 (`adversario-4.md:124-125`).
   - `-98` (CLS) y `-102` (CSP) pasan a llamarse «control del adversario 4».

Las aserciones no cambian: 16 `expect(` en cada archivo y el mismo código en cada test. Los tests adoptados pasan dentro de la suite del autor, y el original pasa por separado (26/26).

## Observaciones (no reabren nada)

- Esta vez la máquina estaba poco cargada (load cerca de 1-4). No vi la intermitencia de axe `color-contrast` que reportó el verificador 5: axe pasó en escritorio y en móvil. No la doy por cerrada, porque no la busqué con sondas repetidas.
- `site.spec.ts`, `robustness.spec.ts` y `adv4.spec.ts` siguen fijando el puerto 4322, como ya se anotó antes.

## Archivos de apoyo en `/home/claude/wt-verif6/verif6/`

- **Registros:** `check.log`, `test.log`, `build.log`, `e2e-adv4-orig.log`, `e2e-autor.log`, `docs-pdf.log`, `mutante-97-flecha.log`, `mutante-97-docbody.log`, `preview.log` y `headers.log`.
- **Comparación del spec:** `adv4-spec.diff`.
- **Texto de los PDF:** `pdf-commit/` (los del commit) y `pdf-regen/` (los regenerados).
- **Configuraciones y specs que usé:** `tests-v6/`, con `pw.author.config.ts`, `pw.orig.config.ts`, `author/` y `orig/`, en los puertos 4371 y 4372. Para correrlos hay que copiar la carpeta a `apps/investor-site/v6/`.
