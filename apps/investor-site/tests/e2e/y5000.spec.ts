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
});

test("el gabinete 3D carga sin mover el contenido de abajo (CLS)", async ({ page }) => {
  // Se retrasa el código del gabinete para medir su lugar antes y después de que aparezca.
  await page.route(/Assembly3D[^/]*\.js$/, async (route) => {
    await new Promise((r) => setTimeout(r, 1500));
    await route.continue();
  });
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const slot = page.locator(".asm-slot");
  const before = await slot.evaluate((el) => Math.round(el.getBoundingClientRect().height));
  await expect(page.locator(".asm")).toBeAttached({ timeout: 20_000 });
  await page.waitForTimeout(300);
  const after = await slot.evaluate((el) => Math.round(el.getBoundingClientRect().height));
  expect(after).toBe(before);
});
