import { defineConfig, devices } from "@playwright/test";

// E2E contra el build estático real (astro preview), no contra el servidor de desarrollo.
export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: true,
  reporter: "list",
  // Presupuesto de tiempo por test, no una aserción. En los runners alojados de GitHub (4 vCPU, WebGL por
  // software, 2 workers) los tests que recorren todo el sitio tardan más de 30 s esperando a que cada
  // capítulo quede quieto ("waiting for element to be stable") y se cortaban sin fallar ninguna aserción.
  timeout: process.env["CI"] ? 90_000 : 30_000,
  // Los servidores de abajo se reutilizan si ya están abiertos; este paso exige que sirvan el dist/ de este árbol.
  globalSetup: "./tests/e2e/support/same-build.ts",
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
