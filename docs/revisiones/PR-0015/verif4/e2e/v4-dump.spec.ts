// Sonda del verificador 4 (PR-0015): vuelca las muestras de count-clock para una cifra.
import { test } from "@playwright/test";
import { samplesWhileCounting } from "../support/count-clock";
for (const id of (process.env.V4_IDS ?? "costos").split(",")) {
  test(`v4 dump ${id}`, async ({ page }) => {
    test.slow();
    const s = await samplesWhileCounting(page, id, (el) => {
      const v = el.querySelector(".key-v") as HTMLElement;
      return { t: v.textContent ?? "", h: Math.round(el.getBoundingClientRect().height), mw: v.style.minWidth, mh: v.style.minHeight, c: v.dataset["counting"] ?? "-" };
    });
    console.log(`V4DUMP ${id} ${test.info().project.name} ` + JSON.stringify(s.map((x) => `${x.t}|${x.h}|${x.mh}|${x.c}`)));
  });
}
