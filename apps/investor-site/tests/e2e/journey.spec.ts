import { expect, test } from "@playwright/test";

// Viaje de cámara del rediseño (24 de noviembre de 2026): una sola escena 3D detrás de todo el sitio
// que cambia de toma según el capítulo. La toma vigente se publica en data-shot de .hero-canvas.

const scene = (page: import("@playwright/test").Page) => page.locator(".hero-canvas");

async function goTo(page: import("@playwright/test").Page, id: string) {
  await page.evaluate((target) => {
    const el = document.getElementById(target);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.2, behavior: "instant" });
  }, id);
}

test("la escena queda fija detrás de la página y sigue el capítulo", async ({ page }) => {
  await page.goto("/");
  await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 20_000 });
  await expect(scene(page)).toHaveCSS("position", "fixed");
  await expect(scene(page)).toHaveAttribute("data-shot", "inicio");
  for (const id of ["que-es", "diferencia", "construccion", "presupuesto-hardware", "roadmap", "avance"]) {
    await goTo(page, id);
    await expect(scene(page)).toHaveAttribute("data-shot", id, { timeout: 10_000 });
  }
  await goTo(page, "inicio");
  await expect(scene(page)).toHaveAttribute("data-shot", "inicio", { timeout: 10_000 });
});

test("el menú marca el capítulo actual", async ({ page }) => {
  await page.goto("/");
  await goTo(page, "costos");
  await expect(page.locator('nav[aria-label=Secciones] a[aria-current="true"]')).toHaveAttribute("href", "#costos");
  await expect(page.locator("nav[aria-label=Secciones] a[aria-current]")).toHaveCount(1);
});

test("ADV-0014-70: una pausa pedida antes de que cargue la escena se respeta", async ({ page }) => {
  await page.route(/JourneyScene\.[^/]*\.js$/, async (route) => {
    await new Promise((r) => setTimeout(r, 2500));
    await route.continue();
  });
  await page.goto("/");
  const pause = page.getByRole("button", { name: "Pausar animación" });
  await pause.click();
  await expect(page.getByRole("button", { name: "Reanudar animación" })).toHaveAttribute("aria-pressed", "true");
  const canvas = scene(page).locator("canvas");
  await expect(canvas).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(1500);
  const a = await canvas.screenshot();
  await page.waitForTimeout(1500);
  const b = await canvas.screenshot();
  expect(a.equals(b)).toBe(true);
});

test("ADV-0014-71: la pausa también detiene el flujo SVG y la barra del sprint activo", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Pausar animación" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-motion-paused", "");
  const paused = await page.evaluate(() => Array.from(document.querySelectorAll<SVGSVGElement>(".flow-svg")).every((s) => s.animationsPaused()));
  expect(paused).toBe(true);
  const state = await page.locator('.phase-progress span[data-status="active"]').first().evaluate((el) => getComputedStyle(el).animationPlayState);
  expect(state).toBe("paused");
  await page.getByRole("button", { name: "Reanudar animación" }).click();
  await expect(page.locator("html")).not.toHaveAttribute("data-motion-paused", "");
});

test.describe("movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });

  test("la cámara no viaja con el scroll ni con el puntero (ADV-0014-72)", async ({ page }) => {
    await page.goto("/");
    const canvas = scene(page).locator("canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await expect(scene(page)).toHaveAttribute("data-shot", "inicio");
    await page.mouse.move(100, 100);
    await page.waitForTimeout(800);
    const a = await canvas.screenshot();
    await page.mouse.move(900, 600);
    await page.waitForTimeout(800);
    const b = await canvas.screenshot();
    expect(a.equals(b)).toBe(true);
    await goTo(page, "construccion");
    await page.waitForTimeout(1000);
    await expect(scene(page)).toHaveAttribute("data-shot", "inicio");
  });

  test("los paneles y titulares se ven completos sin animación", async ({ page }) => {
    await page.goto("/");
    await goTo(page, "beneficios");
    const item = page.locator(".benefits li").first();
    await expect(item).toHaveCSS("opacity", "1");
    await expect(page.locator("#beneficios-title")).toHaveCSS("clip-path", "none");
  });
});
