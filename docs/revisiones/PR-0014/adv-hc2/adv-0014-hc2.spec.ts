import { expect, test, type Page } from "@playwright/test";

const BASE = "http://localhost:4510/";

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

// ADV-0014-70: la pausa pulsada antes de que hidrate la isla se pierde.
test("ADV-0014-70: pausa pulsada antes de hidratar deja la escena en movimiento con el botón en 'Reanudar'", async ({ page }) => {
  await page.route(/HeroScene\..*\.js$/, async (route) => {
    await new Promise((r) => setTimeout(r, 2500));
    await route.continue();
  });
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  const btn = page.locator("#hero-pause");
  await btn.click();
  await expect(btn).toHaveAttribute("aria-pressed", "true");
  await expect(btn).toHaveText("Reanudar animación");
  const canvas = page.locator(".hero-canvas canvas");
  await expect(canvas).toBeVisible({ timeout: 20_000 });
  await page.mouse.move(0, 0);
  await page.waitForTimeout(2000);
  const a = await canvas.screenshot();
  await page.waitForTimeout(600);
  const b = await canvas.screenshot();
  const n = await diff(page, a, b);
  console.log(`ADV-70 píxeles distintos con el botón en pausa: ${n}`);
  expect(n, "el botón dice que la escena está en pausa").toBe(0);
});

// ADV-0014-71: la animación del flujo (animateMotion infinito) y la barra del sprint activo (blink infinito)
// no se detienen con ningún control; el botón de pausa de la portada no las alcanza.
test("ADV-0014-71: el flujo SVG sigue animándose tras pulsar 'Pausar animación' y no tiene control propio", async ({ page }) => {
  await page.goto(BASE);
  await page.locator("#hero-pause").click();
  const svg = page.locator(".flow-svg");
  await svg.scrollIntoViewIfNeeded();
  const paused = await svg.evaluate((s) => (s as SVGSVGElement).animationsPaused());
  const x0 = await page.locator(".flow-dot").first().evaluate((c) => (c as SVGGraphicsElement).getCTM()!.e);
  await page.waitForTimeout(700);
  const x1 = await page.locator(".flow-dot").first().evaluate((c) => (c as SVGGraphicsElement).getCTM()!.e);
  const controls = await page.locator("figure.flow button").count();
  const blink = await page.locator('.phase-progress span[data-status="active"]').first().evaluate((el) =>
    el.getAnimations().map((a) => `${(a as CSSAnimation).animationName}:${a.effect?.getTiming().iterations}`));
  console.log(`ADV-71 flujo en pausa=${paused} x0=${x0} x1=${x1} controles=${controls} blink=${JSON.stringify(blink)}`);
  expect(paused || x0 === x1 || controls > 0, "contenido en movimiento > 5 s sin mecanismo de pausa (WCAG 2.2.2)").toBe(true);
  expect(blink.some((b) => b.endsWith(":Infinity")), "parpadeo infinito sin pausa").toBe(false);
});

// ADV-0014-72: con movimiento reducido, mover el puntero sigue moviendo la cámara de la escena 3D.
test.describe("reducido", () => {
  test.use({ reducedMotion: "reduce" });
  test("ADV-0014-72: con prefers-reduced-motion el puntero sigue moviendo la escena", async ({ page }) => {
    await page.goto(BASE);
    const canvas = page.locator(".hero-canvas canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await page.mouse.move(10, 10);
    await page.waitForTimeout(1500);
    const a = await canvas.screenshot();
    await page.mouse.move(1200, 700, { steps: 10 });
    await page.waitForTimeout(500);
    const b = await canvas.screenshot();
    const n = await diff(page, a, b);
    console.log(`ADV-72 píxeles distintos al mover el puntero con movimiento reducido: ${n}`);
    expect(n, "la escena no debería moverse con movimiento reducido").toBe(0);
  });
});
