// Tests del adversario 1 de PR-0015 (docs/revisiones/PR-0015/adv1/e2e/adv-0015.spec.ts), adoptados por el autor.
// Cambios del autor (V1-0015-03, V3-0015-01, V4-0015-04, V5-0015-01, 2026-12-15), decide ian (V2-0015-02):
// - En ADV-0015-01 las muestras se toman con el reloj de la página bajo control del test, cada 32 ms (dos cuadros),
//   con support/count-clock.ts; con el reloj real, en una máquina cargada la página no recibía cuadros al arrancar
//   la cuenta y el test daba rojo sin haber medido.
// - El primer cuadro de la cuenta llega 1 ms después del arranque, con la cifra casi en 0 (la más corta), y se
//   compara con los demás cuadros, hasta los de después de la cifra final, y el ancho y el alto también con la
//   cabecera antes de arrancar la cuenta. El test no escribe en la página.
// - "Contó" exige ver, entre las muestras de la cuenta, el arranque de la cuenta (un valor por debajo
//   del 10 % del final), como el test de CLS de adv4.spec.ts.
// - ADV-0015-01 se parte en un test por cifra; esos tests y ADV-0015-02 llevan test.slow() (presupuesto de tiempo).
// - ADV-0015-02 espera a que cada cifra vuelva a su valor final en vez de 1,7 s fijos (CI-0015-01).
// Las magnitudes medidas (ancho y alto de la cabecera, posición del siguiente elemento) y la aserción no cambian.
// Tests del adversario de PR-0015 (enfoques A, B, C). No modifican código de producción.
import { expect, test, type Page } from "@playwright/test";
import { samplesWhileCounting } from "./support/count-clock";

const IDS = ["que-es", "beneficios", "diferencia", "arquitectura", "construccion", "presupuesto-hardware", "costos", "roadmap", "mvp", "avance"];

async function sampleHead(page: Page, id: string) {
  return samplesWhileCounting(page, id, (el) => {
    const head = el.closest(".section-head") as HTMLElement;
    const next = head.nextElementSibling as HTMLElement | null;
    const lede = head.querySelector(".lede") as HTMLElement | null;
    return { w: head.offsetWidth, h: head.offsetHeight, n: next ? next.getBoundingClientRect().top + window.scrollY : -1, t: (el.querySelector(".key-v") as HTMLElement).textContent ?? "", kh: (el as HTMLElement).offsetHeight, lh: lede ? lede.offsetHeight : -1, vw: (el.querySelector(".key-v") as HTMLElement).offsetWidth };
  });
}

// ADV-0015-01: lo que el bug describe (cabecera fit-content que se angosta y la lede que se reacomoda) se mide en la
// cabecera y en lo que viene debajo de ella, no en lede.offsetTop.
// Un test por cifra: cada uno carga la página una vez y mide una sola cuenta.
for (const id of IDS) {
  test(`ADV-0015-01: la cabecera del capítulo no cambia de ancho ni de alto mientras cuenta (${id})`, async ({ page }) => {
    test.slow(); // ~50 pasos del reloj de la página, cada uno lento en una máquina cargada: presupuesto, no aserción
    const report: string[] = [];
    const { before, samples } = await sampleHead(page, id);
    const values = samples.map((x) => Number((x.t.match(/\d[\d.]*/)?.[0] ?? "").replace(/\./g, "")));
    const counted = values.length > 0 && Math.min(...values) < 0.1 * Math.max(...values);
    const s = samples;
    // Ancho y alto también contra la cabecera antes de arrancar; la posición del siguiente no (count-clock.ts).
    const ws = new Set([before, ...s].map((x) => x.w));
    const hs = new Set([before, ...s].map((x) => x.h));
    const ns = new Set(s.map((x) => Math.round(x.n)));
    if (counted && (ws.size > 1 || hs.size > 1 || ns.size > 1)) report.push(`${id}: ancho ${[...ws].join("/")} alto ${[...hs].join("/")} siguiente ${[...ns].join("/")} key.h ${[...new Set(s.map((x) => x.kh))].join("/")} key-v.w ${[...new Set(s.map((x) => x.vw))].join("/")} lede.h ${[...new Set(s.map((x) => x.lh))].join("/")}`);
    if (!counted) report.push(`${id}: no contó`);
    expect(report).toEqual([]);
  });
}

// ADV-0015-02: el min-width/min-height en px queda puesto para siempre. Al girar el móvil o achicar la ventana la
// cifra (font-size 7vw) se achica, pero su caja no: la página se desborda a lo ancho.
test("ADV-0015-02: tras contar, achicar la ventana no desborda la página a lo ancho", async ({ page }) => {
  test.slow(); // recorre las 10 cifras con esperas fijas: presupuesto de tiempo, no una aserción (V2-0015, resto de V1-0015-03)
  await page.setViewportSize({ width: 1280, height: 800 });
  // "Tras contar": se espera a que cada cifra haya cambiado al menos una vez y esté otra vez en su valor final, no un
  // tiempo fijo. Con 1,7 s fijos, en un runner cargado la última cifra seguía contando al achicar la ventana (run
  // 50153336346, CI-0015-01). Solo se observa lo que la página pinta: el texto inicial de cada cifra al terminar de
  // cargar el HTML y si cambió después (MutationObserver). Las 10 cifras cuentan (ADV-0015-01 lo exige).
  await page.addInitScript(() => {
    const w = window as unknown as { __initial: Record<string, string>; __changed: Set<string> };
    w.__initial = {};
    w.__changed = new Set();
    const idOf = (n: Node | null) => (n instanceof Element ? n : n?.parentElement)?.closest("[data-testid^='key-']")?.getAttribute("data-testid") ?? null;
    new MutationObserver((records) => {
      for (const r of records) {
        const id = idOf(r.target);
        if (id && id in w.__initial) w.__changed.add(id);
      }
    }).observe(document, { subtree: true, childList: true, characterData: true });
    document.addEventListener("DOMContentLoaded", () => {
      for (const v of document.querySelectorAll<HTMLElement>("[data-testid^='key-'] .key-v")) {
        const id = idOf(v);
        if (id) w.__initial[id] = v.textContent ?? "";
      }
    });
  });
  await page.goto("/");
  for (const id of IDS) {
    await page.getByTestId(`key-${id}`).evaluate((el) => el.scrollIntoView({ block: "center", behavior: "instant" }));
    await expect
      .poll(
        () =>
          page.evaluate((k) => {
            const w = window as unknown as { __initial: Record<string, string>; __changed: Set<string> };
            const text = document.querySelector(`[data-testid='${k}'] .key-v`)?.textContent ?? "";
            return w.__changed.has(k) && text === w.__initial[k];
          }, `key-${id}`),
        { timeout: 20_000 },
      )
      .toBe(true);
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
