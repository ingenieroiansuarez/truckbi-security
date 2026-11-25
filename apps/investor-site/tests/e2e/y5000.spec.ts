import { expect, test } from "@playwright/test";

// Rediseño "año 5000" de toda la página (24 de noviembre de 2026).

test("cada capítulo se numera en orden, del 01 al 11, sin que el lector de pantalla lo lea", async ({ page }) => {
  await page.goto("/");
  const heads = await page.locator(".section-head").evaluateAll((els) =>
    els.map((e) => ({ content: getComputedStyle(e, "::before").content, inc: getComputedStyle(e).counterIncrement, chapter: e.closest("section")?.id })),
  );
  // Once capítulos, en el mismo orden del menú; el contador los numera en el orden del documento.
  const menu = await page.locator("nav[aria-label=Secciones] a").evaluateAll((els) => els.map((e) => e.getAttribute("href")?.slice(1)));
  expect(heads.map((h) => h.chapter)).toEqual(menu);
  for (const h of heads) {
    expect(h.inc).toBe("chapter 1");
    // El texto alternativo vacío (/ "") lo oculta a los lectores de pantalla.
    expect(h.content).toBe('"Capítulo " counter(chapter, decimal-leading-zero) " de 11" / ""');
  }
  expect(await page.locator("main").evaluate((m) => getComputedStyle(m).counterReset)).toBe("chapter 0");
  // "de 11" está escrito en el CSS: si cambia el número de capítulos, este test lo recuerda.
  expect(heads).toHaveLength(11);
  // El número se ve: el pseudoelemento tiene caja y alto (ADV-0014-113).
  const boxes = await page.locator(".section-head").evaluateAll((els) =>
    els.map((e) => ({ display: getComputedStyle(e, "::before").display, h: parseFloat(getComputedStyle(e, "::before").height) || 0 })),
  );
  for (const b of boxes) {
    expect(b.display).not.toBe("none");
    expect(b.h).toBeGreaterThan(8);
  }
});

// ADV-0014-110: el lugar del gabinete es su misma estructura servida en el HTML, así que cuadra a cualquier ancho:
// ni salto al hidratar ni hueco debajo.
for (const width of [280, 360, 412, 480, 768, 1080, 1120, 1280, 1440]) {
  test(`a ${width} px el gabinete 3D carga sin mover el contenido de abajo ni dejar hueco`, async ({ browser }) => {
    const ctx = await browser.newContext({ viewport: { width, height: 900 } });
    const page = await ctx.newPage();
    await page.route(/Assembly3D[^/]*\.js$/, async (route) => {
      await new Promise((r) => setTimeout(r, 4000));
      await route.continue();
    });
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await page.evaluate(() => document.fonts.ready);
    const slot = page.locator(".asm-slot");
    // El "antes" se mide con la isla todavía sin cargar: si ya hay lienzo, el test no probaría nada (V7-02).
    const before = await slot.evaluate((el) => ({ h: el.getBoundingClientRect().height, canvases: el.querySelectorAll("canvas").length }));
    expect(before.canvases, "la isla ya había cargado al medir el antes").toBe(0);
    // Mientras carga se ve la lista de capas del servidor.
    await expect(slot.locator(".asm-list li")).toHaveCount(8);
    await expect(slot.locator(".asm-stage canvas, .asm-stage .asm-fallback").first()).toBeAttached();
    await expect.poll(async () => slot.locator("canvas").count(), { timeout: 20_000 }).toBeGreaterThan(0);
    await page.waitForTimeout(300);
    const after = await slot.evaluate((el) => {
      const asm = el.querySelector(".asm")!.getBoundingClientRect().height;
      return { slot: el.getBoundingClientRect().height, asm };
    });
    expect(Math.abs(after.slot - before.h), "salto al hidratar").toBeLessThanOrEqual(1);
    expect(Math.abs(after.slot - after.asm), "hueco bajo el gabinete").toBeLessThanOrEqual(1);
    await ctx.close();
  });
}

// ADV-0014-115 (V7-01): la barra y la portada usan el mismo alto, así que la portada llena justo la pantalla
// y no asoma el capítulo siguiente.
for (const vp of [{ width: 1280, height: 800 }, { width: 412, height: 860 }, { width: 1440, height: 900 }]) {
  test(`a ${vp.width}×${vp.height} la portada termina en el borde de la pantalla y main empieza bajo la barra`, async ({ browser }) => {
    const ctx = await browser.newContext({ viewport: vp });
    const page = await ctx.newPage();
    await page.goto("/");
    await page.evaluate(() => document.fonts.ready);
    const m = await page.evaluate(() => ({
      bar: document.querySelector(".topbar")!.getBoundingClientRect().height,
      main: document.querySelector("main")!.getBoundingClientRect().top + scrollY,
      heroEnd: document.querySelector(".hero")!.getBoundingClientRect().bottom + scrollY,
      vh: innerHeight,
    }));
    expect(Math.abs(m.main - m.bar), "main empieza bajo la barra").toBeLessThanOrEqual(1);
    expect(Math.abs(m.heroEnd - m.vh), "la portada termina en el borde de la pantalla").toBeLessThanOrEqual(1);
    await ctx.close();
  });
}
