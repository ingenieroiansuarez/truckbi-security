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

test("muestra las secciones pedidas, en orden", async ({ page }) => {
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
  await expect(arch.getByText("Fuente simulada por escenario", { exact: true })).toBeVisible();
  await arch.getByRole("button", { name: "Fase 2 y 3: hardware real" }).click();
  await expect(arch.getByText("ESP32-S3 por serial autenticado", { exact: true })).toBeVisible();
  await expect(arch.getByText("Fuente simulada por escenario", { exact: true })).toHaveCount(0);
});

test("costos: total en COP, tasa que mueve las compras en dólares, vista en USD y tasa inválida", async ({ page }) => {
  const costs = await hydrated(page, "costos");
  const total = costs.getByTestId("cost-total");
  const rate = costs.getByLabel("Tasa de cambio supuesta, COP por USD");
  await expect(total).toContainText("$1.548 M");
  await expect(total).toContainText("$3.858 M");
  await rate.fill("4000");
  await expect(total).toContainText("$1.558 M");
  await costs.getByRole("button", { name: "Dólares (USD)" }).click();
  await expect(total).toContainText("US$390 mil");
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
  await expect(buy).toContainText("US$3.658 a US$9.652");
  // La tabla pieza por pieza está plegada: se abre como lo haría un visitante.
  await page.locator("#presupuesto-hardware summary", { hasText: "piezas con su precio" }).click();
  const table = page.locator("#presupuesto-hardware table");
  await expect(table).toBeVisible();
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
  await expect(mvp).toContainText("App Android del conductor: identidad y pánico por enlace local al camión, sin poder cerrar incidentes (ADR-0019)");
  await expect(page.locator("#avance")).toContainText("PR #13");
});

test("cada capítulo abre con su cifra, que termina en el valor real", async ({ page }) => {
  const costos = page.getByTestId("key-costos");
  await costos.scrollIntoViewIfNeeded();
  await expect(costos.locator(".key-v")).toHaveText("$1.548 M a $3.858 M", { timeout: 10_000 });
  await expect(costos.locator(".sr-only")).toHaveText(/^\$1\.548 M a \$3\.858 M de pesos/);
  const hw = page.getByTestId("key-presupuesto-hardware");
  await hw.scrollIntoViewIfNeeded();
  await expect(hw.locator(".key-v")).toHaveText("US$3.658 a US$9.652", { timeout: 10_000 });
  await expect(page.getByTestId("key-mvp").locator(".key-v")).toHaveText("4 de 26", { timeout: 10_000 });
});

test("el detalle plegado se abre y se cierra", async ({ page }) => {
  const more = page.locator("#costos details.more");
  await more.locator("summary").scrollIntoViewIfNeeded();
  await expect(more.getByRole("heading", { name: "Supuestos" })).toBeHidden();
  await more.locator("summary").click();
  await expect(more.getByRole("heading", { name: "Supuestos" })).toBeVisible();
  await expect(more).toContainText("IVA del 19 % sobre servicios.");
  await more.locator("summary").click();
  await expect(more.getByRole("heading", { name: "Supuestos" })).toBeHidden();
});

test("el roadmap marca dónde va el proyecto hoy", async ({ page }) => {
  const today = page.locator("#roadmap .today");
  await expect(today).toHaveCount(1);
  await expect(today).toContainText("Hoy: Sprint 4");
});

test("documentos: cinco descargas en PDF y su versión para el navegador", async ({ page, request }) => {
  const docs = page.locator("#documentos");
  await docs.scrollIntoViewIfNeeded();
  const links = docs.getByRole("link", { name: /^Descargar PDF/ });
  await expect(links).toHaveCount(5);
  for (const href of await links.evaluateAll((els) => els.map((e) => e.getAttribute("href")))) {
    expect(href).toMatch(/^\/documentos\/[a-z-]+\.pdf$/);
    const res = await request.get(`http://localhost:4322${href}`);
    expect(res.status()).toBe(200);
    expect(res.headers()["content-type"]).toBe("application/pdf");
    expect((await res.body()).subarray(0, 5).toString()).toBe("%PDF-");
  }
  await expect(docs.getByRole("link", { name: /^Descargar PDF/ }).first()).toHaveAttribute("download", "");
  await docs.getByRole("link", { name: /^Ver en el navegador ?: Presupuesto$/ }).click();
  await expect(page).toHaveURL(/\/documentos\/presupuesto\/?$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Presupuesto");
  await expect(page.locator("body")).toContainText("$1.548 M a $3.858 M");
  await expect(page.locator("body")).toContainText("US$3.658 a US$9.652");
});

test("el dossier trae todas las partes y las reglas que nunca se rompen", async ({ page }) => {
  await page.goto("/documentos/dossier-completo");
  for (const h of ["En una página", "Qué es y por qué es diferente", "Arquitectura", "Hardware del MVP", "Presupuesto global", "Roadmap", "Desarrollo actual"]) {
    await expect(page.getByRole("heading", { level: 2, name: h })).toBeVisible();
  }
  await expect(page.locator("body")).toContainText("No corta el motor ni inhibe el arranque.");
  await expect(page.locator("body")).toContainText("No escribe en el bus CAN ni envía órdenes al Teltonika.");
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(results.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.length}`)).toEqual([]);
});

test("simulador: un caso guiado se reproduce paso a paso y deja su lección", async ({ page }) => {
  const sim = await hydrated(page, "pruebelo");
  await sim.getByRole("button", { name: "Pánico bajo coacción" }).click();
  await expect(sim.getByText("paso 1 de 3")).toBeVisible({ timeout: 5_000 });
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "INCIDENT", { timeout: 8_000 });
  await expect(sim.getByText("nada que haga el conductor cierra el incidente")).toBeVisible({ timeout: 8_000 });
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "INCIDENT");
  await expect(sim.getByTestId("log")).toContainText("R-010");
});
