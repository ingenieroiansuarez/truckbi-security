import { expect, test, type Page } from "@playwright/test";

// Barra de mando del rediseño "año 5000" (24 de noviembre de 2026). En pantallas anchas los capítulos están en la
// barra y una lente marca el actual; en las angostas se abren como un índice a pantalla completa.

const nav = (page: Page) => page.locator("nav[aria-label=Secciones]");
const toggle = (page: Page) => page.locator(".nav-toggle");
const narrow = (page: Page) => (page.viewportSize()?.width ?? 0) < 1280;

async function goTo(page: Page, id: string) {
  await page.evaluate((target) => {
    const el = document.getElementById(target);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.2, behavior: "instant" });
  }, id);
}

test("los once capítulos están en el menú, en orden", async ({ page }) => {
  await page.goto("/");
  const ids = await nav(page).locator("a").evaluateAll((els) => els.map((e) => e.getAttribute("href")));
  expect(ids).toEqual(["#que-es", "#beneficios", "#diferencia", "#arquitectura", "#construccion", "#presupuesto-hardware", "#costos", "#roadmap", "#mvp", "#avance", "#documentos"]);
  // El número del índice es decorativo: el nombre accesible del enlace es solo el del capítulo. En móvil se abre
  // el índice antes, porque cerrado está oculto e inerte.
  if (await toggle(page).isVisible()) await toggle(page).click();
  await expect(nav(page).locator('a[href="#costos"]')).toHaveAccessibleName("Presupuesto global");
});

test("en pantallas anchas los capítulos caben en la barra y la lente sigue al actual", async ({ page }) => {
  test.skip(narrow(page), "solo escritorio");
  await page.goto("/");
  await expect(toggle(page)).toBeHidden();
  const overflow = await nav(page).evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await goTo(page, "costos");
  const current = nav(page).locator('a[aria-current="true"]');
  await expect(current).toHaveAttribute("href", "#costos");
  const lens = page.locator(".nav-lens");
  await expect(lens).toHaveCSS("opacity", "1");
  await expect
    .poll(async () => {
      const [l, a] = await Promise.all([lens.boundingBox(), current.boundingBox()]);
      return l && a ? Math.abs(l.x - a.x) + Math.abs(l.width - a.width) : 999;
    }, { timeout: 5_000 })
    .toBeLessThan(2);
});

test("en pantallas angostas el índice se abre, se recorre con teclado y se cierra con Esc", async ({ page }) => {
  test.skip(!narrow(page), "solo móvil");
  await page.goto("/");
  // Cerrado, el índice no se ve ni recibe foco.
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "false");
  await expect(nav(page)).toBeHidden();
  await toggle(page).click();
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "true");
  await expect(toggle(page)).toHaveAccessibleName("Cerrar");
  await expect(nav(page).getByRole("link", { name: "Qué es", exact: true })).toBeVisible();
  await expect(nav(page).getByRole("link", { name: "Qué es", exact: true })).toBeFocused();
  // Lo de atrás queda inerte y quieto mientras el índice está abierto (ADV-0014-113).
  for (const sel of ["main", "body > footer", ".brand", "#hero-pause"]) {
    expect(await page.locator(sel).evaluate((m) => (m as HTMLElement).inert), sel).toBe(true);
  }
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).overflow)).toBe("hidden");
  await page.keyboard.press("Escape");
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "false");
  await expect(toggle(page)).toBeFocused();
  await expect(nav(page)).toBeHidden();
  expect(await page.locator("main").evaluate((m) => (m as HTMLElement).inert)).toBe(false);
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).overflow)).not.toBe("hidden");
});

test("en pantallas angostas elegir un capítulo cierra el índice y lleva a él", async ({ page }) => {
  test.skip(!narrow(page), "solo móvil");
  await page.goto("/");
  await toggle(page).click();
  await nav(page).getByRole("link", { name: "Roadmap", exact: true }).click();
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "false");
  await expect(page).toHaveURL(/#roadmap$/);
  await expect(nav(page).locator('a[aria-current="true"]')).toHaveAttribute("href", "#roadmap", { timeout: 10_000 });
  // La barra dice en qué capítulo está el lector, y esa lectura se ve (ADV-0014-113).
  await expect(page.locator(".dock-name")).toHaveText("Roadmap");
  await expect(page.locator(".dock-readout")).toHaveCSS("opacity", "1");
  await expect(page.locator(".brand-word")).toHaveCSS("opacity", "0");
});

test("la pausa conserva su nombre y lo cambia al pulsarla", async ({ page }) => {
  await page.goto("/");
  const pause = page.getByRole("button", { name: "Pausar animación" });
  await expect(pause).toBeVisible();
  await pause.click();
  await expect(page.getByRole("button", { name: "Reanudar animación" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("html")).toHaveAttribute("data-motion-paused", "");
});

// ADV-0014-112: con la letra base agrandada (ajuste de accesibilidad del navegador), si los once capítulos no caben en la
// barra la página pasa al índice; si caben, cada uno se puede pulsar. Nunca queda un capítulo tapado o fuera de la pantalla.
for (const rootPx of [18, 20, 24]) {
  test(`ADV-0014-112: con letra base de ${rootPx} px a 1280 px, cada capítulo se alcanza`, async ({ browser }) => {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await ctx.newPage();
    await page.goto("/");
    await page.addStyleTag({ content: `html{font-size:${rootPx}px !important}` });
    await page.evaluate(() => document.fonts.ready);
    const unreachable = async () =>
      page.evaluate(() =>
        Array.from(document.querySelectorAll<HTMLAnchorElement>(".topbar nav a"))
          .filter((a) => {
            // El índice se desplaza: cada capítulo se lleva a la vista antes de comprobar que se puede pulsar.
            a.scrollIntoView({ block: "center", behavior: "instant" });
            const b = a.getBoundingClientRect();
            const x = b.left + b.width / 2;
            const y = b.top + b.height / 2;
            if (x < 0 || x >= innerWidth || y < 0 || y >= innerHeight) return true;
            const hit = document.elementFromPoint(x, y);
            return !(hit && a.contains(hit));
          })
          .map((a) => a.querySelector(".nav-t")?.textContent),
      );
    await expect.poll(async () => page.evaluate(() => document.documentElement.hasAttribute("data-index"))).toBe(true);
    // En modo índice, el botón se ve y al abrirlo los once capítulos se pueden pulsar.
    await expect(toggle(page)).toBeVisible();
    await toggle(page).click();
    await expect(nav(page).getByRole("link", { name: "Documentos", exact: true })).toBeVisible();
    await expect.poll(unreachable, { timeout: 5_000 }).toEqual([]);
    await ctx.close();
  });
}

test("con la letra base normal a 1280 px los capítulos caben y no hay índice", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage();
  await page.goto("/");
  await page.evaluate(() => document.fonts.ready);
  expect(await page.evaluate(() => document.documentElement.hasAttribute("data-index"))).toBe(false);
  await expect(toggle(page)).toBeHidden();
  await ctx.close();
});

test("el anillo del escudo y la línea de la barra muestran el avance de lectura (ADV-0014-113)", async ({ page }) => {
  await page.goto("/");
  const offset = () => page.locator(".ring-fill").evaluate((el) => parseFloat(getComputedStyle(el).strokeDashoffset.replace(/^calc\(/, "")));
  const line = () => page.locator(".dock-progress").evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).a);
  expect(await offset()).toBeCloseTo(1, 2);
  await page.evaluate(() => window.scrollTo({ top: (document.documentElement.scrollHeight - innerHeight) / 2, behavior: "instant" }));
  await expect.poll(offset).toBeLessThan(0.6);
  await expect.poll(offset).toBeGreaterThan(0.4);
  await expect.poll(line).toBeGreaterThan(0.4);
});
