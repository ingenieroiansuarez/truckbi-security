# Sitio para inversionistas de TruckBI Guardian

Sitio informativo, 100 % estático, que explica el proyecto a inversionistas en las diez secciones que pidió ian (24 de noviembre de 2026): qué es, beneficios, por qué es diferente, arquitectura a alto nivel, construcción nivel por nivel (software, módulos, hardware ilustrado, conexiones, gabinete e instalación), presupuesto del hardware del MVP, presupuesto global con una empresa de mecatrónica, roadmap completo, roadmap de los MVP 1 a 3 y desarrollo actual. Al final, una sección de documentos descargables en PDF.

No es parte del sistema Guardian: no importa código de `packages/` ni corre en el camión. Vive en el monorepo para que su contenido se revise por PR junto con la documentación de la que sale.

## Stack

| Capa | Elección | Por qué |
|---|---|---|
| Generador | **Astro 7.4** (`output: "static"`) | HTML estático por defecto y cero JavaScript donde no hace falta. Las piezas interactivas son islas que se hidratan solo al entrar en pantalla (`client:visible`). |
| Interactividad | **React 19.1** vía `@astrojs/react` | Mismo lenguaje que el simulador web del Sprint 5 (ADR-0002). |
| 3D | **Three.js 0.187** + **React Three Fiber 9.8** + **drei 10.7** | Una escena fija detrás de toda la página (`JourneyScene.tsx`): la cámara recorre una toma por capítulo según el scroll (guion puro y probado en `src/lib/journey.ts`), con rayos X, gabinete despiezado, datos hacia la nube y arcos del roadmap. Además, el gabinete explosionado interactivo en Construcción. Todo hecho con primitivas: no se descarga ningún modelo externo. Las ilustraciones del hardware son SVG propios (`HardwareArt.astro`). Respetan `prefers-reduced-motion`, la portada y el gabinete tienen botón de pausa y, sin WebGL, ambas caen a un respaldo (`WebGLGuard`). |
| Lenguaje | **TypeScript 6** en modo `strictest` | `astro check` en 0 errores. |
| Estilos | CSS propio con tokens en `src/styles/global.css` | Sin framework de CSS; una sola familia tipográfica (Archivo, eje de ancho variable) servida por Google Fonts. |
| Tests unitarios | **Vitest 5.1** + cobertura v8 | Umbral de 100 % en líneas, ramas, funciones y sentencias sobre `src/lib` y `src/data`. Instantáneas del texto publicado. |
| Diseño | `DESIGN.md` | Concepto, tokens, motion y direcciones usadas. Las referencias estudiadas están en `.design/referencias.md`. |
| Mutación (G08) | **Stryker 10.1** | Sobre `src/lib` y `src/data`, umbral de 80 %. Resultado al 24 de noviembre de 2026, sobre el commit del rediseño: ver el informe de PR-0014. El único mutante vivo de `journey.ts` es equivalente (`last < 0` frente a `last <= 0` con una sola ancla). |
| E2E | **Playwright 1.63** + **axe-core** | Contra el build real (`astro build && astro preview`) en escritorio y en móvil (Pixel 7). axe con WCAG 2.2 AA después de hidratar todas las islas. Como axe no puede medir el contraste sobre el lienzo 3D, un E2E aparte lo mide por píxel en cada capítulo (ADV-0014-90 y -91). Además: la CSP real de `vercel.json` (`tests/e2e/support/headers-server.mjs`), sin WebGL y con movimiento reducido. |
| CI | Job `investor-site` en `.github/workflows/ci.yml` | Tipos, unitarios, Stryker, build y E2E en cada PR. |
| Hosting | **Vercel**, sitio estático en su CDN | Cabeceras de seguridad en `vercel.json`: CSP, HSTS, `nosniff`, `Referrer-Policy`, `Permissions-Policy`, `frame-ancestors 'none'`. Activos con caché inmutable. |

Las versiones están fijadas exactas en `package.json` y tenían al menos dos semanas de publicadas el día de la elección (24 de noviembre de 2026).

### Decisiones

- **Estático y sin servidor.** No hay formularios, cookies ni datos de usuario. Nada que atacar del lado del servidor.
- **`noindex`.** El sitio no se indexa en buscadores: se comparte por enlace con inversionistas.
- **Cada capítulo abre con su cifra.** `src/data/highlights.ts` saca de los datos la cifra de cada capítulo (presupuesto, costos, sprints, tests) y `KeyFigure.astro` la cuenta hasta su valor al entrar en pantalla. El HTML ya trae el valor final: sin JavaScript, con movimiento reducido o en pausa se ve completo.
- **Lectura por capas.** Lo largo (módulos, tabla por pieza, supuestos, sprints de cada MVP) va plegado en `details.more`: se lee lo esencial y se abre el detalle si interesa.
- **Demostraciones visuales.** El simulador de reglas (`SimDemo.tsx`) dibuja el camión y su estado, y trae casos guiados que se reproducen paso a paso y dejan su lección. El tablero de puertos (`PortsSwap.tsx`) muestra el núcleo fijo y los adaptadores que cambian entre la fase simulada y el hardware. El gabinete 3D (`Assembly3D.tsx` y `asm-parts.tsx`) tiene piezas reconocibles: celdas y BMS, aletas del DC-DC, Raspberry Pi con ventilador y GPIO, M.2, módem con antenas.
- **Documentos versionados.** Los cinco PDF de `public/documentos/` (dossier completo, resumen ejecutivo, presupuesto, roadmap, arquitectura y seguridad) se generan desde las mismas fuentes que la página, con `pnpm docs:pdf`, y se versionan en el repositorio. `stamp.json` guarda la huella de esas fuentes (`src/lib/doc-stamp.ts`); un test (`tests/artifacts/pdf-freshness.test.ts`) falla si los PDF quedaron viejos o si un PDF no es el que se generó con esa huella. La huella incluye el script de impresión. Los PDF están etiquetados y con marcadores. Cada documento tiene también su versión para el navegador en `/documentos/<documento>`.
- **Contenido como datos.** Roadmap, puertos, módulos, BOM y cifras están en `src/data/content.ts`, cada bloque con su fuente en `docs/`. Cambiar el roadmap es cambiar un archivo con tests.
- **La demostración de reglas no es el reducer.** `src/lib/guardian-sim.ts` es una versión simplificada de ADR-0010, ADR-0016 y SPRINT-03-PLAN §4 (R-001, R-002, R-003, R-005, R-007, R-008, R-010), sin ventanas ni plazos. Sus tests recorren todos los estados alcanzables en 5 pasos y verifican que una acción de señal no cambia nada más que los enlaces, que solo el pánico produce `INCIDENT`, que solo el operador con enlace sale de `INCIDENT` y que `RECOVERY` siempre tiene un incidente. Además, que todo cambio de seguridad alcanzable esté en la tabla `SECURITY_TRANSITIONS` del dominio (V-0014-01): confirmar un cierre siempre lleva a `NORMAL` (R-008).

## Comandos

```bash
pnpm install                     # desde la raíz del repo (workspace pnpm)
cd apps/investor-site
pnpm dev                         # servidor local en http://localhost:4321
pnpm test                        # Vitest con cobertura (exige 100 %)
pnpm mutation                    # Stryker (exige 80 %)
pnpm check                       # astro check (tipos)
pnpm build                       # genera dist/
pnpm e2e                         # Playwright + axe contra el build
pnpm docs:pdf                     # build y regenera los PDF de public/documentos (después de cambiar src/data)
```

En la nube de Claude Code el navegador ya está instalado: `PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers pnpm e2e`.

## Despliegue

Proyecto de Vercel `truckbi-guardian-inversionistas`, conectado al repositorio con directorio raíz `apps/investor-site`, Node 22, instalación `pnpm install --frozen-lockfile` y salida `dist/`. Cada push a una rama crea una vista previa; la producción sale de `main` cuando ian fusiona.

La protección de despliegues de Vercel (Vercel Authentication) está activa por defecto: para compartir el enlace con inversionistas sin cuenta de Vercel, ian debe desactivarla o crear un enlace compartible en *Project Settings → Deployment Protection*, o asignar un dominio propio.

## Modelo de costos

`src/data/costs.ts`. Estimación paramétrica de ejecutar las tres fases contratando una empresa de ingeniería mecatrónica en Colombia. **No es una cotización.** Cada cifra sale de una fuente pública consultada el 24 de noviembre de 2026 (lista `SOURCES` en el código y sección *Fuentes* del sitio) o está marcada como supuesto del autor.

### Tarifas de la firma

Tarifa mensual por perfil = **salario sénior de mercado × 1,52 (factor prestacional) × 1,3 a 1,6 (margen de la firma)**.

- **Factor prestacional 1,52**: prestaciones (≈ 21,8 %), seguridad social del empleador (≈ 20,5 %) y parafiscales (9 %). Con el salario mínimo de 2026 (COP 1.750.905) el costo para el empleador es ≈ 1,58 veces porque se suma el auxilio de transporte (Alegra).
- **Margen 1,3 a 1,6**: supuesto. Cubre gerencia, sede, riesgo y utilidad.
- **Contraste**: la tarifa alta del software sénior (COP 36,5 M al mes) equivale a ≈ USD 65 por hora a 3.500, dentro de las tarifas nearshore publicadas para un sénior en Colombia (USD 40 a 90 por hora: Sourcefit, DX Cloudive, Kore BPO). Un test lo verifica.

| Perfil | Salario de mercado (M COP/mes) | Tarifa baja | Tarifa alta | Base |
|---|---|---|---|---|
| Gerencia de proyecto | 9 a 15 | 17,8 | 36,5 | Supuesto: banda del software sénior |
| Arquitectura y liderazgo técnico | 14 a 20 | 27,7 | 48,6 | Levels.fyi sénior, DX Cloudive |
| Ingeniería de software sénior | 9,6 a 15 | 19,0 | 36,5 | 4Geeks (mediana 9,6), Levels.fyi (sénior 17,3), Indeed (promedio 5,05) |
| Ingeniería frontend | 7 a 12 | 13,8 | 29,2 | 4Geeks, Indeed |
| Desarrollo móvil Android | 7 a 12 | 13,8 | 29,2 | Supuesto: misma banda que frontend. Una persona en la Fase 1 para las apps del operador y del conductor (decisión de ian, 2026-11-24) |
| QA y automatización | 6 a 10 | 11,9 | 24,3 | Supuesto |
| Ingeniería de seguridad | 10 a 17 | 19,8 | 41,3 | Levels.fyi sénior como techo |
| Ingeniería electrónica | 5 a 9 | 9,9 | 21,9 | Computrabajo (promedio de todos los niveles 2,2 a 2,6) |
| Ingeniería de firmware | 6 a 10 | 11,9 | 24,3 | Levels.fyi LATAM embebidos (mediana USD 29.376/año ≈ 8,6 M/mes), beBee |
| Técnico instalador automotriz | 2,2 a 3,5 | 4,3 | 8,5 | Supuesto: 1,3 a 2 salarios mínimos |

Las tarifas de electrónica y firmware bajaron frente a la versión anterior (antes 18–30 y 20–32): el mercado colombiano paga esos perfiles muy por debajo del software.

### Hardware y servicios externos

- **Kit de banco**, precios de lista: Raspberry Pi 5 de 8 GB USD 175 (CanaKit) a 231 (COP 809.200 en Didácticas Electrónicas), Camera Module 3 Wide NoIR USD 38,50 a 68,99 (Adafruit, Platinum Micro), módem SIM7600G-H con GNSS USD 112 a 118 (Waveshare, RobotShop) y el resto de la BOM candidata como supuesto. Más 15 a 35 % de envío y aranceles: **USD 560 a 1.106 por kit** puesto en Colombia.
- **Unidad para camión**: el kit sin la caja de banco (USD 20 a 50), más DC-DC automotriz (USD 15 a 100; la fuente solo da el piso, con convertidores de consumo de USD 8 a 14), batería de respaldo certificada con cargador y BMS (USD 130 a 330, supuesto; la autonomía real se mide en F2-06), y gabinete sellado con arnés (USD 60 a 150): **USD 773 a 1.821** puesta en Colombia (ADV-0014-77 y -78).
- **Compra para lanzar el MVP** (sección "Hardware del MVP"): un kit de banco, una unidad para el primer camión, dos teléfonos Android con la cuenta de Google Play (USD 325 a 725, supuesto) y equipo de laboratorio básico (USD 2.000 a 6.000, supuesto): **USD 3.658 a 9.652**. El kit del MVP sirve para desarrollar y probar en HIL, sin repuesto; la Fase 2 compra tres, uno por uso (ADV-0014-80).
- **Teléfonos de prueba en la Fase 1**: USD 325 a 725, supuesto.
- **Pendiente (V-0014-04, plausible):** el precio colombiano de la Raspberry Pi ya incluye importación y quizá IVA, y aun así se multiplica por el factor de importación. Si es así, el techo del kit queda sobrestimado.
- **Revisión externa de seguridad (F1-13)**: USD 6.000 a 18.000. DragonJAR publica proyectos típicos de USD 2.000 a 20.000 según alcance; este tiene borde, sincronización y nube.
- **Precumplimiento EMC y térmico**: USD 3.000 a 9.000, es decir 2 a 3 días de laboratorio (Integratr: EUR 1.250 a 2.500 por día; Com-Power: USD 3.000 a 8.000).
- Las compras en el exterior se guardan en USD y se convierten con la tasa que elija el visitante.
- **Tasa por defecto**: 3.500 COP por USD (dólar del 24 de noviembre de 2026: COP 3.505,92).
- **Supuestos sin fuente**: equipos de laboratorio (USD 2.000 a 6.000), CI, revisión eléctrica, instalación, asesoría legal, SIM, nube del piloto y viáticos. El sitio los rotula como supuesto.

### Duración y escenarios

- Fase 1, 5 a 6 meses; Fase 2, 4 a 5 meses; Fase 3, 6 a 7 meses (preparación, modo sombra y 60 a 90 días de piloto). Es la duración pensada para un equipo contratado de este tamaño, no el ritmo de sprints del repositorio.
- **Bajo** = meses bajos × salario bajo × margen bajo; **alto** = meses altos × salario alto × margen alto.
- **Contingencia**: 15 % sobre el subtotal bajo y 20 % sobre el alto.
- El total incluye la Fase 1 completa, aunque los Sprints 0 a 3 ya están hechos.

### Resultado a 3.500 COP por USD (calculado por el código; el total lo fija un test)

| | Bajo | Alto |
|---|---|---|
| Fase 1 | $626 M | $1.485 M |
| Fase 2 | $346 M | $868 M |
| Fase 3 | $374 M | $862 M |
| Subtotal | $1.346 M | $3.215 M |
| Contingencia | $202 M | $643 M |
| **Total** | **$1.548 M (≈ USD 442 mil)** | **$3.858 M (≈ USD 1,10 millones)** |

Cada cifra está redondeada por separado, así que la suma de las fases puede diferir en un millón del subtotal.

### No incluye

IVA del 19 %, integración con TruckBI (depende de la auditoría U-01), certificación automotriz, escala más allá de 5 camiones y operación del monitoreo 24/7.
