// Sonda del adversario 5: desborde horizontal y choque entre la lectura del capítulo y los botones en pantallas angostas.
import { chromium } from "@playwright/test";
const browser = await chromium.launch();
for (const w of [280, 320, 360, 412, 768, 1279]) {
  const page = await browser.newPage({ viewport: { width: w, height: 800 } });
  await page.goto("http://localhost:4381/");
  await page.evaluate(() => { document.getElementById("presupuesto-hardware").scrollIntoView(); });
  await page.waitForTimeout(800);
  const r = await page.evaluate(() => {
    const ro = document.querySelector(".dock-name").getBoundingClientRect();
    const tg = document.querySelector(".nav-toggle").getBoundingClientRect();
    return { sw: document.documentElement.scrollWidth, iw: innerWidth, readoutRight: Math.round(ro.right), toggleLeft: Math.round(tg.left), name: document.querySelector(".dock-name").textContent, compact: document.querySelector(".topbar").hasAttribute("data-compact") };
  });
  console.log(w, JSON.stringify(r));
  await page.close();
}
await browser.close();
