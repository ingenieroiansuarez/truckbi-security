// E2E del verificador 2 de PR-0014 (commit 23997ff). Se copia a tests/e2e-v2/ de la copia del verificador.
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
async function frames(page: Page, sel: string, gap = 500) {
  const c = page.locator(sel);
  const a = await c.screenshot(); await page.waitForTimeout(gap); const b = await c.screenshot();
  return { n: await diff(page, a, b), equal: a.equals(b) };
}

test.describe("V-0014-01", () => {
  test("todas las variantes de evidencia tras el cierre terminan en NORMAL al confirmar", async ({ page }) => {
    await page.goto("/");
    const sim = page.locator("#pruebelo");
    await sim.scrollIntoViewIfNeeded();
    await expect(sim.locator("astro-island").first()).not.toHaveAttribute("ssr", { timeout: 15_000 });
    for (const ev of ["Cortar energía", "Abrir puerta"]) {
      await sim.getByRole("button", { name: "Reiniciar" }).click();
      for (const name of ["Autenticar conductor", "Presionar pánico", "Cerrar incidente", ev]) await sim.getByRole("button", { name, exact: true }).click();
      const before = await sim.getByTestId("security").getAttribute("data-value");
      if (before !== "RECOVERY") { console.log(`${ev}: tras el cierre queda ${before}; no aplica la confirmación`); continue; }
      await sim.getByRole("button", { name: "Confirmar cierre", exact: true }).click();
      await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "NORMAL");
      // Con conductor, abrir la puerta no es evidencia (R-002), así que solo el corte deja evidencia nueva.
      if (ev === "Cortar energía") await expect(sim.getByTestId("log")).toContainText("queda registrada");
    }
  });
});

test.describe("V-0014-05 con movimiento", () => {
  test("pausa: el canvas queda quieto (medido en píxeles) y se reanuda", async ({ page }) => {
    test.setTimeout(240_000);
    await page.goto("/");
    const sel = ".hero-canvas canvas";
    await expect(page.locator(sel)).toBeVisible({ timeout: 20_000 });
    await page.mouse.move(5, 5);
    await page.waitForTimeout(1500);
    const moving = await frames(page, sel);
    console.log(`hero en movimiento: ${moving.n} px distintos en 0,5 s`);
    expect(moving.n).toBeGreaterThan(0);
    const btn = page.locator("#hero-pause");
    await btn.focus(); await page.keyboard.press("Space"); // con teclado
    await expect(btn).toHaveAttribute("aria-pressed", "true");
    await expect(btn).toHaveText("Reanudar animación");
    const res: number[] = [];
    for (const t of [300, 1500, 3000]) { await page.waitForTimeout(t); const f = await frames(page, sel); res.push(f.n); }
    console.log(`hero pausado: px distintos = ${res.join(", ")}`);
    expect(res.every((n) => n === 0)).toBe(true);
    await btn.click();
    await expect(btn).toHaveAttribute("aria-pressed", "false");
    await page.waitForTimeout(800);
    const again = await frames(page, sel);
    console.log(`hero reanudado: ${again.n} px`);
    expect(again.n).toBeGreaterThan(0);
  });

  test("pausar antes de que la escena termine de cargar también la detiene", async ({ page }) => {
    await page.route("**/_astro/JourneyScene*.js", async (r) => { await new Promise((ok) => setTimeout(ok, 2500)); await r.continue(); });
    await page.goto("/");
    const btn = page.locator("#hero-pause");
    await btn.click();
    await expect(btn).toHaveAttribute("aria-pressed", "true");
    const sel = ".hero-canvas canvas";
    await expect(page.locator(sel)).toBeVisible({ timeout: 20_000 });
    await page.mouse.move(5, 5);
    await page.waitForTimeout(2500);
    const f = await frames(page, sel);
    console.log(`pausa previa a la hidratación: botón=${await btn.getAttribute("aria-pressed")} texto="${await btn.textContent()}"; px distintos en 0,5 s = ${f.n}`);
    expect(f.n).toBe(0);
  });
});

test.describe("V-0014-05 con movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });
  test("la escena no cambia ni un píxel y el botón no está", async ({ page }) => {
    await page.goto("/");
    const sel = ".hero-canvas canvas";
    await expect(page.locator(sel)).toBeVisible({ timeout: 20_000 });
    await page.mouse.move(5, 5);
    await expect(page.locator("#hero-pause")).toBeHidden();
    const res: number[] = [];
    for (const t of [1000, 3000, 5000]) { await page.waitForTimeout(t); res.push((await frames(page, sel, 400)).n); }
    console.log(`hero reducido: px distintos = ${res.join(", ")}`);
    expect(res.at(-1)).toBe(0);
  });
});

test("ADV-0014-07: texto visible del gabinete sobre el SSD", async ({ page }) => {
  await page.goto("/");
  const asm = page.locator("#ensamblaje");
  await asm.scrollIntoViewIfNeeded();
  await expect(asm.locator(".asm-list button")).toHaveCount(8, { timeout: 20_000 });
  const ssd = asm.locator(".asm-list button", { hasText: "SSD de datos" });
  console.log(`texto del SSD: "${(await ssd.innerText()).replace(/\s+/g, " ")}"`);
  await expect(ssd).not.toContainText("cifrados");
});

test("V-0014-02 / ADV-0014-05: cada pieza dice consultado o supuesto, y las filas agregadas avisan", async ({ page }) => {
  await page.goto("/");
  const rows = page.locator("#presupuesto-hardware table.unit-table tbody tr:not(.unit-sum)");
  const n = await rows.count();
  const out: string[] = [];
  for (let i = 0; i < n; i++) out.push((await rows.nth(i).innerText()).replace(/\s+/g, " ").trim());
  console.log(out.join("\n"));
  expect(n).toBe(12);
  for (const r of out) expect(r).toMatch(/Precio consultado|Supuesto$|Consultado en parte, el resto es supuesto$/);
  const costs = page.locator("#costos");
  await costs.scrollIntoViewIfNeeded();
  await expect(costs.locator("astro-island").first()).not.toHaveAttribute("ssr", { timeout: 15_000 });
  const f2 = costs.locator("details.cost-detail").nth(1);
  await f2.locator("summary").click();
  await expect(f2.getByRole("row", { name: /Tres kits/ })).toContainText("supuesto");
  const f3 = costs.locator("details.cost-detail").nth(2);
  await f3.locator("summary").click();
  const unitRow = f3.getByRole("row", { name: /Kit de banco más DC-DC|unidades|Equipos automotrices/ }).first();
  console.log(`fila de unidades F3: "${(await unitRow.innerText()).replace(/\s+/g, " ")}"`);
  await expect(unitRow).toContainText("supuesto");
});
