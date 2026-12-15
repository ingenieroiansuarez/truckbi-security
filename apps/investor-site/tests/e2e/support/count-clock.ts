// Mide una cifra mientras cuenta, con el reloj de la página bajo control del test (page.clock).
// Con el reloj real, en una máquina cargada (runners de GitHub, WebGL por software) la página no recibía cuadros
// en el tramo inicial de la cuenta, cuando la cifra es más corta: el test no veía lo que tenía que medir
// (run 49597273386, "la cifra no contó"). Con el reloj falso, la cuenta solo avanza cuando el test lo pide y se
// mide después de cada paso, así que se ve el arranque y el final de la cuenta en cualquier máquina.
// No depende de cómo el sitio evita el salto: el arranque se reconoce porque el texto deja de ser la cifra final.
import type { Page } from "@playwright/test";

/** Carga la página con el reloj falso, lleva la cifra `id` a la vista y mide `measure` en cada paso de la cuenta. */
export async function samplesWhileCounting<S extends { t: string }>(page: Page, id: string, measure: (key: HTMLElement) => S): Promise<S[]> {
  await page.clock.install();
  await page.goto("/");
  // install() deja correr el tiempo; pauseAt lo detiene: desde aquí solo avanza con runFor.
  await page.clock.pauseAt((await page.evaluate(() => Date.now())) + 1000);
  const key = page.getByTestId(`key-${id}`);
  const final = (await key.evaluate(measure)).t;
  await key.evaluate((el) => {
    el.scrollIntoView({ block: "start", behavior: "instant" });
    window.scrollBy({ top: -120, behavior: "instant" });
  });
  // La cuenta arranca cuando IntersectionObserver ve la cifra, en un cuadro real del navegador, y su primer cuadro
  // llega con el siguiente paso del reloj: se espera tiempo real y se avanza 16 ms hasta que el texto cambia
  // (tope: 200 intentos, unos 10 s reales).
  const samples: S[] = [];
  for (let i = 0; i < 200 && samples.length === 0; i++) {
    await page.waitForTimeout(50);
    await page.clock.runFor(16);
    const s = await key.evaluate(measure);
    if (s.t !== final) samples.push(s);
  }
  if (samples.length === 0) return samples;
  // Pasos: 10 de 16 ms (los primeros 160 ms, donde la cifra es más corta: con easeOutCubic pasa del 10 % del final
  // a los ~50 ms) y luego de 100 ms hasta volver a la cifra final (la cuenta dura 1,4 s), más uno después. Cada
  // runFor cuesta cientos de ms en una máquina cargada (corre los timers de toda la página), por eso no se mide
  // cada cuadro.
  const steps = [...Array<number>(10).fill(16), ...Array<number>(16).fill(100)];
  let done = 0;
  for (const ms of steps) {
    await page.clock.runFor(ms);
    const s = await key.evaluate(measure);
    samples.push(s);
    if (s.t === final && ++done > 1) break;
  }
  return samples;
}
