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
test("pausa: diferencia entre cuadros a lo largo del tiempo", async ({ page }) => {
  await page.goto("http://localhost:4321/");
  const stage = page.locator("#ensamblaje .asm-stage");
  await stage.scrollIntoViewIfNeeded();
  const canvas = stage.locator("canvas");
  await expect(canvas).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(1000);
  let prev = await canvas.screenshot();
  await page.waitForTimeout(500);
  let cur = await canvas.screenshot();
  console.log("girando, píxeles distintos en 0,5 s:", await diff(page, prev, cur));
  await stage.getByRole("button", { name: "Pausar giro" }).click();
  await page.mouse.move(0, 0);
  for (const t of [500, 1500, 3000, 6000]) {
    await page.waitForTimeout(t);
    prev = await canvas.screenshot();
    await page.waitForTimeout(500);
    cur = await canvas.screenshot();
    console.log(`pausado, tras +${t} ms: píxeles distintos en 0,5 s = ${await diff(page, prev, cur)}, iguales=${prev.equals(cur)}`);
  }
});
