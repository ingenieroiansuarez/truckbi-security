import { expect, test } from "@playwright/test";

// Viaje de cámara del rediseño (24 de noviembre de 2026): una sola escena 3D detrás de todo el sitio
// que cambia de toma según el capítulo. La toma vigente se publica en data-shot de .hero-canvas.

const scene = (page: import("@playwright/test").Page) => page.locator(".hero-canvas");

async function goTo(page: import("@playwright/test").Page, id: string) {
  await page.evaluate((target) => {
    const el = document.getElementById(target);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.2, behavior: "instant" });
  }, id);
}

test("la escena queda fija detrás de la página y sigue el capítulo", async ({ page }) => {
  await page.goto("/");
  await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 20_000 });
  await expect(scene(page)).toHaveCSS("position", "fixed");
  await expect(scene(page)).toHaveAttribute("data-shot", "inicio");
  for (const id of ["que-es", "diferencia", "construccion", "presupuesto-hardware", "roadmap", "avance"]) {
    await goTo(page, id);
    await expect(scene(page)).toHaveAttribute("data-shot", id, { timeout: 10_000 });
  }
  await goTo(page, "inicio");
  await expect(scene(page)).toHaveAttribute("data-shot", "inicio", { timeout: 10_000 });
});

test("el menú marca el capítulo actual", async ({ page }) => {
  await page.goto("/");
  await goTo(page, "costos");
  await expect(page.locator('nav[aria-label=Secciones] a[aria-current="true"]')).toHaveAttribute("href", "#costos");
  await expect(page.locator("nav[aria-label=Secciones] a[aria-current]")).toHaveCount(1);
});

test("ADV-0014-70: una pausa pedida antes de que cargue la escena se respeta", async ({ page }) => {
  await page.route(/JourneyScene\.[^/]*\.js$/, async (route) => {
    await new Promise((r) => setTimeout(r, 2500));
    await route.continue();
  });
  await page.goto("/");
  const pause = page.getByRole("button", { name: "Pausar animación" });
  await pause.click();
  await expect(page.getByRole("button", { name: "Reanudar animación" })).toHaveAttribute("aria-pressed", "true");
  const canvas = scene(page).locator("canvas");
  await expect(canvas).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(1500);
  const a = await canvas.screenshot();
  await page.waitForTimeout(1500);
  const b = await canvas.screenshot();
  expect(a.equals(b)).toBe(true);
});

test("ADV-0014-71: la pausa también detiene el flujo SVG y la barra del sprint activo", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Pausar animación" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-motion-paused", "");
  const paused = await page.evaluate(() => Array.from(document.querySelectorAll<SVGSVGElement>(".flow-svg")).every((s) => s.animationsPaused()));
  expect(paused).toBe(true);
  const state = await page.locator('.phase-progress span[data-status="active"]').first().evaluate((el) => getComputedStyle(el).animationPlayState);
  expect(state).toBe("paused");
  await page.getByRole("button", { name: "Reanudar animación" }).click();
  await expect(page.locator("html")).not.toHaveAttribute("data-motion-paused", "");
});

test.describe("movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });

  test("la cámara no viaja con el scroll ni con el puntero (ADV-0014-72)", async ({ page }) => {
    await page.goto("/");
    const canvas = scene(page).locator("canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await expect(scene(page)).toHaveAttribute("data-shot", "inicio");
    await page.mouse.move(100, 100);
    await page.waitForTimeout(800);
    const a = await canvas.screenshot();
    const camA = await scene(page).getAttribute("data-cam");
    expect(camA).toMatch(/^-?\d+\.\d{2},-?\d+\.\d{2},-?\d+\.\d{2}$/);
    await page.mouse.move(900, 600);
    await page.waitForTimeout(800);
    const b = await canvas.screenshot();
    expect(a.equals(b)).toBe(true);
    // En modo demand mover el puntero no dibuja: se fuerza un cuadro con un scroll mínimo y la cámara tiene
    // que seguir donde estaba (ADV-0014-89).
    await page.evaluate(() => window.scrollBy(0, 5));
    await page.waitForTimeout(600);
    await page.evaluate(() => window.scrollBy(0, -5));
    await page.waitForTimeout(600);
    await expect(scene(page)).toHaveAttribute("data-cam", camA!);
    await goTo(page, "construccion");
    await page.waitForTimeout(1000);
    await expect(scene(page)).toHaveAttribute("data-shot", "inicio");
  });

  test("los paneles y titulares se ven completos sin animación", async ({ page }) => {
    await page.goto("/");
    await goTo(page, "beneficios");
    const item = page.locator(".benefits li").first();
    await expect(item).toHaveCSS("opacity", "1");
    await expect(page.locator("#beneficios-title")).toHaveCSS("clip-path", "none");
    await expect(page.locator("#beneficios-title")).toHaveCSS("animation-name", "none");
    await expect(item).toHaveCSS("animation-name", "none");
  });

  test("ADV-0014-87: leer despacio no baja la resolución de la escena", async ({ page }) => {
    await page.goto("/");
    const canvas = scene(page).locator("canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await page.waitForTimeout(800);
    const ratio = () => canvas.evaluate((c: HTMLCanvasElement) => c.width / c.clientWidth);
    const before = await ratio();
    // Cada scroll dibuja un cuadro a pedido con unos 60 ms entre cuadros: unos 16 por segundo. Si la calidad
    // adaptable midiera estos cuadros, los tomaría por lentitud y bajaría la resolución.
    for (let i = 0; i < 60; i++) {
      await page.evaluate((d) => window.scrollBy(0, d), i % 2 === 0 ? 4 : -4);
      await page.waitForTimeout(45);
    }
    await page.waitForTimeout(500);
    expect(await ratio()).toBeCloseTo(before, 3);
  });
});

test("ADV-0014-88: las animaciones atadas al scroll llegan al navegador en el build", async ({ page }) => {
  await page.goto("/");
  const width = page.viewportSize()!.width;
  const supported = await page.evaluate(() => CSS.supports("animation-timeline: view()"));
  test.skip(!supported || width < 640, "solo aplican con animation-timeline y desde 40rem");
  await expect(page.locator("#beneficios-title")).toHaveCSS("animation-name", "head-wipe");
  await expect(page.locator("#beneficios .section-head .lede")).toHaveCSS("animation-name", "lede-in");
  await expect(page.locator(".benefits li").first()).toHaveCSS("animation-name", "panel-in");
  await expect(page.locator("#beneficios-title")).toHaveCSS("animation-timeline", "view()");
  if (width >= 1000) await expect(page.locator(".arch-node").first()).toHaveCSS("animation-name", "arch-on");
});

test("ADV-0014-92: la pausa sigue a la vista en cualquier capítulo", async ({ page }) => {
  await page.goto("/");
  const pause = page.getByRole("button", { name: "Pausar animación" });
  for (const id of ["costos", "roadmap", "avance"]) {
    await goTo(page, id);
    await expect(pause).toBeInViewport();
  }
});

test("ADV-0014-90: el texto de cada capítulo tiene contraste de 4,5:1 o más con lo que hay detrás", async ({ page }) => {
  // Tarda 1,5 a 1,6 min en un runner lento cuando pasa (verificador 4); el margen evita que un fallo de contraste
  // termine como un timeout sin mensaje.
  test.setTimeout(240_000);
  await page.goto("/");
  await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
  const low: string[] = [];
  const report: string[] = [];
  for (const id of ["que-es", "diferencia", "construccion", "presupuesto-hardware", "costos", "roadmap", "avance"]) {
    await goTo(page, id);
    await page.waitForTimeout(2500);
    for (const part of ["h2", ".lede"]) {
      const sel = `#${id} .section-head ${part}`;
      const el = page.locator(sel).first();
      if ((await el.count()) === 0) continue;
      const color = await el.evaluate((e) => getComputedStyle(e).color);
      // Se ocultan solo los glifos para medir el fondo real detrás del texto (método del adversario 3).
      const tag = await page.addStyleTag({ content: `${sel}{color:transparent !important; text-shadow:none !important}` });
      await page.waitForTimeout(200);
      const box = await el.boundingBox();
      const vh = page.viewportSize()!.height;
      if (!box || box.y > vh || box.y + box.height < 0) {
        await tag.evaluate((t) => (t as HTMLElement).remove());
        continue;
      }
      const clip = { x: box.x, y: Math.max(0, box.y), width: box.width, height: Math.min(box.height, vh - Math.max(0, box.y)) };
      const png = (await page.screenshot({ clip })).toString("base64");
      await tag.evaluate((t) => (t as HTMLElement).remove());
      const ratio = await page.evaluate(
        async ({ png, color }) => {
          const img = new Image();
          img.src = "data:image/png;base64," + png;
          await img.decode();
          const c = document.createElement("canvas");
          c.width = img.width;
          c.height = img.height;
          const g = c.getContext("2d")!;
          g.drawImage(img, 0, 0);
          const d = g.getImageData(0, 0, c.width, c.height).data;
          const lin = (v: number) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
          const L = (r: number, gg: number, b: number) => 0.2126 * lin(r) + 0.7152 * lin(gg) + 0.0722 * lin(b);
          const ls: number[] = [];
          for (let i = 0; i < d.length; i += 4) ls.push(L(d[i]!, d[i + 1]!, d[i + 2]!));
          ls.sort((x, y) => x - y);
          const bg = ls[Math.floor(ls.length * 0.98)]!;
          const m = color.match(/\d+(\.\d+)?/g)!.map(Number);
          const fg = L(m[0]!, m[1]!, m[2]!);
          const [hi, lo] = fg > bg ? [fg, bg] : [bg, fg];
          return (hi + 0.05) / (lo + 0.05);
        },
        { png, color },
      );
      report.push(`${id} ${part}: ${ratio.toFixed(2)}`);
      if (ratio < 4.5) low.push(`${id} ${part}: ${ratio.toFixed(2)}:1`);
    }
  }
  console.log("contraste p98:", report.join(" | "));
  expect(low, "texto con contraste por debajo de 4,5:1").toEqual([]);
});
