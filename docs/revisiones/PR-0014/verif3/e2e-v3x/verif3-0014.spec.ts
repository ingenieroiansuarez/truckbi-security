// E2E del verificador 3 de PR-0014 (commit 5d1e527). Se copia a tests/e2e-v3x/ de la copia del verificador y se borra.
import { expect, test, type Page } from "@playwright/test";

async function diff(page: Page, a: Buffer, b: Buffer): Promise<number> {
  return page.evaluate(async ([x, y]) => {
    const load = (s: string) => new Promise<ImageData>((res) => {
      const img = new Image();
      img.onload = () => { const c = document.createElement("canvas"); c.width = img.width; c.height = img.height; const g = c.getContext("2d")!; g.drawImage(img, 0, 0); res(g.getImageData(0, 0, c.width, c.height)); };
      img.src = "data:image/png;base64," + s;
    });
    const [p, q] = [await load(x!), await load(y!)];
    if (p.width !== q.width || p.height !== q.height) return -1;
    let n = 0;
    for (let i = 0; i < p.data.length; i += 4) if (Math.abs(p.data[i]! - q.data[i]!) + Math.abs(p.data[i + 1]! - q.data[i + 1]!) + Math.abs(p.data[i + 2]! - q.data[i + 2]!) > 30) n++;
    return n;
  }, [a.toString("base64"), b.toString("base64")]);
}
const SEL = ".hero-canvas canvas";
async function frames(page: Page, gap = 600) {
  const c = page.locator(SEL);
  const a = await c.screenshot(); await page.waitForTimeout(gap); const b = await c.screenshot();
  return diff(page, a, b);
}
async function delayScene(page: Page, ms: number) {
  const hits: string[] = [];
  await page.route(/\/_astro\/JourneyScene\.[^/]*\.js$/, async (route) => {
    hits.push(route.request().url());
    await new Promise((r) => setTimeout(r, ms));
    await route.continue();
  });
  return hits;
}

test.describe("ADV-0014-70 / V2-0014-01", () => {
  test.setTimeout(240_000);

  test("pausa antes de hidratar: queda quieta, también al mover el puntero, y se puede reanudar", async ({ page }) => {
    const hits = await delayScene(page, 4000);
    await page.goto("/", { waitUntil: "domcontentloaded" });
    const btn = page.locator("#hero-pause");
    await btn.click();
    await expect(btn).toHaveAttribute("aria-pressed", "true");
    expect(await page.locator(SEL).count(), "el canvas no debe existir aún (la pausa es previa a la hidratación)").toBe(0);
    await expect(page.locator(SEL)).toBeVisible({ timeout: 60_000 });
    expect(hits.length, "la ruta retrasada debe haber capturado el chunk de la escena").toBeGreaterThan(0);
    await page.waitForTimeout(2500);
    const r: number[] = [];
    for (const g of [600, 1500, 3000]) r.push(await frames(page, g));
    await page.mouse.move(20, 20);
    await page.mouse.move(1000, 600, { steps: 8 });
    await page.waitForTimeout(800);
    const ptr = await frames(page, 600);
    console.log(`V3 ADV-70 pausado: ${r.join(", ")} px; tras mover el puntero en pausa: ${ptr} px; chunk=${hits[0]}`);
    expect(r).toEqual([0, 0, 0]);
    expect(ptr).toBe(0);
    await btn.click();
    await expect(btn).toHaveAttribute("aria-pressed", "false");
    await page.waitForTimeout(1500);
    const again = await frames(page, 600);
    console.log(`V3 ADV-70 reanudado: ${again} px`);
    expect(again).toBeGreaterThan(0);
  });

  test("pausar, reanudar y pausar otra vez antes de hidratar deja la escena quieta", async ({ page }) => {
    await delayScene(page, 4000);
    await page.goto("/", { waitUntil: "domcontentloaded" });
    const btn = page.locator("#hero-pause");
    await btn.click(); await btn.click(); await btn.click();
    await expect(btn).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(SEL)).toBeVisible({ timeout: 60_000 });
    await page.waitForTimeout(2500);
    const n = await frames(page, 1000);
    console.log(`V3 ADV-70 triple clic: ${n} px`);
    expect(n).toBe(0);
  });

  test("pausar y reanudar antes de hidratar deja la escena en movimiento (el control no queda invertido)", async ({ page }) => {
    await delayScene(page, 4000);
    await page.goto("/", { waitUntil: "domcontentloaded" });
    const btn = page.locator("#hero-pause");
    await btn.click(); await btn.click();
    await expect(btn).toHaveAttribute("aria-pressed", "false");
    await expect(page.locator(SEL)).toBeVisible({ timeout: 60_000 });
    await page.waitForTimeout(2000);
    const n = await frames(page, 600);
    console.log(`V3 ADV-70 pausa+reanudar previos: ${n} px`);
    expect(n).toBeGreaterThan(0);
  });
});

test.describe("ADV-0014-71", () => {
  test("tras la pausa no queda ninguna animación infinita corriendo en la página", async ({ page }) => {
    await page.goto("/");
    const btn = page.locator("#hero-pause");
    await btn.click();
    await expect(btn).toHaveAttribute("aria-pressed", "true");
    const svg = page.locator(".flow-svg");
    await svg.scrollIntoViewIfNeeded();
    const dot = page.locator(".flow-dot").first();
    const x0 = await dot.evaluate((c) => (c as SVGGraphicsElement).getCTM()!.e);
    await page.waitForTimeout(900);
    const x1 = await dot.evaluate((c) => (c as SVGGraphicsElement).getCTM()!.e);
    const running = await page.evaluate(() => document.getAnimations()
      .filter((a) => a.playState === "running" && a.effect?.getTiming().iterations === Infinity)
      .map((a) => `${(a as CSSAnimation).animationName ?? "?"} en ${(a.effect as KeyframeEffect).target?.className ?? "?"}`));
    const bar = page.locator('.phase-progress span[data-status="active"]').first();
    await bar.scrollIntoViewIfNeeded();
    const o0 = await bar.evaluate((el) => getComputedStyle(el).opacity);
    await page.waitForTimeout(700);
    const o1 = await bar.evaluate((el) => getComputedStyle(el).opacity);
    console.log(`V3 ADV-71 punto x0=${x0} x1=${x1}; animaciones infinitas corriendo=${JSON.stringify(running)}; opacidad barra ${o0} -> ${o1}`);
    expect(x0).toBe(x1);
    expect(running).toEqual([]);
    expect(o0).toBe(o1);
    // Reanudar devuelve el movimiento.
    await page.evaluate(() => window.scrollTo(0, 0));
    await btn.click();
    await svg.scrollIntoViewIfNeeded();
    const y0 = await dot.evaluate((c) => (c as SVGGraphicsElement).getCTM()!.e);
    await page.waitForTimeout(700);
    const y1 = await dot.evaluate((c) => (c as SVGGraphicsElement).getCTM()!.e);
    console.log(`V3 ADV-71 reanudado x0=${y0} x1=${y1}`);
    expect(y0).not.toBe(y1);
  });

  test("el control de pausa sigue alcanzable cuando el visitante está en el flujo o en el roadmap", async ({ page }) => {
    await page.goto("/");
    await page.locator(".flow-svg").scrollIntoViewIfNeeded();
    const btn = page.locator("#hero-pause");
    const inView = await btn.evaluate((el) => { const r = el.getBoundingClientRect(); return r.bottom > 0 && r.top < window.innerHeight; });
    const pos = await btn.evaluate((el) => getComputedStyle(el).position);
    console.log(`V3 ADV-71 (informativo) botón de pausa visible estando en el flujo: ${inView}; position=${pos}`);
  });
});

test.describe("ADV-0014-72 con movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });
  test.setTimeout(240_000);
  test("ni el puntero ni el scroll mueven la escena", async ({ page }) => {
    await page.goto("/");
    const canvas = page.locator(SEL);
    await expect(canvas).toBeVisible({ timeout: 60_000 });
    await page.mouse.move(10, 10);
    await page.waitForTimeout(2500);
    const a = await canvas.screenshot();
    await page.mouse.move(1200, 700, { steps: 10 });
    await page.waitForTimeout(800);
    const b = await canvas.screenshot();
    await page.mouse.move(200, 500, { steps: 10 });
    await page.waitForTimeout(3000);
    const c = await canvas.screenshot();
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight / 2));
    await page.waitForTimeout(1500);
    const d = await canvas.screenshot();
    const r = [await diff(page, a, b), await diff(page, a, c), await diff(page, a, d)];
    console.log(`V3 ADV-72 reducido: puntero ${r[0]} px, puntero+3 s ${r[1]} px, scroll ${r[2]} px`);
    expect(r).toEqual([0, 0, 0]);
  });
});

test("ADV-0014-07: ningún texto visible afirma cifrado en presente", async ({ page }) => {
  await page.goto("/");
  const asm = page.locator("#ensamblaje");
  await asm.scrollIntoViewIfNeeded();
  await expect(asm.locator(".asm-list button")).toHaveCount(8, { timeout: 30_000 });
  const ssd = asm.locator(".asm-list button", { hasText: "SSD de datos" });
  const ssdText = (await ssd.innerText()).replace(/\s+/g, " ");
  const lines = (await page.locator("body").innerText()).split("\n").filter((l) => /cifr/i.test(l));
  console.log(`V3 ADV-07 SSD: "${ssdText}"\nV3 ADV-07 líneas con "cifr":\n${lines.join("\n")}`);
  await expect(ssd).toContainText("cifrado previsto en el Sprint 7");
  expect(ssdText).not.toMatch(/clips cifrados/);
});

test("V-0014-02 / ADV-0014-05: cada pieza dice su origen con tres estados", async ({ page }) => {
  await page.goto("/");
  const rows = page.locator("#presupuesto-hardware table.unit-table tbody tr:not(.unit-sum)");
  const n = await rows.count();
  const out: string[] = [];
  for (let i = 0; i < n; i++) out.push((await rows.nth(i).innerText()).replace(/\s+/g, " ").trim());
  console.log(`V3 V-02 filas:\n${out.join("\n")}`);
  expect(n).toBe(12);
  for (const r of out) expect(r).toMatch(/(Precio consultado|Supuesto|Consultado en parte, el resto es supuesto)$/);
  expect(out.find((r) => r.includes("DC-DC"))).toMatch(/Consultado en parte, el resto es supuesto$/);
  expect(out.find((r) => r.includes("iluminación IR"))).toMatch(/Consultado en parte, el resto es supuesto$/);
  for (const name of ["Raspberry Pi 5", "SIM7600"]) {
    const r = out.find((x) => x.includes(name));
    if (r) expect(r).toMatch(/Precio consultado$/);
  }
  const text = await page.locator("#presupuesto-hardware").innerText();
  console.log(`V3 V-02 menciones de HARDWARE.md junto a precio: ${/HARDWARE\.md/.test(text)}`);
});

test("ADV-0014-79: el sitio dice que la estimación supera el objetivo y que R11 sigue abierto", async ({ page }) => {
  await page.goto("/");
  const sec = page.locator("#presupuesto-hardware");
  const t = (await sec.innerText()).replace(/\s+/g, " ");
  const unit = t.match(/Unidad automotriz[^.]*?US\$[\d.]+ a US\$[\d.]+/)?.[0];
  console.log(`V3 ADV-79 fila unidad: "${unit}"`);
  expect(t).not.toContain("a escala");
  expect(t).toContain("hoy lo supera");
  expect(t).toContain("R11, todavía abierto");
  expect(await page.locator("body").innerText()).not.toMatch(/meta de costo por unidad a escala/i);
});

test("ADV-0014-81: en la demostración, sin celular la solicitud del conductor no llega al operador", async ({ page }) => {
  await page.goto("/");
  const sim = page.locator("#pruebelo");
  await sim.scrollIntoViewIfNeeded();
  await expect(sim.locator("astro-island").first()).not.toHaveAttribute("ssr", { timeout: 30_000 });
  for (const name of ["Presionar pánico", "Perder celular", "Conductor intenta cerrar"]) await sim.getByRole("button", { name, exact: true }).click();
  await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "INCIDENT");
  const log = sim.getByTestId("log");
  await expect(log).toContainText("queda guardada en el camión");
  const last = (await log.innerText()).split("\n").filter((l) => /solicitud de recuperación/.test(l));
  console.log(`V3 ADV-81 registro: ${JSON.stringify(last)}`);
  expect(last.some((l) => /se envía al operador/.test(l))).toBe(false);
  await sim.getByRole("button", { name: "Reiniciar" }).click();
  for (const name of ["Presionar pánico", "Conductor intenta cerrar"]) await sim.getByRole("button", { name, exact: true }).click();
  await expect(log).toContainText("se envía al operador");
});

test("ADV-0014-83/-84/-85 y V-0014-03: textos visibles", async ({ page }) => {
  await page.goto("/");
  const costs = page.locator("#costos");
  await costs.scrollIntoViewIfNeeded();
  await expect(costs.locator("astro-island").first()).not.toHaveAttribute("ssr", { timeout: 30_000 });
  for (const d of await costs.locator("details").all()) { const s = d.locator("summary").first(); if (!(await d.getAttribute("open"))) await s.click(); }
  const body = await page.locator("body").innerText();
  const lines = body.split("\n");
  const tel = lines.filter((l) => /Teltonika/.test(l));
  const firm = lines.filter((l) => /acci(ó|o)n(es)? firmada|pasos firmados/i.test(l));
  const chain = lines.filter((l) => /encadenad/i.test(l));
  const arch = lines.filter((l) => /arquitect/i.test(l) && /USD|tarifa/i.test(l));
  const wiringAria = await page.locator(".wiring-svg").getAttribute("aria-label");
  const wiringTel = await page.locator(".wiring-svg").evaluate((s) => Array.from(s.querySelectorAll("g")).filter((g) => /Teltonika/.test(g.textContent ?? "")).map((g) => g.textContent?.replace(/\s+/g, " ").trim()));
  console.log(`V3 Teltonika:\n${tel.join("\n")}\nesquema aria-label: ${wiringAria}\nesquema texto: ${JSON.stringify(wiringTel)}`);
  console.log(`V3 firmas:\n${firm.join("\n")}`);
  console.log(`V3 encadenado:\n${chain.join("\n")}`);
  console.log(`V3 arquitectura:\n${arch.join("\n")}`);
  expect(body).not.toMatch(/una acción firmada/i);
  expect(body).toContain("Solo él cierra un incidente, con dos acciones firmadas");
  expect(body).toContain("encadenado (con firma del dispositivo desde el Sprint 7)");
  expect(body).toContain("USD 40 a 90 por hora");
  expect(body).toContain("La tarifa alta queda por encima de la referencia nearshore de arquitecto (USD 55 a 60 por hora)");
  for (const l of tel.filter((l) => /\b(lee|leer|lectura)\b/i.test(l))) expect(l, "afirmación de lectura del Teltonika sin condición").toMatch(/si el modelo lo permite|según su modelo|U-02/i);
});
