import { chromium } from "@playwright/test";
const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1280, height: 800 } });
await p.goto("http://localhost:4341/");
console.log("navegador", b.version());
const r = await p.evaluate(() => {
  const out = [];
  const walk = (rules) => { for (const r of rules) { if (r.cssRules) walk(r.cssRules); else if (r.selectorText && /arch-node|section-head.*h2|benefits.*li\[/.test(r.selectorText) && /anim/.test(r.cssText + r.selectorText)) out.push(r.cssText.slice(0, 260)); } };
  for (const s of document.styleSheets) { try { walk(s.cssRules); } catch {} }
  const t = document.createElement("div"); t.style.cssText = "animation: linear both foo view()"; const t2 = document.createElement("div"); t2.style.cssText = "animation: foo linear both; animation-timeline: view()";
  return { rules: out, shorthandConTimeline: t.style.animationName || "(declaración descartada)", longhand: t2.style.animationName + " / " + t2.style.animationTimeline };
});
console.log(JSON.stringify(r, null, 1));
await b.close();
