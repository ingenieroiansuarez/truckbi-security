import { expect, test, type Page } from "@playwright/test";
import { SCROLL_TARGETS } from "./support/sections";

async function hydrateAll(page: Page) {
  for (const id of SCROLL_TARGETS) await page.locator(`#${id}`).scrollIntoViewIfNeeded();
  await expect(page.locator("astro-island[ssr]")).toHaveCount(0, { timeout: 20_000 });
}

test.describe("cabeceras reales de vercel.json", () => {
  test("la CSP no bloquea nada de lo que carga el sitio y las cabeceras están presentes", async ({ page }) => {
    const violations: string[] = [];
    await page.exposeFunction("reportViolation", (v: string) => violations.push(v));
    await page.addInitScript(() => {
      document.addEventListener("securitypolicyviolation", (e) => {
        (window as unknown as { reportViolation: (v: string) => void }).reportViolation(`${e.violatedDirective} ${e.blockedURI}`);
      });
    });
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const response = await page.goto("http://localhost:4322/");
    const headers = response?.headers() ?? {};
    expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
    expect(headers["x-content-type-options"]).toBe("nosniff");
    expect(headers["strict-transport-security"]).toContain("max-age=");
    await hydrateAll(page);
    const sim = page.locator("#pruebelo");
    await sim.getByRole("button", { name: "Presionar pánico" }).click();
    await expect(sim.getByTestId("security")).toHaveAttribute("data-value", "INCIDENT");
    expect(violations).toEqual([]);
    expect(errors).toEqual([]);
  });
});

test.describe("movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });

  test("el gabinete 3D no gira solo y no ofrece botón de pausa", async ({ page }) => {
    await page.goto("/");
    // El HTML del servidor trae el lugar del gabinete (ADV-0014-110) y la isla lo reemplaza al cargar: se espera a
    // la vista 3D para no tomar el marcador que está por desaparecer.
    await expect(page.locator("#ensamblaje .asm-stage canvas")).toBeAttached({ timeout: 20_000 });
    const stage = page.locator("#ensamblaje .asm-stage");
    await stage.scrollIntoViewIfNeeded();
    const canvas = stage.locator("canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await expect(stage.getByRole("button", { name: /giro/ })).toHaveCount(0);
    await page.waitForTimeout(1500);
    const a = await canvas.screenshot();
    await page.waitForTimeout(1500);
    const b = await canvas.screenshot();
    expect(a.equals(b)).toBe(true);
  });
});

test.describe("con movimiento", () => {
  test("el giro del gabinete se puede pausar", async ({ page }) => {
    await page.goto("/");
    // El HTML del servidor trae el lugar del gabinete (ADV-0014-110) y la isla lo reemplaza al cargar: se espera a
    // la vista 3D para no tomar el marcador que está por desaparecer.
    await expect(page.locator("#ensamblaje .asm-stage canvas")).toBeAttached({ timeout: 20_000 });
    const stage = page.locator("#ensamblaje .asm-stage");
    await stage.scrollIntoViewIfNeeded();
    const pause = stage.getByRole("button", { name: "Pausar giro" });
    await pause.click();
    await expect(stage.getByRole("button", { name: "Reanudar giro" })).toHaveAttribute("aria-pressed", "true");
  });
});

test.describe("portada", () => {
  test("V-0014-05: la escena de portada se puede pausar", async ({ page }) => {
    await page.goto("/");
    const canvas = page.locator(".hero-canvas canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    const pause = page.getByRole("button", { name: "Pausar animación" });
    await pause.click();
    await expect(page.getByRole("button", { name: "Reanudar animación" })).toHaveAttribute("aria-pressed", "true");
    await page.waitForTimeout(2500);
    const a = await canvas.screenshot();
    await page.waitForTimeout(1500);
    const b = await canvas.screenshot();
    expect(a.equals(b)).toBe(true);
  });
});

test.describe("portada con movimiento reducido", () => {
  test.use({ reducedMotion: "reduce" });

  test("V-0014-05: la escena queda quieta y no ofrece pausa", async ({ page }) => {
    await page.goto("/");
    const canvas = page.locator(".hero-canvas canvas");
    await expect(canvas).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("button", { name: "Pausar animación" })).toBeHidden();
    await page.waitForTimeout(2500);
    const a = await canvas.screenshot();
    await page.waitForTimeout(1500);
    const b = await canvas.screenshot();
    expect(a.equals(b)).toBe(true);
  });
});
