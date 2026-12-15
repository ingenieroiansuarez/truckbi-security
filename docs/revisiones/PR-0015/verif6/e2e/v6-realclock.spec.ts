// Sonda del verificador 6 (PR-0015), basada en verif5/e2e/v5-realclock-ro.spec.ts. Reloj real, sin page.clock.
// Un ResizeObserver registra cada alto que el navegador pinta para la cabecera de la cifra; además se anota, en el
// primer cuadro en que el texto deja de ser el final, el texto y el min-height que dejó la página. No escribe en el DOM.
// Para correrla: copiar a apps/investor-site/tests/e2e/v6/ y usar -g "V6 REAL".
import { expect, test } from "@playwright/test";

const IDS = (process.env.V6_IDS ?? "costos,presupuesto-hardware").split(",");
for (const id of IDS) {
  test(`V6 REAL: altos pintados mientras cuenta (${id})`, async ({ page }) => {
    await page.goto("/");
    const key = page.getByTestId(`key-${id}`);
    await key.evaluate((el) => {
      const w = window as unknown as { __h: string[]; __first: string; __texts: Set<string> };
      w.__h = [];
      w.__first = "";
      w.__texts = new Set();
      const v = el.querySelector(".key-v") as HTMLElement;
      const final = v.textContent ?? "";
      new ResizeObserver(() => w.__h.push(String(Math.round(el.getBoundingClientRect().height)))).observe(el);
      const tick = () => {
        const t = v.textContent ?? "";
        w.__texts.add(t);
        if (!w.__first && t !== final) w.__first = `${t}|mh=${v.style.minHeight}`;
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
      el.scrollIntoView({ block: "start", behavior: "instant" });
      window.scrollBy({ top: -120, behavior: "instant" });
    });
    await page.waitForTimeout(2500);
    const r = await page.evaluate(() => {
      const w = window as unknown as { __h: string[]; __first: string; __texts: Set<string> };
      return { h: [...new Set(w.__h)], first: w.__first, n: w.__texts.size };
    });
    console.log(`V6REAL ${test.info().project.name} ${id} altos=${r.h.join("/")} primer=${r.first} textos=${r.n}`);
    expect(r.n).toBeGreaterThan(1);
  });
}
