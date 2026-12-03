import { expect, test, type Page } from "@playwright/test";

// Adoptado de docs/revisiones/PR-0014/adv5/adv5.spec.ts. Cambios respecto del original: el puerto (4381 -> 4321) y
// sin los dos tests de ADV-0014-112 (ver abajo). Las aserciones de los demás no cambian.
// Adversario 5 de PR-0014 (enfoques A, B y H) sobre los commits 95ccc55 y e9fbf49: barra de mando "año 5000",
// índice de pantallas angostas, numeración de capítulos y reserva del gabinete 3D.
// Los tests marcados ROJO fallan hoy y reproducen un hallazgo; los marcados CONTROL pasan y cubren lo que los
// tests del autor no afirman.

const BASE = "http://localhost:4321";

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

// ADV-0014-112 no se adopta tal cual: su aserción exige que los once capítulos se pulsen en la barra de escritorio, y la
// corrección pasa al índice cuando no caben. El requisito corregido (cada capítulo se alcanza) está en nav.spec.ts.
// El test original sigue en docs/revisiones/PR-0014/adv5/adv5.spec.ts.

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
