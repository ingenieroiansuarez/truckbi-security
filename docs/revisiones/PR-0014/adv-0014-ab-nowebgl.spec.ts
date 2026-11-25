import { expect, test } from "@playwright/test";
test.use({ launchOptions: { args: ["--disable-3d-apis", "--disable-webgl"] } });
test("ADV-63: sin WebGL las escenas 3D no tienen respaldo", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await page.locator("#ensamblaje").scrollIntoViewIfNeeded();
  await page.waitForTimeout(4000);
  const asm = await page.locator("#ensamblaje .asm-list button").count();
  console.log("errores:", JSON.stringify(errors.map((e) => e.slice(0, 120))), "botones de capas:", asm);
  expect(errors).toEqual([]);
});
