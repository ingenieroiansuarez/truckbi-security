// Sonda del verificador 5 (PR-0015). Reloj real, sin page.clock: registra con ResizeObserver cada tamaño que el
// navegador llega a pintar para la cabecera de la cifra (después del layout de cada cuadro), con el texto y la
// posición de la lede en ese momento. No escribe nada en la página.
// Para correrla: copiar a apps/investor-site/tests/e2e/v5/ y usar -g "V5 RO".
import { expect, test } from "@playwright/test";

const IDS = (process.env.V5_IDS ?? "costos,presupuesto-hardware").split(",");
for (const id of IDS) {
  test(`V5 RO: tamaños pintados mientras cuenta (${id})`, async ({ page }) => {
    await page.goto("/");
    const key = page.getByTestId(`key-${id}`);
    await key.evaluate((el) => {
      const log: string[] = [];
      (window as unknown as { __v5: string[] }).__v5 = log;
      const lede = el.parentElement?.querySelector(".lede") as HTMLElement | null;
      const ro = new ResizeObserver(() => {
        const t = (el.querySelector(".key-v") as HTMLElement).textContent ?? "";
        log.push(`${Math.round(el.getBoundingClientRect().height)}|${lede ? lede.offsetTop : 0}|${t}`);
      });
      ro.observe(el);
      // Textos vistos por cuadro (solo lectura), para saber que la cuenta corrió.
      const texts = new Set<string>();
      (window as unknown as { __v5t: Set<string> }).__v5t = texts;
      const tick = () => {
        texts.add((el.querySelector(".key-v") as HTMLElement).textContent ?? "");
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
      el.scrollIntoView({ block: "start", behavior: "instant" });
      window.scrollBy({ top: -120, behavior: "instant" });
    });
    await page.waitForTimeout(2500);
    const log = await page.evaluate(() => (window as unknown as { __v5: string[] }).__v5);
    const seen = await page.evaluate(() => [...(window as unknown as { __v5t: Set<string> }).__v5t]);
    const nt = seen.length;
    const hs = [...new Set(log.map((l) => l.split("|")[0]))];
    console.log(`V5RO ${test.info().project.name} ${id} alturas=${hs.join("/")} n=${log.length} textos=${nt} [${seen.slice(0, 4).join(" | ")}] :: ${log.slice(0, 4).join(" ;; ")}`);
    expect(log.length).toBeGreaterThan(0);
    expect(nt).toBeGreaterThan(1);
  });
}
