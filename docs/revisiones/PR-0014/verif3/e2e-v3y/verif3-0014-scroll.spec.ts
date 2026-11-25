// Verificador 3: ADV-0014-72, scroll con movimiento reducido, aislando el canvas (se oculta el contenido que pasa por encima).
import { expect, test, type Page } from "@playwright/test";
async function diff(page: Page, a: Buffer, b: Buffer): Promise<number> {
  return page.evaluate(async ([x, y]) => {
    const load = (s: string) => new Promise<ImageData>((res) => { const img = new Image(); img.onload = () => { const c = document.createElement("canvas"); c.width = img.width; c.height = img.height; const g = c.getContext("2d")!; g.drawImage(img, 0, 0); res(g.getImageData(0, 0, c.width, c.height)); }; img.src = "data:image/png;base64," + s; });
    const [p, q] = [await load(x!), await load(y!)]; let n = 0;
    for (let i = 0; i < p.data.length; i += 4) if (Math.abs(p.data[i]! - q.data[i]!) + Math.abs(p.data[i + 1]! - q.data[i + 1]!) + Math.abs(p.data[i + 2]! - q.data[i + 2]!) > 30) n++;
    return n;
  }, [a.toString("base64"), b.toString("base64")]);
}
const hide = `body *:not(.hero-canvas):not(.hero-canvas *) { visibility: hidden !important; } .hero-canvas::after { display: none !important; }`;
for (const reduced of [true, false]) {
  test.describe(reduced ? "reducido" : "con movimiento y en pausa", () => {
    test.use({ reducedMotion: reduced ? "reduce" : "no-preference" });
    test.setTimeout(240_000);
    test(`scroll y puntero: ${reduced ? "reducido" : "pausa"}`, async ({ page }) => {
      await page.goto("/");
      const canvas = page.locator(".hero-canvas canvas");
      await expect(canvas).toBeVisible({ timeout: 60_000 });
      if (!reduced) { await page.locator("#hero-pause").click(); await expect(page.locator("#hero-pause")).toHaveAttribute("aria-pressed", "true"); }
      await page.addStyleTag({ content: hide });
      await page.waitForTimeout(2500);
      const a = await canvas.screenshot();
      await page.mouse.move(900, 500, { steps: 10 });
      await page.waitForTimeout(1000);
      const b = await canvas.screenshot();
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight / 2));
      await page.waitForTimeout(2000);
      const c = await canvas.screenshot();
      const shot = await page.locator(".hero-canvas").getAttribute("data-shot");
      const r = [await diff(page, a, b), await diff(page, a, c)];
      console.log(`V3 ADV-72 ${reduced ? "reducido" : "pausa"}: puntero ${r[0]} px, scroll ${r[1]} px, data-shot=${shot}`);
      expect(r[0]).toBe(0);
      if (reduced) { expect(r[1]).toBe(0); expect(shot).toBe("inicio"); }
    });
  });
}
