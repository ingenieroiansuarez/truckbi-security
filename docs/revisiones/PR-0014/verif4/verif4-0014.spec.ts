import { expect, test, type Page } from "@playwright/test";

// Verificador 4, PR-0014. Tests de apoyo; no forman parte del PR.
const scene = (page: Page) => page.locator(".hero-canvas");
async function goTo(page: Page, id: string) {
  await page.evaluate((target) => {
    const el = document.getElementById(target);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.2, behavior: "instant" });
  }, id);
}
async function ratioOf(page: Page) {
  return page.evaluate(() => {
    const c = document.querySelector<HTMLCanvasElement>(".hero-canvas canvas")!;
    return c.width / c.clientWidth;
  });
}

test.describe("ADV-0014-87 (pausa, no solo movimiento reducido)", () => {
  test("con la escena pausada, hacer scroll despacio no baja la resolución", async ({ page }) => {
    await page.goto("/");
    await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
    await page.getByRole("button", { name: "Pausar animación" }).click();
    await page.waitForTimeout(1500);
    const before = await ratioOf(page);
    for (let i = 0; i < 130; i++) {
      await page.evaluate((y) => window.scrollTo({ top: y, behavior: "instant" }), 200 + i * 20);
      await page.waitForTimeout(120);
    }
    await page.waitForTimeout(500);
    const after = await ratioOf(page);
    console.log("pausa: antes", before, "después", after);
    expect(after).toBeGreaterThanOrEqual(before * 0.99);
  });
});

test("ADV-0014-92: botón de pausa a la vista y operable en todos los capítulos, con objetivo táctil ≥ 24 px", async ({ page }) => {
  await page.goto("/");
  await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
  const pause = page.locator("#hero-pause");
  for (const id of ["que-es", "beneficios", "diferencia", "arquitectura", "construccion", "presupuesto-hardware", "costos", "roadmap", "avance"]) {
    await goTo(page, id);
    await page.waitForTimeout(300);
    await expect(pause, id).toBeInViewport();
    const b = (await pause.boundingBox())!;
    expect(b.height, id).toBeGreaterThanOrEqual(24);
    expect(b.width, id).toBeGreaterThanOrEqual(24);
  }
  await goTo(page, "costos");
  await pause.click();
  await expect(pause).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("html")).toHaveAttribute("data-motion-paused", "");
  // en pausa la escena queda quieta aunque se haya pulsado desde un capítulo interior
  const canvas = scene(page).locator("canvas");
  await page.waitForTimeout(1500);
  const a = await canvas.screenshot();
  await page.waitForTimeout(1500);
  const b = await canvas.screenshot();
  expect(a.equals(b)).toBe(true);
});

test("ADV-0014-89: la cámara se publica y cambia cuando hay movimiento (data-cam no es constante)", async ({ page }) => {
  await page.goto("/");
  await expect(scene(page).locator("canvas")).toBeVisible({ timeout: 30_000 });
  await expect(scene(page)).toHaveAttribute("data-cam", /^-?\d+\.\d{2},/, { timeout: 15_000 });
  const c1 = await scene(page).getAttribute("data-cam");
  await goTo(page, "construccion");
  await expect(scene(page)).not.toHaveAttribute("data-cam", c1!, { timeout: 15_000 });
});

test.describe("ADV-0014-88: rangos y contraste de la arquitectura al empezar la animación", () => {
  test("animation-range de los paneles es válido y los nodos de arquitectura se leen al inicio de arch-on", async ({ page, isMobile }) => {
    test.skip(isMobile, "el capítulo fijado solo existe desde 1000 px");
    await page.goto("/");
    const r = await page.evaluate(() => {
      const li = document.querySelector(".benefits li")!;
      const cs = getComputedStyle(li) as any;
      return { name: cs.animationName, tl: cs.animationTimeline, rs: cs.animationRangeStart, re: cs.animationRangeEnd };
    });
    console.log("panel", JSON.stringify(r));
    expect(r.name).toBe("panel-in");
    expect(r.tl).toBe("view()");
    expect(String(r.re)).toContain("75%");
    // Llegar justo al principio del capítulo de arquitectura (animación apagada al mínimo).
    await page.evaluate(() => {
      const el = document.querySelector(".arch-chapter")!;
      window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY, behavior: "instant" });
    });
    await page.waitForTimeout(1200);
    const st = await page.locator(".arch-node").first().evaluate((e) => ({ f: getComputedStyle(e).filter, o: getComputedStyle(e).opacity }));
    console.log("arch-node al inicio", JSON.stringify(st));
    expect(st.o).toBe("1");
    // contraste del texto del primer nodo (p, el más tenue) medido por píxel con los glifos ocultos
    const sel = ".arch-node p";
    const el = page.locator(sel).first();
    const color = await el.evaluate((e) => getComputedStyle(e).color);
    // Medir el color del texto ya filtrado: se pinta un bloque con el mismo color dentro del nodo filtrado.
    const fgPng = await (async () => {
      const tag = await page.addStyleTag({ content: `${sel}{background:currentColor !important}` });
      await page.waitForTimeout(150);
      const box = (await el.boundingBox())!;
      const png = (await page.screenshot({ clip: { x: box.x + 2, y: box.y + 2, width: 6, height: 6 } })).toString("base64");
      await tag.evaluate((t) => (t as HTMLElement).remove());
      return png;
    })();
    const tag = await page.addStyleTag({ content: `${sel}{color:transparent !important; text-shadow:none !important}` });
    await page.waitForTimeout(150);
    const box = (await el.boundingBox())!;
    const bgPng = (await page.screenshot({ clip: box })).toString("base64");
    await tag.evaluate((t) => (t as HTMLElement).remove());
    const res = await page.evaluate(async ({ bgPng, fgPng }) => {
      const load = async (p: string) => {
        const img = new Image(); img.src = "data:image/png;base64," + p; await img.decode();
        const c = document.createElement("canvas"); c.width = img.width; c.height = img.height;
        const g = c.getContext("2d")!; g.drawImage(img, 0, 0); return g.getImageData(0, 0, c.width, c.height).data;
      };
      const lin = (v: number) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
      const L = (d: Uint8ClampedArray, i: number) => 0.2126 * lin(d[i]!) + 0.7152 * lin(d[i + 1]!) + 0.0722 * lin(d[i + 2]!);
      const bg = await load(bgPng); const fg = await load(fgPng);
      const ls: number[] = []; for (let i = 0; i < bg.length; i += 4) ls.push(L(bg, i)); ls.sort((a, b) => a - b);
      const fl: number[] = []; for (let i = 0; i < fg.length; i += 4) fl.push(L(fg, i)); fl.sort((a, b) => a - b);
      const b98 = ls[Math.floor(ls.length * 0.98)]!; const fmed = fl[Math.floor(fl.length / 2)]!;
      return { ratio: (Math.max(fmed, b98) + 0.05) / (Math.min(fmed, b98) + 0.05), fmed, b98 };
    }, { bgPng, fgPng });
    console.log("arch-node p al inicio", color, JSON.stringify(res));
    expect(res.ratio).toBeGreaterThanOrEqual(4.5);
  });
});
