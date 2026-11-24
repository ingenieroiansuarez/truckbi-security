import { expect, test } from "@playwright/test";

// Sin WebGL el sitio debe seguir completo: las escenas 3D caen a un respaldo y no tumban su isla.
test.use({ launchOptions: { args: ["--disable-webgl", "--disable-3d-apis"] } });

test("la lista de capas y el resto del sitio siguen funcionando", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  for (const id of ["proyecto", "pruebelo", "arquitectura", "hardware", "ensamblaje", "roadmap", "costos"]) {
    await page.locator(`#${id}`).scrollIntoViewIfNeeded();
  }
  await expect(page.locator("astro-island[ssr]")).toHaveCount(0, { timeout: 20_000 });
  const asm = page.locator("#ensamblaje");
  await expect(asm.getByText("Este navegador no puede mostrar la vista 3D.")).toBeVisible();
  await expect(asm.locator(".asm-list button")).toHaveCount(8);
  await expect(page.locator("#costos").getByTestId("cost-total")).toContainText("$1.465 M");
  expect(errors).toEqual([]);
});
