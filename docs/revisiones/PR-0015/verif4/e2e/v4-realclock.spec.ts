// Sonda del verificador 4 (PR-0015): con el reloj real, muestrea cada requestAnimationFrame la altura de la cifra.
import { test } from "@playwright/test";
for (const id of (process.env.V4_IDS ?? "costos").split(",")) {
  test(`v4 real ${id}`, async ({ page }) => {
    await page.goto("/");
    const key = page.getByTestId(`key-${id}`);
    const s = await key.evaluate(async (el) => {
      const out: string[] = [];
      el.scrollIntoView({ block: "start", behavior: "instant" });
      window.scrollBy({ top: -120, behavior: "instant" });
      const t0 = performance.now();
      while (performance.now() - t0 < 1800) {
        const v = el.querySelector(".key-v") as HTMLElement;
        out.push(`${v.textContent}|${Math.round(el.getBoundingClientRect().height)}`);
        await new Promise((r) => requestAnimationFrame(r));
      }
      return out;
    });
    const hs = [...new Set(s.map((x) => x.split("|")[1]))];
    console.log(`V4REAL ${id} ${test.info().project.name} alturas=${hs.join("/")} primeros=${JSON.stringify(s.slice(0, 4))}`);
  });
}
