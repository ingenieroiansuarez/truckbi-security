// Adoptado sin cambios de docs/revisiones/PR-0014/adv5/axe-open.spec.ts (adversario 5).
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// CONTROL del adversario 5: axe WCAG 2.2 AA con el índice de móvil abierto y con la barra compacta. El E2E de axe del
// autor corre con la página en reposo, nunca en estos estados nuevos.
test("adversario 5 (control): axe WCAG 2.2 AA con el índice abierto (móvil) o la barra compacta", async ({ page }) => {
  await page.goto("/");
  const narrow = (page.viewportSize()?.width ?? 0) < 1280;
  if (narrow) {
    await page.locator(".nav-toggle").click();
    await page.waitForTimeout(1200);
  } else {
    await page.mouse.wheel(0, 3000);
    await page.waitForTimeout(800);
  }
  const res = await new AxeBuilder({ page }).include(".topbar").withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  expect(res.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
});
