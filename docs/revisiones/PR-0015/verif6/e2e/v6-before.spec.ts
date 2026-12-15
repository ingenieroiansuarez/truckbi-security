// Sonda del verificador 6 (PR-0015). Con el count-clock.ts real del PR y la medida de ADV-0015-01 (sin copia),
// compara la medida previa `before` (cifra final, antes de llevarla a la vista) con la última muestra (cifra final,
// después de soltar la caja). Si coinciden, `before` sirve de referencia para esas magnitudes. No escribe en el DOM.
// Para correrla: copiar a apps/investor-site/tests/e2e/v6/ y usar -g "V6 BEFORE".
import { test } from "@playwright/test";
import { samplesWhileCounting } from "../support/count-clock";

const IDS = (process.env.V6_IDS ?? "presupuesto-hardware,costos,roadmap,mvp,avance").split(",");
for (const id of IDS) {
  test(`V6 BEFORE (${id})`, async ({ page }) => {
    test.slow();
    const { before, samples } = await samplesWhileCounting(page, id, (el) => {
      const head = el.closest(".section-head") as HTMLElement;
      const next = head.nextElementSibling as HTMLElement | null;
      const lede = el.parentElement?.querySelector(".lede") as HTMLElement | null;
      return { t: (el.querySelector(".key-v") as HTMLElement).textContent ?? "", w: head.offsetWidth, hh: head.offsetHeight, n: Math.round(next ? next.getBoundingClientRect().top + window.scrollY : -1), kh: Math.round(el.getBoundingClientRect().height), y: lede ? lede.offsetTop : 0 };
    });
    const last = samples[samples.length - 1];
    const k = (s: typeof before) => `w${s.w} hh${s.hh} n${s.n} kh${s.kh} y${s.y}`;
    console.log(`V6BEFORE ${test.info().project.name} ${id} before=[${k(before)}] last=[${last ? k(last) : "-"}] ${last && k(last) === k(before) ? "IGUAL" : "DISTINTO"}`);
  });
}
