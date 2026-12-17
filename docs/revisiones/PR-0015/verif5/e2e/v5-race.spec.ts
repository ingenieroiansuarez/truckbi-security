// Sonda del verificador 5 (PR-0015): la misma medida que el test de CLS de adv4.spec.ts, con una copia de
// count-clock.ts cuya espera real previa (300 ms) se fija con V5_WAIT, para forzar que IntersectionObserver
// dispare durante o después de la escritura del estado de t = 0. Solo registra el resultado, no afirma.
// Para correrla: copiar a apps/investor-site/tests/e2e/v5/ y v5-count-clock.ts a la misma carpeta.
import { test } from "@playwright/test";
import { samplesWhileCounting } from "./v5-count-clock";

for (const id of (process.env.V5_IDS ?? "costos,presupuesto-hardware").split(",")) {
  test(`V5 race (${id})`, async ({ page }) => {
    test.slow();
    const { zero, samples } = await samplesWhileCounting(page, id, (el) => {
      const lede = el.parentElement?.querySelector(".lede") as HTMLElement | null;
      return { h: el.getBoundingClientRect().height, y: lede ? lede.offsetTop : 0, t: (el.querySelector(".key-v") as HTMLElement).textContent ?? "" };
    });
    const all = zero ? [zero, ...samples] : samples;
    const hs = new Set(all.map((s) => Math.round(s.h)));
    const values = samples.map((s) => Number((s.t.match(/\d[\d.]*/)?.[0] ?? "").replace(/\./g, "")));
    const counted = values.length > 0 && Math.min(...values) < 0.1 * Math.max(...values);
    const last = samples.at(-1)?.t ?? "";
    const verdict = !counted ? "ROJO no-contó" : hs.size > 1 ? `ROJO alturas ${[...hs].join("/")}` : "VERDE";
    console.log(`V5RACE ${test.info().project.name} ${id} ${verdict} zero=${zero?.t}|${zero ? Math.round(zero.h) : "-"} first=${samples[0]?.t} last=${last}`);
  });
}
