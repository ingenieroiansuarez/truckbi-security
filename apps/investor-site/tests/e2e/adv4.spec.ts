// Tests del adversario 4 de PR-0014 (docs/revisiones/PR-0014/adv4/e2e/adv4-0014.spec.ts), adoptados por el autor.
// Cambios respecto del original: el puerto del servidor con cabeceras (4352 -> 4322) y los títulos, que ahora llevan
// el id del hallazgo que cubren (el adversario numeró sus tests de otra forma). Las aserciones no cambian.
// Además, en el test de CLS (V2-0013-CI-01, 2026-12-15): el desplazamiento es instantáneo, porque con
// `scroll-behavior: smooth` el segundo desplazamiento cortaba al primero y la cifra quedaba a miles de px
// fuera de la ventana sin contar; el test exige ver el arranque de la cuenta (un valor por debajo del 10 % del
// final, entre las muestras de la cuenta), para no pasar sin medirla; las muestras se toman con el reloj
// de la página bajo control del test, cada 32 ms (support/count-clock.ts, V1-0015-03), porque en una máquina
// cargada no llegaban cuadros al arrancar la cuenta, con la cifra antes de arrancar y el primer cuadro 1 ms después
// del arranque, sin que el test escriba en la página (V3-0015-01, V4-0015-01, V5-0015-01), con un test por cifra;
// y la posición de la lede se mide con offsetTop (la caja en el layout) y no con
// getBoundingClientRect, que suma la animación de entrada `lede-in` (translateY de 16 px), que no es un salto
// de layout. La aserción final no cambia.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { samplesWhileCounting } from "./support/count-clock";

const HEADERS = "http://localhost:4322";

/** Píxeles que cambian más de 15 niveles de gris entre dos capturas (el lienzo pausado tiene ~100 de ruido). */
// Tipo de la captura sin depender de @types/node (el sitio no lo instala); el cuerpo y las aserciones son los del adversario.
type Shot = Awaited<ReturnType<Page["screenshot"]>>;
async function changed(page: Page, a: Shot, b: Shot): Promise<number> {
  return page.evaluate(async ([x, y]: [string, string]) => {
    const load = async (d: string) => { const i = new Image(); i.src = d; await i.decode(); return i; };
    const [ia, ib] = [await load(x), await load(y)];
    const c = document.createElement("canvas"); c.width = ia.width; c.height = ia.height;
    const g = c.getContext("2d")!;
    g.drawImage(ia, 0, 0); const da = g.getImageData(0, 0, c.width, c.height).data;
    g.drawImage(ib, 0, 0); const db = g.getImageData(0, 0, c.width, c.height).data;
    let n = 0;
    for (let k = 0; k < da.length; k += 4) {
      const la = (da[k]! + da[k + 1]! + da[k + 2]!) / 3, lb = (db[k]! + db[k + 1]! + db[k + 2]!) / 3;
      if (Math.abs(la - lb) > 15) n++;
    }
    return n;
  }, [`data:image/png;base64,${a.toString("base64")}`, `data:image/png;base64,${b.toString("base64")}`] as [string, string]);
}


/** Registra cada texto distinto que toman las cifras [data-count] mientras se recorre la página. */
async function watchCounters(page: Page) {
  await page.addInitScript(() => {
    (window as unknown as { __seen: string[] }).__seen = [];
    document.addEventListener("DOMContentLoaded", () => {
      const seen = (window as unknown as { __seen: string[] }).__seen;
      const finals = new Map<Element, string>();
      document.querySelectorAll("[data-count]").forEach((el) => finals.set(el, el.textContent ?? ""));
      new MutationObserver((ms) => {
        for (const m of ms) {
          const el = (m.target.nodeType === 3 ? m.target.parentElement : m.target) as Element | null;
          if (el && finals.has(el) && el.textContent !== finals.get(el)) seen.push(`${finals.get(el)} -> ${el.textContent}`);
        }
      }).observe(document.body, { subtree: true, childList: true, characterData: true });
    });
  });
}

async function scrollAll(page: Page) {
  for (const id of ["que-es", "beneficios", "diferencia", "arquitectura", "construccion", "presupuesto-hardware", "costos", "roadmap", "mvp", "avance"]) {
    await page.getByTestId(`key-${id}`).scrollIntoViewIfNeeded();
    await page.waitForTimeout(250);
  }
  await page.waitForTimeout(1600);
}

test.describe("movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });
  test("ADV-0014-105a: con movimiento reducido las cifras nunca cambian de texto", async ({ page }) => {
    await watchCounters(page);
    await page.goto("/");
    await scrollAll(page);
    expect(await page.evaluate(() => (window as unknown as { __seen: string[] }).__seen)).toEqual([]);
  });
});

test("ADV-0014-105b: con la pausa pulsada antes de bajar, las cifras nunca cambian de texto", async ({ page }) => {
  await watchCounters(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Pausar animación" }).click();
  await scrollAll(page);
  expect(await page.evaluate(() => (window as unknown as { __seen: string[] }).__seen)).toEqual([]);
});

test("ADV-0014-105c (control): sin reducción, las cifras sí cuentan", async ({ page }) => {
  await watchCounters(page);
  await page.goto("/");
  await scrollAll(page);
  expect((await page.evaluate(() => (window as unknown as { __seen: string[] }).__seen)).length).toBeGreaterThan(0);
});

// Un test por cifra: cada uno carga la página una vez y mide una sola cuenta.
for (const id of ["presupuesto-hardware", "costos", "roadmap", "mvp", "avance"]) {
  test(`control del adversario 4: la cuenta de la cifra no mueve el contenido de abajo (CLS, ${id})`, async ({ page }) => {
    test.slow(); // ~50 pasos del reloj de la página, cada uno lento en una máquina cargada: presupuesto, no aserción
    const report: string[] = [];
    // Reloj de la página bajo control del test (support/count-clock.ts). Mide la altura de la cifra y la posición
    // de la lede mientras cuenta.
    const { before, samples } = await samplesWhileCounting(page, id, (el) => {
      const lede = el.parentElement?.querySelector(".lede") as HTMLElement | null;
      return { h: el.getBoundingClientRect().height, y: lede ? lede.offsetTop : 0, t: (el.querySelector(".key-v") as HTMLElement).textContent ?? "" };
    });
    // La cifra antes de arrancar y desde el primer cuadro de la cuenta hasta los de después de la cifra final.
    const all = [before, ...samples];
    const hs = new Set(all.map((s) => Math.round(s.h)));
    const ys = new Set(all.map((s) => Math.round(s.y)));
    // Cuenta vista si se vio el arranque (un valor por debajo del 10 % del final), que es cuando la cifra es más
    // corta; dos textos cualesquiera no bastan (ADV-0015-02). Solo cuentan las muestras de la cuenta.
    const values = samples.map((s) => Number((s.t.match(/\d[\d.]*/)?.[0] ?? "").replace(/\./g, "")));
    const counted = values.length > 0 && Math.min(...values) < 0.1 * Math.max(...values);
    if (!counted) report.push(`${id}: la cifra no contó mientras se medía`);
    else if (hs.size > 1 || ys.size > 1) report.push(`${id}: alturas ${[...hs].join("/")} lede.top ${[...ys].join("/")} textos ${[...new Set(all.map((s) => s.t))].slice(0, 3).join(" | ")}`);
    expect(report).toEqual([]);
  });
}

test("ADV-0014-99: con la pausa pulsada antes de que cargue el gabinete 3D, el gabinete no gira", async ({ page }) => {
  await page.route(/Assembly3D\.[^/]*\.js$/, async (route) => {
    await new Promise((r) => setTimeout(r, 2500));
    await route.continue();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Pausar animación" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-motion-paused", "");
  const canvas = page.locator(".asm-stage canvas");
  await canvas.scrollIntoViewIfNeeded({ timeout: 30_000 });
  await expect(canvas).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(1500);
  const a = await canvas.screenshot();
  await page.waitForTimeout(1500);
  const b = await canvas.screenshot();
  expect(await changed(page, a, b), "el gabinete siguió girando con la animación de la página en pausa").toBeLessThan(1000);
});

test("ADV-0014-99 (control): con la pausa pulsada después de cargar, el gabinete no gira", async ({ page }) => {
  await page.goto("/");
  const canvas = page.locator(".asm-stage canvas");
  await canvas.scrollIntoViewIfNeeded({ timeout: 30_000 });
  await expect(canvas).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Pausar animación" }).click();
  await page.waitForTimeout(1500);
  const a = await canvas.screenshot();
  await page.waitForTimeout(1500);
  const b = await canvas.screenshot();
  expect(await changed(page, a, b)).toBeLessThan(1000);
});

test("ADV-0014-100: la lección del caso 'Corte de energía sin conductor' coincide con la regla que decidió", async ({ page }) => {
  await page.goto("/");
  const sim = page.locator("#pruebelo");
  await sim.scrollIntoViewIfNeeded();
  await sim.getByRole("button", { name: "Corte de energía sin conductor" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "ALERT", { timeout: 8_000 });
  await expect(sim.getByTestId("log")).toContainText("R-005");
  const lesson = await sim.locator(".sim-lesson").textContent({ timeout: 8_000 });
  // ADR-0016 §3: "corte de energía desatendido (R-005) no necesita una segunda evidencia". El paso 1 dice que la señal
  // "no cuenta como evidencia". Una lección que pide dos evidencias contradice ambos.
  expect(lesson).not.toMatch(/Dos evidencias/i);
});

for (const slug of ["resumen-ejecutivo", "presupuesto", "roadmap", "arquitectura-y-seguridad"]) {
  test(`ADV-0014-101: axe WCAG 2.2 AA en /documentos/${slug}`, async ({ page }) => {
    await page.goto(`/documentos/${slug}`);
    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.length}`)).toEqual([]);
  });
}

test("ADV-0014-101b: /documentos/* tiene landmark main y no tiene violaciones de ningún impacto en el dossier", async ({ page }) => {
  await page.goto("/documentos/dossier-completo");
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  console.log(JSON.stringify(results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.length}`)));
  expect(await page.locator("main").count(), "la página imprimible no tiene landmark main").toBeGreaterThan(0);
  expect(results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.length}`)).toEqual([]);
});

test("control del adversario 4: las páginas de documentos sirven sin violar la CSP real", async ({ page }) => {
  const csp: string[] = [];
  page.on("console", (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) csp.push(m.text()); });
  for (const slug of ["dossier-completo", "presupuesto"]) {
    await page.goto(`${HEADERS}/documentos/${slug}`);
    await page.waitForLoadState("networkidle");
  }
  expect(csp).toEqual([]);
});

