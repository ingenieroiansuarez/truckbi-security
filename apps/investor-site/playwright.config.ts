import { defineConfig, devices } from "@playwright/test";

// E2E contra el build estático real (astro preview), no contra el servidor de desarrollo.
export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: true,
  reporter: "list",
  use: { baseURL: "http://localhost:4321" },
  webServer: [
    {
      command: "pnpm build && pnpm preview",
      url: "http://localhost:4321",
      reuseExistingServer: true,
      timeout: 180_000,
    },
    {
      // El mismo dist/ con las cabeceras de vercel.json, para probar la CSP real. Espera al build del primero.
      command: "node tests/e2e/support/headers-server.mjs 4322",
      url: "http://localhost:4322",
      reuseExistingServer: true,
      timeout: 180_000,
    },
  ],
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
