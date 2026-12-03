import { defineConfig, devices } from "@playwright/test";
// Copia de playwright.config.ts del verificador 2: puertos 4331/4332 (4321 está ocupado por otro servidor) y testDir propio.
export default defineConfig({
  testDir: "tests/e2e-v2",
  fullyParallel: true,
  reporter: "list",
  use: { baseURL: "http://localhost:4331" },
  webServer: [
    { command: "pnpm build && pnpm exec astro preview --port 4331", url: "http://localhost:4331", reuseExistingServer: true, timeout: 180_000 },
    { command: "node tests/e2e/support/headers-server.mjs 4332", url: "http://localhost:4332", reuseExistingServer: true, timeout: 180_000 },
  ],
  projects: [
    { name: "escritorio", use: { ...devices["Desktop Chrome"] } },
    { name: "movil", use: { ...devices["Pixel 7"] } },
  ],
});
