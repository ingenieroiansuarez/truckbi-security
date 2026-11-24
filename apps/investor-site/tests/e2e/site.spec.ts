import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { SCROLL_TARGETS, SECTIONS } from "./support/sections";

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

test("muestra las diez secciones pedidas, en orden", async ({ page }) => {
  for (const id of SECTIONS) {
    await expect(page.locator(`section#${id} h2`)).toBeVisible();
  }
  const order = await page.locator("main > section[id]").evaluateAll((els) => els.map((e) => e.id));
  expect(order).toEqual([...SECTIONS]);
  const nav = await page.locator("nav[aria-label=Secciones] a").evaluateAll((els) => els.map((e) => e.getAttribute("href")));
  expect(nav).toEqual(SECTIONS.map((id) => `#${id}`));
  await expect(page).toHaveTitle("TruckBI Guardian");
});

/** Recorre todas las secciones y espera a que no quede ninguna isla sin hidratar (incluidas las client:only). */
async function hydrateAll(page: Page) {
  for (const id of SCROLL_TARGETS) {
    await page.locator(`#${id}`).scrollIntoViewIfNeeded();
  }
  await expect(page.locator("astro-island[ssr]")).toHaveCount(0, { timeout: 20_000 });
}

test("no hay scroll horizontal ni errores de JavaScript con todas las islas montadas", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  await page.reload();
  await hydrateAll(page);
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
  const arch = await hydrated(page, "software");
  await expect(arch.getByRole("cell", { name: "Fuente simulada por escenario" })).toBeVisible();
  await arch.getByRole("button", { name: "Fase 2 y 3: hardware real" }).click();
  await expect(arch.getByRole("cell", { name: "ESP32-S3 por serial autenticado" })).toBeVisible();
});

test("costos: total en COP, tasa que mueve las compras en dólares, vista en USD y tasa inválida", async ({ page }) => {
  const costs = await hydrated(page, "costos");
  const total = costs.getByTestId("cost-total");
  const rate = costs.getByLabel("Tasa de cambio supuesta, COP por USD");
  await expect(total).toContainText("$1.546 M");
  await expect(total).toContainText("$3.850 M");
  await rate.fill("4000");
  await expect(total).toContainText("$1.555 M");
  await costs.getByRole("button", { name: "Dólares (USD)" }).click();
  await expect(total).toContainText("US$389 mil");
  await rate.fill("0");
  await expect(costs.getByText("Escriba una tasa entre 1.000 y 10.000")).toBeVisible();
  await expect(total).toContainText("US$442 mil");
  await expect(total).toContainText("US$1,10 millones");
});

test("corte de energía con el camión desatendido abre una alerta", async ({ page }) => {
  const sim = await hydrated(page, "pruebelo");
  await sim.getByRole("button", { name: "Cortar energía" }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "ALERT");
  await expect(sim.getByTestId("log")).toContainText("R-005");
  await expect(sim.getByTestId("announce")).toContainText("Alerta. R-005");
});

test("los puntos de instalación se eligen desde la lista", async ({ page }) => {
  const section = page.locator("#construccion");
  await section.getByRole("button", { name: /Botón de pánico discreto/ }).click();
  await expect(section.locator('.spot[data-spot="panic"]')).toHaveAttribute("data-active", "");
});

test("ningún texto visible promete actuar sobre el vehículo", async ({ page }) => {
  const text = await page.locator("main").innerText();
  expect(text).not.toMatch(/\b(cortamos|corta) el motor\b(?! ni)/i);
  expect(text).toContain("No corta el motor ni inhibe el arranque.");
  expect(text).toContain("No escribe en el bus CAN ni envía órdenes al Teltonika.");
});

test("accesibilidad: sin violaciones serias de axe (WCAG 2.2 AA, todo hidratado)", async ({ page }) => {
  await hydrateAll(page);
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id}: ${v.nodes.length}`)).toEqual([]);
});

test("V-0014-01: confirmar el cierre con evidencia nueva deja la seguridad en NORMAL", async ({ page }) => {
  const sim = await hydrated(page, "pruebelo");
  for (const name of ["Autenticar conductor", "Presionar pánico", "Cerrar incidente", "Cortar energía", "Confirmar cierre"]) {
    await sim.getByRole("button", { name, exact: true }).click();
  }
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "NORMAL");
  await expect(sim.getByTestId("log")).toContainText("R-008");
});

test("comparación por categoría, con Guardian en la última columna", async ({ page }) => {
  const table = page.locator("#diferencia table");
  await expect(table.locator("thead th").last()).toHaveText("Guardian");
  await expect(table.getByRole("row", { name: /No actúa sobre el motor ni las puertas/ })).toContainText("Sí");
  await expect(table.locator("caption")).toContainText("no contra marcas");
});

test("hardware: una ilustración por pieza y el presupuesto de compra del MVP", async ({ page }) => {
  const hw = page.locator("#hardware");
  await expect(hw.getByRole("img", { name: "Ilustración: Computador de borde" })).toBeVisible();
  expect(await hw.locator(".hw-art").count()).toBeGreaterThanOrEqual(12);
  const buy = page.getByTestId("mvp-purchase");
  await expect(buy).toContainText("Total para lanzar el MVP");
  await expect(buy).toContainText("US$3.531 a US$9.274");
  const table = page.locator("#presupuesto-hardware table");
  await expect(table.getByRole("row", { name: /Raspberry Pi 5/ })).toContainText("Precio consultado");
  await expect(table.getByRole("row", { name: /Placa ESP32-S3/ })).toContainText("Supuesto");
  // V-0014-02: el DC-DC solo tiene el piso consultado.
  await expect(table.getByRole("row", { name: /DC-DC automotriz/ })).toContainText("Consultado en parte, el resto es supuesto");
  await expect(page.locator("#presupuesto-hardware")).not.toContainText("a escala");
});

test("el MVP 1 incluye las dos apps Android y la del conductor no cierra incidentes", async ({ page }) => {
  const mvp = page.locator("#mvp");
  await expect(mvp.getByRole("heading", { name: "MVP 1: Software, interfaces y apps" })).toBeVisible();
  await expect(mvp).toContainText("App Android del operador");
  await expect(mvp).toContainText("App Android del conductor: identidad y pánico, sin poder cerrar incidentes");
  await expect(page.locator("#avance")).toContainText("PR #13");
});
