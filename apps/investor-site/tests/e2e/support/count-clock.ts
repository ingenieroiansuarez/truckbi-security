// Mide una cifra mientras cuenta, con el reloj de la página bajo control del test (page.clock).
// Con el reloj real, en una máquina cargada (runners de GitHub, WebGL por software) la página no recibía cuadros
// en el tramo inicial de la cuenta, cuando la cifra es más corta: el test no veía lo que tenía que medir
// (run 49597273386, "la cifra no contó"). Con el reloj falso, la cuenta solo avanza cuando el test lo pide y se
// mide después de cada paso. No depende de cómo el sitio evita el salto: el arranque se reconoce porque el texto
// deja de ser la cifra final.
//
// Qué se ve y qué no (V3-0015-01 y -02):
// - El primer cuadro de la cuenta (t = 0, todas las cifras en 0: "US$0 a US$0") no se puede alcanzar con el reloj
//   falso, porque su primer requestAnimationFrame llega de 1 a 16 ms después del arranque. Ese estado, el de la
//   cifra más corta, se mide aparte: con la cuenta ya en marcha se ponen en 0 los números de la cifra, se mide y el
//   cuadro siguiente de la página los vuelve a escribir.
// - Después se mide cada 32 ms (dos cuadros a 60 Hz) hasta que vuelve la cifra final. Un salto que dure menos de
//   dos cuadros puede quedar entre dos medidas: es el límite conocido de este muestreo.
import type { Page } from "@playwright/test";

/** Carga la página con el reloj falso, lleva la cifra `id` a la vista y mide `measure` durante la cuenta. */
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
  // (tope: 200 intentos de 50 ms reales más el paso del reloj; en una máquina cargada, 25 a 30 s).
  const samples: S[] = [];
  for (let i = 0; i < 200 && samples.length === 0; i++) {
    await page.waitForTimeout(50);
    await page.clock.runFor(16);
    const s = await key.evaluate(measure);
    if (s.t !== final) samples.push(s);
  }
  if (samples.length === 0) return samples;
  // Estado de t = 0, medido aparte (ver arriba).
  // Con el reloj detenido no llega ningún cuadro entre estas dos llamadas.
  await key.evaluate((el) => {
    for (const n of el.querySelectorAll<HTMLElement>("[data-count]")) n.textContent = (n.textContent ?? "").replace(/\d[\d.,]*/g, "0");
  });
  samples.push(await key.evaluate(measure));
  // 1,4 s de cuenta a 32 ms por paso: 44 pasos. Se dan hasta 50 y se mide uno más después de la cifra final.
  let done = 0;
  for (let i = 0; i < 50; i++) {
    await page.clock.runFor(32);
    const s = await key.evaluate(measure);
    samples.push(s);
    if (s.t === final && ++done > 1) break;
  }
  return samples;
}
