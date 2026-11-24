# Sitio para inversionistas de TruckBI Guardian

Sitio informativo, 100 % estático, que explica el proyecto a inversionistas: qué es, cómo funciona, arquitectura, hardware propuesto, ensamblaje, roadmap y costo estimado de ejecutarlo con una empresa de mecatrónica.

No es parte del sistema Guardian: no importa código de `packages/` ni corre en el camión. Vive en el monorepo para que su contenido se revise por PR junto con la documentación de la que sale.

## Stack

| Capa | Elección | Por qué |
|---|---|---|
| Generador | **Astro 7.4** (`output: "static"`) | HTML estático por defecto y cero JavaScript donde no hace falta. Las piezas interactivas son islas que se hidratan solo al entrar en pantalla (`client:visible`). |
| Interactividad | **React 19.1** vía `@astrojs/react` | Mismo lenguaje que el simulador web del Sprint 5 (ADR-0002). |
| 3D | **Three.js 0.187** + **React Three Fiber 9.8** + **drei 10.7** | Escena del camión en el inicio y gabinete explosionado en Ensamblaje, hechos con primitivas: no se descarga ningún modelo externo. Respetan `prefers-reduced-motion`. |
| Lenguaje | **TypeScript 6** en modo `strictest` | `astro check` en 0 errores. |
| Estilos | CSS propio con tokens en `src/styles/global.css` | Sin framework de CSS; una sola familia tipográfica (Archivo, eje de ancho variable) servida por Google Fonts. |
| Tests unitarios | **Vitest 5.1** + cobertura v8 | Umbral de 100 % en líneas, ramas, funciones y sentencias sobre `src/lib` y `src/data`. |
| E2E | **Playwright 1.63** + **axe-core** | Contra el build real (`astro build && astro preview`) en escritorio y en móvil (Pixel 7). |
| Hosting | **Vercel**, sitio estático en su CDN | Cabeceras de seguridad en `vercel.json`: CSP, HSTS, `nosniff`, `Referrer-Policy`, `Permissions-Policy`, `frame-ancestors 'none'`. Activos con caché inmutable. |

Las versiones están fijadas exactas en `package.json` y tenían al menos dos semanas de publicadas el día de la elección (24 de noviembre de 2026).

### Decisiones

- **Estático y sin servidor.** No hay formularios, cookies ni datos de usuario. Nada que atacar del lado del servidor.
- **`noindex`.** El sitio no se indexa en buscadores: se comparte por enlace con inversionistas.
- **Contenido como datos.** Roadmap, puertos, módulos, BOM y cifras están en `src/data/content.ts`, cada bloque con su fuente en `docs/`. Cambiar el roadmap es cambiar un archivo con tests.
- **La demostración de reglas no es el reducer.** `src/lib/guardian-sim.ts` es una versión simplificada de ADR-0010 para que un visitante vea las garantías centrales. Sus tests verifican por búsqueda exhaustiva que ninguna secuencia de pérdidas de señal llega a `ALERT` o `INCIDENT`, que solo el pánico produce `INCIDENT` y que el conductor nunca sale de `INCIDENT`.

## Comandos

```bash
pnpm install                     # desde la raíz del repo (workspace pnpm)
cd apps/investor-site
pnpm dev                         # servidor local en http://localhost:4321
pnpm test                        # Vitest con cobertura (exige 100 %)
pnpm check                       # astro check (tipos)
pnpm build                       # genera dist/
pnpm e2e                         # Playwright + axe contra el build
```

En la nube de Claude Code el navegador ya está instalado: `PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers pnpm e2e`.

## Despliegue

Proyecto de Vercel `truckbi-guardian-inversionistas`, conectado al repositorio con directorio raíz `apps/investor-site`, Node 22, instalación `pnpm install --frozen-lockfile` y salida `dist/`. Cada push a una rama crea una vista previa; la producción sale de `main` cuando ian fusiona.

La protección de despliegues de Vercel (Vercel Authentication) está activa por defecto: para compartir el enlace con inversionistas sin cuenta de Vercel, ian debe desactivarla o crear un enlace compartible en *Project Settings → Deployment Protection*, o asignar un dominio propio.

## Modelo de costos

`src/data/costs.ts`. Estimación paramétrica de ejecutar las tres fases contratando una empresa de ingeniería mecatrónica en Colombia. **No es una cotización.**

### Supuestos

- **Tarifas facturadas por la empresa** (no salarios), en millones de COP por mes de tiempo completo, Colombia 2026, antes de IVA:

  | Perfil | Bajo | Alto |
  |---|---|---|
  | Gerencia de proyecto | 18 | 28 |
  | Arquitectura y liderazgo técnico | 28 | 42 |
  | Ingeniería de software sénior | 20 | 32 |
  | Ingeniería frontend | 16 | 26 |
  | QA y automatización de pruebas | 14 | 22 |
  | Ingeniería de seguridad | 26 | 40 |
  | Ingeniería electrónica | 18 | 30 |
  | Ingeniería de firmware | 20 | 32 |
  | Técnico instalador automotriz | 7 | 12 |

  Se construyen como salario de mercado × factor prestacional (≈ 1,5) × margen de la firma (1,3 a 1,6). Son supuestos del autor, no cotizaciones: se reemplazan cuando ian tenga propuestas reales.

- **Duración**: Fase 1, 5 a 6 meses (12 sprints de 1 a 2 semanas); Fase 2, 4 a 5 meses (7 sprints, con compras); Fase 3, 6 a 7 meses (preparación, modo sombra y 60 a 90 días de piloto).
- **Escenario bajo** = meses bajos × tarifas bajas; **alto** = meses altos × tarifas altas.
- **Contingencia**: 15 % sobre el subtotal bajo y 20 % sobre el alto.
- **Hardware**: BOM candidata de `docs/hardware/HARDWARE.md`, USD 600 a 1.000 por kit de banco y USD 600 a 1.200 por unidad automotriz a bajo volumen. La meta de USD 350 a 700 por unidad a escala sigue sin validar (R11).
- **Tasa de cambio**: 4.000 COP por USD por defecto; el visitante la puede cambiar.

### Resultado (calculado por el código y fijado por test)

| | Bajo | Alto |
|---|---|---|
| Fase 1 | $603 M | $1.150 M |
| Fase 2 | $449 M | $917 M |
| Fase 3 | $419 M | $802 M |
| Subtotal | $1.471 M | $2.869 M |
| Contingencia | $221 M | $574 M |
| **Total** | **$1.692 M (≈ USD 423 mil)** | **$3.443 M (≈ USD 861 mil)** |

### No incluye

IVA del 19 %, integración con TruckBI (depende de la auditoría U-01), certificación automotriz, escala más allá de 5 camiones y operación del monitoreo 24/7.
