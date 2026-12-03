import { expect, test } from "@playwright/test";
const scene = (page: import("@playwright/test").Page) => page.locator(".hero-canvas");

async function goTo(page: import("@playwright/test").Page, id: string) {
  await page.evaluate((target) => {
    const el = document.getElementById(target);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.2, behavior: "instant" });
  }, id);
}
test.describe("movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });

  test("[copia literal del E2E del autor] la cámara no viaja con el scroll ni con el puntero (ADV-0014-72)", async ({ page }) => {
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

});
