// Sonda del adversario 5: holgura de la barra en escritorio, con la fuente propia, con fuente de respaldo y con texto más grande.
import { chromium } from "@playwright/test";

const browser = await chromium.launch();
async function measure(w, { blockFonts = false, rootPx = null } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: 800 } });
  const page = await ctx.newPage();
  if (blockFonts) await page.route(/\.(woff2?|ttf|otf)(\?|$)/, (r) => r.abort());
  await page.goto("http://localhost:4381/");
  if (rootPx) await page.addStyleTag({ content: `html{font-size:${rootPx}px !important}` });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(200);
  const r = await page.evaluate(() => {
    const dock = document.querySelector(".dock").getBoundingClientRect();
    const nav = document.querySelector(".topbar nav");
    const pause = document.querySelector("#hero-pause").getBoundingClientRect();
    const ul = nav.querySelector("ul").getBoundingClientRect();
    const brand = document.querySelector(".brand").getBoundingClientRect();
    return {
      navOverflow: nav.scrollWidth - nav.clientWidth,
      ulRight: Math.round(ul.right), pauseLeft: Math.round(pause.left), dockRight: Math.round(dock.right), pauseRight: Math.round(pause.right),
      brandRight: Math.round(brand.right), ulLeft: Math.round(ul.left),
      fonts: Array.from(document.fonts).filter((f) => f.status === "loaded").map((f) => f.family).join(","),
    };
  });
  await ctx.close();
  return r;
}
for (const w of [1280, 1300, 1366]) {
  console.log(w, "normal", JSON.stringify(await measure(w)));
  console.log(w, "sin fuentes", JSON.stringify(await measure(w, { blockFonts: true })));
  console.log(w, "root 20px", JSON.stringify(await measure(w, { rootPx: 20 })));
}
await browser.close();
