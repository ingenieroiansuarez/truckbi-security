import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// Adversario 3 sobre el rediseño (commit 5d1e527). Cada test documenta un hallazgo ADV-0014-NN.

const scene = (page: Page) => page.locator(".hero-canvas");

async function goTo(page: Page, id: string) {
  await page.evaluate((target) => {
    const el = document.getElementById(target);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.2, behavior: "instant" });
  }, id);
}

/** Proporción entre el búfer del lienzo y su tamaño CSS por el devicePixelRatio: 1 = resolución nativa. */
async function canvasScale(page: Page) {
  return page.evaluate(() => {
    const c = document.querySelector<HTMLCanvasElement>(".hero-canvas canvas")!;
    return { buffer: c.width, css: c.clientWidth, dpr: window.devicePixelRatio, ratio: c.width / c.clientWidth };
  });
}

test.describe("ADV-0014-87: AdaptiveQuality mide fps en modo demand", () => {
  test.use({ reducedMotion: "reduce" });
  test("con movimiento reducido, hacer scroll despacio baja la resolución de la escena para siempre", async ({ page }) => {
    await page.goto("/");
    await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
    await page.waitForTimeout(1500);
    const before = await canvasScale(page);
    console.log("antes", JSON.stringify(before));
    // 130 scrolls de 20 px, uno cada 120 ms: cada uno invalida y dibuja un cuadro. Ningún cuadro tarda 33 ms
    // por sí mismo; la "lentitud" medida es el tiempo entre scrolls.
    for (let i = 0; i < 130; i++) {
      await page.evaluate((y) => window.scrollTo({ top: y, behavior: "instant" }), 200 + i * 20);
      await page.waitForTimeout(120);
    }
    await page.waitForTimeout(500);
    const after = await canvasScale(page);
    console.log("después", JSON.stringify(after));
    expect(after.ratio, "la escena quedó por debajo de la resolución inicial").toBeGreaterThanOrEqual(before.ratio * 0.99);
  });
});

test.describe("ADV-0014-88: las animaciones atadas al scroll no llegan al navegador", () => {
  test.skip(({ isMobile }) => isMobile, "el capítulo fijado solo existe desde 1000 px");
  test("sin movimiento reducido, titulares, paneles y el capítulo de arquitectura tienen su animación", async ({ page }) => {
    await page.goto("/");
    await goTo(page, "arquitectura");
    await page.waitForTimeout(300);
    const r = await page.evaluate(() => ({
      supports: CSS.supports("animation-timeline: view()"),
      h2: getComputedStyle(document.querySelector("#arquitectura-title")!).animationName,
      lede: getComputedStyle(document.querySelector(".section-head .lede")!).animationName,
      panel: getComputedStyle(document.querySelector(".benefits li")!).animationName,
      arch: getComputedStyle(document.querySelector(".arch-node")!).animationName,
    }));
    console.log(JSON.stringify(r));
    expect(r.supports).toBe(true);
    // DESIGN.md (Motion): "titulares con barrido, ledes y paneles que entran. La arquitectura es un capítulo fijado".
    expect(r).toEqual({ supports: true, h2: "head-wipe", lede: "lede-in", panel: "panel-in", arch: "arch-on" });
  });
});

test("ADV-0014-89: el viaje cubre todas las tomas del guion, incluidas arquitectura y costos", async ({ page }) => {
  await page.goto("/");
  await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
  for (const id of ["que-es", "diferencia", "arquitectura", "construccion", "presupuesto-hardware", "costos", "roadmap", "avance"]) {
    await goTo(page, id);
    await expect(scene(page)).toHaveAttribute("data-shot", id, { timeout: 15_000 });
  }
});

test.describe("ADV-0014-90: el test de ADV-0014-72 pasa aunque el parallax del puntero esté activo", () => {
  test.use({ reducedMotion: "reduce" });
  test("en modo demand, mover el puntero no dibuja ningún cuadro: la comparación de capturas no prueba nada", async ({ page }) => {
    await page.goto("/");
    const canvas = scene(page).locator("canvas");
    await expect(canvas).toBeVisible({ timeout: 30_000 });
    await page.waitForTimeout(1000);
    // Contar cuadros dibujados: envolver gl.drawElements/drawArrays del contexto del lienzo.
    await page.evaluate(() => {
      const c = document.querySelector<HTMLCanvasElement>(".hero-canvas canvas")!;
      const gl = (c.getContext("webgl2") ?? c.getContext("webgl")) as WebGL2RenderingContext;
      (window as any).__draws = 0;
      const orig = gl.drawElements.bind(gl);
      gl.drawElements = ((...a: Parameters<typeof gl.drawElements>) => { (window as any).__draws++; return orig(...a); }) as typeof gl.drawElements;
      const origA = gl.drawArrays.bind(gl);
      gl.drawArrays = ((...a: Parameters<typeof gl.drawArrays>) => { (window as any).__draws++; return origA(...a); }) as typeof gl.drawArrays;
    });
    await page.mouse.move(100, 100);
    await page.waitForTimeout(800);
    await page.mouse.move(900, 600);
    await page.waitForTimeout(800);
    const drawsAfterPointer = await page.evaluate(() => (window as any).__draws);
    await page.evaluate(() => window.scrollBy(0, 5));
    await page.waitForTimeout(800);
    const drawsAfterScroll = await page.evaluate(() => (window as any).__draws);
    console.log(JSON.stringify({ drawsAfterPointer, drawsAfterScroll }));
    // Si el puntero no provoca ningún cuadro, las dos capturas del test de ADV-72 son iguales con o sin el arreglo.
    expect(drawsAfterPointer, "el puntero debería producir al menos un cuadro para que el test discrimine").toBeGreaterThan(0);
  });
});

test.describe("ADV-0014-91: contraste del texto sobre la escena", () => {
  test("axe no puede evaluar el contraste del texto que está sobre el lienzo: lo deja como incompleto", async ({ page }) => {
    await page.goto("/");
    await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
    await goTo(page, "que-es");
    await page.waitForTimeout(1500);
    const axe = await new AxeBuilder({ page }).withRules(["color-contrast"]).analyze();
    const inc = axe.incomplete.find((v) => v.id === "color-contrast");
    const reasons = [...new Set((inc?.nodes ?? []).flatMap((n) => n.any.map((a) => (a.data as any)?.messageKey ?? a.message)))];
    console.log("incompletos color-contrast:", inc?.nodes.length ?? 0, reasons.slice(0, 6));
    expect(inc?.nodes.length ?? 0, "nodos cuyo contraste axe no verificó").toBe(0);
  });
});

test.describe("ADV-0014-92: la pausa solo está en la portada", () => {
  test("después de bajar a cualquier capítulo no queda a la vista ningún control para pausar la escena fija", async ({ page }) => {
    await page.goto("/");
    await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
    await goTo(page, "costos");
    await page.waitForTimeout(500);
    const visible = await page.evaluate(() => {
      const b = document.getElementById("hero-pause")!.getBoundingClientRect();
      return b.bottom > 0 && b.top < window.innerHeight;
    });
    expect(visible, "control de pausa a la vista mientras la escena sigue animada").toBe(true);
  });
});

test.describe("ADV-0014-91b: contraste medido del texto que va directo sobre la escena", () => {
  test("las ledes y titulares fuera de paneles tienen contraste ≥ 4,5:1 con lo que hay detrás (percentil 98)", async ({ page }) => {
    await page.goto("/");
    await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
    const report: string[] = [];
    for (const id of ["que-es", "diferencia", "construccion", "presupuesto-hardware", "costos", "roadmap", "avance"]) {
      await goTo(page, id);
      await page.waitForTimeout(2500);
      const sel = `#${id} .section-head .lede`;
      const el = page.locator(sel).first();
      if ((await el.count()) === 0) continue;
      const color = await el.evaluate((e) => getComputedStyle(e).color);
      // Se ocultan los glifos (no la sombra) para medir solo el fondo real detrás del texto.
      await page.addStyleTag({ content: `${sel}{color:transparent !important}` });
      await page.waitForTimeout(200);
      const box = await el.boundingBox();
      if (!box || box.y > page.viewportSize()!.height || box.y + box.height < 0) continue;
      const png = (await page.screenshot({ clip: box })).toString("base64");
      const res = await page.evaluate(async ({ png, color }) => {
        const img = new Image();
        img.src = "data:image/png;base64," + png;
        await img.decode();
        const c = document.createElement("canvas");
        c.width = img.width; c.height = img.height;
        const g = c.getContext("2d")!;
        g.drawImage(img, 0, 0);
        const d = g.getImageData(0, 0, c.width, c.height).data;
        const lin = (v: number) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
        const L = (r: number, gg: number, b: number) => 0.2126 * lin(r) + 0.7152 * lin(gg) + 0.0722 * lin(b);
        const ls: number[] = [];
        for (let i = 0; i < d.length; i += 4) ls.push(L(d[i]!, d[i + 1]!, d[i + 2]!));
        ls.sort((a, b) => a - b);
        const bg = ls[Math.floor(ls.length * 0.98)]!;
        const m = color.match(/\d+(\.\d+)?/g)!.map(Number);
        const fg = L(m[0]!, m[1]!, m[2]!);
        const [hi, lo] = fg > bg ? [fg, bg] : [bg, fg];
        return { ratio: (hi + 0.05) / (lo + 0.05), bgMax: ls[ls.length - 1] };
      }, { png, color });
      await page.evaluate((s) => { const st = Array.from(document.querySelectorAll("style")).pop(); if (st && st.textContent?.startsWith(s)) st.remove(); }, sel);
      report.push(`${id}: ${res.ratio.toFixed(2)}:1`);
    }
    console.log("contraste p98 de la lede contra el fondo:", report.join(" | "));
    const low = report.filter((r) => Number(r.split(": ")[1]!.split(":")[0]) < 4.5);
    expect(low, "ledes con contraste por debajo de 4,5:1").toEqual([]);
  });
});

