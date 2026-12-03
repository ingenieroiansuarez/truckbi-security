import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

async function hydrateAll(page: Page) {
  for (const id of ["proyecto", "pruebelo", "arquitectura", "hardware", "ensamblaje", "roadmap", "costos"]) {
    await page.locator(`#${id}`).scrollIntoViewIfNeeded();
    await page.waitForTimeout(300);
  }
  await expect(page.locator("astro-island[ssr]")).toHaveCount(0, { timeout: 20_000 });
}

test("ADV-58: CSP de vercel.json frente a lo que carga el HTML", async ({ page }) => {
  const violations: string[] = [];
  const consoleErrors: string[] = [];
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => {
      (window as unknown as { __v: string[] }).__v ??= [];
      (window as unknown as { __v: string[] }).__v.push(`${e.violatedDirective} ${e.blockedURI}`);
    });
  });
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  const resp = await page.goto("http://localhost:4322/");
  expect(resp?.headers()["content-security-policy"]).toContain("default-src 'self'");
  await hydrateAll(page);
  const v = await page.evaluate(() => (window as unknown as { __v?: string[] }).__v ?? []);
  console.log("CSP violations:", JSON.stringify(v), "console errors:", JSON.stringify(consoleErrors));
  expect(v).toEqual([]);
});

test("ADV-57: la tasa '999.9' se acepta en silencio como 9.999", async ({ page }) => {
  await page.goto("/");
  const costs = page.locator("#costos");
  await costs.scrollIntoViewIfNeeded();
  await expect(costs.locator("astro-island").first()).not.toHaveAttribute("ssr", { timeout: 15_000 });
  await costs.getByRole("button", { name: "Dólares (USD)" }).click();
  const input = costs.getByLabel("Tasa de cambio supuesta, COP por USD");
  await input.fill("999.9");
  console.log("valor en el campo:", await input.inputValue(), "total:", await costs.getByTestId("cost-total").innerText());
  await expect(costs.getByText("Escriba una tasa entre 1.000 y 10.000")).toBeVisible(); // falla: se acepta 9999
});

test("ADV-60: axe con todas las islas hidratadas (incluye client:only)", async ({ page }) => {
  await page.goto("/");
  await hydrateAll(page);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const all = r.violations.map((v) => `${v.impact} ${v.id}: ${v.nodes.length}`);
  console.log("axe hidratado:", JSON.stringify(all));
  const serious = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => v.id)).toEqual([]);
});

test("ADV-61: el test 'sin errores de JS' mide antes de que hidraten las islas", async ({ page }) => {
  await page.goto("/");
  for (const id of ["pruebelo", "arquitectura", "ensamblaje", "costos"]) await page.locator(`#${id}`).scrollIntoViewIfNeeded();
  const pending = await page.locator("astro-island[ssr]").count();
  const total = await page.locator("astro-island").count();
  console.log(`islas sin hidratar al medir: ${pending} de ${total}`);
  expect(pending).toBe(0);
});

test.describe("ADV-62: movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });
  test("Assembly3D sigue girando con prefers-reduced-motion", async ({ page }) => {
    await page.goto("/");
    const stage = page.locator(".asm-stage canvas");
    await stage.scrollIntoViewIfNeeded();
    await expect(stage).toBeVisible({ timeout: 20_000 });
    await page.waitForTimeout(1500);
    const a = await stage.screenshot();
    await page.waitForTimeout(1500);
    const b = await stage.screenshot();
    console.log("cuadros iguales:", a.equals(b));
    expect(a.equals(b)).toBe(true);
  });
});
