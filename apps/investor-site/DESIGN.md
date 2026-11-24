# Sistema de diseño del sitio para inversionistas

## Concepto

El camión de noche, visto desde el futuro. Una sola escena 3D, fija detrás de toda la página, que el scroll dirige: la cámara va de la vía nocturna a la cabina, el camión pasa a rayos X, el gabinete Guardian se despieza en capas, los datos suben a la nube y al operador, y al final los tres arcos del roadmap aparecen sobre la vía.

## Direcciones usadas

| Fecha | Concepto | Arquetipo | Interacción firma |
|---|---|---|---|
| 2026-11-24 | El camión de noche, visto desde el futuro | Inmersivo WebGL a pantalla completa con storytelling de scroll | Viaje de cámara 3D por capítulos (`src/lib/journey.ts`, `src/components/JourneyScene.tsx`) |

En el próximo rediseño no se repite este arquetipo salvo que ian lo pida.

### Barra de mando "año 5000" (24 de noviembre de 2026)

Pedido de ian: el menú superior tenía que verse ultra moderno, "como si viniera del año 5000", y ser el punto de partida del rediseño de toda la página.

- **Cápsula flotante** (`.dock`) separada de los bordes, con vidrio y desenfoque en `::after` (si el desenfoque estuviera en `.dock`, el índice fijo de móvil quedaría encerrado en ella).
- **Borde holográfico:** un `conic-gradient` con las tres señales gira despacio en `::before` (`@property --rim-a`). Se detiene con la pausa y con movimiento reducido.
- **Lente:** un cristal con un trazo de luz se desliza al capítulo actual, al que tiene el puntero o al que tiene el foco.
- **Anillo de avance** alrededor del escudo y una línea de luz en el borde inferior de la cápsula, ambos con el avance de lectura (`--p`).
- **Pausa** como botón de ícono que se transforma de dos barras en triángulo; su etiqueta es el nombre accesible y aparece como globo.
- **Modo índice (`html[data-index]`):** por debajo de 80 em (1.280 px con la letra normal; el corte sigue la letra base del usuario) o cuando los once capítulos no caben en la barra (ADV-0014-112). Al bajar, el nombre de la marca da paso al capítulo actual. El botón Índice abre los once capítulos a pantalla completa, desde el botón, como un portal; Esc cierra y el foco vuelve; lo de atrás queda inerte. Sin script, una regla en `<noscript>` deja el menú como una fila que se desliza y la barra crece para contenerla (ADV-0014-111).
- La barra tiene alto fijo (`--bar-h`, que también usan la portada y los saltos): al compactarse no mueve el contenido.

### El mismo lenguaje en toda la página

- **Capítulos como consolas:** cada `.section-head` lleva esquinas de mira, el número "Capítulo NN de 11" (un contador CSS con texto alternativo vacío, que los lectores de pantalla omiten) y un borde holográfico que gira mientras el capítulo cruza la pantalla (`animation-timeline: view()`, se repinta solo con el scroll).
- **Cifra de holograma:** la cifra de cada capítulo va con el degradado de las señales y un halo.
- **Paneles que se encienden:** anillo de luz y halo al pasar el puntero; la raya superior es holográfica.
- **Botón principal** como placa de luz con un brillo que lo cruza; foco con halo; selección de texto en periwinkle.
- **Indicador lateral** con una marca por capítulo. **Pie** con la línea de luz de la barra.
- **Gabinete 3D sin salto:** se dibuja solo en el navegador y empujaba 1.024 px el contenido de abajo en móvil. Ahora el HTML del servidor trae su misma estructura (`AssemblyShell.astro`, con las reglas en `global.css`), así que ocupa lo mismo a cualquier ancho (ADV-0014-110).

## Tokens

Todos en `src/styles/global.css` (`:root`). En el CSS, fuera de `:root` no hay colores literales. Los colores de los materiales WebGL son constantes de cada escena (`JourneyScene.tsx`, `Assembly3D.tsx`) y siguen los mismos valores.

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
- Con `animation-timeline: view()` (dentro de `@supports` y desde 40rem): titulares con barrido, ledes y paneles que entran. La arquitectura es un capítulo fijado. Se escriben en formas largas (`animation-name`, `animation-timeline`…): el shorthand `animation` no admite timeline y, si el minificador las junta, Chrome descarta la regla entera (ADV-0014-88). Un E2E lo comprueba sobre el build.
- Las entradas atadas al scroll no bajan la opacidad del texto (paneles con traslación y escala, ledes con máscara): a mitad de la entrada el texto ya cumple 4,5:1 y axe lo comprueba.
- El texto de cada capítulo va sobre vidrio oscuro (`.section-head`), porque la escena clara bajaba el contraste (ADV-0014-90). Un E2E mide el contraste por píxel.
- El botón de pausa está en la barra fija, siempre a la vista (ADV-0014-92).
- Microinteracciones: luz que sigue al puntero en los paneles, inclinación de tarjetas y botón principal magnético, solo con puntero fino.
- **Movimiento reducido:** la cámara no viaja ni sigue al puntero, no hay entradas, todo se ve completo. El botón de pausa detiene la escena, el flujo SVG y los parpadeos.
- **Rendimiento:** `AdaptiveQuality` baja el `dpr` si la escena cae de 30 fps; `frameloop="demand"` cuando no hay movimiento; sin antialias.

## Lectura y documentos

- Pedido de ian (24 de noviembre de 2026): la información se veía plana y nadie la leería entera. Cada capítulo abre con una cifra grande que cuenta hasta su valor, lo largo se pliega y los simuladores son gráficos.
- La cifra sale siempre de los datos (`highlights.ts`), nunca se escribe a mano.
- Los documentos PDF usan un layout claro para imprimir (`DocLayout.astro`), con la misma familia tipográfica.

## Reglas aprendidas

- Las tomas de cámara están fijadas por un test (`tests/unit/journey.test.ts`). Cambiarlas es una decisión de diseño y se actualiza el test a propósito.
