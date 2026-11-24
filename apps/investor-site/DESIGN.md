# Sistema de diseño del sitio para inversionistas

## Concepto

El camión de noche, visto desde el futuro. Una sola escena 3D, fija detrás de toda la página, que el scroll dirige: la cámara va de la vía nocturna a la cabina, el camión pasa a rayos X, el gabinete Guardian se despieza en capas, los datos suben a la nube y al operador, y al final los tres arcos del roadmap aparecen sobre la vía.

## Direcciones usadas

| Fecha | Concepto | Arquetipo | Interacción firma |
|---|---|---|---|
| 2026-11-24 | El camión de noche, visto desde el futuro | Inmersivo WebGL a pantalla completa con storytelling de scroll | Viaje de cámara 3D por capítulos (`src/lib/journey.ts`, `src/components/JourneyScene.tsx`) |

En el próximo rediseño no se repite este arquetipo salvo que ian lo pida.

## Tokens

Todos en `src/styles/global.css` (`:root`). Fuera de `:root` no hay colores literales.

- **Fondo:** `--asphalt` #10131c, `--asphalt-raised` #171b28, `--asphalt-high` #20253a, línea `--asphalt-line` #2c3248.
- **Texto:** `--fog` #eef0f8, `--fog-dim` #a6acc4.
- **Señales:** periwinkle `--marking` #a7b0f4 para lo protegido, activo o en foco; albaricoque `--apricot` #f4c08e para lo abierto o en espera; salvia `--secure` #9ed0b1 para lo seguro.
- **Estados del simulador** (`--state-*`): son datos, no decoración. No se usan para adornar.
- **Vidrio:** `--glass`, `--glass-edge` (borde superior iluminado), `--shadow-panel`. Sin `backdrop-filter` en los paneles, porque encarece cada frame del canvas.

## Tipografía

Una sola familia, Archivo, con su eje de ancho: 125 % para titulares, 100 % para lectura y 75 % para datos (`.data`, cifras tabulares).

## Motion

- La cámara se mueve con el scroll y se suaviza por frame. El puntero añade un parallax leve.
- Entrada del hero: palabras del titular escalonadas, luego la escena.
- Con `animation-timeline: view()` (dentro de `@supports` y desde 40rem): titulares con barrido, ledes y paneles que entran. La arquitectura es un capítulo fijado.
- Microinteracciones: luz que sigue al puntero en los paneles, inclinación de tarjetas y botón principal magnético, solo con puntero fino.
- **Movimiento reducido:** la cámara no viaja ni sigue al puntero, no hay entradas, todo se ve completo. El botón de pausa detiene la escena, el flujo SVG y los parpadeos.
- **Rendimiento:** `AdaptiveQuality` baja el `dpr` si la escena cae de 30 fps; `frameloop="demand"` cuando no hay movimiento; sin antialias.

## Reglas aprendidas

- Las tomas de cámara están fijadas por un test (`tests/unit/journey.test.ts`). Cambiarlas es una decisión de diseño y se actualiza el test a propósito.
