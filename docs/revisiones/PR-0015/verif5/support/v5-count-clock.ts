// Mide una cifra mientras cuenta, con el reloj de la página bajo control del test (page.clock).
// Con el reloj real, en una máquina cargada (runners de GitHub, WebGL por software) la página no recibía cuadros
// en el tramo inicial de la cuenta, cuando la cifra es más corta: el test no veía lo que tenía que medir
// (run 49597273386, "la cifra no contó"). Con el reloj falso, la cuenta solo avanza cuando el test lo pide y se
// mide después de cada paso. No depende de cómo el sitio evita el salto: el arranque se reconoce porque el texto
// deja de ser la cifra final.
//
// Qué se ve y qué no (V3-0015-01, V3-0015-02, V4-0015-01, V4-0015-05):
// - El primer cuadro de la cuenta (t = 0, la cifra en 0: "US$0 a US$0") no se puede alcanzar con el reloj falso,
//   porque su primer requestAnimationFrame llega de 1 a 16 ms después del arranque. Ese estado, el de la cifra más
//   corta, se mide aparte (`zero`) y ANTES del primer cuadro de la página: con el reloj detenido, se espera tiempo
//   real a que IntersectionObserver vea la cifra y arranque la cuenta (lo que la página haga al arrancar ya está
//   hecho, pero ningún cuadro corrió), se pone en 0 el número que la página cuenta en cada [data-count] (el
//   primero, como figureAt(parts, 0)), se mide y se devuelve el texto. Luego un paso de 16 ms tiene que cambiar
//   el texto; si no cambia, la cuenta aún no había arrancado y se repite.
//   Límite: si el observador dispara justo entre la medida de `zero` y ese paso, `zero` se tomó antes del arranque.
//   Con una página correcta eso da rojo (nunca verde falso); la espera real previa de 300 ms lo hace improbable.
// - Después se mide cada 32 ms (dos cuadros a 60 Hz) hasta que vuelve la cifra final. Un salto que dure menos de
//   dos cuadros puede quedar entre dos medidas: es el límite conocido de este muestreo.
// - `samples` son solo estados que escribió la página; `zero` es el único que escribe el test.
import type { Page } from "@playwright/test";

export interface CountSamples<S> {
  /** Estado de t = 0 escrito por el test antes del primer cuadro de la cuenta; null si la cuenta no arrancó. */
  zero: S | null;
  /** Medidas tras cada paso del reloj, solo con textos que escribió la página. Vacío si la cuenta no arrancó. */
  samples: S[];
}

/** Carga la página con el reloj falso, lleva la cifra `id` a la vista y mide `measure` durante la cuenta. */
export async function samplesWhileCounting<S extends { t: string }>(page: Page, id: string, measure: (key: HTMLElement) => S): Promise<CountSamples<S>> {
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
  await page.waitForTimeout(Number(process.env.V5_WAIT ?? 300));
  // Tope: 200 intentos de 50 ms reales más un paso del reloj (con la cuenta apagada y 4 workers, ~60 s; test.slow() da 90 s).
  for (let i = 0; i < 200; i++) {
    // Tres llamadas: con el reloj detenido no corre ningún cuadro de la página entre ellas.
    const texts = await key.evaluate((el) =>
      [...el.querySelectorAll<HTMLElement>("[data-count]")].map((n) => {
        const text = n.textContent ?? "";
        n.textContent = text.replace(/\d[\d.]*(,\d+)?/, (_m, dec?: string) => `0${dec ? `,${"0".repeat(dec.length - 1)}` : ""}`);
        return text;
      }),
    );
    const zero = await key.evaluate(measure);
    await key.evaluate((el, saved) => {
      el.querySelectorAll<HTMLElement>("[data-count]").forEach((n, j) => (n.textContent = saved[j] ?? ""));
    }, texts);
    await page.clock.runFor(16);
    const first = await key.evaluate(measure);
    if (first.t !== final) {
      const samples: S[] = [first];
      // 1,4 s de cuenta a 32 ms por paso: 44 pasos. Se dan hasta 50 y se mide uno más después de la cifra final.
      let done = 0;
      for (let j = 0; j < 50; j++) {
        await page.clock.runFor(32);
        const s = await key.evaluate(measure);
        samples.push(s);
        if (s.t === final && ++done > 1) break;
      }
      return { zero, samples };
    }
    await page.waitForTimeout(50);
  }
  return { zero: null, samples: [] };
}
