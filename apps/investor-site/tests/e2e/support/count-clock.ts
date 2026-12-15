// Mide una cifra mientras cuenta, con el reloj de la página bajo control del test (page.clock).
// Con el reloj real, en una máquina cargada (runners de GitHub, WebGL por software) la página no recibía cuadros
// en el tramo inicial de la cuenta, cuando la cifra es más corta: el test no veía lo que tenía que medir
// (run 49597273386, "la cifra no contó"). Con el reloj falso, la cuenta solo avanza cuando el test lo pide y se
// mide después de cada paso. No depende de cómo el sitio evita el salto: el arranque se reconoce porque el texto
// deja de ser la cifra final, y el test nunca escribe en la página: todo lo que mide lo pintó la página.
//
// Qué se mide (V3-0015-01, V3-0015-02, V4-0015-01, V5-0015-01, V5-0015-02, V6-0015-01, V6-0015-02):
// - `before`: la cifra con su valor final antes de llevarla a la vista y de que arranque la cuenta. Da el texto
//   final y es la referencia de lo que la cuenta no debe cambiar ni dejar cambiado. Ojo: la posición del elemento
//   que sigue a la cabecera todavía puede estar en su animación de entrada fuera de la vista (en `costos` vale 0),
//   así que esa magnitud no se compara con `before`; alturas, anchos y la lede sí.
// - El primer cuadro de la cuenta, 1 ms después del arranque (t = 1/1400: la cifra casi en 0, la más corta).
//   El reloj falso de Playwright (1.63) da el siguiente cuadro a los `16 - ticks % 16` ms. Antes de llevar la cifra
//   a la vista se avanza el reloj hasta `ticks % 16 == 15`, y después solo se avanza de a 16 ms, que conserva esa
//   alineación. Si el IntersectionObserver de la página corre entre dos pasos (lo visto en todas las corridas
//   trazadas), su primer cuadro llega 1 ms después del arranque, dentro del paso siguiente. runFor sí cede el hilo
//   entre timers, así que el observador también podría correr dentro de un paso: entonces el primer cuadro llega
//   en el paso siguiente con t de hasta 16/1400. En los dos casos ese cuadro cae solo en un paso y se mide. Lo que la página haga en ese primer cuadro (escribir, reservar la caja, en el orden que
//   sea) queda medido tal cual.
// - Después, cada 32 ms (dos cuadros a 60 Hz) hasta que vuelve la cifra final. Un salto que dure menos de dos
//   cuadros puede quedar entre dos medidas: es el límite conocido de este muestreo.
import type { Page } from "@playwright/test";

export interface CountSamples<S> {
  /** La cifra final medida antes de llevarla a la vista (solo su texto es referencia). */
  before: S;
  /** Medidas tras cada paso del reloj, desde el primer cuadro de la cuenta. Vacío si la cuenta no arrancó. */
  samples: S[];
}

/** Carga la página con el reloj falso, lleva la cifra `id` a la vista y mide `measure` durante la cuenta. */
export async function samplesWhileCounting<S extends { t: string }>(page: Page, id: string, measure: (key: HTMLElement) => S): Promise<CountSamples<S>> {
  await page.clock.install();
  await page.goto("/");
  // install() deja correr el tiempo; pauseAt lo detiene: desde aquí solo avanza con runFor.
  await page.clock.pauseAt((await page.evaluate(() => Date.now())) + 1000);
  // Alineación: performance.now() del reloj falso son sus ticks.
  const ticks = await page.evaluate(() => Math.round(performance.now()));
  const align = (15 - (ticks % 16) + 16) % 16;
  if (align > 0) await page.clock.runFor(align);
  if ((await page.evaluate(() => Math.round(performance.now()))) % 16 !== 15) throw new Error("count-clock: el reloj no quedó alineado (ticks % 16 != 15)");
  const key = page.getByTestId(`key-${id}`);
  const before = await key.evaluate(measure);
  await key.evaluate((el) => {
    el.scrollIntoView({ block: "start", behavior: "instant" });
    window.scrollBy({ top: -120, behavior: "instant" });
  });
  // Tope: 200 intentos de 50 ms reales más un paso del reloj (con la cuenta apagada y 4 workers, ~60 s; test.slow() da 90 s).
  for (let i = 0; i < 200; i++) {
    await page.waitForTimeout(50);
    await page.clock.runFor(16);
    const first = await key.evaluate(measure);
    if (first.t === before.t) continue;
    const samples: S[] = [first];
    // 1,4 s de cuenta a 32 ms por paso: 44 pasos. Se dan hasta 50 y se mide uno más después de la cifra final.
    let done = 0;
    for (let j = 0; j < 50; j++) {
      await page.clock.runFor(32);
      const s = await key.evaluate(measure);
      samples.push(s);
      if (s.t === before.t && ++done > 1) break;
    }
    return { before, samples };
  }
  return { before, samples: [] };
}
