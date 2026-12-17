# Referencias del rediseño (24 de noviembre de 2026)

Fichas de técnica de las referencias que se estudiaron para el rediseño "viaje de cámara 3D". Se toman técnicas, nunca logos, textos, imágenes, modelos ni el diseño de un sitio. Las capturas de antes y después están en `antes/` y `despues/` (no se versionan).

## Overland AI (<https://www.overland.ai/>)

- **Qué pasa:** vehículo autónomo presentado con lecturas tipo HUD sobre la imagen y titulares cinéticos que entran palabra por palabra.
- **Disparador:** carga y scroll.
- **Qué se tomó:** la columna HUD con el capítulo actual y una barra de avance (`.hud`), y la entrada del titular por palabras (`word-in`, escalonada con `--i`).

## Codrops: "How to build cinematic 3D scroll experiences with GSAP" (<https://tympanus.net/codrops/2025/11/19/how-to-build-cinematic-3d-scroll-experiences-with-gsap/>)

- **Qué pasa:** una sola escena 3D fija detrás de la página. El scroll se reparte en capítulos y cada capítulo tiene un fotograma clave de cámara. Entre capítulos, la cámara interpola.
- **Disparador:** scroll, con suavizado.
- **Librería probable:** three.js + GSAP ScrollTrigger.
- **Qué se tomó:** la idea de tomas por capítulo. Aquí no se usa GSAP. `src/lib/journey.ts` guarda las tomas, `chapterProgress` convierte el scroll en (capítulo, t) con anclas medidas sobre la página real, y `shotAt` mezcla dos tomas con `smoothstep`. El suavizado es exponencial por frame en `JourneyScene.tsx`.

## Codrops: "Reactive depth: scroll-driven 3D image tube with React Three Fiber" (<https://tympanus.net/codrops/2026/02/17/reactive-depth-building-a-scroll-driven-3d-image-tube-with-react-three-fiber/>)

- **Qué pasa:** la escena R3F lee el scroll en `useFrame` sin re-renderizar React.
- **Qué se tomó:** el patrón de leer el scroll en un listener pasivo, guardar en refs y aplicar en `useFrame`; `frameloop="demand"` cuando no hay movimiento.

## Anduril (<https://www.anduril.com/>, Lattice, Sentry)

- **Qué pasa:** hardware de defensa mostrado como holograma de líneas y planos técnicos sobre fondo nocturno; los sistemas se explican despiezados.
- **Qué se tomó:** el modo rayos X (el camión pasa de sólido a holograma con borde fresnel y líneas de barrido) y el gabinete que se separa en capas en los capítulos de construcción y presupuesto.

## Hallmark (<https://github.com/nutlope/hallmark>), tema Dusk, género atmospheric

- **Qué se tomó:** el material (pizarra nocturna, vidrio ahumado con el borde superior iluminado, una señal periwinkle y una albaricoque), el sello en la primera línea del CSS, las reglas de piso (solo tokens, nada de `transition: all`, `overflow-x: clip`, `:focus-visible`, movimiento reducido) y el lint `sloplint.mjs`, que da 0 FAIL sobre el build.
