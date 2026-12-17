// Sonda del verificador 6 (PR-0015): ¿runFor del reloj falso cede el hilo entre dos timers? Un timer falso a los
// 5 ms manda un mensaje por MessageChannel (tarea real, no la controla el reloj); se anota en qué tick del reloj
// falso llega el mensaje. Si runFor no cediera, llegaría después del final del paso (tick 16).
// Para correrla: copiar a apps/investor-site/tests/e2e/v6/ y usar -g "V6 YIELD".
import { test } from "@playwright/test";

test("V6 YIELD", async ({ page }) => {
  await page.clock.install();
  await page.setContent("<p>x</p>");
  await page.clock.pauseAt((await page.evaluate(() => Date.now())) + 1000);
  const t0 = await page.evaluate(() => {
    const w = window as unknown as { __log: string[] };
    w.__log = [];
    const ch = new MessageChannel();
    ch.port1.onmessage = () => w.__log.push(`mensaje@${Math.round(performance.now() - t)}`);
    const t = performance.now();
    setTimeout(() => { w.__log.push(`timer5@${Math.round(performance.now() - t)}`); ch.port2.postMessage(0); }, 5);
    setTimeout(() => w.__log.push(`timer10@${Math.round(performance.now() - t)}`), 10);
    requestAnimationFrame(() => w.__log.push(`raf@${Math.round(performance.now() - t)}`));
    return t;
  });
  await page.clock.runFor(16);
  const log = await page.evaluate(() => (window as unknown as { __log: string[] }).__log);
  console.log(`V6YIELD ${test.info().project.name} t0%16=${Math.round(t0) % 16} ${log.join(" ")}`);
});
