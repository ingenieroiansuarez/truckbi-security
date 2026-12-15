// Tests del adversario 1 de PR-0015 (docs/revisiones/PR-0015/adv1/e2e/adv-0015.spec.ts), adoptados por el autor.
// Cambios (V1-0015-03, 2026-12-15): en ADV-0015-01, "contó" exige ver el arranque de la cuenta, como el test de
// CLS de adv4.spec.ts, y se reintenta hasta 3 veces con la página recién cargada; con la máquina cargada la cuenta
// podía terminar antes del primer cuadro y el test daba rojo sin haber medido. Los dos tests llevan test.slow()
// (presupuesto de tiempo). La aserción final no cambia; sí cambia qué muestra cuenta como medida (decide ian, V2-0015-02).
// Tests del adversario de PR-0015 (enfoques A, B, C). No modifican código de producción.
import { expect, test, type Page } from "@playwright/test";

const IDS = ["que-es", "beneficios", "diferencia", "arquitectura", "construccion", "presupuesto-hardware", "costos", "roadmap", "mvp", "avance"];

async function sampleHead(page: Page, id: string) {
  await page.goto("/");
  const key = page.getByTestId(`key-${id}`);
  return key.evaluate(async (el) => {
    el.scrollIntoView({ block: "start", behavior: "instant" });
    window.scrollBy({ top: -120, behavior: "instant" });
    const head = el.closest(".section-head") as HTMLElement;
    const next = head.nextElementSibling as HTMLElement | null;
    const out: { w: number; h: number; n: number; t: string; kh: number; lh: number; vw: number }[] = [];
    const lede = head.querySelector(".lede") as HTMLElement | null;
    const t0 = performance.now();
    while (performance.now() - t0 < 1800) {
      out.push({ w: head.offsetWidth, h: head.offsetHeight, n: next ? next.getBoundingClientRect().top + window.scrollY : -1, t: (el.querySelector(".key-v") as HTMLElement).textContent ?? "", kh: (el as HTMLElement).offsetHeight, lh: lede ? lede.offsetHeight : -1, vw: (el.querySelector(".key-v") as HTMLElement).offsetWidth });
      await new Promise((r) => requestAnimationFrame(r));
    }
    return out;
  });
}

// ADV-0015-01: lo que el bug describe (cabecera fit-content que se angosta y la lede que se reacomoda) se mide en la
// cabecera y en lo que viene debajo de ella, no en lede.offsetTop.
test("ADV-0015-01: la cabecera del capítulo no cambia de ancho ni de alto mientras cuenta", async ({ page }) => {
  const report: string[] = [];
  test.slow(); // hasta 3 cargas de la página por cifra: presupuesto de tiempo, no una aserción
  for (const id of IDS) {
    let counted = false;
    for (let attempt = 0; attempt < 3 && !counted; attempt++) {
      const s = await sampleHead(page, id);
      const values = s.map((x) => Number((x.t.match(/\d[\d.]*/)?.[0] ?? "").replace(/\./g, "")));
      counted = Math.min(...values) < 0.1 * Math.max(...values);
      const ws = new Set(s.map((x) => x.w));
      const hs = new Set(s.map((x) => x.h));
      const ns = new Set(s.map((x) => Math.round(x.n)));
      if (counted && (ws.size > 1 || hs.size > 1 || ns.size > 1)) report.push(`${id}: ancho ${[...ws].join("/")} alto ${[...hs].join("/")} siguiente ${[...ns].join("/")} key.h ${[...new Set(s.map((x) => x.kh))].join("/")} key-v.w ${[...new Set(s.map((x) => x.vw))].join("/")} lede.h ${[...new Set(s.map((x) => x.lh))].join("/")}`);
    }
    if (!counted) report.push(`${id}: no contó en 3 intentos`);
  }
  expect(report).toEqual([]);
});

// ADV-0015-02: el min-width/min-height en px queda puesto para siempre. Al girar el móvil o achicar la ventana la
// cifra (font-size 7vw) se achica, pero su caja no: la página se desborda a lo ancho.
test("ADV-0015-02: tras contar, achicar la ventana no desborda la página a lo ancho", async ({ page }) => {
  test.slow(); // recorre las 10 cifras con esperas fijas: presupuesto de tiempo, no una aserción (V2-0015, resto de V1-0015-03)
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  for (const id of IDS) {
    await page.getByTestId(`key-${id}`).evaluate((el) => el.scrollIntoView({ block: "center", behavior: "instant" }));
    await page.waitForTimeout(1700);
  }
  await page.setViewportSize({ width: 375, height: 740 });
  await page.waitForTimeout(300);
  const r = await page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    const bad = Array.from(document.querySelectorAll<HTMLElement>(".key-v")).map((b) => ({ id: b.closest("[data-testid]")?.getAttribute("data-testid"), right: Math.round(b.getBoundingClientRect().right), minW: b.style.minWidth, h: b.offsetHeight, minH: b.style.minHeight })).filter((b) => b.right > vw);
    return { vw, scrollW: document.documentElement.scrollWidth, bad };
  });
  expect(r.bad, JSON.stringify(r)).toEqual([]);
  expect(r.scrollW).toBeLessThanOrEqual(r.vw);
});
