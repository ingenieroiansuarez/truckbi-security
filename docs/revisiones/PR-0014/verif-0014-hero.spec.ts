import { expect, test, type Page } from "@playwright/test";
async function diff(page: Page, a: Buffer, b: Buffer): Promise<number> {
  return page.evaluate(async ([x, y]) => {
    const load = (s: string) => new Promise<ImageData>((res) => {
      const img = new Image();
      img.onload = () => { const c = document.createElement("canvas"); c.width = img.width; c.height = img.height; const g = c.getContext("2d")!; g.drawImage(img, 0, 0); res(g.getImageData(0, 0, c.width, c.height)); };
      img.src = "data:image/png;base64," + s;
    });
    const [p, q] = [await load(x!), await load(y!)];
    let n = 0;
    for (let i = 0; i < p.data.length; i += 4) if (Math.abs(p.data[i]! - q.data[i]!) + Math.abs(p.data[i + 1]! - q.data[i + 1]!) + Math.abs(p.data[i + 2]! - q.data[i + 2]!) > 30) n++;
    return n;
  }, [a.toString("base64"), b.toString("base64")]);
}
test.describe("reducido", () => {
  test.use({ reducedMotion: "reduce" });
  test("hero con movimiento reducido: diferencia entre cuadros", async ({ page }) => {
    await page.goto("http://localhost:4321/");
    const canvas = page.locator(".hero-canvas canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await page.mouse.move(0, 0);
    for (const t of [1000, 3000, 5000]) {
      await page.waitForTimeout(t);
      const a = await canvas.screenshot();
      await page.waitForTimeout(400);
      const b = await canvas.screenshot();
      console.log(`hero reducido +${t} ms: píxeles distintos en 0,4 s = ${await diff(page, a, b)}`);
    }
  });
});
