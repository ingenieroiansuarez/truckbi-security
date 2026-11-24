import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/");
});

/** Las islas client:visible se hidratan al entrar en pantalla; antes de eso los clics no hacen nada. */
async function hydrated(page: Page, sectionId: string) {
  const section = page.locator(`#${sectionId}`);
  await section.scrollIntoViewIfNeeded();
  await expect(section.locator("astro-island").first()).not.toHaveAttribute("ssr", { timeout: 15_000 });
  return section;
}

test("muestra las siete secciones pedidas", async ({ page }) => {
  for (const id of ["proyecto", "pruebelo", "arquitectura", "hardware", "ensamblaje", "roadmap", "costos"]) {
    await expect(page.locator(`section#${id} h2`)).toBeVisible();
  }
  await expect(page).toHaveTitle("TruckBI Guardian");
});

test("no hay scroll horizontal ni errores de JavaScript", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.reload();
  for (const id of ["pruebelo", "arquitectura", "ensamblaje", "costos"]) {
    await page.locator(`#${id}`).scrollIntoViewIfNeeded();
  }
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  expect(errors).toEqual([]);
});

test("INV-02 en la demostración: perder toda la señal no alerta", async ({ page }) => {
  const sim = await hydrated(page, "pruebelo");
  await sim.getByRole("button", { name: "Perder celular" }).click();
  await sim.getByRole("button", { name: "Perder GNSS" }).click();
  await expect(sim.getByTestId("conn")).toHaveAttribute("data-value", "OFFLINE");
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "NORMAL");
  await expect(sim.getByTestId("log")).toContainText("no es un robo");
});

test("pánico: el conductor no cierra y sin señal el operador tampoco", async ({ page }) => {
  const sim = await hydrated(page, "pruebelo");
  await sim.getByRole("button", { name: "Presionar pánico" }).click();
  await sim.getByRole("button", { name: "Conductor intenta cerrar" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "INCIDENT");
  await sim.getByRole("button", { name: "Perder celular" }).click();
  await sim.getByRole("button", { name: "Cerrar incidente" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "INCIDENT");
  await sim.getByRole("button", { name: "Recuperar celular" }).click();
  await sim.getByRole("button", { name: "Cerrar incidente" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "RECOVERY");
  await sim.getByRole("button", { name: "Confirmar cierre" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "NORMAL");
});

test("los adaptadores cambian de simulado a físico", async ({ page }) => {
  const arch = await hydrated(page, "arquitectura");
  await expect(arch.getByRole("cell", { name: "Fuente simulada por escenario" })).toBeVisible();
  await arch.getByRole("button", { name: "Fase 2 y 3: hardware real" }).click();
  await expect(arch.getByRole("cell", { name: "ESP32-S3 por serial autenticado" })).toBeVisible();
});

test("costos: total en COP, tasa que mueve las compras en dólares, vista en USD y tasa inválida", async ({ page }) => {
  const costs = await hydrated(page, "costos");
  const total = costs.getByTestId("cost-total");
  const rate = costs.getByLabel("Tasa de cambio supuesta, COP por USD");
  await expect(total).toContainText("$1.465 M");
  await expect(total).toContainText("$3.637 M");
  await rate.fill("4000");
  await expect(total).toContainText("$1.474 M");
  await costs.getByRole("button", { name: "Dólares (USD)" }).click();
  await expect(total).toContainText("US$369 mil");
  await rate.fill("0");
  await expect(costs.getByText("Escriba una tasa entre 1.000 y 10.000")).toBeVisible();
  await expect(total).toContainText("US$419 mil");
  await expect(total).toContainText("US$1,04 millones");
});

test("ningún texto visible promete actuar sobre el vehículo", async ({ page }) => {
  const text = await page.locator("main").innerText();
  expect(text).not.toMatch(/\b(cortamos|corta) el motor\b(?! ni)/i);
  expect(text).toContain("No corta el motor ni inhibe el arranque.");
  expect(text).toContain("No escribe en el bus CAN ni envía órdenes al Teltonika.");
});

test("accesibilidad: sin violaciones serias de axe", async ({ page }) => {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id}: ${v.nodes.length}`)).toEqual([]);
});
