// Adoptado sin cambios de docs/revisiones/PR-0014/adv5/adv5-nowebgl.spec.ts (adversario 5).
import { expect, test, type Page } from "@playwright/test";

const delayAssembly = (page: Page) =>
  page.route(/Assembly3D[^/]*\.js$/, async (route) => {
    await new Promise((r) => setTimeout(r, 1500));
    await route.continue();
  });

// CONTROL del adversario 5 (pasa hoy): sin WebGL el respaldo del gabinete ocupa exactamente el lugar reservado.
test.use({ launchOptions: { args: ["--disable-webgl", "--disable-3d-apis"] } });
test("adversario 5 (control): sin WebGL el respaldo ocupa el lugar reservado (ni salto ni hueco de más de 2 px)", async ({ page }) => {
  await delayAssembly(page);
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const slot = page.locator(".asm-slot");
  const before = await slot.evaluate((el) => Math.round(el.getBoundingClientRect().height));
  await expect(page.locator("#ensamblaje").getByText("Este navegador no puede mostrar la vista 3D.")).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(300);
  const r = await slot.evaluate((el) => {
    const isl = el.querySelector("astro-island")!;
    return {
      after: Math.round(el.getBoundingClientRect().height),
      content: Math.round(Array.from(isl.children).reduce((s, k) => s + k.getBoundingClientRect().height, 0)),
    };
  });
  expect.soft(Math.abs(r.after - before), "salto").toBeLessThanOrEqual(2);
  expect(Math.abs(r.after - r.content), "hueco vacío bajo el respaldo").toBeLessThanOrEqual(2);
});
