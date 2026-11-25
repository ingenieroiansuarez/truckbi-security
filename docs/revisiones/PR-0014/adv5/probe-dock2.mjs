// Sonda del adversario 5: con la letra por defecto del navegador en 20 px, ¿se puede pulsar cada capítulo de la barra?
import { chromium } from "@playwright/test";

const browser = await chromium.launch();
for (const rootPx of [16, 18, 20]) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage();
  await page.goto("http://localhost:4381/");
  await page.addStyleTag({ content: `html{font-size:${rootPx}px !important}` });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(200);
  const r = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".topbar nav a")).map((a) => {
      const b = a.getBoundingClientRect();
      const x = b.left + b.width / 2, y = b.top + b.height / 2;
      const hit = document.elementFromPoint(Math.min(x, innerWidth - 1), y);
      return `${a.textContent.trim()}:${Math.round(b.left)}-${Math.round(b.right)}:${hit && a.contains(hit) ? "ok" : "TAPADO(" + (hit ? hit.className || hit.tagName : "fuera") + ")"}`;
    }),
  );
  console.log(rootPx, "vw", 1280, r.join(" | "));
  await ctx.close();
}
await browser.close();
