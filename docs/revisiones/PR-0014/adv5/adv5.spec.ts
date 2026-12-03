import { expect, test, type Page } from "@playwright/test";

// Adversario 5 de PR-0014 (enfoques A, B y H) sobre los commits 95ccc55 y e9fbf49: barra de mando "año 5000",
// índice de pantallas angostas, numeración de capítulos y reserva del gabinete 3D.
// Los tests marcados ROJO fallan hoy y reproducen un hallazgo; los marcados CONTROL pasan y cubren lo que los
// tests del autor no afirman.

const BASE = "http://localhost:4381";

const delayAssembly = (page: Page) =>
  page.route(/Assembly3D[^/]*\.js$/, async (route) => {
    await new Promise((r) => setTimeout(r, 1500));
    await route.continue();
  });

// ROJO. ADV-0014-110: la reserva del gabinete solo cuadra en los dos anchos que prueba el autor (412 y 1280).
for (const width of [1120, 1080, 480, 280]) {
  test(`ADV-0014-110: a ${width} px el gabinete 3D carga sin mover el contenido de abajo`, async ({ browser }) => {
    const ctx = await browser.newContext({ baseURL: BASE, viewport: { width, height: 900 } });
    const page = await ctx.newPage();
    await delayAssembly(page);
    await page.goto("/", { waitUntil: "domcontentloaded" });
    const slot = page.locator(".asm-slot");
    const before = await slot.evaluate((el) => Math.round(el.getBoundingClientRect().height));
    await expect(page.locator(".asm")).toBeAttached({ timeout: 20_000 });
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(300);
    const after = await slot.evaluate((el) => Math.round(el.getBoundingClientRect().height));
    // Se tolera 2 px de redondeo.
    expect(Math.abs(after - before)).toBeLessThanOrEqual(2);
    await ctx.close();
  });
}

// ROJO. ADV-0014-111: sin script, en pantallas angostas la cápsula se envuelve en dos filas, pero la barra tiene alto fijo:
// la fila del menú queda encima del contenido (rojo). El salto a un capítulo sí queda libre (control, pasa hoy).
test("ADV-0014-111: sin script, en móvil la cápsula cabe en el alto que la barra reserva", async ({ browser }) => {
  const ctx = await browser.newContext({ baseURL: BASE, viewport: { width: 412, height: 860 }, javaScriptEnabled: false });
  const page = await ctx.newPage();
  await page.goto("/");
  const geo = await page.evaluate(() => ({
    dock: document.querySelector(".dock")!.getBoundingClientRect().bottom,
    main: document.querySelector("main")!.getBoundingClientRect().top,
  }));
  expect(geo.dock, "la cápsula invade el contenido").toBeLessThanOrEqual(geo.main + 1);
  await page.goto("/#costos");
  await page.waitForTimeout(300);
  const jump = await page.evaluate(() => ({
    dock: document.querySelector(".dock")!.getBoundingClientRect().bottom,
    head: document.querySelector("#costos .section-head")!.getBoundingClientRect().top,
  }));
  expect(jump.head, "el encabezado del capítulo queda bajo la barra").toBeGreaterThanOrEqual(jump.dock);
  await ctx.close();
});

// ROJO. ADV-0014-112: con la letra por defecto del navegador más grande (18 o 20 px, ajuste de accesibilidad), a 1280 px
// sigue la barra de escritorio y los últimos capítulos quedan bajo la pausa o fuera de la pantalla.
for (const rootPx of [18, 20]) {
  test(`ADV-0014-112: con letra base de ${rootPx} px a 1280 px, cada capítulo de la barra se puede pulsar`, async ({ browser }) => {
    const ctx = await browser.newContext({ baseURL: BASE, viewport: { width: 1280, height: 800 } });
    const page = await ctx.newPage();
    await page.goto("/");
    // Emula el ajuste "tamaño de fuente" del navegador: cambia el rem, no el ancho de la media query en px.
    await page.addStyleTag({ content: `html{font-size:${rootPx}px !important}` });
    await page.evaluate(() => document.fonts.ready);
    const blocked = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLAnchorElement>(".topbar nav a"))
        .filter((a) => {
          const b = a.getBoundingClientRect();
          const x = b.left + b.width / 2;
          const y = b.top + b.height / 2;
          if (x < 0 || x >= innerWidth) return true;
          const hit = document.elementFromPoint(x, y);
          return !(hit && a.contains(hit));
        })
        .map((a) => a.textContent?.trim()),
    );
    expect(blocked).toEqual([]);
    await ctx.close();
  });
}

// CONTROL (ADV-0014-113). El test del autor solo mira `main`; aquí se afirma el resto de lo que dice el código y DESIGN.md.
test("ADV-0014-113 (control): con el índice abierto, pie, marca y pausa quedan inertes y el Tab no sale del índice", async ({ page }) => {
  test.skip((page.viewportSize()?.width ?? 0) >= 1280, "solo móvil");
  await page.goto("/");
  await page.locator(".nav-toggle").click();
  for (const sel of ["body > footer", ".brand", "#hero-pause", "main"]) {
    expect(await page.locator(sel).evaluate((el) => (el as HTMLElement).inert), sel).toBe(true);
  }
  for (let i = 0; i < 14; i++) {
    await page.keyboard.press("Tab");
    const where = await page.evaluate(() => {
      const a = document.activeElement;
      if (!a || a === document.body) return "fuera-del-documento";
      return a.closest("nav[aria-label=Secciones]") || a.classList.contains("nav-toggle") ? "indice" : `escapa:${a.tagName}.${a.className}`;
    });
    expect(where === "indice" || where === "fuera-del-documento", where).toBe(true);
  }
});

// CONTROL (ADV-0014-114). DESIGN.md: la lente va "al que tiene el puntero o al que tiene el foco"; el autor solo prueba el actual.
test("ADV-0014-114 (control): en escritorio la lente sigue al foco y al puntero, y vuelve al actual", async ({ page }) => {
  test.skip((page.viewportSize()?.width ?? 0) < 1280, "solo escritorio");
  await page.goto("/");
  const nav = page.locator("nav[aria-label=Secciones]");
  const lens = page.locator(".nav-lens");
  const aligned = (link: ReturnType<typeof nav.locator>) =>
    expect
      .poll(async () => {
        const [l, a] = await Promise.all([lens.boundingBox(), link.boundingBox()]);
        return l && a ? Math.abs(l.x - a.x) + Math.abs(l.width - a.width) : 999;
      }, { timeout: 5_000 })
      .toBeLessThan(2);
  await nav.getByRole("link", { name: "Roadmap", exact: true }).focus();
  await aligned(nav.getByRole("link", { name: "Roadmap", exact: true }));
  await nav.getByRole("link", { name: "Beneficios", exact: true }).hover();
  await aligned(nav.getByRole("link", { name: "Beneficios", exact: true }));
  // Sin capítulo actual (arriba del todo), al salir puntero y foco la lente se apaga.
  await page.mouse.move(5, 500);
  await page.locator("body").evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await expect(lens).toHaveCSS("opacity", "0");
});
