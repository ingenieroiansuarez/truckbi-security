import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { SCROLL_TARGETS } from "../author-e2e/support/sections";

for (let i = 0; i < 3; i++) {
  test(`sonda axe contraste ${i}`, async ({ page }) => {
    await page.goto("/");
    for (const id of SCROLL_TARGETS) await page.locator(`#${id}`).scrollIntoViewIfNeeded();
    await expect(page.locator("astro-island[ssr]")).toHaveCount(0, { timeout: 20_000 });
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    const s = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    console.log(JSON.stringify(s.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => ({ t: n.target, html: n.html.slice(0, 200), sum: n.failureSummary?.slice(0, 300) })) }))));
  });
}
