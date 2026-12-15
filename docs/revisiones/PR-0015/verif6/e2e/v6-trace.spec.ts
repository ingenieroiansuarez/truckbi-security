// Sonda del verificador 6 (PR-0015). Usa el count-clock.ts real del PR (sin copia) y registra, por corrida:
// el tick del reloj falso al que disparó el IntersectionObserver de la página (envolviéndolo, solo lectura), las
// muestras (texto, alto de la cifra, min-height reservado) y si la aserción del test de CLS daría rojo.
// Para correrla: copiar a apps/investor-site/tests/e2e/v6/ y usar -g "V6 TRACE". No escribe en el DOM.
import { test } from "@playwright/test";
import { samplesWhileCounting } from "../support/count-clock";

const IDS = (process.env.V6_IDS ?? "costos,presupuesto-hardware").split(",");
for (const id of IDS) {
  test(`V6 TRACE (${id})`, async ({ page }) => {
    test.slow();
    await page.addInitScript(() => {
      const w = window as unknown as { __io: string[] };
      w.__io = [];
      const Orig = window.IntersectionObserver;
      window.IntersectionObserver = class extends Orig {
        constructor(cb: IntersectionObserverCallback, opts?: IntersectionObserverInit) {
          super((entries, obs) => {
            const hit = entries.filter((e) => e.isIntersecting && (e.target as HTMLElement).hasAttribute("data-count")).map((e) => (e.target.textContent ?? "").trim());
            if (hit.length) w.__io.push(`${Math.round(performance.now())}:${hit.join("+")}`);
            cb(entries, obs);
          }, opts);
        }
      } as typeof IntersectionObserver;
    });
    const { before, samples } = await samplesWhileCounting(page, id, (el) => {
      const v = el.querySelector(".key-v") as HTMLElement;
      const lede = el.parentElement?.querySelector(".lede") as HTMLElement | null;
      return { t: v.textContent ?? "", h: Math.round(el.getBoundingClientRect().height), y: lede ? lede.offsetTop : 0, mh: v.style.minHeight, now: Math.round(performance.now()) };
    });
    const io = await page.evaluate(() => (window as unknown as { __io: string[] }).__io);
    const values = samples.map((s) => Number((s.t.match(/\d[\d.]*/)?.[0] ?? "").replace(/\./g, "")));
    const counted = values.length > 0 && Math.min(...values) < 0.1 * Math.max(...values);
    const hs = [...new Set(samples.map((s) => s.h))];
    const ys = [...new Set(samples.map((s) => Math.round(s.y)))];
    const verdict = !counted ? "ROJO-no-conto" : hs.length > 1 || ys.length > 1 ? "ROJO-salto" : "VERDE";
    const f = samples[0];
    console.log(`V6TRACE ${test.info().project.name} ${id} ${verdict} before.h=${before.h} before.y=${before.y} last=${samples.length ? `${samples[samples.length-1].h}|${samples[samples.length-1].y}|${samples[samples.length-1].t}` : "-"} io=[${io.join(" ; ")}] first=${f ? `${f.now}|${f.t}|h${f.h}|mh${f.mh}` : "-"} alturas=${hs.join("/")} lede=${ys.join("/")} n=${samples.length}`);
  });
}
