// E2E del verificador de PR-0014. Fuera del repo; se copia un momento a tests/e2e/.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const SECTIONS = ["proyecto", "pruebelo", "arquitectura", "hardware", "ensamblaje", "roadmap", "costos"];
async function hydrateAll(page: Page) {
  for (const id of SECTIONS) {
    await page.locator(`#${id}`).scrollIntoViewIfNeeded();
    await page.waitForTimeout(200);
  }
  await expect(page.locator("astro-island[ssr]")).toHaveCount(0, { timeout: 20_000 });
}
async function section(page: Page, id: string) {
  const s = page.locator(`#${id}`);
  await s.scrollIntoViewIfNeeded();
  await expect(s.locator("astro-island").first()).not.toHaveAttribute("ssr", { timeout: 15_000 });
  return s;
}

test("V-ADV-57: la tasa acepta decimales colombianos y rechaza '999.9' con mensaje", async ({ page }) => {
  await page.goto("/");
  const costs = await section(page, "costos");
  const input = costs.getByLabel("Tasa de cambio supuesta, COP por USD");
  const total = costs.getByTestId("cost-total");
  await input.fill("999.9");
  await expect(input).toHaveValue("999.9");
  await expect(costs.getByText("Escriba una tasa entre 1.000 y 10.000")).toBeVisible();
  await expect(input).toHaveAttribute("aria-invalid", "true");
  await expect(total).toContainText("$1.465 M"); // vuelve a la tasa por defecto 3.500
  await input.fill("4.012,35");
  await expect(input).toHaveAttribute("aria-invalid", "false");
  await expect(total).not.toContainText("$1.465 M");
  await input.fill("4200.50");
  await expect(input).toHaveAttribute("aria-invalid", "false");
});

test("V-ADV-58: en USD el rubro de kits muestra su valor en dólares con tasa 5.000", async ({ page }) => {
  await page.goto("/");
  const costs = await section(page, "costos");
  await costs.getByLabel("Tasa de cambio supuesta, COP por USD").fill("5000");
  await costs.getByRole("button", { name: "Dólares (USD)" }).click();
  const f2 = costs.locator("details.cost-detail").nth(1);
  await f2.locator("summary").click();
  const row = f2.getByRole("row", { name: /Tres kits/ });
  await expect(row).toContainText("US$1,7 mil");
  await expect(row).toContainText("US$3,3 mil");
});

test("V-ADV-04/52: demo, corte desatendido y pánico sin señal", async ({ page }) => {
  await page.goto("/");
  const sim = await section(page, "pruebelo");
  await sim.getByRole("button", { name: "Corte de energía sin conductor" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "ALERT");
  await sim.getByRole("button", { name: "Reiniciar" }).click();
  await sim.getByRole("button", { name: "Perder celular" }).click();
  await sim.getByRole("button", { name: "Presionar pánico" }).click();
  await expect(sim.getByTestId("announce")).toContainText("queda guardado en el camión");
  await expect(sim.getByTestId("log")).not.toContainText("operador recibe");
});

test("V-ADV-03: cerrar una sospecha no la pasa a recuperación (UI)", async ({ page }) => {
  await page.goto("/");
  const sim = await section(page, "pruebelo");
  await sim.getByRole("button", { name: "Autenticar conductor" }).click();
  await sim.getByRole("button", { name: "Cortar energía" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "SUSPICIOUS");
  await sim.getByRole("button", { name: "Cerrar incidente" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "SUSPICIOUS");
});

test("V-0014-01 en la UI: confirmar el cierre con evidencia nueva salta de Recuperación a Sospecha", async ({ page }) => {
  await page.goto("/");
  const sim = await section(page, "pruebelo");
  for (const name of ["Autenticar conductor", "Presionar pánico", "Cerrar incidente", "Cortar energía", "Confirmar cierre"]) {
    await sim.getByRole("button", { name }).click();
  }
  // rules.py no tiene la transición RECOVERY -> SUSPICIOUS; R-008 lleva a NORMAL.
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "NORMAL");
});

test("V-ADV-65: aria-pressed no sigue al foco en la lista de capas", async ({ page }) => {
  await page.goto("/");
  const asm = page.locator("#ensamblaje");
  await asm.scrollIntoViewIfNeeded();
  const first = asm.locator(".asm-list button").first();
  await expect(first).toBeVisible({ timeout: 20_000 });
  await first.focus();
  await expect(first).toHaveAttribute("aria-pressed", "false");
  await expect(first).toHaveAttribute("data-highlight", "true");
  await page.keyboard.press("Enter");
  await expect(first).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Enter");
  await expect(first).toHaveAttribute("aria-pressed", "false");
});

test("V-ADV-61: el botón Pausar giro detiene de verdad el giro", async ({ page }) => {
  await page.goto("/");
  const stage = page.locator("#ensamblaje .asm-stage");
  await stage.scrollIntoViewIfNeeded();
  const canvas = stage.locator("canvas");
  await expect(canvas).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(1000);
  const moving1 = await canvas.screenshot();
  await page.waitForTimeout(800);
  const moving2 = await canvas.screenshot();
  expect(moving1.equals(moving2)).toBe(false); // control: sin pausa gira
  await stage.getByRole("button", { name: "Pausar giro" }).click();
  await page.mouse.move(0, 0);
  await page.waitForTimeout(1200);
  const a = await canvas.screenshot();
  await page.waitForTimeout(1500);
  const b = await canvas.screenshot();
  expect(a.equals(b)).toBe(true);
});

test.describe("movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });
  test("V-ADV-61: Assembly3D no gira", async ({ page }) => {
    await page.goto("/");
    const canvas = page.locator(".asm-stage canvas");
    await canvas.scrollIntoViewIfNeeded();
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await page.waitForTimeout(1500);
    const a = await canvas.screenshot();
    await page.waitForTimeout(1500);
    const b = await canvas.screenshot();
    expect(a.equals(b)).toBe(true);
  });
  test("V-0014-xx: la escena del inicio queda quieta con movimiento reducido", async ({ page }) => {
    await page.goto("/");
    const canvas = page.locator(".hero-canvas canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await page.mouse.move(0, 0);
    await page.waitForTimeout(1500);
    const a = await canvas.screenshot();
    await page.waitForTimeout(700);
    const b = await canvas.screenshot();
    expect(a.equals(b)).toBe(true);
  });
});

test("V-0014-xx: la escena animada del inicio ofrece un control para pausarla (WCAG 2.2.2)", async ({ page }) => {
  await page.goto("/");
  const canvas = page.locator(".hero-canvas canvas");
  await expect(canvas).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(800);
  const a = await canvas.screenshot();
  await page.waitForTimeout(800);
  const b = await canvas.screenshot();
  expect(a.equals(b)).toBe(false); // se mueve
  await expect(page.locator("section.hero").getByRole("button", { name: /paus|detener/i })).toHaveCount(1);
});

test("V-ADV-62: axe WCAG 2.2 AA con todo hidratado, sin violaciones serias", async ({ page }) => {
  await page.goto("/");
  await hydrateAll(page);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  console.log("axe:", JSON.stringify(r.violations.map((v) => `${v.impact} ${v.id}: ${v.nodes.length}`)));
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
});

test("V-ADV-64: CSP real sin violaciones tras usar todas las islas", async ({ page }) => {
  const v: string[] = [];
  await page.exposeFunction("rv", (x: string) => v.push(x));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) =>
      (window as unknown as { rv: (x: string) => void }).rv(`${e.violatedDirective} ${e.blockedURI}`),
    );
  });
  const resp = await page.goto("http://localhost:4322/");
  const csp = resp?.headers()["content-security-policy"] ?? "";
  console.log("CSP:", csp);
  await hydrateAll(page);
  const costs = page.locator("#costos");
  await costs.getByRole("button", { name: "Dólares (USD)" }).click();
  await page.locator("#ensamblaje .asm-list button").nth(2).click();
  expect(v).toEqual([]);
  expect(csp).toContain("script-src 'self' 'unsafe-inline'");
});
