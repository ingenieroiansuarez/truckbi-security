// Sonda del verificador 6 (PR-0015). ESTA SÍ escribe en el DOM (es una medida de layout, no un test del sitio):
// mide el alto de .key-v con la cifra final, con solo el primer número en el valor del primer cuadro del reloj
// falso y el segundo final (lo que mide reserveBox en la mutación M1), y con los dos números cortos.
// Para correrla: copiar a apps/investor-site/tests/e2e/v6/ y usar -g "V6 HALF".
import { test } from "@playwright/test";

const CASES: Record<string, [string, string]> = { costos: ["$3 M", "$8 M"], "presupuesto-hardware": ["US$8", "US$21"] };
for (const [id, [a, b]] of Object.entries(CASES)) {
  test(`V6 HALF (${id})`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" }); // la página no cuenta: solo layout
    await page.goto("/");
    const r = await page.getByTestId(`key-${id}`).evaluate((el, [a, b]) => {
      const v = el.querySelector(".key-v") as HTMLElement;
      const ns = [...v.querySelectorAll<HTMLElement>("[data-count]")];
      const fin = ns.map((n) => n.textContent ?? "");
      const h = () => Math.round(v.getBoundingClientRect().height);
      const out = [`final "${v.textContent}" ${h()}`];
      ns[0].textContent = a;
      out.push(`primero corto "${v.textContent}" ${h()}`);
      ns[1].textContent = b;
      out.push(`los dos cortos "${v.textContent}" ${h()}`);
      ns[0].textContent = fin[0];
      out.push(`solo el segundo corto "${v.textContent}" ${h()}`);
      return out.join(" | ");
    }, [a, b]);
    console.log(`V6HALF ${test.info().project.name} ${id}: ${r}`);
  });
}
