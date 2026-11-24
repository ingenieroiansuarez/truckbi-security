import { expect, test, type Page } from "@playwright/test";

// Barra de mando del rediseño "año 5000" (24 de noviembre de 2026). En pantallas anchas los capítulos están en la
// barra y una lente marca el actual; en las angostas se abren como un índice a pantalla completa.

const nav = (page: Page) => page.locator("nav[aria-label=Secciones]");
const toggle = (page: Page) => page.locator(".nav-toggle");
const narrow = (page: Page) => (page.viewportSize()?.width ?? 0) < 1280;

async function goTo(page: Page, id: string) {
  await page.evaluate((target) => {
    const el = document.getElementById(target);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.2, behavior: "instant" });
  }, id);
}

test("los once capítulos están en el menú, en orden", async ({ page }) => {
  await page.goto("/");
  const ids = await nav(page).locator("a").evaluateAll((els) => els.map((e) => e.getAttribute("href")));
  expect(ids).toEqual(["#que-es", "#beneficios", "#diferencia", "#arquitectura", "#construccion", "#presupuesto-hardware", "#costos", "#roadmap", "#mvp", "#avance", "#documentos"]);
  // El número del índice es decorativo: el nombre accesible del enlace es solo el del capítulo.
  await expect(nav(page).getByRole("link", { name: "Presupuesto global", exact: true })).toHaveCount(1);
});

test("en pantallas anchas los capítulos caben en la barra y la lente sigue al actual", async ({ page }) => {
  test.skip(narrow(page), "solo escritorio");
  await page.goto("/");
  await expect(toggle(page)).toBeHidden();
  const overflow = await nav(page).evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await goTo(page, "costos");
  const current = nav(page).locator('a[aria-current="true"]');
  await expect(current).toHaveAttribute("href", "#costos");
  const lens = page.locator(".nav-lens");
  await expect(lens).toHaveCSS("opacity", "1");
  await expect
    .poll(async () => {
      const [l, a] = await Promise.all([lens.boundingBox(), current.boundingBox()]);
      return l && a ? Math.abs(l.x - a.x) + Math.abs(l.width - a.width) : 999;
    }, { timeout: 5_000 })
    .toBeLessThan(2);
});

test("en pantallas angostas el índice se abre, se recorre con teclado y se cierra con Esc", async ({ page }) => {
  test.skip(!narrow(page), "solo móvil");
  await page.goto("/");
  // Cerrado, el índice no se ve ni recibe foco.
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "false");
  await expect(nav(page)).toBeHidden();
  await toggle(page).click();
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "true");
  await expect(toggle(page)).toHaveAccessibleName("Cerrar");
  await expect(nav(page).getByRole("link", { name: "Qué es", exact: true })).toBeVisible();
  await expect(nav(page).getByRole("link", { name: "Qué es", exact: true })).toBeFocused();
  // Lo de atrás queda inerte mientras el índice está abierto.
  expect(await page.locator("main").evaluate((m) => (m as HTMLElement).inert)).toBe(true);
  await page.keyboard.press("Escape");
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "false");
  await expect(toggle(page)).toBeFocused();
  await expect(nav(page)).toBeHidden();
  expect(await page.locator("main").evaluate((m) => (m as HTMLElement).inert)).toBe(false);
});

test("en pantallas angostas elegir un capítulo cierra el índice y lleva a él", async ({ page }) => {
  test.skip(!narrow(page), "solo móvil");
  await page.goto("/");
  await toggle(page).click();
  await nav(page).getByRole("link", { name: "Roadmap", exact: true }).click();
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "false");
  await expect(page).toHaveURL(/#roadmap$/);
  await expect(nav(page).locator('a[aria-current="true"]')).toHaveAttribute("href", "#roadmap", { timeout: 10_000 });
  // La barra dice en qué capítulo está el lector.
  await expect(page.locator(".dock-name")).toHaveText("Roadmap");
});

test("la pausa conserva su nombre y lo cambia al pulsarla", async ({ page }) => {
  await page.goto("/");
  const pause = page.getByRole("button", { name: "Pausar animación" });
  await expect(pause).toBeVisible();
  await pause.click();
  await expect(page.getByRole("button", { name: "Reanudar animación" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("html")).toHaveAttribute("data-motion-paused", "");
});
