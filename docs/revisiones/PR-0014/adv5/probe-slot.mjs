// Sonda del adversario 5: barre anchos y compara el alto reservado (.asm-slot) con el alto real del gabinete.
import { chromium } from "@playwright/test";

const browser = await chromium.launch();
const out = [];
for (let w = 280; w <= 1920; w += 8) {
  const ctx = await browser.newContext({ viewport: { width: w, height: 900 } });
  const page = await ctx.newPage();
  await page.goto("http://localhost:4381/");
  await page.locator(".asm").waitFor({ state: "attached", timeout: 20000 });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
  const r = await page.evaluate(() => {
    const isl = document.querySelector(".asm-slot > astro-island");
    const content = Array.from(isl.children).reduce((s, k) => s + k.getBoundingClientRect().height, 0);
    return { minH: parseFloat(getComputedStyle(isl).minHeight), content };
  });
  out.push({ w, diff: +(r.content - r.minH).toFixed(1) });
  await ctx.close();
}
console.log(out.filter((o) => Math.abs(o.diff) > 4).map((o) => `${o.w}:${o.diff}`).join(" "));
console.log("max over (shift):", Math.max(...out.map((o) => o.diff)), "max gap:", Math.min(...out.map((o) => o.diff)));
await browser.close();
